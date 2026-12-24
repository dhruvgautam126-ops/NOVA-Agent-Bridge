# NOVA Agent Bridge — MCP Tools & Permissions (Phase 3.4 Step 5)

## Overview
Phase 3.4 exposes controlled task execution, monitoring, recovery, and security
operations through the NOVA MCP server. All tools are registered in
`mcp_server/server.py` via `FastMCP` (mcp 2.x `MCPServer`).

## Tool Inventory

### Core / Coordination
| Tool | Description |
|------|-------------|
| `nova_status` | Workspace & bridge health check |
| `nova_submit_task` | Create a task record (no execution) |
| `nova_update_task` | Update task fields |
| `nova_update_shared_context` | Update shared context for a task |

### Execution (Phase 3.4)
| Tool | Description |
|------|-------------|
| `nova_execute_task(task_id, developer_agent_id?, mode?)` | Run full controlled lifecycle (dry-run default) |
| `nova_recover_interrupted_task(task_id, developer_agent_id?)` | Recover a crashed/interrupted task |
| `nova_recover_all_interrupted(developer_agent_id?)` | Scan & recover all interrupted tasks |

### Monitoring & Reporting (Phase 3.4)
| Tool | Description |
|------|-------------|
| `nova_get_task_execution_state(task_id)` | Current state + timing for a task |
| `nova_get_agent_activity(agent_id)` | Agent availability, task counts, failures |
| `nova_get_execution_history(task_id)` | Chronological event log |
| `nova_generate_task_report(task_id)` | Comprehensive task execution report |
| `nova_generate_agent_report(agent_id)` | Agent activity & success-rate report |
| `nova_generate_nova_summary()` | System-wide summary & success rates |
| `nova_get_dashboard_data()` | Consolidated dashboard payload |

### Security (Phase 3.4)
| Tool | Description |
|------|-------------|
| `nova_get_security_status()` | Policy settings, denied commands, audit count |

## Permissions & Safety
- **Command safety filter**: `SecurityManager` blocks dangerous commands
  (`rm -rf`, `sudo`, `format`, etc.) before dispatch.
- **Resource limits**: Per-task timeout (default 300s) and output size cap (1 MB).
- **Restricted workspace**: All file operations scoped to project root.
- **Approval gating**: `nova_execute_task` requires an approval step before
  assignment/execution; defaults to `dry-run` mode (no real code execution).
- **Recovery locks**: Prevent concurrent recovery of the same task.

## End-to-End Verification
Full regression suite: 49 tests across Phase 3.1–3.4 — all passing.