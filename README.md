<div align="center">

<picture>
  <img src="docs/assets/nova-hero.webp" alt="NOVA — Multi-Agent Coordination & MCP Orchestration Bridge" width="100%" />
</picture>

<br />

<p>
  <img src="https://img.shields.io/badge/Python-3.14-0B0B10?style=flat-square&logo=python&logoColor=8B5CF6&labelColor=12121A" alt="Python 3.14" />
  <img src="https://img.shields.io/badge/MCP-2.4.1%20stdio-0B0B10?style=flat-square&labelColor=12121A&color=8B5CF6" alt="MCP 2.4.1 stdio" />
  <img src="https://img.shields.io/badge/Tools-23%20endpoints-0B0B10?style=flat-square&labelColor=12121A&color=8B5CF6" alt="23 MCP tools" />
  <img src="https://img.shields.io/badge/Tests-122%20passing%20(tests%2F)-0B0B10?style=flat-square&labelColor=12121A&color=34D399" alt="122 passing tests" />
  <img src="https://img.shields.io/badge/Default%20Mode-dry--run-0B0B10?style=flat-square&labelColor=12121A&color=FBBF24" alt="dry-run default" />
</p>

**A local, security-gated multi-agent coordination and MCP orchestration layer** connecting Architect, Developer, and Executor agent workflows over atomic task storage, explicit approval boundaries, and a `dry-run`-first execution bridge.

<p>
  <a href="#system-architecture">Architecture</a> ·
  <a href="#task-execution-lifecycle">Lifecycle</a> ·
  <a href="#security-architecture">Security</a> ·
  <a href="#integration-overview">Integrations</a> ·
  <a href="#installation-and-setup">Setup</a> ·
  <a href="#development-roadmap">Roadmap</a> ·
  <a href="#current-limitations">Limitations</a>
</p>

</div>

---

