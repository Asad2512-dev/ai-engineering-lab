# Security model

- Authenticate Codex with `codex login` and GitHub CLI with `gh auth login`.
- Never store tokens in the repository, prompts, or logs.
- The agent runs with `codex --ask-for-approval never exec --sandbox workspace-write`
  inside a dedicated Git worktree.
- Do not replace this with `--yolo` or `danger-full-access` for unattended runs.
- The runner checks every changed path against the task allowlist before commit.
  This is defense in depth, not a substitute for code review.
- Use branch protection and required CI checks on `main`.
- Auto-merge is requested only for narrowly scoped low-risk tasks.
- Keep auto-merge off for dependencies, workflows, auth, security, migrations,
  deployment, destructive operations, and broad refactors.
- Review initial PRs manually and inspect logs/worktrees after failures.

The path gate prevents publication outside scope; it does not prevent the agent
from reading files or modifying files before the gate runs. Sandbox behavior and
user Codex configuration still matter. HOME and CODEX_HOME remain available for
Codex authentication; credential files, configured integrations, Git metadata,
and trusted validation code are not isolated by this Python runner. Use a
separate OS account/container for stronger isolation. Do not put secrets in task
descriptions or repository files.

Child environments use a small allowlist. GH_TOKEN/GITHUB_TOKEN/GH_HOST are
forwarded only to gh; arbitrary environment variables (including application
secrets and OPENAI_API_KEY) are not inherited. Use Codex login authentication.
Agent and validation stdout/stderr are not persisted. Local logs and state are
created with owner-only permissions. Trusted validation commands are argument
arrays run without a shell; their code still executes with the user's privileges.
Git hooks are disabled for orchestrated Git commands. No content-based secret
scanner is included: a secret pasted into an allowed document can still be
published. Review diffs and use GitHub secret scanning.

Each selected task attempt gets one exclusive, uniquely named `0600` JSONL file
in the configured log directory. Events contain UTC timestamps, a run ID,
validated task IDs from trusted policy, fixed execution-stage/command identifiers,
validation indices, exit codes, monotonic durations, and fixed exception categories
and messages. Command arguments, environment values, filesystem paths, tracebacks,
and exception text are omitted. No diagnostic excerpts are retained. Git push and
PR creation outcomes are recorded without their raw output. Only canonical
`https://github.com/OWNER/REPO/pull/NUMBER` URLs are retained; URLs with credentials,
queries, fragments, extra text, or other hosts are omitted and are not used for
auto-merge. Task IDs and repository/owner names must never contain secrets.
Early exits for locks, dirty repositories, daily caps, or no eligible tasks do not
create attempt logs or consume another daily slot. A log write failure stops
execution and the runner still releases its lock; it cannot guarantee that the
failure itself is recorded when storage is unavailable.

If explicitly enabled later, gh --auto can merge immediately when GitHub's
requirements are already satisfied. It does not itself guarantee a review or a
waiting period. Configure branch protection and required checks first. Merge
requests are pinned to the expected head SHA and never use --admin.
