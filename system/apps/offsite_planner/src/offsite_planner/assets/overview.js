// Location overview: one band per destination, built from the hotel research and the quotes logged in the tracker.
// The per-destination write-ups come from the trip's settings (trip.js, buildStory).
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-");
const shortName = (name) => name.split(" (")[0].split(",")[0];

function rateBounds(hotels) {
  const lows = hotels.map((h) => Number(h.research.est_nightly_rate?.low)).filter(Boolean);
  const highs = hotels.map((h) => Number(h.research.est_nightly_rate?.high)).filter(Boolean);
  return lows.length ? [Math.min(...lows), Math.max(...(highs.length ? highs : lows))] : null;
}

function rateRange(hotels) {
  const b = rateBounds(hotels);
  return b ? `$${b[0]}-${b[1]}` : "Unknown";
}

function rangeTotal(hotels) {
  const b = rateBounds(hotels);
  return b ? totalLabel(b[0], b[1]) : "";
}


function gettingThere(region, hotels) {
  const a = region?.flights?.airports?.[0];
  const drives = hotels.map((h) => h.research.transport?.drive_mins).filter(Boolean);
  const drive = drives.length ? `${Math.min(...drives)}-${Math.max(...drives)} min drive` : "";
  return a ? `${a.flight_time_hrs} hr flight to ${a.code}${drive ? `, then ${drive}` : ""}` : drive;
}

function quoteLine(h) {
  const q = [h.q1, h.q2].filter((x) => x && x.rate);
  if (h.status === "replied" && q.length) {
    const part = (label, rate) => {
      const total = quotedTotal(rate);
      return `${label}: $${esc(bareRate(rate))} / night${total ? ` <span class="est-total" title="${STAY_NOTE}">(${total})</span>` : ""}`;
    };
    return `<div class="quote-line in">Quoted ${[h.q1.rate && part(optionLabel(1), h.q1.rate), h.q2.rate && part(optionLabel(2), h.q2.rate)].filter(Boolean).join(" &middot; ")}</div>`;
  }
  const label = { not_sent: "Not contacted yet", sent: "Awaiting reply", follow_up: "Awaiting reply (follow up)", replied: "Replied, no rate yet", declined: "Declined: no availability", skip: "Not contacting" }[h.display_status];
  return `<div class="quote-line">${label}</div>`;
}

function pickCard(h) {
  const r = h.research;
  const total = totalLabel(r.est_nightly_rate?.low, r.est_nightly_rate?.high);
  const rate = r.est_nightly_rate?.low ? `$${esc(r.est_nightly_rate.low)}-${esc(r.est_nightly_rate.high)} / night (estimate) &middot; <span class="est-total" title="${STAY_NOTE}">${total}</span>` : "Rate unknown";
  return `<article class="pick" id="pick-${esc(h.id)}">
    <div class="photo">${r.photo_url ? `<img src="${esc(r.photo_url)}" alt="${esc(shortName(r.name))}" loading="lazy" referrerpolicy="no-referrer">` : `<span>${esc(shortName(r.name))}</span>`}</div>
    <div class="hname">${r.website ? `<a href="${esc(r.website)}" target="_blank" rel="noopener">${esc(shortName(r.name))}</a>` : esc(shortName(r.name))}</div>
    <div class="hmeta">${esc(r.area)} &middot; ${esc(r.rooms_total ?? "?")} rooms &middot; ${rate}</div>
    <div class="hmeta" style="text-transform:none">${esc(r.vibe)}</div>
    ${quoteLine(h)}
    ${r.website ? `<a class="site-link" href="${esc(r.website)}" target="_blank" rel="noopener">Hotel website &#8599;</a>` : ""}
  </article>`;
}

function render(data) {
  // Archived destinations stay in the tracker only: no band, no row, and none of their hotels in the counts.
  setTrip(data.settings);
  const archived = data.archived_regions || [];
  const stories = buildStory(data.settings, data.regions).filter((s) => !archived.includes(s.region));
  const inPlay = data.hotels.filter((h) => !archived.includes(h.research.region));
  $("n-dest").textContent = stories.length;
  $("n-hotels").textContent = inPlay.length;
  $("n-quotes").textContent = inPlay.filter((h) => h.status === "replied").length;
  const compare = [];
  const bands = [];
  for (const s of stories) {
    const hotels = data.hotels.filter((h) => h.research.region === s.region);
    const region = data.regions[s.region];
    const picks = hotels.filter((h) => h.research.top_pick).slice(0, 3);
    const quoted = hotels.filter((h) => h.status === "replied");
    const shown = [...new Set([...quoted, ...picks])].slice(0, 3);
    const risks = (region?.risks || []).slice(0, 3);
    compare.push(`<tr>
      <td><a href="#${slug(s.region)}">${esc(s.region)}</a></td>
      <td>${esc(gettingThere(region, picks.length ? picks : hotels))}</td>
      <td style="text-transform:none">${esc(s.weather)}</td>
      <td>${rateRange(picks.length ? picks : hotels)}${rangeTotal(picks.length ? picks : hotels) ? `<span class="est-total block" title="${STAY_NOTE}">${rangeTotal(picks.length ? picks : hotels)}</span>` : ""}</td>
      <td>${esc(s.feel)}</td>
      <td><span class="fit ${s.fit}">${esc(s.fitLabel)}</span></td>
    </tr>`);
    bands.push(`<section class="dest" id="${slug(s.region)}">
      <div class="dest-head"><h2>${esc(s.region)}</h2><div class="verdict">${esc(s.verdict)}</div></div>
      <div class="dest-body">
        <div>
          <h4>What the weekend feels like</h4>
          <p>${esc(region?.experience_summary)}</p>
          <h4>A sample weekend</h4>
          <ul class="weekend">${s.weekend.map(([d, t]) => `<li><b>${d}</b><span>${esc(t)}</span></li>`).join("")}</ul>
        </div>
        <div>
          <dl class="facts">
            <div><dt>Weather</dt><dd>${esc(s.weather)}</dd></div>
            <div><dt>Getting there</dt><dd>${esc(gettingThere(region, picks.length ? picks : hotels))}</dd></div>
            <div><dt>Top picks run</dt><dd>${rateRange(picks.length ? picks : hotels)} per night before group discounts and resort fees${rangeTotal(picks.length ? picks : hotels) ? `<span class="est-total block">${rangeTotal(picks.length ? picks : hotels)} for ${STAY_NOTE}</span>` : ""}</dd></div>
            <div><dt>Quotes in</dt><dd>${quoted.length} of ${hotels.length} hotels</dd></div>
          </dl>
          <h4>Watch out for</h4>
          <ul class="risks">${risks.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        </div>
      </div>
      <div class="picks">${shown.map(pickCard).join("")}</div>
      <a class="more" href="/?region=${encodeURIComponent(s.region)}">See all ${hotels.length} ${esc(s.region)} hotels in the tracker</a>
    </section>`);
  }
  $("compare-rows").innerHTML = compare.join("");
  $("destinations").innerHTML = bands.join("");
  // A hotel site that refuses outside use of its photo gets the name block instead of a broken image.
  for (const img of document.querySelectorAll(".photo img")) {
    const fallback = () => { img.parentElement.innerHTML = `<span>${esc(img.alt)}</span>`; };
    if (img.complete && img.naturalWidth === 0) fallback(); else img.addEventListener("error", fallback);
  }
}

fetch("/api/tracker")
  .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`status ${r.status}`))))
  .then(render)
  .catch((err) => { $("destinations").innerHTML = `<p class="draft">The overview didn't load (${esc(err.message)}). Reload the page to try again.</p>`; });
