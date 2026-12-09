// RFP tracker: hotels come from the research files; status, quotes and replies are saved by the app.
// The destinations in the planner's order (from the settings, then any the research adds); set when the data loads.
let REGIONS = [];
const STATUS_LABEL = { not_sent: "Not sent", sent: "Sent", follow_up: "Follow-up due", replied: "Replied", declined: "Declined", skip: "Not contacting" };
const EDITABLE_STATUSES = ["not_sent", "sent", "replied", "declined", "skip"];

let template = { subject: "", body: "" };
let hotels = [];
let REGION_INFO = {};
let viewerIsOwner = true;
// Destinations set aside: their hotels stay here under the Archived chip, out of the overview and summary.
let archived = [];
const ARCHIVED = "Archived";
const activeRegions = () => REGIONS.filter((r) => !archived.includes(r));
// The regions the list shows: the one picked, the archived ones, or every active one.
function shownRegions() {
  if (regionFilter === ARCHIVED) return REGIONS.filter((r) => archived.includes(r));
  return regionFilter ? [regionFilter] : activeRegions();
}

// One hotel as the page uses it: its researched facts flattened, plus what has been recorded about it.
function toHotel(rec) {
  const r = rec.research, g = r.group_sales || {}, rate = r.est_nightly_rate || {}, t = r.travel_from_sfo || {};
  return {
    ...rec,
    name: r.name, region: r.region, area: r.area, rooms: r.rooms_total, rate_low: rate.low, rate_high: rate.high,
    hours: t.total_hrs, travel: t.notes, email: g.email, email_source: g.email_source, phone: g.phone, form: g.rfp_form_url,
    website: r.website, top: r.top_pick, vibe: r.vibe, family: r.family_friendly, meeting_space: r.meeting_space,
    concerns: r.concerns || [], recognition: r.recognition || [], sources: r.sources || [], transport: r.transport,
  };
}

async function api(method, url, body) {
  const res = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `The save failed (${res.status}).`);
  return data;
}

function showError(message) {
  const el = $("error");
  el.textContent = message ? `${message} Your change was not saved; try again.` : "";
  el.hidden = !message;
}

function showResearchProblems(problems) {
  const el = $("research-problems");
  el.textContent = problems.length ? `Some hotel research could not be read: ${problems.join(" ")}` : "";
  el.hidden = !problems.length;
}

