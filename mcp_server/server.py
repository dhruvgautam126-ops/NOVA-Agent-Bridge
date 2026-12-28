import json
import os
import uuid
import time
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

try:
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:
    from mcp.server.fastmcp import FastMCP

try:
    from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
    from nova.execution_orchestrator import ExecutionOrchestrator
    from nova.monitoring import NovaMonitoring
    from nova.security.manager import SecurityManager
    from nova.bridge.task_dispatcher import TaskDispatcher
    from nova.bridge.cursorflow_client import CursorFlowClient
    from nova.bridge.task_validator import TaskValidator
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
    from nova.execution_orchestrator import ExecutionOrchestrator
    from nova.monitoring import NovaMonitoring
    from nova.security.manager import SecurityManager
    from nova.bridge.task_dispatcher import TaskDispatcher
    from nova.bridge.cursorflow_client import CursorFlowClient
    from nova.bridge.task_validator import TaskValidator

ROOT = Path(r"D:\NOVA-Agent-Bridge").resolve()
TASKS = ROOT / "nova" / "tasks"
TASKS.mkdir(parents=True, exist_ok=True)

# Initialize coordination components
AGENT_REGISTRY = AgentRegistry(ROOT / "nova" / "agents")
CLAIM_MANAGER = TaskClaimManager(TASKS)
COLLAB_MANAGER = CollaborationManager(TASKS)
SECURITY_MANAGER = SecurityManager(agent_registry=AGENT_REGISTRY, tasks_dir=TASKS)
MONITORING = NovaMonitoring(TASKS, AGENT_REGISTRY)

# CursorFlow client setup — paths from env vars with safe defaults
CF_COMMAND = os.environ.get(
    "CURSORFLOW_EXECUTOR_CMD",
    r"C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe",
)
CF_ARGS_raw = os.environ.get("CURSORFLOW_PYTHON_ARGS", "-m cursorflow.cli mcp")
CF_ARGS = CF_ARGS_raw.split()
CF_ENV = {
    "PYTHONPATH": os.environ.get(
        "CURSORFLOW_PYTHON",
        r"C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\cursorflow",
    )
}

CURSORFLOW_CLIENT = CursorFlowClient(CF_COMMAND, CF_ARGS, CF_ENV)
TASK_DISPATCHER = TaskDispatcher(TASKS, CURSORFLOW_CLIENT, TaskValidator())

# Rate limiting for MCP tools
# Track request timestamps per tool; enforce max N requests per second per tool
_TOOL_REQUEST_TIMESTAMPS: Dict[str, List[float]] = {}
_TOOL_LOCK = threading.Lock()
_MAX_REQUESTS_PER_SECOND = 60  # Default cap to prevent flooding

ORCHESTRATOR = ExecutionOrchestrator(
    tasks_dir=TASKS,
    agent_registry=AGENT_REGISTRY,
    claim_manager=CLAIM_MANAGER,
    collab_manager=COLLAB_MANAGER,
    task_dispatcher=TASK_DISPATCHER,
    security_manager=SECURITY_MANAGER
)

mcp = FastMCP("NOVA Agent Bridge")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def safe_task_path(task_id: str) -> Path:
    if not task_id or any(c not in "0123456789abcdef-" for c in task_id.lower()):
        raise ValueError("Invalid task ID")

    path = (TASKS / f"{task_id}.json").resolve()

    if path.parent != TASKS.resolve():
        raise ValueError("Invalid task path")

    return path


def _verify_agent_authorization(agent_id: str, required_scope: str = "read") -> bool:
    """Verify agent is registered and authorized for the given scope."""
    if SECURITY_MANAGER is None:
        return True  # No security manager configured — allow (backward compat)
    return SECURITY_MANAGER.validate_permissions(agent_id, None, required_scope)

@mcp.tool()
def nova_status() -> dict:
    """Check NOVA bridge status and workspace availability."""
    return {
        "name": "NOVA",
        "status": "online",
        "workspace": str(ROOT),
        "task_storage": str(TASKS),
        "time": utc_now()
    }


