"""The page in a real browser (Fortress, the workspace's own), against the app served in-process on a free port over
the test's scratch research and data."""

import json
import re
import threading
import urllib.parse
from collections.abc import Callable, Generator, Iterator
from datetime import timedelta
from typing import Any

import pytest
from conftest import EMAIL_HOTEL, FORM_ONLY_HOTEL, PHONE_ONLY_HOTEL, TODAY, Isolated, trip_template
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from werkzeug.serving import make_server

from offsite_planner import runner, store

FORTRESS = "/opt/fortress/tilion-fortress/tilion"
PHONE = {"viewport": {"width": 393, "height": 852}, "has_touch": True, "is_mobile": True}
PHONE_SIDEWAYS = {"viewport": {"width": 852, "height": 393}, "has_touch": True, "is_mobile": True}
DESKTOP = {"viewport": {"width": 1280, "height": 800}}
# PERSON is on the events team (the fixture below), so sees the tracker read-only; LEADER is not.
PERSON = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": "u-42", "email": "pat@example.com"})}
LEADER = {"X-Imbue-Identity": json.dumps({"owner": False, "user_id": "u-77", "email": "lead@example.com"})}

pytestmark = pytest.mark.browser


@pytest.fixture(autouse=True)
def person_is_on_the_events_team(isolated: Isolated) -> None:
    store.update_events_team(isolated.data_dir, ["pat@example.com"])


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch(executable_path=FORTRESS)
        yield launched
        launched.close()


@pytest.fixture
def contexts(browser: Browser) -> Iterator[list[BrowserContext]]:
    opened: list[BrowserContext] = []
    yield opened
    for context in opened:
        context.close()


