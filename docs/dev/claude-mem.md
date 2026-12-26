# claude-mem: memory across Claude Code sessions (optional)

claude-mem is a third-party Claude Code plugin (GitHub `thedotmack/claude-mem`, license stated as Apache 2.0). It records what happens in each Claude Code session, summarizes it, and gives the next session a short index of past work, with search tools to fetch details. Spec 007, FR-741 and FR-742.

It is developer tooling only. The FWA Detection Agent does not use it.

## How it works
- **Hooks** in Claude Code send each tool call to a local worker service (run by Bun).
- An **observer** model turns that activity into short observations and a session summary.
- Data is stored in SQLite at `~/.claude-mem/claude-mem.db` on your machine. Settings are in `~/.claude-mem/settings.json`, logs in `~/.claude-mem/logs/`.
- At the start of a session, Claude gets a compact index. Details come from its MCP tools `search`, `timeline` and `get_observations`.

Its skills (for example `mem-search`) need the worker and MCP server, so they are not copied into `.claude/skills/`. The committed `.claude/settings.json` only lists the plugin's marketplace (`thedotmack`). It does not turn the plugin on: each developer decides, after the privacy steps below.

## Requirements
- Node.js 20.19+ (20.x) or 22.12+.
- Bun 1.2.16+ (the installer adds it if missing).
- Claude Code 2.1.139 or later.

On Windows the launcher goes to `%LOCALAPPDATA%\claude-mem\bin\`. Restart the terminal or VS Code after installing so the new PATH is picked up.

## Install (each developer, once)
Run these inside Claude Code. Claude can't run `/plugin` commands for you.

```
/plugin marketplace add thedotmack/claude-mem
/plugin install claude-mem@thedotmack
```

Then restart Claude Code. If something looks wrong, run `npx claude-mem doctor`.

`/plugin` works in the Claude Code CLI (`claude` in a terminal), not in the VS Code extension. Instead of `/plugin install`, you can turn it on for this repo only by adding this to your own, uncommitted `.claude/settings.local.json`:

```json
{ "enabledPlugins": { "claude-mem@thedotmack": true } }
```

Never add `enabledPlugins` to the committed `.claude/settings.json` (spec 007, FR-741).

## Privacy settings to use for this repo
1. **Observer model:** choose your existing Claude plan (`--provider claude`) or the local host observer (`--provider host`). Both need no new API key. Don't use a third-party key provider.
2. **No online account or Cloud Sync:** set `CLAUDE_MEM_ONLINE_OPTIN=false` in your shell profile, and skip the email prompt (press Enter).
3. **Telemetry off:** run `npx claude-mem telemetry disable`. Anonymous usage analytics are on by default.
4. **Private text:** wrap anything you don't want stored in `<private>...</private>`. It is removed before storage and search.
5. **Screenshots:** turn off "Keep images" in its settings if you don't need them.

## Rules
- This repo holds synthetic data only, so session activity is safe to store. **Do not enable claude-mem in a repo that holds PHI, member data or client data.** The observer model reads tool inputs and outputs.
- Have someone check the license and the vendor's terms before company-wide use. This page is not legal or compliance advice.
- Claude Code's own memory (`CLAUDE.md` and the project memory folder) still works without the plugin.

## Check it works
- A new session shows a claude-mem context block at the start.
- `npx claude-mem status` shows the worker and its port.
- To remove it: `/plugin uninstall claude-mem@thedotmack`, then delete `~/.claude-mem/` if you want the data gone.
