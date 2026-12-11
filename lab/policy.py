from pathlib import PurePosixPath

BLOCKED_PARTS = {
    ".git", ".github", ".codex", ".env", "secrets", "credentials",
    "keys", "certificates", "security", "lab", "scripts", "prompts"
}
BLOCKED_NAMES = {
    "tasks/backlog.json", "config/settings.json", "pyproject.toml",
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "docs/SECURITY.md"
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore"}

def valid_relative_path(path: str) -> bool:
    return (bool(path) and not path.startswith("/") and "\\" not in path
            and all(part not in {"", ".", ".."} for part in path.split("/")))


def is_blocked(path: str) -> bool:
    if not valid_relative_path(path):
        return True
    normalized = str(PurePosixPath(path))
    parts = {p.lower() for p in PurePosixPath(normalized).parts}
    name = PurePosixPath(normalized).name.lower()
    if normalized.lower() in {name.lower() for name in BLOCKED_NAMES}:
        return True
    if parts & BLOCKED_PARTS or name.startswith(".env"):
        return True
    return PurePosixPath(normalized).suffix.lower() in SENSITIVE_SUFFIXES

def within_allowlist(path: str, allowed_paths: list[str]) -> bool:
    if not valid_relative_path(path):
        return False
    candidate = PurePosixPath(path)
    for allowed in allowed_paths:
        if not valid_relative_path(allowed.rstrip("/")):
            continue
        prefix = PurePosixPath(allowed.rstrip("/"))
        if allowed.endswith("/"):
            if candidate == prefix or prefix in candidate.parents:
                return True
        elif candidate == prefix:
            return True
    return False

def safe_for_auto_merge(task: dict, changed_paths: list[str], diff_lines: int,
                        max_files: int, max_lines: int) -> tuple[bool, str]:
    if task.get("risk") != "low":
        return False, "task risk is not low"
    if not task.get("auto_merge_eligible", False):
        return False, "task is not marked auto-merge eligible"
    if not changed_paths:
        return False, "no changed files"
    if len(changed_paths) > max_files:
        return False, "too many changed files"
    if diff_lines > max_lines:
        return False, "diff exceeds configured line limit"
    for path in changed_paths:
        if is_blocked(path):
            return False, f"blocked path changed: {path}"
        if not within_allowlist(path, task.get("allowed_paths", [])):
            return False, f"path outside task allowlist: {path}"
    return True, "eligible under local policy"