@mcp.tool()
def nova_submit_task(
    description: str,
    architect_id: str = "claude",
    developer_id: str = "claude",
    executor_id: str = "cursorflow",
    context_files: list[str] = None
) -> dict:
    """Create a task record for later review. Does not execute code."""
    description = description.strip()

    if not description or len(description) > 10000:
        raise ValueError("Description must contain 1-10000 characters.")

    # CV-1: Verify architect authorization
    if not _verify_agent_authorization(architect_id, "write"):
        raise PermissionError(f"Agent '{architect_id}' not authorized to submit tasks")

    task_id = str(uuid.uuid4())

    task = {
        "id": task_id,
        "description": description,
        "status": "pending",
        "architect_id": architect_id,
        "developer_id": developer_id,
        "executor_id": executor_id,
        "context_files": context_files or [],
        "implementation_report": "",
        "approval_status": "pending",
        "review_history": [],
        "dependencies": [],
        "claimed_by": None,
        "collaboration_history": [],
        "shared_context": {},
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "claimed_at": None,
        "completed_at": None
    }

    safe_task_path(task_id).write_text(
        json.dumps(task, indent=2),
        encoding="utf-8"
    )

    return task


@mcp.tool()
def nova_update_task(
    task_id: str,
    status: str = None,
    implementation_report: str = None,
    approval_status: str = None,
    approval_comment: str = None,
    context_files: list[str] = None,
    claimed_at: str = None
) -> dict:
    """Update an existing task record with new information."""
    path = safe_task_path(task_id)

    if not path.is_file():
        return {"error": "Task not found"}

    # CV-1: Verify agent authorization for task updates
    # Extract agent_id from the task's developer_id or use a default check
    task = json.loads(path.read_text(encoding="utf-8"))
    developer_id = task.get("developer_id", "")

    if developer_id and not _verify_agent_authorization(developer_id, "write"):
        raise PermissionError(f"Agent '{developer_id}' not authorized to update task {task_id}")

    task = json.loads(path.read_text(encoding="utf-8"))

    # Track review history if approval_status changes
    if approval_status and approval_status != task.get("approval_status"):
        valid_statuses = ("pending", "approved", "rejected", "changes_requested")
        if approval_status not in valid_statuses:
            raise ValueError(f"Invalid approval_status. Must be one of {valid_statuses}")

        # Add to history
        review_entry = {
            "from": task.get("approval_status", "pending"),
            "to": approval_status,
            "comment": approval_comment or "",
            "timestamp": utc_now()
        }
        if "review_history" not in task:
            task["review_history"] = []
        task["review_history"].append(review_entry)
        task["approval_status"] = approval_status

    if status:
        task["status"] = status
    if implementation_report:
        task["implementation_report"] = implementation_report
    if context_files is not None:
        # Validate paths are within project root
        safe_files = []
        for f in context_files:
            try:
                # Basic safety check: no absolute paths or parent traversal outside root
                if Path(f).is_absolute() or ".." in f:
                    # In a real system, we'd resolve and check against ROOT
                    # For now, we'll just log/filter if it looks suspicious
                    continue
                safe_files.append(f)
            except:
                continue
        task["context_files"] = safe_files

    if claimed_at:
        task["claimed_at"] = claimed_at

    task["updated_at"] = utc_now()

    path.write_text(
        json.dumps(task, indent=2),
        encoding="utf-8"
    )

    return task


@mcp.tool()
def nova_get_task(task_id: str) -> dict:
    """Retrieve a task record using its ID."""
    path = safe_task_path(task_id)

    if not path.is_file():
        return {"error": "Task not found"}

    # CV-1: Verify agent authorization for task reads
    task = json.loads(path.read_text(encoding="utf-8"))
    developer_id = task.get("developer_id", "")
    if developer_id and not _verify_agent_authorization(developer_id, "read"):
        raise PermissionError(f"Agent '{developer_id}' not authorized to read task {task_id}")

    return json.loads(path.read_text(encoding="utf-8"))


