"""When the workspace is shared: who may call the app, that a visitor may only read, and the log of who changed what."""

import json
from typing import Any

import pytest
from app_schema.testing import assert_request_guard_refuses_unknown_provenance
from conftest import EMAIL_HOTEL, Isolated, blank_update
from flask.testing import FlaskClient

from offsite_planner import access_log
from offsite_planner.access_log import read_changes

PERSON = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": "u-42", "email": "pat@example.com"})}
VISITING_AGENT = {
    "X-Imbue-Identity": json.dumps({"owner": False, "agent_id": "ag-7", "agent_name": "Helper", "granter": "alex"})
}
OWNER_VIA_SHARE = {"X-Imbue-Identity": json.dumps({"owner": True, "user_id": "u-1", "email": "owner@example.com"})}
VISITORS = [pytest.param(PERSON, "user:u-42", id="person"), pytest.param(VISITING_AGENT, "agent:ag-7", id="agent")]


def test_the_guard_refuses_requests_of_unknown_provenance(client: FlaskClient) -> None:
    assert_request_guard_refuses_unknown_provenance(client, "GET", "/api/tracker")


def test_the_guard_is_ahead_of_the_overview_page(client: FlaskClient) -> None:
    assert_request_guard_refuses_unknown_provenance(client, "GET", "/overview")


def test_the_guard_is_ahead_of_saves_too(client: FlaskClient, isolated: Isolated) -> None:
    cross_site = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}
    response = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"), headers=cross_site)
    assert response.status_code == 403
    assert not isolated.data_dir.exists()


def test_an_identity_header_that_does_not_parse_is_refused(client: FlaskClient, isolated: Isolated) -> None:
    assert client.get("/api/tracker", headers={"X-Imbue-Identity": "{not json"}).status_code == 400
    response = client.put(
        f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"), headers={"X-Imbue-Identity": '{"owner": "yes"}'}
    )
    assert response.status_code == 400
    assert not isolated.data_dir.exists()


@pytest.mark.parametrize(("headers", "key"), VISITORS)
def test_a_visitor_can_read_everything_but_change_nothing(
    client: FlaskClient, isolated: Isolated, headers: dict[str, str], key: str
) -> None:
    data = client.get("/api/tracker", headers=headers).get_json()
    assert data["viewer_is_owner"] is False and data["hotels"]
    refused = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"), headers=headers)
    assert refused.status_code == 403
    assert "read-only" in refused.get_json()["detail"]
    assert client.put("/api/template", json={"subject": "s", "body": "b"}, headers=headers).status_code == 403
    # A refused save writes nothing: no tracking state and no access-log entry.
    assert not isolated.data_dir.exists()
    assert client.get("/overview", headers=headers).status_code == 200
    assert client.get("/summary", headers=headers).status_code == 200


@pytest.mark.parametrize(("headers", "key"), VISITORS)
def test_a_refused_visitor_save_leaves_the_owners_record_and_the_log_as_they_were(
    client: FlaskClient, isolated: Isolated, headers: dict[str, str], key: str
) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied", notes="Owner's note"))
    client.put("/api/template", json={"subject": "Owner subject", "body": "Owner body"})
    state_before = isolated.saved_state()
    log_before = read_changes(isolated.data_dir)
    assert client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="declined"), headers=headers).status_code == 403
    assert client.put("/api/template", json={"subject": "x", "body": "y"}, headers=headers).status_code == 403
    assert isolated.saved_state() == state_before
    assert read_changes(isolated.data_dir) == log_before
    assert all(c["participant"] != key for c in log_before)


def test_the_api_document_says_saves_are_the_owners_alone(client: FlaskClient) -> None:
    paths = client.get("/api/schema").get_json()["paths"]
    for path in ("/api/hotels/{hid}", "/api/template"):
        assert "Only the workspace owner may save" in paths[path]["put"]["description"]


def test_the_owner_is_logged_as_the_owner_with_or_without_a_header(client: FlaskClient, isolated: Isolated) -> None:
    assert client.get("/api/tracker", headers=OWNER_VIA_SHARE).get_json()["viewer_is_owner"] is True
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied"), headers=OWNER_VIA_SHARE)
    changes = read_changes(isolated.data_dir)
    assert [(c["participant"], c["owner"], c["name"]) for c in changes] == [
        ("owner", True, ""), ("user:u-1", True, "owner@example.com"),
    ]
    assert [e["by"] for e in isolated.saved_state()["hotels"][EMAIL_HOTEL]["history"]] == ["owner", "user:u-1"]


