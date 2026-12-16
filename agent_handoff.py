"""Universal multi-agent session continuity CLI and zero-dependency MCP server.

Keep Claude Code, Antigravity, Codex, Cursor, and ChatGPT synced on the exact
last commit, dirty files, test status, and next action across token limits.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys

__version__ = "0.1.0"

MARKER_START = "<!-- agent-handoff:start -->"
MARKER_END = "<!-- agent-handoff:end -->"

UNIVERSAL_RESUME_PROMPT = (
    "Read AGENTS.md and STATE.md, verify git status against the recorded checkpoint, "
    "and continue directly from Exact Next Actions without restarting."
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")


def _run_git(repo_dir: Path, *args: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        return proc.returncode, proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def discover_git_repos(root: Path) -> list[Path]:
    """Return [root] if root is a git repo, else any immediate child git repos."""
    if (root / ".git").exists():
        return [root]
    repos = []
    try:
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and not child.name.startswith(".") and (child / ".git").exists():
                repos.append(child)
    except OSError:
        pass
    return repos


def inspect_repo(repo_dir: Path, root: Path) -> dict:
    """Inspect branch, HEAD commit, and dirty files for a single git repo."""
    rel = "." if repo_dir.resolve() == root.resolve() else repo_dir.name
    rc_b, branch = _run_git(repo_dir, "branch", "--show-current")
    if rc_b != 0 or not branch:
        _, branch = _run_git(repo_dir, "rev-parse", "--short", "HEAD")
        branch = f"detached@{branch}" if branch else "unknown"
    _, head = _run_git(repo_dir, "log", "-n", "1", "--format=%h %s")
    _, status_raw = _run_git(repo_dir, "status", "--porcelain")
    dirty_files = [line for line in status_raw.splitlines() if line.strip()]
    return {
        "repo": rel,
        "branch": branch,
        "head": head or "(no commits)",
        "dirty_count": len(dirty_files),
        "dirty_files": dirty_files[:20],
    }


def collect_workspace_state(root: Path) -> dict:
    repos = discover_git_repos(root)
    return {
        "root": str(root.resolve()),
        "captured_at": _now_iso(),
        "repos": [inspect_repo(r, root) for r in repos],
    }


def _instruction_block() -> str:
    return (
        f"{MARKER_START}\n"
        "## Multi-Agent Handoff Protocol (`agent-handoff`)\n\n"
        "This workspace is shared across AI coding agents (Claude Code, Antigravity, Codex, Cursor, ChatGPT).\n\n"
        "1. **On session start:** Read `STATE.md` first and run `agent-handoff verify` (or `git status -s`).\n"
        "2. **Never restart from Step 1:** Continue directly from **Exact Next Actions** in `STATE.md`.\n"
        "3. **Before stopping or hitting token limits:** Run `agent-handoff snapshot --agent <name> --note \"...\" --next \"...\"` "
        "so the next agent picks up seamlessly.\n"
        f"{MARKER_END}"
    )


def upsert_instruction_file(path: Path, title: str) -> str:
    """Create or safely update an agent instruction file using fenced markers."""
    block = _instruction_block()
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        pattern = re.compile(
            re.escape(MARKER_START) + r".*?" + re.escape(MARKER_END),
            flags=re.DOTALL,
        )
        if pattern.search(existing):
            updated = pattern.sub(block, existing, count=1)
            path.write_text(updated, encoding="utf-8")
            return "updated"
        sep = "\n\n" if existing.strip() else ""
        path.write_text(existing.rstrip() + sep + block + "\n", encoding="utf-8")
        return "appended"
    path.write_text(f"# {title}\n\n{block}\n", encoding="utf-8")
    return "created"


def _render_repo_table(repos: list[dict]) -> str:
    if not repos:
        return "_No git repositories detected in this workspace._"
    lines = [
        "| Repo | Branch | HEAD | Dirty Files |",
        "|---|---|---|---:|",
    ]
    for r in repos:
        head = r["head"].replace("|", "\\|")
        lines.append(f"| `{r['repo']}` | `{r['branch']}` | `{head}` | {r['dirty_count']} |")
    return "\n".join(lines)


def build_initial_state(root: Path, goal: str, next_action: str, agent: str) -> str:
    ws = collect_workspace_state(root)
    table = _render_repo_table(ws["repos"])
    return (
        "# Live Execution State (`STATE.md`)\n\n"
        "> Managed by [`agent-handoff`](https://github.com/ab069/agent-handoff). "
        "Every agent MUST read this file first and update it before stopping.\n\n"
        "## Current Checkpoint\n\n"
        f"- **Updated:** {ws['captured_at']}\n"
        f"- **Last Agent:** {agent}\n"
        f"- **Goal:** {goal}\n\n"
        "## Exact Next Actions\n\n"
        f"1. {next_action}\n\n"
        "## Git Snapshot\n\n"
        f"{table}\n\n"
        "## Handoff Log\n\n"
        f"### {ws['captured_at']} · {agent}\n"
        f"- Initialized multi-agent continuity state.\n"
        f"- **Next:** {next_action}\n"
    )


def cmd_init(root: Path, goal: str, next_action: str, agent: str, targets: list[str]) -> dict:
    state_path = root / "STATE.md"
    actions = {}
    if not state_path.exists():
        state_path.write_text(build_initial_state(root, goal, next_action, agent), encoding="utf-8")
        actions["STATE.md"] = "created"
    else:
        actions["STATE.md"] = "kept-existing"

    file_titles = {
        "AGENTS.md": "Multi-Agent Workspace Instructions",
        "CLAUDE.md": "Claude Code Session Instructions",
        ".cursorrules": "Cursor Session Instructions",
    }
    for name in targets:
        title = file_titles.get(name, "Agent Session Instructions")
        actions[name] = upsert_instruction_file(root / name, title)

    return {
        "status": "ok",
        "root": str(root.resolve()),
        "files": actions,
        "resume_prompt": UNIVERSAL_RESUME_PROMPT,
    }


def cmd_snapshot(root: Path, agent: str, note: str, next_action: str | None) -> dict:
    state_path = root / "STATE.md"
    ws = collect_workspace_state(root)
    table = _render_repo_table(ws["repos"])

    if not state_path.exists():
        state_path.write_text(
            build_initial_state(root, "Active project", next_action or "Continue work", agent),
            encoding="utf-8",
        )

    text = state_path.read_text(encoding="utf-8")

    # Update Updated / Last Agent lines if present
    text = re.sub(r"(?m)^- \*\*Updated:\*\* .*$", f"- **Updated:** {ws['captured_at']}", text)
    text = re.sub(r"(?m)^- \*\*Last Agent:\*\* .*$", f"- **Last Agent:** {agent}", text)

    # Update Exact Next Actions if --next provided
    if next_action:
        next_section = f"## Exact Next Actions\n\n1. {next_action}\n\n"
        if "## Exact Next Actions" in text:
            text = re.sub(
                r"## Exact Next Actions\n.*?(?=\n## |\Z)",
                next_section.rstrip(),
                text,
                count=1,
                flags=re.DOTALL,
            )
        else:
            text += "\n" + next_section

    # Update Git Snapshot section
    git_section = f"## Git Snapshot\n\n{table}"
    if "## Git Snapshot" in text:
        text = re.sub(
            r"## Git Snapshot\n.*?(?=\n## |\Z)",
            git_section,
            text,
            count=1,
            flags=re.DOTALL,
        )
    else:
        text += "\n\n" + git_section + "\n"

    # Prepend log entry under ## Handoff Log
    dirty_summary = [
        f"`{r['repo']}` ({r['dirty_count']} dirty)"
        for r in ws["repos"]
        if r["dirty_count"] > 0
    ]
    entry_lines = [f"### {ws['captured_at']} · {agent}", f"- {note}"]
    if dirty_summary:
        entry_lines.append(f"- **Uncommitted changes:** {', '.join(dirty_summary)}")
    if next_action:
        entry_lines.append(f"- **Next:** {next_action}")
    entry = "\n".join(entry_lines) + "\n"

    if "## Handoff Log" in text:
        text = text.replace("## Handoff Log\n", f"## Handoff Log\n\n{entry}", 1)
    else:
        text += f"\n## Handoff Log\n\n{entry}"

    state_path.write_text(text, encoding="utf-8")
    return {
        "status": "ok",
        "captured_at": ws["captured_at"],
        "agent": agent,
        "repos": ws["repos"],
        "state_file": str(state_path.resolve()),
    }


def extract_next_actions(state_text: str) -> list[str]:
    match = re.search(r"## Exact Next Actions\n(.*?)(?=\n## |\Z)", state_text, flags=re.DOTALL)
    if not match:
        return []
    return [line.strip() for line in match.group(1).splitlines() if line.strip()]


def cmd_resume(root: Path) -> dict:
    state_path = root / "STATE.md"
    ws = collect_workspace_state(root)
    if not state_path.exists():
        return {
            "status": "missing",
            "message": "STATE.md not found. Run `agent-handoff init` first.",
            "repos": ws["repos"],
            "resume_prompt": UNIVERSAL_RESUME_PROMPT,
        }
    text = state_path.read_text(encoding="utf-8")
    return {
        "status": "ok",
        "state_file": str(state_path.resolve()),
        "next_actions": extract_next_actions(text),
        "repos": ws["repos"],
        "resume_prompt": UNIVERSAL_RESUME_PROMPT,
    }


def cmd_verify(root: Path) -> dict:
    """Check whether STATE.md reflects current git HEADs and dirty files."""
    state_path = root / "STATE.md"
    ws = collect_workspace_state(root)
    warnings = []
    if not state_path.exists():
        return {
            "status": "drift",
            "warnings": ["STATE.md does not exist. Run `agent-handoff init`."],
            "repos": ws["repos"],
        }
    text = state_path.read_text(encoding="utf-8")
    for r in ws["repos"]:
        short_sha = r["head"].split(" ", 1)[0]
        if short_sha and short_sha != "(no" and short_sha not in text:
            warnings.append(
                f"Repo `{r['repo']}` HEAD `{short_sha}` is not recorded in STATE.md (run `agent-handoff snapshot`)."
            )
        if r["dirty_count"] > 0 and r["repo"] not in text:
            warnings.append(
                f"Repo `{r['repo']}` has {r['dirty_count']} uncommitted file(s) not mentioned in STATE.md."
            )
    return {
        "status": "clean" if not warnings else "drift",
        "warnings": warnings,
        "repos": ws["repos"],
    }


# ---------------------------------------------------------------------------
# Zero-dependency JSON-RPC 2.0 stdio MCP server
# ---------------------------------------------------------------------------

MCP_TOOLS = [
    {
        "name": "get_handoff_state",
        "description": "Read STATE.md, Exact Next Actions, and live git status for the workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Workspace directory (default: cwd)"}
            },
        },
    },
    {
        "name": "record_handoff",
        "description": "Snapshot live git state and prepend a handoff entry to STATE.md.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Workspace directory (default: cwd)"},
                "agent": {"type": "string", "description": "Agent name (e.g. claude, antigravity, codex)"},
                "note": {"type": "string", "description": "Summary of what was completed"},
                "next_action": {"type": "string", "description": "Exact next step for the incoming agent"},
            },
            "required": ["agent", "note"],
        },
    },
    {
        "name": "verify_handoff",
        "description": "Check if STATE.md has drifted from live git HEAD commits or dirty files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Workspace directory (default: cwd)"}
            },
        },
    },
]


def handle_mcp_request(msg: dict, default_root: Path) -> dict | None:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-handoff", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        target_root = Path(args["root"]) if args.get("root") else default_root
        if name == "get_handoff_state":
            payload = cmd_resume(target_root)
        elif name == "record_handoff":
            payload = cmd_snapshot(
                target_root,
                agent=str(args.get("agent", "agent")),
                note=str(args.get("note", "Session checkpoint")),
                next_action=args.get("next_action"),
            )
        elif name == "verify_handoff":
            payload = cmd_verify(target_root)
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
            },
        }
    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_mcp(default_root: Path) -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_mcp_request(msg, default_root)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agent-handoff",
        description="Universal multi-agent session continuity CLI & MCP server.",
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="Workspace directory (default: .)")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Bootstrap STATE.md, AGENTS.md, CLAUDE.md, and .cursorrules")
    p_init.add_argument("--goal", default="Ship project milestones continuously across agents")
    p_init.add_argument("--next", dest="next_action", default="Inspect repository and start first task")
    p_init.add_argument("--agent", default="init")
    p_init.add_argument(
        "--targets",
        nargs="+",
        default=["AGENTS.md", "CLAUDE.md", ".cursorrules"],
        help="Agent instruction files to sync",
    )

    p_snap = sub.add_parser("snapshot", help="Record live git state and a handoff entry in STATE.md")
    p_snap.add_argument("--agent", required=True, help="Agent name (claude, antigravity, codex, cursor)")
    p_snap.add_argument("--note", required=True, help="What was completed or verified")
    p_snap.add_argument("--next", dest="next_action", default=None, help="Exact next action")

    sub.add_parser("resume", help="Print the 1-screen resume briefing and universal prompt")
    sub.add_parser("verify", help="Verify STATE.md matches live git HEADs and dirty files")
    sub.add_parser("mcp", help="Run zero-dependency stdio MCP server")

    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.command == "mcp":
        return serve_mcp(root)

    if args.command == "init":
        result = cmd_init(root, args.goal, args.next_action, args.agent, args.targets)
    elif args.command == "snapshot":
        result = cmd_snapshot(root, args.agent, args.note, args.next_action)
    elif args.command == "resume":
        result = cmd_resume(root)
    elif args.command == "verify":
        result = cmd_verify(root)
    else:
        return 2

    if args.json:
        print(json.dumps(result, indent=2))
    elif args.command == "init":
        print("Initialized multi-agent continuity:")
        for fname, action in result["files"].items():
            print(f"- {fname}: {action}")
        print(f"\nUniversal resume prompt:\n  {result['resume_prompt']}")
    elif args.command == "snapshot":
        print(f"Snapshot recorded in {result['state_file']} ({result['captured_at']} · {result['agent']}).")
    elif args.command == "resume":
        if result["status"] != "ok":
            print(result["message"], file=sys.stderr)
            return 1
        print("EXACT NEXT ACTIONS:")
        for line in result["next_actions"] or ["(none recorded)"]:
            print(f"  {line}")
        print("\nREPOS:")
        for r in result["repos"]:
            print(f"  - {r['repo']} [{r['branch']}] {r['head']} (dirty: {r['dirty_count']})")
        print(f"\nUNIVERSAL RESUME PROMPT:\n  {result['resume_prompt']}")
    elif args.command == "verify":
        if result["status"] == "clean":
            print("CLEAN: STATE.md matches live git state.")
            return 0
        print("DRIFT DETECTED:")
        for w in result["warnings"]:
            print(f"- {w}")
        return 1

    if args.command == "verify" and result["status"] != "clean":
        return 1
    if args.command == "resume" and result["status"] != "ok":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
