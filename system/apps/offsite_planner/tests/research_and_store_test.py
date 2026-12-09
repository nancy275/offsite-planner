"""Reading the research files (one bad record never hides the rest) and the saved tracker file's bounds."""

import json
from datetime import date

from conftest import ALL_HOTEL_IDS, EMAIL_HOTEL, Isolated, blank_update, trip_template
from flask.testing import FlaskClient

from offsite_planner import store


def test_hotel_ids_come_from_names() -> None:
    assert store.hotel_id("L'Auberge de Sedona") == "l-auberge-de-sedona"
    assert store.hotel_id("  The Ritz-Carlton, Lake Tahoe ") == "the-ritz-carlton-lake-tahoe"


def test_long_research_region_names_group_under_short_ones() -> None:
    destinations = store.settings_of({})["destinations"]
    assert store.short_region("Lake Tahoe (North/South Shore, Truckee)", destinations) == "Lake Tahoe"
    assert store.short_region("Palm Springs area (Palm Springs, Rancho Mirage)", destinations) == "Palm Springs"
    assert store.short_region("Scottsdale / Phoenix", destinations) == "Scottsdale / Phoenix"
    assert store.short_region("Montana / Wyoming (Paradise Valley near Bozeman, Jackson Hole)", destinations) == "Montana / Wyoming"
    # A region no destination claims keeps the research's own name.
    assert store.short_region("Napa Valley", destinations) == "Napa Valley"
    assert store.short_region("Lake Tahoe (North Shore)", []) == "Lake Tahoe (North Shore)"


def test_a_research_file_that_does_not_parse_is_named_and_the_rest_still_load(
    client: FlaskClient, isolated: Isolated
) -> None:
    (isolated.research_dir / "broken.json").write_text('{"regions": [')
    data = client.get("/api/tracker").get_json()
    assert [h["id"] for h in data["hotels"]] == ALL_HOTEL_IDS
    assert len(data["research_problems"]) == 1
    assert data["research_problems"][0].startswith("broken.json could not be read, so its hotels are missing")


def test_a_hotel_with_no_name_or_a_duplicate_is_left_out_and_named(client: FlaskClient, isolated: Isolated) -> None:
    extra = {
        "regions": [
            {"region": "Sedona", "hotels": [
                {"area": "Sedona"},
                {"name": "Everline Resort & Spa (Destination by Hyatt)", "area": "copy"},
                {"name": "Enchantment Resort", "area": "Boynton Canyon"},
            ]},
            {"hotels": []},
        ]
    }
    (isolated.research_dir / "zz_extra.json").write_text(json.dumps(extra))
    data = client.get("/api/tracker").get_json()
    ids = [h["id"] for h in data["hotels"]]
    assert ids == [*ALL_HOTEL_IDS, "enchantment-resort"]
    assert next(h for h in data["hotels"] if h["id"] == EMAIL_HOTEL)["research"]["research_file"] == "tahoe_utah.json"
    assert data["research_problems"] == [
        "zz_extra.json has a hotel in Sedona with no name, so it is left out.",
        "Everline Resort & Spa (Destination by Hyatt) appears twice; the copy in zz_extra.json is left out.",
        "zz_extra.json has a region with no name, so it is left out.",
    ]


def test_no_research_files_is_an_empty_list_and_not_a_problem(client: FlaskClient, isolated: Isolated) -> None:
    for path in isolated.research_dir.iterdir():
        path.unlink()
    data = client.get("/api/tracker").get_json()
    assert data["hotels"] == []
    assert data["research_problems"] == []


def test_a_hotels_history_keeps_only_its_newest_entries(isolated: Isolated) -> None:
    for n in range(store.MAX_HISTORY_ENTRIES + 15):
        store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {"notes": f"note {n}"}, date(2026, 12, 6), by="owner")
    history = store.load_state(isolated.data_dir)["hotels"][EMAIL_HOTEL]["history"]
    assert len(history) == store.MAX_HISTORY_ENTRIES
    assert history[-1]["text"] == "Reply details updated"
    # The newest note is kept; the save it came from is the last entry.
    assert store.load_state(isolated.data_dir)["hotels"][EMAIL_HOTEL]["notes"] == f"note {store.MAX_HISTORY_ENTRIES + 14}"


def test_history_written_before_attribution_reads_as_the_owners(client: FlaskClient, isolated: Isolated) -> None:
    isolated.data_dir.mkdir(parents=True)
    old = {**store.TRACKING_DEFAULTS, "status": "sent", "sent_on": "2026-12-05",
           "history": [{"date": "2026-12-05", "text": "Marked sent"}]}
    (isolated.data_dir / "tracker.json").write_text(json.dumps({"hotels": {EMAIL_HOTEL: old}}))
    hotel = next(h for h in client.get("/api/tracker").get_json()["hotels"] if h["id"] == EMAIL_HOTEL)
    assert hotel["history"] == [{"date": "2026-12-05", "text": "Marked sent", "by": "owner"}]
    assert client.get("/api/tracker").get_json()["template"] == trip_template()


def test_the_saved_file_is_replaced_whole_never_left_half_written(client: FlaskClient, isolated: Isolated) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    assert not (isolated.data_dir / "tracker.tmp").exists()
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["status"] == "sent"


def test_a_decide_by_date_is_read_from_notes_and_placed_before_the_trip() -> None:
    trip = "2027-02-26"
    assert store.decide_by("Valid only with a signed agreement by Dec 18, 2026.", trip) == "2026-12-18"
    # With no year, a deadline is the last such day on or before the trip's first date.
    assert store.decide_by("Group rate holds if we sign before December 21.", trip) == "2026-12-21"
    assert store.decide_by("Proposal expires; decide by Jan 15.", trip) == "2027-01-15"
    assert store.decide_by("Hold the block by Feb. 1", trip) == "2027-02-01"
    assert store.decide_by("Decide by Mar 3.", trip) == "2026-03-03"
    assert store.decide_by("Please confirm by May 14th, 2027", "") == "2027-05-14"
    # No date, or a day that doesn't exist: no deadline rather than a wrong one.
    assert store.decide_by("No deadline in this one.", trip) is None
    assert store.decide_by("Sign by Feb 30.", trip) is None
