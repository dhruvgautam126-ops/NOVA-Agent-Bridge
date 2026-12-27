# NOVA Agent Bridge

A **multi-agent coordination and MCP orchestration layer** that lets **Architect**, **Developer**, and **Executor** AI agents register, claim tasks atomically, collaborate over shared context, validate safety, and dispatch approved tasks to **[CursorFlow](https://github.com/dhruvgautam126-ops/cursorflow)** over MCP stdio.

> **Branch status:** `main` contains the **Phase 3.4 baseline** plus the independent **Phase 3.5 Step 1 architecture & security audit** ([`docs/phase_3_5_step1_audit.md`](docs/phase_3_5_step1_audit.md)). See [Security Status & Tracked Findings](#security-status--tracked-findings) before running outside a trusted local environment.

---

## Core Architecture

```text
  Architect / Developer / Executor Agents (MCP Clients)
                          │
                          ▼
            ┌───────────────────────────┐
            │   mcp_server/server.py    │   23 @mcp.tool() endpoints (FastMCP)
            └─────────────┬─────────────┘
                          │
       ┌──────────────────┼──────────────────┐
       ▼                  ▼                  ▼
  coordination.py   execution_orchestrator.py  monitoring.py
  - AgentRegistry   - Controlled lifecycle     - Execution state
  - TaskClaimMgr    - Approval gating          - Agent activity
    (O_EXCL locks)  - Interrupted recovery     - Reports & dashboard
  - CollaborationMgr
                          │
                          ▼
               nova/security/manager.py
               - Command safety filter & limits
               - Permission scopes & audit log
                          │
                          ▼
                    nova/bridge/
               - TaskValidator (pattern + path checks)
               - TaskDispatcher (validation → run → persist)
               - CursorFlowClient (MCP stdio client)
                          │
                          ▼
                  CursorFlow MCP Server
                  (defaults to dry-run)
```

---

## Modules

| Path | Responsibility |
| --- | --- |
| [`mcp_server/server.py`](mcp_server/server.py) | FastMCP stdio server registering **23 `nova_*` MCP tools** for coordination, execution, recovery, monitoring, reporting, and security status. |
| [`nova/coordination.py`](nova/coordination.py) | `AgentRegistry`, `TaskClaimManager` (atomic `O_EXCL` claim locks & lease handling), and `CollaborationManager` (updates, shared context, dependency checks). |
| [`nova/execution_orchestrator.py`](nova/execution_orchestrator.py) | `ExecutionOrchestrator` managing `ExecutionPhase` & `OrchestratorStatus` transitions from validation and approval through execution, result collection, recovery, and completion. |
| [`nova/monitoring.py`](nova/monitoring.py) | `NovaMonitoring` for task execution state, agent activity metrics, chronological execution history, task/agent reports, system summary, and dashboard payloads. |
| [`nova/security/manager.py`](nova/security/manager.py) | `SecurityManager` defining timeout/output limits, command safety filters, permission scopes, and security event logging. |
| [`nova/bridge/cursorflow_client.py`](nova/bridge/cursorflow_client.py) | Async MCP stdio client (`CursorFlowClient`) invoking `cursorflow_run_task` and `cursorflow_status`. |
| [`nova/bridge/task_dispatcher.py`](nova/bridge/task_dispatcher.py) | `TaskDispatcher` loading task JSON, checking approval status, validating descriptions/context paths, dispatching to CursorFlow, and persisting reports. |
| [`nova/bridge/task_validator.py`](nova/bridge/task_validator.py) | `TaskValidator` blocking dangerous shell patterns (`powershell`, `cmd.exe`, `rm -rf`, `del /s`, `format c:`, `mklink`, `reg add`, `net user`, `Invoke-Expression`, `iex`) and preventing path traversal outside the project root. |
| [`nova/bridge/main.py`](nova/bridge/main.py) | CLI entry point (`python -m nova.bridge.main <task_id> [mode]`) wired via environment variables. |

---

## MCP Tool Inventory (23 Tools)

### Core, Tasks & Collaboration
- `nova_status` — Workspace and bridge health check
- `nova_submit_task` — Create a task record (does not execute)
- `nova_update_task` — Update task fields
- `nova_get_task` — Retrieve a task record
- `nova_read_project_file` — Read a UTF-8 file inside the workspace root
- `nova_register_agent` — Register an agent with role metadata
- `nova_claim_task` / `nova_release_claim` — Acquire or release an atomic task claim
- `nova_check_dependencies` — Check task dependency status
- `nova_add_collaboration_update` / `nova_get_collaboration_history` — Record and fetch agent collaboration notes
- `nova_update_shared_context` — Update shared key/value context on a task

### Execution & Recovery
- `nova_execute_task(task_id, developer_agent_id?, mode="dry-run")` — Run the controlled task lifecycle (`dry-run` by default)
- `nova_recover_interrupted_task(task_id, developer_agent_id?)` — Recover a single interrupted task
- `nova_recover_all_interrupted(developer_agent_id?)` — Scan and recover interrupted tasks

### Monitoring, Reporting & Security
- `nova_get_task_execution_state` — Current phase and timing for a task
- `nova_get_agent_activity` — Agent availability, task counts, and failures
- `nova_get_execution_history` — Chronological task event log
- `nova_generate_task_report` / `nova_generate_agent_report` — Detailed reports
- `nova_generate_nova_summary` — System-wide summary and success rates
- `nova_get_dashboard_data` — Consolidated dashboard payload
- `nova_get_security_status` — Policy settings, denied commands, and audit count

---

## Quick Start

### Requirements
- Python 3.11+
- `mcp` (FastMCP / MCP stdio client & server)
- `pytest` (for running the test suite)
- Optional: **[CursorFlow](https://github.com/dhruvgautam126-ops/cursorflow)** for task execution via MCP

### Environment Variables
Configure the CursorFlow bridge executor via environment variables (used by [`nova/bridge/main.py`](nova/bridge/main.py)):
- `CURSORFLOW_EXECUTOR_CMD` — Python executable path for CursorFlow
- `CURSORFLOW_PYTHON_ARGS` — Arguments (default: `-m cursorflow.cli mcp`)
- `CURSORFLOW_PYTHON` — `PYTHONPATH` pointing to the CursorFlow checkout

### Running
```powershell
# Run the MCP server over stdio
python mcp_server/server.py

# Dispatch a single approved task (defaults to dry-run)
python -m nova.bridge.main <task_id> dry-run
```

### Testing
```powershell
pytest -q
```
Test suites live in [`tests/`](tests/): `test_bridge.py`, `test_collaboration_schema.py`, `test_phase_3_2.py`, `test_phase_3_3.py`, `test_phase_3_4_step1.py`–`test_phase_3_4_step4.py`, and `test_status_mapping.py` (83 passing tests reported on the Phase 3.4 baseline in [`docs/phase_3_5_step1_audit.md`](docs/phase_3_5_step1_audit.md)).

---

## Security Status & Tracked Findings

NOVA defaults to **`dry-run`** mode, enforces **Architect approval** before dispatch, validates descriptions/context paths with `TaskValidator`, and confines file operations to the workspace.

The independent read-only audit on `main` ([`docs/phase_3_5_step1_audit.md`](docs/phase_3_5_step1_audit.md)) flagged several items currently tracked for Phase 3.5+ remediation — including MCP caller authentication (`CV-1`), sensitive-file filtering in `nova_read_project_file` (`CV-2`), stricter Windows separator handling in `safe_task_path` (`CV-3`), fail-closed `SecurityManager.validate_permissions` (`CV-4`), and concurrency/recovery refinements (`H-1`–`H-7`). Treat `main` as a **local trusted-development baseline** until those remediation branches are merged.

---

## Documentation
- [`docs/phase_3_4_step5.md`](docs/phase_3_4_step5.md) — Phase 3.4 MCP tools & permissions overview
- [`docs/phase_3_5_step1_audit.md`](docs/phase_3_5_step1_audit.md) — Independent architecture & security audit

## Related Project
- **[CursorFlow](https://github.com/dhruvgautam126-ops/cursorflow)** — Safety-first AI desktop companion cursor & MCP execution hub
- **[GestureFlow AI](https://github.com/dhruvgautam126-ops/Gestureflow-ai)** — Offline 3D computer-vision & voice OS controller
