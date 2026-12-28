import json
import logging
import threading
import time
from typing import Dict, Any, Optional, List
from pathlib import Path
from datetime import datetime, timezone

logger = logging.getLogger("nova.monitoring")

# Cache TTL: 5 minutes before refreshing agent activity cache
CACHE_TTL_SECONDS = 300


class NovaMonitoring:
    """
    Monitoring and observability layer for NOVA.
    Provides execution monitoring, agent monitoring, execution history,
    reporting, and structured JSON responses for dashboard consumption.
    """

    def __init__(
        self,
        tasks_dir: Path,
        agent_registry,
        execution_log_dir: Optional[Path] = None,
        monitoring_dir: Optional[Path] = None
    ):
        self.tasks_dir = tasks_dir
        self.agent_registry = agent_registry
        self.execution_log_dir = execution_log_dir or (tasks_dir.parent / "execution_logs")
        self.monitoring_dir = monitoring_dir or (tasks_dir.parent / "monitoring")
        self.monitoring_dir.mkdir(parents=True, exist_ok=True)

        # Agent activity cache: {agent_id: {"data": ..., "timestamp": ...}}
        self._agent_cache: Dict[str, Dict[str, Any]] = {}
        self._cache_lock = threading.Lock()

    # --- Execution Monitoring ---

    def get_task_execution_state(self, task_id: str) -> Dict[str, Any]:
        """Track a task's current execution state."""
        task_path = self.tasks_dir / f"{task_id}.json"
        if not task_path.exists():
            return {"error": "Task not found", "task_id": task_id}

        task = json.loads(task_path.read_text(encoding="utf-8"))

        # Read execution log for timing
        log_file = self.execution_log_dir / f"{task_id}.log"
        log_entries = []
        if log_file.exists():
            for line in log_file.read_text(encoding="utf-8").strip().split("\n"):
                if line.strip():
                    try:
                        log_entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        start_time = None
        end_time = None
        retry_count = 0
        recovery_events = []
        for entry in log_entries:
            if start_time is None and entry.get("phase") == "validation":
                start_time = entry.get("timestamp")
            if entry.get("phase") == "completion":
                end_time = entry.get("timestamp")
            if entry.get("phase") == "execution" and "retry" in entry.get("message", "").lower():
                retry_count += 1
            if entry.get("phase") == "recovery":
                recovery_events.append(entry)

        # Execution duration
        duration_seconds = None
        if start_time and end_time:
            try:
                st = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                et = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                duration_seconds = (et - st).total_seconds()
            except Exception:
                pass

        return {
            "task_id": task_id,
            "status": task.get("status"),
            "approval_status": task.get("approval_status"),
            "claimed_by": task.get("claimed_by"),
            "claimed_at": task.get("claimed_at"),
            "retry_count": task.get("retry_count", retry_count),
            "failure_reports": task.get("failure_reports", []),
            "execution_start": start_time,
            "execution_end": end_time,
            "duration_seconds": duration_seconds,
            "recovery_events": recovery_events,
            "last_error": task.get("last_error"),
            "shared_context": task.get("shared_context", {}),
            "execution_event_count": len(log_entries)
        }

    def get_agent_activity(self, agent_id: str) -> Dict[str, Any]:
        """Track agent availability, active/completed tasks, and failures."""
        agent = self.agent_registry.get_agent(agent_id)
        if not agent:
            return {"error": "Agent not found", "agent_id": agent_id}

        # Check cache first (5-minute TTL)
        with self._cache_lock:
            cached = self._agent_cache.get(agent_id)
            if cached and time.time() - cached["timestamp"] < CACHE_TTL_SECONDS:
                return cached["data"]

        # Scan tasks for this agent's involvement
        active_tasks = []
        completed_tasks = []
        failed_tasks = []
        total_retries = 0
        for f in self.tasks_dir.glob("*.json"):
            try:
                task = json.loads(f.read_text(encoding="utf-8"))
                if task.get("developer_id") == agent_id or task.get("claimed_by") == agent_id:
                    status = task.get("status")
                    if status in ("in_progress", "claimed"):
                        active_tasks.append(task.get("id"))
                    elif status == "completed":
                        completed_tasks.append(task.get("id"))
                    elif status in ("failed", "permanently_failed"):
                        failed_tasks.append(task.get("id"))
                    total_retries += task.get("retry_count", 0)
            except Exception:
                continue

        result = {
            "agent_id": agent_id,
            "role": agent.get("role"),
            "available": agent.get("available"),
            "current_task": agent.get("current_task"),
            "registered_at": agent.get("registered_at"),
            "updated_at": agent.get("updated_at"),
            "active_tasks": active_tasks,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "active_count": len(active_tasks),
            "completed_count": len(completed_tasks),
            "failed_count": len(failed_tasks),
            "total_retries": total_retries
        }

        # Update cache
        with self._cache_lock:
            self._agent_cache[agent_id] = {"data": result, "timestamp": time.time()}

        return result

    # --- Execution History ---

    def get_execution_history(self, task_id: str) -> List[Dict[str, Any]]:
        """Maintain chronological execution events for a task."""
        log_file = self.execution_log_dir / f"{task_id}.log"
        entries = []
        if log_file.exists():
            for line in log_file.read_text(encoding="utf-8").strip().split("\n"):
                if line.strip():
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
        # Sort by timestamp
        entries.sort(key=lambda e: e.get("timestamp", ""))
        return entries

    def get_task_collaboration_timeline(self, task_id: str) -> List[Dict[str, Any]]:
        """Get collaboration history timeline for a task."""
        task_path = self.tasks_dir / f"{task_id}.json"
        if not task_path.exists():
            return []
        task = json.loads(task_path.read_text(encoding="utf-8"))
        history = task.get("collaboration_history", [])
        # Sort by timestamp
        history.sort(key=lambda h: h.get("timestamp", ""))
        return history

    # --- Reporting ---

    def generate_task_report(self, task_id: str) -> Dict[str, Any]:
        """Generate per-task execution report."""
        state = self.get_task_execution_state(task_id)
        history = self.get_execution_history(task_id)
        timeline = self.get_task_collaboration_timeline(task_id)

        task_path = self.tasks_dir / f"{task_id}.json"
        task = {}
        if task_path.exists():
            task = json.loads(task_path.read_text(encoding="utf-8"))

        # Approval/review decisions
        approval_decisions = []
        review_decisions = []
        for entry in timeline:
            if entry.get("type") in ("approval", "approval_check"):
                approval_decisions.append(entry)
            if entry.get("type") in ("architect_review", "execution_result"):
                review_decisions.append(entry)

        return {
            "task_id": task_id,
            "description": task.get("description"),
            "status": task.get("status"),
            "approval_status": task.get("approval_status"),
            "execution_state": state,
            "execution_events": len(history),
            "approval_decisions": approval_decisions,
            "review_decisions": review_decisions,
            "failure_count": len(task.get("failure_reports", [])),
            "recovery_event_count": len(state.get("recovery_events", [])),
            "collaboration_event_count": len(timeline)
        }

    def generate_agent_report(self, agent_id: str) -> Dict[str, Any]:
        """Generate per-agent activity report."""
        activity = self.get_agent_activity(agent_id)
        if "error" in activity:
            return activity

        # Collect failure/recovery stats across agent's tasks
        total_failures = 0
        total_recoveries = 0
        for f in self.tasks_dir.glob("*.json"):
            try:
                task = json.loads(f.read_text(encoding="utf-8"))
                if task.get("developer_id") == agent_id or task.get("claimed_by") == agent_id:
                    total_failures += len(task.get("failure_reports", []))
                    # Count recovery events from log
                    log_file = self.execution_log_dir / f"{task.get('id')}.log"
                    if log_file.exists():
                        for line in log_file.read_text(encoding="utf-8").strip().split("\n"):
                            if line.strip():
                                try:
                                    entry = json.loads(line)
                                    if entry.get("phase") == "recovery":
                                        total_recoveries += 1
                                except json.JSONDecodeError:
                                    pass
            except Exception:
                continue

        return {
            "agent_id": agent_id,
            "activity": activity,
            "total_failures": total_failures,
            "total_recoveries": total_recoveries,
            "success_rate": (
                activity["completed_count"] / (activity["completed_count"] + activity["failed_count"])
                if (activity["completed_count"] + activity["failed_count"]) > 0 else None
            )
        }

    def generate_nova_summary(self) -> Dict[str, Any]:
        """Generate overall NOVA execution summary."""
        tasks = []
        for f in self.tasks_dir.glob("*.json"):
            try:
                tasks.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:
                continue

        status_counts = {}
        approval_counts = {}
        total_retries = 0
        total_failures = 0
        total_recoveries = 0

        for task in tasks:
            status = task.get("status", "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
            approval = task.get("approval_status", "unknown")
            approval_counts[approval] = approval_counts.get(approval, 0) + 1
            total_retries += task.get("retry_count", 0)
            total_failures += len(task.get("failure_reports", []))

            # Count recovery events
            log_file = self.execution_log_dir / f"{task.get('id')}.log"
            if log_file.exists():
                for line in log_file.read_text(encoding="utf-8").strip().split("\n"):
                    if line.strip():
                        try:
                            entry = json.loads(line)
                            if entry.get("phase") == "recovery":
                                total_recoveries += 1
                        except json.JSONDecodeError:
                            pass

        agents = self.agent_registry.list_agents()
        agent_summary = []
        for agent in agents:
            agent_summary.append({
                "agent_id": agent.get("agent_id"),
                "role": agent.get("role"),
                "available": agent.get("available"),
                "current_task": agent.get("current_task")
            })

        completed = status_counts.get("completed", 0)
        failed = status_counts.get("failed", 0) + status_counts.get("permanently_failed", 0)
        total = len(tasks)

        return {
            "total_tasks": total,
            "status_counts": status_counts,
            "approval_counts": approval_counts,
            "completed_count": completed,
            "failed_count": failed,
            "success_rate": (completed / total) if total > 0 else 0.0,
            "total_retries": total_retries,
            "total_failures": total_failures,
            "total_recoveries": total_recoveries,
            "agent_count": len(agents),
            "agents": agent_summary,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }

    # --- Monitoring Interface (structured JSON for dashboard) ---

    def get_dashboard_data(self) -> Dict[str, Any]:
        """Prepare structured data for a future dashboard."""
        summary = self.generate_nova_summary()
        tasks_data = []
        for f in self.tasks_dir.glob("*.json"):
            try:
                task = json.loads(f.read_text(encoding="utf-8"))
                tid = task.get("id")
                if tid:
                    tasks_data.append(self.get_task_execution_state(tid))
            except Exception:
                continue

        agents_data = []
        for agent in self.agent_registry.list_agents():
            aid = agent.get("agent_id")
            if aid:
                agents_data.append(self.get_agent_activity(aid))

        return {
            "summary": summary,
            "tasks": tasks_data,
            "agents": agents_data,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }

    def _cap_execution_logs(self, max_bytes: int = 1_000_000) -> None:
        """Rotate and cap execution log files to prevent unbounded growth.

        If any .log file under execution_log_dir exceeds max_bytes, it is
        truncated to its last max_bytes bytes (keeps newest content).
        """
        if not self.execution_log_dir:
            return
        for log_file in self.execution_log_dir.glob("*.log"):
            try:
                size = log_file.stat().st_size
                if size <= max_bytes:
                    continue
                # Read the tail (last portion) to preserve recent entries
                content = log_file.read_text(encoding="utf-8")
                lines = content.split("\n")
                # Calculate how many bytes to keep from the end
                kept = ""
                cumulative = 0
                for line in reversed(lines):
                    line_bytes = (line + "\n").encode("utf-8")
                    if cumulative + len(line_bytes) > max_bytes:
                        break
                    kept = line + "\n" + kept
                    cumulative += len(line_bytes)
                # Also keep a header with the original file info
                truncated_header = f"# Log truncated: original size {size} bytes, kept ~{cumulative} bytes\n"
                log_file.write_text(truncated_header + kept, encoding="utf-8")
            except Exception as e:
                logger.warning(f"Failed to cap log file {log_file}: {e}")

    def get_monitoring_status(self) -> Dict[str, Any]:
        """Return monitoring layer health status."""
        return {
            "status": "active",
            "tasks_dir": str(self.tasks_dir),
            "execution_log_dir": str(self.execution_log_dir),
            "monitoring_dir": str(self.monitoring_dir),
            "task_count": len(list(self.tasks_dir.glob("*.json"))),
            "agent_count": len(self.agent_registry.list_agents()),
            "log_count": len(list(self.execution_log_dir.glob("*.log"))) if self.execution_log_dir.exists() else 0
        }
