import os
os.environ['CURSORFLOW_EXECUTOR_CMD'] = r'C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe'
os.environ['CURSORFLOW_PYTHON'] = r'C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\cursorflow'
os.environ['CURSORFLOW_PYTHON_ARGS'] = '-m cursorflow.cli mcp'

import sys
sys.path.insert(0, r'D:\NOVA-Agent-Bridge')

from nova.coordination import AgentRegistry, TaskClaimManager, CollaborationManager
from nova.execution_orchestrator import ExecutionOrchestrator
from nova.monitoring import NovaMonitoring
from nova.security.manager import SecurityManager
from nova.bridge.task_dispatcher import TaskDispatcher
from nova.bridge.cursorflow_client import CursorFlowClient
from nova.bridge.task_validator import TaskValidator
from pathlib import Path

ROOT = Path(r'D:\NOVA-Agent-Bridge').resolve()
TASKS = ROOT / 'nova' / 'tasks'
TASKS.mkdir(parents=True, exist_ok=True)

AGENT_REGISTRY = AgentRegistry(ROOT / 'nova' / 'agents')
CLAIM_MANAGER = TaskClaimManager(TASKS)
COLLAB_MANAGER = CollaborationManager(TASKS)
SECURITY_MANAGER = SecurityManager(agent_registry=AGENT_REGISTRY, tasks_dir=TASKS)
MONITORING = NovaMonitoring(TASKS, AGENT_REGISTRY)

CF_COMMAND = os.environ.get('CURSORFLOW_EXECUTOR_CMD', r'C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe')
CF_ARGS_raw = os.environ.get('CURSORFLOW_PYTHON_ARGS', '-m cursorflow.cli mcp')
CF_ARGS = CF_ARGS_raw.split()
CF_ENV = {
    'PYTHONPATH': os.environ.get('CURSORFLOW_PYTHON', r'C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\cursorflow')
}

CURSORFLOW_CLIENT = CursorFlowClient(CF_COMMAND, CF_ARGS, CF_ENV)
TASK_DISPATCHER = TaskDispatcher(TASKS, CURSORFLOW_CLIENT, TaskValidator())

ORCHESTRATOR = ExecutionOrchestrator(
    tasks_dir=TASKS,
    agent_registry=AGENT_REGISTRY,
    claim_manager=CLAIM_MANAGER,
    collab_manager=COLLAB_MANAGER,
    task_dispatcher=TASK_DISPATCHER,
    security_manager=SECURITY_MANAGER
)

# Simple test - just verify components work
print('Security status:', SECURITY_MANAGER.get_security_status())
print('All components initialized successfully')
