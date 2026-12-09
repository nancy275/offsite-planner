"""Plan a team offsite: compare destinations and hotels, send RFP emails yourself, and track hotel replies and quotes.

Services run from /home/user/workspace (the repo root). Conventions:

- Persistent state (anything written and read across runs -- cursors,
  caches, snapshots, user records): read and write it under ``DATA_DIR``
  (defined below), never a hardcoded ``data/.apps/offsite-planner/`` at the
  call site. ``DATA_DIR`` defaults to ``data/.apps/offsite-planner/`` but
  honors the ``OFFSITE_PLANNER_DATA_DIR`` env var, so an editing agent can point a
  throwaway instance at a *copy* of the data instead of the live store
  (see the update-app skill). Do NOT use ``Path(__file__)``-based
  paths for state -- the bug to avoid is one process writing to
  ``/home/user/workspace/data/.apps/...`` while another reads from
  ``/home/user/workspace/system/apps/<pkg>/data/...``.
- Static assets shipped alongside this file (templates, default
  configs, bundled JSON): ``Path(__file__).parent / "assets/..."`` is
  fine and is the right pattern.
- Listen port: bind ``PORT`` (defined below), which defaults to this
  app's assigned port but honors the ``OFFSITE_PLANNER_PORT`` env var, so
  an editing agent can boot a throwaway instance on a *spare* port
  alongside the live one (see the update-app skill). Never hardcode
  the port at the ``run_simple`` call.

This is a synchronous Flask app served by the threaded Werkzeug server.
The app owns its own browser origin (the forwarder routes
``http://offsite-planner.<workspace-host>/`` straight to this port), so it serves
at ``/`` and root-absolute URLs, cookies, and service workers all work
unmodified -- nothing rewrites anything. Use ``flask_sock`` if you need
WebSockets.
"""

import base64
import hashlib
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Literal

from app_schema.api_schema import (
    DEFAULT_API_SCHEMA_PATH,
    RouteModels,
    RouteTable,
    SchemalessRoute,
    register_api_schema_route,
)
from app_schema.request_guard import install_request_guard
from app_schema.routes import error_response, model_response, parse_request_body
from flask import Flask, Response, abort, g, request, send_file
from imbue.imbue_common.frozen_model import FrozenModel
from imbue.imbue_common.logging import setup_logging
from loguru import logger
from pydantic import Field
from werkzeug.serving import run_simple
from workspace_layout.identity import (
    IDENTITY_HEADER,
    RequestIdentity,
    is_owner_participant,
    parse_identity_header,
    participant_key_of,
)

from offsite_planner import store
from offsite_planner.access_log import record_change

# Persistent state for this app lives under DATA_DIR. It defaults to
# ``data/.apps/offsite-planner/`` but is overridable via the ``OFFSITE_PLANNER_DATA_DIR`` env var
# so a throwaway instance can run against a *copy* of the data while editing --
# see the update-app skill. Always read/write state through DATA_DIR;
# never hardcode ``data/.apps/offsite-planner/`` at a call site, or the override is
# bypassed. A writing call site should ``DATA_DIR.mkdir(parents=True,
# exist_ok=True)`` before writing.
DATA_DIR = Path(os.environ.get("OFFSITE_PLANNER_DATA_DIR", "data/.apps/offsite-planner"))

# Listen port. Defaults to this app's assigned port but is overridable via
# the ``OFFSITE_PLANNER_PORT`` env var so an editing agent can boot a throwaway
# instance on a spare port next to the live one (see the update-app skill).
# Never hardcode the port at the ``run_simple`` call, or the override is bypassed.
PORT = int(os.environ.get("OFFSITE_PLANNER_PORT", "8085"))

