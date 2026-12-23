"""NightWatch: an overnight dependency-hygiene crew.

Scout (pip-audit) -> Triage (Omega agent) -> Fixer (Tirion headless)
-> Verifier (pip-audit + tests) -> Reporter (morning report).

Every step is checkpointed to SQLite before the next one starts, so if the
process dies (pull the plug, close the window, Ctrl+C) running it again picks
up from the exact step it was on.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "demo_app"
REQS = TARGET / "requirements.txt"
BASELINE = TARGET / "requirements.baseline.txt"
AGENTS = ROOT / "agents"
STATE_DIR = ROOT / ".nightwatch"
STATE_DB = STATE_DIR / "state.db"
LOG_FILE = ROOT / "runs" / "night-shift.log"
REPORT_FILE = ROOT / "reports" / "morning-report.md"

STAGES = ["scout", "triage", "fix", "verify", "report"]
OMEGA_MODEL = os.environ.get("NIGHTWATCH_OMEGA_MODEL", "google:gemini-3.5-flash-lite")
TOOL_TIMEOUT = 900


# ---------------------------------------------------------------- logging

def stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(agent: str, message: str) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    line = f"{stamp()}  {agent:<8} {message}"
    print(line, flush=True)
    with LOG_FILE.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


# ---------------------------------------------------------------- state

def connect() -> sqlite3.Connection:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(STATE_DB)
    db.execute("CREATE TABLE IF NOT EXISTS run (id INTEGER PRIMARY KEY CHECK (id = 1), started_at REAL, hours REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS cycle (n INTEGER PRIMARY KEY, stage TEXT, data TEXT, done INTEGER DEFAULT 0)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS outcome (n INTEGER, package TEXT, old TEXT, new TEXT, "
        "picked_by TEXT, result TEXT, at TEXT)"
    )
    db.commit()
    return db


def reset_state(db: sqlite3.Connection) -> None:
    for table in ("run", "cycle", "outcome"):
        db.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names
    db.commit()
    shutil.copyfile(BASELINE, REQS)


def open_cycle(db: sqlite3.Connection) -> tuple[int, str, dict]:
    row = db.execute("SELECT n, stage, data FROM cycle WHERE done = 0 ORDER BY n LIMIT 1").fetchone()
    if row:
        return row[0], row[1], json.loads(row[2])
    last = db.execute("SELECT COALESCE(MAX(n), 0) FROM cycle").fetchone()[0]
    n = last + 1
    db.execute("INSERT INTO cycle (n, stage, data) VALUES (?, 'scout', '{}')", (n,))
    db.commit()
    return n, "scout", {}


def checkpoint(db: sqlite3.Connection, n: int, stage: str | None, data: dict) -> None:
    if stage is None:
        db.execute("UPDATE cycle SET stage = 'done', data = ?, done = 1 WHERE n = ?", (json.dumps(data), n))
    else:
        db.execute("UPDATE cycle SET stage = ?, data = ? WHERE n = ?", (stage, json.dumps(data), n))
    db.commit()


# ---------------------------------------------------------------- tools

def run_cmd(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, cwd=cwd, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=TOOL_TIMEOUT, check=False,
    )


def audit() -> list[dict]:
    """Return one finding per vulnerable pinned package in demo_app/requirements.txt."""
    proc = run_cmd([
        sys.executable, "-m", "pip_audit", "-r", str(REQS), "--no-deps", "--disable-pip",
        "-f", "json", "--progress-spinner", "off",
    ])
    try:
        report = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        raise RuntimeError(f"pip-audit gave no JSON: {proc.stderr.strip()[:300]}") from None
    deps = report.get("dependencies", []) if isinstance(report, dict) else report
    findings = []
    for dep in deps:
        vulns = dep.get("vulns", [])
        target = fix_version(vulns)
        if vulns and target:
            findings.append({"name": dep["name"], "version": dep["version"], "vulns": len(vulns), "fix": target})
    return findings


def fix_version(vulns: list[dict]) -> str | None:
    """Smallest version that fixes every vuln: the max of each vuln's lowest fix."""
    lowest = []
    for vuln in vulns:
        versions = []
        for raw in vuln.get("fix_versions", []):
            try:
                versions.append(Version(raw))
            except InvalidVersion:
                continue
        if versions:
            lowest.append(min(versions))
    return str(max(lowest)) if lowest else None


