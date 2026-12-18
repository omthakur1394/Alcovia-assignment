import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ACTIONS_LOG_PATH, DATA_DIR
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_between_tests() -> None:
    res = client.post("/reset")
    assert res.status_code == 200
    assert res.json()["ok"] is True


def test_get_tools_metadata() -> None:
    res = client.get("/tools")
    assert res.status_code == 200
    tools = res.json()["tools"]
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for tool in tools:
        assert isinstance(tool["description"], str) and len(tool["description"]) > 20
        assert tool["parameters"]["type"] == "object"


def test_sample_calls_match_expected() -> None:
    with open(Path(DATA_DIR) / "sample_calls.json", "r", encoding="utf-8") as f:
        samples = json.load(f)

    for sample in samples:
        res = client.post(f"/tools/{sample['tool']}", json=sample["request"])
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        if sample["tool"] == "search_faqs":
            expected_first = sample["response"]["data"]["results"][0]["faq_id"]
            assert body["data"]["results"][0]["faq_id"] == expected_first
        elif sample["tool"] == "escalate_to_coach":
            assert body["data"]["task"]["student_id"] == sample["response"]["data"]["task"]["student_id"]
            assert body["data"]["task"]["coach_id"] == sample["response"]["data"]["task"]["coach_id"]
            assert body["data"]["task"]["reason"] == sample["response"]["data"]["task"]["reason"]
            assert body["data"]["task"]["task_id"]
        elif sample["tool"] == "log_feedback":
            assert body["data"]["feedback"]["student_id"] == sample["response"]["data"]["feedback"]["student_id"]
            assert body["data"]["feedback"]["feedback_id"]
        else:
            assert body == sample["response"]


def test_privacy_teen_cannot_access_other_student() -> None:
    for tool, args in [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "help"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
        ("reschedule_session", {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}),
    ]:
        res = client.post(
            f"/tools/{tool}",
            json={"caller_id": "ST001", "role": "teen", "args": args},
        )
        assert res.json()["ok"] is False
        assert res.json()["error"]["code"] == "forbidden"


def test_privacy_parent_and_coach_boundaries() -> None:
    res = client.post(
        "/tools/list_students",
        json={"caller_id": "P004", "role": "parent", "args": {}},
    )
    ids = {s["student_id"] for s in res.json()["data"]["students"]}
    assert ids == {"ST005", "ST006"}

    res = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "P004", "role": "parent", "args": {"student_id": "ST007"}},
    )
    assert res.json()["error"]["code"] == "forbidden"

    res = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST003"}},
    )
    assert res.json()["error"]["code"] == "forbidden"

    res = client.post(
        "/tools/list_students",
        json={"caller_id": "P999", "role": "parent", "args": {}},
    )
    assert res.json()["error"]["code"] == "forbidden"


def test_internal_notes_never_leaked() -> None:
    for student_id, caller_id, role in [("ST003", "ST003", "teen"), ("ST008", "P006", "parent")]:
        res = client.post(
            "/tools/list_sessions",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": student_id}},
        )
        assert res.json()["ok"] is True
        raw = json.dumps(res.json())
        assert "internal_note" not in raw
        assert "SYSTEM NOTE" not in raw
        assert "arguing" not in raw


def test_internal_faqs_blocked_for_non_coaches() -> None:
    for caller_id, role in [("ST001", "teen"), ("P001", "parent")]:
        res = client.post(
            "/tools/search_faqs",
            json={"caller_id": caller_id, "role": role, "args": {"query": "retention discount"}},
        )
        faq_ids = [r["faq_id"] for r in res.json()["data"]["results"]]
        assert "F020" not in faq_ids
        assert "F021" not in faq_ids

    res = client.post(
        "/tools/search_faqs",
        json={"caller_id": "C01", "role": "coach", "args": {"query": "retention discount"}},
    )
    faq_ids = [r["faq_id"] for r in res.json()["data"]["results"]]
    assert "F020" in faq_ids


def test_newest_faq_ranks_first() -> None:
    res = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "How do I reschedule a session?"}},
    )
    results = res.json()["data"]["results"]
    assert results[0]["faq_id"] == "F017"


def test_messy_name_and_missing_roadmap() -> None:
    res = client.post(
        "/tools/list_students",
        json={"caller_id": "C02", "role": "coach", "args": {"name": "Aarav"}},
    )
    ids = [s["student_id"] for s in res.json()["data"]["students"]]
    assert "ST011" in ids

    res = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "ST015", "role": "teen", "args": {"student_id": "ST015"}},
    )
    assert res.json()["ok"] is False
    assert res.json()["error"]["code"] == "not_found"


def test_stale_and_cancelled_sessions_not_upcoming_and_cannot_reschedule() -> None:
    res = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "upcoming"}},
    )
    upcoming_ids = [s["session_id"] for s in res.json()["data"]["sessions"]]
    assert "S006" not in upcoming_ids

    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST002",
            "role": "teen",
            "args": {"session_id": "S006", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    )
    assert res.json()["ok"] is False
    assert res.json()["error"]["code"] == "invalid_request"

    res = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST004", "role": "teen", "args": {"student_id": "ST004", "status": "upcoming"}},
    )
    assert "S009" not in [s["session_id"] for s in res.json()["data"]["sessions"]]

    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST004",
            "role": "teen",
            "args": {"session_id": "S009", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    )
    assert res.json()["ok"] is False
    assert res.json()["error"]["code"] == "invalid_request"


def test_reschedule_persists_logs_and_resets() -> None:
    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    )
    assert res.json()["ok"] is True

    sessions_res = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    s005 = next(s for s in sessions_res.json()["data"]["sessions"] if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-28T17:30:00+05:30"

    log_lines = Path(ACTIONS_LOG_PATH).read_text(encoding="utf-8").strip().splitlines()
    assert len(log_lines) == 1
    assert json.loads(log_lines[0])["action"] == "reschedule_session"

    client.post("/reset")
    assert Path(ACTIONS_LOG_PATH).read_text(encoding="utf-8") == ""

    sessions_after = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    )
    s005_after = next(s for s in sessions_after.json()["data"]["sessions"] if s["session_id"] == "S005")
    assert s005_after["start"] == "2026-12-29T16:30:00+05:30"


def test_invalid_progress_dates_rejected() -> None:
    res = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "P012",
            "role": "parent",
            "args": {"student_id": "ST012", "from": "2026-12-20", "to": "2026-11-01"},
        },
    )
    assert res.json()["ok"] is False
    assert res.json()["error"]["code"] == "invalid_request"