@pytest.fixture
def base_url() -> Generator[str]:
    server = make_server("127.0.0.1", 0, runner.app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


@pytest.fixture
def open_page(browser: Browser, base_url: str, contexts: list[BrowserContext]) -> Callable[..., Page]:
    """Open the app in a fresh browser context (closed after the test) and wait for the hotel list."""

    def opener(context: dict[str, Any], headers: dict[str, str] | None = None) -> Page:
        opened = browser.new_context(**context, extra_http_headers=headers or {})
        contexts.append(opened)
        page = opened.new_page()
        page.goto(base_url + "/")
        expect(page.locator("tr.hotel").first).to_be_visible()
        return page

    return opener


def row(page: Page, hid: str) -> Any:
    return page.locator(f"#hotel-{hid}")


def test_the_list_shows_every_hotel_by_region_with_its_flags(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    expect(page.locator("tr.hotel")).to_have_count(8)
    expect(page.locator("tr.region-head td")).to_have_count(4)
    # In trip order (the settings' destinations), each with its flights from the home airport.
    expect(page.locator("tr.region-head").first).to_contain_text("San Diego")
    expect(page.locator("#region-lake-tahoe")).to_contain_text("Fly SFO to RNO")
    expect(row(page, EMAIL_HOTEL)).to_contain_text("Top pick")
    expect(row(page, EMAIL_HOTEL)).to_contain_text("[Needs discount]")
    expect(row(page, "the-ritz-carlton-lake-tahoe")).to_contain_text("[Over budget]")
    expect(row(page, "black-desert-resort")).to_contain_text("[Over 4 hrs]")
    expect(row(page, FORM_ONLY_HOTEL).locator(".contact")).to_have_text("Web form only")
    expect(row(page, PHONE_ONLY_HOTEL).locator(".contact")).to_have_text("Phone only")
    expect(page.locator("#counts")).to_contain_text("Hotels 8")
    expect(page.locator("#research-problems")).to_be_hidden()
    page.locator(".chip", has_text="Utah").click()
    expect(page.locator("tr.hotel")).to_have_count(2)


def test_an_email_hotel_opens_a_prefilled_draft_and_marking_it_sent_is_saved(
    open_page: Callable[..., Page], isolated: Isolated
) -> None:
    page = open_page(DESKTOP)
    row(page, EMAIL_HOTEL).click()
    panel = page.locator("#panel")
    expect(panel.locator("h2")).to_have_text("Everline Resort & Spa (Destination by Hyatt)")
    expect(panel.locator(".email-preview")).to_contain_text("Hello Everline Resort & Spa Group Sales team")
    gmail = panel.locator("a", has_text="Open in Gmail").get_attribute("href") or ""
    query = urllib.parse.parse_qs(urllib.parse.urlparse(gmail).query)
    assert gmail.startswith("https://mail.google.com/mail/?")
    assert query["to"] == ["ers-sales@everlineresort.com"]
    assert query["su"] == [trip_template()["subject"]]
    assert query["body"][0].startswith("Hello Everline Resort & Spa Group Sales team,")
    mailto = panel.locator("a", has_text="Open in my mail app").get_attribute("href") or ""
    assert mailto.startswith("mailto:ers-sales@everlineresort.com?subject=")
    expect(panel.locator("details.raw pre")).to_contain_text('"rooms_total": 405', use_inner_text=False)

    panel.locator("[data-act=mark-sent]").click()
    expect(row(page, EMAIL_HOTEL).locator(".pill")).to_have_text("Sent")
    expect(row(page, EMAIL_HOTEL)).to_contain_text("Sent Dec 6")
    expect(panel.locator(".history")).to_contain_text("Marked sent")
    expect(panel.locator("[data-act=mark-sent]")).to_have_count(0)
    assert isolated.saved_state()["hotels"][EMAIL_HOTEL]["status"] == "sent"


def test_logging_a_reply_shows_the_quotes_in_the_list_and_survives_a_reload(
    open_page: Callable[..., Page], isolated: Isolated
) -> None:
    page = open_page(DESKTOP)
    row(page, EMAIL_HOTEL).click()
    panel = page.locator("#panel")
    panel.locator("[data-f=status]").select_option("replied")
    panel.locator('[data-f="q1.avail"]').select_option("Yes")
    panel.locator('[data-f="q1.rooms"]').fill("41")
    panel.locator('[data-f="q1.rate"]').fill("389")
    panel.locator('[data-f="q2.avail"]').select_option("No")
    panel.locator("[data-f=reply]").fill('We can do it. <img src=x onerror="window.pwned=1">')
    panel.locator("[data-act=save]").click()
    expect(page.locator("#saved-note")).to_have_text("Saved")
    hotel_row = row(page, EMAIL_HOTEL)
    expect(hotel_row.locator(".pill")).to_have_text("Replied")
    expect(hotel_row.locator("td.quote").nth(0)).to_contain_text("$389/night")
    # The weekend's estimated room total sits under the quoted rate: $389 x 41 rooms x 2 nights.
    expect(hotel_row.locator("td.quote").nth(0).locator(".est-total")).to_have_text("Est. total $31.9k")
    expect(hotel_row.locator("td.quote").nth(0)).to_contain_text("41 rooms")
    expect(hotel_row.locator("td.quote").nth(1)).to_have_text("Not available")
    saved = isolated.saved_state()["hotels"][EMAIL_HOTEL]
    assert saved["q1"] == {"avail": "Yes", "rooms": "41", "rate": "389"}

    page.reload()
    expect(row(page, EMAIL_HOTEL).locator(".pill")).to_have_text("Replied")
    row(page, EMAIL_HOTEL).click()
    expect(panel.locator("[data-f=reply]")).to_have_value('We can do it. <img src=x onerror="window.pwned=1">')
    expect(panel.locator(".history li")).to_have_count(2)
    assert panel.locator("img").count() == 0
    assert page.evaluate("window.pwned") is None


def test_a_hotel_without_an_email_offers_its_form_or_its_phone(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    row(page, FORM_ONLY_HOTEL).click()
    panel = page.locator("#panel")
    expect(panel.locator("a", has_text="Open their RFP form")).to_have_attribute("href", f"https://www.hyatt.com/hyatt-regency/en-US/tvllt-hyatt-regency-lake-tahoe-resort-spa-and-casino/meetings")
    expect(panel.locator("a", has_text="Open in Gmail")).to_have_count(0)
    expect(panel.locator("[data-act=mark-sent]")).to_have_text("Mark as submitted")
    row(page, PHONE_ONLY_HOTEL).click()
    expect(panel.locator(".actions").first).to_contain_text("No email or form published. Call (760) 340-9001.")


def test_a_sent_rfp_three_days_old_shows_follow_up_due(open_page: Callable[..., Page], isolated: Isolated) -> None:
    sent_day = TODAY - timedelta(days=3)
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {"status": "sent", "sent_on": sent_day.isoformat()}, sent_day, by="owner")
    page = open_page(DESKTOP)
    expect(row(page, EMAIL_HOTEL).locator(".pill")).to_have_text("Follow-up due")
    expect(page.locator("#counts")).to_contain_text("Follow-up due 1")
    page.locator("#status-filter").select_option("follow_up")
    expect(page.locator("tr.hotel")).to_have_count(1)


def test_editing_the_template_changes_every_hotels_email(open_page: Callable[..., Page], isolated: Isolated) -> None:
    page = open_page(DESKTOP)
    page.locator("#edit-template").click()
    page.locator("#tpl-subject").fill("Offsite at [hotel]")
    page.locator("#tpl-body").fill("Dear [hotel] team,\nWe need 41 rooms.")
    page.locator("#tpl-save").click()
    row(page, FORM_ONLY_HOTEL).click()
    preview = page.locator("#panel .email-preview")
    expect(preview.locator(".subj")).to_have_text("Offsite at Hyatt Regency Lake Tahoe Resort")
    expect(preview).to_contain_text("Dear Hyatt Regency Lake Tahoe Resort team,")
    assert isolated.saved_state()["template"]["subject"] == "Offsite at [hotel]"


def test_research_that_could_not_be_read_is_named_above_the_list(
    open_page: Callable[..., Page], isolated: Isolated
) -> None:
    (isolated.research_dir / "broken.json").write_text("{")
    page = open_page(DESKTOP)
    expect(page.locator("#research-problems")).to_contain_text("broken.json could not be read")
    expect(page.locator("tr.hotel")).to_have_count(8)


@pytest.mark.parametrize("context", [PHONE, PHONE_SIDEWAYS], ids=["upright", "sideways"])
def test_on_a_phone_the_list_fits_and_a_tapped_hotel_opens_over_it(
    open_page: Callable[..., Page], isolated: Isolated, context: dict[str, Any]
) -> None:
    page = open_page(context)
    width = context["viewport"]["width"]
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    target = row(page, "hotel-del-coronado-curio-collection-by-hilton")
    target.scroll_into_view_if_needed()
    target.tap()
    panel = page.locator("#panel")
    expect(panel.locator("h2")).to_have_text("Hotel del Coronado, Curio Collection by Hilton")
    box = panel.bounding_box()
    assert box is not None and box["y"] == 0 and box["width"] == width
    assert page.evaluate("getComputedStyle(document.querySelector('#panel input')).fontSize") == "16px"
    # The Back to list button stays pinned over the scrolling details, so it keeps a solid backing on a phone.
    expect(panel.locator("[data-act=close]")).to_have_css("background-color", "rgb(27, 26, 23)")
    expect(panel.locator(".panel-nav")).to_have_css("background-color", "rgb(252, 248, 232)")
    panel.locator("[data-act=mark-sent]").tap()
    expect(panel.locator(".history")).to_contain_text("Marked sent")
    assert isolated.saved_state()["hotels"]["hotel-del-coronado-curio-collection-by-hilton"]["status"] == "sent"
    panel.locator("[data-act=close]").tap()
    expect(panel).to_be_hidden()
    expect(target.locator(".pill")).to_have_text("Sent")
    assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_the_desktop_layout_keeps_the_panel_beside_the_list(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    row(page, EMAIL_HOTEL).click()
    panel = page.locator("#panel").bounding_box()
    table = page.locator("table.hotels").bounding_box()
    assert panel is not None and table is not None
    assert panel["x"] >= table["x"] + table["width"] - 1
    assert panel["width"] == 460
    expect(page.locator("tr.hotel button", has_text="Open").first).to_be_visible()


def test_the_overview_shows_each_destination_and_the_quotes_logged_in_the_tracker(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated
) -> None:
    research = isolated.research_dir / "palmsprings_sandiego.json"
    data = json.loads(research.read_text())
    data["regions"][1]["hotels"][0]["photo_url"] = "https://127.0.0.1:1/refused.jpg"
    data["regions"][1]["hotels"][0]["top_pick"] = True
    research.write_text(json.dumps(data))
    coronado = "hotel-del-coronado-curio-collection-by-hilton"
    quote = {"avail": "Yes", "rooms": "41", "rate": "389"}
    ranged = {"avail": "Yes", "rooms": "40", "rate": "$345-420"}
    store.update_hotel(isolated.data_dir, coronado, {"status": "replied", "q1": quote, "q2": ranged}, TODAY, by="owner")
    estimate = data["regions"][1]["hotels"][0]["est_nightly_rate"]

    page = open_page(DESKTOP)
    page.goto(base_url + "/overview")
    expect(page.locator("section.dest")).to_have_count(7)
    assert page.locator("section.dest h2").all_text_contents() == [
        "San Diego", "Palm Springs", "Lake Tahoe", "Scottsdale / Phoenix", "Utah", "Sedona", "Montana / Wyoming",
    ]
    expect(page.locator("#compare-rows tr")).to_have_count(7)
    expect(page.locator("#n-dest")).to_have_text("7")
    expect(page.locator("#n-hotels")).to_have_text("8")
    expect(page.locator("#n-quotes")).to_have_text("1")
    card = page.locator(f"#pick-{coronado}")
    # Each nightly rate carries the weekend's room total: rate x 41 rooms x 2 nights.
    expect(card.locator(".quote-line.in")).to_have_text(
        "Quoted Feb 26-28: $389 / night (Est. total $31.9k) · Mar 5-7: $345-420 / night (Est. total $28.3k-34.4k)"
    )
    low, high = estimate["low"] * 82, estimate["high"] * 82
    expect(card.locator(".hmeta").first).to_contain_text(f"Est. total ${low / 1000:g}k-{high / 1000:g}k")
    expect(page.locator(".hero .counts")).to_contain_text("Est. total $24.6k\u201341k")
    # A destination with a known rate shows its total; one with no rate shows "Unknown" and no total.
    for cell in page.locator("#compare-rows td:nth-child(4)").all():
        if cell.inner_text() == "Unknown":
            expect(cell.locator(".est-total")).to_have_count(0)
        else:
            expect(cell.locator(".est-total")).to_contain_text("Est. total $")
    # The card's name and its website link both go to the hotel's own site, in a new tab.
    site = data["regions"][1]["hotels"][0]["website"]
    expect(card.locator(".hname a")).to_have_attribute("href", site)
    expect(card.locator("a.site-link")).to_have_attribute("href", site)
    expect(card.locator("a.site-link")).to_have_attribute("target", "_blank")
    # The hotel site refused the photo, so the card shows the hotel's name instead of a broken image.
    expect(card.locator(".photo span")).to_have_text("Hotel del Coronado")
    expect(card.locator(".photo img")).to_have_count(0)
    page.locator("#san-diego a.more").click()
    expect(page.locator(".chip.on")).to_have_text("San Diego")
    expect(page.locator("tr.hotel")).to_have_count(1)


def test_the_tracker_ignores_an_unknown_region_in_its_link(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/?region=Atlantis")
    expect(page.locator("tr.hotel")).to_have_count(8)
    expect(page.locator(".chip.on")).to_have_text("All regions")


@pytest.mark.parametrize("context", [PHONE, PHONE_SIDEWAYS], ids=["upright", "sideways"])
def test_the_overview_fits_a_phone_and_loads_for_a_visitor(
    open_page: Callable[..., Page], base_url: str, context: dict[str, Any]
) -> None:
    page = open_page(context, headers=PERSON)
    page.goto(base_url + "/overview")
    expect(page.locator("section.dest")).to_have_count(7)
    expect(page.locator("#n-hotels")).to_have_text("8")
    assert page.evaluate("document.documentElement.scrollWidth") <= context["viewport"]["width"]


def test_both_pages_render_the_sunseeker_look(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    for path in ("/", "/overview", "/summary"):
        page.goto(base_url + path)
        expect(page.locator("html")).to_have_class("look-sunseeker")
        expect(page.locator("#look-switch")).to_have_count(0)
        expect(page.locator(".hero")).to_have_css("background-color", "rgb(217, 98, 43)")
    page.goto(base_url + "/")
    # The region buttons read as text links in this look, not as filled black buttons.
    expect(page.locator(".chip:not(.on)").first).to_have_css("background-color", "rgba(0, 0, 0, 0)")


def test_a_visitor_gets_a_read_only_tracker(open_page: Callable[..., Page], base_url: str, isolated: Isolated) -> None:
    quote = {"avail": "Yes", "rooms": "41", "rate": "389"}
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {"status": "replied", "q1": quote, "reply": "We can host you."}, TODAY, by="owner")
    page = open_page(DESKTOP, headers=PERSON)
    page.goto(base_url + "/")
    expect(page.locator("#read-only-note")).to_be_visible()
    expect(page.locator("#edit-template")).to_be_hidden()
    page.locator(f"#hotel-{EMAIL_HOTEL}").click()
    panel = page.locator("#panel")
    expect(panel.get_by_text("Where the request stands", exact=False)).to_be_visible()
    expect(panel).to_contain_text("$389/night (Est. total $31.9k)")
    expect(panel.locator(".site-line a")).to_have_text("Hotel website \u2197")
    expect(panel.locator("[data-act=save], [data-act=mark-sent], [data-f]")).to_have_count(0)
    expect(panel.get_by_text("Open in Gmail")).to_have_count(0)


def test_the_owner_still_gets_the_editing_tracker(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/")
    expect(page.locator("#read-only-note")).to_be_hidden()
    expect(page.locator("#edit-template")).to_be_visible()
    page.locator(f"#hotel-{EMAIL_HOTEL}").click()
    expect(page.locator("#panel [data-act=save]")).to_be_visible()
    expect(page.locator("#panel")).not_to_contain_text("Where the request stands")


@pytest.mark.parametrize("context", [PHONE, PHONE_SIDEWAYS], ids=["upright", "sideways"])
def test_a_visitor_on_a_phone_taps_a_hotel_and_reads_where_it_stands(
    open_page: Callable[..., Page], isolated: Isolated, context: dict[str, Any]
) -> None:
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {"status": "sent"}, TODAY, by="owner")
    page = open_page(context, headers=PERSON)
    width = context["viewport"]["width"]
    expect(page.locator("#read-only-note")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    target = row(page, EMAIL_HOTEL)
    target.scroll_into_view_if_needed()
    target.tap()
    panel = page.locator("#panel")
    expect(panel.locator(".read-only-reply .pill")).to_have_text("Sent")
    expect(panel.locator(".read-only-reply")).to_contain_text("No quote yet")
    expect(panel.locator("[data-act=save], [data-act=mark-sent], [data-f]")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    panel.locator("[data-act=close]").tap()
    expect(panel).to_be_hidden()


def test_an_open_hotel_is_marked_in_the_list_and_the_panel_leads_back_to_it(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/")
    rows = page.locator("tr.hotel")
    first_id = rows.nth(0).get_attribute("data-id")
    second_id = rows.nth(1).get_attribute("data-id")
    total = rows.count()
    page.locator(f"#hotel-{first_id}").click()
    first = page.locator(f"#hotel-{first_id}")
    expect(first).to_have_class(re.compile(r"\bselected\b"))
    expect(first.locator(".viewing")).to_be_visible()
    expect(page.locator("#panel-pos")).to_contain_text(f"Hotel 1 of {total}", ignore_case=True)
    expect(page.locator("#panel [data-act=prev]")).to_be_disabled()
    page.locator("#panel [data-act=next]").click()
    expect(page.locator(f"#hotel-{second_id}")).to_have_class(re.compile(r"\bselected\b"))
    expect(first).not_to_have_class(re.compile(r"\bselected\b"))
    expect(page.locator("#panel-pos")).to_contain_text(f"Hotel 2 of {total}", ignore_case=True)
    page.locator("#panel [data-act=close]").click()
    expect(page.locator("#panel")).to_be_hidden()
    expect(page.locator(f"#hotel-{second_id}")).to_be_in_viewport()
    page.locator(f"#hotel-{first_id}").click()
    page.keyboard.press("Escape")
    expect(page.locator("#panel")).to_be_hidden()


def test_an_open_hotel_shows_its_point_of_contact(open_page: Callable[..., Page], base_url: str, isolated: Isolated) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/")
    page.locator(f"#hotel-{EMAIL_HOTEL}").click()
    card = page.locator("#contact-card")
    expect(card).to_contain_text("Group sales")
    panel = page.locator("#panel")
    panel.locator('[data-f="contact.name"]').fill("Ginger Hoolahan")
    panel.locator('[data-f="contact.title"]').fill("Director of Sales")
    panel.locator('[data-f="contact.email"]').fill("ginger@example.com")
    panel.locator('[data-f="contact.phone"]').fill("(928) 340-5342")
    panel.locator("[data-act=save]").click()
    expect(card).to_contain_text("Ginger Hoolahan")
    expect(card).to_contain_text("Director of Sales")
    expect(card.locator('a[href="mailto:ginger@example.com"]')).to_be_visible()
    expect(card.locator('a[href="tel:9283405342"]')).to_be_visible()
    saved = isolated.saved_state()["hotels"][EMAIL_HOTEL]
    assert saved["contact"] == {"name": "Ginger Hoolahan", "title": "Director of Sales", "email": "ginger@example.com", "phone": "(928) 340-5342"}
    assert saved["history"][-1]["text"] == "Reply details updated"
    # The list's contact column now names the person and their email too.
    expect(page.locator(f"#hotel-{EMAIL_HOTEL} .contact")).to_contain_text("Ginger Hoolahan")
    expect(page.locator(f"#hotel-{EMAIL_HOTEL} .contact")).to_contain_text("ginger@example.com")
    # The name breaks between words, never mid-word as a long email may.
    expect(page.locator(f"#hotel-{EMAIL_HOTEL} .contact .who")).to_have_css("word-break", "normal")


def test_prev_and_next_step_through_the_filtered_list_only(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    page.locator(".chip", has_text="Utah").click()
    expect(page.locator("tr.hotel")).to_have_count(2)
    row(page, "the-cliff-lodge-spa-snowbird").click()
    panel = page.locator("#panel")
    expect(page.locator("#panel-pos")).to_have_text("Hotel 1 of 2 · Utah")
    expect(panel.locator("[data-act=prev]")).to_be_disabled()
    panel.locator("[data-act=next]").click()
    expect(panel.locator("h2")).to_have_text("Black Desert Resort")
    expect(page.locator("#panel-pos")).to_have_text("Hotel 2 of 2 · Utah")
    expect(panel.locator("[data-act=next]")).to_be_disabled()
    panel.locator("[data-act=prev]").click()
    expect(panel.locator("h2")).to_have_text("The Cliff Lodge & Spa, Snowbird")


def test_only_the_open_hotel_is_marked_and_going_back_clears_the_mark(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    total = page.locator("tr.hotel").count()
    row(page, EMAIL_HOTEL).click()
    expect(page.locator("tr.hotel.selected")).to_have_count(1)
    expect(page.locator("tr.hotel .viewing")).to_have_count(1)
    expect(row(page, EMAIL_HOTEL).locator("button", has_text="Open")).to_have_count(0)
    expect(page.locator("tr.hotel button", has_text="Open")).to_have_count(total - 1)
    expect(row(page, EMAIL_HOTEL).locator(".hname")).to_have_css("color", "rgb(217, 98, 43)")
    # Everline is a top pick too: once open, its orange marker replaces the olive top-pick rule.
    expect(row(page, EMAIL_HOTEL)).to_have_class(re.compile(r"\btop-pick\b"))
    expect(row(page, EMAIL_HOTEL).locator("td").first).to_have_css("box-shadow", "rgb(217, 98, 43) 5px 0px 0px 0px inset")
    page.locator("#panel [data-act=close]").click()
    expect(page.locator("tr.hotel.selected, tr.hotel .viewing")).to_have_count(0)
    expect(page.locator("tr.hotel button", has_text="Open")).to_have_count(total)


def test_escape_inside_a_field_keeps_the_hotel_open(open_page: Callable[..., Page], isolated: Isolated) -> None:
    page = open_page(DESKTOP)
    row(page, EMAIL_HOTEL).click()
    panel = page.locator("#panel")
    notes = panel.locator('[data-f="notes"]')
    notes.fill("Half-typed note")
    notes.press("Escape")
    expect(panel).to_be_visible()
    expect(notes).to_have_value("Half-typed note")
    panel.locator("h2").click()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()


@pytest.mark.parametrize(
    ("hid", "mailto", "tel", "form"),
    [
        # Two numbers with notes in the research: the link dials the first.
        (EMAIL_HOTEL, "mailto:ers-sales@everlineresort.com", "tel:5304127034", True),
        (FORM_ONLY_HOTEL, None, "tel:+17758321234", True),
        (PHONE_ONLY_HOTEL, None, "tel:7603409001", False),
    ],
    ids=["email", "form-only", "phone-only"],
)
def test_a_hotel_with_no_named_contact_shows_its_group_sales_line(
    open_page: Callable[..., Page], hid: str, mailto: str | None, tel: str, form: bool
) -> None:
    page = open_page(DESKTOP)
    row(page, hid).click()
    card = page.locator("#contact-card")
    expect(card.locator(".contact-name")).to_have_text("Group sales")
    expect(card).to_contain_text("No named contact yet")
    expect(card.locator('a[href^="mailto:"]')).to_have_count(1 if mailto else 0)
    if mailto:
        expect(card.locator(f'a[href="{mailto}"]')).to_be_visible()
    expect(card.locator(f'a[href="{tel}"]')).to_be_visible()
    expect(card.locator("a", has_text="Their request form")).to_have_count(1 if form else 0)


def test_a_visitor_sees_the_named_contact_but_cannot_edit_it(open_page: Callable[..., Page]) -> None:
    contact = {"name": "Ginger Hoolahan", "title": "Director of Sales", "email": "ginger@example.com", "phone": ""}
    empty = {"avail": "", "rooms": "", "rate": ""}
    body = {"status": "replied", "q1": empty, "q2": empty, "fb": "", "meeting": "", "notes": "", "reply": "", "contact": contact}
    assert runner.app.test_client().put(f"/api/hotels/{EMAIL_HOTEL}", json=body).status_code == 200
    page = open_page(DESKTOP, PERSON)
    expect(row(page, EMAIL_HOTEL).locator(".contact")).to_contain_text("Ginger Hoolahan")
    row(page, EMAIL_HOTEL).click()
    card = page.locator("#contact-card")
    expect(card.locator(".contact-name")).to_have_text("Ginger Hoolahan")
    expect(card).to_contain_text("Director of Sales")
    expect(card.locator('a[href="mailto:ginger@example.com"]')).to_be_visible()
    expect(card.locator('a[href^="tel:"]')).to_have_count(0)
    expect(page.locator('#panel [data-f^="contact."]')).to_have_count(0)


def test_notes_on_several_lines_keep_their_line_breaks(open_page: Callable[..., Page], base_url: str) -> None:
    notes = "TWO QUOTES for Mar 5-7\n1) Direct: $599\n2) Through Marco: $599"
    empty = {"avail": "", "rooms": "", "rate": ""}
    body = {"status": "replied", "q1": empty, "q2": empty, "fb": "", "meeting": "", "notes": notes, "reply": ""}
    client = runner.app.test_client()
    assert client.put(f"/api/hotels/{EMAIL_HOTEL}", json=body).status_code == 200
    page = open_page(DESKTOP)
    row(page, EMAIL_HOTEL).click()
    box = page.locator('#panel [data-f="notes"]')
    expect(box).to_have_value(notes)
    page.locator('#panel [data-act="save"]').click()
    expect(page.locator("#saved-note")).to_have_text("Saved")
    saved = next(h for h in client.get("/api/tracker").get_json()["hotels"] if h["id"] == EMAIL_HOTEL)
    assert saved["notes"] == notes
    visitor = open_page(DESKTOP, PERSON)
    row(visitor, EMAIL_HOTEL).click()
    shown = visitor.locator("#panel .notes-text")
    expect(shown).to_have_css("white-space", "pre-line")
    assert shown.evaluate("e => e.innerText").splitlines()[1:] == ["1) Direct: $599", "2) Through Marco: $599"]


def test_top_picks_are_marked_in_the_list(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/")
    top = page.locator("tr.hotel.top-pick").first
    expect(top.locator(".flag.top")).to_have_css("background-color", "rgb(102, 118, 63)")
    expect(top.locator("td").first).to_have_css("box-shadow", "rgb(102, 118, 63) 3px 0px 0px 0px inset")
    other = page.locator("tr.hotel:not(.top-pick)").first
    expect(other.locator("td").first).to_have_css("box-shadow", "none")


def test_a_hotels_website_link_in_the_list_opens_the_site_not_the_hotel(
    open_page: Callable[..., Page], contexts: list[BrowserContext]
) -> None:
    page = open_page(DESKTOP)
    link = row(page, EMAIL_HOTEL).locator("a.site-link")
    expect(link).to_have_attribute("target", "_blank")
    page.context.route("**/*", lambda route: route.fulfill(body="hotel site") if "127.0.0.1" not in route.request.url else route.continue_())
    with page.context.expect_page():
        link.click()
    expect(page.locator("#panel")).to_be_hidden()


def test_the_summary_lists_key_dates_quotes_cheapest_first_and_every_destination(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated
) -> None:
    coronado = "hotel-del-coronado-curio-collection-by-hilton"
    store.update_hotel(isolated.data_dir, coronado, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "389"}, "q2": {"avail": "No", "rooms": "", "rate": ""},
        "notes": "Valid only with a signed agreement by Dec 18, 2026.",
    }, TODAY, by="owner")
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "379"}, "q2": {"avail": "Yes", "rooms": "41", "rate": "349"},
        "notes": "No deadline in this one.",
    }, TODAY, by="owner")
    page = open_page(DESKTOP)
    page.goto(base_url + "/summary")
    expect(page.locator(".views a.on")).to_have_text("In brief")
    expect(page.locator("#counts")).to_contain_text("Quotes in 2")
    expect(page.locator("#counts")).to_contain_text("Lowest quote $349 / night")
    # The decide-by date comes from the quote's notes, with its weekday.
    expect(page.locator("#key-dates")).to_contain_text("Fri, Dec 18")
    expect(page.locator("#key-dates")).to_contain_text("Hotel del Coronado quote expires")
    # Cheapest first, each rate with its weekend total; a date the hotel can't do reads "Not available".
    rows = page.locator("#quote-rows tr")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_have_id(f"quote-{EMAIL_HOTEL}")
    expect(rows.nth(0)).to_contain_text("No deadline given")
    expect(page.locator(f"#quote-{coronado}")).to_contain_text("$389/nightEst. total $31.9k")
    expect(page.locator(f"#quote-{coronado}")).to_contain_text("Not available")
    dest = page.locator("#dest-rows tr")
    expect(dest).to_have_count(7)
    expect(page.locator("#dest-montana-wyoming")).to_contain_text("Watch: Only one nonstop a day")


def test_the_total_helpers_multiply_by_41_rooms_and_2_nights_and_skip_unknown_rates(open_page: Callable[..., Page]) -> None:
    page = open_page(DESKTOP)
    results = page.evaluate("""() => ({
        range: totalLabel(300, 500),
        single: totalLabel(389),
        sameEnds: totalLabel(400, 400),
        noRate: totalLabel("", ""),
        notANumber: totalLabel("call us"),
        small: kMoney(999),
        quotedRange: quotedTotal("345-420"),
        quotedComma: quotedTotal("$1,050"),
        quotedWords: quotedTotal("TBD"),
        bare: bareRate("$389"),
        bareSpaced: bareRate("  $345-420"),
        bareNone: bareRate(null),
        note: STAY_NOTE,
    })""")
    assert results == {
        "range": "Est. total $24.6k-41k",
        "single": "Est. total $31.9k",
        "sameEnds": "Est. total $32.8k",
        "noRate": "",
        "notANumber": "",
        "small": "$999",
        "quotedRange": "Est. total $28.3k-34.4k",
        "quotedComma": "Est. total $86.1k",
        "quotedWords": "",
        "bare": "389",
        "bareSpaced": "345-420",
        "bareNone": "",
        "note": "41 rooms x 2 nights, before taxes and fees",
    }


def test_a_rate_typed_with_a_dollar_sign_shows_once_and_a_rate_without_numbers_gets_no_total(
    open_page: Callable[..., Page], isolated: Isolated
) -> None:
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "$1,050"}, "q2": {"avail": "Yes", "rooms": "41", "rate": "TBD"},
    }, TODAY, by="owner")
    page = open_page(DESKTOP)
    quotes = row(page, EMAIL_HOTEL).locator("td.quote")
    expect(quotes.nth(0)).to_contain_text("$1,050/night")
    expect(quotes.nth(0)).not_to_contain_text("$$")
    expect(quotes.nth(0).locator(".est-total")).to_have_text("Est. total $86.1k")
    expect(quotes.nth(1).locator(".est-total")).to_have_count(0)


def test_the_open_hotel_links_its_website_and_totals_its_usual_rate(open_page: Callable[..., Page], isolated: Isolated) -> None:
    research = json.loads((isolated.research_dir / "tahoe_utah.json").read_text())
    everline = next(h for r in research["regions"] for h in r["hotels"] if h["name"].startswith("Everline"))
    page = open_page(DESKTOP)
    expect(row(page, EMAIL_HOTEL).locator("a.site-link")).to_have_attribute("href", everline["website"])
    row(page, EMAIL_HOTEL).click()
    panel = page.locator("#panel")
    link = panel.locator(".site-line a.site-link")
    expect(link).to_have_text("Hotel website ↗")
    expect(link).to_have_attribute("href", everline["website"])
    expect(link).to_have_attribute("target", "_blank")
    expect(panel.locator(".hmeta").first).to_contain_text("usual rate $400-900/night (Est. total $32.8k-73.8k)")


def test_the_summary_counts_dates_and_destinations_from_the_tracker(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated
) -> None:
    coronado = "hotel-del-coronado-curio-collection-by-hilton"
    sent_day = TODAY - timedelta(days=3)
    store.update_hotel(isolated.data_dir, FORM_ONLY_HOTEL, {"status": "sent", "sent_on": sent_day.isoformat()}, sent_day, by="owner")
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "$1,050"}, "q2": {"avail": "Yes", "rooms": "41", "rate": "425"},
        "notes": "Group rate holds if we sign before January 15.",
    }, TODAY, by="owner")
    store.update_hotel(isolated.data_dir, coronado, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "389"}, "q2": {"avail": "", "rooms": "", "rate": ""},
        "notes": "Valid only with a signed agreement by Dec 18, 2026.",
    }, TODAY, by="owner")
    page = open_page(DESKTOP)
    page.goto(base_url + "/summary")
    expect(page.locator("#counts .count")).to_have_text([
        "Destinations 7", "Hotels contacted 3 of 8", "Quotes in 2", "Lowest quote $389 / night", "Its est. total $31.9k",
    ])
    # Replies due first, then the follow-up, then each decide-by date in date order (across New Year), then the two weekends.
    expect(page.locator("#key-dates li b")).to_have_text([
        "Fri, Dec 11", "Now", "Fri, Dec 18", "Fri, Jan 15", "Fri, Feb 26 - Sun, Feb 28, 2027", "Fri, Mar 5 - Sun, Mar 7, 2027",
    ])
    expect(page.locator("#key-dates li").nth(1)).to_contain_text("1 hotel due a follow-up")
    expect(page.locator("#key-dates li").nth(3)).to_contain_text("Everline Resort & Spa quote expires")
    # Cheapest first by the lowest of a hotel's two rates; a "$" typed into a rate is shown once.
    expect(page.locator("#quote-rows tr")).to_have_count(2)
    expect(page.locator("#quote-rows tr").nth(0)).to_have_id(f"quote-{coronado}")
    expect(page.locator(f"#quote-{coronado} td").nth(2)).to_have_text("No rate")
    everline = page.locator(f"#quote-{EMAIL_HOTEL} td")
    expect(everline.nth(1)).to_have_text("$1,050/nightEst. total $86.1k")
    expect(everline.nth(2)).to_have_text("$425/nightEst. total $34.9k")
    expect(everline.nth(3)).to_have_text("Fri, Jan 15")
    expect(everline.nth(0).locator("a")).to_have_attribute("href", "/?region=Lake%20Tahoe")
    # Each destination works from its top picks: door to door rounded to a tenth of an hour, the rate range with its total.
    tahoe = page.locator("#dest-lake-tahoe td")
    expect(tahoe.nth(0).locator("a")).to_have_attribute("href", "/overview#lake-tahoe")
    expect(tahoe.nth(2)).to_have_text("About 2.6 hrs")
    expect(tahoe.nth(3)).to_have_text("$400-900Est. total $32.8k-73.8k")
    expect(tahoe.nth(4)).to_have_text("1 of 3")
    expect(page.locator("#dest-utah td").nth(2)).to_have_text("About 3.3 hrs")
    expect(page.locator("#dest-san-diego td").nth(4)).to_have_text("1 of 1")
    # A destination with no researched hotels says so, with no total.
    montana = page.locator("#dest-montana-wyoming td")
    expect(montana.nth(2)).to_have_text("Unknown")
    expect(montana.nth(3)).to_have_text("Unknown")
    expect(montana.nth(4)).to_have_text("0 of 0")
    expect(page.locator("#dest-montana-wyoming .est-total")).to_have_count(0)


