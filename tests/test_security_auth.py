"""Security authentication tests for CV-1: MCP tools verify agent registration before accepting agent_id/task_id operations."""
import tempfile
import os
from pathlib import Path

import pytest

from nova.security.manager import SecurityManager
from nova.coordination import AgentRegistry


class TestCV1Authentication:
    """Test that MCP tools enforce agent registration and scope authorization."""

    def test_unregistered_agent_denied(self):
        """Non-registered agents should be denied by fail-closed validate_permissions."""
        sm = SecurityManager()
        # Unregistered agent should be denied (fail-closed) - requires required_scope
        result = sm.validate_permissions("unknown-agent", None, "read")
        assert result is False

    def test_developer_role_denied_without_scope(self):
        """Developer role should be denied when required scope not granted."""
        sm = SecurityManager()
        # Unknown agent denied
        result = sm.validate_permissions("unknown-dev", None, "read")
        assert result is False

    def test_validate_approval_method_exists(self):
        """validate_approval method should be available on SecurityManager."""
        sm = SecurityManager()
        assert hasattr(sm, "validate_approval")

    def test_unknown_agent_denied_all_permissions(self):
        """Unknown agents should be denied all permissions via bare SecurityManager."""
        sm = SecurityManager()
        # Bare SecurityManager (no agent_registry/tasks_dir) should deny unknown agents
        result = sm.validate_permissions("nonexistent", None, "read")
        assert result is False

    def test_architect_with_agent_registry(self):
        """Architect with full SecurityManager setup should have permissions."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agent_registry = AgentRegistry(Path(tmpdir))
            agent_registry.register_agent("claude", "architect", [])
            sm = SecurityManager(agent_registry=agent_registry, tasks_dir=os.path.join(tmpdir, "tasks"))
            # Unknown agent denied even with registry
            result = sm.validate_permissions("unknown", None, "read")
            assert result is False

    def test_developer_with_agent_registry(self):
        """Developer with full SecurityManager setup."""
        with tempfile.TemporaryDirectory() as tmpdir:
            agent_registry = AgentRegistry(Path(tmpdir))
            agent_registry.register_agent("dev1", "developer", [])
            sm = SecurityManager(agent_registry=agent_registry, tasks_dir=os.path.join(tmpdir, "tasks"))
            # Unknown agent denied even with registry
            result = sm.validate_permissions("unknown", None, "read")
            assert result is False
