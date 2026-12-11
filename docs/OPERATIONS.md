# Operations

Commands:

```bash
python -m lab doctor
python -m lab status
python -m lab run-once
```

Inspect local logs under `logs/`. Worktrees are retained for diagnosis.

List worktrees:

```bash
git worktree list
```

Remove an abandoned worktree only after checking its branch and changes:

```bash
git worktree remove /path/to/worktree
```

Execution statuses are stored in ignored `.lab-state.json`, keyed by task ID.
The backlog remains unchanged during runs; its initial status defaults to `todo`.
Runtime statuses include `running`, `blocked`, `needs_review`, `pr_failed`,
`pr_open`, `auto_merge_queued`, `pr_not_created`, and `done`. Status is local and
is not automatically reconciled with GitHub when a PR is merged or closed.

After inspecting a failed run, recover its existing branch/PR manually rather
than rerunning blindly. PR failures can occur after the remote operation succeeds;
check GitHub before retrying. To explicitly retry implementation, stop all runs
and set only that task's runtime status to `todo` (or remove its runtime entry).
Never delete the entire state file unless every task should become eligible again.
Do not reuse task IDs for different tasks.

Every attempt gets a unique branch and worktree path. Nothing is recursively
deleted on retry. Worktree paths and branches are recorded in local run logs.
Successful and failed worktrees are retained; remove them with `git worktree
remove` after inspection. Delete local/remote branches separately when appropriate.
If worktree creation fails partway, inspect `git worktree list` and branches;
use `git worktree prune` only for missing worktrees. Do not remove a live tree
with a filesystem deletion command.

A hard crash can leave `.lab-run.lock` and a `running` status. Confirm the PID
in the lock is no longer alive and no child commands are still running before
removing the lock or resetting status. Timeouts stop the direct command but do
not guarantee all descendant processes have exited. Recovery is deliberately
manual to avoid deleting changes or duplicating remote actions.

The base branch is resolved to a fixed local commit for each attempt. Fetch and
update it manually before execution; the runner does not synchronize it with
origin. `create_prs=false` still commits and pushes a branch. File/line limits
control auto-merge eligibility, not whether a review PR can be opened. Binary
changes are never eligible for auto-merge. Submodules require manual handling.

The scheduler installer must be invoked explicitly; generating/testing its plist
does not load it. It uses Monday–Friday at 10:15 local time, escapes XML paths,
and supplies common Homebrew executable paths. Customize PATH for other installs.
Auto-merge is disabled in the supplied configuration.