def test_the_summary_before_any_quote_and_when_the_data_does_not_load(open_page: Callable[..., Page], base_url: str) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/summary")
    expect(page.locator("#quote-rows")).to_have_text("No quotes yet.")
    expect(page.locator("#counts")).to_contain_text("Quotes in 0")
    expect(page.locator("#counts")).to_contain_text("Lowest quote –")
    expect(page.locator("#key-dates li")).to_have_count(3)
    expect(page.locator("#dest-rows tr")).to_have_count(7)
    page.route("**/api/tracker", lambda route: route.fulfill(status=500, body="boom"))
    page.reload()
    expect(page.locator("#dest-rows")).to_have_text("The summary didn't load (status 500). Reload the page to try again.")


@pytest.mark.parametrize("context", [PHONE, PHONE_SIDEWAYS], ids=["upright", "sideways"])
def test_the_summary_fits_a_phone_and_a_destination_taps_through_to_the_overview(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated, context: dict[str, Any]
) -> None:
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "345-420"}, "q2": {"avail": "No", "rooms": "", "rate": ""},
        "notes": "Sign by Dec 18.",
    }, TODAY, by="owner")
    page = open_page(context, headers=PERSON)
    page.goto(base_url + "/summary")
    expect(page.locator("#dest-rows tr")).to_have_count(7)
    expect(page.locator("#quote-rows tr")).to_have_count(1)
    width = context["viewport"]["width"]
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    # The page links wrap inside the top bar rather than push the page wider.
    for nav_link in page.locator(".views a").all():
        box = nav_link.bounding_box()
        assert box is not None and box["x"] + box["width"] <= width
    if width <= 700:
        # Upright, each row is a card whose lines carry their column's name.
        cell = page.locator(f"#quote-{EMAIL_HOTEL} td").nth(1)
        assert cell.evaluate("e => getComputedStyle(e, '::before').content") == '"Feb 26-28"'
        expect(page.locator(".summary-quotes thead")).to_be_hidden()
    link = page.locator("#dest-utah a")
    link.scroll_into_view_if_needed()
    link.tap()
    expect(page).to_have_url(base_url + "/overview#utah")
    expect(page.locator("section.dest")).to_have_count(7)


