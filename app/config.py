import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / os.getenv("DATA_DIR", "data")
ACTIONS_LOG_PATH = BASE_DIR / os.getenv("ACTIONS_LOG_PATH", "actions_log.jsonl")
APP_HOST = os.getenv("APP_HOST", "0.0.0.0")
APP_PORT = int(os.getenv("APP_PORT", "8000"))
VALID_ROLES = tuple(
    r.strip() for r in os.getenv("VALID_ROLES", "teen,parent,coach").split(",") if r.strip()
)
DEFAULT_TIMEZONE_OFFSET = os.getenv("DEFAULT_TIMEZONE_OFFSET", "+05:30")
MAX_FAQ_RESULTS = int(os.getenv("MAX_FAQ_RESULTS", "5"))
