import os
import sys
import tempfile
import pytest

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def temp_workspace():
    """Create a temporary workspace for isolated test runs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        old_workspace = os.environ.get("OMNICLAW_WORKSPACE")
        os.environ["OMNICLAW_WORKSPACE"] = tmpdir
        # Create subdirectories
        for sub in ["memory", "personas", "scripts", "office", "office/skills"]:
            os.makedirs(os.path.join(tmpdir, sub), exist_ok=True)
        yield tmpdir
        if old_workspace:
            os.environ["OMNICLAW_WORKSPACE"] = old_workspace


@pytest.fixture
def mock_env_provider():
    """Mock DEFAULT_PROVIDER and DEFAULT_MODEL env vars."""
    old_provider = os.environ.get("DEFAULT_PROVIDER")
    old_model = os.environ.get("DEFAULT_MODEL")
    os.environ["DEFAULT_PROVIDER"] = "openai"
    os.environ["DEFAULT_MODEL"] = "gpt-4o-mini"
    yield
    if old_provider:
        os.environ["DEFAULT_PROVIDER"] = old_provider
    else:
        os.environ.pop("DEFAULT_PROVIDER", None)
    if old_model:
        os.environ["DEFAULT_MODEL"] = old_model
    else:
        os.environ.pop("DEFAULT_MODEL", None)


@pytest.fixture
def temp_tasks_file():
    """Create a temporary tasks.json for heartbeat/task tests."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        f.write("[]")
        path = f.name
    yield path
    if os.path.exists(path):
        os.unlink(path)
