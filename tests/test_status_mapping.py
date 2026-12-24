import unittest
import json
import asyncio
import shutil
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock
from nova.bridge.task_dispatcher import TaskDispatcher

class TestStatusMapping(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_status_tasks")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.mock_client = MagicMock()
        self.dispatcher = TaskDispatcher(self.test_root, self.mock_client)

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def create_task(self, task_id, description="Test"):
        path = self.test_root / f"{task_id}.json"
        task = {
            "id": task_id,
            "description": description,
            "status": "pending",
            "approval_status": "approved",
            "created_at": "2023-01-01T00:00:00Z"
        }
        path.write_text(json.dumps(task))
        return path

    async def async_test_mapping_success(self):
        task_id = "test-1"
        self.create_task(task_id)
        self.mock_client.run_task = AsyncMock(return_value={"status": "success", "verdict": "allow"})
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "completed")

    async def async_test_mapping_completed(self):
        task_id = "test-2"
        self.create_task(task_id)
        self.mock_client.run_task = AsyncMock(return_value={"status": "completed", "verdict": "allow"})
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "completed")

    async def async_test_mapping_blocked(self):
        task_id = "test-3"
        self.create_task(task_id)
        self.mock_client.run_task = AsyncMock(return_value={"status": "failed", "verdict": "block"})
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "blocked")

    async def async_test_mapping_failed(self):
        task_id = "test-4"
        self.create_task(task_id)
        self.mock_client.run_task = AsyncMock(return_value={"status": "error", "verdict": "allow"})
        result = await self.dispatcher.dispatch_task(task_id)
        self.assertEqual(result["status"], "failed")

    def test_run_mappings(self):
        async def run():
            await self.async_test_mapping_success()
            await self.async_test_mapping_completed()
            await self.async_test_mapping_blocked()
            await self.async_test_mapping_failed()
        asyncio.run(run())

if __name__ == "__main__":
    unittest.main()