# The browser-side modules the workspace shell builds and every app serves from
# its own origin: the app contract (how a page talks to the shell framing it) and
# the element context menu (the right-click menu whose last rows hand the
# clicked element to a chat). A module import is a fetch without cookies, which
# the forwarder refuses across origins, so they are served here rather than from
# the shell. Relative to the repo root the service runs from, like DATA_DIR.
SHELL_STATIC_MODULES_DIR = Path("system/apps/system_interface/imbue/system_interface/static/_static")
SHELL_STATIC_MODULE_NAMES = ('app_contract.js', 'context_menu.js')

# The script every page serves (keep it on every page): it connects the page to
# the shell, reports where the page is on the handshake so the shell can reopen
# this app's window at the same place, and installs the element context menu.
# A page visited outside the shell runs it harmlessly: nothing arrives, and the
# menu's Explain and Modify rows grey out.
SHELL_PAGE_SCRIPT_BODY = """
  import { connectToShell } from "/_static/app_contract.js";
  import { installElementContextMenu } from "/_static/context_menu.js";
  let handshake = null;
  const connection = connectToShell({
    onHandshake: (received) => {
      handshake = received;
      connection.location(location.pathname + location.search, document.title);
    },
  });
  installElementContextMenu({ connection, handshake: () => handshake });
"""
SHELL_PAGE_SCRIPT = f'<script type="module">{SHELL_PAGE_SCRIPT_BODY}</script>'


def inline_script_source(body: str) -> str:
    """The Content-Security-Policy source admitting one inline <script> whose body is exactly ``body``."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'"


# Every HTML page is served under this policy (the app is reachable from the
# internet once the workspace is shared): scripts only from this origin plus the
# inline blocks listed here by hash, fetches, sockets and images only from this
# origin, inline styles, frames of any http(s) page, no plugins. Anything else a
# page pulls in (a CDN script, Google Fonts, an image hosted elsewhere, a
# third-party API called from the browser) is blocked until its origin is added
# to the matching directive; a new inline <script> needs its
# ``inline_script_source`` added.
# The browser posts every block to ``/_csp-report`` below, which logs it on
# stderr (the supervisor log), so a blocked resource is never silent; the
# ``'report-sample'`` makes the browser include where a blocked inline script
# is and how it starts, since the report otherwise names it only as "inline".
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    f"script-src 'self' 'report-sample' {inline_script_source(SHELL_PAGE_SCRIPT_BODY)}; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; frame-src http: https:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; "
    "report-uri /_csp-report"
)
BROWSER_EXTENSION_SCHEMES = ("chrome-extension:", "moz-extension:", "safari-web-extension:")


class HealthResponse(FrozenModel):
    """What the health probe answers."""

    status: str = Field(description="Always 'ok'")


class Quote(FrozenModel):
    """What a hotel quoted for one date option."""

    avail: str = Field(default="", description="Whether the dates are available: Yes, Partial, No, or empty")
    rooms: str = Field(default="", description="How many rooms the hotel offered")
    rate: str = Field(default="", description="The nightly rate quoted, in dollars")


class HistoryEntry(FrozenModel):
    """One dated line in a hotel's history."""

    date: str = Field(description="The day it happened, YYYY-MM-DD")
    text: str = Field(description="What happened")
    by: str = Field(default="owner", description="Who did it: owner, user:<id> or agent:<id>")


class Contact(FrozenModel):
    """The person at the hotel handling the request, as their reply names them."""

    name: str = Field(default="", description="Their name")
    title: str = Field(default="", description="Their job title")
    email: str = Field(default="", description="Their email address")
    phone: str = Field(default="", description="Their phone number")