def omega_ask(agent_file: str, prompt: str) -> str | None:
    """Run an Omega agent spec from agents/ with `omega run`; return its answer or None."""
    exe = shutil.which("omega")
    if not exe:
        log("omega", "omega CLI not found on PATH")
        return None
    spec = json.loads((AGENTS / agent_file).read_text(encoding="utf-8"))
    spec["model"] = OMEGA_MODEL
    spec_path = STATE_DIR / agent_file
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    proc = run_cmd([exe, "run", "--spec", str(spec_path), "--backend", "google", "--model", OMEGA_MODEL.split(":", 1)[-1], "--input", prompt], cwd=ROOT)
    if proc.returncode != 0:
        log("omega", f"run failed (exit {proc.returncode}): {proc.stderr.strip()[:200]}")
        return None
    return proc.stdout.strip()


def tirion_fix(name: str, old: str, new: str) -> bool:
    exe = shutil.which("tirion")
    if not exe:
        log("fixer", "tirion CLI not found on PATH")
        return False
    prompt = (
        f"In requirements.txt, change the line `{name}=={old}` to `{name}=={new}`. "
        "Edit only that one line. Do not touch any other line or file, and do not run anything."
    )
    proc = run_cmd([
        exe, "--prompt", prompt, "--cd", str(TARGET), "--access", "auto",
        "--timeout", "600", "--format", "result-json",
    ])
    if proc.returncode != 0:
        log("fixer", f"tirion exited {proc.returncode}: {proc.stderr.strip()[-200:]}")
        return False
    return True


def run_tests() -> bool:
    proc = run_cmd([sys.executable, "-m", "unittest", "discover", "-s", str(TARGET), "-q"], cwd=TARGET)
    return proc.returncode == 0


# ---------------------------------------------------------------- the crew

def scout(data: dict) -> dict:
    findings = audit()
    if not findings:
        log("scout", "requirements are clean, loading a fresh vulnerable batch for the next pass")
        shutil.copyfile(BASELINE, REQS)
        findings = audit()
    total = sum(f["vulns"] for f in findings)
    log("scout", f"{len(findings)} vulnerable packages, {total} known vulnerabilities")
    data["findings"] = findings
    return data


def triage(data: dict) -> dict:
    skip = set(data.get("skip", []))
    findings = [f for f in data["findings"] if f["name"].lower() not in skip] or data["findings"]
    names = {f["name"].lower(): f for f in findings}
    answer = omega_ask("triage.agent.json", json.dumps(findings))
    pick, picked_by = None, "fallback (most vulnerabilities)"
    if answer:
        for word in answer.replace("`", " ").replace(",", " ").split():
            if word.strip().lower() in names:
                pick, picked_by = names[word.strip().lower()], "omega triage agent"
                break
    if pick is None:
        pick = max(findings, key=lambda f: f["vulns"])
    log("triage", f"fix first: {pick['name']} {pick['version']} -> {pick['fix']} ({pick['vulns']} vulns), chosen by {picked_by}")
    data["pick"], data["picked_by"] = pick, picked_by
    return data


def fix(data: dict) -> dict:
    pick = data["pick"]
    data["before"] = REQS.read_text(encoding="utf-8")
    ok = tirion_fix(pick["name"], pick["version"], pick["fix"])
    log("fixer", f"tirion {'edited' if ok else 'could not edit'} {pick['name']}")
    return data


def verify(data: dict) -> dict:
    pick = data["pick"]
    still = [f for f in audit() if f["name"].lower() == pick["name"].lower()]
    before_lines = set(data["before"].splitlines())
    after_lines = set(REQS.read_text(encoding="utf-8").splitlines())
    only_one_line = len(before_lines - after_lines) <= 1
    tests_ok = run_tests()
    if not still and only_one_line and tests_ok:
        data["result"] = "fixed"
        log("verify", f"{pick['name']} clean, tests passed, change kept")
    else:
        REQS.write_text(data["before"], encoding="utf-8")
        data["result"] = "reverted"
        reason = "still vulnerable" if still else ("extra lines changed" if not only_one_line else "tests failed")
        log("verify", f"{pick['name']} {reason}, change reverted")
    return data


