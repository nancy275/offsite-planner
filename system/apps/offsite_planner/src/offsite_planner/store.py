"""The tracker's data: hotels from the research files, plus what the user records about each one.

The research files (``RESEARCH_DIR``, one JSON file per group of regions) are the raw
source and are only ever read. What the user records -- status, dates, quotes, the
pasted reply, the email template -- lives in one JSON file under the app's data dir.
"""

import json
import os
import re
import threading
from datetime import date
from pathlib import Path
from typing import Any

from loguru import logger

RESEARCH_DIR = Path(os.environ.get("OFFSITE_PLANNER_RESEARCH_DIR", "data/offsite-planner/research"))

# A hotel that has been sent an RFP and not answered for this many days shows as follow-up due.
FOLLOW_UP_AFTER_DAYS = 3

STATUS_LABELS = {
    "not_sent": "Not sent",
    "sent": "Sent",
    "replied": "Replied",
    "declined": "Declined",
    "skip": "Not contacting",
}

# What the trip is: who it is for, the two date options, how many rooms, when replies are due, the budget, where
# everyone flies from and the destinations being compared. A new planner starts with all of it blank and fills it in
# on the Settings page; nothing about a particular trip is written into the app itself.
BLANK_SETTINGS: dict[str, Any] = {
    "organization": "",
    "event_title": "",
    "option1": {"start": "", "end": ""},
    "option2": {"start": "", "end": ""},
    "rooms": 0,
    "replies_due": "",
    "target_rate": {"low": 0, "high": 0},
    "home_airport": "",
    "max_travel_hours": 0,
    "organizer_name": "",
    # One per destination, in the order the pages show them. ``match`` is how the research names the region (the
    # start of its name); ``name`` is the short name the pages use. The rest is the hand-written story.
    "destinations": [],
}

BLANK_DESTINATION: dict[str, Any] = {
    "name": "", "match": "", "fit": "", "fit_label": "", "verdict": "", "watch": "", "feel": "", "weather": "",
    "weekend": [],
}


def settings_of(state: dict[str, Any]) -> dict[str, Any]:
    """The trip's settings with every field present, blank where nothing was saved."""
    saved = state.get("settings") or {}
    out = {**BLANK_SETTINGS, **saved}
    for key in ("option1", "option2", "target_rate"):
        out[key] = {**BLANK_SETTINGS[key], **(saved.get(key) or {})}
    out["destinations"] = [{**BLANK_DESTINATION, **d} for d in out["destinations"] or []]
    return out


def _long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def _option_line(option: dict[str, str], label: str) -> str:
    if not option.get("start") or not option.get("end"):
        return ""
    nights = (date.fromisoformat(option["end"]) - date.fromisoformat(option["start"])).days
    return f"- {label}: {_long_date(option['start'])} to {_long_date(option['end'])} ({nights} night{'s' * (nights != 1)})"


def default_template(settings: dict[str, Any]) -> dict[str, str]:
    """The RFP email a planner starts from, written from the trip's settings; blanks stay as [brackets] to fill in."""
    event = " ".join(x for x in (settings["organization"], settings["event_title"]) if x) or "[event name]"
    rooms = str(settings["rooms"] or "[number of]")
    options = [line for line in (_option_line(settings["option1"], "Option 1"), _option_line(settings["option2"], "Option 2")) if line]
    dates = "\n".join(options) if options else "- [dates]"
    due = date.fromisoformat(settings["replies_due"]) if settings["replies_due"] else None
    reply_by = f"{due:%a}, {due:%b} {due.day}" if due else "[date]"
    return {
        "subject": f"Group inquiry: {event} ({rooms} rooms)",
        "body": f"""Hello [hotel] Group Sales team,

We are planning a team offsite and would love to host it with you. We're still in the early stages of evaluating potential partners and would love to get some preliminary information on availability and pricing. For the right venue, we do have flexibility within the details below.

Event Name: {event}
Dates:
{dates}
Estimated Rooms Needed: {rooms}

We'd love to understand the following information:
- Hotel availability for the date ranges provided
- Total number of rooms available at the property and their nightly rate (standard/single room types preferred; if {rooms} standard rooms are not available, please list the different room types and costs)
- Meeting and group dining space options that could support team sessions, meals, and social gatherings
- Rate per room and/or event package pricing for meeting spaces and other necessities
- Any food & beverage minimums or required spend for our group size
- Activities on site or nearby

Please provide a reply by {reply_by}. We're excited about the possibility of working together and look forward to your response!

{settings["organizer_name"] or "[your name]"}""",
    }


