import threading
import json
import tempfile
from pathlib import Path
import pytest
from nova.coordination import AgentRegistry


def test_concurrent_agent_registration():
    """Verify thread-safe register_agent with Lock + atomic write."""
    with tempfile.TemporaryDirectory() as tmpdir:
        registry_dir = Path(tmpdir)
        registry = AgentRegistry(registry_dir)
        errors = []

        def register_batch(prefix, count):
            for i in range(count):
                agent_id = f"{prefix}-agent-{i}"
                try:
                    registry.register_agent(agent_id, "developer", ["python"])
                    registry.set_availability(agent_id, False)
                except Exception as e:
                    errors.append(e)

        threads = [
            threading.Thread(target=register_batch, args=(f"t{t}", 10))
            for t in range(5)
        ]

        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert not errors, f"Registry errors: {errors}"

        all_agents = registry.list_agents()
        found_ids = {a["agent_id"] for a in all_agents}
        expected_count = 50
        assert len(found_ids) == expected_count, (
            f"Expected {expected_count} agents, found {len(found_ids)}"
        )

        # After set_availability(False), agents should not be available
        for agent in all_agents:
            assert agent["available"] is False

        # Verify each agent has correct role
        for agent in all_agents:
            assert agent["role"] == "developer"
