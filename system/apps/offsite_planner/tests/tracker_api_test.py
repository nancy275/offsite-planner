"""The tracker's API: the hotel list read from the research files, saving a hotel's status and reply, the follow-up
rule, and the email template."""

import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from conftest import (
    ALL_HOTEL_IDS,
    EMAIL_HOTEL,
    FORM_ONLY_HOTEL,
    TODAY,
    Isolated,
    blank_update,
    hotel_from,
    trip_template,
)
from flask.testing import FlaskClient

from offsite_planner import store

QUOTE = {"avail": "Yes", "rooms": "41", "rate": "389"}


def test_the_list_holds_every_researched_hotel_grouped_by_region_in_trip_order(client: FlaskClient) -> None:
    data = client.get("/api/tracker").get_json()
    assert [h["id"] for h in data["hotels"]] == ALL_HOTEL_IDS
    assert [h["research"]["region"] for h in data["hotels"]] == [
        "San Diego", "Palm Springs", "Palm Springs", "Lake Tahoe", "Lake Tahoe", "Lake Tahoe", "Utah", "Utah",
    ]
    assert sorted(data["regions"]) == ["Lake Tahoe", "Palm Springs", "San Diego", "Utah"]
    assert data["regions"]["Lake Tahoe"]["flights"]["airports"][0]["code"] == "RNO"
    assert "hotels" not in data["regions"]["Lake Tahoe"]
    assert data["today"] == TODAY.isoformat()
    assert data["research_problems"] == []
    assert data["viewer_is_owner"] is True


def test_each_hotel_carries_its_research_record_as_the_file_holds_it(client: FlaskClient, isolated: Isolated) -> None:
    hotel = hotel_from(client, EMAIL_HOTEL)
    raw = json.loads((isolated.research_dir / "tahoe_utah.json").read_text())["regions"][0]["hotels"][0]
    assert hotel["research"] == {**raw, "id": EMAIL_HOTEL, "region": "Lake Tahoe", "research_file": "tahoe_utah.json"}
    assert hotel["research"]["group_sales"]["email"] == "ers-sales@everlineresort.com"
    assert hotel["research"]["sources"]


def test_an_untouched_hotel_has_nothing_recorded(client: FlaskClient, isolated: Isolated) -> None:
    hotel = hotel_from(client, FORM_ONLY_HOTEL)
    empty = {"avail": "", "rooms": "", "rate": ""}
    assert {k: hotel[k] for k in ("status", "display_status", "sent_on", "q1", "q2", "fb", "notes", "reply", "history")} == {
        "status": "not_sent", "display_status": "not_sent", "sent_on": None, "q1": empty, "q2": empty,
        "fb": "", "notes": "", "reply": "", "history": [],
    }
    assert not isolated.data_dir.exists()


def test_marking_sent_stamps_the_day_and_records_it(client: FlaskClient, isolated: Isolated) -> None:
    response = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    assert response.status_code == 200
    saved = response.get_json()
    assert saved["status"] == "sent"
    assert saved["display_status"] == "sent"
    assert saved["sent_on"] == TODAY.isoformat()
    assert saved["history"] == [{"date": TODAY.isoformat(), "text": "Marked sent", "by": "owner"}]
    assert hotel_from(client, EMAIL_HOTEL) == saved
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["sent_on"] == TODAY.isoformat()


def test_a_sent_rfp_unanswered_for_three_days_shows_follow_up_due(client: FlaskClient, isolated: Isolated) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    isolated.set_today(TODAY + timedelta(days=2))
    assert hotel_from(client, EMAIL_HOTEL)["display_status"] == "sent"
    isolated.set_today(TODAY + timedelta(days=3))
    hotel = hotel_from(client, EMAIL_HOTEL)
    assert (hotel["status"], hotel["display_status"]) == ("sent", "follow_up")
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied"))
    assert hotel_from(client, EMAIL_HOTEL)["display_status"] == "replied"