def test_someone_not_on_the_events_team_lands_on_the_summary_with_no_way_to_the_tracker(
    browser: Browser, base_url: str, contexts: list[BrowserContext], isolated: Isolated
) -> None:
    contact = {"name": "Ginger Hoolahan", "title": "", "email": "ginger@example.com", "phone": ""}
    store.update_hotel(isolated.data_dir, EMAIL_HOTEL, {
        "status": "replied", "q1": {"avail": "Yes", "rooms": "41", "rate": "299"}, "notes": "Sign by Dec 18.", "contact": contact,
    }, TODAY, by="owner")
    context = browser.new_context(viewport={"width": 1280, "height": 800}, extra_http_headers=LEADER)
    contexts.append(context)
    page = context.new_page()
    page.goto(base_url + "/")
    assert page.url == base_url + "/summary"
    expect(page.locator("#quote-rows tr")).to_have_count(1)
    expect(page.locator("#quote-rows")).to_contain_text("Fri, Dec 18")
    expect(page.locator(".views a")).to_have_text(["Location overview", "In brief"])
    expect(page.locator(".present-toggle")).to_have_count(0)
    expect(page.get_by_text("Ginger Hoolahan")).to_have_count(0)
    page.goto(base_url + "/overview")
    expect(page.locator("section.dest")).to_have_count(7)
    expect(page.locator(".tracker-link, .present-toggle")).to_have_count(0)


