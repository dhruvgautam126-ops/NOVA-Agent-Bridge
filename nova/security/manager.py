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

    def __init__(
        self,
        policy_dir: Optional[Path] = None,
        restricted_to_project: bool = True
    ):
        self.policy_dir = policy_dir
        self.restricted_to_project = restricted_to_project
        self.denied_commands: Set[str] = {"rm -rf /", "format c:", "mklink"}
        self.security_logs: List[Dict[str, Any]] = []

    def validate_permissions(self, agent_id: str, task_id: str, required_scope: str) -> bool:
        """Verify if an agent has permission for a specific scope on a task."""
        # For now, simple implementation - all registered agents can read/write
        # within project if it's not a forbidden command.
        # This will be expanded in later phases.
        if required_scope not in self.PERMISSION_SCOPES:
            self._log_security_event(task_id, "permission_denied", f"Unknown scope: {required_scope}")
            return False

        logger.info(f"Permission validated: agent={agent_id}, task={task_id}, scope={required_scope}")
        return True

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

    def get_security_status(self) -> Dict[str, Any]:
        return {
            "active": True,
            "restricted_to_project": self.restricted_to_project,
            "denied_commands_count": len(self.denied_commands),
            "event_count": len(self.security_logs)
        }
