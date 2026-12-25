import json
import tempfile
import shutil
from pathlib import Path

import pytest

from nova.security.manager import SecurityManager
from nova.coordination import AgentRegistry


@pytest.fixture
def env():
    temp_dir = tempfile.mkdtemp()
    tasks_dir = Path(temp_dir) / "tasks"
    registry_dir = Path(temp_dir) / "registry"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    registry_dir.mkdir(parents=True, exist_ok=True)

    registry = AgentRegistry(registry_dir)
    registry.register_agent("dev-1", "developer", ["python"])
    registry.register_agent("arch-1", "architect", ["planning"])
    registry.register_agent("exec-1", "executor", ["run"])

    security = SecurityManager(agent_registry=registry, tasks_dir=tasks_dir)
    yield {"security": security, "tasks_dir": tasks_dir, "registry": registry}
    shutil.rmtree(temp_dir)


def _create_task(tasks_dir, task_id, developer_id, approval_status="approved"):
    (tasks_dir / f"{task_id}.json").write_text(json.dumps({
        "id": task_id,
        "description": "test task",
        "status": "pending",
        "approval_status": approval_status,
        "developer_id": developer_id,
        "dependencies": []
    }), encoding="utf-8")


class TestSecurityPermissions:
    def test_developer_can_read_and_write_own_task(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_permissions("dev-1", "task-1", "read") is True
        assert sec.validate_permissions("dev-1", "task-1", "write") is True
        assert sec.validate_permissions("dev-1", "task-1", "execute") is True

    def test_developer_cannot_approve(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_approval("dev-1", "task-1") is False

    def test_architect_can_approve(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_approval("arch-1", "task-1") is True

    def test_executor_cannot_approve(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_approval("exec-1", "task-1") is False

    def test_unknown_agent_denied(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_permissions("nobody", "task-1", "read") is False

    def test_unknown_task_denied(self, env):
        sec = env["security"]
        assert sec.validate_permissions("dev-1", "missing-task", "read") is False

    def test_unknown_scope_denied(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_permissions("dev-1", "task-1", "invalid_scope") is False

    def test_non_owner_non_architect_denied_all_scopes(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        # Non-architect agents must be the task's developer to work on it.
        assert sec.validate_permissions("exec-1", "task-1", "read") is False
        assert sec.validate_permissions("exec-1", "task-1", "write") is False
        assert sec.validate_permissions("exec-1", "task-1", "execute") is False

    def test_architect_can_work_on_any_task(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        assert sec.validate_permissions("arch-1", "task-1", "read") is True
        assert sec.validate_permissions("arch-1", "task-1", "write") is True
        assert sec.validate_permissions("arch-1", "task-1", "execute") is True

    def test_unconfigured_manager_denies_all(self, env):
        bare = SecurityManager()
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        assert bare.validate_permissions("dev-1", "task-1", "read") is False
        assert bare.validate_approval("dev-1", "task-1") is False

    def test_denied_events_logged(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        sec = env["security"]
        sec.validate_approval("dev-1", "task-1")
        assert any(
            event["type"] == "permission_denied"
            and "lacks scope" in event["message"]
            for event in sec.security_logs
        ) is True

    def test_network_scope_denied_for_executor(self, env):
        _create_task(env["tasks_dir"], "task-1", "dev-1")
        # Register executor as developer of its own task so only the role rule applies.
        _create_task(env["tasks_dir"], "task-exec", "exec-1")
        sec = env["security"]
        assert sec.validate_permissions("exec-1", "task-exec", "network") is False
        assert sec.validate_permissions("dev-1", "task-1", "network") is True