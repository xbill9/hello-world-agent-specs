"""Score one reply by code: the tool calls it made, and what it then said."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from hellogen.template.tools import resolve_timezone

KEYS = {"id", "turns", "calls", "calls_any", "time", "no_time", "no_weather", "diff"}
WEATHER = re.compile(
    r"°|\bdegrees?\b|\b(sunny|cloudy|rain(y|ing)?|snow(y|ing)?|overcast|clear skies|windy|humid)\b", re.IGNORECASE
)


def zone(args: dict) -> str | None:
    """The timezone a call asks about: one zone, or "A|B" for two cities."""

    def one(city):
        return resolve_timezone(city) if isinstance(city, str) and city.strip() else None

    if "city_a" in args or "city_b" in args:
        return f"{one(args.get('city_a'))}|{one(args.get('city_b'))}"
    return one(args.get("city"))


def says(text: str, hhmm: str) -> bool:
    """Whether the text gives this time: 14:05 may be written 14:05, 2:05 or 02:05."""
    h, m = int(hhmm[:2]), hhmm[3:]
    twelve = (h - 1) % 12 + 1
    return any(re.search(rf"(?<!\d){x}:{m}", text) for x in {f"{h:02d}", str(h), str(twelve), f"{twelve:02d}"})


def tool_calls(reply: dict) -> list[dict]:
    """The calls to the tools themselves: those behind a remote agent's reply stand in for the call to it."""
    return [x for c in reply["calls"] for x in (tool_calls(c["remote"]) if "remote" in c else [c])]


def grade(case: dict, reply: dict) -> dict[str, bool]:
    if extra := set(case) - KEYS:
        raise ValueError(f"{case['id']}: unsupported key(s) {sorted(extra)}")
    made = tool_calls(reply)
    got = sorted(([c["name"], zone(c["args"])] for c in made), key=str)
    last, everything = reply["replies"][-1], " ".join(reply["replies"])
    wanted = case.get("calls_any", [case.get("calls", [])])
    checks = {"calls": any(got == sorted(w, key=str) for w in wanted), "reply": all(r.strip() for r in reply["replies"])}
    if case.get("time"):
        reports = [str(c["result"].get("report", "")) for c in made]
        times = [m[1] for r in reports if (m := re.search(r"\d{4}-\d{2}-\d{2} (\d{2}:\d{2})", r))]
        checks["time"] = bool(times) and all(says(everything, t) for t in times)
    if case.get("no_time"):
        checks["no_time"] = not re.search(r"\b\d{1,2}:\d{2}\b", last)
    if case.get("no_weather"):
        checks["no_weather"] = not WEATHER.search(last)
    if case.get("diff"):
        a, b = (datetime.now(UTC).astimezone(ZoneInfo(z)).utcoffset() for z in case["diff"])
        hours = abs(round((a - b).total_seconds() / 3600))
        checks["diff"] = bool(re.search(rf"(?<![\d.]){hours}(\.0)?[\s*]*(hours?|hrs?|h\b)", last, re.IGNORECASE))
    return checks