EMPTY_QUOTE = {"avail": "", "rooms": "", "rate": ""}
EMPTY_CONTACT = {"name": "", "title": "", "email": "", "phone": ""}

# The tracking fields a save may change, and what a hotel nobody has touched holds.
TRACKING_DEFAULTS: dict[str, Any] = {
    "status": "not_sent",
    "sent_on": None,
    "q1": EMPTY_QUOTE,
    "q2": EMPTY_QUOTE,
    "fb": "",
    "meeting": "",
    "notes": "",
    "reply": "",
    "contact": EMPTY_CONTACT,
    "history": [],
}
REPLY_FIELDS = ("q1", "q2", "fb", "meeting", "notes", "reply", "contact")

# A hotel's history keeps its newest entries up to this many; older ones drop off as new ones are added.
MAX_HISTORY_ENTRIES = 200

_lock = threading.Lock()


def hotel_id(name: str) -> str:
    """A stable id for a hotel, from its name."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def short_region(name: str, destinations: list[dict[str, Any]]) -> str:
    """The short name the pages use for a research region: the destination whose ``match`` starts its name, else the
    research name itself."""
    for d in destinations:
        if d.get("match") and name.startswith(d["match"]):
            return d.get("name") or d["match"]
    return name


def load_research(destinations: list[dict[str, Any]] | None = None) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    """Every researched hotel (with its short region and id), each region's facts, and what could not be read.

    A research file that does not parse, a region or hotel with no name, or a second hotel with the same id is
    left out and described in the third value, so one bad record never hides the rest.
    """
    hotels: list[dict[str, Any]] = []
    regions: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    seen: set[str] = set()
    # No research yet is how a new planner starts, not a problem: the tracker says hotels appear once researched.
    paths = sorted(RESEARCH_DIR.glob("*.json"))
    for path in paths:
        try:
            document = json.loads(path.read_text())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            problems.append(f"{path.name} could not be read, so its hotels are missing ({e}).")
            logger.warning("Research file {} could not be read: {}", path, e)
            continue
        file_regions = document.get("regions", []) if isinstance(document, dict) else []
        for region in file_regions:
            if not isinstance(region, dict) or not isinstance(region.get("region"), str):
                problems.append(f"{path.name} has a region with no name, so it is left out.")
                continue
            short = short_region(region["region"], destinations or [])
            regions[short] = {key: value for key, value in region.items() if key != "hotels"}
            for hotel in region.get("hotels", []):
                if not isinstance(hotel, dict) or not isinstance(hotel.get("name"), str) or not hotel["name"].strip():
                    problems.append(f"{path.name} has a hotel in {short} with no name, so it is left out.")
                    continue
                hid = hotel_id(hotel["name"])
                if hid in seen:
                    problems.append(f"{hotel['name']} appears twice; the copy in {path.name} is left out.")
                    continue
                seen.add(hid)
                hotels.append({**hotel, "id": hid, "region": short, "research_file": path.name})
    order = [d.get("name") or d.get("match") for d in destinations or []]
    hotels.sort(key=lambda h: order.index(h["region"]) if h["region"] in order else len(order))
    return hotels, regions, problems


def _state_path(data_dir: Path) -> Path:
    return data_dir / "tracker.json"


def load_state(data_dir: Path) -> dict[str, Any]:
    path = _state_path(data_dir)
    if not path.is_file():
        return {"hotels": {}, "events_team": [], "archived_regions": []}
    state = json.loads(path.read_text())
    state.setdefault("hotels", {})
    state.setdefault("events_team", [])
    state.setdefault("archived_regions", [])
    return state


def _save_state(data_dir: Path, state: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = _state_path(data_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(path)


def tracking_for(state: dict[str, Any], hid: str) -> dict[str, Any]:
    return {**TRACKING_DEFAULTS, **state["hotels"].get(hid, {})}


def display_status(tracking: dict[str, Any], today: date) -> str:
    """The status to show: a sent RFP with no answer after a few days shows as follow-up due."""
    if tracking["status"] == "sent" and tracking["sent_on"]:
        if (today - date.fromisoformat(tracking["sent_on"])).days >= FOLLOW_UP_AFTER_DAYS:
            return "follow_up"
    return tracking["status"]


def update_hotel(data_dir: Path, hid: str, changes: dict[str, Any], today: date, by: str) -> dict[str, Any]:
    """Apply a save to one hotel, recording what changed (and who changed it) in its history; returns its tracking.

    ``by`` is the requester's participant key (``owner``, ``user:<id>`` or ``agent:<id>``).
    """
    with _lock:
        state = load_state(data_dir)
        before = tracking_for(state, hid)
        after: dict[str, Any] = {**before, **changes, "history": list(before["history"])}
        stamp = today.isoformat()
        if after["status"] != before["status"]:
            if after["status"] == "sent" and not after["sent_on"]:
                after["sent_on"] = stamp
            if after["status"] == "not_sent":
                after["sent_on"] = None
            after["history"].append(
                {"date": stamp, "text": f"Marked {STATUS_LABELS[after['status']].lower()}", "by": by}
            )
        if any(after[field] != before[field] for field in REPLY_FIELDS):
            after["history"].append({"date": stamp, "text": "Reply details updated", "by": by})
        after["history"] = after["history"][-MAX_HISTORY_ENTRIES:]
        state["hotels"][hid] = after
        _save_state(data_dir, state)
        return after


def update_template(data_dir: Path, subject: str, body: str) -> dict[str, str]:
    with _lock:
        state = load_state(data_dir)
        state["template"] = {"subject": subject, "body": body}
        _save_state(data_dir, state)
        return state["template"]


def update_events_team(data_dir: Path, emails: list[str]) -> list[str]:
    """Save who is on the events team (who may see the tracker), as lower-case emails without repeats."""
    team = list(dict.fromkeys(e.strip().lower() for e in emails if e.strip()))
    with _lock:
        state = load_state(data_dir)
        state["events_team"] = team
        _save_state(data_dir, state)
        return team


def update_archived_regions(data_dir: Path, regions: list[str]) -> list[str]:
    """Save which destinations are archived: kept in the tracker, left out of the overview and summary."""
    archived = list(dict.fromkeys(r.strip() for r in regions if r.strip()))
    with _lock:
        state = load_state(data_dir)
        state["archived_regions"] = archived
        _save_state(data_dir, state)
        return archived


# The decide-by date a quote's notes give ("Valid only with a signed agreement by Dec 18, 2026", "decide by Jan 15").
# A deadline comes before the trip, so with no year given it is the last such day on or before the trip's first date.
DECIDE_BY_PATTERN = re.compile(
    r"\b(?:by|before)\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:(?:st|nd|rd|th)?,?\s+(\d{4}))?\b",
    re.IGNORECASE,
)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def decide_by(notes: str, trip_start: str) -> str | None:
    """The date (YYYY-MM-DD) a hotel's notes say to decide by, or None when they give none (or an impossible one).

    ``trip_start`` is the trip's first date (YYYY-MM-DD) and places a deadline with no year; with none set, such a
    deadline is read as the next one from today.
    """
    match = DECIDE_BY_PATTERN.search(notes or "")
    if not match:
        return None
    month, day = MONTHS.index(match.group(1).lower()) + 1, int(match.group(2))
    try:
        if match.group(3):
            return date(int(match.group(3)), month, day).isoformat()
        if trip_start:
            anchor = date.fromisoformat(trip_start)
            year = anchor.year if (month, day) <= (anchor.month, anchor.day) else anchor.year - 1
        else:
            today = date.today()
            year = today.year if (month, day) >= (today.month, today.day) else today.year + 1
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def update_settings(data_dir: Path, settings: dict[str, Any]) -> dict[str, Any]:
    """Save the trip's settings; returns them with every field present."""
    with _lock:
        state = load_state(data_dir)
        state["settings"] = settings
        _save_state(data_dir, state)
        return settings_of(state)
