import json
import tempfile
import shutil
from pathlib import Path
import pytest
from unittest.mock import AsyncMock
import asyncio

from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.cursorflow_client import CursorFlowClient
from nova.bridge.task_validator import TaskValidator


def test_dispatcher_atomic_write_and_update():
    temp_dir = tempfile.mkdtemp()
    tasks_dir = Path(temp_dir) / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)

    task_id = "atomic-task-1"
    (tasks_dir / f"{task_id}.json").write_text(json.dumps({
        "id": task_id,
        "description": "print('hello')",
        "status": "pending",
        "approval_status": "approved",
        "dependencies": []
    }), encoding="utf-8")

    client = CursorFlowClient("python", ["-c", "pass"], {})
    client.run_task = AsyncMock(return_value={"status": "success", "markdown": "done"})

    dispatcher = TaskDispatcher(tasks_dir, client, TaskValidator())
    res = asyncio.run(dispatcher.dispatch_task(task_id))

    assert res["status"] == "completed"
    assert res["implementation_report"] == "done"

    saved = json.loads((tasks_dir / f"{task_id}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "completed"
    assert "updated_at" in saved

    shutil.rmtree(temp_dir)
