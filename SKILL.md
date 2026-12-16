---
name: agent-handoff
description: Universal multi-agent session continuity. Read STATE.md on start, verify live git drift, and snapshot exact progress + next actions before switching between Claude Code, Antigravity, Codex, Cursor, or ChatGPT.
---

# Agent Handoff Skill

Use this skill in any repository shared across multiple AI coding agents so work never restarts from Step 1 when a model hits its token limit.

## Boot Sequence (Start of Every Session)
1. Run `agent-handoff resume --json` (or read `STATE.md`).
2. Run `agent-handoff verify` to check if the previous agent left uncommitted files or unrecorded commits.
3. Continue directly from **Exact Next Actions**.

## Handoff Sequence (Before Stopping or Hitting Token Limits)
1. Run:
   ```bash
   agent-handoff snapshot --agent "<your-agent-name>" --note "<what you completed & verified>" --next "<exact next command or step>"
   ```
2. Confirm `agent-handoff verify` exits `0` (`CLEAN`).
