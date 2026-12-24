import json
import logging
import asyncio
from typing import Dict, Any, Optional
from pathlib import Path
from datetime import datetime, timezone

from .cursorflow_client import CursorFlowClient
from .task_validator import TaskValidator
from ..coordination import TaskClaimManager, AgentRegistry

logger = logging.getLogger("nova.bridge.dispatcher")

class TaskDispatcher:
    """
    Coordinates the flow of tasks from NOVA storage to CursorFlow execution.
    """
    def __init__(
        self,
        tasks_dir: Path,
        cursorflow_client: CursorFlowClient,
        validator: Optional[TaskValidator] = None
    ):
        self.tasks_dir = tasks_dir
        self.client = cursorflow_client
        self.validator = validator or TaskValidator()

    def _get_task_path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def _update_task(self, task_id: str, updates: Dict[str, Any]):
        path = self._get_task_path(task_id)
        if not path.exists():
            raise FileNotFoundError(f"Task {task_id} not found")

        task = json.loads(path.read_text(encoding="utf-8"))
        task.update(updates)
        task["updated_at"] = datetime.now(timezone.utc).isoformat()

        path.write_text(json.dumps(task, indent=2), encoding="utf-8")
        return task

    async def dispatch_task(self, task_id: str, mode: str = "dry-run") -> Dict[str, Any]:
        """
        Processes a single task: Validation -> Execution -> Persistence.
        """
        logger.info(f"Dispatching task {task_id} (mode={mode})")

        try:
            path = self._get_task_path(task_id)
            if not path.exists():
                return {"status": "error", "error": "Task file not found"}

            task = json.loads(path.read_text(encoding="utf-8"))
            description = task.get("description", "")
            approval_status = task.get("approval_status", "pending")

            # 1. Approval Check
            if approval_status != "approved":
                logger.warning(f"Task {task_id} blocked: approval_status is '{approval_status}'")
                return {
                    "status": "blocked",
                    "error": f"Task requires Architect approval (current: {approval_status})"
                }

            # 2. Validation
            is_valid, validation_result = self.validator.validate(description)
            if not is_valid:
                return self._update_task(task_id, {
                    "status": "rejected",
                    "error": validation_result
                })

            # 2b. Context File Validation
            context_files = task.get("context_files", [])
            if context_files:
                files_valid, files_result = self.validator.validate_context_files(
                    context_files,
                    self.tasks_dir.parent.parent # Project root
                )
                if not files_valid:
                    return self._update_task(task_id, {
                        "status": "error",
                        "error": files_result
                    })

            # 2. Update status to in_progress and record claim time
            self._update_task(task_id, {
                "status": "in_progress",
                "claimed_at": datetime.now(timezone.utc).isoformat()
            })

            # 3. Execution via CursorFlow
            # Note: The caller is expected to have entered the client's context
            # or we handle it here. For robustness, we assume the client is ready.
            result = await self.client.run_task(description, mode=mode)

            # 4. Final Update
            # Normalize CursorFlow status to NOVA status
            cf_status = result.get("status")
            verdict = result.get("verdict")

            # Extract implementation report from result
            # Prefer markdown for detailed reports, fallback to summary
            report = result.get("markdown") or result.get("summary") or ""

            if verdict == "block":
                status = "blocked"
            elif cf_status in ("success", "completed"):
                status = "completed"
            else:
                status = "failed"

            return self._update_task(task_id, {
                "status": status,
                "result": result,
                "implementation_report": report,
                "completed_at": datetime.now(timezone.utc).isoformat()
            })

        except Exception as e:
            logger.error(f"Failed to dispatch task {task_id}: {e}")
            try:
                return self._update_task(task_id, {
                    "status": "error",
                    "error": str(e)
                })
            except:
                return {"status": "error", "error": str(e)}
