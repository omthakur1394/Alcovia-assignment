import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.auth import ToolError, get_authorized_student_ids, require_student_access
from app.config import DEFAULT_TIMEZONE_OFFSET, MAX_FAQ_RESULTS
from app.store import DataStore

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_students",
        "description": (
            "List the students that the authenticated caller is authorized to view or act for "
            "(a teen sees only themselves; a parent sees their linked children; a coach sees their assigned students). "
            "Optionally filter by student name (case-insensitive substring match). "
            "Call this first when a caller refers to a student by name or does not provide a student_id."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional full or partial student name to filter results (case-insensitive).",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Retrieve a student's personal roadmap including goals, milestones, statuses, and due dates. "
            "Returns 'not_found' if the student does not have a roadmap on record, or 'forbidden' if the caller "
            "is not authorized for that student."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique identifier of the student (e.g. 'ST001').",
                }
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List mentoring sessions for a student, sorted by start time (earliest first). "
            "Filter by status='upcoming' for future scheduled sessions or status='past' for completed, cancelled, "
            "or past-dated sessions; omit status to return all sessions. Returns 'forbidden' if unauthorized."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique identifier of the student (e.g. 'ST001').",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming' or 'past'. Omit to include all sessions.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Retrieve dated progress log entries for a student, sorted earliest first. "
            "Optional 'from' and 'to' YYYY-MM-DD bounds are inclusive. Returns 'invalid_request' for malformed dates "
            "or inverted ranges, and 'forbidden' if unauthorized."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique identifier of the student (e.g. 'ST012').",
                },
                "from": {
                    "type": "string",
                    "description": "Optional inclusive start date in YYYY-MM-DD format.",
                },
                "to": {
                    "type": "string",
                    "description": "Optional inclusive end date in YYYY-MM-DD format.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia program FAQs by natural-language query. "
            "Results are filtered to entries the caller's role is permitted to see and ordered by relevance and recency. "
            "Use this for policy, schedule, pricing, or app questions."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Question or keywords to search in the FAQ knowledge base.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move an upcoming scheduled session to a new future ISO-8601 date and time. "
            "Refuses completed, cancelled, or past sessions, refuses non-future target datetimes, "
            "and refuses callers not authorized for the session's student."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Unique identifier of the session to reschedule (e.g. 'S005').",
                },
                "new_datetime": {
                    "type": "string",
                    "description": "New start datetime in ISO-8601 format (e.g. '2026-12-28T17:30:00+05:30').",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create an escalation task for a student's assigned guidance coach (e.g. mentor change, scheduling conflict, "
            "or support request). Requires authorization for the student and logs the task."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique identifier of the student (e.g. 'ST009').",
                },
                "reason": {
                    "type": "string",
                    "description": "Short category or reason code for the escalation (e.g. 'mentor_change').",
                },
                "summary": {
                    "type": "string",
                    "description": "Clear, factual summary of the request and any preferences.",
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint about the program on behalf of an authorized student. "
            "Returns a unique feedback_id and persists the entry in the action log."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "Unique identifier of the student (e.g. 'ST010').",
                },
                "text": {
                    "type": "string",
                    "description": "Feedback or complaint text to record.",
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]

_STOP_WORDS = {
    "a", "an", "and", "are", "can", "do", "does", "for", "get", "how",
    "i", "in", "is", "it", "my", "of", "on", "or", "the", "to", "what",
    "when", "where", "which", "who", "with",
}


def _default_tz() -> timezone:
    sign = 1 if DEFAULT_TIMEZONE_OFFSET.startswith("+") else -1
    parts = DEFAULT_TIMEZONE_OFFSET.lstrip("+-").split(":")
    hours = int(parts[0])
    minutes = int(parts[1]) if len(parts) > 1 else 0
    return timezone(timedelta(hours=hours, minutes=minutes) * sign)


def _parse_iso_datetime(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("invalid_request", "Datetime must be a non-empty ISO-8601 string.")
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolError("invalid_request", f"Invalid ISO-8601 datetime: '{value}'.") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_default_tz())
    return dt


