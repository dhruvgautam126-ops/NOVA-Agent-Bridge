"""H-5 regression test: ExecutionOrchestrator must reject unregistered agents; no auto-registration."""
import json
import tempfile
import shutil
from pathlib import Path
import asyncio

from nova.coordination import AgentRegistry, TaskClaimManager
import pytest

from nova.coordination import AgentRegistry
from nova.execution_orchestrator import ExecutionOrchestrator
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.cursorflow_client import CursorFlowClient
from nova.bridge.task_validator import TaskValidator


def _make_orchestrator(tasks_dir, agent_registry, dispatcher=None):
    return ExecutionOrchestrator(
        tasks_dir=tasks_dir,
        agent_registry=agent_registry,
        claim_manager=TaskClaimManager(tasks_dir),
        collab_manager=None,
        task_dispatcher=dispatcher or TaskDispatcher(tasks_dir, None, TaskValidator()),
    )


class TestOrchestratorAgentGate:
    @pytest.fixture
    def env(self):
        temp_dir = tempfile.mkdtemp()
        tasks_dir = Path(temp_dir) / "tasks"
        registry_dir = Path(temp_dir) / "registry"
        tasks_dir.mkdir(parents=True, exist_ok=True)
        registry_dir.mkdir(parents=True, exist_ok=True)

        registry = AgentRegistry(registry_dir)
        registry.register_agent("dev-1", "developer", ["python"])
        yield {"registry": registry, "tasks_dir": tasks_dir, "temp_dir": Path(temp_dir)}
        shutil.rmtree(temp_dir)

    def test_unregistered_agent_returns_error(self, env):
        orch = _make_orchestrator(env["tasks_dir"], env["registry"])
        result = asyncio.run(orch.execute_task("task-1"))
        assert result["status"] == "error"
        assert "not found" in result["error"].lower()

    def test_unregistered_agent_returns_error_no_task_id(self, env):
        orch = _make_orchestrator(env["tasks_dir"], env["registry"])
        result = asyncio.run(orch.execute_task("nonexistent"))
        assert result["status"] == "error"
        assert "not found" in result["error"].lower()
