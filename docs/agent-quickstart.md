# Start your internship search with InternHarness

I built InternHarness to help you find roles, decide what to build next, and prepare an application you can stand behind. A class project, a resume excerpt, or an empty story bank is enough to start.

## Install

The local agent tools support macOS and Linux, including Linux under WSL. Use Python 3.11 or newer.

```sh
git clone --single-branch --branch main --depth 1 https://github.com/arnoldokoye/internharness.git
cd internharness
python -m venv .venv
source .venv/bin/activate
python -m pip install ".[agent]"
mkdir -p ~/internharness-workspace
cd ~/internharness-workspace
```

Choose a dedicated private local workspace outside Git checkouts, public or web-serving directories, and cloud-synced folders. The commands below use the current directory explicitly so they work even if you have set `IH_HOME`. Without `--root`, setup uses `IH_HOME` or an existing workspace in this directory or an ancestor if available. Otherwise, it uses the current directory if empty or containing only InternHarness files. Setup prints the absolute workspace path and puts the project configuration and skills there.

## Set up your client

I provide these workspace adapters. I ran the full first session live with Claude Code 2.1.352 and Codex CLI 0.177.4 in December 2026. The other clients have the status **configuration documented**.

| Client | Setup command | Start intake in the workspace |
| --- | --- | --- |
| Claude Code | `ih --root "$PWD" setup --client claude` | Approve the project MCP server, then use `/ih-intake`. |
| Codex CLI | `ih --root "$PWD" setup --client codex` | Use `$ih-intake` or pick it from `/skills`. |
| Gemini (Antigravity) | `ih --root "$PWD" setup --client antigravity` | Open Antigravity in the workspace and ask to use the `ih-intake` skill. |

Gemini now runs through Antigravity for personal Google accounts. If you still use Gemini CLI through a work or school account, `ih --root "$PWD" setup --client gemini` sets that up instead.

Trust the workspace so Codex loads `.codex/config.toml`. Approve the save tools when Codex prompts to save your profile, story, plan, packet, or tracker entry.

## Your first session

1. Run `ih --root "$PWD" sync` in the workspace to download the public snapshot into `public-cache/`.
2. Open your client in that workspace and start intake. Pick Software Engineering, Data, or AI/ML and say how much time you can spend each week. Share one excerpt or skip it.
3. Read each pending claim word for word. If it is accurate, run the confirmation command shown during intake yourself. It includes the workspace path and proposal ID.
4. Ask for `ih-plan` to get a small next project or `ih-match` to see roles and what eligibility details you still need to check. If you pick a role, `ih-tailor` builds a local draft, and `ih-apply` prefills the application in your own browser and stops before Submit (Claude Code fills it through the Claude in Chrome extension; Codex fills it through its Chrome extension in a background tab; Gemini/Antigravity writes a ready-to-paste prompt for Gemini in Chrome). You review every answer, check any consent boxes, and click Submit yourself.

## Privacy

Your profile, stories, plan, and tracker live in `profile.json`, `stories.json`, `plan.json`, and `tracker.jsonl` in your local workspace. Saved excerpts go in `sources/` and drafts in `packets/`. Student data you share through this workflow goes to the AI agent you choose and is never sent to InternHarness or its author. Your agent provider may process what you type, paste, or let the agent read through tool results under its own terms. InternHarness sync downloads public postings from GitHub. You can also use the local commands without a cloud model, starting with `ih --root "$PWD" intake --family swe` (or `data` or `ai_ml`). Run `ih --help` to see the rest.