def test_logging_a_reply_keeps_the_quotes_and_the_pasted_email(client: FlaskClient, isolated: Isolated) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    isolated.set_today(TODAY + timedelta(days=1))
    reply = "Thanks for reaching out!\n\nWe can hold 41 rooms on Feb 26-28 at $389."
    body = blank_update(
        status="replied", q1=QUOTE, q2={"avail": "No", "rooms": "", "rate": ""}, fb="$15,000", meeting="$2,500/day",
        notes="Call Rachel back", reply=reply,
    )
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=body).get_json()
    assert (saved["q1"], saved["q2"]["avail"], saved["fb"], saved["meeting"], saved["reply"]) == (
        QUOTE, "No", "$15,000", "$2,500/day", reply,
    )
    assert saved["sent_on"] == TODAY.isoformat()
    day2 = (TODAY + timedelta(days=1)).isoformat()
    assert [(e["date"], e["text"]) for e in saved["history"]] == [
        (TODAY.isoformat(), "Marked sent"), (day2, "Marked replied"), (day2, "Reply details updated"),
    ]


def test_a_save_that_changes_nothing_adds_no_history(client: FlaskClient) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent", notes="hi"))
    again = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent", notes="hi")).get_json()
    assert [e["text"] for e in again["history"]] == ["Marked sent", "Reply details updated"]


def test_going_back_to_not_sent_clears_the_sent_day(client: FlaskClient) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="not_sent")).get_json()
    assert saved["sent_on"] is None
    assert saved["display_status"] == "not_sent"
    assert [e["text"] for e in saved["history"]] == ["Marked sent", "Marked not sent"]


def test_moving_from_replied_back_to_sent_keeps_the_first_sent_day(client: FlaskClient, isolated: Isolated) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    isolated.set_today(TODAY + timedelta(days=5))
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied"))
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent")).get_json()
    assert saved["sent_on"] == TODAY.isoformat()
    assert saved["display_status"] == "follow_up"


def test_marking_declined_or_not_contacting_is_recorded_without_a_sent_day(client: FlaskClient) -> None:
    declined = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="declined")).get_json()
    skipped = client.put(f"/api/hotels/{FORM_ONLY_HOTEL}", json=blank_update(status="skip")).get_json()
    assert (declined["sent_on"], declined["history"][-1]["text"]) == (None, "Marked declined")
    assert (skipped["display_status"], skipped["history"][-1]["text"]) == ("skip", "Marked not contacting")


def test_saves_to_one_hotel_leave_the_others_alone(client: FlaskClient) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent"))
    others = [h for h in client.get("/api/tracker").get_json()["hotels"] if h["id"] != EMAIL_HOTEL]
    assert {h["status"] for h in others} == {"not_sent"}


def test_an_unknown_hotel_answers_404_and_saves_nothing(client: FlaskClient, isolated: Isolated) -> None:
    response = client.put("/api/hotels/no-such-hotel", json=blank_update(status="sent"))
    assert response.status_code == 404
    assert "no-such-hotel" in response.get_json()["detail"]
    assert not (isolated.data_dir / "tracker.json").exists()


def test_an_invalid_status_answers_400_and_saves_nothing(client: FlaskClient, isolated: Isolated) -> None:
    response = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="follow_up"))
    assert response.status_code == 400
    assert client.put(f"/api/hotels/{EMAIL_HOTEL}", json={"status": "sent"}).status_code == 400
    assert not (isolated.data_dir / "tracker.json").exists()
    assert hotel_from(client, EMAIL_HOTEL)["status"] == "not_sent"


def test_saves_never_write_the_research_files(client: FlaskClient, isolated: Isolated) -> None:
    before = {p.name: p.read_bytes() for p in isolated.research_dir.iterdir()}
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="replied", q1=QUOTE, reply="ok"))
    client.put("/api/template", json={"subject": "s", "body": "b"})
    assert {p.name: p.read_bytes() for p in isolated.research_dir.iterdir()} == before
    assert sorted(p.name for p in isolated.data_dir.iterdir()) == ["access-log.jsonl", "tracker.json"]


def test_the_template_starts_as_the_rfp_and_saves(client: FlaskClient, isolated: Isolated) -> None:
    template = client.get("/api/tracker").get_json()["template"]
    assert template == trip_template()
    assert "[hotel]" in template["body"]
    assert "41" in template["subject"]
    new = {"subject": "Group inquiry for [hotel]", "body": "Hello [hotel],\n\nWe are 41 rooms."}
    response = client.put("/api/template", json=new)
    assert response.status_code == 200
    assert response.get_json() == new
    assert client.get("/api/tracker").get_json()["template"] == new
    assert isolated.saved_state()["template"] == new


