import re
import logging
from typing import Tuple

logger = logging.getLogger("nova.bridge.validator")

class TaskValidator:
    """
    Validates tasks for security and formatting before they reach CursorFlow.
    """
    # Patterns that might indicate malicious shell injection or forbidden commands
    FORBIDDEN_PATTERNS = [
        r"powershell",
        r"cmd\.exe",
        r"rm\s+-rf",
        r"del\s+/s",
        r"format\s+c:",
        r"mklink",
        r"reg\s+add",
        r"net\s+user",
        r"Invoke-Expression",
        r"iex\s",
    ]

    def __init__(self, restricted_to_project: bool = True):
        self.restricted_to_project = restricted_to_project

    def validate(self, description: str) -> Tuple[bool, str]:
        """
        Check if the task description is safe to execute.
        Returns (is_valid, reason_or_normalized_description).
        """
        if not description or not description.strip():
            return False, "Empty task description"

        if len(description) > 5000:
            return False, "Task description too long (max 5000 chars)"

        # Check for dangerous patterns
        for pattern in self.FORBIDDEN_PATTERNS:
            if re.search(pattern, description, re.IGNORECASE):
                logger.warning(f"Security block: Forbidden pattern '{pattern}' found in task.")
                return False, f"Task contains restricted commands/patterns ({pattern})"

        # Check for suspicious URLs or external connections if needed
        # (CursorFlow has its own safety checks, but we add a layer here)

        return True, description.strip()

    def validate_context_files(self, context_files, project_root: str) -> Tuple[bool, str]:
        """
        Validate that context file paths are safe and within the project root.
        Returns (is_valid, reason_or_normalized_description).
        """
        from pathlib import Path

        root = Path(project_root).resolve()

        for f in context_files:
            if not f or not isinstance(f, str):
                return False, f"Invalid context file entry: {f!r}"

            if Path(f).is_absolute():
                return False, f"Absolute path not allowed in context files: {f}"

            # Check for traversal attempts
            if ".." in f.replace("\\", "/").split("/"):
                return False, f"Path traversal detected in context file: {f}"

            try:
                resolved = (root / f).resolve()
                if not resolved.is_relative_to(root):
                    return False, f"Context file escapes project root: {f}"
            except (ValueError, OSError):
                return False, f"Invalid path in context file: {f}"

        return True, "context_files validated"
