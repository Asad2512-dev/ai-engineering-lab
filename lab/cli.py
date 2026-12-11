from __future__ import annotations
import argparse
import shutil
import subprocess
from lab.runner import run_once, status, load_settings, run

def doctor() -> int:
    failed = False
    codex = load_settings()["codex_command"]
    for label, command in [
        ("Git", ["git", "--version"]),
        ("Codex", [codex, "--version"]),
        ("GitHub CLI", ["gh", "--version"]),
        ("Codex authentication", [codex, "login", "status"]),
        ("Codex argument compatibility", [codex, "--ask-for-approval", "never", "exec", "--sandbox", "workspace-write", "--help"]),
        ("GitHub authentication", ["gh", "auth", "status"]),
    ]:
        if not shutil.which(command[0]):
            print(f"[MISSING] {label}: executable not found")
            failed = True
            continue
        try:
            result = run(command, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            print(f"[CHECK] {label}: could not complete")
            failed = True
            continue
        ok = result.returncode == 0
        print(f"[{'OK' if ok else 'CHECK'}] {label}")
        if not ok:
            failed = True
    return int(failed)

def main() -> None:
    parser = argparse.ArgumentParser(prog="lab")
    parser.add_argument("command", choices=["doctor", "run-once", "status"])
    command = parser.parse_args().command
    if command == "doctor":
        raise SystemExit(doctor())
    if command == "run-once":
        raise SystemExit(run_once())
    status()

if __name__ == "__main__":
    main()
