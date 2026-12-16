# agent-handoff

> Hit your token limit on Claude Code? Switch to Antigravity, Codex, Cursor, or ChatGPT **without restarting from Step 1**.

`agent-handoff` is a **zero-dependency** Python CLI, stdio **MCP server**, and **Agent Skill** that keeps every AI coding agent synced on the exact last commit, dirty files, and next action across single-repo and multi-repo workspaces.

## Why?

Every developer using multiple AI agents hits the same wall:
1. Claude Code gets 80% through a feature and hits its usage limit.
2. You open Antigravity, Codex, or Cursor.
3. The new agent misses uncommitted changes, repeats work, or restarts from Step 1.

`agent-handoff` fixes this with one live checkpoint file (`STATE.md`) and fenced instructions synced across `AGENTS.md`, `CLAUDE.md`, and `.cursorrules` (without overwriting your existing rules).

## Quickstart (Zero Dependencies · Python 3.10+)

Run directly with `uvx` (or `pip install git+https://github.com/ab069/agent-handoff.git`):

```bash
# 1. Bootstrap STATE.md, AGENTS.md, CLAUDE.md, and .cursorrules
uvx --from git+https://github.com/ab069/agent-handoff agent-handoff init \
  --goal "Ship v1 auth refactor" \
  --next "Finish OAuth callback tests"

# 2. Before switching agents (or hitting a token limit), record a live git snapshot
uvx --from git+https://github.com/ab069/agent-handoff agent-handoff snapshot \
  --agent claude \
  --note "Implemented callback handler; 14/14 unit tests pass" \
  --next "Run integration suite and open PR"

# 3. Verify STATE.md hasn't drifted from actual git HEAD / dirty files
uvx --from git+https://github.com/ab069/agent-handoff agent-handoff verify

# 4. Print a 1-screen resume briefing + copy-paste prompt for the next agent
uvx --from git+https://github.com/ab069/agent-handoff agent-handoff resume
```

## Universal Resume Prompt

Paste this 1 line into **Claude Code, Antigravity, Codex, Cursor, or ChatGPT** whenever you switch agents:

> `Read AGENTS.md and STATE.md, verify git status against the recorded checkpoint, and continue directly from Exact Next Actions without restarting.`

## Built-in MCP Server (`agent-handoff mcp`)

Expose `get_handoff_state`, `record_handoff`, and `verify_handoff` directly to any MCP-compatible agent (Claude Code, Cursor, Antigravity) with zero extra dependencies:

```json
{
  "mcpServers": {
    "agent-handoff": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/ab069/agent-handoff", "agent-handoff", "mcp"]
    }
  }
}
```

## Features

- **Zero dependencies:** Python 3.10+ standard library only (`git` on PATH).
- **Safe instruction sync:** Uses `<!-- agent-handoff:start -->` markers so existing `CLAUDE.md` / `AGENTS.md` / `.cursorrules` rules are never overwritten.
- **Multi-repo workspace support:** Works both inside a single git repo and in a parent workspace containing multiple repositories.
- **Drift detection (`verify`):** Exits `1` if a commit happened after the last snapshot or uncommitted files aren't documented.
- **Agent Skill included:** Ships with [`SKILL.md`](./SKILL.md).

## Tests

```bash
python -m unittest discover -v
```

## License

MIT
