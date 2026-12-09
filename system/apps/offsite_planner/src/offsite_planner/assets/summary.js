// Summary: the short version of the offsite plan on one screen -- dates, deadlines, the quotes in so far and one line
// per destination. Built from the same data as the tracker and overview; the stories come from stories.js.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-");
const shortName = (name) => name.split(" (")[0].split(",")[0];

// The decide-by date the server read from a quote's notes (YYYY-MM-DD), or null when they give none.
const deadline = (h) => h.decide_by ?? null;


// The lowest number in a hotel's quoted rates, for sorting the cheapest first.
function lowestRate(h) {
  const nums = [h.q1?.rate, h.q2?.rate].flatMap((r) => String(r || "").replace(/,/g, "").match(/\d+(\.\d+)?/g) || []).map(Number);
  return nums.length ? Math.min(...nums) : Infinity;
}

function quoteCell(q) {
  if (q?.rate) {
    const total = quotedTotal(q.rate);
    return `<span>$${esc(bareRate(q.rate))}/night${total ? `<span class="est-total block">${total}</span>` : ""}</span>`;
  }
  const avail = String(q?.avail || "").toLowerCase();
  return `<span class="muted">${avail === "no" ? "Not available" : "No rate"}</span>`;
}

function rateBounds(hotels) {
  const lows = hotels.map((h) => Number(h.research.est_nightly_rate?.low)).filter(Boolean);
  const highs = hotels.map((h) => Number(h.research.est_nightly_rate?.high)).filter(Boolean);
  return lows.length ? [Math.min(...lows), Math.max(...(highs.length ? highs : lows))] : null;
}

function doorToDoor(hotels) {
  const hrs = hotels.map((h) => Number(h.research.travel_from_sfo?.total_hrs)).filter(Boolean);
  if (!hrs.length) return "Unknown";
  const round = (n) => Math.round(n * 10) / 10;
  const lo = round(Math.min(...hrs)); const hi = round(Math.max(...hrs));
  return lo === hi ? `About ${lo} hrs` : `About ${lo}-${hi} hrs`;
}

function render(data) {
  // Archived destinations stay in the tracker only: none of their hotels, quotes or deadlines here.
  setTrip(data.settings);
  const archived = data.archived_regions || [];
  const stories = buildStory(data.settings, data.regions).filter((s) => !archived.includes(s.region));
  const hotels = data.hotels.filter((h) => !archived.includes(h.research.region));
  const contacted = hotels.filter((h) => !["not_sent", "skip"].includes(h.status));
  const quoted = hotels.filter((h) => h.status === "replied" && (h.q1?.rate || h.q2?.rate));
  const followUps = hotels.filter((h) => h.display_status === "follow_up");
  const cheapest = quoted.length ? Math.min(...quoted.map(lowestRate)) : null;
  $("counts").innerHTML = [
    ["Destinations", stories.length],
    ["Hotels contacted", `${contacted.length} of ${hotels.length}`],
    ["Quotes in", quoted.length],
    ["Lowest quote", cheapest ? `$${cheapest} / night` : "&ndash;"],
    ["Its est. total", cheapest ? totalLabel(cheapest).replace("Est. total ", "") : "&ndash;"],
  ].map(([k, v]) => `<div class="count">${k} <b>${v}</b></div>`).join("");

  const dated = quoted.map((h) => [deadline(h), h]).filter(([d]) => d).sort((a, b) => a[0].localeCompare(b[0]));
  const keyDates = [
    ...(TRIP.replies_due ? [[dayLabel(TRIP.replies_due), "RFP replies due from hotels"]] : []),
    ...(followUps.length ? [["Now", `${followUps.length} hotel${followUps.length === 1 ? "" : "s"} due a follow-up (no reply after 3 days)`]] : []),
    ...dated.map(([d, h]) => [dayLabel(d), `${shortName(h.research.name)} quote expires: sign by then to keep it`]),
    ...[TRIP.option1, TRIP.option2].map((o, i) => (optionSet(o) ? [rangeLong(o), `Option ${i + 1}`] : null)).filter(Boolean),
  ];
  $("key-dates").innerHTML = keyDates.map(([d, t]) => `<li><b>${esc(d)}</b><span>${esc(t)}</span></li>`).join("");

  const rows = [...quoted].sort((a, b) => lowestRate(a) - lowestRate(b));
  $("quote-rows").innerHTML = rows.map((h) => {
    const d = deadline(h);
    return `<tr id="quote-${esc(h.id)}">
      <td><a href="/?region=${encodeURIComponent(h.research.region)}">${esc(shortName(h.research.name))}</a><span class="hmeta block">${esc(h.research.region)}</span></td>
      <td data-label="${esc(optionLabel(1))}">${quoteCell(h.q1)}</td>
      <td data-label="${esc(optionLabel(2))}">${quoteCell(h.q2)}</td>
      <td data-label="Decide by">${d ? `<span>${esc(dayLabel(d))}</span>` : `<span class="muted">No deadline given</span>`}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="4" class="muted">No quotes yet.</td></tr>`;

  $("dest-rows").innerHTML = stories.map((s) => {
    const inRegion = hotels.filter((h) => h.research.region === s.region);
    const picks = inRegion.filter((h) => h.research.top_pick);
    const basis = picks.length ? picks : inRegion;
    const b = rateBounds(basis);
    const q = inRegion.filter((h) => h.status === "replied").length;
    return `<tr id="dest-${slug(s.region)}">
      <td><a href="/overview#${slug(s.region)}">${esc(s.region)}</a></td>
      <td data-label="Fit"><span class="fit ${s.fit}">${esc(s.fitLabel)}</span></td>
      <td data-label="Door to door"><span>${esc(doorToDoor(basis))}</span></td>
      <td data-label="Typical rate">${b ? `<span>$${b[0]}-${b[1]}<span class="est-total block">${totalLabel(b[0], b[1])}</span></span>` : "Unknown"}</td>
      <td data-label="Quotes"><span>${q} of ${inRegion.length}</span></td>
      <td class="points" data-label="Key points"><p>${esc(s.verdict)}</p><p class="watch">Watch: ${esc(s.watch)}</p></td>
    </tr>`;
  }).join("");
}

fetch("/api/tracker")
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`status ${r.status}`))))
  .then(render)
  .catch((err) => { $("dest-rows").innerHTML = `<tr><td colspan="6">The summary didn't load (${esc(err.message)}). Reload the page to try again.</td></tr>`; });