def test_presenting_hides_the_tracker_link_until_switched_off_and_is_remembered(
    open_page: Callable[..., Page], base_url: str
) -> None:
    page = open_page(DESKTOP)
    page.goto(base_url + "/summary")
    toggle = page.locator(".present-toggle")
    expect(toggle).to_have_text("Present")
    expect(page.locator(".tracker-link")).to_be_visible()
    toggle.click()
    expect(page.locator(".tracker-link")).to_be_hidden()
    expect(toggle).to_have_text("Stop presenting")
    page.goto(base_url + "/overview")
    expect(page.locator(".tracker-link")).to_be_hidden()
    page.locator(".present-toggle").click()
    expect(page.locator(".tracker-link")).to_be_visible()
    page.reload()
    expect(page.locator(".tracker-link")).to_be_visible()


def test_the_owner_lists_the_events_team_and_a_teammate_sees_no_team_button(
    open_page: Callable[..., Page], isolated: Isolated
) -> None:
    page = open_page(DESKTOP)
    page.locator("#edit-team").click()
    box = page.locator("#team-emails")
    expect(box).to_have_value("pat@example.com")
    box.fill("pat@example.com\nSam@Example.com")
    page.locator("#team-save").click()
    expect(page.locator("#team-dialog")).to_be_hidden()
    assert isolated.saved_state()["events_team"] == ["pat@example.com", "sam@example.com"]
    teammate = open_page(DESKTOP, PERSON)
    expect(teammate.locator("#edit-team")).to_be_hidden()
    expect(teammate.locator("#read-only-note")).to_be_visible()