def test_reads_and_refused_changes_are_not_logged(client: FlaskClient, isolated: Isolated) -> None:
    client.get("/api/tracker")
    client.put("/api/hotels/no-such-hotel", json=blank_update(status="sent"))
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="nope"))
    client.post("/_csp-report", json={"csp-report": {"blocked-uri": "https://cdn.example/x.js"}})
    assert read_changes(isolated.data_dir) == []


def test_saved_markup_comes_back_as_text_for_the_page_to_escape(client: FlaskClient) -> None:
    attack = '<img src=x onerror="alert(1)">'
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(notes=attack, reply=attack)).get_json()
    assert saved["reply"] == attack
    script = client.get("/assets/tracker.js").get_data(as_text=True)
    for field in ("h.reply", "h.notes", "h.fb", "h.meeting", "x.text"):
        assert f"esc({field})" in script


@pytest.mark.parametrize(("headers", "key"), VISITORS)
def test_a_visitor_cannot_change_a_hotels_point_of_contact(
    client: FlaskClient, isolated: Isolated, headers: dict[str, str], key: str
) -> None:
    owners = {"name": "Ginger Hoolahan", "title": "", "email": "ginger@example.com", "phone": ""}
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=owners))
    theirs = {"name": "Someone Else", "title": "", "email": "else@example.com", "phone": ""}
    refused = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=theirs), headers=headers)
    assert refused.status_code == 403
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["contact"] == owners
    # The person is on the events team, so sees the contact; the visiting agent is not, so gets it blank.
    client.put("/api/events-team", json={"emails": ["pat@example.com"]})
    seen = next(h for h in client.get("/api/tracker", headers=headers).get_json()["hotels"] if h["id"] == EMAIL_HOTEL)
    blank = {"name": "", "title": "", "email": "", "phone": ""}
    assert seen["contact"] == (owners if key.startswith("user:") else blank)


@pytest.mark.frontend
def test_a_saved_contact_comes_back_as_text_and_the_page_escapes_every_part(client: FlaskClient) -> None:
    attack = '<img src=x onerror="alert(1)">'
    contact = {"name": attack, "title": attack, "email": attack, "phone": attack}
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=contact)).get_json()
    assert saved["contact"] == contact
    script = client.get("/assets/tracker.js").get_data(as_text=True)
    # The panel's card, the reply form's fields and the list's contact column.
    for field in ("c.name", "c.title", "e", "p", "dial(p)", "h.contact.name", "h.contact.email"):
        assert f"esc({field})" in script
    for part in ("name", "title", "email", "phone"):
        assert f"esc(h.contact?.{part})" in script