const fmtDate = (iso) => (iso ? new Date(iso + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "");

const money = (h) => (h.rate_low ? `$${esc(h.rate_low)}-${esc(h.rate_high)}` : "rate unknown");
// The usual nightly rate with the weekend's estimated room total beside it.
const rateWithTotal = (h) => {
  const total = totalLabel(h.rate_low, h.rate_high);
  return `${money(h)}/night${total ? ` <span class="est-total" title="${STAY_NOTE}">(${total})</span>` : ""}`;
};
// A quoted nightly rate with its estimated total.
const quotedRate = (rate) => {
  const total = quotedTotal(rate);
  return `$${esc(bareRate(rate))}/night${total ? ` <span class="est-total" title="${STAY_NOTE}">(${total})</span>` : ""}`;
};
function flags(h) {
  const out = [];
  if (h.top) out.push(`<span class="flag top">Top pick</span>`);
  const maxHours = TRIP?.max_travel_hours, budget = TRIP?.target_rate?.high;
  if (maxHours && h.hours > maxHours) out.push(`<span class="flag warn">[Over ${esc(maxHours)} hrs]</span>`);
  if (budget && h.rate_low && h.rate_low > budget) out.push(`<span class="flag warn">[Over budget]</span>`);
  else if (budget && h.rate_high && h.rate_high > budget) out.push(`<span class="flag soft">[Needs discount]</span>`);
  return out.join(" ");
}

// The overview links here with ?region=<name> to open the tracker on one region (or ?region=Archived for the archived
// ones); an unknown name shows them all.
const askedRegion = new URLSearchParams(location.search).get("region");
let regionFilter = "";
let statusFilter = "";
let selectedId = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const emailName = (h) => h.name.split(" (")[0].split(",")[0];
const filled = (text, h) => text.replaceAll("[hotel]", emailName(h));

function renderCounts() {
  // The counts are for the destinations still in play; archived ones are left out.
  const active = hotels.filter((h) => !archived.includes(h.region));
  const n = (st) => active.filter((h) => h.display_status === st).length;
  const sentTotal = active.filter((h) => !["not_sent", "skip"].includes(h.status)).length;
  $("exploring").textContent = activeRegions().length ? `[Currently exploring: ${activeRegions().join(" / ")}]` : "";
  $("counts").innerHTML = [
    [active.length, "Hotels"], [n("not_sent"), "Not sent"], [sentTotal, "Sent"],
    [n("follow_up"), "Follow-up due"], [n("replied"), "Replied"], [n("declined"), "Declined"],
  ].map(([v, l]) => `<div class="count">${l} <b>${v}</b></div>`).join("");
}

function renderChips() {
  const chip = (r, label) => `<button class="chip ${r === regionFilter ? "on" : ""}" data-region="${esc(r)}">${esc(label)}</button>`;
  $("region-chips").innerHTML = ["", ...activeRegions()].map((r) => chip(r, r || "All regions")).join("")
    + (archived.length ? chip(ARCHIVED, `${ARCHIVED} (${archived.length})`) : "");
}

function quoteCell(q) {
  if (!q || (!q.avail && !q.rate && !q.rooms)) return `<span class="na">&mdash;</span>`;
  if (q.avail === "No") return `<span class="na">Not available</span>`;
  const total = q.rate ? quotedTotal(q.rate) : "";
  return `${q.rate ? `$${esc(bareRate(q.rate))}/night` : "Rate not given"}${total ? `<span class="est-total" title="${STAY_NOTE}">${total}</span>` : ""}<div class="hmeta">${q.rooms ? `${esc(q.rooms)} rooms` : ""}${q.avail === "Partial" ? " (partial)" : ""}</div>`;
}

function renderRows() {
  const rows = [];
  for (const region of shownRegions()) {
    const list = hotels.filter((h) => h.region === region && (!statusFilter || h.display_status === statusFilter));
    if (!list.length) continue;
    const isArchived = archived.includes(region);
    const toggle = viewerIsOwner
      ? `<button class="ghost small archive-toggle" data-act="${isArchived ? "restore" : "archive"}" data-region="${esc(region)}">${isArchived ? "Restore" : "Archive"}</button>`
      : "";
    rows.push(`<tr class="region-head${isArchived ? " archived" : ""}" id="region-${esc(region.toLowerCase().replace(/[^a-z0-9]+/g, "-"))}"><td colspan="6">${esc(region)}${isArchived ? ` <span class="archived-tag">Archived</span>` : ""}${toggle}<span class="flight-line">${flightLine(region)}</span></td></tr>`);
    for (const h of list) {
      rows.push(`<tr class="hotel${h.id === selectedId ? " selected" : ""}${h.top ? " top-pick" : ""}" id="hotel-${h.id}" data-id="${h.id}">
        <td><div class="hname">${esc(h.name)}</div><div class="hmeta">${esc(h.area)} &middot; ${esc(h.rooms ?? "?")} rooms &middot; ${rateWithTotal(h)} &middot; ${esc(h.hours ?? "?")} hrs from ${esc(homeAirport())}${airportLine(h)}</div><div class="flags">${flags(h)}${h.website ? `<a class="site-link" href="${esc(h.website)}" target="_blank" rel="noopener">Website &#8599;</a>` : ""}</div></td>
        <td class="contact">${h.contact?.name ? `<div class="who">${esc(h.contact.name)}</div>` : ""}${h.contact?.email ? esc(h.contact.email) : h.email ? esc(h.email) : h.form ? `<span class="form">Web form only</span>` : `<span class="form">Phone only</span>`}</td>
        <td><span class="pill ${h.display_status}">${STATUS_LABEL[h.display_status]}</span>${h.sent_on ? `<div class="hmeta">Sent ${fmtDate(h.sent_on)}</div>` : ""}</td>
        <td class="quote">${quoteCell(h.q1)}</td>
        <td class="quote">${quoteCell(h.q2)}</td>
        <td>${h.id === selectedId ? `<span class="viewing">Viewing &rarr;</span>` : `<button class="ghost small">Open</button>`}</td>
      </tr>`);
    }
  }
  const empty = hotels.length
    ? "No hotels match these filters."
    : "No hotels yet. Once your agent researches hotels for your destinations, they appear here to email and track.";
  $("rows").innerHTML = rows.join("") || `<tr><td colspan="6" class="hmeta" id="no-hotels">${empty}</td></tr>`;
}

function gmailLink(h) {
  const p = new URLSearchParams({ view: "cm", fs: "1", to: h.email, su: filled(template.subject, h), body: filled(template.body, h) });
  return `https://mail.google.com/mail/?${p}`;
}
function mailtoLink(h) {
  return `mailto:${h.email}?subject=${encodeURIComponent(filled(template.subject, h))}&body=${encodeURIComponent(filled(template.body, h))}`;
}

function sendSection(h) {
  const sendButtons = h.email
    ? `<a href="${esc(gmailLink(h))}" target="_blank" rel="noopener"><button>Open in Gmail</button></a>
       <a href="${esc(mailtoLink(h))}"><button class="ghost">Open in my mail app</button></a>`
    : h.form ? `<a href="${esc(h.form)}" target="_blank" rel="noopener"><button>Open their RFP form</button></a>` : `<span class="hmeta">No email or form published${h.phone ? `. Call ${esc(h.phone)}` : ""}.</span>`;
  const markLabel = h.email ? "Mark as sent" : "Mark as submitted";
  return `<h3>${h.email ? "Email" : h.form ? "No email published, so use their form (paste this text in)" : "No email published"}</h3>
    <div class="email-preview"><div class="subj">${esc(filled(template.subject, h))}</div>${esc(filled(template.body, h))}</div>
    <div class="actions">${sendButtons}
      <button class="ghost" data-act="copy">Copy text</button>
      ${h.status === "not_sent" ? `<button class="ghost" data-act="mark-sent">${markLabel}</button>` : ""}
    </div>`;
}

function optFields(key, label, q) {
  q = q || {};
  const sel = (v) => (q.avail === v ? "selected" : "");
  return `<div class="full"><b>${label}</b></div>
    <label>Available<select data-f="${key}.avail"><option></option><option ${sel("Yes")}>Yes</option><option ${sel("Partial")}>Partial</option><option ${sel("No")}>No</option></select></label>
    <label>Rooms offered<input data-f="${key}.rooms" value="${esc(q.rooms)}"></label>
    <label>Nightly rate ($)<input data-f="${key}.rate" value="${esc(q.rate)}"></label><label></label>`;
}

function airportLine(h) {
  const t = h.transport;
  if (!t || !t.drive_mins) return "";
  return ` &middot; ${esc(t.drive_mins)} min drive from ${esc(t.airport)}`;
}

function flightLine(region) {
  const f = REGION_INFO[region]?.flights;
  if (!f?.airports?.length) return "";
  const short = f.airports.map((a) => `Fly ${esc(homeAirport())} to ${esc(a.code)}, ${esc(a.flight_time_hrs ?? "?")} hr, ${esc((a.airlines_nonstop_from_sfo || []).join(", ") || "no nonstops")}`).join(" &nbsp;|&nbsp; ");
  const detail = f.airports.map((a) => `<li><b>${esc(a.code)} ${esc(a.name || "")}</b>: ${esc(a.approx_daily_nonstops || "")}${a.typical_fare_roundtrip ? `. Fares: ${esc(a.typical_fare_roundtrip)}` : ""}${a.notes ? `. ${esc(a.notes)}` : ""}</li>`).join("");
  return `${short}<details class="flight-more"><summary>Flight and group travel details</summary><ul>${detail}</ul>${f.group_tips ? `<p>${esc(f.group_tips)}</p>` : ""}</details>`;
}

function travelSection(h) {
  const t = h.transport;
  if (!t) return `<h3>Getting there and around</h3><p class="hmeta">Travel details are still being researched.</p>`;
  const g = t.getting_around || {};
  const opts = (t.options || []).map((o) => `<tr><td><b>${esc(o.mode)}</b>${o.notes ? `<div class="hmeta">${esc(o.notes)}</div>` : ""}</td><td>${o.time_mins ? `${esc(o.time_mins)} min` : ""}</td><td>${esc(o.cost_estimate || "")}</td></tr>`).join("");
  const fact = (label, v) => (v ? `<p><b>${label}:</b> ${esc(v)}</p>` : "");
  return `<h3>Getting there and around</h3>
    <p>${esc(t.airport)} airport &middot; ${esc(t.drive_miles ?? "?")} miles &middot; about ${esc(t.drive_mins ?? "?")} min drive${t.drive_mins_bad_weather_or_traffic ? ` (${esc(t.drive_mins_bad_weather_or_traffic)} min in bad weather or traffic)` : ""}</p>
    ${opts ? `<table class="transport"><thead><tr><th>From the airport</th><th>Time</th><th>Cost</th></tr></thead><tbody>${opts}</tbody></table>` : ""}
    <div class="around">
      ${fact("Need a car?", g.car_needed)}
      ${fact("Walkable", g.walkable)}
      ${fact("Nearest town", [g.nearest_town, g.distance_to_town].filter(Boolean).join(", "))}
      ${fact("Shuttles", g.on_site_or_local_shuttle)}
      ${fact("Getting to activities", g.ski_or_activity_transport || g.activity_transport)}
      ${fact("Parking", g.parking_per_night)}
    </div>
    ${(t.sources || []).length ? `<details class="about"><summary>Travel sources</summary><ul class="sources">${t.sources.map((u) => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60))}</a></li>`).join("")}</ul></details>` : ""}`;
}

function aboutSection(h) {
  const list = (xs) => xs.map((x) => `<li>${esc(x)}</li>`).join("");
  const links = (xs) => xs.map((u) => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60))}</a></li>`).join("");
  return `<details class="about"><summary>About this hotel</summary>
    <p>${esc(h.vibe)}</p>
    ${h.website ? `<p><a href="${esc(h.website)}" target="_blank" rel="noopener">Hotel website</a>${h.phone ? ` &middot; ${esc(h.phone)}` : ""}</p>` : ""}
    <p><b>Families:</b> ${esc(h.family)}</p>
    <p><b>Meeting space:</b> ${esc(h.meeting_space)}</p>
    <p><b>Getting there:</b> ${esc(h.travel)}</p>
    ${h.recognition.length ? `<p><b>Recognized by:</b> ${h.recognition.map((r) => r.url ? `<a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)}</a>` : esc(r.name)).join(", ")}</p>` : ""}
    ${h.concerns.length ? `<p><b>Watch out for:</b></p><ul>${list(h.concerns)}</ul>` : ""}
    ${h.email ? `<p class="hmeta">Where the email came from: ${esc(h.email_source)}</p>` : ""}
    <p><b>Sources</b></p><ul class="sources">${links(h.sources)}</ul>
    <details class="raw"><summary>Research record as saved${h.research.research_file ? ` (${esc(h.research.research_file)})` : ""}</summary><pre>${esc(JSON.stringify(h.research, null, 2))}</pre></details>
  </details>`;
}

function editSection(h) {
  return `${sendSection(h)}
    <h3>Their reply</h3>
    <div class="fields">
      <label class="full">Status<select data-f="status">${EDITABLE_STATUSES.map((k) => `<option value="${k}" ${k === h.status ? "selected" : ""}>${STATUS_LABEL[k]}</option>`).join("")}</select></label>
      ${optFields("q1", `Option 1: ${optionLabel(1)}`, h.q1)}
      ${optFields("q2", `Option 2: ${optionLabel(2)}`, h.q2)}
      <label>Food &amp; drink minimum<input data-f="fb" value="${esc(h.fb)}"></label>
      <label>Meeting space cost<input data-f="meeting" value="${esc(h.meeting)}"></label>
      <label class="full">Notes<textarea rows="6" data-f="notes">${esc(h.notes)}</textarea></label>
      <div class="full"><b>Point of contact</b></div>
      <label>Name<input data-f="contact.name" value="${esc(h.contact?.name)}"></label>
      <label>Title<input data-f="contact.title" value="${esc(h.contact?.title)}"></label>
      <label>Email<input data-f="contact.email" value="${esc(h.contact?.email)}"></label>
      <label>Phone<input data-f="contact.phone" value="${esc(h.contact?.phone)}"></label>
      <label class="full">Paste their reply<textarea rows="4" data-f="reply" placeholder="Paste the hotel's email here so it's kept with the quote">${esc(h.reply)}</textarea></label>
    </div>
    <div class="actions"><button data-act="save">Save</button><span class="saved hmeta" id="saved-note"></span></div>`;
}

// What a visitor sees in place of the form: the same facts, nothing to change.
function replySummary(h) {
  const quote = (label, q) => `<p><b>${label}:</b> ${q && (q.avail || q.rate || q.rooms)
    ? `${esc(q.avail || "Availability not given")}${q.rooms ? `, ${esc(q.rooms)} rooms` : ""}${q.rate ? `, ${quotedRate(q.rate)}` : ""}`
    : "No quote yet"}</p>`;
  const fact = (label, v) => (v ? `<p><b>${label}:</b> ${esc(v)}</p>` : "");
  return `<h3>Where the request stands</h3>
    <div class="around read-only-reply">
      <p><span class="pill ${h.display_status}">${STATUS_LABEL[h.display_status]}</span>${h.sent_on ? ` &nbsp;Sent ${fmtDate(h.sent_on)}` : ""}</p>
      ${quote(optionLabel(1), h.q1)}
      ${quote(optionLabel(2), h.q2)}
      ${fact("Food & drink minimum", h.fb)}
      ${fact("Meeting space cost", h.meeting)}
      ${h.notes ? `<p class="notes-text"><b>Notes:</b> ${esc(h.notes)}</p>` : ""}
      ${h.reply ? `<details class="about"><summary>The hotel's reply</summary><div class="email-preview">${esc(h.reply)}</div></details>` : ""}
    </div>`;
}

// The hotels the list is showing right now, in the order it shows them (region by region, filters applied).
function visibleHotels() {
  return shownRegions()
    .flatMap((r) => hotels.filter((h) => h.region === r && (!statusFilter || h.display_status === statusFilter)));
}

// The bar across the top of an open hotel: the way back to the list, where this hotel sits in it, and the neighbours.
function panelNav(h) {
  const list = visibleHotels();
  const at = list.findIndex((x) => x.id === h.id);
  const position = at >= 0 ? `Hotel ${at + 1} of ${list.length} &middot; ${esc(h.region)}` : esc(h.region);
  return `<div class="panel-nav">
    <button class="ghost small close" data-act="close">&larr; Back to list</button>
    <span class="panel-pos" id="panel-pos">${position}</span>
    <span class="panel-step">
      <button class="ghost small" data-act="prev" ${at > 0 ? "" : "disabled"} aria-label="Previous hotel">&lsaquo; Prev</button>
      <button class="ghost small" data-act="next" ${at >= 0 && at < list.length - 1 ? "" : "disabled"} aria-label="Next hotel">Next &rsaquo;</button>
    </span>
  </div>`;
}

function showRow(id, how) {
  const row = document.getElementById(`hotel-${id}`);
  if (!row) return;
  row.scrollIntoView({ block: how, behavior: "smooth" });
  row.classList.remove("flash");
  void row.offsetWidth;
  row.classList.add("flash");
}

function openHotel(id) {
  selectedId = id;
  renderAll();
  $("panel").scrollTop = 0;
  showRow(id, "nearest");
}

function backToList() {
  const was = selectedId;
  selectedId = null;
  renderAll();
  if (was) showRow(was, "center");
}

// Who to talk to at the hotel: the named person from their reply when there is one, else the group sales
// contact the research found.
function contactSection(h) {
  const c = h.contact || {};
  const mail = (e) => `<a href="mailto:${esc(e)}">${esc(e)}</a>`;
  // The research often lists more than one number with notes ("530-412-7034 (main); 530.584.4018 (events)"):
  // the link dials the first, the text shows them all.
  const dial = (p) => (String(p).match(/\+?\d[\d\s().-]{5,}\d/)?.[0] ?? String(p)).replace(/[^0-9+]/g, "");
  const tel = (p) => `<a href="tel:${esc(dial(p))}">${esc(p)}</a>`;
  if (c.name || c.email || c.phone) {
    return `<div class="contact-card" id="contact-card">
      <h3>Point of contact</h3>
      ${c.name ? `<div class="contact-name">${esc(c.name)}</div>` : ""}
      ${c.title ? `<div class="hmeta">${esc(c.title)}</div>` : ""}
      <div class="contact-lines">${[c.email && mail(c.email), c.phone && tel(c.phone)].filter(Boolean).join("<br>")}</div>
    </div>`;
  }
  const lines = [h.email && mail(h.email), h.phone && tel(h.phone),
    h.form && `<a href="${esc(h.form)}" target="_blank" rel="noopener">Their request form</a>`].filter(Boolean);
  return `<div class="contact-card" id="contact-card">
    <h3>Point of contact</h3>
    <div class="contact-name">Group sales</div>
    <div class="hmeta">No named contact yet; this is the hotel's general group sales line from the research.</div>
    <div class="contact-lines">${lines.join("<br>") || "No contact details published."}</div>
  </div>`;
}

function renderPanel() {
  const h = hotels.find((x) => x.id === selectedId);
  const panel = $("panel");
  document.body.classList.toggle("panel-open", Boolean(h));
  if (!h) { panel.hidden = true; return; }
  panel.hidden = false;
  panel.innerHTML = `
    ${panelNav(h)}
    <h2>${esc(h.name)}</h2>
    ${h.website ? `<p class="site-line"><a class="site-link" href="${esc(h.website)}" target="_blank" rel="noopener">Hotel website &#8599;</a></p>` : ""}
    <div class="hmeta">${esc(h.region)} &middot; ${esc(h.area)} &middot; ${esc(h.rooms ?? "?")} rooms &middot; usual rate ${rateWithTotal(h)} &middot; ${esc(h.hours ?? "?")} hrs from ${esc(homeAirport())}</div>
    <div class="flags">${flags(h)}</div>
    ${contactSection(h)}
    ${travelSection(h)}
    ${aboutSection(h)}
    ${viewerIsOwner ? editSection(h) : replySummary(h)}
    <h3>History</h3>
    <ul class="history">${h.history.slice().reverse().map((x) => `<li><span>${fmtDate(x.date)}</span>${esc(x.text)}</li>`).join("") || `<li class="hmeta">Nothing yet. Send the email to get started.</li>`}</ul>`;
}

function renderAll() { renderCounts(); renderChips(); renderRows(); renderPanel(); }

document.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (chip) { regionFilter = chip.dataset.region; renderAll(); return; }
  // A link inside a row (the hotel's website) opens on its own instead of opening the hotel.
  if (e.target.closest("tr.hotel a")) return;
  const row = e.target.closest("tr.hotel");
  if (row) {
    if (selectedId !== row.dataset.id) openHotel(row.dataset.id);
    return;
  }
  const act = e.target.closest("[data-act]")?.dataset.act;
  const h = hotels.find((x) => x.id === selectedId);
  if (act === "close") backToList();
  if (act === "archive" || act === "restore") {
    const region = e.target.closest("[data-region]").dataset.region;
    saveArchived(act === "archive" ? [...archived, region] : archived.filter((r) => r !== region));
    return;
  }
  if ((act === "prev" || act === "next") && h) {
    const list = visibleHotels();
    const next = list[list.findIndex((x) => x.id === h.id) + (act === "next" ? 1 : -1)];
    if (next) openHotel(next.id);
  }
  if (act === "copy" && h) {
    navigator.clipboard?.writeText(`Subject: ${filled(template.subject, h)}\n\n${filled(template.body, h)}`);
    e.target.textContent = "Copied";
  }
  if (act === "mark-sent" && h) saveHotel(h, { status: "sent" });
  if (act === "save" && h) {
    const changes = { q1: { ...h.q1 }, q2: { ...h.q2 }, contact: { ...h.contact } };
    for (const el of document.querySelectorAll("#panel [data-f]")) {
      const [k, sub] = el.dataset.f.split(".");
      if (sub) changes[k][sub] = el.value; else changes[k] = el.value;
    }
    saveHotel(h, changes, true);
  }
});

async function saveHotel(h, changes, showSaved) {
  const body = { status: h.status, q1: h.q1, q2: h.q2, fb: h.fb, meeting: h.meeting, notes: h.notes, reply: h.reply, contact: h.contact, ...changes };
  try {
    const rec = await api("PUT", `/api/hotels/${encodeURIComponent(h.id)}`, body);
    hotels[hotels.indexOf(h)] = toHotel(rec);
    showError("");
    renderAll();
    if (showSaved) $("saved-note").textContent = "Saved";
  } catch (err) {
    showError(err.message);
  }
}

// Esc goes back to the list, but not from inside a field: there it would throw away what is being typed.
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !selectedId || document.querySelector("dialog[open]")) return;
  if (e.target.closest?.("input, textarea, select")) return;
  backToList();
});

$("status-filter").addEventListener("change", (e) => { statusFilter = e.target.value; renderAll(); });
$("edit-template").addEventListener("click", () => {
  $("tpl-subject").value = template.subject; $("tpl-body").value = template.body; $("template-dialog").showModal();
});
$("template-dialog").addEventListener("close", async () => {
  if ($("template-dialog").returnValue !== "save") return;
  try {
    template = await api("PUT", "/api/template", { subject: $("tpl-subject").value, body: $("tpl-body").value });
    showError("");
    renderAll();
  } catch (err) {
    showError(err.message);
  }
});

async function saveArchived(regions) {
  try {
    archived = (await api("PUT", "/api/archived-regions", { regions })).regions;
    // Archiving the last region shown under Archived, or the one being viewed, goes back to the full list.
    if (regionFilter === ARCHIVED && !archived.length) regionFilter = "";
    showError("");
    renderAll();
  } catch (err) {
    showError(err.message);
  }
}

let eventsTeam = [];
$("edit-team").addEventListener("click", () => {
  $("team-emails").value = eventsTeam.join("\n"); $("team-dialog").showModal();
});
$("team-dialog").addEventListener("close", async () => {
  if ($("team-dialog").returnValue !== "save") return;
  try {
    const emails = $("team-emails").value.split(/[\s,;]+/).filter(Boolean);
    eventsTeam = (await api("PUT", "/api/events-team", { emails })).emails;
    showError("");
  } catch (err) {
    showError(err.message);
  }
});

async function load() {
  try {
    const data = await api("GET", "/api/tracker");
    hotels = data.hotels.map(toHotel);
    REGION_INFO = data.regions;
    setTrip(data.settings);
    REGIONS = buildStory(data.settings, data.regions).map((s) => s.region);
    if ([...REGIONS, ARCHIVED].includes(askedRegion)) regionFilter = askedRegion;
    archived = data.archived_regions || [];
    template = data.template;
    viewerIsOwner = data.viewer_is_owner;
    $("edit-template").hidden = !viewerIsOwner;
    $("edit-team").hidden = !viewerIsOwner;
    $("settings-link").hidden = !viewerIsOwner;
    $("setup-note").hidden = !viewerIsOwner || tripIsSetUp();
    eventsTeam = data.events_team || [];
    $("read-only-note").hidden = viewerIsOwner;
    showResearchProblems(data.research_problems || []);
    renderAll();
  } catch (err) {
    $("rows").innerHTML = `<tr><td colspan="6">The hotel list didn't load (${esc(err.message)}). Reload the page to try again.</td></tr>`;
  }
}

load();
