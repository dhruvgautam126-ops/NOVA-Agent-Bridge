import os
import json
import asyncio
import tempfile
import shutil
from pathlib import Path
from datetime import datetime, timezone

from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
from nova.bridge.task_validator import TaskValidator
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.execution_orchestrator import ExecutionOrchestrator
from nova.monitoring import NovaMonitoring


class TestPhase34Step3:

    def setup_method(self):
        self.tmpdir = tempfile.mkdtemp()
        self.tasks_dir = Path(self.tmpdir) / "tasks"
        self.tasks_dir.mkdir()
        self.agents_dir = Path(self.tmpdir) / "agents"
        self.agents_dir.mkdir()
        self.agent_registry = AgentRegistry(self.agents_dir)
        self.agent_registry.register_agent("dev1", "developer", ["python"])
        self.agent_registry.register_agent("dev3", "developer", [])
        self.claim_manager = TaskClaimManager(self.tasks_dir)
        self.collab_manager = CollaborationManager(self.tasks_dir)
        self.validator = TaskValidator()
        self.dispatcher = TaskDispatcher(self.tasks_dir, None, self.validator)
        self.orchestrator = ExecutionOrchestrator(
            tasks_dir=self.tasks_dir,
            agent_registry=self.agent_registry,
            claim_manager=self.claim_manager,
            collab_manager=self.collab_manager,
            task_dispatcher=self.dispatcher,
            max_retries=1
        )
        self.monitoring = NovaMonitoring(
            tasks_dir=self.tasks_dir,
            agent_registry=self.agent_registry,
            execution_log_dir=self.orchestrator.execution_log_dir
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

    def test_task_execution_state(self):
        self._create_task("t1")
        state = self.monitoring.get_task_execution_state("t1")
        assert state["task_id"] == "t1"
        assert state["status"] == "pending"
        assert state["approval_status"] == "approved"
        assert "execution_start" in state
        assert "duration_seconds" in state

    def test_task_execution_state_not_found(self):
        state = self.monitoring.get_task_execution_state("nonexistent")
        assert "error" in state

    def test_event_ordering_and_timestamps(self):
        self._create_task("t2")
        asyncio.run(self.orchestrator.execute_task("t2", "dev1", "dry-run"))
        history = self.monitoring.get_execution_history("t2")
        assert len(history) > 0
        # Check chronological order
        timestamps = [h.get("timestamp") for h in history]
        assert timestamps == sorted(timestamps)

    def test_execution_history_preservation(self):
        self._create_task("t3")
        asyncio.run(self.orchestrator.execute_task("t3", "dev1", "dry-run"))
        history1 = self.monitoring.get_execution_history("t3")
        history2 = self.monitoring.get_execution_history("t3")
        assert history1 == history2
        assert len(history1) > 0

    def test_agent_activity_tracking(self):
        self.agent_registry.register_agent("dev1", "developer", [])
        self._create_task("t4", developer_id="dev1")
        activity = self.monitoring.get_agent_activity("dev1")
        assert activity["agent_id"] == "dev1"
        assert activity["role"] == "developer"
        assert "active_tasks" in activity
        assert "completed_tasks" in activity
        assert "failed_tasks" in activity
        assert "completed_count" in activity

    def test_agent_activity_not_found(self):
        activity = self.monitoring.get_agent_activity("nonexistent")
        assert "error" in activity

    def test_task_report_accuracy(self):
        self._create_task("t5")
        report = self.monitoring.generate_task_report("t5")
        assert report["task_id"] == "t5"
        assert "execution_state" in report
        assert "execution_events" in report
        assert "failure_count" in report
        assert "recovery_event_count" in report
        assert "collaboration_event_count" in report

    def test_agent_report_accuracy(self):
        self.agent_registry.register_agent("dev2", "developer", [])
        self._create_task("t6", developer_id="dev2")
        report = self.monitoring.generate_agent_report("dev2")
        assert report["agent_id"] == "dev2"
        assert "activity" in report
        assert "total_failures" in report
        assert "total_recoveries" in report
        assert "success_rate" in report

    def test_nova_summary(self):
        self._create_task("t7")
        self._create_task("t8")
        summary = self.monitoring.generate_nova_summary()
        assert summary["total_tasks"] == 2
        assert "status_counts" in summary
        assert "approval_counts" in summary
        assert "success_rate" in summary
        assert "total_retries" in summary
        assert "total_failures" in summary
        assert "total_recoveries" in summary
        assert "agent_count" in summary
        assert "generated_at" in summary

    def test_recovery_event_visibility(self):
        self._create_task("t9", status="in_progress")
        task = json.loads((self.tasks_dir / "t9.json").read_text())
        task["claimed_at"] = "2020-01-01T00:00:00+00:00"
        (self.tasks_dir / "t9.json").write_text(json.dumps(task, indent=2))
        self.orchestrator.recover_interrupted_task("t9")
        state = self.monitoring.get_task_execution_state("t9")
        # Recovery should be logged
        assert state["task_id"] == "t9"

    def test_dashboard_data_structure(self):
        self._create_task("t10")
        self.agent_registry.register_agent("dev3", "developer", [])
        data = self.monitoring.get_dashboard_data()
        assert "summary" in data
        assert "tasks" in data
        assert "agents" in data
        assert "generated_at" in data
        assert len(data["tasks"]) == 1
        assert len(data["agents"]) == 2

    def test_monitoring_status(self):
        status = self.monitoring.get_monitoring_status()
        assert status["status"] == "active"
        assert "task_count" in status
        assert "agent_count" in status
        assert "log_count" in status

    def test_collaboration_timeline(self):
        self._create_task("t11")
        timeline = self.monitoring.get_task_collaboration_timeline("t11")
        assert isinstance(timeline, list)

    def test_concurrent_monitoring(self):
        self._create_task("c1")
        self._create_task("c2")
        self._create_task("c3")
        # Read states concurrently (simulate)
        states = [self.monitoring.get_task_execution_state(f"c{i}") for i in range(1, 4)]
        assert len(states) == 3
        assert all("task_id" in s for s in states)

    def test_success_rate_calculation(self):
        self._create_task("s1", status="completed")
        self._create_task("s2", status="completed")
        self._create_task("s3", status="permanently_failed")
        summary = self.monitoring.generate_nova_summary()
        assert summary["completed_count"] == 2
        assert summary["failed_count"] == 1
        assert summary["success_rate"] == 2/3

    def test_agent_success_rate_none_when_no_tasks(self):
        self.agent_registry.register_agent("idle_agent", "developer", [])
        report = self.monitoring.generate_agent_report("idle_agent")
        assert report["success_rate"] is None

    def test_report_includes_approval_decisions(self):
        self._create_task("r1")
        report = self.monitoring.generate_task_report("r1")
        assert isinstance(report["approval_decisions"], list)
        assert isinstance(report["review_decisions"], list)
