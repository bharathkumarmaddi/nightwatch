# NightWatch

An overnight crew of AI agents that keeps a project's Python dependencies patched while you sleep, then leaves a morning report. Built for the WeMakeDevs **Night Shift** hackathon with **Tirion** (Sonar's coding agent) and **Omega** (Future AGI's agent framework).

## What it does

Every cycle (default: every 15 minutes, all night), the crew:

| Step | Agent | Tool | What happens |
|---|---|---|---|
| 1 | Scout | `pip-audit` | Scans `demo_app/requirements.txt` against the PyPI vulnerability database |
| 2 | Triage | **Omega** (`omega run`) | An Omega agent picks the one package to upgrade first |
| 3 | Fixer | **Tirion** (headless `--prompt`) | Tirion edits exactly that one pinned line to the fixed version |
| 4 | Verifier | `pip-audit` + `unittest` | Keeps the change only if the package is now clean, only one line changed and tests pass; otherwise reverts |
| 5 | Reporter | **Omega** | Records the outcome; at the end of the shift an Omega agent writes the morning summary |

Output:
- `runs/night-shift.log`: a timestamped log of every step
- `reports/morning-report.md`: the morning report

## Crash-safe by design

Each step is checkpointed to SQLite (`.nightwatch/state.db`) **before** the next step starts. Kill the process at any point (close the window, Ctrl+C, pull the plug) and run it again: it resumes the same cycle at the exact step it was on, and the shift keeps its original end time.

```
2026-12-23 19:42:10  system   process restarted, resuming from saved checkpoint
2026-12-23 19:42:10  system   picked up cycle 9 at step 3 of 5 (fix)
```

Safety rails: Tirion may change one line only; the Verifier reverts anything else; a package reverted twice is skipped so the crew never loops on it.

## Run it

Requirements: Python 3.10+, Node 22.18+, Tirion and Omega installed and signed in to a model provider.

```
pip install -r requirements.txt
npm i -g @future-agi/omega
setx GEMINI_API_KEY "<your key>"      # Windows; export on macOS/Linux

python nightwatch.py --hours 0.1 --gap 1 --fresh    # 6-minute smoke test
python nightwatch.py --hours 6.5 --fresh            # the real night shift
```

Options: `--hours` (shift length), `--gap` (minutes between cycles), `--fresh` (forget saved state). Set `NIGHTWATCH_OMEGA_MODEL` to change Omega's model (default `google:gemini-3.5-flash-lite`).

## Project layout

```
nightwatch.py            the crew and the checkpointed loop
agents/                  Omega agent specs (triage, reporter)
demo_app/                sample service with deliberately outdated pins
runs/night-shift.log     the night's log
reports/                 the morning report
```

## Code quality

Analysed on SonarQube Cloud with the quality gate passing on `main`.

## License

MIT

## Night run notes
Around 7:30 PM an interactive Tirion session with Auto access deleted most repo files mid-shift. The crew logged the error, retried every 15 minutes, and resumed once the files were restored. Built with Tirion, run on Omega. Hark (AI assistant) helped with planning and debugging.
