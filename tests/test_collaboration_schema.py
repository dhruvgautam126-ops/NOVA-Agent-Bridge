import unittest
import json
import asyncio
import shutil
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock
from datetime import datetime, timezone

# Add the project root to sys.path if needed
import sys
project_root = Path(__file__).parent.parent.resolve()
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from nova.bridge.task_dispatcher import TaskDispatcher
from mcp_server.server import nova_submit_task, nova_update_task

class TestCollaborationSchema(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_schema_tasks")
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

    def test_nova_submit_task_schema(self):
        """Test that nova_submit_task creates a task with all 10 fields."""
        description = "Test full schema"
        task = nova_submit_task(description)

        expected_fields = [
            "id", "description", "status", "architect_id", "developer_id",
            "executor_id", "context_files", "implementation_report",
            "approval_status", "created_at", "updated_at", "claimed_at", "completed_at"
        ]
        for field in expected_fields:
            self.assertIn(field, task)

        self.assertEqual(task["description"], description)
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["architect_id"], "claude")
        self.assertEqual(task["developer_id"], "claude")
        self.assertEqual(task["executor_id"], "cursorflow")
        self.assertEqual(task["context_files"], [])
        self.assertEqual(task["implementation_report"], "")
        self.assertEqual(task["approval_status"], "pending")
        self.assertIsNone(task["claimed_at"])
        self.assertIsNone(task["completed_at"])

    def test_nova_update_task(self):
        """Test that nova_update_task updates fields correctly."""
        task = nova_submit_task("Initial task")
        task_id = task["id"]

        updated = nova_update_task(
            task_id,
            status="completed",
            approval_status="approved",
            implementation_report="Done!"
        )

        self.assertEqual(updated["status"], "completed")
        self.assertEqual(updated["approval_status"], "approved")
        self.assertEqual(updated["implementation_report"], "Done!")
        self.assertGreater(updated["updated_at"], task["updated_at"])

    async def async_test_dispatcher_schema_updates(self):
        """Test that TaskDispatcher sets claimed_at and implementation_report."""
        description = "Dispatcher test"
        task = nova_submit_task(description)
        task_id = task["id"]
        # Approve task for execution
        nova_update_task(task_id, approval_status="approved")

        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success",
            "verdict": "allow",
            "markdown": "## Implementation Details\nChanged X to Y."
        })
        result = await self.dispatcher.dispatch_task(task_id)

        # Check task on disk
        task_path = self.test_root / f"{task_id}.json"
        saved_task = json.loads(task_path.read_text())

        self.assertEqual(saved_task["status"], "completed")
        self.assertIsNotNone(saved_task["claimed_at"])
        self.assertIsNotNone(saved_task["completed_at"])
        self.assertEqual(saved_task["implementation_report"], "## Implementation Details\nChanged X to Y.")

    async def async_test_backward_compatibility(self):
        """Test that TaskDispatcher works with old tasks lacking new fields."""
        task_id = "old-task-123"
        task_path = self.test_root / f"{task_id}.json"
        old_task = {
            "id": task_id,
            "description": "Old task description",
            "status": "pending",
            "created_at": "2023-01-01T00:00:00Z"
        }
        task_path.write_text(json.dumps(old_task))

        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success",
            "verdict": "allow",
            "summary": "Short summary"
        })

        result = await self.dispatcher.dispatch_task(task_id)

        self.assertEqual(result["status"], "blocked")
        self.assertIn("requires Architect approval", result["error"])

    def test_async_flows(self):
        async def run():
            await self.async_test_dispatcher_schema_updates()
            await self.async_test_backward_compatibility()
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