def test_the_access_log_stays_bounded(isolated: Isolated, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(access_log, "MAX_BYTES", 2000)
    monkeypatch.setattr(access_log, "KEEP_LINES", 5)
    for n in range(40):
        access_log.record_change(isolated.data_dir, {"participant": "owner", "n": n})
    entries = read_changes(isolated.data_dir)
    numbers = [e["n"] for e in entries]
    assert numbers == list(range(numbers[0], 40))
    assert 5 <= len(numbers) < 40
    assert access_log.log_path(isolated.data_dir).stat().st_size <= 2000


LEADER = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": "u-77", "email": "lead@example.com"})}
TEAMMATE = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": "u-42", "email": "Pat@Example.com"})}


def _record_a_private_reply(client: FlaskClient) -> None:
    contact = {"name": "Ginger Hoolahan", "title": "Director", "email": "ginger@example.com", "phone": "555"}
    quote = {"avail": "Yes", "rooms": "41", "rate": "299"}
    body = blank_update(status="replied", q1=quote, notes="Sign by Dec 18. Private note.", reply="Dear Alex",
                        fb="$15,000", meeting="Free", contact=contact)
    assert client.put(f"/api/hotels/{EMAIL_HOTEL}", json=body).status_code == 200
    client.put("/api/template", json={"subject": "Our RFP", "body": "Private template"})


def test_someone_not_on_the_events_team_gets_the_overview_and_summary_without_private_details(
    client: FlaskClient,
) -> None:
    _record_a_private_reply(client)
    tracker_page = client.get("/", headers=LEADER)
    assert tracker_page.status_code == 302 and tracker_page.headers["Location"].endswith("/summary")
    for page in ("/overview", "/summary"):
        html = client.get(page, headers=LEADER).get_data(as_text=True)
        assert 'href="/"' not in html and "tracker-link" not in html
    data = client.get("/api/tracker", headers=LEADER).get_json()
    assert data["viewer_sees_tracker"] is False and data["events_team"] == []
    assert data["template"] == {"subject": "", "body": ""}
    hotel = next(h for h in data["hotels"] if h["id"] == EMAIL_HOTEL)
    assert (hotel["notes"], hotel["reply"], hotel["fb"], hotel["meeting"], hotel["history"]) == ("", "", "", "", [])
    assert hotel["contact"] == {"name": "", "title": "", "email": "", "phone": ""}
    # What the overview and summary show stays: the status, the quote and the decide-by date.
    assert hotel["status"] == "replied" and hotel["q1"]["rate"] == "299" and hotel["decide_by"] == "2026-12-18"


def test_the_events_team_sees_the_tracker_read_only_and_matches_emails_whatever_their_case(
    client: FlaskClient,
) -> None:
    _record_a_private_reply(client)
    assert client.get("/", headers=TEAMMATE).status_code == 302
    saved = client.put("/api/events-team", json={"emails": [" pat@example.com", "PAT@example.com", ""]})
    assert saved.get_json() == {"emails": ["pat@example.com"]}
    assert client.get("/", headers=TEAMMATE).status_code == 200
    assert "tracker-link" in client.get("/summary", headers=TEAMMATE).get_data(as_text=True)
    data = client.get("/api/tracker", headers=TEAMMATE).get_json()
    hotel = next(h for h in data["hotels"] if h["id"] == EMAIL_HOTEL)
    assert data["viewer_sees_tracker"] is True and data["viewer_is_owner"] is False
    assert hotel["contact"]["name"] == "Ginger Hoolahan" and data["template"]["body"] == "Private template"
    # The team list itself is the owner's to see and change.
    assert data["events_team"] == []
    assert client.get("/api/tracker").get_json()["events_team"] == ["pat@example.com"]
    assert client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(), headers=TEAMMATE).status_code == 403


@pytest.mark.parametrize("headers", [TEAMMATE, LEADER, VISITING_AGENT], ids=["teammate", "leader", "agent"])
def test_only_the_owner_can_change_the_events_team(client: FlaskClient, isolated: Isolated, headers: dict[str, str]) -> None:
    refused = client.put("/api/events-team", json={"emails": ["lead@example.com"]}, headers=headers)
    assert refused.status_code == 403
    assert not isolated.data_dir.exists()


def test_the_events_team_refuses_something_that_is_not_an_email(client: FlaskClient, isolated: Isolated) -> None:
    refused = client.put("/api/events-team", json={"emails": ["pat@example.com", "pat"]})
    assert refused.status_code == 400 and "pat" in refused.get_json()["detail"]
    assert not isolated.data_dir.exists()



def test_the_owner_archives_and_restores_a_destination_and_everyone_is_told_which_are_archived(
    client: FlaskClient, isolated: Isolated
) -> None:
    saved = client.put("/api/archived-regions", json={"regions": ["Utah", " Utah", ""]})
    assert saved.status_code == 200 and saved.get_json() == {"regions": ["Utah"]}
    assert isolated.saved_state()["archived_regions"] == ["Utah"]
    # The overview and summary leave archived destinations out, so every viewer is told which they are.
    for headers in ({}, TEAMMATE, LEADER):
        assert client.get("/api/tracker", headers=headers).get_json()["archived_regions"] == ["Utah"]
    assert client.put("/api/archived-regions", json={"regions": []}).get_json() == {"regions": []}
    assert isolated.saved_state()["archived_regions"] == []


def test_archiving_a_destination_the_research_does_not_have_is_refused(client: FlaskClient, isolated: Isolated) -> None:
    refused = client.put("/api/archived-regions", json={"regions": ["Utah", "Atlantis"]})
    assert refused.status_code == 400 and "Atlantis" in refused.get_json()["detail"]
    assert not isolated.data_dir.exists()


@pytest.mark.parametrize("headers", [TEAMMATE, LEADER, VISITING_AGENT], ids=["teammate", "leader", "agent"])
def test_only_the_owner_can_archive_a_destination(client: FlaskClient, isolated: Isolated, headers: dict[str, str]) -> None:
    refused = client.put("/api/archived-regions", json={"regions": ["Utah"]}, headers=headers)
    assert refused.status_code == 403
    assert not isolated.data_dir.exists()


