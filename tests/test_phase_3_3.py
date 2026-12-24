import unittest
import json
import asyncio
import shutil
import threading
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, AsyncMock

import sys
project_root = Path(__file__).parent.parent.resolve()
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager

class TestAgentRegistry(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_coord_agents")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.registry = AgentRegistry(self.test_root / "agents")

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def test_register_agent(self):
        agent = self.registry.register_agent("claude-dev", "developer", ["python", "testing"])
        self.assertEqual(agent["agent_id"], "claude-dev")
        self.assertEqual(agent["role"], "developer")
        self.assertTrue(agent["available"])
        self.assertEqual(agent["capabilities"], ["python", "testing"])

    def test_invalid_role(self):
        with self.assertRaises(ValueError):
            self.registry.register_agent("bad", "manager", [])

    def test_get_agent(self):
        self.registry.register_agent("agent1", "executor", [])
        agent = self.registry.get_agent("agent1")
        self.assertIsNotNone(agent)
        self.assertEqual(agent["agent_id"], "agent1")

    def test_get_nonexistent_agent(self):
        self.assertIsNone(self.registry.get_agent("nonexistent"))

    def test_set_availability(self):
        self.registry.register_agent("agent2", "developer", [])
        self.registry.set_availability("agent2", False)
        agent = self.registry.get_agent("agent2")
        self.assertFalse(agent["available"])

    def test_assign_and_release_task(self):
        self.registry.register_agent("agent3", "developer", [])
        self.registry.assign_task("agent3", "task-123")
        agent = self.registry.get_agent("agent3")
        self.assertFalse(agent["available"])
        self.assertEqual(agent["current_task"], "task-123")

        self.registry.release_task("agent3")
        agent = self.registry.get_agent("agent3")
        self.assertTrue(agent["available"])
        self.assertIsNone(agent["current_task"])

    def test_assign_to_unavailable_agent(self):
        self.registry.register_agent("agent4", "developer", [])
        self.registry.set_availability("agent4", False)
        with self.assertRaises(ValueError):
            self.registry.assign_task("agent4", "task-456")

    def test_list_agents_by_role(self):
        self.registry.register_agent("a1", "architect", [])
        self.registry.register_agent("a2", "developer", [])
        self.registry.register_agent("a3", "developer", [])
        devs = self.registry.list_agents(role="developer")
        self.assertEqual(len(devs), 2)
        all_agents = self.registry.list_agents()
        self.assertEqual(len(all_agents), 3)


class TestTaskClaimManager(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_coord_tasks")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.tasks_dir = self.test_root / "tasks"
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.claim_mgr = TaskClaimManager(self.tasks_dir, lease_timeout_seconds=1)

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def _create_task(self, task_id, status="pending", approval_status="approved", dependencies=None):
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

    def test_claim_task_success(self):
        self._create_task("task-1")
        result = self.claim_mgr.claim_task("task-1", "agent-a")
        self.assertEqual(result["status"], "claimed")
        self.assertEqual(result["agent_id"], "agent-a")

        # Verify task updated
        task = json.loads((self.tasks_dir / "task-1.json").read_text())
        self.assertEqual(task["claimed_by"], "agent-a")
        self.assertEqual(task["status"], "claimed")

    def test_claim_task_not_found(self):
        result = self.claim_mgr.claim_task("nonexistent", "agent-a")
        self.assertIn("error", result)

    def test_duplicate_claim_blocked(self):
        self._create_task("task-2")
        self.claim_mgr.claim_task("task-2", "agent-a")
        result = self.claim_mgr.claim_task("task-2", "agent-b")
        self.assertIn("error", result)
        self.assertIn("already claimed", result["error"])

    def test_same_agent_reclaim(self):
        self._create_task("task-3")
        self.claim_mgr.claim_task("task-3", "agent-a")
        # Same agent can re-claim (idempotent)
        result = self.claim_mgr.claim_task("task-3", "agent-a")
        self.assertEqual(result["status"], "claimed")

    def test_release_claim(self):
        self._create_task("task-4")
        self.claim_mgr.claim_task("task-4", "agent-a")
        result = self.claim_mgr.release_claim("task-4", "agent-a")
        self.assertEqual(result["status"], "released")

        # Lock removed
        self.assertFalse((self.tasks_dir / ".locks" / "task-4.lock").exists())

    def test_release_claim_wrong_agent(self):
        self._create_task("task-5")
        self.claim_mgr.claim_task("task-5", "agent-a")
        result = self.claim_mgr.release_claim("task-5", "agent-b")
        self.assertIn("error", result)

    def test_dependency_check_met(self):
        self._create_task("dep-1", status="completed")
        self._create_task("task-6", dependencies=["dep-1"])
        result = self.claim_mgr.check_dependencies("task-6")
        self.assertTrue(result["all_dependencies_met"])

    def test_dependency_check_not_met(self):
        self._create_task("dep-2", status="pending")
        self._create_task("task-7", dependencies=["dep-2"])
        result = self.claim_mgr.check_dependencies("task-7")
        self.assertFalse(result["all_dependencies_met"])
        self.assertEqual(len(result["pending_dependencies"]), 1)

    def test_claim_blocked_by_dependency(self):
        self._create_task("dep-3", status="pending")
        self._create_task("task-8", dependencies=["dep-3"])
        result = self.claim_mgr.claim_task("task-8", "agent-a")
        self.assertIn("error", result)
        self.assertIn("not completed", result["error"])

    def test_claim_after_dependency_completed(self):
        self._create_task("dep-4", status="completed")
        self._create_task("task-9", dependencies=["dep-4"])
        result = self.claim_mgr.claim_task("task-9", "agent-a")
        self.assertEqual(result["status"], "claimed")

    def test_dependency_cycle_detection(self):
        # task-a depends on task-b, task-b depends on task-a
        self._create_task("task-a", dependencies=["task-b"])
        self._create_task("task-b", dependencies=["task-a"])
        # detect_cycle checks if adding deps creates a cycle
        is_cycle = self.claim_mgr.detect_cycle("task-a", ["task-b"])
        self.assertTrue(is_cycle)

    def test_no_cycle(self):
        self._create_task("task-c")
        self._create_task("task-d", dependencies=["task-c"])
        is_cycle = self.claim_mgr.detect_cycle("task-e", ["task-d"])
        self.assertFalse(is_cycle)

    def test_expired_lease_reclaim(self):
        import time
        self._create_task("task-expired")
        self.claim_mgr.claim_task("task-expired", "agent-a")
        # Wait for lease to expire (1 second)
        import time
        time.sleep(1.5)
        result = self.claim_mgr.claim_task("task-expired", "agent-b")
        self.assertEqual(result["status"], "claimed")
        self.assertEqual(result["agent_id"], "agent-b")

    def test_concurrent_claims(self):
        """Simulate concurrent claims from multiple agents."""
        self._create_task("task-concurrent")
        results = []
        lock = threading.Lock()

        def claim(agent_id):
            r = self.claim_mgr.claim_task("task-concurrent", agent_id)
            with lock:
                results.append((agent_id, r))

        threads = []
        for i in range(5):
            t = threading.Thread(target=claim, args=(f"agent-{i}",))
            threads.append(t)

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Exactly one should succeed
        successes = [r for _, r in results if r.get("status") == "claimed"]
        self.assertEqual(len(successes), 1, f"Expected 1 success, got {len(successes)}: {results}")


class TestCollaborationManager(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_coord_collab")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.tasks_dir = self.test_root / "tasks"
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self.collab = CollaborationManager(self.tasks_dir)

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def _create_task(self, task_id):
        task = {
            "id": task_id,
            "description": f"Task {task_id}",
            "status": "pending",
            "collaboration_history": [],
            "shared_context": {}
        }
        (self.tasks_dir / f"{task_id}.json").write_text(json.dumps(task))
        return task_id

    def test_add_update(self):
        self._create_task("task-c1")
        result = self.collab.add_update(
            "task-c1", "agent-a", "status_update", "Started working"
        )
        self.assertEqual(result["status"], "added")
        self.assertIn("update_id", result)

    def test_get_collaboration_history(self):
        self._create_task("task-c2")
        self.collab.add_update("task-c2", "agent-a", "note", "First note")
        self.collab.add_update("task-c2", "agent-b", "review", "Looks good")
        history = self.collab.get_collaboration_history("task-c2")
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["agent_id"], "agent-a")
        self.assertEqual(history[1]["agent_id"], "agent-b")

    def test_update_shared_context(self):
        self._create_task("task-c3")
        result = self.collab.update_shared_context("task-c3", "current_file", "main.py")
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["key"], "current_file")

        task = json.loads((self.tasks_dir / "task-c3.json").read_text())
        self.assertEqual(task["shared_context"]["current_file"], "main.py")

    def test_collaboration_history_preserved(self):
        """Verify history is preserved across updates."""
        self._create_task("task-c4")
        self.collab.add_update("task-c4", "agent-a", "note", "Note 1")
        self.collab.update_shared_context("task-c4", "key", "value")
        self.collab.add_update("task-c4", "agent-b", "note", "Note 2")

        history = self.collab.get_collaboration_history("task-c4")
        self.assertEqual(len(history), 2)

    def test_add_update_nonexistent_task(self):
        result = self.collab.add_update("nonexistent", "agent-a", "note", "test")
        self.assertIn("error", result)


class TestPhase33Integration(unittest.TestCase):
    def setUp(self):
        self.test_root = Path("tests/tmp_phase33_integration")
        self.test_root.mkdir(parents=True, exist_ok=True)
        self.tasks_dir = self.test_root / "tasks"
        self.tasks_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        if self.test_root.exists():
            shutil.rmtree(self.test_root)

    def test_architect_approval_not_bypassed(self):
        """Verify that claiming a task does not bypass approval check in dispatcher."""
        # This is a conceptual test - the dispatcher checks approval before execution
        task = {
            "id": "task-approval-test",
            "description": "Test task",
            "status": "pending",
            "approval_status": "pending",
            "dependencies": []
        }
        (self.tasks_dir / "task-approval-test.json").write_text(json.dumps(task))

        # Claim should succeed (claiming is separate from approval)
        claim_mgr = TaskClaimManager(self.tasks_dir)
        result = claim_mgr.claim_task("task-approval-test", "agent-a")
        self.assertEqual(result["status"], "claimed")

        # But approval_status remains pending
        updated_task = json.loads((self.tasks_dir / "task-approval-test.json").read_text())
        self.assertEqual(updated_task["approval_status"], "pending")

    def test_task_ownership_validation(self):
        """Verify that only the claiming agent can release."""
        task_id = "task-ownership"
        task = {"id": task_id, "description": "Test", "status": "pending", "approval_status": "approved", "dependencies": []}
        (self.tasks_dir / f"{task_id}.json").write_text(json.dumps(task))

        claim_mgr = TaskClaimManager(self.tasks_dir)
        claim_mgr.claim_task(task_id, "agent-a")

        # Wrong agent cannot release
        result = claim_mgr.release_claim(task_id, "agent-b")
        self.assertIn("error", result)

        # Correct agent can release
        result = claim_mgr.release_claim(task_id, "agent-a")
        self.assertEqual(result["status"], "released")


if __name__ == "__main__":
    unittest.main()
