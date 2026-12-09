// Presenting: a switch on the overview and summary that hides the Tracker link while the page is shown on a
// screen, and brings it back when switched off. It remembers its setting on this browser. It only hides the link:
// who may open the tracker is decided by the server (the events team), not by this switch.
(() => {
  const link = document.querySelector(".tracker-link");
  if (!link) return;
  const KEY = "offsite-presenting";
  const button = document.createElement("button");
  button.className = "link present-toggle";
  const set = (on) => {
    document.documentElement.classList.toggle("presenting", on);
    button.textContent = on ? "Stop presenting" : "Present";
    button.setAttribute("aria-pressed", String(on));
    try { localStorage.setItem(KEY, on ? "1" : ""); } catch { /* storage blocked: the switch still works for this page */ }
  };
  let saved = false;
  try { saved = localStorage.getItem(KEY) === "1"; } catch { /* storage blocked */ }
  button.addEventListener("click", () => set(!document.documentElement.classList.contains("presenting")));
  link.parentElement.append(button);
  set(saved);
})();
