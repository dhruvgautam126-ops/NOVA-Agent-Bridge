# Phase 3.5 Step 1 — Independent Architecture & Quality Audit

**Scope:** Read-only audit of the NOVA Agent Bridge codebase at git commit `83db35a` (Phase 3.4 baseline). No source files were modified.

**Method:** Static review of all modules under `nova/`, `mcp_server/`, `tests/`, plus git history and test execution. Tests run: `pytest -q` → **83 passed** (8.50s).

---

## 1. Architecture Overview

NOVA Agent Bridge is a multi-agent coordination layer exposing ~30 MCP tools over stdio. Core components:

| Component | File | Responsibility |
|---|---|---|
| MCP Server | `mcp_server/server.py` | FastMCP/MCPServer tool registration, wiring |
| Execution Orchestrator | `nova/execution_orchestrator.py` | Controlled task lifecycle (validation → approval → assignment → claim → execute → collect → review → completion) |
| Coordination | `nova/coordination.py` | AgentRegistry, TaskClaimManager (atomic O_EXCL locks), CollaborationManager |
| Security | `nova/security/manager.py` | Safety filters, permission scopes, resource limits, audit log |
| Monitoring | `nova/monitoring.py` | Execution state, agent activity, reports, dashboard data |
| Bridge/Dispatcher | `nova/bridge/task_dispatcher.py` | Validation → execution → persistence |
| Validator | `nova/bridge/task_validator.py` | Forbidden pattern matching, path traversal checks |
| CursorFlow Client | `nova/bridge/cursorflow_client.py` | MCP stdio client to CursorFlow executor |

**Data flow:** Architect submits task (MCP) → approves → Developer executes via orchestrator → claims atomically → dispatches to CursorFlow → collects result → releases claim. State persisted as JSON files on disk.

---

## 2. Critical Vulnerabilities

### CV-1: No authentication or identity verification on MCP tools
**Severity:** Critical
**Location:** `mcp_server/server.py` (all `@mcp.tool()` functions)
**Finding:** Every MCP tool accepts `agent_id`, `task_id` etc. as plain string arguments with no authentication, token validation, or identity binding. Any caller can impersonate any agent, approve tasks, or execute arbitrary operations.
**Impact:** Full system compromise — an attacker with stdio access can register as `architect`, approve any task, and execute it.
**Fix:** Introduce a session/token-based identity layer; validate caller identity before mutating state. At minimum, bind agent identity to the MCP session.

### CV-2: `nova_read_project_file` allows reading any file within workspace (no sensitivity filtering)
**Severity:** Critical (information disclosure)
**Location:** `mcp_server/server.py:210-238` (`nova_read_project_file`)
**Finding:** Any file under ROOT is readable including `.env`, credentials, task JSONs with full descriptions. Only size (200KB) and UTF-8 checks exist.
**Impact:** Secrets, task data, and agent registry exposed to any caller.
**Fix:** Add a denylist for sensitive paths (`.env`, `*.key`, `nova/agents/*.json`, `nova/tasks/*.json`); enforce read scopes.

### CV-3: `safe_task_path` character allowlist is bypassable via path separators on Windows
**Severity:** High
**Location:** `mcp_server/server.py:62-70`
**Finding:** `safe_task_path` validates task_id characters but uses `Path` resolution. On Windows, backslash separators and alternate data streams (`file.txt:stream`) may bypass the `path.parent != TASKS.resolve()` check. Additionally, `task_id` containing `..` with mixed separators could escape.
**Impact:** Arbitrary file read/write within project root.
**Fix:** Reject any task_id containing path separators or colons; use `os.path.basename` or strict UUID regex.

### CV-4: SecurityManager permission validation is a no-op
**Severity:** Critical
**Location:** `nova/security/manager.py:36-46` (`validate_permissions`)
**Finding:** `validate_permissions` always returns `True` for any known scope. No agent identity check, no task ownership check, no scope enforcement. Comment says "all registered agents can read/write."
**Impact:** Permission system is decorative.
**Fix:** Implement actual permission checks: verify agent exists, agent role matches required scope, task ownership.

---

## 3. High-Severity Findings

### H-1: Race condition in `AgentRegistry` — no file locking
**Location:** `nova/coordination.py:50-85`
**Finding:** `get_agent`, `set_availability`, `assign_task`, `release_task` read-modify-write JSON files without any lock. Concurrent MCP calls (or multiple orchestrator instances) can lose updates or corrupt state.
**Fix:** Use `fcntl`/`msvcrt` file locking or an in-process threading lock per agent file.