BLANK_TRIP = {
    "organization": "", "event_title": "", "option1": {"start": "", "end": ""}, "option2": {"start": "", "end": ""},
    "rooms": 0, "replies_due": "", "target_rate": {"low": 0, "high": 0}, "home_airport": "", "max_travel_hours": 0,
    "organizer_name": "", "destinations": [],
}


def test_the_owner_saves_the_trip_settings_and_the_email_and_deadlines_follow_them(client: FlaskClient, isolated: Isolated) -> None:
    trip = {
        **BLANK_TRIP, "organization": "Acme", "event_title": "Retreat", "option1": {"start": "2027-05-14", "end": "2027-05-16"},
        "rooms": 20, "replies_due": "2027-03-01", "organizer_name": "Sam Lee",
        "destinations": [{"name": "Tahoe", "match": "Lake Tahoe", "fit": "good", "fit_label": "Fits", "verdict": "", "watch": "",
                          "feel": "", "weather": "", "weekend": [{"day": "Fri", "text": "Arrive"}]}],
    }
    saved = client.put("/api/settings", json=trip)
    assert saved.status_code == 200 and saved.get_json()["rooms"] == 20
    assert isolated.saved_state()["settings"]["organization"] == "Acme"
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied", notes="Hold the rate by Apr 2"))
    data = client.get("/api/tracker").get_json()
    assert data["settings"]["destinations"][0]["name"] == "Tahoe"
    # The research's Lake Tahoe region now shows under the destination's own name.
    assert {h["research"]["region"] for h in data["hotels"]} >= {"Tahoe"}
    assert "Lake Tahoe" not in data["regions"] and "Tahoe" in data["regions"]
    # A deadline with no year falls before the trip's first day.
    assert next(h for h in data["hotels"] if h["id"] == EMAIL_HOTEL)["decide_by"] == "2027-04-02"
    # With no saved email, the starting one is written from the settings.
    assert data["template"]["subject"] == "Group inquiry: Acme Retreat (20 rooms)"
    assert "Friday, May 14, 2027 to Sunday, May 16, 2027 (2 nights)" in data["template"]["body"]
    assert data["template"]["body"].endswith("Sam Lee")


def test_a_new_planner_starts_blank_with_no_trip_in_the_email(client: FlaskClient, isolated: Isolated) -> None:
    assert client.put("/api/settings", json=BLANK_TRIP).status_code == 200
    data = client.get("/api/tracker").get_json()
    assert data["settings"] == BLANK_TRIP
    assert data["template"]["subject"] == "Group inquiry: [event name] ([number of] rooms)"
    for leftover in ("Example Co", "41", "Alex", "2027"):
        assert leftover not in data["template"]["subject"] + data["template"]["body"]


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"option1": {"start": "2027-05-14", "end": ""}}, "needs both"),
        ({"option2": {"start": "2027-05-16", "end": "2027-05-14"}}, "ends on or before"),
        ({"destinations": [{**{k: "" for k in ("name", "match", "fit_label", "verdict", "watch", "feel", "weather")}, "fit": "", "weekend": []}]}, "needs a name"),
    ],
    ids=["half-a-date-option", "ends-before-it-starts", "unnamed-destination"],
)
def test_settings_that_do_not_make_sense_are_refused(
    client: FlaskClient, isolated: Isolated, change: dict[str, Any], complaint: str
) -> None:
    refused = client.put("/api/settings", json={**BLANK_TRIP, **change})
    assert refused.status_code == 400 and complaint in refused.get_json()["detail"]
    assert not isolated.data_dir.exists()


@pytest.mark.parametrize("headers", [TEAMMATE, LEADER, VISITING_AGENT], ids=["teammate", "leader", "agent"])
def test_only_the_owner_sees_or_changes_the_settings(client: FlaskClient, isolated: Isolated, headers: dict[str, str]) -> None:
    assert client.put("/api/settings", json=BLANK_TRIP, headers=headers).status_code == 403
    page = client.get("/settings", headers=headers)
    assert page.status_code == 302 and page.headers["Location"] == "/"
    assert not isolated.data_dir.exists()
    assert client.get("/settings").status_code == 200
