import re
import logging
from pathlib import Path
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

    def validate_context_files(self, files: list[str], root_dir: Path) -> Tuple[bool, str]:
        """
        Ensures context files are within the authorized workspace.
        """
        for f in files:
            try:
                # Check for absolute paths
                if Path(f).is_absolute():
                    return False, f"Absolute path forbidden: {f}"

                # Check for directory traversal
                target_path = (root_dir / f).resolve()
                if not str(target_path).startswith(str(root_dir.resolve())):
                    return False, f"Directory traversal detected: {f}"

                # Check if file exists (optional, depends on if Architect can specify new files)
                # For context files, they should usually exist.
                # if not target_path.exists():
                #    return False, f"Context file does not exist: {f}"
            except Exception as e:
                return False, f"Invalid file path {f}: {e}"

        return True, "Context files validated"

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
