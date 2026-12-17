# Start your internship search with InternHarness

I built InternHarness to help you find roles, decide what to build next, and prepare an application you can stand behind. A class project, a resume excerpt, or an empty story bank is enough to start.

## Install

From the InternHarness source checkout, with Python 3.11 or newer:

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install ".[agent]"
mkdir -p ~/internharness-workspace
cd ~/internharness-workspace
```

Keep this workspace outside Git and cloud-synced folders. Use the same workspace for setup, sync, and your agent session. If you set `IH_HOME` elsewhere, use `ih --root "$PWD" setup --client <client>` to select this workspace.

## Set up your client

I provide these workspace adapters. Each has the status **configuration documented** here.

| Client | Setup command | Start intake in the workspace |
| --- | --- | --- |
| Claude Code | `ih setup --client claude` | Approve the project MCP server, then use `/ih-intake`. |
| Codex CLI | `ih setup --client codex` | Trust the workspace, then use `$ih-intake` or pick it from `/skills`. |
| Gemini CLI | `ih setup --client gemini` | Trust the workspace and ask to use the `ih-intake` skill. Use Gemini CLI with an account that has supported access. |
| Antigravity CLI | `ih setup --client antigravity` | For personal Google accounts, open Antigravity in the workspace and ask to use the `ih-intake` skill. |

## Your first session

1. Run `ih sync` in the workspace to download the public snapshot. Use the explicit-root sync command printed by setup if you chose a separate workspace or set `IH_HOME`.
2. Open your client in that workspace and start intake. Pick Software Engineering, Data, or AI/ML and say how much time you can spend each week. Share one excerpt or skip it.
3. Review any pending claim word for word. If it is accurate, run the displayed `ih confirm <id>` command yourself in the same workspace. Use `ih --root <workspace> confirm <id>` if needed to select that folder.
4. Ask for `ih-plan` to get a small next project or `ih-match` to see roles and what eligibility details you still need to check. If you pick a role, `ih-tailor` builds a local draft. You review it and click Submit yourself.

## Privacy

Your profile, sources, stories, plan, drafts, and tracking files live in your local workspace. InternHarness sync downloads public postings from GitHub and uploads no personal files. Your agent vendor may process what you type, paste, or let the agent read through tool results, under that vendor's terms. For a workflow without a cloud model, use the local commands, starting with `ih intake --family swe` (or `data` or `ai_ml`). Run `ih --help` to see the rest.
