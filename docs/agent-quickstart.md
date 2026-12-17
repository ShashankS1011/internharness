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

Keep this workspace outside Git and cloud-synced folders. The commands below use the current directory explicitly so they work even if you have set `IH_HOME`. Without `--root`, setup uses `IH_HOME` or an existing workspace in this directory or an ancestor if available. Otherwise, it uses the current directory if empty or containing only InternHarness files. Setup prints the absolute workspace path and puts the project configuration and skills there.

## Set up your client

I provide these workspace adapters. Each has the status **configuration documented** here.

| Client | Setup command | Start intake in the workspace |
| --- | --- | --- |
| Claude Code | `ih --root "$PWD" setup --client claude` | Approve the project MCP server, then use `/ih-intake`. |
| Codex CLI | `ih --root "$PWD" setup --client codex` | Use `$ih-intake` or pick it from `/skills`. |
| Gemini CLI | `ih --root "$PWD" setup --client gemini` | Trust the workspace and ask to use the `ih-intake` skill. Use Gemini CLI with an account that has supported access. |
| Antigravity CLI | `ih --root "$PWD" setup --client antigravity` | For personal Google accounts, open Antigravity in the workspace and ask to use the `ih-intake` skill. |

Trust the workspace so Codex loads `.codex/config.toml`. Approve the save tools when Codex prompts to save your profile, story, plan, packet, or tracker entry.

## Your first session

1. Run `ih --root "$PWD" sync` in the workspace to download the public snapshot into `public-cache/`.
2. Open your client in that workspace and start intake. Pick Software Engineering, Data, or AI/ML and say how much time you can spend each week. Share one excerpt or skip it.
3. Read each pending claim word for word. If it is accurate, confirm it yourself from the workspace with `ih --root "$PWD" confirm "$proposal_id"` after setting `proposal_id` to the ID shown during intake.
4. Ask for `ih-plan` to get a small next project or `ih-match` to see roles and what eligibility details you still need to check. If you pick a role, `ih-tailor` builds a local draft. You review it and click Submit yourself.

## Privacy

Your profile, stories, plan, and tracker live in `profile.json`, `stories.json`, `plan.json`, and `tracker.jsonl` in your local workspace. Saved excerpts go in `sources/` and drafts in `packets/`. InternHarness sync downloads public postings from GitHub and uploads no personal files. Your agent vendor may process what you type, paste, or let the agent read through tool results, under that vendor's terms. For a workflow without a cloud model, use the local commands, starting with `ih --root "$PWD" intake --family swe` (or `data` or `ai_ml`). Run `ih --help` to see the rest.