def write_report(db: sqlite3.Connection, summary: str | None = None) -> None:
    rows = db.execute("SELECT n, package, old, new, picked_by, result, at FROM outcome ORDER BY n").fetchall()
    fixed = sum(1 for r in rows if r[5] == "fixed")
    lines = ["# NightWatch morning report", ""]
    if summary:
        lines += [summary, ""]
    lines += [
        f"Cycles: {len(rows)}  |  Fixed and verified: {fixed}  |  Reverted: {len(rows) - fixed}", "",
        "| # | Package | From | To | Chosen by | Result | At |",
        "|---|---|---|---|---|---|---|",
    ]
    lines += [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} |" for r in rows]
    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def report(db: sqlite3.Connection, n: int, data: dict) -> dict:
    pick = data["pick"]
    db.execute(
        "INSERT INTO outcome VALUES (?, ?, ?, ?, ?, ?, ?)",
        (n, pick["name"], pick["version"], pick["fix"], data["picked_by"], data["result"], stamp()),
    )
    db.commit()
    write_report(db)
    log("report", f"cycle {n} recorded in reports/morning-report.md")
    return data


def stuck_packages(db: sqlite3.Connection) -> list[str]:
    """Packages whose upgrade was reverted twice: skip them so the crew moves on."""
    rows = db.execute(
        "SELECT package FROM outcome WHERE result = 'reverted' GROUP BY package HAVING COUNT(*) >= 2"
    ).fetchall()
    return [r[0].lower() for r in rows]


def run_cycle(db: sqlite3.Connection, n: int, stage: str, data: dict) -> None:
    steps = {"scout": scout, "triage": triage, "fix": fix, "verify": verify}
    if stage == "scout":
        data["skip"] = stuck_packages(db)
    for i in range(STAGES.index(stage), len(STAGES)):
        name = STAGES[i]
        if name == "report":
            data = report(db, n, data)
        else:
            data = steps[name](data)
        next_stage = STAGES[i + 1] if i + 1 < len(STAGES) else None
        checkpoint(db, n, next_stage, data)


# ---------------------------------------------------------------- main loop

def wait(seconds: float, deadline: float) -> None:
    end = min(time.time() + seconds, deadline)
    while time.time() < end:
        time.sleep(min(30, end - time.time()))


def main() -> None:
    parser = argparse.ArgumentParser(description="NightWatch overnight dependency crew")
    parser.add_argument("--hours", type=float, default=6.5, help="how long the shift lasts")
    parser.add_argument("--gap", type=float, default=15, help="minutes to wait between cycles")
    parser.add_argument("--fresh", action="store_true", help="forget saved state and start a new shift")
    args = parser.parse_args()

    db = connect()
    if args.fresh or not REQS.exists():
        reset_state(db)
    row = db.execute("SELECT started_at, hours FROM run WHERE id = 1").fetchone()
    if row is None:
        started, hours = time.time(), args.hours
        db.execute("INSERT INTO run VALUES (1, ?, ?)", (started, hours))
        db.commit()
        log("system", f"night shift started, {hours} h planned, model {OMEGA_MODEL}")
    else:
        started, hours = row
        log("system", "process restarted, resuming from saved checkpoint")
    deadline = started + hours * 3600

    while time.time() < deadline:
        n, stage, data = open_cycle(db)
        if stage != "scout":
            log("system", f"picked up cycle {n} at step {STAGES.index(stage) + 1} of {len(STAGES)} ({stage})")
        try:
            run_cycle(db, n, stage, data)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            log("system", f"cycle {n} hit an error, will retry after the gap: {error}")
        wait(args.gap * 60, deadline)

    rows = db.execute("SELECT package, old, new, result FROM outcome").fetchall()
    summary = omega_ask("reporter.agent.json", json.dumps(rows))
    write_report(db, summary)
    log("report", "morning report sent to reports/morning-report.md")
    log("system", "night shift finished")


if __name__ == "__main__":
    main()

