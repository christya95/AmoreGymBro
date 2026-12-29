"""History page view: when training happened, what was done, and how the last session compares.

Everything here is read from confirmed Hevy rows and calculated in code. It states what the record
shows (dates, best sets, a drop in reps) and never rates effort, readiness or form.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.present import format_set, format_weight
from app.timeutil import parse_iso

WEEKS_SHOWN = 8
WORKOUTS_SHOWN = 6
TREND_MIN_SESSIONS = 3  # Two points are a comparison, not a trend.
SAME_WEIGHT_KG = 0.05   # Hevy stores converted pounds; tiny differences are the same plate.


def consistency(workouts: list[dict], timezone_name: str, now: datetime | None = None) -> dict:
    """Last workout and a week-by-week count. Undated workouts are counted but cannot be placed."""
    zone = ZoneInfo(timezone_name)
    today = (now or datetime.now(timezone.utc)).astimezone(zone).date()
    days = sorted(day for day in (_local_day(item.get("start_time"), zone) for item in workouts) if day)
    this_week = today - timedelta(days=today.weekday())
    weeks = []
    for back in range(WEEKS_SHOWN - 1, -1, -1):
        start = this_week - timedelta(weeks=back)
        count = sum(1 for day in days if start <= day < start + timedelta(days=7))
        first_of_month = not weeks or start.month != (start - timedelta(weeks=1)).month
        weeks.append({"start": start.isoformat(), "label": f"{start:%b} {start.day}", "count": count,
                      "short": f"{start:%b} {start.day}" if first_of_month else str(start.day),
                      "marks": list(range(min(count, 5))), "current": back == 0})
    last = days[-1] if days else None
    return {
        "total": len(workouts), "undated": len(workouts) - len(days),
        "last_date": last.isoformat() if last else None,
        "last_ago": _ago((today - last).days) if last else None,
        "weeks": weeks, "recent_count": sum(week["count"] for week in weeks),
    }


def workout_cards(rows: list[dict], end_times: dict[str, str | None], unit: str | None,
                  distance_unit: str | None, limit: int = WORKOUTS_SHOWN) -> list[dict]:
    """Newest workouts in logged exercise order, each exercise reduced to its best working set."""
    workouts: dict[str, dict] = {}
    for row in rows:
        workout_id = str(row["workout_id"])
        workout = workouts.setdefault(workout_id, {
            "id": workout_id, "title": row.get("workout_title"), "start_time": row.get("start_time"),
            "exercises": {},
        })
        index = row.get("exercise_index") or 0
        exercise = workout["exercises"].setdefault(index, {
            "title": row.get("exercise_title") or "Exercise", "note": _clip(row.get("exercise_notes")), "sets": [],
        })
        if row.get("set_index") is not None:
            exercise["sets"].append(row)
    ordered = sorted(workouts.values(), key=lambda item: (item["start_time"] or "", item["id"]), reverse=True)
    cards = []
    for workout in ordered[:limit]:
        exercises = []
        for _, exercise in sorted(workout["exercises"].items()):
            working = _working(exercise["sets"])
            exercises.append({
                "title": exercise["title"], "note": exercise["note"], "set_count": len(working),
                "best": _set_line(_best_set(working), unit, distance_unit),
                "rep_drop": _rep_drop(working, unit),
            })
        cards.append({
            "id": workout["id"], "title": workout["title"], "start_time": workout["start_time"],
            "minutes": _minutes(workout["start_time"], end_times.get(workout["id"])), "exercises": exercises,
        })
    return cards


def exercise_cards(prepared: list[dict], unit: str | None, distance_unit: str | None) -> list[dict]:
    """Last session beside the one before it. `prepared` lists each exercise's sessions newest first."""
    cards = []
    for exercise in prepared:
        sessions = exercise["sessions"]
        if not sessions:
            continue
        bests = [_best_set(_working(session["sets"])) for session in sessions]
        last, previous = bests[0], bests[1] if len(bests) > 1 else None
        cards.append({
            "key": exercise["key"], "title": exercise["title"], "session_count": exercise["session_count"],
            "last": {"date": sessions[0].get("start_time"), "best": _set_line(last, unit, distance_unit)},
            "previous": ({"date": sessions[1].get("start_time"), "best": _set_line(previous, unit, distance_unit)}
                         if len(sessions) > 1 else None),
            "change": _change(last, previous) if len(sessions) > 1 else None,
            "note": next((session.get("untrusted_note") for session in sessions if session.get("untrusted_note")), None),
            "trend": _trend(list(reversed(bests)), unit),
            "last_start": sessions[0].get("start_time") or "",
        })
    cards.sort(key=lambda card: card["last_start"], reverse=True)
    return cards


