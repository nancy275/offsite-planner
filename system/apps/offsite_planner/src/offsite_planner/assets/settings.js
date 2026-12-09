// Trip settings: what the trip is (dates, rooms, budget, home airport) and the destinations being compared, with the
// planner's write-up of each. Saved for the whole app; every other page fills in from it. The owner's alone.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const FITS = [["good", "Fits"], ["", "Borderline"], ["out", "Doesn't fit"]];

let destinations = [];

// The sample weekend is edited as one line per day, "Fri: what happens".
const weekendText = (w) => w.map((d) => `${d.day}: ${d.text}`).join("\n");
const weekendFrom = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
  const at = line.indexOf(":");
  return at > 0 && at <= 12 ? { day: line.slice(0, at).trim(), text: line.slice(at + 1).trim() } : { day: "", text: line };
});

function destinationCard(d, i) {
  const field = (key, label, value, wide) =>
    `<label class="${wide ? "full" : ""}">${label}<input data-d="${key}" value="${esc(value)}"></label>`;
  return `<fieldset class="destination" data-i="${i}">
    <legend>${esc(d.name || "New destination")}</legend>
    <div class="fields">
      ${field("name", "Name", d.name)}
      ${field("match", "Research name starts with", d.match)}
      <label>Fit<select data-d="fit">${FITS.map(([v, l]) => `<option value="${v}" ${v === d.fit ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      ${field("fit_label", "Fit in words", d.fit_label)}
      ${field("verdict", "In a sentence or two", d.verdict, true)}
      ${field("watch", "Watch out for", d.watch, true)}
      ${field("feel", "The feel", d.feel)}
      ${field("weather", "Weather on the dates", d.weather)}
      <label class="full">A sample weekend <span class="hint-inline">(one day per line, like "Fri: arrive, dinner")</span><textarea rows="3" data-d="weekend">${esc(weekendText(d.weekend))}</textarea></label>
    </div>
    <div class="actions">
      <button type="button" class="ghost small" data-act="up" ${i === 0 ? "disabled" : ""}>Move up</button>
      <button type="button" class="ghost small" data-act="down" ${i === destinations.length - 1 ? "disabled" : ""}>Move down</button>
      <button type="button" class="ghost small" data-act="remove">Remove</button>
    </div>
  </fieldset>`;
}

// Read what is typed into the destination cards back into the list, so a re-render keeps it.
function readDestinations() {
  destinations = [...document.querySelectorAll("fieldset.destination")].map((card) => {
    const v = (key) => card.querySelector(`[data-d="${key}"]`).value;
    return {
      name: v("name").trim(), match: v("match").trim(), fit: v("fit"), fit_label: v("fit_label").trim(),
      verdict: v("verdict").trim(), watch: v("watch").trim(), feel: v("feel").trim(), weather: v("weather").trim(),
      weekend: weekendFrom(v("weekend")),
    };
  });
}

function renderDestinations() {
  $("destinations").innerHTML = destinations.map(destinationCard).join("")
    || `<p class="hmeta settings-hint">No destinations yet. Add the places you are comparing.</p>`;
}

function fill(settings) {
  const form = $("settings-form");
  for (const el of form.querySelectorAll("[name]")) {
    const [k, sub] = el.name.split(".");
    const value = sub ? settings[k][sub] : settings[k];
    el.value = value === 0 ? "" : value ?? "";
  }
  destinations = settings.destinations.map((d) => ({ ...d, weekend: [...d.weekend] }));
  renderDestinations();
}

function collect() {
  readDestinations();
  const form = $("settings-form");
  const value = (name) => form.querySelector(`[name="${name}"]`).value.trim();
  const number = (name) => Number(value(name)) || 0;
  return {
    organization: value("organization"), event_title: value("event_title"),
    option1: { start: value("option1.start"), end: value("option1.end") },
    option2: { start: value("option2.start"), end: value("option2.end") },
    rooms: Math.round(number("rooms")), replies_due: value("replies_due"),
    target_rate: { low: Math.round(number("target_rate.low")), high: Math.round(number("target_rate.high")) },
    home_airport: value("home_airport").toUpperCase(), max_travel_hours: number("max_travel_hours"),
    organizer_name: value("organizer_name"), destinations,
  };
}

function showError(message) {
  $("error").textContent = message ? `${message} Your settings were not saved; fix it and save again.` : "";
  $("error").hidden = !message;
}

$("add-destination").addEventListener("click", () => {
  readDestinations();
  destinations.push({ name: "", match: "", fit: "", fit_label: "", verdict: "", watch: "", feel: "", weather: "", weekend: [] });
  renderDestinations();
  document.querySelector("fieldset.destination:last-of-type [data-d=name]").focus();
});

$("destinations").addEventListener("click", (e) => {
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (!act) return;
  readDestinations();
  const i = Number(e.target.closest("fieldset").dataset.i);
  if (act === "remove") destinations.splice(i, 1);
  const j = act === "up" ? i - 1 : act === "down" ? i + 1 : -1;
  if (j >= 0 && j < destinations.length) [destinations[i], destinations[j]] = [destinations[j], destinations[i]];
  renderDestinations();
});

$("settings-form").addEventListener("input", () => { $("saved-note").textContent = ""; });

$("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(collect()) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { showError(data.detail || `The save failed (${res.status}).`); return; }
  showError("");
  setTrip(data);
  fill(data);
  $("saved-note").textContent = "Saved";
});

fetch("/api/tracker")
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`status ${r.status}`))))
  .then((data) => { setTrip(data.settings); fill(data.settings); })
  .catch((err) => showError(`The settings didn't load (${err.message}).`));