> **Status notice:** This repository is at detached `HEAD` `828f821` (Phase 3.5) with active working-tree updates spanning Phase 3.6–3.7. Core coordination, orchestration, monitoring, security, and bridge modules are **implemented and tested** (`122 passed` in `tests/`). Live external **CursorFlow** server dispatch and **Claude Desktop** client connectivity are **not verified in the current session**, and **ChatGPT** exists only as a local agent-role record. See [Integration Overview](#integration-overview) and [Current Limitations](#current-limitations) for exact dispositions.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Vision and Objectives](#vision-and-objectives)
3. [Key Capabilities](#key-capabilities)
4. [System Architecture](#system-architecture)
5. [Architecture Explanation](#architecture-explanation)
6. [Task Execution Lifecycle](#task-execution-lifecycle)
7. [Security Architecture](#security-architecture)
8. [Integration Overview](#integration-overview)
9. [Technology Stack](#technology-stack)
10. [Repository Structure](#repository-structure)
11. [Installation and Setup](#installation-and-setup)
12. [Configuration](#configuration)
13. [Running NOVA](#running-nova)
14. [Testing](#testing)
15. [Development Roadmap](#development-roadmap)
16. [Current Limitations](#current-limitations)
17. [Contribution and Project Information](#contribution-and-project-information)

---

## Project Overview

**NOVA Agent Bridge** is a Python-based control plane for coordinating multiple AI agent roles around structured, auditable task execution on a local workspace. Instead of allowing agents to run uncoordinated shell commands or overwrite shared state directly, NOVA exposes a **FastMCP `stdio` server** backed by filesystem-atomic task records, role-based authorization rules, safety validation, execution orchestration, crash recovery, and monitoring.

Every task passes through explicit gates before it can be dispatched:

- **Explicit registration** — Agents must be registered in `nova/agents/` with an `architect`, `developer`, or `executor` role. Auto-registration during execution is disabled.
- **Fail-closed authorization** — `SecurityManager` denies unknown agents, unknown tasks, unconfigured managers, disallowed scopes, and non-owner access.
- **Approval gating** — Tasks start with `approval_status: "pending"` and are blocked from execution until marked `"approved"`.
- **Atomic coordination** — Task claims use `os.O_EXCL` lock files with a unified `600s` lease timeout and dependency cycle detection.
- **Safe execution default** — Both `nova_execute_task` and the CLI dispatcher default to `mode="dry-run"`.

---

## Vision and Objectives

Modern AI-assisted development often fragments planning, implementation, execution, and review across disconnected tools. NOVA is built to serve as a disciplined, transparent bridge between those roles.

| Objective | How NOVA Approaches It |
| --- | --- |
| **Deterministic coordination** | JSON task records in `nova/tasks/` with `O_EXCL` claim locks, `RLock` registry guards, and temp-file + `fsync` + `os.replace` writes. |
| **Safety before autonomy** | Mandatory `approval_status == "approved"` checks, sensitive-file blocking, command regex filtering, and `dry-run` default mode. |
| **Role separation** | Distinct `architect`, `developer`, and `executor` roles governed by `SecurityManager.SCOPE_ROLES`. |
| **Recoverable execution** | Error classification separating retryable vs. non-retryable failures, connection-error rollback (`in_progress → pending`), and stale-task recovery. |
| **Honest observability** | Structured per-task JSONL execution logs, collaboration timelines, agent activity metrics, and JSON dashboard payloads. |

---

## Key Capabilities

| Area | Implemented Capability | Primary Module |
| --- | --- | --- |
| **MCP Control Plane** | 23 `@mcp.tool()` endpoints served via FastMCP (`mcp 2.4.1`) over `stdio` transport | [`mcp_server/server.py`](mcp_server/server.py) |
| **Agent Registry** | Role-validated registration (`architect`, `developer`, `executor`), availability tracking, `threading.RLock` + atomic replace | [`nova/coordination.py`](nova/coordination.py) |
| **Task Claiming & Leasing** | Atomic `os.O_CREAT \| os.O_EXCL` lock files, `600s` lease expiration, idempotent re-claim, recursive `detect_cycle()` | [`nova/coordination.py`](nova/coordination.py) |
| **Collaboration Context** | Structured `collaboration_history` updates and `shared_context` key-value storage per task | [`nova/coordination.py`](nova/coordination.py) |
| **Controlled Orchestration** | 9 `ExecutionPhase` states, duplicate execution guard, explicit agent gate, retry loop (`max_retries=2`), failure reports | [`nova/execution_orchestrator.py`](nova/execution_orchestrator.py) |
| **Crash & Error Recovery** | `recover_interrupted_task()` / `recover_all_interrupted()` for stale `in_progress` (> `600s`); `.recovery.lock` (`300s` stale threshold) | [`nova/execution_orchestrator.py`](nova/execution_orchestrator.py) |
| **Security Policy & RBAC** | Fail-closed `validate_permissions()`, `SCOPE_ROLES`, command safety filter, resource limits (`300s` / `10 MB`), audit log | [`nova/security/manager.py`](nova/security/manager.py) |
| **Execution Bridge** | `TaskValidator` (10 command regexes + context path checks), atomic `TaskDispatcher` with rollback, async `CursorFlowClient` | [`nova/bridge/`](nova/bridge/) |
| **Monitoring & Reports** | Per-task state & timing, `300s` TTL agent activity cache, chronological event logs, summaries, dashboard JSON | [`nova/monitoring.py`](nova/monitoring.py) |

<details>
<summary><strong>View full 23-tool MCP endpoint inventory</strong></summary>

<br />

| Category | Tool | Rate Limited (`60/s`) | Notes |
| --- | --- | :---: | --- |
| **Core & Tasks** | `nova_status` | No | Workspace, storage path, and UTC timestamp |
| **Core & Tasks** | `nova_submit_task` | No | Creates `pending` task; checks `architect_id` for `write` scope |
| **Core & Tasks** | `nova_update_task` | No | Updates task & review history; checks `developer_id` for `write` scope |
| **Core & Tasks** | `nova_get_task` | No | Reads task record; checks `developer_id` for `read` scope |
| **Core & Tasks** | `nova_read_project_file` | No | Reads UTF-8 workspace file (`<= 200 KB`); blocks CV-2 sensitive patterns |
| **Coordination** | `nova_register_agent` | Yes | Registers agent JSON in `nova/agents/` |
| **Coordination** | `nova_claim_task` | Yes | Acquires `O_EXCL` claim lock and checks dependencies/cycles |
| **Coordination** | `nova_release_claim` | Yes | Releases claim lock held by `agent_id` |
| **Coordination** | `nova_check_dependencies` | Yes | Reports pending or missing task dependencies |
| **Collaboration** | `nova_add_collaboration_update` | Yes | Appends structured update to `collaboration_history` |
| **Collaboration** | `nova_get_collaboration_history` | Yes | Returns chronological collaboration updates |
| **Collaboration** | `nova_update_shared_context` | Yes | Sets key/value in task `shared_context` |
| **Execution** | `nova_execute_task` | Yes | Runs `ExecutionOrchestrator.execute_task` (`mode="dry-run"` default) |
| **Recovery** | `nova_recover_interrupted_task` | Yes | Recovers a single stale `in_progress` task (> `600s`) |
| **Recovery** | `nova_recover_all_interrupted` | Yes | Scans `nova/tasks/` and recovers all interrupted tasks |
| **Monitoring** | `nova_get_task_execution_state` | Yes | Current status, timing, retries, recovery events |
| **Monitoring** | `nova_get_agent_activity` | Yes | Availability & task counts (`300s` in-memory cache) |
| **Monitoring** | `nova_get_execution_history` | Yes | Sorted JSONL events from `nova/execution_logs/` |
| **Reporting** | `nova_generate_task_report` | Yes | Consolidated per-task execution & review report |
| **Reporting** | `nova_generate_agent_report` | Yes | Per-agent activity, failure, recovery, and success rate |
| **Reporting** | `nova_generate_nova_summary` | No | Workspace-wide task/agent/approval summary |
| **Reporting** | `nova_get_dashboard_data` | No | Combined JSON payload for future dashboard UI |
| **Security** | `nova_get_security_status` | No | Active flag, project restriction, denied count, event count |

</details>

---

## System Architecture

The diagram below maps **actual modules, communication paths, and trust boundaries** present in the repository. Unverified live connections, agent-only records, and empty placeholders are visually separated from implemented and tested code.

![NOVA System Architecture](docs/assets/nova-architecture.svg)

---

## Architecture Explanation

### Layer 1 — External Clients & Agent Identities
NOVA is designed for MCP `stdio` clients and role-based agent records:
- **Claude Desktop** is the intended MCP host client, though no `claude_desktop_config.json` exists in the repository and live client connectivity was not verified in the current session.
- **ChatGPT / External Planners** represent an external planning workflow. `nova/agents/chatgpt.json` is stored locally as a `developer` role record; there is **no** OpenAI or Anthropic SDK/API client in this repository.
- **CLI Entry Point (`nova/bridge/main.py`)** provides direct command-line dispatch (`python -m nova.bridge.main <task_id> [mode]`) straight to `TaskDispatcher`, bypassing the MCP server layer.
- **Registered Agents (`nova/agents/*.json`)** currently contain 6 agent files on disk: `arch-1` (`architect`), `dev-1` (`developer`), `dev-2` (`developer`), `exec-1` (`executor`), `claude` (`developer`), and `chatgpt` (`developer`).

### Layer 2 — MCP Control Plane (`mcp_server/server.py`)
`FastMCP` (`mcp.server.mcpserver.MCPServer`) exposes 23 `nova_*` tools over `stdio`. It initializes all core singletons at module load time, enforces `_verify_agent_authorization()` on task submit/update/get, enforces `_SENSITIVE_PATTERNS` blocking on `nova_read_project_file()`, validates task IDs via `safe_task_path()`, and applies per-tool rate limiting (`60 req/s`) to **15 of 23** tools.

### Layer 3 — Coordination, Orchestration, Monitoring & Security (`nova/`)
- **`nova/coordination.py`** houses `AgentRegistry` (reentrant `RLock` + atomic temp-file `os.replace`), `TaskClaimManager` (`os.O_EXCL` lock files, `600s` lease timeout, `detect_cycle()` invoked during `claim_task()`), and `CollaborationManager` (task updates and shared context).
- **`nova/execution_orchestrator.py`** drives the controlled lifecycle through `ExecutionPhase` and `OrchestratorStatus` enums, enforces duplicate-execution guards, approval gating, dependency checks, explicit agent verification, retry classification (`max_retries=2`), `.recovery.lock` concurrency protection, and interrupted-task recovery.
- **`nova/monitoring.py`** aggregates task execution logs, collaboration timelines, agent activity (cached for `300s`), summaries, and JSON dashboard payloads. It also defines `_cap_execution_logs(max_bytes=1_000_000)`, though automatic invocation is not yet wired in.
- **`nova/security/manager.py`** provides fail-closed permission validation (`SCOPE_ROLES` + task ownership), command safety filtering, resource-limit enforcement (`300s` timeout, `10 MB` output cap), and audit event recording (`_persist_security_logs()`).

### Layer 4 — Execution Bridge (`nova/bridge/`)
- **`task_validator.py`** checks task descriptions (non-empty, `<= 5,000` chars, 10 forbidden shell/command regexes) and validates `context_files` against absolute paths, `..` traversal, and project-root escapes.
- **`task_dispatcher.py`** re-verifies `approval_status == "approved"`, validates description and context files, writes task updates atomically (`tmp` + `flush` + `os.fsync` + `os.replace`), calls `CursorFlowClient.run_task()`, and rolls back `in_progress → pending` with `rollback_initiated: True` on connection/transport errors.
- **`cursorflow_client.py`** wraps `mcp.client.stdio.stdio_client` and `ClientSession` to call `cursorflow_run_task` and `cursorflow_status` on an external CursorFlow MCP process.

### Layer 5 — Local State & Placeholders
All runtime state lives under `D:\NOVA-Agent-Bridge` (`nova/tasks/`, `nova/tasks/.locks/`, `nova/agents/`, `nova/execution_logs/`, `nova/security_audit.log`, and `logs/bridge.log`). `nova/core/__init__.py` and `nova/communication/__init__.py` are currently empty placeholder packages reserved for future modules.

---

## Task Execution Lifecycle

![NOVA Task Execution Lifecycle](docs/assets/nova-lifecycle.svg)

1. **Creation (`pending`)** — `nova_submit_task()` validates description length (`1–10,000` chars), verifies `architect_id` holds `write` scope, creates a UUID task JSON record with `approval_status: "pending"`, and does not execute anything.
2. **Validation** — `ExecutionOrchestrator` verifies non-empty description and runs `SecurityManager.check_safety_filter()`. At dispatch time, `TaskDispatcher` runs `TaskValidator.validate()` (`<= 5,000` chars, 10 forbidden command patterns) and `TaskValidator.validate_context_files()`.
3. **Approval Gate** — Execution is blocked (`status: "blocked"`) in both `ExecutionOrchestrator` and `TaskDispatcher` unless `approval_status == "approved"`.
4. **Dependency Check & Assignment** — `TaskClaimManager.check_dependencies()` confirms every upstream task is `completed`, and `claim_task()` runs `detect_cycle()`. `ExecutionOrchestrator` requires an existing entry in `AgentRegistry` (auto-registration removed in H-5).
5. **Atomic Claim & Locking** — A task lock file is created with `os.O_CREAT | os.O_EXCL` (`600s` lease). A separate `.recovery.lock` (`300s` stale timeout) guards against concurrent execution/recovery.
6. **Execution & Retries** — `TaskDispatcher` marks the task `in_progress` and invokes `CursorFlowClient.run_task(description, mode="dry-run")`. Retryable errors (`timeout`, `connection`, `temporary`, `rate_limit`, `service_unavailable`) retry up to `max_retries=2` with structured `failure_reports[]`.
7. **Monitoring, Completion & Recovery** —
   - **Normal completion:** Logs events to `nova/execution_logs/<task_id>.log`, records an architect-review collaboration update, releases claim/agent/recovery locks, and updates `shared_context`.
   - **Non-retryable error:** Errors matching `validation`, `approval`, `permission`, `security`, or `forbidden` mark the task `permanently_failed`.
   - **Connection rollback (H-7):** `TaskDispatcher` catches errors matching `not connected`, `connection`, `transport`, `unreachable`, or `closed` and atomically rolls `in_progress` back to `pending` with `rollback_initiated: True`.
   - **Interrupted recovery (H-3):** `recover_interrupted_task()` detects stale `in_progress` tasks (`> 600s`), re-validates approval and dependencies, releases stale locks, resets status to `pending`, and returns `{"status": "pending", ...}`.

---

## Security Architecture

![NOVA Security Architecture](docs/assets/nova-security.svg)

| Control | Implementation | Status |
| --- | --- | --- |
| **Agent authorization (CV-1)** | `_verify_agent_authorization()` in `server.py` checked on `nova_submit_task`, `nova_update_task`, and `nova_get_task` | Implemented — checks caller-supplied/stored IDs; no cryptographic caller session token |
| **Fail-closed RBAC (CV-4)** | `SecurityManager.validate_permissions()` denies unknown scope, unconfigured manager, unknown agent/task, role mismatch, and non-owner non-architect | Implemented & tested (`tests/test_security_permissions.py`) |
| **Role-scoped permissions** | `read`/`write`/`execute`: all roles · `network`: `architect`, `developer` · `approve`: `architect` only | Enforced in `SCOPE_ROLES` |
| **Approval validation helper** | `SecurityManager.validate_approval(agent_id, task_id)` enforces `approve` scope | Implemented, **not yet wired** into `nova_update_task` or `ExecutionOrchestrator` |
| **Sensitive-file blocking (CV-2)** | `_SENSITIVE_PATTERNS` blocks `.env`, `.env.*`, `.key`, `settings.local.json`, `.git/`, `nova/tasks/`, `nova/agents/`, `nova/logs/` | Implemented & tested (`10` tests in `tests/test_nova_read_project_file_security.py`) |
| **Path confinement (CV-3)** | `nova_read_project_file` uses `Path.is_relative_to(ROOT)`, `200 KB` limit, UTF-8 only; `safe_task_path` allows only hex/dash chars + parent check | Implemented — strict UUID regex not yet active in current `server.py` |
| **Command & context safety** | `SecurityManager` denies `rm -rf /`, `format c:`, `mklink` + shell chains; `TaskValidator` checks 10 regexes and context path traversal | Implemented & tested |
| **Rate limiting** | `_rate_limit_check()` caps calls at `60 req/s` per tool using `time.monotonic()` + `threading.Lock` | Applied to **15 / 23** tools (8 tools currently exempt) |
| **Resource limits** | `DEFAULT_TIMEOUT_SECONDS = 300`, `MAX_OUTPUT_BYTES = 10 MB` in `SecurityManager.enforce_resource_limits()` | Helper implemented |
| **Audit persistence** | `nova/security_audit.log` written by `_persist_security_logs()` inside `get_security_status()` | Caveat: currently `0 B`; appends full in-memory list on each call without clearing |

---

## Integration Overview

![NOVA Integration Architecture](docs/assets/nova-integrations.svg)

| Integration / Component | Verification Status | Details |
| --- | --- | --- |
| **NOVA FastMCP Server (`stdio`)** | **Implemented & verified locally** | `mcp 2.4.1`, 23 registered tools, imports cleanly on Python `3.14.8` |
| **Local Coordination & Storage** | **Implemented & tested** | Atomic lock files, `RLock` registry, `fsync` + `os.replace` writes; `122/122` tests passing in `tests/` |
| **Bridge CLI (`nova.bridge.main`)** | **Implemented** | Reads `CURSORFLOW_*` env vars, defaults to `dry-run` |
| **CursorFlow MCP Server** | **Historical / unverified live** | `CursorFlowClient` is implemented; `logs/bridge.log` records 3 `dry-run` connect/dispatch/disconnect runs from `2026-12-24`. Live external server is not active/verified in this session |
| **Claude Desktop Client** | **Not verified live** | No `claude_desktop_config.json` in repo; Phase 3.7 report explicitly notes actual Claude Desktop/Code connectivity was not tested |
| **Root Phase 3.7 Scripts** | **Partial (standalone)** | `test_components.py` and `test_phase37_step1..5.py` are untracked scripts; 4 fail under bare `pytest` (missing `@pytest.mark.asyncio`) |
| **ChatGPT / External LLMs** | **Agent record only** | `nova/agents/chatgpt.json` exists with role `developer`; no OpenAI/Anthropic SDK or API client exists in this repository |
| **HTTP / SSE Transport** | **Planned** | Only single-connection `stdio` transport is implemented |
| **Dashboard Web UI** | **Planned (JSON only)** | `nova_get_dashboard_data()` outputs structured JSON; no frontend exists |
| **`nova/core` & `nova/communication`** | **Placeholder** | Empty `__init__.py` files only |

---

## Technology Stack

| Layer | Technology | Observed Version / Details |
| --- | --- | --- |
| **Language** | Python | `3.14.8` (see Python `<3.14` typing note in [Current Limitations](#current-limitations)) |
| **MCP Framework** | `mcp` (`MCPServer` / FastMCP + `stdio_client`) | `2.4.1` (`mcp-types 2.4.1`) |
| **Data Validation** | `pydantic` (transitive via `mcp`) | `2.14.4` (`pydantic_core 2.50.5`) |
| **Persistence** | Local JSON & JSONL files | Atomic `tmp` + `os.fsync` + `os.replace`, `os.O_EXCL` locks |
| **Concurrency** | `asyncio`, `threading.RLock`, `threading.Lock` | Async MCP client & orchestrator; thread-safe registry & rate limiter |
| **Testing** | `pytest`, `pytest-asyncio` | `pytest 9.2.0`, `pytest-asyncio 1.5.0` |
| **Environment** | Windows / PowerShell | Paths currently default to `D:\NOVA-Agent-Bridge` |

---

## Repository Structure

```text
NOVA-Agent-Bridge/
├── mcp_server/
│   └── server.py                              # FastMCP stdio server (23 @mcp.tool() endpoints)
├── nova/
│   ├── coordination.py                        # AgentRegistry, TaskClaimManager, CollaborationManager
│   ├── execution_orchestrator.py              # ExecutionOrchestrator, retry, recovery & phase enums
│   ├── monitoring.py                          # NovaMonitoring (300s cache, reports, dashboard JSON)
│   ├── security/
│   │   └── manager.py                         # Fail-closed SecurityManager, SCOPE_ROLES, safety filter
│   ├── bridge/
│   │   ├── cursorflow_client.py               # Async MCP stdio client wrapper for CursorFlow
│   │   ├── task_dispatcher.py                 # Approval gate, atomic writes, connection rollback
│   │   ├── task_validator.py                  # Command regex filter & context file traversal guard
│   │   └── main.py                            # CLI entry point (python -m nova.bridge.main)
│   ├── core/__init__.py                       # Empty placeholder package
│   ├── communication/__init__.py              # Empty placeholder package
│   ├── agents/                                # 6 registered agent JSON records (untracked)
│   ├── tasks/                                 # Task JSON records & .locks/ (gitignored)
│   ├── execution_logs/                        # Per-task JSONL execution logs
│   └── security_audit.log                     # Audit log target (currently 0 bytes)
├── docs/
│   ├── assets/                                # Visual assets & SVG architecture diagrams
│   │   ├── nova-hero.webp                     # Hero banner
│   │   ├── nova-architecture.svg              # System architecture diagram
│   │   ├── nova-lifecycle.svg                 # Task execution lifecycle diagram
│   │   ├── nova-security.svg                  # Security architecture diagram
│   │   ├── nova-integrations.svg              # Integration & connectivity map
│   │   └── nova-roadmap.svg                   # Development roadmap diagram
│   ├── phase_3_4_step5.md                     # Phase 3.4 MCP tools & permissions doc
│   ├── phase_3_5_step2_remediation_plan.md    # Phase 3.5 remediation plan
│   ├── phase_3_5_step2_remediation_report.md  # Phase 3.5 remediation report
│   ├── phase_3_5_step2_independent_verification.md
│   ├── phase_3_5_step3_plan.md
│   ├── phase_3_5_step3_completion_report.md   # Phase 3.5 closure report (untracked)
│   ├── phase_3_6_step6_report.md              # Phase 3.6 release verification report (untracked)
│   └── phase_3_7_mcp_integration_report.md    # Phase 3.7 integration report (untracked)
├── memory/
│   └── phase_3_5_step3_closure.md             # Phase 3.5 closure summary note (untracked)
├── tests/                                     # 17 test modules (122 passing tests)
├── logs/                                      # Runtime bridge.log (gitignored)
├── test_components.py                         # Standalone component smoke script (untracked)
└── test_phase37_step1.py .. step5.py          # Standalone Phase 3.7 scripts (untracked)
```

---

## Installation and Setup

> **Note:** No `pyproject.toml` or `requirements.txt` is committed yet. Install dependencies explicitly in your virtual environment.

### Prerequisites
- Python **3.14+** (current working tree uses deferred typing annotations in `mcp_server/server.py`; see [Current Limitations](#current-limitations))
- Optional: A local checkout of [CursorFlow](https://github.com/dhruvgautam126-ops/cursorflow) if you intend to dispatch tasks beyond mocked unit tests

### Install Dependencies

```powershell
git clone https://github.com/dhruvgautam126-ops/NOVA-Agent-Bridge.git
cd NOVA-Agent-Bridge

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install mcp pytest pytest-asyncio
```

---

## Configuration

Both `mcp_server/server.py` and `nova/bridge/main.py` configure the CursorFlow MCP bridge using three environment variables:

| Environment Variable | Purpose | Default / Fallback Behavior |
| --- | --- | --- |
| `CURSORFLOW_EXECUTOR_CMD` | Python executable used to launch CursorFlow MCP server | Hardcoded local Windows `pythonw.exe` path fallback |
| `CURSORFLOW_PYTHON_ARGS` | Arguments passed to the executor command | `-m cursorflow.cli mcp` |
| `CURSORFLOW_PYTHON` | `PYTHONPATH` pointing to the local CursorFlow checkout | Hardcoded local Windows `cursorflow` checkout path fallback |

```powershell
# Example session configuration (adjust paths to your local CursorFlow install)
$env:CURSORFLOW_EXECUTOR_CMD = "C:\path\to\cursorflow\.venv\Scripts\python.exe"
$env:CURSORFLOW_PYTHON       = "C:\path\to\cursorflow"
$env:CURSORFLOW_PYTHON_ARGS  = "-m cursorflow.cli mcp"
```

> **Path portability caveat:** `ROOT` is currently set to `Path(r"D:\NOVA-Agent-Bridge").resolve()` in `mcp_server/server.py` and `nova/bridge/main.py`. Running from another directory requires updating those lines or mirroring the path.

### Example MCP Client Configuration (Unverified Template)

If connecting a `stdio` MCP client such as Claude Desktop, configure an entry pointing to your Python executable and `mcp_server/server.py`. Live Claude Desktop connectivity has **not** been tested in this repository:

```json
{
  "mcpServers": {
    "nova-agent-bridge": {
      "command": "python",
      "args": ["D:\\NOVA-Agent-Bridge\\mcp_server\\server.py"],
      "env": {
        "CURSORFLOW_EXECUTOR_CMD": "C:\\path\\to\\cursorflow\\.venv\\Scripts\\python.exe",
        "CURSORFLOW_PYTHON": "C:\\path\\to\\cursorflow",
        "CURSORFLOW_PYTHON_ARGS": "-m cursorflow.cli mcp"
      }
    }
  }
}
```

---

## Running NOVA

### 1. Start the MCP Server (`stdio`)

```powershell
python mcp_server/server.py
```

### 2. Dispatch a Single Approved Task via CLI (defaults to `dry-run`)

```powershell
# Safe dry-run (default)
python -m nova.bridge.main <task_id> dry-run
```

### 3. Verify Component Initialization

```powershell
python test_components.py
```

---

## Testing

The primary regression suite under `tests/` contains **17 test files (122 tests)** covering coordination, atomic locking, orchestration, recovery, monitoring, bridge status mapping, sensitive-file blocking, authorization, and fail-closed permissions.

```powershell
# Run the verified regression suite
python -m pytest tests/ -q
```

**Observed result in this environment (`2026-12-28`):**

```text
python -m pytest tests/ -q   → 122 passed
python -m pytest -q          → 122 passed, 4 failed
```

The 4 failures when running `pytest` from the repository root occur solely in the untracked standalone scripts `test_phase37_step2.py` through `test_phase37_step5.py`, which declare `async def test_stdio()` without `@pytest.mark.asyncio`.

| Test Focus | Files in `tests/` |
| --- | --- |
| **Security & Permissions** | `test_security_auth.py`, `test_security_permissions.py`, `test_nova_read_project_file_security.py` |
| **Concurrency & Atomicity** | `test_concurrency_registry.py`, `test_dispatcher_atomic.py` |
| **Recovery & Rollback** | `test_recovery_flow.py`, `test_bridge_connection_recovery.py` |
| **Orchestration & Gates** | `test_orchestrator_agent_gate.py`, `test_bridge.py`, `test_status_mapping.py` |
| **Phase Baselines & Schema** | `test_collaboration_schema.py`, `test_phase_3_2.py`, `test_phase_3_3.py`, `test_phase_3_4_step1.py`–`step4.py` |

---

## Development Roadmap

![NOVA Development Roadmap](docs/assets/nova-roadmap.svg)

Historical reports and audits are preserved in [`docs/`](docs/) and [`memory/`](memory/):

- **Phase 3.4** — [`docs/phase_3_4_step5.md`](docs/phase_3_4_step5.md) (baseline MCP tool inventory, commit `83db35a`)
- **Phase 3.5** — [`remediation_plan`](docs/phase_3_5_step2_remediation_plan.md) · [`remediation_report`](docs/phase_3_5_step2_remediation_report.md) · [`independent_verification`](docs/phase_3_5_step2_independent_verification.md) · [`step3_plan`](docs/phase_3_5_step3_plan.md) · [`step3_completion_report`](docs/phase_3_5_step3_completion_report.md) · [`closure`](memory/phase_3_5_step3_closure.md)
- **Phase 3.6** — [`docs/phase_3_6_step6_report.md`](docs/phase_3_6_step6_report.md) (release verification report; uncommitted working tree)
- **Phase 3.7** — [`docs/phase_3_7_mcp_integration_report.md`](docs/phase_3_7_mcp_integration_report.md) (MCP integration notes; live client & server E2E still pending)

---

## Current Limitations

Documented directly from the inspected codebase (not smoothed over):

| Area | Current State | Impact / Next Step |
| --- | --- | --- |
| **Caller authentication** | `_verify_agent_authorization()` checks caller-supplied `architect_id` or stored `developer_id` | No cryptographic session identity or signed caller tokens yet |
| **Approval enforcement** | `SecurityManager.validate_approval()` exists but is not called by `nova_update_task` or `ExecutionOrchestrator` | Wire `validate_approval()` directly into approval transitions |
| **Rate limiting coverage** | `_rate_limit_check()` (`60 req/s`) wraps **15 of 23** tools | Add rate limiting to the remaining 8 tools (including `submit`, `update`, `get`, `read`) |
| **Task ID & length checks** | `safe_task_path` validates hex/dash charset (not strict UUID regex); `nova_submit_task` allows `10,000` chars while `TaskValidator` caps at `5,000` | Align both to strict UUID regex and shared max-length constant |
| **Python `<3.14` typing** | `mcp_server/server.py` line 60 annotates `Dict[str, List[float]]` without importing `Dict` or `List` | Succeeds on Python 3.14 deferred annotations; would raise `NameError` on Python `<= 3.13` |
| **Audit & log management** | `_persist_security_logs()` re-appends the full in-memory list on each `get_security_status()` call; `_cap_execution_logs()` is defined but never invoked | Add incremental flush/deduplication and wire periodic log rotation |
| **Live external integrations** | CursorFlow MCP server and Claude Desktop live client handshakes are not verified in this session; ChatGPT has no API/SDK integration | Run reproducible E2E tests against live CursorFlow & Claude Desktop clients |
| **Transport & UI** | Single-connection `stdio` transport only; `get_dashboard_data()` emits JSON with no web UI | Planned HTTP/SSE transport and optional dashboard frontend |
| **Packaging & paths** | No `pyproject.toml`/`requirements.txt`; hardcoded `D:\NOVA-Agent-Bridge` root and local Windows fallback paths | Add packaging metadata and derive `ROOT` dynamically via `Path(__file__).resolve().parents[1]` |
| **Root test scripts** | 4 untracked `test_phase37_step*.py` scripts fail bare `pytest` | Move to `scripts/` or add `@pytest.mark.asyncio` markers |
| **Collaboration locking** | `AgentRegistry` uses `RLock` and `TaskDispatcher` uses atomic `fsync`, but `CollaborationManager` writes task JSON directly | Apply shared atomic write helper across `CollaborationManager` |
| **Documentation drift** | Older docs mention `1 MB` output limit (code uses `10 MB`), strict UUID regex, `"eof"` rollback keyword, and `18+` rate-limited tools | Treat the source code and this README as canonical until older phase reports are archived |

---

## Contribution and Project Information

- **Repository:** `NOVA-Agent-Bridge` (local checkout `D:\NOVA-Agent-Bridge`)
- **Working-tree preservation:** Do not overwrite uncommitted Phase 3.6–3.7 changes or alter Git history (`83db35a` → `828f821`).
- **Contributing guidelines:**
  1. Run `python -m pytest tests/ -q` before proposing changes.
  2. Never weaken fail-closed defaults in `SecurityManager`, `TaskValidator`, or `dry-run` execution defaults.
  3. Keep architecture documentation grounded strictly in implemented, verified behavior.
  4. Document unverified external integrations and open findings explicitly.

### Related Projects

- **[CursorFlow](https://github.com/dhruvgautam126-ops/cursorflow)** — Safety-first AI desktop companion cursor & MCP execution hub
- **[GestureFlow AI](https://github.com/dhruvgautam126-ops/Gestureflow-ai)** — Offline 3D computer-vision & voice OS controller