class HotelRecord(FrozenModel):
    """One hotel: its researched facts and what has been recorded about the RFP to it."""

    id: str = Field(description="The hotel's id, from its name")
    research: dict[str, Any] = Field(description="The hotel's researched facts, as the research file holds them")
    status: str = Field(description="not_sent, sent, replied, declined or skip")
    display_status: str = Field(description="The status to show; a sent RFP unanswered for 3 days is follow_up")
    sent_on: str | None = Field(description="The day the RFP was sent, YYYY-MM-DD")
    q1: Quote = Field(description="The quote for the trip's first date option")
    q2: Quote = Field(description="The quote for the trip's second date option")
    fb: str = Field(description="The food and drink minimum the hotel asked for")
    meeting: str = Field(description="What the hotel charges for meeting space")
    notes: str = Field(description="Notes about the reply")
    reply: str = Field(description="The hotel's reply, pasted in as received")
    contact: Contact = Field(description="The hotel's point of contact for the request; empty until one is recorded")
    history: list[HistoryEntry] = Field(description="What has happened with this hotel, oldest first")
    decide_by: str | None = Field(
        default=None, description="The date (YYYY-MM-DD) the quote must be signed by, as its notes say; None if none"
    )


class DateRange(FrozenModel):
    """One date option for the trip: the arrival and departure days, YYYY-MM-DD, or blank when not set."""

    start: str = Field(pattern=r"^(\d{4}-\d{2}-\d{2})?$", description="The first day, YYYY-MM-DD; blank if not set")
    end: str = Field(pattern=r"^(\d{4}-\d{2}-\d{2})?$", description="The last day, YYYY-MM-DD; blank if not set")


class RateRange(FrozenModel):
    """The nightly room rate the planner is aiming for."""

    low: int = Field(ge=0, description="The low end, in dollars; 0 if not set")
    high: int = Field(ge=0, description="The high end, in dollars; 0 if not set")


class WeekendDay(FrozenModel):
    """One day of a destination's sample weekend."""

    day: str = Field(description="The day's short label, like Fri")
    text: str = Field(description="What the group would do that day")


class Destination(FrozenModel):
    """One destination being compared, with the planner's own write-up of it."""

    name: str = Field(description="The short name the pages show, like Lake Tahoe")
    match: str = Field(description="How the research names this region: the start of its region name")
    fit: Literal["good", "", "out"] = Field(description="How well it fits: good, borderline (blank) or out")
    fit_label: str = Field(description="The fit in words, like 'Fits (Feb 26-28 only)'")
    verdict: str = Field(description="One or two sentences on the destination")
    watch: str = Field(description="The one thing to watch out for")
    feel: str = Field(description="The feel in a few words")
    weather: str = Field(description="The weather expected on the trip dates")
    weekend: list[WeekendDay] = Field(description="A sample weekend, one entry per day")


class Settings(FrozenModel):
    """What the trip is. A new planner starts with all of it blank; the pages fill in from it."""

    organization: str = Field(description="Who the trip is for, like the company name")
    event_title: str = Field(description="The trip's name, like 'Offsite 2027'")
    option1: DateRange = Field(description="The first date option")
    option2: DateRange = Field(description="The second date option; blank if there is only one")
    rooms: int = Field(ge=0, description="How many rooms the group needs each night")
    replies_due: str = Field(pattern=r"^(\d{4}-\d{2}-\d{2})?$", description="When hotel replies are due, YYYY-MM-DD")
    target_rate: RateRange = Field(description="The nightly rate the planner is aiming for")
    home_airport: str = Field(description="The airport code most of the group flies from, like SFO")
    max_travel_hours: float = Field(ge=0, description="The longest door-to-door trip that still fits; 0 if no limit")
    organizer_name: str = Field(description="The planner's name, signed at the end of the RFP email")
    destinations: list[Destination] = Field(description="The destinations being compared, in the order shown")


class EmailTemplate(FrozenModel):
    """The RFP email every hotel gets; [hotel] becomes each hotel's name."""

    subject: str = Field(description="The email's subject line")
    body: str = Field(description="The email's text")