# CV-2: Sensitive file path patterns to block
_SENSITIVE_PATTERNS = [
    r"\.env$",
    r"\.env\..+$",       # .env.*, .env.production, etc.
    r"\.key$",
    r"settings\.local\.json$",
    r"(^|\/)(\.git)(\/|$)",  # .git/ or bare .git
    r"nova/tasks/",
    r"nova/agents/",
    r"nova/logs/",
]

def _rate_limit_check(tool_name: str) -> bool:
    """Check if this tool call is within rate limits.

    Enforces MAX_REQUESTS_PER_SECOND per tool to prevent flooding.
    Allows the call if under the limit, denies if over.
    """
    with _TOOL_LOCK:
        now = time.monotonic()
        timestamps = _TOOL_REQUEST_TIMESTAMPS.get(tool_name, [])
        # Remove timestamps older than 1 second
        timestamps = [t for t in timestamps if now - t < 1.0]
        _TOOL_REQUEST_TIMESTAMPS[tool_name] = timestamps
        if len(timestamps) >= _MAX_REQUESTS_PER_SECOND:
            return False
        timestamps.append(now)
        _TOOL_REQUEST_TIMESTAMPS[tool_name] = timestamps
        return True

def _is_sensitive_path(relative_path: str) -> bool:
    """Check if a relative path matches a sensitive file pattern (CV-2)."""
    import re
    # Normalize: strip whitespace, convert backslashes to forward slashes
    normalized = relative_path.strip().replace("\\", "/").lower()
    for pattern in _SENSITIVE_PATTERNS:
        if re.search(pattern, normalized):
            return True
    return False

@mcp.tool()
def nova_read_project_file(relative_path: str) -> dict:
    """Read a text file inside the NOVA workspace only."""
    if not relative_path or len(relative_path) > 500:
        raise ValueError("Invalid relative path.")

    # CV-2: Block sensitive file patterns
    if _is_sensitive_path(relative_path):
        raise ValueError(f"Access to '{relative_path}' is blocked for security reasons.")

    requested = Path(relative_path)

    if requested.is_absolute():
        raise ValueError("Absolute paths are not permitted.")

    target = (ROOT / requested).resolve()

    if not target.is_relative_to(ROOT):
        raise ValueError("Access outside NOVA workspace is forbidden.")

    if not target.is_file():
        return {"error": "File not found"}

    if target.stat().st_size > 200000:
        raise ValueError("File exceeds the 200 KB read limit.")

    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {"error": "File is not UTF-8 text."}

    return {
        "path": str(target.relative_to(ROOT)),
        "content": content
    }


