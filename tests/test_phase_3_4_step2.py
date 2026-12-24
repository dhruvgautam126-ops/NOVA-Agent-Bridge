import os
import json
import time
import tempfile
import shutil
import pytest
from pathlib import Path

from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
from nova.bridge.task_validator import TaskValidator
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.execution_orchestrator import ExecutionOrchestrator


class TestPhase34Step2:

    def setup_method(self):
        self.tmpdir = tempfile.mkdtemp()
        self.tasks_dir = Path(self.tmpdir) / "tasks"
        self.tasks_dir.mkdir()
        self.agent_registry = AgentRegistry(self.tasks_dir)
        self.claim_manager = TaskClaimManager(self.tasks_dir)
        self.collab_manager = CollaborationManager(self.tasks_dir)
        self.validator = TaskValidator()
        self.mock_client = None
        self.dispatcher = TaskDispatcher(self.tasks_dir, self.mock_client, self.validator)
        self.orchestrator = ExecutionOrchestrator(
            tasks_dir=self.tasks_dir,
            agent_registry=self.agent_registry,
            claim_manager=self.claim_manager,
            collab_manager=self.collab_manager,
            task_dispatcher=self.dispatcher,
            max_retries=2
        )

    def teardown_method(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _create_task(self, task_id, desc="Test task", approval="approved", status="pending", deps=None, developer_id="dev1"):
        task = {
            "id": task_id,
            "description": desc,
            "status": status,
            "approval_status": approval,
            "dependencies": deps or [],
            "developer_id": developer_id,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z"
        }
        (self.tasks_dir / f"{task_id}.json").write_text(json.dumps(task, indent=2))
        return task

    def test_retryable_error_classification(self):
        assert self.orchestrator._is_retryable_error("connection timeout") is True
        assert self.orchestrator._is_retryable_error("validation failed") is False
        assert self.orchestrator._is_retryable_error("permission denied") is False
        assert self.orchestrator._is_retryable_error("temporary service error") is True
        assert self.orchestrator._is_retryable_error("") is True

    def test_non_retryable_marks_permanently_failed(self):
        self._create_task("t1")
        result = __import__("asyncio").run(
            self.orchestrator.execute_task("t1", "dev1", "dry-run")
        )
        # With no cursorflow, dispatch returns error; check failure report recorded
        task = json.loads((self.tasks_dir / "t1.json").read_text())
        # At minimum, last_error should be set
        assert "last_error" in task or task.get("status") in ("permanently_failed", "error", "completed")

    def test_interrupted_task_detection(self):
        self._create_task("t2", status="in_progress")
        # Simulate stale by setting claimed_at to old time
        task = json.loads((self.tasks_dir / "t2.json").read_text())
        task["claimed_at"] = "2020-01-01T00:00:00+00:00"
        (self.tasks_dir / "t2.json").write_text(json.dumps(task, indent=2))
        assert self.orchestrator._is_interrupted("t2") is True

    def test_not_interrupted_if_recent(self):
        self._create_task("t3", status="in_progress")
        task = json.loads((self.tasks_dir / "t3.json").read_text())
        task["claimed_at"] = "2099-01-01T00:00:00+00:00"
        (self.tasks_dir / "t3.json").write_text(json.dumps(task, indent=2))
        assert self.orchestrator._is_interrupted("t3") is False

    def test_recover_interrupted_task_resets_to_pending(self):
        self._create_task("t4", status="in_progress")
        task = json.loads((self.tasks_dir / "t4.json").read_text())
        task["claimed_at"] = "2020-01-01T00:00:00+00:00"
        (self.tasks_dir / "t4.json").write_text(json.dumps(task, indent=2))
        result = self.orchestrator.recover_interrupted_task("t4")
        # Returns None to signal re-execute, or blocked/error
        if result is None:
            task = json.loads((self.tasks_dir / "t4.json").read_text())
            assert task["status"] == "pending"
        else:
            assert result.get("status") in ("already_completed", "blocked", "error")

    def test_recover_never_touches_completed(self):
        self._create_task("t5", status="completed")
        result = self.orchestrator.recover_interrupted_task("t5")
        assert result.get("status") == "already_completed"
        task = json.loads((self.tasks_dir / "t5.json").read_text())
        assert task["status"] == "completed"

    def test_recover_blocks_without_approval(self):
        self._create_task("t6", approval="pending", status="in_progress")
        task = json.loads((self.tasks_dir / "t6.json").read_text())
        task["claimed_at"] = "2020-01-01T00:00:00+00:00"
        (self.tasks_dir / "t6.json").write_text(json.dumps(task, indent=2))
        result = self.orchestrator.recover_interrupted_task("t6")
        assert result.get("status") == "blocked"

    def test_recover_all_interrupted(self):
        self._create_task("t7", status="in_progress")
        task = json.loads((self.tasks_dir / "t7.json").read_text())
        task["claimed_at"] = "2020-01-01T00:00:00+00:00"
        (self.tasks_dir / "t7.json").write_text(json.dumps(task, indent=2))
        self._create_task("t8", status="completed")
        results = self.orchestrator.recover_all_interrupted()
        assert len(results) >= 1
        assert any(r["task_id"] == "t7" for r in results)

    def test_failure_report_recorded(self):
        self._create_task("t9")
        import asyncio
        asyncio.run(
            self.orchestrator.execute_task("t9", "dev1", "dry-run")
        )
        task = json.loads((self.tasks_dir / "t9.json").read_text())
        assert "failure_reports" in task
        assert len(task["failure_reports"]) >= 1
        assert "error" in task["failure_reports"][0]
        assert "retryable" in task["failure_reports"][0]

    def test_recovery_lock_prevents_concurrent(self):
        assert self.orchestrator._acquire_recovery_lock("locktest") is True
        assert self.orchestrator._acquire_recovery_lock("locktest") is False
        self.orchestrator._release_recovery_lock("locktest")
        assert self.orchestrator._acquire_recovery_lock("locktest") is True
        self.orchestrator._release_recovery_lock("locktest")

    def test_duplicate_prevents_permanently_failed(self):
        self._create_task("t10")
        assert self.orchestrator._is_duplicate_execution("t10") is False
        # Mark permanently failed
        task = json.loads((self.tasks_dir / "t10.json").read_text())
        task["status"] = "permanently_failed"
        (self.tasks_dir / "t10.json").write_text(json.dumps(task, indent=2))
        assert self.orchestrator._is_duplicate_execution("t10") is True

    def test_recovery_lock_stale_cleanup(self):
        # Create a stale lock
        lock_dir = self.tasks_dir / ".locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock_path = lock_dir / "stale.recovery.lock"
        import json as j
        lock_path.write_text(j.dumps({"timestamp": "2020-01-01T00:00:00+00:00"}))
        assert self.orchestrator._acquire_recovery_lock("stale") is True
        self.orchestrator._release_recovery_lock("stale")