### H-2: `TaskClaimManager._is_lease_expired` uses 300s but orchestrator uses 600s
**Location:** `nova/coordination.py:99` (default `lease_timeout_seconds=300`) vs `nova/execution_orchestrator.py:104` (600s threshold)
**Finding:** Inconsistent lease timeout. Claim manager releases locks at 300s but orchestrator considers tasks interrupted only after 600s. Window where lock is removed but task not considered interrupted → orphaned task.
**Fix:** Unify lease timeout constant across both modules.

### H-3: `recover_interrupted_task` returns `None` to signal re-execution but callers don't handle it
**Location:** `nova/execution_orchestrator.py:217` (returns `None`), `mcp_server/server.py:327-331` (`nova_recover_interrupted_task`)
**Finding:** The MCP wrapper returns `None` (serialized as null) to the client. No re-execution is triggered. Recovery is effectively a no-op from the MCP surface.
**Fix:** Either auto-re-execute after recovery or return a clear "recovered, re-execute required" status and document the two-step flow.

### H-4: `TaskDispatcher._update_task` has no file locking and no atomic write
**Location:** `nova/bridge/task_dispatcher.py:31-41`
**Finding:** Read-modify-write without lock; `write_text` is not atomic (crash mid-write corrupts JSON). Also no fsync.
**Fix:** Use atomic write (write to temp + rename) and file locking.

### H-5: `ExecutionOrchestrator.execute_task` doesn't verify `developer_agent_id` availability before auto-register
**Location:** `nova/execution_orchestrator.py:314-322`
**Finding:** If an agent doesn't exist, it's auto-registered as developer with empty capabilities. This bypasses any registration gate and allows arbitrary agent creation.
**Fix:** Require explicit registration; fail if agent not found.

### H-6: `CursorFlowClient` hardcoded absolute paths
**Location:** `mcp_server/server.py:39-41`
**Finding:** `CF_COMMAND`, `CF_ARGS`, `CF_ENV` point to specific user paths (`C:\Users\Dhruv Gautam\...`). Not portable; breaks on other machines/environments.
**Fix:** Make configurable via environment variables or config file.

### H-7: `nova_execute_task` wraps client in `async with` but orchestrator calls dispatcher which uses same client
**Location:** `mcp_server/server.py:313-324`
**Finding:** The async context manager opens/closes CursorFlow connection per call. If connection fails mid-execution, the task is left in `in_progress` state with no automatic recovery trigger.
**Fix:** Add connection failure recovery and task state rollback.

---

## 4. Medium-Severity Findings

### M-1: `TaskValidator.FORBIDDEN_PATTERNS` is trivially bypassable
**Location:** `nova/bridge/task_validator.py:13-23`
**Finding:** Regex patterns are case-insensitive but easily evaded: `powershell` → `pow`+`ershell`, `rm -rf` → `rm  -rf` (double space), `cmd.exe` → `cmd .exe`. Also only checks description, not context files or task metadata.
**Fix:** Use a more robust command parser or AST-based validation; validate all task fields.

### M-2: `TaskClaimManager.detect_cycle` is never called
**Location:** `nova/coordination.py:257-275`
**Finding:** Cycle detection exists but is not invoked in `claim_task` or dependency addition. Circular dependencies can be created via `nova_update_task`.
**Fix:** Call `detect_cycle` before accepting dependency changes in `nova_update_task`.

### M-3: `Monitoring.get_agent_activity` scans all task files on every call
**Location:** `nova/monitoring.py:98-115`
**Finding:** O(n) file I/O per call with no caching or indexing. Performance degrades linearly with task count.
**Fix:** Add an in-memory index or caching layer; invalidate on task mutation.

### M-4: Execution log files grow unbounded
**Location:** `nova/execution_orchestrator.py:76-88` (`_log_execution`)
**Finding:** Append-only log files with no rotation or size cap. Long-running systems accumulate disk usage.
**Fix:** Add log rotation or max file size.

### M-5: `SecurityManager.check_safety_filter` only checks `;`, `&&`, `||` with specific commands
**Location:** `nova/security/manager.py:59-64`
**Finding:** Injection via `|`, backticks, `$()`, newlines, or other shells not covered. The pattern matching is also case-sensitive in some paths.
**Fix:** Expand to cover all shell metacharacters and use a proper shell parser.

### M-6: No input validation on `nova_submit_task` description beyond length
**Location:** `mcp_server/server.py:94-97`
**Finding:** Description length checked (1-10000) but no content validation. Stored verbatim and later passed to CursorFlow executor.
**Fix:** Run `TaskValidator.validate()` at submission time, not just at dispatch.

