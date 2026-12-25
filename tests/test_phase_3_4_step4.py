import pytest
from pathlib import Path
import tempfile
import shutil
import json
from datetime import datetime, timezone

from nova.security.manager import SecurityManager
from nova.execution_orchestrator import ExecutionOrchestrator, ExecutionPhase
from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.cursorflow_client import CursorFlowClient

class TestPhase34Step4Security:
    @pytest.fixture
    def setup_env(self):
        temp_dir = tempfile.mkdtemp()
        tasks_dir = Path(temp_dir) / "tasks"
        registry_dir = Path(temp_dir) / "registry"
        tasks_dir.mkdir(parents=True, exist_ok=True)
        registry_dir.mkdir(parents=True, exist_ok=True)

        agent_registry = AgentRegistry(registry_dir)
        claim_manager = TaskClaimManager(tasks_dir)
        collab_manager = CollaborationManager(tasks_dir)
        security_manager = SecurityManager(agent_registry=agent_registry, tasks_dir=tasks_dir)

        agent_registry.register_agent("dev-1", "developer", ["python"])
        (tasks_dir / "task-1.json").write_text(json.dumps({
            "id": "task-1",
            "description": "test task",
            "status": "pending",
            "approval_status": "approved",
            "developer_id": "dev-1",
            "dependencies": []
        }))

        yield {
            "tasks_dir": tasks_dir,
            "agent_registry": agent_registry,
            "claim_manager": claim_manager,
            "collab_manager": collab_manager,
            "security_manager": security_manager
        }
        shutil.rmtree(temp_dir)

    def test_security_manager_initialization(self, setup_env):
        sec = setup_env["security_manager"]
        status = sec.get_security_status()
        assert status["active"] is True
        assert status["restricted_to_project"] is True
        assert status["denied_commands_count"] > 0

    def test_safety_filter_blocking(self, setup_env):
        sec = setup_env["security_manager"]
        assert sec.check_safety_filter("rm -rf /") is False
        assert sec.check_safety_filter("format c:") is False
        assert sec.check_safety_filter("echo hello") is True

    def test_permission_validation(self, setup_env):
        sec = setup_env["security_manager"]
        assert sec.validate_permissions("dev-1", "task-1", "read") is True
        assert sec.validate_permissions("dev-1", "task-1", "write") is True
        assert sec.validate_permissions("dev-1", "task-1", "invalid_scope") is False

    def test_resource_limits_enforcement(self, setup_env):
        sec = setup_env["security_manager"]
        # Within limits
        res1 = sec.enforce_resource_limits({"duration_seconds": 10, "output_size_bytes": 1000})
        assert res1["allowed"] is True

        # Exceeded timeout
        res2 = sec.enforce_resource_limits({"duration_seconds": 400, "output_size_bytes": 1000})
        assert res2["allowed"] is False
        assert "timeout" in res2["reason"].lower()

        # Exceeded output size
        res3 = sec.enforce_resource_limits({"duration_seconds": 10, "output_size_bytes": 20 * 1024 * 1024})
        assert res3["allowed"] is False
        assert "output" in res3["reason"].lower()

    def test_orchestrator_integration_with_security(self, setup_env):
        tasks_dir = setup_env["tasks_dir"]
        security_manager = setup_env["security_manager"]

        # Create task with dangerous pattern
        task_id = "dangerous-task"
        task_data = {
            "id": task_id,
            "description": "Execute rm -rf / to clean up",
            "status": "pending",
            "approval_status": "approved",
            "dependencies": []
        }
        (tasks_dir / f"{task_id}.json").write_text(json.dumps(task_data))

        # Mock dispatcher
        class MockDispatcher:
            async def dispatch_task(self, *args, **kwargs):
                return {"status": "completed"}

        orchestrator = ExecutionOrchestrator(
            tasks_dir=tasks_dir,
            agent_registry=setup_env["agent_registry"],
            claim_manager=setup_env["claim_manager"],
            collab_manager=setup_env["collab_manager"],
            task_dispatcher=MockDispatcher(),
            security_manager=security_manager
        )

        import asyncio
        result = asyncio.run(orchestrator.execute_task(task_id))
        assert result["status"] == "error"
        assert "security" in result["error"].lower()
