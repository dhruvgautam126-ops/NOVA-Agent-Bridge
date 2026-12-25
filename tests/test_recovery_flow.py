"""Regression tests for H-3: recover_interrupted_task returns None without triggering re-execution."""
import json
import tempfile
from pathlib import Path
import pytest
from nova.execution_orchestrator import ExecutionOrchestrator, ExecutionPhase
from nova.coordination import AgentRegistry, TaskClaimManager
from nova.bridge.task_dispatcher import TaskDispatcher


class MockDispatcher:
    async def dispatch_task(self, *args, **kwargs):
        return {"status": "completed"}


def _make_orchestrator(tasks_dir: Path, agent_registry=None, claim_manager=None):
    if agent_registry is None:
        registry_dir = Path(tempfile.mkdtemp()) / "registry"
        registry_dir.mkdir()
        agent_registry = AgentRegistry(registry_dir)
        agent_registry.register_agent("dev-1", "developer", ["python"])
    if claim_manager is None:
        claim_manager = TaskClaimManager(tasks_dir)
    return ExecutionOrchestrator(
        tasks_dir=tasks_dir,
        agent_registry=agent_registry,
        claim_manager=claim_manager,
        collab_manager=type("MockCollab", (), {"add_update": lambda *a, **k: None})(),
        task_dispatcher=MockDispatcher(),
    )


def test_recover_interrupted_task_resets_to_pending():
    with tempfile.TemporaryDirectory() as tmpdir:
        tasks_dir = Path(tmpdir) / "tasks"
        tasks_dir.mkdir(parents=True)
        orch = _make_orchestrator(tasks_dir)

        # Create a task in "in_progress" status with a stale claim
        task = {
            "task_id": "recovery-test-1",
            "status": "in_progress",
            "approval_status": "approved",
            "claimed_by": "dev-1",
            "claimed_at": "2024-01-01T00:00:00",
        }
        (tasks_dir / "recovery-test-1.json").write_text(json.dumps(task, indent=2))

        result = orch.recover_interrupted_task("recovery-test-1")
        assert result is not None, "recover_interrupted_task returned None"
        assert result["status"] == "pending", f"Expected 'pending', got '{result.get('status')}'"
        # Verify the task file was updated
        updated = json.loads((tasks_dir / "recovery-test-1.json").read_text())
        assert updated["status"] == "pending", "Task file status not updated to pending"
        assert updated["claimed_by"] is None, "Task claimed_by not cleared"
        assert updated["claimed_at"] is None, "Task claimed_at not cleared"


def test_recover_interrupted_task_not_found():
    with tempfile.TemporaryDirectory() as tmpdir:
        tasks_dir = Path(tmpdir) / "tasks"
        tasks_dir.mkdir(parents=True)
        orch = _make_orchestrator(tasks_dir)

        result = orch.recover_interrupted_task("nonexistent-id")
        assert result is not None
        assert result["status"] == "error"
        assert "not found" in result["error"].lower()


def test_recover_interrupted_task_already_completed():
    with tempfile.TemporaryDirectory() as tmpdir:
        tasks_dir = Path(tmpdir) / "tasks"
        tasks_dir.mkdir(parents=True)
        orch = _make_orchestrator(tasks_dir)

        task = {
            "task_id": "recovery-test-3",
            "status": "completed",
            "approval_status": "approved",
        }
        (tasks_dir / "recovery-test-3.json").write_text(json.dumps(task, indent=2))

        result = orch.recover_interrupted_task("recovery-test-3")
        assert result is not None
        assert result["status"] == "already_completed"


def test_recover_interrupted_task_requires_approval():
    with tempfile.TemporaryDirectory() as tmpdir:
        tasks_dir = Path(tmpdir) / "tasks"
        tasks_dir.mkdir(parents=True)
        orch = _make_orchestrator(tasks_dir)

        task = {
            "task_id": "recovery-test-4",
            "status": "in_progress",
            "approval_status": "pending",  # Not approved
        }
        (tasks_dir / "recovery-test-4.json").write_text(json.dumps(task, indent=2))

        result = orch.recover_interrupted_task("recovery-test-4")
        assert result is not None
        assert result["status"] == "blocked"
        assert "approval" in result.get("error", "").lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