class TrackerResponse(FrozenModel):
    """Everything the tracker shows."""

    hotels: list[HotelRecord] = Field(description="Every researched hotel, grouped by region")
    regions: dict[str, dict[str, Any]] = Field(description="Each region's researched facts: flights, weather, risks")
    template: EmailTemplate = Field(description="The RFP email template")
    today: str = Field(description="Today's date, YYYY-MM-DD")
    research_problems: list[str] = Field(
        description="Research records that could not be read and are left out of the list; empty when all were read"
    )
    viewer_is_owner: bool = Field(
        description="Whether the requester is the workspace's owner; the page offers editing (a hotel's reply, the "
        "email template) to the owner only, and the save routes refuse everyone else"
    )
    viewer_sees_tracker: bool = Field(
        description="Whether the requester may see the tracker: the owner and the events team. Everyone else gets the "
        "overview and summary only, with each hotel's contact, notes, reply, fees, history and the template left blank"
    )
    events_team: list[str] = Field(
        description="The emails of the events team, who may see the tracker; sent to the owner only, empty for others"
    )
    archived_regions: list[str] = Field(
        description="Destinations set aside: still listed in the tracker under Archived, left out of the overview and "
        "summary"
    )
    settings: Settings = Field(description="What the trip is: dates, rooms, budget, home airport and destinations")


class ArchivedRegions(FrozenModel):
    """The destinations set aside: kept in the tracker, left out of the overview and summary."""

    regions: list[str] = Field(description="The archived destinations' region names, as the research names them")


class EventsTeam(FrozenModel):
    """Who is on the events team: the people besides the owner who may see the tracker."""

    emails: list[str] = Field(description="Their email addresses, as they sign in")


class HotelUpdate(FrozenModel):
    """A save of what has been recorded about one hotel."""

    status: Literal["not_sent", "sent", "replied", "declined", "skip"] = Field(description="Where the RFP stands")
    q1: Quote = Field(description="The quote for the trip's first date option")
    q2: Quote = Field(description="The quote for the trip's second date option")
    fb: str = Field(description="The food and drink minimum the hotel asked for")
    meeting: str = Field(description="What the hotel charges for meeting space")
    notes: str = Field(description="Notes about the reply")
    reply: str = Field(description="The hotel's reply, pasted in as received")
    contact: Contact | None = Field(
        default=None,
        description="The hotel's point of contact for the request; leave it out to keep the one already saved",
    )


# What every route exchanges, which the app's API document publishes and every parse and answer
# is checked against (build-app skill, "The app describes its own API"): a route that reads or
# answers JSON names its pydantic models here and uses ``parse_request_body`` and
# ``model_response``; a page, a file or a stream is declared schemaless with the reason.
ROUTE_TABLE: RouteTable = {
    ("GET", "/"): SchemalessRoute(reason="the app's page"),
    ("GET", "/_static/{basename}"): SchemalessRoute(reason="a browser-side module the shell builds"),
    ("GET", "/overview"): SchemalessRoute(reason="the location overview page"),
    ("GET", "/summary"): SchemalessRoute(reason="the one-screen summary page"),
    ("GET", "/assets/{basename}"): SchemalessRoute(reason="a stylesheet, script or font the pages load"),
    ("GET", "/health"): RouteModels(response_model=HealthResponse),
    ("GET", "/api/tracker"): RouteModels(response_model=TrackerResponse),
    ("PUT", "/api/hotels/{hid}"): RouteModels(request_model=HotelUpdate, response_model=HotelRecord),
    ("PUT", "/api/template"): RouteModels(request_model=EmailTemplate, response_model=EmailTemplate),
    ("PUT", "/api/events-team"): RouteModels(request_model=EventsTeam, response_model=EventsTeam),
    ("PUT", "/api/archived-regions"): RouteModels(request_model=ArchivedRegions, response_model=ArchivedRegions),
    ("GET", "/settings"): SchemalessRoute(reason="the trip settings page"),
    ("PUT", "/api/settings"): RouteModels(request_model=Settings, response_model=Settings),
    ("POST", "/_csp-report"): SchemalessRoute(reason="the browser's report of what the page's policy blocked"),
}

