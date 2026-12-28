import json
import logging
import re
from typing import Dict, Any, List, Optional, Set
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("nova.security")

class SecurityManager:
    """
    Handles security policies, resource limits, and permission validation for NOVA.
    """

    # Default resource limits
    DEFAULT_TIMEOUT_SECONDS = 300
    MAX_OUTPUT_BYTES = 10 * 1024 * 1024  # 10MB

    # Permission definitions
    PERMISSION_SCOPES = {
        "read": ["ls", "cat", "read", "list"],
        "write": ["write", "edit", "create", "delete", "mkdir"],
        "execute": ["run", "exec", "python", "bash", "npm"],
        "network": ["curl", "wget", "fetch", "http"]
    }

    # Role authorization per scope. Approval is restricted to architects.
    SCOPE_ROLES = {
        "read": ("architect", "developer", "executor"),
        "write": ("architect", "developer", "executor"),
        "execute": ("architect", "developer", "executor"),
        "network": ("architect", "developer"),
        "approve": ("architect",)
    }

    def __init__(
        self,
        policy_dir: Optional[Path] = None,
        restricted_to_project: bool = True,
        agent_registry=None,
        tasks_dir: Optional[Path] = None
    ):
        self.policy_dir = policy_dir
        self.restricted_to_project = restricted_to_project
        self.denied_commands: Set[str] = {"rm -rf /", "format c:", "mklink"}
        self.security_logs: List[Dict[str, Any]] = []
        self.agent_registry = agent_registry
        self.tasks_dir = tasks_dir

    def validate_permissions(self, agent_id: str, task_id: Optional[str], required_scope: str) -> bool:
        """Verify if an agent has permission for a specific scope on a task.

        Fails closed: a manager built without an agent registry and task
        directory grants nothing, unknown agents, unknown tasks, roles outside
        the scope's authorized set, and agents who do not own the task are
        all denied.

        When task_id is None (e.g., during task creation), the task existence
        check is skipped to allow creation, but agent registration and role
        authorization are still enforced.
        """
        if required_scope not in self.SCOPE_ROLES:
            self._log_security_event(task_id, "permission_denied", f"Unknown scope: {required_scope}")
            return False

        if self.agent_registry is None or self.tasks_dir is None:
            self._log_security_event(
                task_id, "permission_denied",
                "Permission denied: SecurityManager not configured with agent registry and tasks directory"
            )
            return False

        agent = self.agent_registry.get_agent(agent_id)
        if not agent:
            self._log_security_event(task_id, "permission_denied", f"Unknown agent: {agent_id}")
            return False

        if agent["role"] not in self.SCOPE_ROLES[required_scope]:
            self._log_security_event(
                task_id, "permission_denied",
                f"Agent {agent_id} role {agent['role']} lacks scope '{required_scope}'"
            )
            return False

        # Skip task existence check when task_id is None (task creation)
        if task_id is not None:
            task = self._load_task(task_id)
            if task is None:
                self._log_security_event(task_id, "permission_denied", f"Unknown task: {task_id}")
                return False

            developer_id = task.get("developer_id")
            if developer_id and developer_id != agent_id and agent["role"] != "architect":
                self._log_security_event(
                    task_id, "permission_denied",
                    f"Agent {agent_id} is not the owner of task {task_id}"
                )
                return False

        logger.info(f"Permission validated: agent={agent_id}, task={task_id}, scope={required_scope}")
        return True

    def validate_approval(self, agent_id: str, task_id: str) -> bool:
        """Verify an agent may approve work on a task (architects only)."""
        return self.validate_permissions(agent_id, task_id, "approve")

    def _load_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        if self.tasks_dir is None:
            return None
        task_path = Path(self.tasks_dir) / f"{task_id}.json"
        if not task_path.exists():
            return None
        try:
            return json.loads(task_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def check_safety_filter(self, command: str) -> bool:
        """Check if a command passes the safety filter."""
        if not command:
            return True

        cmd_lower = command.lower()
        for denied in self.denied_commands:
            if denied in cmd_lower:
                self._log_security_event("system", "safety_violation", f"Command denied: {command}")
                return False

        # Shell injection patterns
        if ";" in command or "&&" in command or "||" in command:
            if any(p in cmd_lower for p in ["powershell", "cmd", "net user", "rm "]):
                self._log_security_event("system", "safety_violation", f"Suspicious shell injection: {command}")
                return False

        return True

    def enforce_resource_limits(self, execution_data: Dict[str, Any]) -> Dict[str, Any]:
        """Verify if execution is within resource limits."""
        duration = execution_data.get("duration_seconds", 0)
        if duration > self.DEFAULT_TIMEOUT_SECONDS:
            return {
                "allowed": False,
                "reason": f"Execution exceeded timeout of {self.DEFAULT_TIMEOUT_SECONDS}s"
            }

        output_size = execution_data.get("output_size_bytes", 0)
        if output_size > self.MAX_OUTPUT_BYTES:
            return {
                "allowed": False,
                "reason": f"Execution exceeded output limit of {self.MAX_OUTPUT_BYTES} bytes"
            }

        return {"allowed": True}

    def _log_security_event(self, task_id: str, event_type: str, message: str):
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "task_id": task_id,
            "type": event_type,
            "message": message
        }
        self.security_logs.append(event)
        logger.warning(f"SECURITY EVENT: {event_type} - {message}")

    def _persist_security_logs(self):
        """Persist security logs to disk for durability across restarts."""
        if self.tasks_dir is None:
            return
        log_file = self.tasks_dir.parent / "security_audit.log"
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                for event in self.security_logs:
                    f.write(json.dumps(event) + "\n")
        except OSError:
            pass  # Best-effort persistence; don't crash if disk is full/unavailable

    def get_security_status(self) -> Dict[str, Any]:
        self._persist_security_logs()
        return {
            "active": True,
            "restricted_to_project": self.restricted_to_project,
            "denied_commands_count": len(self.denied_commands),
            "event_count": len(self.security_logs)
        }
