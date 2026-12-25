import unittest
import json
import asyncio
import shutil
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import sys
project_root = Path(__file__).parent.parent.resolve()
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from nova.execution_orchestrator import ExecutionOrchestrator
from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.task_validator import TaskValidator
from nova.bridge.cursorflow_client import CursorFlowClient


class TestExecutionOrchestrator(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_phase34")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.tasks_dir = self.test_root / "tasks"
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.agents_dir = self.test_root / "agents"
        self.agents_dir.mkdir(parents=True, exist_ok=True)

        self.agent_registry = AgentRegistry(self.agents_dir)
        self.agent_registry.register_agent("claude", "developer", ["python"])
        self.claim_manager = TaskClaimManager(self.tasks_dir)
        self.collab_manager = CollaborationManager(self.tasks_dir)

        self.mock_client = MagicMock(spec=CursorFlowClient)
        self.validator = TaskValidator()
        self.dispatcher = TaskDispatcher(self.tasks_dir, self.mock_client, self.validator)

        self.orchestrator = ExecutionOrchestrator(
            tasks_dir=self.tasks_dir,
            agent_registry=self.agent_registry,
            claim_manager=self.claim_manager,
            collab_manager=self.collab_manager,
            task_dispatcher=self.dispatcher,
            max_retries=1
        )

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def _create_task(self, task_id, approval_status="approved", status="pending", dependencies=None):
        task = {
            "id": task_id,
            "description": f"Task {task_id}",
            "status": status,
            "approval_status": approval_status,
            "dependencies": dependencies or [],
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        (self.tasks_dir / f"{task_id}.json").write_text(json.dumps(task))
        return task_id

    def test_execute_task_success(self):
        self._create_task("task-1")
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })

        result = asyncio.run(self.orchestrator.execute_task("task-1"))
        self.assertEqual(result["status"], "completed")

        # Verify task updated
        task = json.loads((self.tasks_dir / "task-1.json").read_text())
        self.assertEqual(task["status"], "completed")

    def test_execute_blocked_no_approval(self):
        self._create_task("task-2", approval_status="pending")
        result = asyncio.run(self.orchestrator.execute_task("task-2"))
        self.assertEqual(result["status"], "blocked")

    def test_execute_task_not_found(self):
        result = asyncio.run(self.orchestrator.execute_task("nonexistent"))
        self.assertEqual(result["status"], "error")

    def test_duplicate_execution_prevented(self):
        self._create_task("task-3", status="completed")
        result = asyncio.run(self.orchestrator.execute_task("task-3"))
        self.assertEqual(result["status"], "duplicate")

    def test_dependency_not_met(self):
        self._create_task("dep-pending", status="pending", approval_status="approved")
        self._create_task("task-4", dependencies=["dep-pending"])
        result = asyncio.run(self.orchestrator.execute_task("task-4"))
        self.assertEqual(result["status"], "blocked")

    def test_dependency_met(self):
        self._create_task("dep-done", status="completed", approval_status="approved")
        self._create_task("task-5", dependencies=["dep-done"])
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })
        result = asyncio.run(self.orchestrator.execute_task("task-5"))
        self.assertEqual(result["status"], "completed")

    def test_execution_logging(self):
        self._create_task("task-6")
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })
        asyncio.run(self.orchestrator.execute_task("task-6"))
        status = self.orchestrator.get_execution_status("task-6")
        self.assertGreater(len(status["execution_log"]), 0)

    def test_collaboration_history_recorded(self):
        self._create_task("task-7")
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })
        asyncio.run(self.orchestrator.execute_task("task-7"))
        history = self.collab_manager.get_collaboration_history("task-7")
        self.assertGreater(len(history), 0)

    def test_agent_released_after_execution(self):
        self._create_task("task-8")
        self.agent_registry.register_agent("dev-agent", "developer", [])
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })
        asyncio.run(self.orchestrator.execute_task("task-8", developer_agent_id="dev-agent"))
        agent = self.agent_registry.get_agent("dev-agent")
        self.assertTrue(agent["available"])

    def test_retry_on_exception(self):
        self._create_task("task-9")
        self.mock_client.run_task = AsyncMock(side_effect=[Exception("fail"), {
            "status": "success", "summary": "Done", "verdict": "allow"
        }])
        result = asyncio.run(self.orchestrator.execute_task("task-9"))
        self.assertEqual(result["status"], "completed")

    def test_execute_ready_tasks(self):
        self._create_task("ready-1", approval_status="approved")
        self._create_task("ready-2", approval_status="approved")
        self.mock_client.run_task = AsyncMock(return_value={
            "status": "success", "summary": "Done", "verdict": "allow"
        })
        results = asyncio.run(self.orchestrator.execute_ready_tasks())
        self.assertEqual(len(results), 2)


if __name__ == "__main__":
    unittest.main()
