"""A tiny sample service whose pinned dependencies NightWatch keeps patched."""


def greeting(name: str) -> str:
    cleaned = name.strip() or "there"
    return f"Hello, {cleaned}!"
