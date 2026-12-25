import unittest
import json
import asyncio
import os
import shutil
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.task_validator import TaskValidator
from nova.bridge.cursorflow_client import CursorFlowClient

class TestNovaBridge(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_tasks")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.mock_client = MagicMock(spec=CursorFlowClient)
        self.validator = TaskValidator()
        self.dispatcher = TaskDispatcher(self.test_root, self.mock_client, self.validator)

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def create_mock_task(self, task_id: str, description: str, approval_status: str = "approved"):
        task = {
            "id": task_id,
            "description": description,
            "status": "pending",
            "approval_status": approval_status,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        path = self.test_root / f"{task_id}.json"
        path.write_text(json.dumps(task), encoding="utf-8")
        return task

    def test_validation_safe(self):
        is_valid, _ = self.validator.validate("Create a folder named project")
        self.assertTrue(is_valid)

    def test_validation_unsafe(self):
        is_valid, reason = self.validator.validate("Run powershell -command rm -rf /")
        self.assertFalse(is_valid)
        self.assertIn("restricted", reason)

    async def async_test_dispatch_success(self):
        task_id = "test-123"
        self.create_mock_task(task_id, "Simple task")

        # Mock CursorFlow response
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success",
            "summary": "Done",
            "verdict": "allow"
        })

        result = await self.dispatcher.dispatch_task(task_id)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["result"]["status"], "success")

        # Verify file persistence
        task_file = json.loads((self.test_root / f"{task_id}.json").read_text())
        self.assertEqual(task_file["status"], "completed")

    async def async_test_dispatch_rejected(self):
        task_id = "test-unsafe"
        self.create_mock_task(task_id, "powershell attack")

        result = await self.dispatcher.dispatch_task(task_id)

        self.assertEqual(result["status"], "rejected")
        self.assertIn("restricted", result["error"])

    async def async_test_dispatch_timeout_sim(self):
        task_id = "test-timeout"
        self.create_mock_task(task_id, "Slow task")

        self.mock_client.run_task = AsyncMock(side_effect=asyncio.TimeoutError("Timeout"))

        result = await self.dispatcher.dispatch_task(task_id)

        self.assertEqual(result["status"], "error")
        self.assertIn("Timeout", result["error"])

    def test_run_async_tests(self):
        async def run():
            await self.async_test_dispatch_success()
            await self.async_test_dispatch_rejected()
            await self.async_test_dispatch_timeout_sim()
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
