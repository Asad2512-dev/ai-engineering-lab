"""Generate a launchd plist without installing or loading it."""
import plistlib
import sys
from pathlib import Path


def launchd_plist(root: Path) -> bytes:
    return plistlib.dumps({
        "Label": "com.loombyte.ai-engineering-lab",
        "ProgramArguments": [str(root / ".venv/bin/python"), "-m", "lab", "run-once"],
        "WorkingDirectory": str(root),
        "StartCalendarInterval": [
            {"Weekday": day, "Hour": 10, "Minute": 15} for day in range(1, 6)
        ],
        "EnvironmentVariables": {"PATH": str(root / ".venv/bin") + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
        "StandardOutPath": str(root / "logs/launchd.out.log"),
        "StandardErrorPath": str(root / "logs/launchd.err.log"),
    })


if __name__ == "__main__":
    sys.stdout.buffer.write(launchd_plist(Path(sys.argv[1]).resolve()))
