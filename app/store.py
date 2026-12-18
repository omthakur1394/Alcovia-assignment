import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import ACTIONS_LOG_PATH, DATA_DIR


class DataStore:
    def __init__(self, data_dir: Path = DATA_DIR, actions_log_path: Path = ACTIONS_LOG_PATH) -> None:
        self.data_dir = data_dir
        self.actions_log_path = actions_log_path
        self.students: dict[str, dict[str, Any]] = {}
        self.parents: dict[str, dict[str, Any]] = {}
        self.coaches: dict[str, dict[str, Any]] = {}
        self.roadmaps: dict[str, dict[str, Any]] = {}
        self.sessions: list[dict[str, Any]] = []
        self.sessions_by_id: dict[str, dict[str, Any]] = {}
        self.progress_logs: list[dict[str, Any]] = []
        self.faqs: list[dict[str, Any]] = []
        self.meta: dict[str, Any] = {}
        self.now: datetime = datetime.now()
        self.task_counter: int = 0
        self.feedback_counter: int = 0
        self.reset(clear_log=False)

    def _load_json(self, filename: str) -> Any:
        with open(self.data_dir / filename, "r", encoding="utf-8") as f:
            return json.load(f)

    def reset(self, clear_log: bool = True) -> None:
        students_list = self._load_json("students.json")
        parents_list = self._load_json("parents.json")
        coaches_list = self._load_json("coaches.json")
        roadmaps_list = self._load_json("roadmaps.json")

        self.students = {s["student_id"]: s for s in students_list}
        self.parents = {p["parent_id"]: p for p in parents_list}
        self.coaches = {c["coach_id"]: c for c in coaches_list}
        self.roadmaps = {r["student_id"]: r for r in roadmaps_list}
        self.sessions = self._load_json("sessions.json")
        self.sessions_by_id = {s["session_id"]: s for s in self.sessions}
        self.progress_logs = self._load_json("progress_logs.json")
        self.faqs = self._load_json("faqs.json")
        self.meta = self._load_json("meta.json")
        self.now = datetime.fromisoformat(self.meta["now"])
        self.task_counter = 0
        self.feedback_counter = 0

        if clear_log:
            self.actions_log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.actions_log_path, "w", encoding="utf-8") as f:
                f.write("")

    def next_task_id(self) -> str:
        self.task_counter += 1
        return f"T-{self.task_counter:04d}"

    def next_feedback_id(self) -> str:
        self.feedback_counter += 1
        return f"FB-{self.feedback_counter:04d}"

    def append_action(self, action_type: str, caller_id: str, role: str, payload: dict[str, Any]) -> None:
        self.actions_log_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": self.meta["now"],
            "action": action_type,
            "caller_id": caller_id,
            "role": role,
            "payload": payload,
        }
        with open(self.actions_log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
