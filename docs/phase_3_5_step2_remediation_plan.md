# Phase 3.5 Step 2 — Remediation Plan

This document outlines the systematic remediation plan for all Critical (4) and High-Severity (7) findings identified in the Phase 3.5 Step 1 Independent Architecture & Quality Audit (`docs/phase_3_5_step1_audit.md`).

---

## Remediation Priority Order

1. **Critical Findings (4):**
   - **CV-1:** MCP tools lack authentication and identity verification.
   - **CV-2:** `nova_read_project_file` lacks sensitivity filtering (information disclosure of `.env`, configs, tasks).
   - **CV-3:** `safe_task_path` vulnerability on Windows (path traversal / separator bypass). *Note: Listed as High in audit §2, but grouped with file safety or addressed immediately after CV-2.*
   - **CV-4:** `SecurityManager.validate_permissions` is a no-op (always returns `True`).

2. **High-Severity Findings (7):**
   - **H-1:** Race condition in `AgentRegistry` (no file locking).
   - **H-2:** Inconsistent lease timeout (`TaskClaimManager` 300s vs Orchestrator 600s).
   - **H-3:** `recover_interrupted_task` returns `None` without triggering re-execution.
   - **H-4:** `TaskDispatcher._update_task` lacks file locking and atomic writes.
   - **H-5:** `ExecutionOrchestrator.execute_task` auto-registers missing developer agents without validation.
   - **H-6:** `CursorFlowClient` uses hardcoded absolute paths.
   - **H-7:** `nova_execute_task` lacks connection failure recovery and task state rollback.

---

## Detailed Mapping & Checklist

### 1. Critical Findings

#### CV-1: MCP tools lack authentication and identity verification
- **Severity:** Critical
- **Affected File:** `mcp_server/server.py`
- **Root Cause:** All MCP tools accept `agent_id`, `task_id` as plain strings without verifying caller session identity or role authorization.
- **Risk:** Arbitrary agent impersonation, unauthorized task approval, and execution.
- **Proposed Correction:** Introduce a lightweight session/token verification or role enforcement mechanism in `mcp_server/server.py` or `SecurityManager` that validates that the calling agent is registered and authorized for the requested operation.
- **Regression Test:** `tests/test_security_auth.py` verifying unauthorized or unauthenticated agent impersonation attempts are rejected.

#### CV-2: `nova_read_project_file` allows reading sensitive files
- **Severity:** Critical (Information Disclosure)
- **Affected File:** `mcp_server/server.py` (`nova_read_project_file`)
- **Root Cause:** No blocklist or sensitivity check on file paths within root.
- **Risk:** Exposing `.env`, credentials, private keys, or internal task records.
- **Proposed Correction:** Implement strict path blocklists (`.env`, `*.key`, `settings.local.json`, `.git/`, etc.) and ensure workspace confinement.
- **Regression Test:** `tests/test_security_file_read.py` attempting to read `.env` or sensitive paths via `nova_read_project_file`.