### M-7: `CollaborationManager` has no concurrency control
**Location:** `nova/coordination.py:287-349`
**Finding:** Same read-modify-write race as AgentRegistry. Collaboration history updates can be lost.
**Fix:** Add file locking or atomic writes.

### M-8: `nova_update_task` context_files validation is inconsistent with TaskValidator
**Location:** `mcp_server/server.py:173-184`
**Finding:** MCP-level validation only checks for `..` and absolute paths, while `TaskValidator.validate_context_files` does proper `resolve()` + `startswith()` checks. Two different validation paths.
**Fix:** Use `TaskValidator.validate_context_files` in `nova_update_task`.

---

## 5. Low-Severity Findings

### L-1: `ExecutionOrchestrator.RETRYABLE_ERRORS` / `NON_RETRYABLE_ERRORS` are class-level tuples
**Location:** `nova/execution_orchestrator.py:91-92`
**Finding:** Not configurable; hardcoded. Minor.

### L-2: `nova_get_security_status` returns in-memory log count only
**Location:** `nova/security/manager.py:95-101`
**Finding:** Security logs are in-memory only (`self.security_logs: List`). Process restart loses all audit history.
**Fix:** Persist security events to disk.

### L-3: Test files use hardcoded temp paths and global state
**Location:** `tests/test_phase_3_4_step*.py`
**Finding:** Tests create task files in the real `nova/tasks/` directory in some cases, polluting production data. No test isolation via tmp_path fixtures.
**Fix:** Use pytest `tmp_path` fixture; clean up after tests.

### L-4: No rate limiting on any MCP tool
**Location:** `mcp_server/server.py`
**Finding:** No throttling. A single client can flood the system with task submissions.
**Fix:** Add per-client rate limiting.

### L-5: `AgentRegistry.list_agents` silently skips unreadable files
**Location:** `nova/coordination.py:87-94`
**Finding:** `json.loads` without try/except; a corrupted file crashes the listing.
**Fix:** Wrap in try/except.

### L-6: `detect_cycle` mutates `visited` set via `.copy()` but passes original in some paths
**Location:** `nova/coordination.py:262-275`
**Finding:** The `visited.copy()` on recursive calls is correct, but the initial call's `visited` default is `None` → new set. Minor; works but fragile.

---

## 6. Missing Tests

| Area | Gap |
|---|---|
| Concurrency | No tests for concurrent claim attempts (race condition coverage) |
| Security | No tests for path traversal in `nova_read_project_file` or `safe_task_path` |
| Recovery | No end-to-end crash recovery test (process kill + restart) |
| Monitoring | No tests for `get_dashboard_data` with large task counts (performance) |
| CursorFlow | No tests with real CursorFlow connection (all mocked) |
| Permission | No tests verifying `validate_permissions` rejects unauthorized agents |
| Cycle detection | `detect_cycle` has no test coverage |
| Resource limits | `enforce_resource_limits` has no test coverage |

**Current test count:** 83 passed. Coverage appears concentrated on happy-path orchestration flows.

---

## 7. Recommended Fixes (Priority Order)

1. **CV-1, CV-4:** Implement authentication + real permission enforcement (blocks everything else).
2. **CV-2, CV-3:** Harden file access paths and task_id validation.
3. **H-1, H-4, M-7:** Add file locking / atomic writes across all JSON persistence.
4. **H-2:** Unify lease timeout.
5. **H-3:** Fix recovery return contract.
6. **H-5, M-6:** Validate at submission; don't auto-register agents.
7. **H-6:** Make CursorFlow paths configurable.
8. **M-1, M-5:** Strengthen safety filters.
9. **M-2:** Wire cycle detection into dependency updates.
10. **L-2:** Persist security logs.

---

## 8. Release Readiness Score

| Category | Score (1-10) | Notes |
|---|---|---|
| Architecture | 7 | Clean separation, good lifecycle design |
| Security | 3 | No auth, no-op permissions, weak filters |
| Reliability | 6 | Good retry/recovery design, but race conditions and inconsistent timeouts |
| Observability | 7 | Comprehensive monitoring and reporting |
| Test Coverage | 5 | 83 tests, but gaps in security, concurrency, recovery |
| Portability | 4 | Hardcoded paths, Windows-specific assumptions |
| Documentation | 6 | Phase docs exist; API docs minimal |

**Overall: 5.4 / 10 — Not release-ready.** Security and concurrency gaps must be addressed before production use. Recommend completing Phase 3.5 Steps 2-5 (security hardening, concurrency fixes, test expansion, documentation) before any deployment.

---

*Audit performed by Claude Code (Sonnet 4.5). Audit-only — no source modifications made.*
