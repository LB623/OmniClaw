import os
from dotenv import load_dotenv

load_dotenv()

CORE_DIR = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.dirname(CORE_DIR)
PROJECT_ROOT = os.path.dirname(PACKAGE_DIR)

WORKSPACE_DIR = os.getenv("OMNICLAW_WORKSPACE", os.path.join(PROJECT_ROOT, "workspace"))

DB_PATH = os.path.join(WORKSPACE_DIR, "state.sqlite3")
MEMORY_DIR = os.path.join(WORKSPACE_DIR, "memory")
PERSONAS_DIR = os.path.join(WORKSPACE_DIR, "personas")
SCRIPTS_DIR = os.path.join(WORKSPACE_DIR, "scripts")
OFFICE_DIR = os.path.join(WORKSPACE_DIR, "office")
SKILLS_DIR = os.path.join(OFFICE_DIR, "skills")
TASKS_FILE = os.path.join(WORKSPACE_DIR, "tasks.json")

for d in [WORKSPACE_DIR, MEMORY_DIR, PERSONAS_DIR, SCRIPTS_DIR, OFFICE_DIR, SKILLS_DIR]:
    os.makedirs(d, exist_ok=True)
