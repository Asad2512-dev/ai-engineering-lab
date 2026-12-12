from __future__ import annotations
import json
import os
import re
import time
import uuid
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from lab.policy import safe_for_auto_merge, is_blocked, within_allowlist

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / ".lab-run.lock"

def load_settings() -> dict:
    return json.loads((ROOT / "config/settings.json").read_text())

def child_environment() -> dict[str, str]:
    # Do not expose arbitrary application secrets to agent or validation processes.
    names = {"PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "TMP", "LANG",
             "LC_ALL", "CODEX_HOME", "SYSTEMROOT"}
    return {key: value for key, value in os.environ.items() if key in names}


def run(command: list[str], cwd: Path | None = None, timeout: int = 600):
    environment = child_environment()
    if command[0] == "gh":
        for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST"):
            if key in os.environ:
                environment[key] = os.environ[key]
    return subprocess.run(command, cwd=cwd or ROOT, env=environment, text=True, capture_output=True,
                          timeout=timeout, check=False)

def git(*args: str, cwd: Path | None = None) -> str:
    result = run(["git", "--literal-pathspecs", "-c", "core.hooksPath=" + os.devnull, *args], cwd=cwd)
    if result.returncode:
        raise GitCommandError(result.returncode)
    return result.stdout.rstrip("\n")

class GitCommandError(RuntimeError):
    def __init__(self, exit_code: int):
        super().__init__("Git command failed; output omitted")
        self.exit_code = exit_code


def exception_category(exc: Exception) -> str:
    # Never use exception text, repr, args, or arbitrary exception class names.
    for kind, label in ((subprocess.TimeoutExpired, "timeout"),
                        (GitCommandError, "git_failure"),
                        (subprocess.CalledProcessError, "command_failure"),
                        (OSError, "io_failure"), (ValueError, "invalid_input")):
        if isinstance(exc, kind):
            return label
    return "unexpected_failure"


def safe_pr_url(output: str) -> str | None:
    candidate = output.strip()
    if re.fullmatch(r"https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/"
                    r"[A-Za-z0-9_.-]{1,100}/pull/[1-9][0-9]*", candidate):
        return candidate
    return None


class RunLog:
    """JSONL metadata only: no subprocess output, arguments, paths, or exception text."""
    STAGES = {"run", "worktree", "codex", "scope_check", "validation",
              "commit", "push", "pr_create", "auto_merge"}

    def __init__(self, log_dir: Path, task_id: str):
        log_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = uuid.uuid4().hex
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.path = log_dir / f"run-{stamp}-{self.run_id}.log"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.fchmod(fd, 0o600)
            self.stream = os.fdopen(fd, "w", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise
        # IDs are trusted policy metadata; omit malformed or oversized identifiers.
        self.task_id = task_id if re.fullmatch(r"[a-z][a-z0-9-]{0,79}", task_id) else "omitted"
        self.started = time.monotonic()
        self.stage = "run"
        self.failed = False
        self.failure_logged = False
        self.event("run", "started")

    def event(self, stage: str, outcome: str, *, duration: float = 0,
              exit_code: int | None = None, category: str | None = None,
              validation_index: int | None = None, pr_url: str | None = None) -> None:
        if stage not in self.STAGES or outcome not in {"started", "succeeded", "failed", "finished"}:
            raise ValueError("Unknown log event")
        record = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
                  "run_id": self.run_id, "task_id": self.task_id,
                  "stage": stage, "outcome": outcome, "duration_seconds": round(duration, 6)}
        if stage not in {"run", "scope_check"}:
            record["command_id"] = stage
        if type(exit_code) is int:
            record["exit_code"] = exit_code
        if category in {"timeout", "git_failure", "command_failure", "io_failure",
                        "invalid_input", "unexpected_failure"}:
            record["exception_category"] = category
            record["message"] = "Operation failed; sensitive details omitted."
        if type(validation_index) is int:
            record["validation_index"] = validation_index
        if pr_url and safe_pr_url(pr_url):
            record["pr_url"] = pr_url
        self.stream.write(json.dumps(record) + "\n")
        self.stream.flush()

    def call(self, stage: str, operation, *, validation_index: int | None = None):
        self.stage = stage
        self.failure_logged = False
        started = time.monotonic()
        self.event(stage, "started", validation_index=validation_index)
        try:
            result = operation()
        except Exception as exc:
            self.failed = True
            self.failure_logged = True
            self.event(stage, "failed", duration=time.monotonic() - started,
                       exit_code=(exc.exit_code if isinstance(exc, GitCommandError) else
                                  exc.returncode if isinstance(exc, subprocess.CalledProcessError) else None),
                       category=exception_category(exc), validation_index=validation_index)
            raise
        code = result.returncode if isinstance(result, subprocess.CompletedProcess) else 0
        if code:
            self.failed = True
        self.event(stage, "failed" if code else "succeeded",
                   duration=time.monotonic() - started, exit_code=code,
                   validation_index=validation_index,
                   pr_url=safe_pr_url(result.stdout) if stage == "pr_create" and not code else None)
        return result

    def failure(self, exc: Exception) -> None:
        self.failed = True
        if not self.failure_logged:
            self.event(self.stage, "failed", category=exception_category(exc))

    def close(self) -> None:
        try:
            self.event("run", "failed" if self.failed else "finished",
                       duration=time.monotonic() - self.started)
        finally:
            self.stream.close()


