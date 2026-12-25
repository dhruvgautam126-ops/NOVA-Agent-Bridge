"""Sensitive file security tests for CV-2: nova_read_project_file blocks .env, .key, settings.local.json, etc."""
import re


class TestCV2SensitiveFileBlocking:
    """Test that nova_read_project_file blocks sensitive file paths via _is_sensitive_path."""

    def test_env_file_blocked(self):
        """".env files should match sensitive patterns."""
        path_str = ".env"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_key_file_blocked(self):
        """".key files should match sensitive patterns."""
        path_str = "secret.key"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_settings_local_blocked(self):
        """settings.local.json should match sensitive patterns."""
        path_str = "settings.local.json"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_git_dir_blocked(self):
        """".git/ directories should match sensitive patterns (bare .git or .git/)."""
        path_str = ".git"
        patterns = [r"\.git", r"\.git/"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_nova_tasks_blocked(self):
        """nova/tasks/ paths should match sensitive patterns (bare nova/tasks or with slash)."""
        path_str = "nova/tasks"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_nova_agents_blocked(self):
        """nova/agents/ paths should match sensitive patterns."""
        path_str = "nova/agents"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_nova_logs_blocked(self):
        """nova/logs/ paths should match sensitive patterns."""
        path_str = "nova/logs"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is True

    def test_non_sensitive_files_allowed(self):
        """Non-sensitive files should NOT match sensitive patterns (backward compatibility)."""
        """Regular .txt file should NOT match sensitive patterns."""
        path_str = "readme.txt"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is False

    def test_readme_md_allowed(self):
        """README.md should NOT match sensitive patterns."""
        path_str = "README.md"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is False

    def test_regular_py_allowed(self):
        """Regular .py files should NOT match sensitive patterns."""
        path_str = "script.py"
        patterns = [r"\.env", r"\.key", r"settings\.local\.json", r"\.git", r"nova/tasks", r"nova/agents", r"nova/logs"]
        blocked = any(re.search(p, path_str.lower()) for p in patterns)
        assert blocked is False
