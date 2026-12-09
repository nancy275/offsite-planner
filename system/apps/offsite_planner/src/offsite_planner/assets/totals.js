// Estimated weekend totals, shared by every page. Every total is room rate x rooms x nights for the stay the RFP asks
// for, before taxes and fees; ROOMS and NIGHTS come from the trip's settings (trip.js).

function kMoney(n) {
  return n >= 1000 ? `$${(Math.round(n / 100) / 10).toString()}k` : `$${n}`;
}

// "Est. total $24.6k-41k" for a nightly rate range, or "" when the range is unknown.
function totalLabel(low, high) {
  const lo = Number(low);
  const hi = Number(high || low);
  if (!lo || !ROOMS || !NIGHTS) return "";
  const a = kMoney(lo * ROOMS * NIGHTS);
  const b = kMoney(hi * ROOMS * NIGHTS).slice(1);
  return `Est. total ${lo === hi ? a : `${a}-${b}`}`;
}

// A quoted rate as typed in the tracker ("345-420", "$389") to its low and high numbers.
function quotedTotal(rate) {
  const nums = String(rate).replace(/,/g, "").match(/\d+(\.\d+)?/g)?.map(Number) || [];
  return nums.length ? totalLabel(Math.min(...nums), Math.max(...nums)) : "";
}

// A quoted rate as typed in the tracker, without a leading "$" the page adds itself.
function bareRate(rate) {
  return String(rate ?? "").replace(/^\s*\$/, "");
}
