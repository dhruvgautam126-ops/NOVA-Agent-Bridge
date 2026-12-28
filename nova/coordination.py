import json
import logging
import os
import threading
from typing import Dict, Any, Optional, List
from pathlib import Path
from datetime import datetime, timezone
import uuid

logger = logging.getLogger("nova.coordination")


class AgentRegistry:
    """Manages agent identity, capabilities, and availability."""

    AGENT_ROLES = ("architect", "developer", "executor")

    def __init__(self, registry_dir: Path):
        self.registry_dir = registry_dir
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _agent_path(self, agent_id: str) -> Path:
        return self.registry_dir / f"{agent_id}.json"

    def _atomic_write(self, path: Path, data: Dict[str, Any]) -> None:
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp_path, path)

    def register_agent(
        self,
        agent_id: str,
        role: str,
        capabilities: List[str],
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        with self._lock:
            if role not in self.AGENT_ROLES:
                raise ValueError(f"Invalid role: {role}. Must be one of {self.AGENT_ROLES}")

            agent = {
                "agent_id": agent_id,
                "role": role,
                "capabilities": capabilities,
                "available": True,
                "current_task": None,
                "registered_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "metadata": metadata or {}
            }

            path = self._agent_path(agent_id)
            self._atomic_write(path, agent)
            return agent

    def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            path = self._agent_path(agent_id)
            if not path.exists():
                return None
            return json.loads(path.read_text(encoding="utf-8"))

    def set_availability(self, agent_id: str, available: bool) -> Dict[str, Any]:
        with self._lock:
            agent = self.get_agent(agent_id)
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")
            agent["available"] = available
            agent["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._atomic_write(self._agent_path(agent_id), agent)
            return agent

    def assign_task(self, agent_id: str, task_id: str) -> Dict[str, Any]:
        with self._lock:
            agent = self.get_agent(agent_id)
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")
            if not agent["available"]:
                raise ValueError(f"Agent {agent_id} is not available")
            agent["current_task"] = task_id
            agent["available"] = False
            agent["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._atomic_write(self._agent_path(agent_id), agent)
            return agent

    def release_task(self, agent_id: str) -> Dict[str, Any]:
        with self._lock:
            agent = self.get_agent(agent_id)
            if not agent:
                raise ValueError(f"Agent {agent_id} not found")
            agent["current_task"] = None
            agent["available"] = True
            agent["updated_at"] = datetime.now(timezone.utc).isoformat()
            self._atomic_write(self._agent_path(agent_id), agent)
            return agent

    def list_agents(self, role: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            agents = []
            for f in self.registry_dir.glob("*.json"):
                try:
                    agent = json.loads(f.read_text(encoding="utf-8"))
                    if role is None or agent.get("role") == role:
                        agents.append(agent)
                except Exception:
                    continue
            return agents


class TaskClaimManager:
    """Handles atomic task claiming with locking and leasing."""

    DEFAULT_LEASE_TIMEOUT_SECONDS = 600

    def __init__(self, tasks_dir: Path, lease_timeout_seconds: int = DEFAULT_LEASE_TIMEOUT_SECONDS):
        self.tasks_dir = tasks_dir
        self.lease_timeout_seconds = lease_timeout_seconds
        self.locks_dir = tasks_dir / ".locks"
        self.locks_dir.mkdir(parents=True, exist_ok=True)

    def _task_path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def _lock_path(self, task_id: str) -> Path:
        return self.locks_dir / f"{task_id}.lock"

    def _is_lease_expired(self, task: Dict[str, Any]) -> bool:
        claimed_at = task.get("claimed_at")
        if not claimed_at:
            return False
        try:
            claimed_time = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
            now = datetime.now(timezone.utc)
            elapsed = (now - claimed_time).total_seconds()
            return elapsed > self.lease_timeout_seconds
        except Exception:
            return False

    def claim_task(self, task_id: str, agent_id: str) -> Dict[str, Any]:
        """Atomically claim a task for an agent using O_EXCL."""
        lock_path = self._lock_path(task_id)
        task_path = self._task_path(task_id)

        if not task_path.exists():
            return {"error": "Task not found"}

        # Read task first to check dependencies and lease
        try:
            task = json.loads(task_path.read_text(encoding="utf-8"))
        except Exception:
            return {"error": "Failed to read task"}

        # Check if already locked by same agent (idempotent re-claim)
        if lock_path.exists():
            try:
                lock_data = json.loads(lock_path.read_text())
                if lock_data.get("agent_id") == agent_id:
                    # Same agent - allow (idempotent), update lock
                    lock_data["claimed_at"] = datetime.now(timezone.utc).isoformat()
                    lock_path.write_text(json.dumps(lock_data, indent=2))
                    task["claimed_by"] = agent_id
                    task["claimed_at"] = datetime.now(timezone.utc).isoformat()
                    task["status"] = "claimed"
                    task["updated_at"] = datetime.now(timezone.utc).isoformat()
                    task_path.write_text(json.dumps(task, indent=2), encoding="utf-8")
                    return {"status": "claimed", "task_id": task_id, "agent_id": agent_id}
                else:
                    # Check if lease expired
                    if not self._is_lease_expired(task):
                        return {"error": f"Task already claimed by {lock_data.get('agent_id')}"}
                    # Lease expired - remove old lock
                    try:
                        lock_path.unlink()
                    except FileNotFoundError:
                        pass
                    logger.info(f"Lease expired for task {task_id}, allowing re-claim")
            except Exception:
                pass

        # Check for cycles in dependencies before claiming
        deps = task.get("dependencies", [])
        if deps:
            cycle = self.detect_cycle(task_id, deps)
            if cycle:
                return {"error": f"Dependency cycle detected — cannot claim task with circular dependencies"}

        # Check dependencies
        for dep_id in deps:
            dep_path = self._task_path(dep_id)
            if not dep_path.exists():
                return {"error": f"Dependency {dep_id} not found"}
            try:
                dep_task = json.loads(dep_path.read_text())
            except Exception:
                return {"error": f"Failed to read dependency {dep_id}"}
            if dep_task.get("status") != "completed":
                return {"error": f"Dependency {dep_id} not completed (status: {dep_task.get('status')})"}

        # Atomic claim: create lock file with O_EXCL (fails if already exists)
        lock_data = {
            "agent_id": agent_id,
            "claimed_at": datetime.now(timezone.utc).isoformat(),
            "lease_timeout": self.lease_timeout_seconds
        }
        try:
            fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.write(fd, json.dumps(lock_data, indent=2).encode("utf-8"))
            os.close(fd)
        except FileExistsError:
            # Lock file created by another thread/process between our check and now
            try:
                lock_data = json.loads(lock_path.read_text())
                return {"error": f"Task already claimed by {lock_data.get('agent_id')}"}
            except Exception:
                return {"error": "Task already claimed"}

        # Update task
        task["claimed_by"] = agent_id
        task["claimed_at"] = datetime.now(timezone.utc).isoformat()
        task["status"] = "claimed"
        task["updated_at"] = datetime.now(timezone.utc).isoformat()

        task_path.write_text(json.dumps(task, indent=2), encoding="utf-8")

        return {"status": "claimed", "task_id": task_id, "agent_id": agent_id}

    def release_claim(self, task_id: str, agent_id: str) -> Dict[str, Any]:
        """Release a task claim."""
        lock_path = self._lock_path(task_id)
        task_path = self._task_path(task_id)

        if lock_path.exists():
            try:
                lock_data = json.loads(lock_path.read_text())
                if lock_data.get("agent_id") != agent_id:
                    return {"error": f"Task claimed by {lock_data.get('agent_id')}, not {agent_id}"}
            except Exception:
                pass

        # Remove lock
        if lock_path.exists():
            lock_path.unlink()

        # Update task if exists
        if task_path.exists():
            task = json.loads(task_path.read_text(encoding="utf-8"))
            task["claimed_by"] = None
            task["status"] = task.get("status", "pending")
            task["updated_at"] = datetime.now(timezone.utc).isoformat()
            task_path.write_text(json.dumps(task, indent=2), encoding="utf-8")

        return {"status": "released", "task_id": task_id}

    def check_dependencies(self, task_id: str) -> Dict[str, Any]:
        """Check if all dependencies for a task are completed."""
        task_path = self._task_path(task_id)
        if not task_path.exists():
            return {"error": "Task not found"}

        task = json.loads(task_path.read_text(encoding="utf-8"))
        deps = task.get("dependencies", [])

        pending_deps = []
        for dep_id in deps:
            dep_path = self._task_path(dep_id)
            if not dep_path.exists():
                pending_deps.append({"id": dep_id, "status": "not_found"})
            else:
                dep_task = json.loads(dep_path.read_text())
                if dep_task.get("status") != "completed":
                    pending_deps.append({"id": dep_id, "status": dep_task.get("status")})

        return {
            "task_id": task_id,
            "all_dependencies_met": len(pending_deps) == 0,
            "pending_dependencies": pending_deps
        }

    def detect_cycle(self, task_id: str, dependencies: List[str], visited: Optional[set] = None) -> bool:
        """Detect if adding these dependencies would create a cycle."""
        if visited is None:
            visited = set()

        if task_id in visited:
            return True

        visited.add(task_id)

        for dep_id in dependencies:
            dep_path = self._task_path(dep_id)
            if dep_path.exists():
                dep_task = json.loads(dep_path.read_text())
                dep_deps = dep_task.get("dependencies", [])
                if self.detect_cycle(dep_id, dep_deps, visited.copy()):
                    return True

        return False


class CollaborationManager:
    """Manages structured updates and shared context between agents."""

    def __init__(self, tasks_dir: Path):
        self.tasks_dir = tasks_dir

    def _task_path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def add_update(
        self,
        task_id: str,
        agent_id: str,
        update_type: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Add a structured update to a task's collaboration history."""
        task_path = self._task_path(task_id)
        if not task_path.exists():
            return {"error": "Task not found"}

        task = json.loads(task_path.read_text(encoding="utf-8"))

        if "collaboration_history" not in task:
            task["collaboration_history"] = []

        update = {
            "update_id": str(uuid.uuid4()),
            "agent_id": agent_id,
            "type": update_type,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata or {}
        }

        task["collaboration_history"].append(update)
        task["updated_at"] = datetime.now(timezone.utc).isoformat()

        task_path.write_text(json.dumps(task, indent=2), encoding="utf-8")

        return {"status": "added", "update_id": update["update_id"]}

    def get_collaboration_history(self, task_id: str) -> List[Dict[str, Any]]:
        task_path = self._task_path(task_id)
        if not task_path.exists():
            return []
        task = json.loads(task_path.read_text(encoding="utf-8"))
        return task.get("collaboration_history", [])

    def update_shared_context(
        self,
        task_id: str,
        context_key: str,
        context_value: Any
    ) -> Dict[str, Any]:
        """Update shared context for a task."""
        task_path = self._task_path(task_id)
        if not task_path.exists():
            return {"error": "Task not found"}

        task = json.loads(task_path.read_text(encoding="utf-8"))

        if "shared_context" not in task:
            task["shared_context"] = {}

        task["shared_context"][context_key] = context_value
        task["updated_at"] = datetime.now(timezone.utc).isoformat()

        task_path.write_text(json.dumps(task, indent=2), encoding="utf-8")

        return {"status": "updated", "key": context_key}