app = Flask("offsite_planner", static_folder=None)
# Ahead of every other hook: refuse a page of another origin, and a request with no identity header unless it comes
# from loopback under a loopback Host (app_schema.request_guard).
install_request_guard(app, exempt_rules=frozenset())
# The app describes its own API: an OpenAPI document of every route below, served at the
# manifest's api_schema_path.
register_api_schema_route(
    app, DEFAULT_API_SCHEMA_PATH, title='Offsite Planner', description='Plan a team offsite: compare destinations and hotels, send RFP emails yourself, and track hotel replies and quotes.', route_table=ROUTE_TABLE
)


@app.before_request
def read_requester() -> None:
    """Who is asking: the owner, or someone the workspace was shared with. A header that does not parse answers 400."""
    g.identity = parse_identity_header(request.headers.get(IDENTITY_HEADER))


def _identity() -> RequestIdentity:
    return g.identity


def _requester_key() -> str:
    return str(participant_key_of(_identity()))


CHANGE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
UNLOGGED_RULES = frozenset({"/_csp-report"})


@app.after_request
def log_change(response: Response) -> Response:
    """Note who made each change that went through, in the access log under DATA_DIR."""
    rule = request.url_rule.rule if request.url_rule is not None else None
    if request.method in CHANGE_METHODS and response.status_code < 400 and rule and rule not in UNLOGGED_RULES:
        identity = _identity()
        record_change(DATA_DIR, {
            "participant": _requester_key(), "owner": is_owner_participant(identity),
            "name": identity.email or identity.agent_name or "",
            "method": request.method, "route": rule, "path": request.path, "status": response.status_code,
        })
    return response


@app.after_request
def add_content_security_policy(response: Response) -> Response:
    if response.mimetype == "text/html":
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    return response


ASSETS_DIR = Path(__file__).parent / "assets"
ASSET_TYPES = {".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2"}


def _viewer_sees_tracker() -> bool:
    """The owner and the events team see the tracker; everyone else the overview and summary only."""
    identity = _identity()
    if is_owner_participant(identity):
        return True
    email = (identity.email or "").strip().lower()
    return bool(email) and email in store.load_state(DATA_DIR)["events_team"]


# The tracker link in each page's header, which a viewer who may not see the tracker never gets.
TRACKER_LINK_PATTERN = re.compile(r'\s*<a class="tracker-link[^"]*"[^>]*>[^<]*</a>')


def _page(name: str) -> Response:
    html = (ASSETS_DIR / name).read_text().replace("<!--SHELL-->", SHELL_PAGE_SCRIPT)
    if not _viewer_sees_tracker():
        html = TRACKER_LINK_PATTERN.sub("", html)
    return Response(html, mimetype="text/html")


@app.route("/")
def index() -> Response:
    """The RFP tracker page; anyone not on the events team is sent to the summary instead."""
    if not _viewer_sees_tracker():
        return Response(status=302, headers={"Location": "/summary"})
    return _page("tracker.html")


@app.route("/settings")
def settings_page() -> Response:
    """The trip settings page: dates, rooms, budget, home airport and destinations. The owner's alone."""
    if not is_owner_participant(_identity()):
        return Response(status=302, headers={"Location": "/"})
    return _page("settings.html")


@app.route("/overview")
def overview() -> Response:
    """The location overview page: each destination's experience, weather, travel, costs and top hotels."""
    return _page("overview.html")


@app.route("/summary")
def summary() -> Response:
    """The summary page: the plan on one screen -- key dates, the quotes in so far, and one line per destination."""
    return _page("summary.html")


@app.route("/assets/<basename>")
def asset(basename: str) -> Response:
    """A stylesheet, script or font the pages load."""
    path = ASSETS_DIR / basename
    if "/" in basename or path.suffix not in ASSET_TYPES or not path.is_file():
        abort(404)
    return send_file(path.absolute(), mimetype=ASSET_TYPES[path.suffix])


