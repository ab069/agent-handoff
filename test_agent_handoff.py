import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import agent_handoff as ah

HERE = Path(__file__).resolve().parent


def init_git_repo(path: Path) -> None:
    subprocess.run(["git", "init"], cwd=str(path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(path), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(path), check=True, capture_output=True)
    (path / "app.py").write_text("print('v1')\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=str(path), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=str(path), check=True, capture_output=True)


class AgentHandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agent-handoff-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(HERE / "agent_handoff.py"), "--root", str(self.root), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_init_creates_files_and_preserves_existing_rules(self):
        init_git_repo(self.root)
        (self.root / "CLAUDE.md").write_text("# My Custom Rule\nAlways use pytest.\n", encoding="utf-8")

        out = self.run_cli("--json", "init", "--goal", "Ship v1", "--next", "Write tests", "--agent", "claude")
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(data["files"]["STATE.md"], "created")
        self.assertEqual(data["files"]["CLAUDE.md"], "appended")
        self.assertEqual(data["files"]["AGENTS.md"], "created")
        self.assertEqual(data["files"][".cursorrules"], "created")

        claude_text = (self.root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("Always use pytest.", claude_text)
        self.assertIn(ah.MARKER_START, claude_text)

        # Idempotent re-run updates fenced block without duplicating
        out2 = self.run_cli("--json", "init")
        self.assertEqual(out2.returncode, 0, out2.stderr)
        data2 = json.loads(out2.stdout)
        self.assertEqual(data2["files"]["STATE.md"], "kept-existing")
        self.assertEqual(data2["files"]["CLAUDE.md"], "updated")
        self.assertEqual((self.root / "CLAUDE.md").read_text(encoding="utf-8").count(ah.MARKER_START), 1)

    def test_snapshot_verify_drift_and_resume(self):
        init_git_repo(self.root)
        self.assertEqual(self.run_cli("init", "--next", "Start step 1").returncode, 0)

        # Verify is clean right after init
        v1 = self.run_cli("--json", "verify")
        self.assertEqual(v1.returncode, 0, v1.stdout + v1.stderr)
        self.assertEqual(json.loads(v1.stdout)["status"], "clean")

        # Make a new commit without snapshotting -> verify detects drift (exit 1)
        (self.root / "app.py").write_text("print('v2')\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-am", "feat: v2"], cwd=str(self.root), check=True, capture_output=True)
        v2 = self.run_cli("--json", "verify")
        self.assertEqual(v2.returncode, 1, v2.stdout)
        self.assertEqual(json.loads(v2.stdout)["status"], "drift")

        # Snapshot records new HEAD and updates Exact Next Actions
        snap = self.run_cli(
            "--json", "snapshot",
            "--agent", "claude",
            "--note", "Shipped v2 before hitting token limit",
            "--next", "Run integration tests and open PR",
        )
        self.assertEqual(snap.returncode, 0, snap.stderr)

        # Verify is clean again
        v3 = self.run_cli("--json", "verify")
        self.assertEqual(v3.returncode, 0, v3.stdout)
        self.assertEqual(json.loads(v3.stdout)["status"], "clean")

        # Resume prints the updated next action
        res = self.run_cli("--json", "resume")
        self.assertEqual(res.returncode, 0, res.stderr)
        res_data = json.loads(res.stdout)
        self.assertTrue(any("Run integration tests and open PR" in line for line in res_data["next_actions"]))

    def test_multi_repo_workspace_discovery(self):
        repo_a = self.root / "backend"
        repo_b = self.root / "frontend"
        repo_a.mkdir()
        repo_b.mkdir()
        init_git_repo(repo_a)
        init_git_repo(repo_b)

        ws = ah.collect_workspace_state(self.root)
        self.assertEqual([r["repo"] for r in ws["repos"]], ["backend", "frontend"])

    def test_mcp_protocol_handlers(self):
        init_git_repo(self.root)
        ah.cmd_init(self.root, "Test MCP", "Step A", "claude", ["AGENTS.md"])

        init_resp = ah.handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, self.root)
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "agent-handoff")

        tools_resp = ah.handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, self.root)
        names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertEqual(names, ["get_handoff_state", "record_handoff", "verify_handoff"])

        rec_resp = ah.handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "record_handoff",
                    "arguments": {
                        "agent": "antigravity",
                        "note": "Completed MCP test",
                        "next_action": "Publish v0.1.0",
                    },
                },
            },
            self.root,
        )
        payload = json.loads(rec_resp["result"]["content"][0]["text"])
        self.assertEqual(payload["status"], "ok")

        get_resp = ah.handle_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_handoff_state", "arguments": {}},
            },
            self.root,
        )
        state = json.loads(get_resp["result"]["content"][0]["text"])
        self.assertTrue(any("Publish v0.1.0" in line for line in state["next_actions"]))


if __name__ == "__main__":
    unittest.main()
