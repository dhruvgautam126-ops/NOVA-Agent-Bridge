import json
import logging
import asyncio
import os
import uuid
from typing import Dict, Any, List, Optional, Set, Tuple
from pathlib import Path
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger("nova.execution_orchestrator")


class ExecutionPhase(str, Enum):
    VALIDATION = "validation"
    APPROVAL = "approval"
    ASSIGNMENT = "assignment"
    CLAIMING = "claiming"
    EXECUTION = "execution"
    COLLECTION = "collection"
    VERIFICATION = "verification"
    ARCHITECT_REVIEW = "architect_review"
    COMPLETION = "completion"


class OrchestratorStatus(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"


class ExecutionOrchestrator:
    """
    Central execution orchestrator for NOVA.
    Coordinates Architect, Developer, and Executor agents through a controlled task lifecycle.
    """

    def __init__(
        self,
        tasks_dir: Path,
        agent_registry,
        claim_manager,
        collab_manager,
        task_dispatcher,
        security_manager=None,
        max_retries: int = 2,
        execution_log_dir: Optional[Path] = None,
        retryable_errors: Optional[Tuple[str, ...]] = None,
        non_retryable_errors: Optional[Tuple[str, ...]] = None
    ):
        self.tasks_dir = tasks_dir
        self.agent_registry = agent_registry
        self.claim_manager = claim_manager
        self.collab_manager = collab_manager
        self.task_dispatcher = task_dispatcher
        self.security_manager = security_manager
        self.max_retries = max_retries

        self.execution_log_dir = execution_log_dir or (tasks_dir.parent / "execution_logs")
        self.execution_log_dir.mkdir(parents=True, exist_ok=True)

        self._retryable_errors = retryable_errors or ("timeout", "connection", "temporary", "rate_limit", "service_unavailable")
        self._non_retryable_errors = non_retryable_errors or ("validation", "approval", "permission", "security", "forbidden")

        self._execution_state: Dict[str, Any] = {}

    def _task_path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def _load_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        path = self._task_path(task_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_task(self, task_id: str, task: Dict[str, Any]):
        path = self._task_path(task_id)
        task["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp_path = path.with_name(f".{task_id}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(json.dumps(task, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def _log_execution(self, task_id: str, phase: str, message: str, data: Optional[Dict[str, Any]] = None):
        """Write structured execution log entry."""
        log_entry = {
            "task_id": task_id,
            "phase": phase,
            "message": message,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data or {}
        }
        log_file = self.execution_log_dir / f"{task_id}.log"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry) + "\n")
        logger.info(f"[{task_id}] {phase}: {message}")

    # Retryable error classification
    RETRYABLE_ERRORS = ("timeout", "connection", "temporary", "rate_limit", "service_unavailable")
    NON_RETRYABLE_ERRORS = ("validation", "approval", "permission", "security", "forbidden")

    def _is_duplicate_execution(self, task_id: str) -> bool:
        """Check if task has already been executed or is currently running."""
        task = self._load_task(task_id)
        if not task:
            return False
        status = task.get("status")
        if status in ("completed", "claimed"):
            return True
        if status == "in_progress":
            # Check if interrupted (stale)
            claimed_at = task.get("claimed_at")
            if claimed_at:
                try:
                    claimed_time = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
                    elapsed = (datetime.now(timezone.utc) - claimed_time).total_seconds()
                    if elapsed > 600:
                        return False  # Interrupted, allow recovery
                except Exception:
                    pass
            return True
        if status == "permanently_failed":
            return True
        return False

    def _is_interrupted(self, task_id: str) -> bool:
        """Detect if a task execution was interrupted (crashed)."""
        task = self._load_task(task_id)
        if not task:
            return False
        status = task.get("status")
        if status != "in_progress":
            return False
        claimed_at = task.get("claimed_at")
        if not claimed_at:
            return True
        try:
            claimed_time = datetime.fromisoformat(claimed_at.replace("Z", "+00:00"))
            elapsed = (datetime.now(timezone.utc) - claimed_time).total_seconds()
            return elapsed > 600
        except Exception:
            return True

    def _is_retryable_error(self, error: str) -> bool:
        """Classify whether an error is retryable."""
        if not error:
            return True
        error_lower = error.lower()
        for nr in self._non_retryable_errors:
            if nr in error_lower:
                return False
        for r in self._retryable_errors:
            if r in error_lower:
                return True
        # Default: retryable for unknown errors
        return True

    def _record_failure_report(self, task_id: str, error: str, attempt: int, retryable: bool):
        """Record structured failure report preserving previous attempts."""
        task = self._load_task(task_id)
        if not task:
            return
        if "failure_reports" not in task:
            task["failure_reports"] = []
        report = {
            "attempt": attempt,
            "error": error,
            "retryable": retryable,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        task["failure_reports"].append(report)
        task["last_error"] = error
        task["retry_count"] = attempt
        self._save_task(task_id, task)

        self.collab_manager.add_update(
            task_id, "system", "failure_report",
            f"Attempt {attempt} failed (retryable={retryable}): {error}"
        )

    def recover_interrupted_task(self, task_id: str, developer_agent_id: Optional[str] = None) -> Dict[str, Any]:
        """Recover an interrupted task after crash/restart."""
        task = self._load_task(task_id)
        if not task:
            return {"status": "error", "error": "Task not found"}

        # Never recover completed tasks
        if task.get("status") == "completed":
            return {"status": "already_completed", "message": "Task already completed, skipping"}

        # Revalidate approval
        if task.get("approval_status") != "approved":
            self._log_execution(task_id, "recovery", "Recovery blocked: approval not granted")
            return {"status": "blocked", "error": "Architect approval required before recovery"}

        # Revalidate dependencies
        dep_check = self.claim_manager.check_dependencies(task_id)
        if not dep_check.get("all_dependencies_met", False):
            return {"status": "blocked", "error": "Dependencies not met", "details": dep_check}

        # Release any stale claim
        claimed_by = task.get("claimed_by")
        if claimed_by:
            try:
                self.claim_manager.release_claim(task_id, claimed_by)
            except Exception:
                pass
            try:
                self.agent_registry.release_task(claimed_by)
            except Exception:
                pass

        # Reset task to pending for re-execution
        task["status"] = "pending"
        task["claimed_by"] = None
        task["claimed_at"] = None
        self._save_task(task_id, task)

        self._log_execution(task_id, "recovery", "Task recovered and reset to pending")
        self.collab_manager.add_update(
            task_id, "system", "recovery", "Task recovered after interruption"
        )

        return {
            "status": "pending",
            "message": "Task recovered after interruption, ready for re-execution",
            "task_id": task_id,
        }

    def recover_all_interrupted(self, developer_agent_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Scan and recover all interrupted tasks."""
        recovered = []
        for f in self.tasks_dir.glob("*.json"):
            try:
                task = json.loads(f.read_text(encoding="utf-8"))
                task_id = task.get("id")
                if task_id and self._is_interrupted(task_id):
                    result = self.recover_interrupted_task(task_id, developer_agent_id)
                    recovered.append({"task_id": task_id, "result": result})
            except Exception:
                continue
        return recovered

    def _acquire_recovery_lock(self, task_id: str) -> bool:
        """Prevent concurrent recovery of the same task."""
        lock_path = self.tasks_dir / ".locks" / f"{task_id}.recovery.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = __import__("os").open(str(lock_path), __import__("os").O_WRONLY | __import__("os").O_CREAT | __import__("os").O_EXCL, 0o644)
            __import__("os").write(fd, json.dumps({"timestamp": datetime.now(timezone.utc).isoformat()}).encode())
            __import__("os").close(fd)
            return True
        except FileExistsError:
            # Check if lock is stale (older than 5 minutes)
            try:
                lock_data = json.loads(lock_path.read_text())
                lock_time = datetime.fromisoformat(lock_data["timestamp"].replace("Z", "+00:00"))
                if (datetime.now(timezone.utc) - lock_time).total_seconds() > 300:
                    lock_path.unlink()
                    return self._acquire_recovery_lock(task_id)
            except Exception:
                pass
            return False

    def _release_recovery_lock(self, task_id: str):
        lock_path = self.tasks_dir / ".locks" / f"{task_id}.recovery.lock"
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass

    async def execute_task(
        self,
        task_id: str,
        developer_agent_id: Optional[str] = None,
        executor_mode: str = "dry-run"
    ) -> Dict[str, Any]:
        """
        Execute a single task through the full controlled lifecycle.

        Returns a result dict with status and details.
        """
        task = self._load_task(task_id)
        if not task:
            return {"status": "error", "error": "Task not found"}

        # --- Duplicate execution guard ---
        if self._is_duplicate_execution(task_id):
            self._log_execution(task_id, ExecutionPhase.VALIDATION.value, "Duplicate execution prevented")
            return {"status": "duplicate", "error": "Task already executed or in progress"}

        # --- Phase 1: Validation ---
        self._log_execution(task_id, ExecutionPhase.VALIDATION.value, "Starting validation")
        description = task.get("description", "")
        if not description or not description.strip():
            self._log_execution(task_id, ExecutionPhase.VALIDATION.value, "Empty description")
            return {"status": "error", "error": "Empty task description"}

        # Security check if security_manager provided
        if self.security_manager and not self.security_manager.check_safety_filter(description):
            self._log_execution(task_id, ExecutionPhase.VALIDATION.value, "Security safety filter failed")
            return {"status": "error", "error": "Task failed security safety validation"}

        # --- Phase 2: Approval verification ---
        self._log_execution(task_id, ExecutionPhase.APPROVAL.value, "Checking approval")
        approval_status = task.get("approval_status", "pending")
        if approval_status != "approved":
            self._log_execution(task_id, ExecutionPhase.APPROVAL.value, f"Blocked: {approval_status}")
            self.collab_manager.add_update(
                task_id, "system", "approval_check",
                f"Execution blocked: approval_status is '{approval_status}'"
            )
            return {"status": "blocked", "error": f"Task requires Architect approval (current: {approval_status})"}

        # --- Phase 3: Dependency check ---
        dep_check = self.claim_manager.check_dependencies(task_id)
        if not dep_check.get("all_dependencies_met", False):
            self._log_execution(task_id, ExecutionPhase.VALIDATION.value, "Dependencies not met", dep_check)
            return {"status": "blocked", "error": "Dependencies not completed", "details": dep_check}

        # --- Phase 4: Agent assignment & claiming ---
        self._log_execution(task_id, ExecutionPhase.ASSIGNMENT.value, "Assigning agent")
        agent_id = developer_agent_id or task.get("developer_id", "claude")

        # Verify agent exists and is available — no auto-registration
        agent = self.agent_registry.get_agent(agent_id)
        if not agent:
            self._log_execution(task_id, ExecutionPhase.ASSIGNMENT.value, f"Agent {agent_id} not found")
            return {"status": "error", "error": f"Agent {agent_id} not found; explicit registration required"}

        # Acquire recovery lock to prevent concurrent recovery
        if not self._acquire_recovery_lock(task_id):
            self._log_execution(task_id, ExecutionPhase.CLAIMING.value, "Recovery lock held, skipping")
            return {"status": "error", "error": "Task recovery in progress by another worker"}

        # Claim task atomically
        self._log_execution(task_id, ExecutionPhase.CLAIMING.value, f"Claiming for {agent_id}")
        claim_result = self.claim_manager.claim_task(task_id, agent_id)
        if "error" in claim_result:
            self._log_execution(task_id, ExecutionPhase.CLAIMING.value, f"Claim failed: {claim_result['error']}")
            self._release_recovery_lock(task_id)
            return {"status": "error", "error": claim_result["error"]}

        # Assign to agent registry
        try:
            self.agent_registry.assign_task(agent_id, task_id)
        except ValueError as e:
            self._log_execution(task_id, ExecutionPhase.ASSIGNMENT.value, f"Assignment failed: {e}")
            self.claim_manager.release_claim(task_id, agent_id)
            self._release_recovery_lock(task_id)
            return {"status": "error", "error": str(e)}

        # --- Phase 5: Execution ---
        self._log_execution(task_id, ExecutionPhase.EXECUTION.value, "Starting execution")
        self.collab_manager.add_update(
            task_id, agent_id, "execution_start", "Execution started by orchestrator"
        )

        retries = 0
        last_error = None
        result = None

        while retries <= self.max_retries:
            try:
                result = await self.task_dispatcher.dispatch_task(task_id, mode=executor_mode)
                if result.get("status") not in ("error",):
                    break
                last_error = result.get("error", "Execution returned error")
            except Exception as e:
                last_error = str(e)
                result = {"status": "error", "error": last_error}

            retryable = self._is_retryable_error(last_error or "")
            self._record_failure_report(task_id, last_error or "unknown", retries + 1, retryable)

            if not retryable:
                self._log_execution(task_id, ExecutionPhase.EXECUTION.value, f"Non-retryable error: {last_error}")
                break

            retries += 1
            if retries <= self.max_retries:
                self._log_execution(
                    task_id, ExecutionPhase.EXECUTION.value,
                    f"Execution attempt {retries} failed: {last_error}"
                )
                self.collab_manager.add_update(
                    task_id, "system", "retry",
                    f"Retry {retries}/{self.max_retries}: {last_error}"
                )
            else:
                break

        # --- Phase 6: Result collection & verification ---
        self._log_execution(task_id, ExecutionPhase.COLLECTION.value, "Collecting results")

        if result is None:
            result = {"status": "error", "error": last_error or "Unknown execution failure"}

        # --- Phase 7: Architect review (recorded, not blocking for now) ---
        self._log_execution(task_id, ExecutionPhase.ARCHITECT_REVIEW.value, "Recording for architect review")
        self.collab_manager.add_update(
            task_id, "system", "execution_result",
            f"Execution completed with status: {result.get('status')}"
        )

        # --- Phase 8: Completion / cleanup ---
        self._log_execution(task_id, ExecutionPhase.COMPLETION.value, "Finalizing")

        final_status = result.get("status") if result else "error"
        if final_status in ("error",) and result and not self._is_retryable_error(result.get("error", "")):
            # Mark as permanently failed
            task = self._load_task(task_id)
            if task:
                task["status"] = "permanently_failed"
                self._save_task(task_id, task)
            final_status = "permanently_failed"

        self.claim_manager.release_claim(task_id, agent_id)
        self.agent_registry.release_task(agent_id)
        self._release_recovery_lock(task_id)

        # Update shared context with execution summary
        self.collab_manager.update_shared_context(
            task_id, "last_execution_status", final_status
        )
        self.collab_manager.update_shared_context(
            task_id, "execution_completed_at", datetime.now(timezone.utc).isoformat()
        )

        return result

    async def execute_ready_tasks(
        self,
        developer_agent_id: Optional[str] = None,
        executor_mode: str = "dry-run"
    ) -> List[Dict[str, Any]]:
        """
        Find all tasks whose dependencies are met and approval is granted,
        then execute them in dependency order.
        """
        results = []
        # Find pending tasks
        pending_tasks = []
        for f in self.tasks_dir.glob("*.json"):
            try:
                task = json.loads(f.read_text(encoding="utf-8"))
                if task.get("status") == "pending" and task.get("approval_status") == "approved":
                    pending_tasks.append(task)
            except Exception:
                continue

        # Sort by dependency depth (tasks with fewer/no deps first)
        def dep_depth(task):
            return len(task.get("dependencies", []))

        pending_tasks.sort(key=dep_depth)

        for task in pending_tasks:
            task_id = task.get("id")
            if not task_id:
                continue
            # Check dependencies
            dep_check = self.claim_manager.check_dependencies(task_id)
            if not dep_check.get("all_dependencies_met", False):
                continue

            result = await self.execute_task(task_id, developer_agent_id, executor_mode)
            results.append({"task_id": task_id, "result": result})

        return results

    def get_execution_status(self, task_id: str) -> Dict[str, Any]:
        """Get current execution status and log for a task."""
        task = self._load_task(task_id)
        if not task:
            return {"error": "Task not found"}

        log_file = self.execution_log_dir / f"{task_id}.log"
        log_entries = []
        if log_file.exists():
            for line in log_file.read_text(encoding="utf-8").strip().split("\n"):
                if line.strip():
                    try:
                        log_entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass

        return {
            "task_id": task_id,
            "status": task.get("status"),
            "approval_status": task.get("approval_status"),
            "claimed_by": task.get("claimed_by"),
            "execution_log": log_entries
        }