def test_an_archived_destination_moves_under_archived_in_the_tracker_and_leaves_the_overview_and_summary(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated
) -> None:
    page = open_page(DESKTOP)
    expect(page.locator("#region-utah")).to_be_visible()
    expect(page.locator("#region-chips .chip", has_text="Archived")).to_have_count(0)
    page.locator("#region-utah [data-act=archive]").click()
    # Gone from the full list and the counts, and kept under its own chip with a way back.
    expect(page.locator("#region-utah")).to_have_count(0)
    expect(page.locator("#region-chips .chip")).to_have_text(
        ["All regions", "San Diego", "Palm Springs", "Lake Tahoe", "Scottsdale / Phoenix", "Sedona", "Montana / Wyoming", "Archived (1)"]
    )
    expect(page.locator("#exploring")).not_to_contain_text("Utah")
    assert isolated.saved_state()["archived_regions"] == ["Utah"]
    page.locator("#region-chips .chip", has_text="Archived").click()
    expect(page.locator("tr.region-head")).to_have_count(1)
    expect(page.locator("#region-utah")).to_contain_text("Archived")
    expect(page.locator("tr.hotel").first).to_be_visible()
    # A teammate can look through the archive but not change it.
    teammate = open_page(DESKTOP, PERSON)
    teammate.goto(base_url + "/?region=Archived")
    expect(teammate.locator("#region-utah")).to_be_visible()
    expect(teammate.locator(".archive-toggle")).to_have_count(0)
    # The overview and summary leave it out entirely.
    page.goto(base_url + "/overview")
    expect(page.locator("#compare-rows tr")).to_have_count(6)
    expect(page.locator("#compare-rows")).not_to_contain_text("Utah")
    expect(page.locator("#utah")).to_have_count(0)
    expect(page.locator("#n-dest")).to_have_text("6")
    page.goto(base_url + "/summary")
    expect(page.locator("#dest-rows tr")).to_have_count(6)
    expect(page.locator("#dest-utah")).to_have_count(0)
    # Restoring brings it back.
    page.goto(base_url + "/?region=Archived")
    page.locator("#region-utah [data-act=restore]").click()
    expect(page.locator("#region-chips .chip", has_text="Archived")).to_have_count(0)
    expect(page.locator("#region-utah")).to_be_visible()
    assert isolated.saved_state()["archived_regions"] == []