@app.route("/_csp-report", methods=["POST"])
def content_security_policy_report() -> Response:
    """Where the browser reports what the page's security policy blocked."""
    body = request.get_json(force=True, silent=True)
    report = body.get("csp-report") if isinstance(body, dict) else None
    if not isinstance(report, dict):
        return Response(status=204)
    blocked, page, source, directive, line, sample = (
        str(report.get(key, ""))[:500]
        for key in ("blocked-uri", "document-uri", "source-file", "effective-directive", "line-number", "script-sample")
    )
    # A block caused by a browser extension is the policy doing its job and is not logged.
    if blocked.startswith(BROWSER_EXTENSION_SCHEMES) or source.startswith(BROWSER_EXTENSION_SCHEMES):
        return Response(status=204)
    # An inline script or style is reported as "inline": say where it is and how it starts instead.
    where = f" at {source}:{line}" if source and line else ""
    starting = f" starting {sample!r}" if sample else ""
    remedy = (
        "add its inline_script_source to CONTENT_SECURITY_POLICY if the page needs it"
        if blocked == "inline"
        else "add its origin to CONTENT_SECURITY_POLICY if the page needs it"
    )
    logger.error(
        "Content-Security-Policy blocked {!r} on {!r} ({}){}{}; {}", blocked, page, directive, where, starting, remedy
    )
    return Response(status=204)


@app.route("/_static/<basename>")
def shell_module(basename: str) -> Response:
    """One of the two browser-side modules the workspace shell builds and every app serves from its own origin."""
    # The two shell-built modules and nothing else: a name that is not one of
    # them is a 404, so this route can never read outside that directory.
    if basename not in SHELL_STATIC_MODULE_NAMES:
        abort(404)
    module_path = SHELL_STATIC_MODULES_DIR / basename
    if not module_path.is_file():
        abort(404)
    # Flask resolves a relative path against the app's own directory, not the cwd.
    return send_file(module_path.absolute(), mimetype="text/javascript")


# What a viewer who may not see the tracker never gets about a hotel: who to contact, the notes, the reply as
# received, the fees asked and the history. The quotes, the status and the decide-by date stay.
PRIVATE_TRACKING: dict[str, Any] = {"fb": "", "meeting": "", "notes": "", "reply": "", "contact": {}, "history": []}


def _hotel_record(
    hotel: dict[str, Any], tracking: dict[str, Any], today: date, trip_start: str, private: bool = True
) -> HotelRecord:
    shown: dict[str, Any] = tracking if private else {**tracking, **PRIVATE_TRACKING}
    return HotelRecord(
        id=hotel["id"],
        research=hotel,
        display_status=store.display_status(tracking, today),
        decide_by=store.decide_by(tracking.get("notes", ""), trip_start),
        **{key: value for key, value in shown.items()},
    )


@app.route("/api/tracker")
def tracker() -> Response:
    """Every hotel with what has been recorded about it, each region's facts, and the email template."""
    today = date.today()
    state = store.load_state(DATA_DIR)
    settings = store.settings_of(state)
    hotels, regions, problems = store.load_research(settings["destinations"])
    sees_tracker = _viewer_sees_tracker()
    is_owner = is_owner_participant(_identity())
    template = state.get("template") or store.default_template(settings)
    start = settings["option1"]["start"]
    return model_response(
        TrackerResponse(
            hotels=[_hotel_record(h, store.tracking_for(state, h["id"]), today, start, sees_tracker) for h in hotels],
            regions=regions,
            template=EmailTemplate(**template) if sees_tracker else EmailTemplate(subject="", body=""),
            today=today.isoformat(),
            research_problems=problems,
            viewer_is_owner=is_owner,
            viewer_sees_tracker=sees_tracker,
            events_team=state["events_team"] if is_owner else [],
            archived_regions=state["archived_regions"],
            settings=Settings(**settings),
        )
    )


# People the workspace is shared with (leadership) get a read-only view: every save is the owner's alone.
READ_ONLY_DETAIL = "This is a read-only view. Only the workspace owner can make changes."


