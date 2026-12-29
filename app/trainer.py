"""Read-only trainer view: the owner's saved data, a note the owner writes, and bounded trainer questions.

Nothing here calls Hevy, Garmin or a model, and nothing here writes training records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.dashboard import dashboard_data
from app.garmin_data import garmin_page
from app.present import format_weight
from app.training_plan import WeeklyPlan

NOTE_MAX = 600
QUESTION_MAX = 600
REPLY_KEEP = 5
CHECKINS_SHOWN = 5
WORKOUTS_SHOWN = 8
GARMIN_DAYS_SHOWN = 3
# Only these keys of a coach outcome are kept for the trainer; plan proposals never are.
REPLY_FIELDS = ("status", "message", "observed_facts", "suggested_action", "uncertainty",
                "missing_information", "supporting_workout_ids")
ACTIVITY_LABELS = {"sedentary": "Sedentary", "light": "Light", "moderate": "Moderate", "high": "High"}


def local_day(timezone_name: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(ZoneInfo(timezone_name)).date().isoformat()


def health_note(database) -> dict | None:
    note = (database.get_trainer_desk() or {}).get("health_note") or {}
    text = (note.get("text") or "").strip()
    return {"text": text, "updated_at": note.get("updated_at")} if text else None


def save_health_note(database, text: str, now: str) -> None:
    """An empty note removes it; the note is the owner's wording, never a record of a diagnosis."""
    desk = database.get_trainer_desk() or {}
    cleaned = text.strip()
    if cleaned:
        desk["health_note"] = {"text": cleaned, "updated_at": now}
    else:
        desk.pop("health_note", None)
    database.save_trainer_desk(desk)


def questions_left(database, cap: int, today: str) -> int:
    asks = (database.get_trainer_desk() or {}).get("asks") or {}
    used = int(asks.get("count") or 0) if asks.get("date") == today else 0
    return max(0, cap - used)


def count_question(database, today: str) -> None:
    """Each trainer question may make paid model calls, so attempts are counted per local day."""
    desk = database.get_trainer_desk() or {}
    asks = desk.get("asks") or {}
    used = int(asks.get("count") or 0) if asks.get("date") == today else 0
    desk["asks"] = {"date": today, "count": used + 1}
    database.save_trainer_desk(desk)


def save_reply(database, question: str, outcome: dict, now: str) -> None:
    desk = database.get_trainer_desk() or {}
    reply_id = int(desk.get("reply_seq") or 0) + 1
    body = {key: outcome.get(key) for key in REPLY_FIELDS if outcome.get(key) is not None}
    replies = [*(desk.get("replies") or []), {"reply_id": reply_id, "created_at": now, "question": question, **body}]
    desk.update(reply_seq=reply_id, replies=replies[-REPLY_KEEP:])
    database.save_trainer_desk(desk)


def latest_reply(database) -> dict | None:
    replies = (database.get_trainer_desk() or {}).get("replies") or []
    return replies[-1] if replies else None


def overview(database) -> dict:
    """Everything the Trainer page shows, from saved records only. Missing stays missing."""
    profile = database.get_profile() or {}
    unit = profile.get("weight_unit")
    entry = database.get_body_entry() or {}
    height = entry.get("height_cm")
    details = [
        ("Age", f"{entry['age_years']} years" if entry.get("age_years") else None),
        ("Height", f"{height:g} cm / {height / 2.54:.1f} in" if height else None),
        ("Sex used for estimates", entry["sex"].title() if entry.get("sex") else None),
        ("Activity level", ACTIVITY_LABELS.get(entry.get("activity"), (entry.get("activity") or "").replace("_", " ").title() or None)),
        ("Training days", f"{entry['days_per_week']} per week" if entry.get("days_per_week") else None),
        ("Session length", f"{entry['session_minutes']} minutes" if entry.get("session_minutes") else None),
        ("Trains at", entry["train_where"].title() if entry.get("train_where") else None),
    ]
    garmin = garmin_page(database)
    return {
        "note": health_note(database),
        "goals": database.list_goals(),
        "details": [(label, value) for label, value in details if value],
        "details_saved_at": entry.get("updated_at"),
        "dashboard": dashboard_data(database, unit),
        "plan": _plan(database, unit),
        "workouts": database.list_workouts(WORKOUTS_SHOWN, 0),
        "check_ins": database.list_check_ins(limit=CHECKINS_SHOWN),
        "garmin_days": (garmin.get("days") or [])[:GARMIN_DAYS_SHOWN],
        "garmin_synced_at": (garmin.get("state") or {}).get("last_success_at"),
    }


def _plan(database, unit) -> dict | None:
    saved = database.latest_training_plan()
    if not saved:
        return None
    plan = WeeklyPlan.model_validate(saved["weekly_plan"]).model_dump(mode="json")
    for day in plan["days"]:
        for exercise in day["exercises"]:
            exercise["load_display"] = format_weight(exercise["weight_kg"], unit) if exercise["weight_kg"] is not None else None
    return {"name": plan["name"], "days": plan["days"], "saved_at": saved.get("created_at")}
