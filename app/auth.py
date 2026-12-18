from app.config import VALID_ROLES
from app.store import DataStore


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def get_authorized_student_ids(store: DataStore, caller_id: str, role: str) -> list[str]:
    if not caller_id or not isinstance(caller_id, str):
        raise ToolError("invalid_request", "caller_id must be a non-empty string.")
    if role not in VALID_ROLES:
        raise ToolError("invalid_request", f"role must be one of: {', '.join(VALID_ROLES)}.")

    if role == "teen":
        if caller_id not in store.students:
            raise ToolError("forbidden", "Caller is not a recognized teen.")
        return [caller_id]

    if role == "parent":
        parent = store.parents.get(caller_id)
        if not parent:
            raise ToolError("forbidden", "Caller is not a recognized parent.")
        return list(parent.get("student_ids", []))

    coach = store.coaches.get(caller_id)
    if not coach:
        raise ToolError("forbidden", "Caller is not a recognized coach.")
    return list(coach.get("student_ids", []))


def require_student_access(store: DataStore, caller_id: str, role: str, student_id: str) -> dict:
    if not student_id or not isinstance(student_id, str):
        raise ToolError("invalid_request", "student_id must be a non-empty string.")

    allowed_ids = get_authorized_student_ids(store, caller_id, role)
    if student_id not in allowed_ids:
        raise ToolError("forbidden", "Caller is not authorized to access this student.")

    student = store.students.get(student_id)
    if not student:
        raise ToolError("not_found", f"Student '{student_id}' was not found.")
    return student