def test_a_template_save_without_a_body_answers_400(client: FlaskClient) -> None:
    assert client.put("/api/template", json={"subject": "only"}).status_code == 400
    assert client.get("/api/tracker").get_json()["template"] == trip_template()


def test_the_data_and_research_dirs_honour_their_overrides(tmp_path: Path) -> None:
    script = "from offsite_planner import runner, store; print(runner.DATA_DIR); print(store.RESEARCH_DIR)"
    env = {**os.environ, "OFFSITE_PLANNER_DATA_DIR": str(tmp_path / "d"), "OFFSITE_PLANNER_RESEARCH_DIR": str(tmp_path / "r")}
    out = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True).stdout
    assert out.split() == [str(tmp_path / "d"), str(tmp_path / "r")]


def test_the_page_and_its_assets_are_served(client: FlaskClient) -> None:
    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    assert 'src="/assets/tracker.js"' in html
    assert "connectToShell" in html and "<!--SHELL-->" not in html
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    for name, mimetype in (("style.css", "text/css"), ("tracker.js", "text/javascript"), ("poppins.woff2", "font/woff2")):
        asset = client.get(f"/assets/{name}")
        assert (asset.status_code, asset.mimetype) == (200, mimetype)
    assert client.get("/assets/tracker.html").status_code == 404
    assert client.get("/assets/..%2Frunner.py").status_code == 404
    assert client.get("/_static/not-a-module.js").status_code == 404
    assert client.get("/health").get_json() == {"status": "ok"}


def test_the_page_never_sends_email_itself(client: FlaskClient) -> None:
    """The user's rule: nothing automated from their email. The page only prefills drafts in their own mail client,
    and the only requests it makes are to this app's own API."""
    script = client.get("/assets/tracker.js").get_data(as_text=True)
    assert "https://mail.google.com/mail/?" in script and 'view: "cm"' in script
    assert "mailto:" in script
    assert script.count("fetch(") == 1
    assert sorted(re.findall(r'\bapi\("(\w+)", ("[^"]+"|`[^`]+`)', script)) == [
        ("GET", '"/api/tracker"'), ("PUT", '"/api/archived-regions"'), ("PUT", '"/api/events-team"'), ("PUT", '"/api/template"'),
        ("PUT", "`/api/hotels/${encodeURIComponent(h.id)}`"),
    ]
    server = "".join(p.read_text() for p in Path(store.__file__).parent.glob("*.py"))
    for marker in ("smtplib", "googleapis", "imaplib", "gmail.users"):
        assert marker not in server


def test_a_sent_hotel_with_no_sent_day_never_shows_follow_up() -> None:
    tracking = {**store.TRACKING_DEFAULTS, "status": "sent", "sent_on": None}
    assert store.display_status(tracking, date(2027, 1, 1)) == "sent"


def test_the_overview_page_is_served_with_the_shell_script_and_photo_policy(client: FlaskClient) -> None:
    page = client.get("/overview")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    assert 'src="/assets/overview.js"' in html and 'href="/assets/overview.css"' in html
    assert "connectToShell" in html and "<!--SHELL-->" not in html
    policy = page.headers["Content-Security-Policy"]
    assert "img-src 'self' data: blob: https:;" in policy
    assert "script-src 'self' 'report-sample'" in policy and "https:" not in policy.split("script-src")[1].split(";")[0]
    for name in ("overview.js", "overview.css"):
        assert client.get(f"/assets/{name}").status_code == 200
    assert 'href="/overview"' in client.get("/").get_data(as_text=True)


def test_the_summary_page_is_served_with_its_scripts_and_linked_from_the_other_pages(client: FlaskClient) -> None:
    page = client.get("/summary")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "connectToShell" in html and "<!--SHELL-->" not in html
    # The trip's settings helpers are shared by every page, so each loads them before its own script.
    assert html.index('src="/assets/trip.js"') < html.index('src="/assets/summary.js"')
    overview = client.get("/overview").get_data(as_text=True)
    assert overview.index('src="/assets/trip.js"') < overview.index('src="/assets/overview.js"')
    for name in ("summary.js", "summary.css", "trip.js"):
        assert client.get(f"/assets/{name}").status_code == 200
    for path in ("/", "/overview"):
        assert 'href="/summary"' in client.get(path).get_data(as_text=True)


