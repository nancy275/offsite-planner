"""Shared fixtures: every test runs against a scratch copy of the research and a scratch data directory.

No test may read the live research under ``data/offsite-planner/research/`` or write the live
``data/.apps/offsite-planner/``: the autouse fixture below points the app at a copy of the committed research
fixtures (a trimmed sample of the real files, in their real shape) and at an empty data directory before anything
runs, and pins today's date so the follow-up rule is deterministic.
"""

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from flask.testing import FlaskClient

from offsite_planner import runner, store

FIXTURE_RESEARCH = Path(__file__).parent / "fixtures" / "research"
# The trip the tests plan (dates, rooms, budget, destinations), standing in for what a planner saves on the Settings
# page; a test of a brand-new planner saves blank settings over it.
FIXTURE_SETTINGS = json.loads((Path(__file__).parent / "fixtures" / "settings.json").read_text())
TODAY = date(2026, 12, 6)

# Hotels in the fixtures, by id, each standing for one way of being contacted.
EMAIL_HOTEL = "everline-resort-spa-destination-by-hyatt"  # email and form
FORM_ONLY_HOTEL = "hyatt-regency-lake-tahoe-resort-spa-and-casino"  # web form, no email
PHONE_ONLY_HOTEL = "hotel-paseo-autograph-collection"  # neither
# In trip order: the destinations as the settings list them (San Diego, Palm Springs, Lake Tahoe, ..., Utah).
ALL_HOTEL_IDS = [
    "hotel-del-coronado-curio-collection-by-hilton",
    "ace-hotel-swim-club-palm-springs",
    PHONE_ONLY_HOTEL,
    EMAIL_HOTEL,
    FORM_ONLY_HOTEL,
    "the-ritz-carlton-lake-tahoe",
    "the-cliff-lodge-spa-snowbird",
    "black-desert-resort",
]


class FixedDate(date):
    """``date`` with ``today()`` pinned, so a test can move the clock."""

    pinned = TODAY

    @classmethod
    def today(cls) -> "FixedDate":
        return cls.fromordinal(cls.pinned.toordinal())


class Isolated:
    def __init__(self, research_dir: Path, data_dir: Path) -> None:
        self.research_dir = research_dir
        self.data_dir = data_dir

    def set_today(self, day: date) -> None:
        FixedDate.pinned = day

    def saved_state(self) -> dict[str, Any]:
        return json.loads((self.data_dir / "tracker.json").read_text())


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Isolated:
    research_dir = tmp_path / "research"
    shutil.copytree(FIXTURE_RESEARCH, research_dir)
    data_dir = tmp_path / "offsite-planner-data"
    monkeypatch.setattr(store, "RESEARCH_DIR", research_dir)
    monkeypatch.setattr(store, "BLANK_SETTINGS", FIXTURE_SETTINGS)
    monkeypatch.setattr(runner, "DATA_DIR", data_dir)
    FixedDate.pinned = TODAY
    monkeypatch.setattr(runner, "date", FixedDate)
    return Isolated(research_dir, data_dir)


@pytest.fixture
def client() -> FlaskClient:
    return runner.app.test_client()


def blank_update(**changes: Any) -> dict[str, Any]:
    """A save body with nothing recorded yet, plus ``changes``."""
    empty = {"avail": "", "rooms": "", "rate": ""}
    return {"status": "not_sent", "q1": empty, "q2": empty, "fb": "", "meeting": "", "notes": "", "reply": "", **changes}


def trip_template() -> dict[str, str]:
    """The RFP email a planner with the test trip starts from."""
    return store.default_template(store.settings_of({}))


def hotel_from(client: FlaskClient, hid: str) -> dict[str, Any]:
    return next(h for h in client.get("/api/tracker").get_json()["hotels"] if h["id"] == hid)