def acquire_lock() -> bool:
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(str(os.getpid()))
        return True
    except FileExistsError:
        return False

def release_lock() -> None:
    LOCK.unlink(missing_ok=True)

def load_state() -> dict:
    path = ROOT / ".lab-state.json"
    return json.loads(path.read_text()) if path.exists() else {}


def select_task(tasks: list[dict], states: dict) -> dict | None:
    """Select automatic work; runtime state cannot override manual-only policy."""
    return next((task for task in tasks
                 if not task.get("manual_only", False)
                 and states.get(task["id"], {}).get(
                     "status", task.get("status", "todo")) == "todo"), None)


def update_task(task_file: Path, tasks: list[dict], task_id: str, state: str) -> None:
    # task_file and tasks are trusted input only; never rewrite the backlog.
    states = load_state()
    states[task_id] = {"status": state, "last_run_utc": datetime.now(timezone.utc).isoformat()}
    path = ROOT / ".lab-state.json"
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(states, stream, indent=2)
        stream.write("\n")
    os.replace(temporary, path)


def count_diff_lines(stat: str) -> int:
    total = 0
    for line in stat.splitlines():
        added, deleted, _ = line.split("\t", 2)
        if not added.isdecimal() or not deleted.isdecimal():
            raise ValueError("Binary or invalid diff cannot be auto-merged")
        total += int(added) + int(deleted)
    return total


def changed_paths_at(worktree: Path, base: str) -> list[str]:
    # Disable rename detection so both source and destination are checked.
    changed = git("diff", "--no-renames", "--name-only", "-z", base, cwd=worktree)
    untracked = git("ls-files", "--others", "--exclude-standard", "-z", cwd=worktree)
    return sorted(set(filter(None, changed.split("\0") + untracked.split("\0"))))


def check_paths(worktree: Path, paths: list[str], allowed: list[str]) -> None:
    for path in paths:
        file = worktree / path
        if (is_blocked(path) or not within_allowlist(path, allowed)
                or file.is_symlink() or not file.resolve().is_relative_to(worktree.resolve())):
            raise ValueError(f"Unsafe or out-of-scope path: {path}")


def codex_command(settings: dict, worktree: Path) -> list[str]:
    command = [settings["codex_command"], "--ask-for-approval", "never", "exec",
               "--sandbox", "workspace-write", "--cd", str(worktree)]
    if settings.get("codex_model"):
        command += ["--model", settings["codex_model"]]
    return command + ["-"]

def daily_runs(log_dir: Path) -> int:
    today = datetime.now().strftime("%Y%m%d")
    return len(list(log_dir.glob(f"run-{today}*.log"))) if log_dir.exists() else 0