def test_a_new_planner_fills_in_settings_and_every_page_takes_on_the_trip(
    open_page: Callable[..., Page], base_url: str, isolated: Isolated
) -> None:
    store.update_settings(isolated.data_dir, {**store.settings_of({}), **{
        "organization": "", "event_title": "", "option1": {"start": "", "end": ""}, "option2": {"start": "", "end": ""},
        "rooms": 0, "replies_due": "", "target_rate": {"low": 0, "high": 0}, "home_airport": "", "max_travel_hours": 0,
        "organizer_name": "", "destinations": [],
    }})
    page = open_page(DESKTOP)
    # A blank planner says where to start, and none of another trip shows.
    expect(page.locator("#setup-note")).to_be_visible()
    expect(page.locator(".topbar")).to_contain_text("Dates not set")
    expect(page.locator("body")).not_to_contain_text("Example Co")
    page.locator("#settings-link").click()
    expect(page.locator("h1")).to_contain_text("settings")
    page.fill("[name=organization]", "Acme")
    page.fill("[name=event_title]", "Retreat 2027")
    page.fill("[name='option1.start']", "2027-05-14")
    page.fill("[name='option1.end']", "2027-05-16")
    page.fill("[name=rooms]", "20")
    page.fill("[name=replies_due]", "2027-03-01")
    page.fill("[name=home_airport]", "jfk")
    page.locator("#add-destination").click()
    card = page.locator("fieldset.destination").last
    card.locator("[data-d=name]").fill("Tahoe")
    card.locator("[data-d=match]").fill("Lake Tahoe")
    card.locator("[data-d=verdict]").fill("Snow and lake views.")
    card.locator("[data-d=weekend]").fill("Fri: Arrive\nSat: Ski")
    page.locator("#save-settings").click()
    expect(page.locator("#saved-note")).to_have_text("Saved")
    saved = isolated.saved_state()["settings"]
    assert saved["home_airport"] == "JFK" and saved["destinations"][0]["weekend"] == [{"day": "Fri", "text": "Arrive"}, {"day": "Sat", "text": "Ski"}]
    expect(page.locator(".topbar")).to_contain_text("May 14-16, 2027 · 20 rooms · replies due Mon, Mar 1")
    # The tracker groups the research's Lake Tahoe hotels under the new name, with the trip's dates and airport.
    page.goto(base_url + "/")
    expect(page.locator("#setup-note")).to_be_hidden()
    expect(page.locator("#region-chips .chip").nth(1)).to_have_text("Tahoe")
    expect(page.locator(".hotels thead")).to_contain_text("May 14-16")
    expect(page.locator("tr.hotel").first).to_contain_text("from JFK")
    assert page.title() == "Acme Retreat 2027 - RFP tracker"
    page.goto(base_url + "/overview")
    expect(page.locator("#tahoe .verdict")).to_have_text("Snow and lake views.")
    page.goto(base_url + "/summary")
    expect(page.locator("#key-dates li b")).to_have_text(["Mon, Mar 1", "Fri, May 14 - Sun, May 16, 2027"])