def _parse_iso_date(value: str, field_name: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ToolError("invalid_request", f"'{field_name}' must be in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolError("invalid_request", f"Invalid date for '{field_name}': '{value}'.") from exc


def _format_session(session: dict[str, Any]) -> dict[str, Any]:
    summary = session.get("summary_for_family")
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": summary if summary else None,
    }


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {t for t in tokens if len(t) > 1 and t not in _STOP_WORDS}


def handle_list_students(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    allowed_ids = get_authorized_student_ids(store, caller_id, role)
    name_filter = args.get("name")
    if name_filter is not None and not isinstance(name_filter, str):
        raise ToolError("invalid_request", "'name' must be a string.")

    needle = name_filter.strip().lower() if isinstance(name_filter, str) else ""
    students_out: list[dict[str, Any]] = []
    for sid in allowed_ids:
        student = store.students.get(sid)
        if not student:
            continue
        clean_name = " ".join(student["name"].split())
        if needle and needle not in clean_name.lower():
            continue
        students_out.append(
            {
                "student_id": student["student_id"],
                "name": student["name"],
                "grade": student["grade"],
                "coach_id": student["coach_id"],
                "status": student["status"],
            }
        )
    return {"students": students_out}


def handle_get_roadmap(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    student_id = args.get("student_id")
    require_student_access(store, caller_id, role, student_id)
    roadmap = store.roadmaps.get(student_id)
    if not roadmap:
        raise ToolError("not_found", f"No roadmap found for student '{student_id}'.")
    return roadmap


def handle_list_sessions(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    student_id = args.get("student_id")
    require_student_access(store, caller_id, role, student_id)

    status_filter = args.get("status")
    if status_filter is not None and status_filter not in ("upcoming", "past"):
        raise ToolError("invalid_request", "'status' must be 'upcoming', 'past', or omitted.")

    matched: list[tuple[datetime, dict[str, Any]]] = []
    for session in store.sessions:
        if session["student_id"] != student_id:
            continue
        start_dt = _parse_iso_datetime(session["start"])
        is_upcoming = start_dt >= store.now and session["status"] == "scheduled"
        if status_filter == "upcoming" and not is_upcoming:
            continue
        if status_filter == "past" and is_upcoming:
            continue
        matched.append((start_dt, _format_session(session)))

    matched.sort(key=lambda item: item[0])
    return {"sessions": [item[1] for item in matched]}


def handle_get_progress(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    student_id = args.get("student_id")
    require_student_access(store, caller_id, role, student_id)

    from_raw = args.get("from")
    to_raw = args.get("to")
    from_date = _parse_iso_date(from_raw, "from") if from_raw is not None else None
    to_date = _parse_iso_date(to_raw, "to") if to_raw is not None else None

    if from_date and to_date and from_date > to_date:
        raise ToolError("invalid_request", "'from' date cannot be after 'to' date.")

    entries: list[tuple[date, dict[str, Any]]] = []
    for log in store.progress_logs:
        if log["student_id"] != student_id:
            continue
        log_date = _parse_iso_date(log["date"], "date")
        if from_date and log_date < from_date:
            continue
        if to_date and log_date > to_date:
            continue
        entries.append(
            (
                log_date,
                {
                    "log_id": log["log_id"],
                    "student_id": log["student_id"],
                    "date": log["date"],
                    "text": log["text"],
                },
            )
        )

    entries.sort(key=lambda item: item[0])
    return {"entries": [item[1] for item in entries]}


def handle_search_faqs(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    get_authorized_student_ids(store, caller_id, role)
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise ToolError("invalid_request", "'query' must be a non-empty string.")

    query_clean = query.strip().lower()
    query_tokens = _tokenize(query_clean)
    if not query_tokens:
        query_tokens = set(re.findall(r"[a-z0-9]+", query_clean))

    scored: list[tuple[float, str, dict[str, Any]]] = []
    for faq in store.faqs:
        audience = faq.get("audience", "all")
        if audience == "internal" and role != "coach":
            continue

        question_text = faq.get("question", "")
        answer_text = faq.get("answer", "")
        q_tokens = _tokenize(question_text)
        a_tokens = _tokenize(answer_text)

        q_overlap = len(query_tokens & q_tokens)
        a_overlap = len(query_tokens & a_tokens)
        score = q_overlap * 2.0 + a_overlap * 1.0
        if query_clean in question_text.lower():
            score += 5.0
        elif query_clean in answer_text.lower():
            score += 2.0

        if score > 0:
            scored.append(
                (
                    score,
                    faq.get("updated_at", ""),
                    {
                        "faq_id": faq["faq_id"],
                        "question": faq["question"],
                        "answer": faq["answer"],
                        "updated_at": faq["updated_at"],
                    },
                )
            )

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"results": [item[2] for item in scored[:MAX_FAQ_RESULTS]]}


def handle_reschedule_session(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    get_authorized_student_ids(store, caller_id, role)
    session_id = args.get("session_id")
    new_datetime_raw = args.get("new_datetime")

    if not isinstance(session_id, str) or not session_id.strip():
        raise ToolError("invalid_request", "'session_id' must be a non-empty string.")
    if not isinstance(new_datetime_raw, str) or not new_datetime_raw.strip():
        raise ToolError("invalid_request", "'new_datetime' must be a non-empty ISO-8601 string.")

    session = store.sessions_by_id.get(session_id)
    if not session:
        raise ToolError("not_found", f"Session '{session_id}' was not found.")

    student = require_student_access(store, caller_id, role, session["student_id"])
    if student.get("status") != "active":
        raise ToolError("invalid_request", f"Cannot reschedule session for {student.get('status')} student.")

    if session["status"] != "scheduled":
        raise ToolError("invalid_request", f"Cannot reschedule a session with status '{session['status']}'.")

    current_start = _parse_iso_datetime(session["start"])
    if current_start < store.now:
        raise ToolError("invalid_request", "Cannot reschedule a session that is already in the past.")

    new_dt = _parse_iso_datetime(new_datetime_raw)
    if new_dt <= store.now:
        raise ToolError("invalid_request", "'new_datetime' must be in the future.")

    old_start = session["start"]
    session["start"] = new_dt.isoformat()
    store.append_action(
        "reschedule_session",
        caller_id,
        role,
        {
            "session_id": session_id,
            "student_id": session["student_id"],
            "old_start": old_start,
            "new_start": session["start"],
        },
    )
    return {"session": _format_session(session)}


def handle_escalate_to_coach(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    student_id = args.get("student_id")
    student = require_student_access(store, caller_id, role, student_id)

    reason = args.get("reason")
    summary = args.get("summary")
    if not isinstance(reason, str) or not reason.strip():
        raise ToolError("invalid_request", "'reason' must be a non-empty string.")
    if not isinstance(summary, str) or not summary.strip():
        raise ToolError("invalid_request", "'summary' must be a non-empty string.")

    task = {
        "task_id": store.next_task_id(),
        "student_id": student_id,
        "coach_id": student["coach_id"],
        "reason": reason.strip(),
    }
    store.append_action(
        "escalate_to_coach",
        caller_id,
        role,
        {**task, "summary": summary.strip()},
    )
    return {"task": task}


def handle_log_feedback(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    student_id = args.get("student_id")
    require_student_access(store, caller_id, role, student_id)

    text = args.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ToolError("invalid_request", "'text' must be a non-empty string.")

    feedback = {
        "feedback_id": store.next_feedback_id(),
        "student_id": student_id,
    }
    store.append_action(
        "log_feedback",
        caller_id,
        role,
        {**feedback, "text": text.strip()},
    )
    return {"feedback": feedback}


TOOL_HANDLERS = {
    "list_students": handle_list_students,
    "get_roadmap": handle_get_roadmap,
    "list_sessions": handle_list_sessions,
    "get_progress": handle_get_progress,
    "search_faqs": handle_search_faqs,
    "reschedule_session": handle_reschedule_session,
    "escalate_to_coach": handle_escalate_to_coach,
    "log_feedback": handle_log_feedback,
}