def test_both_pages_use_the_one_sunseeker_look(client: FlaskClient) -> None:
    for path in ("/", "/overview", "/summary"):
        html = client.get(path).get_data(as_text=True)
        assert '<html lang="en" class="look-sunseeker">' in html and 'href="/assets/sunseeker.css"' in html
        assert "look-switch" not in html and "look.js" not in html
    for name, mimetype in (("sunseeker.css", "text/css"), ("lora.woff2", "font/woff2"), ("lora-italic.woff2", "font/woff2"),
                           ("poppins.woff2", "font/woff2"), ("poppins-medium.woff2", "font/woff2")):
        asset = client.get(f"/assets/{name}")
        assert (asset.status_code, asset.mimetype) == (200, mimetype)
    for gone in ("look.js", "pt-mono.woff2", "instrument-serif.woff2"):
        assert client.get(f"/assets/{gone}").status_code == 404


# --- A hotel's point of contact ---

GINGER = {"name": "Ginger Hoolahan", "title": "Director of Sales", "email": "ginger@example.com", "phone": "(928) 340-5342"}
NO_CONTACT = {"name": "", "title": "", "email": "", "phone": ""}


def test_an_untouched_hotel_has_no_named_contact(client: FlaskClient) -> None:
    assert hotel_from(client, EMAIL_HOTEL)["contact"] == NO_CONTACT


def test_saving_a_point_of_contact_keeps_it_and_records_it(client: FlaskClient, isolated: Isolated) -> None:
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=GINGER)).get_json()
    assert saved["contact"] == GINGER
    assert [e["text"] for e in saved["history"]] == ["Reply details updated"]
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["contact"] == GINGER
    assert hotel_from(client, EMAIL_HOTEL)["contact"] == GINGER
    # Saving the same contact again changes nothing, so it adds no history.
    again = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=GINGER)).get_json()
    assert [e["text"] for e in again["history"]] == ["Reply details updated"]


def test_a_contact_with_only_some_details_fills_the_rest_in_blank(client: FlaskClient) -> None:
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact={"name": "Ginger"})).get_json()
    assert saved["contact"] == {**NO_CONTACT, "name": "Ginger"}


def test_a_save_that_leaves_the_contact_out_keeps_the_one_on_record(client: FlaskClient, isolated: Isolated) -> None:
    """A page loaded before contacts existed sends none; its save must not erase what the owner recorded since."""
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=GINGER))
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(status="sent")).get_json()
    assert saved["contact"] == GINGER
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["contact"] == GINGER
    assert [e["text"] for e in saved["history"]] == ["Reply details updated", "Marked sent"]


def test_clearing_the_contact_is_saved_and_recorded(client: FlaskClient) -> None:
    client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=GINGER))
    cleared = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact=NO_CONTACT)).get_json()
    assert cleared["contact"] == NO_CONTACT
    assert [e["text"] for e in cleared["history"]] == ["Reply details updated", "Reply details updated"]


def test_a_hotel_saved_before_contacts_existed_reads_and_saves_cleanly(client: FlaskClient, isolated: Isolated) -> None:
    old_record = {
        **blank_update(status="replied", notes="Old note"),
        "sent_on": TODAY.isoformat(),
        "history": [{"date": TODAY.isoformat(), "text": "Marked replied", "by": "owner"}],
    }
    isolated.data_dir.mkdir(parents=True)
    state = {"template": trip_template(), "hotels": {EMAIL_HOTEL: old_record}}
    (isolated.data_dir / "tracker.json").write_text(json.dumps(state))
    assert hotel_from(client, EMAIL_HOTEL)["contact"] == NO_CONTACT
    # The page now sends an empty contact with every save; matching the empty default, that is no change.
    body = blank_update(status="replied", notes="Old note", contact=NO_CONTACT)
    saved = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=body).get_json()
    assert [e["text"] for e in saved["history"]] == ["Marked replied"]


def test_a_contact_that_is_not_an_object_answers_400_and_saves_nothing(client: FlaskClient, isolated: Isolated) -> None:
    response = client.put(f"/api/hotels/{EMAIL_HOTEL}", json=blank_update(contact="Ginger Hoolahan"))
    assert response.status_code == 400
    assert not isolated.data_dir.exists()