def run_once() -> int:
    settings = load_settings()
    log_dir = ROOT / settings["log_dir"]
    if not acquire_lock():
        print("Another run is active; exiting.")
        return 2
    worktree = None
    task = None
    log = None
    try:
        if settings.get("skip_if_dirty", True) and git("status", "--porcelain"):
            print("Repository is dirty. Commit/stash changes before automation.")
            return 2
        if daily_runs(log_dir) >= int(settings["max_runs_per_day"]):
            print("Daily run limit reached.")
            return 0

        task_file = ROOT / settings["task_file"]
        tasks = json.loads(task_file.read_text())
        states = load_state()
        task = select_task(tasks, states)
        if not task:
            print("No pending tasks.")
            return 0

        task_id = task["id"]
        log = RunLog(log_dir, task_id)
        safe_id = "".join(c.lower() if c.isalnum() else "-" for c in task_id).strip("-")
        branch = f'{settings["branch_prefix"]}/{safe_id}-{datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:8]}'
        worktree_root = (ROOT / settings["worktree_dir"]).resolve()
        worktree_root.mkdir(parents=True, exist_ok=True)
        if not safe_id:
            raise ValueError("Task ID must contain letters or digits")
        worktree = worktree_root / f"{safe_id}-{uuid.uuid4().hex[:12]}"
        base = git("rev-parse", "--verify", settings["base_branch"] + "^{commit}")
        update_task(task_file, tasks, task_id, "running")
        log.call("worktree", lambda: git("worktree", "add", "-b", branch, str(worktree), base))

        prompt = (ROOT / "prompts/implement-task.md").read_text()
        prompt = prompt.replace("{{TASK_JSON}}", json.dumps(task, indent=2))
        codex_cmd = codex_command(settings, worktree)
        codex = log.call("codex", lambda: subprocess.run(
            codex_cmd, cwd=worktree, input=prompt, text=True, capture_output=True,
            timeout=int(settings["codex_timeout_minutes"]) * 60, check=False,
            env=child_environment()
        ))
        if codex.returncode:
            update_task(task_file, tasks, task_id, "blocked")
            print("Codex failed; inspect logs/.")
            return 1

        log.stage = "scope_check"
        if git("rev-parse", "HEAD", cwd=worktree) != base:
            raise ValueError("Agent changed HEAD; manual review required")
        if git("symbolic-ref", "--short", "HEAD", cwd=worktree) != branch:
            raise ValueError("Worktree branch changed; manual review required")
        git("reset", "--mixed", base, cwd=worktree)
        changed_paths = changed_paths_at(worktree, base)
        if not changed_paths:
            update_task(task_file, tasks, task_id, "done")
            print("No changes produced.")
            return 0

        log.call("scope_check", lambda: check_paths(worktree, changed_paths, task.get("allowed_paths", [])))

        for index, command in enumerate(task.get("validation", []), start=1):
            log.stage = "validation"
            if not isinstance(command, list) or not command or not all(isinstance(arg, str) for arg in command):
                raise ValueError("Validation commands must be nonempty argument arrays")
            result = log.call("validation", lambda: run(command, cwd=worktree, timeout=900),
                              validation_index=index)
            if result.returncode:
                update_task(task_file, tasks, task_id, "needs_review")
                print("Validation failed; no PR created.")
                return 1

        log.stage = "scope_check"
        if git("rev-parse", "HEAD", cwd=worktree) != base:
            raise ValueError("Validation changed HEAD")
        if git("symbolic-ref", "--short", "HEAD", cwd=worktree) != branch:
            raise ValueError("Worktree branch changed; manual review required")
        git("reset", "--mixed", base, cwd=worktree)
        changed_paths = changed_paths_at(worktree, base)
        log.call("scope_check", lambda: check_paths(worktree, changed_paths, task.get("allowed_paths", [])))
        if not changed_paths:
            update_task(task_file, tasks, task_id, "done")
            print("No changes remain after validation.")
            return 0
        log.stage = "commit"
        git("add", "--", *changed_paths, cwd=worktree)
        stat = git("diff", "--cached", "--no-renames", "--numstat", base, cwd=worktree)
        try:
            changed_lines = count_diff_lines(stat)
        except ValueError:
            changed_lines = int(settings["max_diff_lines"]) + 1

        entries = git("ls-files", "--stage", "-z", cwd=worktree).split("\0")
        if any(entry.startswith("160000 ") for entry in entries):
            raise ValueError("Submodules require manual review")
        log.call("commit", lambda: git("commit", "-m", f"chore(ai-lab): {task['title']}", cwd=worktree))
        log.call("push", lambda: git("push", "-u", "origin", branch, cwd=worktree))

        if not settings.get("create_prs", True):
            update_task(task_file, tasks, task_id, "pr_not_created")
            print(f"Branch pushed: {branch}")
            return 0

        body = (f"## Summary\n{task['description']}\n\n"
                f"## Checks\n- Codex completed\n- Trusted validation passed\n"
                f"- Changed paths checked against task allowlist\n\n"
                f"Declared risk: `{task['risk']}`\n\n"
                "Generated by AI Engineering Lab. Inspect the diff before merging.")
        pr = log.call("pr_create", lambda: run(["gh", "pr", "create", "--base", settings["base_branch"],
                  "--head", branch, "--title", task["title"], "--body", body],
                 cwd=worktree, timeout=120))
        if pr.returncode:
            update_task(task_file, tasks, task_id, "pr_failed")
            print("Branch pushed, but PR creation failed.")
            return 1

        pr_url = safe_pr_url(pr.stdout)
        if pr_url is None:
            update_task(task_file, tasks, task_id, "pr_open")
            print("PR command succeeded; URL omitted as untrusted. Inspect GitHub manually.")
            return 0
        head = git("rev-parse", "HEAD", cwd=worktree)
        eligible, reason = safe_for_auto_merge(
            task, changed_paths, changed_lines,
            int(settings["max_changed_files"]), int(settings["max_diff_lines"])
        )
        if eligible and settings.get("auto_merge_low_risk", False):
            merge = log.call("auto_merge", lambda: run(["gh", "pr", "merge", "--auto", "--squash", "--match-head-commit", head, pr_url],
                        cwd=worktree, timeout=120))
            if merge.returncode:
                update_task(task_file, tasks, task_id, "pr_open")
                print(f"PR opened for review: {pr_url}")
            else:
                update_task(task_file, tasks, task_id, "auto_merge_queued")
                print(f"PR opened; auto-merge queued pending GitHub rules: {pr_url}")
        else:
            update_task(task_file, tasks, task_id, "pr_open")
            review_reason = reason if settings.get("auto_merge_low_risk", False) else "auto-merge disabled"
            print(f"PR opened for review ({review_reason}): {pr_url}")
        return 0

    except subprocess.TimeoutExpired as exc:
        if log:
            log.failure(exc)
        if task:
            update_task(task_file, tasks, task["id"], "needs_review")
        print("Command timed out. Inspect logs and worktree.")
        return 1
    except Exception as exc:
        if log:
            log.failure(exc)
        if task:
            update_task(task_file, tasks, task["id"], "needs_review")
        print(f"Run failed safely ({exception_category(exc)}); inspect retained worktree.")
        return 1
    finally:
        # Keep worktrees for inspection. Remove them manually after reviewing PRs.
        try:
            if log:
                log.close()
        finally:
            release_lock()

def status() -> None:
    settings = load_settings()
    tasks = json.loads((ROOT / settings["task_file"]).read_text())
    counts = {}
    for task in tasks:
        state = load_state().get(task["id"], {}).get("status", task.get("status", "todo"))
        counts[state] = counts.get(state, 0) + 1
    print(f"Repository: {ROOT}")
    print(f"Tasks: {counts}")
    print(f"Runs today: {daily_runs(ROOT / settings['log_dir'])}/{settings['max_runs_per_day']}")
