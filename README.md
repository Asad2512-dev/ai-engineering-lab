# AI Engineering Lab

A local-first, Codex-powered engineering lab. It selects one approved task from a maintained backlog, creates an isolated Git worktree, asks Codex to implement it, runs trusted checks, and opens a GitHub pull request. Low-risk changes may be queued for GitHub auto-merge; anything outside strict low-risk rules is left for human review.

This is for real engineering improvements—not artificial commits, backdated activity, fake issues, or achievement manipulation.

## Requirements

- Git
- Python 3.11+
- OpenAI Codex CLI, authenticated with `codex login`
- GitHub CLI, authenticated with `gh auth login`
- A GitHub repository containing this project

Codex CLI docs: https://learn.chatgpt.com/docs/cli  
GitHub CLI: https://cli.github.com/

## Quick start (macOS / Linux)

```bash
git clone https://github.com/YOUR_USERNAME/ai-engineering-lab.git
cd ai-engineering-lab
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
codex login
gh auth login
python -m lab doctor
python -m lab run-once
```

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.venv\\Scripts\\Activate.ps1
python -m pip install -e .
codex login
gh auth login
python -m lab doctor
python -m lab run-once
```

No API key is needed when Codex is authenticated through your ChatGPT account. Never commit credentials.

## Create the GitHub repository

Create an empty public repository named `ai-engineering-lab`, then:

```bash
git init
git add .
git commit -m "chore: initialize AI Engineering Lab"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/ai-engineering-lab.git
git push -u origin main
```

Or use `gh repo create ai-engineering-lab --public --source=. --remote=origin --push`.

## Configuration

Edit `config/settings.json` for the base branch, daily run cap, diff limits, worktree location, and auto-merge switch. Auto-merge ships disabled.

Edit `tasks/backlog.json` to add tasks. Each task includes an ID, description, risk, allowed paths, trusted validation commands, and auto-merge eligibility. Treat this file as trusted policy. Do not let the AI edit it.

## Local environment

`.env.example` contains empty credential values and is safe to commit. A local
`.env` is ignored by Git; never commit it or paste credential values into logs.

| Variable | Purpose | Manual configuration |
| --- | --- | --- |
| `OPENAI_API_KEY` | Optional credential for tools that use OpenAI API authentication. The current lab runner does not use or forward it to Codex. | Leave empty for this lab's documented login flow. Only configure it separately if an external tool requires API authentication. |

The application does **not** load `.env`: creating or editing it does not change
runtime configuration. No dotenv dependency is needed for the current setup.
Keep application settings in `config/settings.json`, and authenticate separately
with `codex login` and `gh auth login`.

For optional overrides, the runner reads these from the already exported process
environment, not from `.env`:

| Variable | Purpose |
| --- | --- |
| `GH_TOKEN` | Optional GitHub CLI authentication token; forwarded only to `gh`. |
| `GITHUB_TOKEN` | Alternative GitHub CLI authentication token; forwarded only to `gh`. |
| `GH_HOST` | Optional GitHub CLI hostname override; forwarded only to `gh`. |
| `CODEX_HOME` | Optional location for Codex configuration and authentication files. |

None of these overrides is required for the default CLI login setup. Standard
system variables such as `PATH`, `HOME`, locale, and temporary-directory settings
are inherited through the runner's environment allowlist; they do not need to be
added to `.env`. Scheduled processes have their own environment and do not source
this file. If automatic `.env` loading is introduced later, it should explicitly
limit which variables are accepted and preserve subprocess secret filtering.

## Safety model

A task is eligible for auto-merge only when:
1. Its declared risk is `low` and it is explicitly eligible.
2. Every changed file is within the task's path allowlist.
3. No blocked/sensitive path changed.
4. The diff is within configured file/line limits.
5. Every trusted validation command succeeds.
6. GitHub accepts `gh pr merge --auto`; branch protection and required checks still apply.

The publication gate rejects changes to `.github`, `.git`, `.env*`, credentials, task policy, runner, scripts, prompts, and security policy. Out-of-scope changes prevent PR creation. The runner never bypasses reviews or branch protection and never force-pushes.

## Recommended GitHub settings

- Enable **Allow auto-merge**.
- Protect `main`.
- Require the `CI` status check.
- Require conversation resolution.
- Disable force pushes to `main`.
- Enable Dependabot alerts and secret scanning where available.

## Schedule on macOS

After the first successful manual run, install the weekday schedule:

```bash
bash scripts/install-macos-schedule.sh
```

Default: weekdays at 10:15 AM local time. Your Mac must be awake and the user logged in. Edit the script before installation to change the schedule.

Uninstall:

```bash
launchctl bootout "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.loombyte.ai-engineering-lab.plist"
```

Linux cron example:

```cron
15 10 * * 1-5 cd /absolute/path/ai-engineering-lab && /absolute/path/ai-engineering-lab/.venv/bin/python -m lab run-once >> logs/cron.log 2>&1
```

Windows Task Scheduler:
- Program: `C:\path\to\ai-engineering-lab\.venv\Scripts\python.exe`
- Arguments: `-m lab run-once`
- Start in: repository root

## Commands

```bash
python -m lab doctor
python -m lab run-once
python -m lab status
```

Logs are stored locally in `logs/`. All worktrees are retained for inspection. Runtime statuses live in ignored `.lab-state.json`; execution never rewrites the backlog. See [operations](docs/OPERATIONS.md) for recovery and [security](docs/SECURITY.md) for isolation limitations.

## GitHub contributions

Meaningful merged PRs, reviews, issues, and accepted Discussion answers can contribute to your profile under GitHub's current rules. Commits must meet GitHub's contribution eligibility requirements. This tool does not fabricate activity or guarantee achievements.

- https://docs.github.com/en/account-and-profile/concepts/contributions-on-your-profile
- https://docs.github.com/en/account-and-profile/concepts/achievements
