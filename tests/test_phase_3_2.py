import unittest
import json
import asyncio
import shutil
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock
from datetime import datetime, timezone

import sys
project_root = Path(__file__).parent.parent.resolve()
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from nova.bridge.task_dispatcher import TaskDispatcher
from mcp_server.server import nova_submit_task, nova_update_task

class TestApprovalWorkflow(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_approval_tasks")
        self.test_root.mkdir(parents=True, exist_ok=True)
        # Monkeypatch the TASKS path in mcp_server.server for testing
        import mcp_server.server
        self.original_tasks_path = mcp_server.server.TASKS
        mcp_server.server.TASKS = self.test_root

        # Register default agents for CV-1 authorization
        import mcp_server.server
        mcp_server.server.AGENT_REGISTRY.register_agent("claude", "developer", [])
        mcp_server.server.AGENT_REGISTRY.register_agent("chatgpt", "developer", [])

        self.mock_client = MagicMock()
        self.dispatcher = TaskDispatcher(self.test_root, self.mock_client)

    def tearDown(self):
        import mcp_server.server
        mcp_server.server.TASKS = self.original_tasks_path
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def test_approval_lifecycle(self):
        """Test the full approval lifecycle and review history."""
        task = nova_submit_task("Test approval")
        task_id = task["id"]
        self.assertEqual(task["approval_status"], "pending")
        self.assertEqual(task["review_history"], [])

        # Request changes
        updated = nova_update_task(
            task_id,
            approval_status="changes_requested",
            approval_comment="Add more detail"
        )
        self.assertEqual(updated["approval_status"], "changes_requested")
        self.assertEqual(len(updated["review_history"]), 1)
        self.assertEqual(updated["review_history"][0]["to"], "changes_requested")
        self.assertEqual(updated["review_history"][0]["comment"], "Add more detail")

        # Approve
        final = nova_update_task(
            task_id,
            approval_status="approved",
            approval_comment="Looks good now"
        )
        self.assertEqual(final["approval_status"], "approved")
        self.assertEqual(len(final["review_history"]), 2)
        self.assertEqual(final["review_history"][1]["to"], "approved")

    async def async_test_execution_blocked_unless_approved(self):
        """Test that dispatcher blocks tasks unless they are approved."""
        task = nova_submit_task("Unapproved task")
        task_id = task["id"]

        # 1. Pending (blocked)
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("requires Architect approval", result["error"])

        # 2. Changes Requested (blocked)
        nova_update_task(task_id, approval_status="changes_requested")
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "blocked")

        # 3. Approved (allowed)
        nova_update_task(task_id, approval_status="approved")
        self.mock_client.run_task = AsyncMock(return_value={"status": "success", "verdict": "allow"})
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "completed")

    async def async_test_context_file_validation(self):
        """Test context file path safety."""
        # 1. Valid relative path
        task = nova_submit_task("Context test", context_files=["src/main.py"])
        task_id = task["id"]
        nova_update_task(task_id, approval_status="approved")
        self.mock_client.run_task = AsyncMock(return_value={"status": "success", "verdict": "allow"})

        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "completed")

        # 2. Invalid traversal path
        task2 = nova_submit_task("Traversal test", context_files=["../../secret.txt"])
        task2_id = task2["id"]
        nova_update_task(task2_id, approval_status="approved")

        result2 = await self.dispatcher.dispatch_task(task2_id)
        self.assertEqual(result2["status"], "error")
        self.assertIn("traversal", result2["error"].lower())

    async def async_test_backward_compatibility(self):
        """Old tasks without approval_status should default to pending (blocked)."""
        task_id = "old-task"
        path = self.test_root / f"{task_id}.json"
        path.write_text(json.dumps({
            "id": task_id,
            "description": "Old task",
            "status": "pending"
        }))

        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "blocked")

    def test_all_async(self):
        async def run():
            await self.async_test_execution_blocked_unless_approved()
            await self.async_test_context_file_validation()
            await self.async_test_backward_compatibility()
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