#### CV-3: `safe_task_path` bypassable via path separators on Windows
- **Severity:** High (classified in audit §2)
- **Affected File:** `mcp_server/server.py` (`safe_task_path`)
- **Root Cause:** Loose character allowlist and path resolution allowing backslashes or traversal segments (`..`).
- **Risk:** Arbitrary file read/write outside tasks directory.
- **Proposed Correction:** Strictly validate `task_id` against UUID regex or reject any string containing path separators (`/`, `\`, `:`, `..`).
- **Regression Test:** `tests/test_security_path_traversal.py` testing traversal strings in task IDs.

#### CV-4: `SecurityManager.validate_permissions` is a no-op
- **Severity:** Critical
- **Affected File:** `nova/security/manager.py` (`validate_permissions`)
- **Root Cause:** Method unconditionally returns `True`.
- **Risk:** Access control checks are bypassed entirely.
- **Proposed Correction:** Implement robust permission checks verifying agent existence, role permissions (e.g., only `architect` can approve, `developer` can execute), and task scope.
- **Regression Test:** `tests/test_security_permissions.py` verifying non-architect agents cannot approve tasks.

---

### 2. High-Severity Findings

#### H-1: Race condition in `AgentRegistry`
- **Severity:** High
- **Affected File:** `nova/coordination.py` (`AgentRegistry`)
- **Root Cause:** Direct read-modify-write JSON operations without file locking.
- **Risk:** Data loss or corruption under concurrent access.
- **Proposed Correction:** Use file locking (`msvcrt` on Windows / `fcntl` on Unix, or robust thread locks / atomic write helpers) for agent state files.
- **Regression Test:** `tests/test_concurrency_registry.py` with multi-threaded concurrent agent updates.

#### H-2: Inconsistent lease timeout (`TaskClaimManager` vs Orchestrator)
- **Severity:** High
- **Affected File:** `nova/coordination.py`, `nova/execution_orchestrator.py`
- **Root Cause:** Hardcoded 300s in claim manager vs 600s in orchestrator.
- **Risk:** Premature lock release causing orphaned tasks.
- **Proposed Correction:** Define a unified constant `DEFAULT_LEASE_TIMEOUT_SECONDS = 600` across both modules.
- **Regression Test:** `tests/test_recovery_lease.py`.

#### H-3: `recover_interrupted_task` returns `None` without triggering re-execution
- **Severity:** High
- **Affected File:** `nova/execution_orchestrator.py`, `mcp_server/server.py`
- **Root Cause:** Recovery function resets task status but returns `None` instead of re-initiating execution or instructing the caller.
- **Risk:** Interrupted tasks remain stuck or require manual re-triggering.
- **Proposed Correction:** Update recovery to either automatically re-queue/re-execute or return a clear status result instructing the caller, with proper test coverage.
- **Regression Test:** `tests/test_recovery_flow.py`.

#### H-4: `TaskDispatcher._update_task` lacks atomic writes and file locking
- **Severity:** High
- **Affected File:** `nova/bridge/task_dispatcher.py`
- **Root Cause:** Direct file write without temp file + rename or file lock.
- **Risk:** Corrupted task JSON on crash during write.
- **Proposed Correction:** Implement atomic file writes (write to `.tmp` in same directory, then `os.replace`) and file locking.
- **Regression Test:** `tests/test_dispatcher_atomic.py`.

#### H-5: `ExecutionOrchestrator.execute_task` auto-registers missing developer agents
- **Severity:** High
- **Affected File:** `nova/execution_orchestrator.py`
- **Root Cause:** Automatically registering agents on execution if not found.
- **Risk:** Bypassing registration controls and role gates.
- **Proposed Correction:** Require explicit registration; raise `ValueError` or `AgentNotFoundError` if agent does not exist.
- **Regression Test:** `tests/test_orchestrator_agent_gate.py`.

#### H-6: `CursorFlowClient` uses hardcoded absolute paths
- **Severity:** High
- **Affected File:** `mcp_server/server.py`, `nova/bridge/cursorflow_client.py`
- **Root Cause:** Hardcoded user paths (`C:\Users\Dhruv Gautam\...`).
- **Risk:** Portability failure on other environments.
- **Proposed Correction:** Fallback to environment variables (`CURSORFLOW_EXECUTOR_CMD`, `CURSORFLOW_PYTHON`) or discover dynamically.
- **Regression Test:** `tests/test_cursorflow_config.py`.

#### H-7: `nova_execute_task` lacks connection failure recovery and task state rollback
- **Severity:** High
- **Affected File:** `mcp_server/server.py`, `nova/bridge/task_dispatcher.py`
- **Root Cause:** CursorFlow connection exception leaves task permanently `in_progress`.
- **Risk:** Tasks stuck in progress when CursorFlow CLI fails to connect.
- **Proposed Correction:** Wrap dispatch in `try...except` that catches connection/transport errors and rolls back task status to `pending` or marks it `failed` with error details.
- **Regression Test:** `tests/test_bridge_connection_recovery.py`.

---

## Verification & Execution Strategy

1. **Step-by-step implementation:** Fix Critical findings first, run targeted and full tests (`python -m pytest`), verify no regressions.
2. **High findings implementation:** Follow same rigorous TDD / test verification loop.
3. **Documentation:** Produce `docs/phase_3_5_step2_remediation_report.md` upon successful completion.