@mcp.tool()
def nova_register_agent(
    agent_id: str,
    role: str,
    capabilities: list[str] = None,
    metadata: dict = None
) -> dict:
    """Register an agent with NOVA coordination."""
    if not _rate_limit_check("nova_register_agent"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return AGENT_REGISTRY.register_agent(
        agent_id=agent_id,
        role=role,
        capabilities=capabilities or [],
        metadata=metadata or {}
    )


@mcp.tool()
def nova_claim_task(task_id: str, agent_id: str) -> dict:
    """Atomically claim a task for execution."""
    if not _rate_limit_check("nova_claim_task"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return CLAIM_MANAGER.claim_task(task_id, agent_id)


@mcp.tool()
def nova_release_claim(task_id: str, agent_id: str) -> dict:
    """Release a task claim."""
    if not _rate_limit_check("nova_release_claim"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return CLAIM_MANAGER.release_claim(task_id, agent_id)


@mcp.tool()
def nova_check_dependencies(task_id: str) -> dict:
    """Check if all task dependencies are completed."""
    if not _rate_limit_check("nova_check_dependencies"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return CLAIM_MANAGER.check_dependencies(task_id)


@mcp.tool()
def nova_add_collaboration_update(
    task_id: str,
    agent_id: str,
    update_type: str,
    content: str,
    metadata: dict = None
) -> dict:
    """Add a structured update to task collaboration history."""
    if not _rate_limit_check("nova_add_collaboration_update"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return COLLAB_MANAGER.add_update(
        task_id=task_id,
        agent_id=agent_id,
        update_type=update_type,
        content=content,
        metadata=metadata or {}
    )


@mcp.tool()
def nova_get_collaboration_history(task_id: str) -> list:
    """Retrieve collaboration history for a task."""
    if not _rate_limit_check("nova_get_collaboration_history"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return COLLAB_MANAGER.get_collaboration_history(task_id)


@mcp.tool()
def nova_update_shared_context(task_id: str, context_key: str, context_value: str) -> dict:
    """Update shared context for a task."""
    if not _rate_limit_check("nova_update_shared_context"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return COLLAB_MANAGER.update_shared_context(
        task_id=task_id,
        context_key=context_key,
        context_value=context_value
    )


# --- Phase 3.4 MCP Tools: Execution, Monitoring, Recovery, Security ---

@mcp.tool()
async def nova_execute_task(task_id: str, developer_agent_id: str = None, mode: str = "dry-run") -> dict:
    """Execute a task through the full controlled lifecycle (requires approval)."""
    if not _rate_limit_check("nova_execute_task"):
        raise PermissionError("Rate limit exceeded: too many requests")
    try:
        async with CURSORFLOW_CLIENT:
            return await ORCHESTRATOR.execute_task(
                task_id=task_id,
                developer_agent_id=developer_agent_id,
                executor_mode=mode
            )
    except Exception as e:
        return {"status": "error", "error": str(e)}


@mcp.tool()
def nova_recover_interrupted_task(task_id: str, developer_agent_id: str = None) -> dict:
    """Recover an interrupted or crashed task after validation & dependency checks."""
    if not _rate_limit_check("nova_recover_interrupted_task"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return ORCHESTRATOR.recover_interrupted_task(task_id, developer_agent_id)


@mcp.tool()
def nova_recover_all_interrupted(developer_agent_id: str = None) -> list:
    """Scan and recover all interrupted tasks across the workspace."""
    if not _rate_limit_check("nova_recover_all_interrupted"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return ORCHESTRATOR.recover_all_interrupted(developer_agent_id)


@mcp.tool()
def nova_get_task_execution_state(task_id: str) -> dict:
    """Get detailed current execution state and timing for a task."""
    if not _rate_limit_check("nova_get_task_execution_state"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return MONITORING.get_task_execution_state(task_id)


@mcp.tool()
def nova_get_agent_activity(agent_id: str) -> dict:
    """Track agent availability, active/completed tasks, and failure metrics."""
    if not _rate_limit_check("nova_get_agent_activity"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return MONITORING.get_agent_activity(agent_id)


@mcp.tool()
def nova_get_execution_history(task_id: str) -> list:
    """Retrieve chronological execution log events for a task."""
    if not _rate_limit_check("nova_get_execution_history"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return MONITORING.get_execution_history(task_id)


@mcp.tool()
def nova_generate_task_report(task_id: str) -> dict:
    """Generate comprehensive execution report for a task."""
    if not _rate_limit_check("nova_generate_task_report"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return MONITORING.generate_task_report(task_id)


@mcp.tool()
def nova_generate_agent_report(agent_id: str) -> dict:
    """Generate activity and success rate report for an agent."""
    if not _rate_limit_check("nova_generate_agent_report"):
        raise PermissionError("Rate limit exceeded: too many requests")
    return MONITORING.generate_agent_report(agent_id)


@mcp.tool()
def nova_generate_nova_summary() -> dict:
    """Generate high-level system execution summary and success rates."""
    return MONITORING.generate_nova_summary()


@mcp.tool()
def nova_get_dashboard_data() -> dict:
    """Retrieve consolidated monitoring data for dashboard consumption."""
    return MONITORING.get_dashboard_data()


@mcp.tool()
def nova_get_security_status() -> dict:
    """Retrieve security manager status, policy settings, and audit logs."""
    return SECURITY_MANAGER.get_security_status()



if __name__ == "__main__":
    mcp.run(transport="stdio")
