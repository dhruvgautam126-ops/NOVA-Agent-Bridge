import asyncio
import logging
import os
import sys
from pathlib import Path

from nova.bridge.cursorflow_client import CursorFlowClient
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.task_validator import TaskValidator

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/bridge.log")
    ]
)

logger = logging.getLogger("nova.bridge.main")

async def run_bridge(task_id: str, mode: str = "dry-run"):
    """
    Main entry point to run the bridge for a specific task.
    In a real scenario, this might be a long-running service polling for tasks.
    """
    root = Path(r"D:\NOVA-Agent-Bridge").resolve()
    tasks_dir = root / "nova" / "tasks"

    # CursorFlow client setup — paths from env vars with safe defaults
    cf_command = os.environ.get(
        "CURSORFLOW_EXECUTOR_CMD",
        r"C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe",
    )
    cf_args_raw = os.environ.get("CURSORFLOW_PYTHON_ARGS", "-m cursorflow.cli mcp")
    cf_args = cf_args_raw.split()
    cf_env = {
        "PYTHONPATH": os.environ.get(
            "CURSORFLOW_PYTHON",
            r"C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\cursorflow",
        )
    }

    client = CursorFlowClient(cf_command, cf_args, cf_env)

    try:
        async with client:
            dispatcher = TaskDispatcher(
                tasks_dir=tasks_dir,
                cursorflow_client=client,
                validator=TaskValidator()
            )

            result = await dispatcher.dispatch_task(task_id, mode=mode)
            print(f"Task {task_id} result: {result.get('status')}")
            return result
    except Exception as e:
        logger.error(f"Bridge execution failed: {e}")
        return {"status": "error", "error": str(e)}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m nova.bridge.main <task_id> [mode]")
        sys.exit(1)

    tid = sys.argv[1]
    m = sys.argv[2] if len(sys.argv) > 2 else "dry-run"

    asyncio.run(run_bridge(tid, m))