@app.route("/api/hotels/<hid>", methods=["PUT"])
def save_hotel(hid: str) -> Response:
    """Save the status, quotes and reply recorded for one hotel. Only the workspace owner may save."""
    if not is_owner_participant(_identity()):
        return error_response(READ_ONLY_DETAIL, 403)
    body = parse_request_body(HotelUpdate)
    settings = store.settings_of(store.load_state(DATA_DIR))
    hotels, _, _ = store.load_research(settings["destinations"])
    hotel = next((h for h in hotels if h["id"] == hid), None)
    if hotel is None:
        return error_response(f"No hotel with id {hid!r}", 404)
    today = date.today()
    changes = body.model_dump(mode="json")
    # A page loaded before contacts existed sends none; its save must not erase the one on record.
    if body.contact is None:
        del changes["contact"]
    tracking = store.update_hotel(DATA_DIR, hid, changes, today, by=_requester_key())
    return model_response(_hotel_record(hotel, tracking, today, settings["option1"]["start"]))


@app.route("/api/template", methods=["PUT"])
def save_template() -> Response:
    """Save the RFP email template. Only the workspace owner may save."""
    if not is_owner_participant(_identity()):
        return error_response(READ_ONLY_DETAIL, 403)
    body = parse_request_body(EmailTemplate)
    return model_response(EmailTemplate(**store.update_template(DATA_DIR, body.subject, body.body)))


@app.route("/api/events-team", methods=["PUT"])
def save_events_team() -> Response:
    """Save who is on the events team, the people besides the owner who may see the tracker. Only the owner may save."""
    if not is_owner_participant(_identity()):
        return error_response(READ_ONLY_DETAIL, 403)
    body = parse_request_body(EventsTeam)
    bad = [e for e in body.emails if e.strip() and not EMAIL_PATTERN.fullmatch(e.strip())]
    if bad:
        return error_response(f"Not an email address: {', '.join(bad)}", 400)
    return model_response(EventsTeam(emails=store.update_events_team(DATA_DIR, body.emails)))


@app.route("/api/archived-regions", methods=["PUT"])
def save_archived_regions() -> Response:
    """Save which destinations are archived (kept in the tracker, left out of the overview and summary). Owner only."""
    if not is_owner_participant(_identity()):
        return error_response(READ_ONLY_DETAIL, 403)
    body = parse_request_body(ArchivedRegions)
    _, regions, _ = store.load_research(store.settings_of(store.load_state(DATA_DIR))["destinations"])
    unknown = [r for r in body.regions if r.strip() and r.strip() not in regions]
    if unknown:
        return error_response(f"No destination named {', '.join(map(repr, unknown))}", 400)
    return model_response(ArchivedRegions(regions=store.update_archived_regions(DATA_DIR, body.regions)))


@app.route("/api/settings", methods=["PUT"])
def save_settings() -> Response:
    """Save what the trip is: dates, rooms, budget, home airport and destinations. Only the workspace owner may save."""
    if not is_owner_participant(_identity()):
        return error_response(READ_ONLY_DETAIL, 403)
    body = parse_request_body(Settings)
    for label, option in (("The first date option", body.option1), ("The second date option", body.option2)):
        if bool(option.start) != bool(option.end):
            return error_response(f"{label} needs both a first and a last day, or neither.", 400)
        if option.start and option.end <= option.start:
            return error_response(f"{label} ends on or before it starts.", 400)
    names = [d.name.strip() for d in body.destinations]
    if any(not n for n in names) or len(set(names)) != len(names):
        return error_response("Every destination needs a name, and no two can share one.", 400)
    return model_response(Settings(**store.update_settings(DATA_DIR, body.model_dump(mode="json"))))


EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@app.route("/health")
def health() -> Response:
    """Whether the app is up."""
    return model_response(HealthResponse(status="ok"))


def main() -> None:
    setup_logging()
    run_simple(
        "127.0.0.1", PORT, app, threaded=True, use_reloader=False, use_debugger=False
    )


if __name__ == "__main__":
    main()
