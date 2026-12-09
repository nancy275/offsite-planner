// The trip as the planner set it up on the Settings page: who it is for, the date options, rooms, budget, home
// airport and destinations. Every page loads this first and calls setTrip() with the settings /api/tracker returns;
// nothing about a particular trip is written into the pages themselves.
let TRIP = null;
let ROOMS = 0;
let NIGHTS = 0;
let STAY_NOTE = "";

const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function parseDay(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

// "2026-12-11" -> "Fri, Dec 11".
function dayLabel(iso) {
  const d = parseDay(iso);
  return `${WEEKDAY[d.getDay()]}, ${MONTH[d.getMonth()]} ${d.getDate()}`;
}

const optionSet = (o) => Boolean(o?.start && o?.end);

// {start: "2027-02-26", end: "2027-02-28"} -> "Feb 26-28" ("Feb 26-Mar 1" across a month).
function rangeShort(o) {
  const a = parseDay(o.start), b = parseDay(o.end);
  return a.getMonth() === b.getMonth()
    ? `${MONTH[a.getMonth()]} ${a.getDate()}-${b.getDate()}`
    : `${MONTH[a.getMonth()]} ${a.getDate()}-${MONTH[b.getMonth()]} ${b.getDate()}`;
}

// -> "Fri, Feb 26 - Sun, Feb 28, 2027".
const rangeLong = (o) => `${dayLabel(o.start)} - ${dayLabel(o.end)}, ${parseDay(o.end).getFullYear()}`;

const nightsOf = (o) => Math.round((parseDay(o.end) - parseDay(o.start)) / 86400000);

// The label for date option 1 or 2: its dates once set, else "Option 1".
function optionLabel(n) {
  const o = TRIP?.[`option${n}`];
  return optionSet(o) ? rangeShort(o) : `Option ${n}`;
}

const tripOptions = () => [TRIP?.option1, TRIP?.option2].filter(optionSet);
// Whether the planner has said enough about the trip for the pages to be about it.
const tripIsSetUp = () => Boolean(TRIP && tripOptions().length && TRIP.rooms && TRIP.destinations.length);
const homeAirport = () => TRIP?.home_airport || "home";

// The header and footer lines every page shows, from the settings; a part not set yet is left out.
function tripLines() {
  const t = TRIP || {};
  const options = tripOptions();
  const year = options.length ? `, ${parseDay(options[options.length - 1].end).getFullYear()}` : "";
  const dates = options.length ? options.map(rangeShort).join(" or ") + year : "Dates not set";
  const rooms = t.rooms ? `${t.rooms} rooms` : "";
  const due = t.replies_due ? `replies due ${dayLabel(t.replies_due)}` : "";
  const reach = t.max_travel_hours && t.home_airport ? `${t.max_travel_hours} hrs or less from ${t.home_airport}` : "";
  const low = t.target_rate?.low, high = t.target_rate?.high;
  const name = [t.organization, t.event_title].filter(Boolean).join(" ");
  return {
    brand: t.organization && t.event_title ? `${t.organization} [${t.event_title}]` : name || "Offsite planner",
    title: name || "Offsite planner",
    status: [dates, rooms, due].filter(Boolean).join(" · "),
    reach: [dates, rooms, reach].filter(Boolean).join(" · "),
    target: low ? `$${low}${high && high !== low ? `–${high}` : ""} / night` : "Not set",
    target_total: low && ROOMS && NIGHTS ? `${kMoney(low * ROOMS * NIGHTS)}–${kMoney((high || low) * ROOMS * NIGHTS).slice(1)}` : "–",
    stay: ROOMS && NIGHTS ? `${ROOMS} rooms x ${NIGHTS} nights` : "rooms x nights",
    option1: optionLabel(1),
    option2: optionLabel(2),
    // Under the tracker's "Option 1" heading: the dates, or nothing until they are set.
    option1_dates: optionSet(t.option1) ? rangeShort(t.option1) : "",
    option2_dates: optionSet(t.option2) ? rangeShort(t.option2) : "",
    footer: name ? `[${name}]` : "",
  };
}

function setTrip(settings) {
  TRIP = settings;
  ROOMS = Number(settings.rooms) || 0;
  const first = tripOptions()[0];
  NIGHTS = first ? nightsOf(first) : 0;
  STAY_NOTE = ROOMS && NIGHTS ? `${ROOMS} rooms x ${NIGHTS} nights, before taxes and fees` : "";
  const lines = tripLines();
  for (const el of document.querySelectorAll("[data-trip]")) el.textContent = lines[el.dataset.trip] ?? "";
  // A page title reads "<trip> - <page>".
  const page = document.body.dataset.page;
  if (page) document.title = `${lines.title} - ${page}`;
}

// The destinations as the overview and summary show them, in the planner's order: each one's write-up from the
// settings, then any region the research has that the settings do not, with no write-up yet.
function buildStory(settings, regions) {
  const story = settings.destinations.map((d) => ({
    region: d.name, fit: d.fit, fitLabel: d.fit_label || "Not rated yet", verdict: d.verdict, watch: d.watch,
    feel: d.feel, weather: d.weather, weekend: d.weekend.map((w) => [w.day, w.text]),
  }));
  for (const name of Object.keys(regions || {})) {
    if (!story.some((s) => s.region === name)) {
      story.push({ region: name, fit: "", fitLabel: "Not rated yet", verdict: "", watch: "", feel: "", weather: "", weekend: [] });
    }
  }
  return story;
}