def _local_day(value, zone):
    try:
        parsed = parse_iso(value)
    except (ValueError, TypeError):
        return None
    return parsed.astimezone(zone).date() if parsed else None


def _ago(days: int) -> str:
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days} days ago"
    return f"{days // 7} weeks ago"


def _minutes(start, end) -> int | None:
    try:
        began, finished = parse_iso(start), parse_iso(end)
    except (ValueError, TypeError):
        return None
    if not began or not finished:
        return None
    minutes = round((finished - began).total_seconds() / 60)
    return minutes if 0 < minutes <= 600 else None


def _working(sets: list[dict]) -> list[dict]:
    ordered = sorted(sets, key=lambda item: item.get("set_index") or 0)
    return [item for item in ordered if (item.get("set_type") or "normal") != "warmup"]


def _best_set(working: list[dict]) -> dict | None:
    """Heaviest working set, then most reps; without weights, most reps; otherwise the first set."""
    weighed = [item for item in working if item.get("weight_kg") is not None]
    if weighed:
        return max(weighed, key=lambda item: (item["weight_kg"], item.get("reps") or 0))
    counted = [item for item in working if item.get("reps") is not None]
    if counted:
        return max(counted, key=lambda item: item["reps"])
    return working[0] if working else None


def _set_line(entry: dict | None, unit, distance_unit) -> str | None:
    if entry is None:
        return None
    return format_set({**entry, "set_type": "normal"}, unit, distance_unit) or None


def _change(last: dict | None, previous: dict | None) -> str | None:
    """A plain comparison of two best sets. Lighter is not worse; it is only what was logged."""
    if not last or not previous:
        return None
    last_weight, previous_weight = last.get("weight_kg"), previous.get("weight_kg")
    last_reps, previous_reps = last.get("reps"), previous.get("reps")
    if last_weight is not None and previous_weight is not None:
        if last_weight > previous_weight + SAME_WEIGHT_KG:
            return "Heavier than the time before"
        if last_weight < previous_weight - SAME_WEIGHT_KG:
            return "Lighter than the time before"
        label = "Same weight"
    elif last_weight is None and previous_weight is None:
        label = "No added weight"
    else:
        return None
    if last_reps is not None and previous_reps is not None:
        if last_reps > previous_reps:
            return f"{label}, more reps"
        if last_reps < previous_reps:
            return f"{label}, fewer reps"
    return f"{label}, same reps" if last_reps is not None and previous_reps is not None else None


def _rep_drop(working: list[dict], unit) -> str | None:
    """Reps at one weight falling to half or less within a session: a fact a trainer may ask about."""
    groups: list[list[dict]] = []
    for item in working:
        weight, reps = item.get("weight_kg"), item.get("reps")
        if weight is None or reps is None:
            continue
        group = next((g for g in groups if abs(g[0]["weight_kg"] - weight) <= SAME_WEIGHT_KG), None)
        if group is None:
            groups.append([item])
        else:
            group.append(item)
    for group in groups:
        first, final = group[0]["reps"], group[-1]["reps"]
        if len(group) > 1 and first and final <= first / 2:
            return f"Reps fell from {first:g} to {final:g} at {format_weight(group[0]['weight_kg'], unit)}"
    return None


def _trend(bests_oldest_first: list[dict | None], unit) -> dict | None:
    """Best-set weight per session as sparkline points; only with enough weighed sessions to mean something."""
    weights = [best["weight_kg"] for best in bests_oldest_first if best and best.get("weight_kg") is not None]
    if len(weights) < TREND_MIN_SESSIONS:
        return None
    low, high = min(weights), max(weights)
    span = (high - low) or 1
    step = 96 / (len(weights) - 1)
    points = " ".join(f"{round(2 + index * step, 1)},{round(24 - (weight - low) / span * 20, 1)}"
                      for index, weight in enumerate(weights))
    return {"points": points, "count": len(weights),
            "label": f"Best set over {len(weights)} sessions: {format_weight(weights[0], unit)} to {format_weight(weights[-1], unit)}"}


def _clip(value, limit: int = 160) -> str | None:
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1] + "…"
