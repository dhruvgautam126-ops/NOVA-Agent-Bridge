import asyncio
import json
import logging
from typing import Optional, Dict, Any
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp import ClientSession

logger = logging.getLogger("nova.bridge.cursorflow")

class CursorFlowClient:
    """
    MCP Client wrapper for CursorFlow.
    Handles connection, tool execution, and resource cleanup.
    """
    def __init__(self, command: str, args: list[str], env: Optional[Dict[str, str]] = None):
        self.server_params = StdioServerParameters(
            command=command,
            args=args,
            env=env
        )
        self._exit_stack = None
        self.session: Optional[ClientSession] = None

    async def __aenter__(self):
        from contextlib import AsyncExitStack
        self._exit_stack = AsyncExitStack()

        try:
            transport_ctx = await self._exit_stack.enter_async_context(stdio_client(self.server_params))
            read, write = transport_ctx
            self.session = await self._exit_stack.enter_async_context(ClientSession(read, write))

            # Initialize session
            await self.session.initialize()
            logger.info("Connected to CursorFlow MCP server")
            return self
        except Exception as e:
            logger.error(f"Failed to connect to CursorFlow: {e}")
            await self.__aexit__(None, None, None)
            raise

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._exit_stack:
            await self._exit_stack.aclose()
        self.session = None
        logger.info("Disconnected from CursorFlow MCP server")

    async def run_task(self, task_description: str, mode: str = "dry-run") -> Dict[str, Any]:
        """Execute a task via cursorflow_run_task tool."""
        if not self.session:
            raise RuntimeError("Not connected to CursorFlow")

        try:
            result = await self.session.call_tool(
                "cursorflow_run_task",
                arguments={
                    "task": task_description,
                    "mode": mode
                }
            )

            # FastMCP tools typically return a list of content objects
            # The server.py shows it returns a dict directly, but via MCP it's wrapped.
            if hasattr(result, 'content') and result.content:
                # result is a CallToolResult
                content = result.content[0]
                if hasattr(content, 'text'):
                    return json.loads(content.text)
                return {"result": str(content)}

            return {"raw_result": str(result)}

        except Exception as e:
            logger.error(f"Error calling cursorflow_run_task: {e}")
            return {"status": "error", "error": str(e)}

    async def get_status(self) -> Dict[str, Any]:
        """Get status via cursorflow_status tool."""
        if not self.session:
            raise RuntimeError("Not connected to CursorFlow")

        result = await self.session.call_tool("cursorflow_status")
        if hasattr(result, 'content') and result.content:
            content = result.content[0]
            if hasattr(content, 'text'):
                return json.loads(content.text)
        return {"status": "unknown"}
