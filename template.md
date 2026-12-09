---
title: "Offsite Planner"
description: "Plan a team offsite: request hotel group quotes, track replies, rates and deadlines across destinations, and share a read-only overview with your team."
thumbnail: "template.svg"
version: v1
format: v2
---

# Offsite Planner

This file is the manifest for the **Offsite Planner** template (slug:
`offsite-planner`). It is the one document a future agent reads to understand,
present, and adapt this template. If you are an agent in a workspace that was
created from this template, this file is your script: read all of it, then
follow "How to adapt it" below.

## What it is

Plan a team offsite: request hotel group quotes, track replies, rates and deadlines across destinations, and share a read-only overview with your team.

Offsite Planner is a web app for the person organising a company offsite at a hotel. It keeps the
whole hotel search in one place: which hotels in which candidate destinations have been asked for a
group quote, who replied, the rooms and nightly rate each offered for both date options, decide-by
dates, the group-sales contact and notes. It writes the request-for-proposal email for you and opens
it as a prefilled Gmail draft (or in your own mail app) for you to send -- it never sends mail or
connects to a mail account. Alongside the Tracker it has a **Location overview** (one band per
destination with its write-up, weather, travel time and the hotels' photos) and an **In brief** page
(key dates, the quotes so far cheapest first with estimated totals, and one line per destination),
which are what you show leadership. A **Settings** page holds everything about the trip: the
organisation, event title, two date options, room count, target nightly rate, home airport, the
longest acceptable trip, the organiser who signs the email, and the destinations with their
write-ups. It starts blank: no hotels, no settings, until you fill them in and supply research.

## How it works

The snapshot includes these paths (each is a repo-root-relative path copied
from the original agent onto a clean default-workspace-template base):

- `system/apps/offsite_planner/`
- `system/supervisord.conf.d/offsite-planner.conf`

- `system/apps/offsite_planner/` -- the app: a Flask server (`src/offsite_planner/runner.py`) with its
  storage and research reader (`store.py`), the change log for shared visitors (`access_log.py`), the
  pages and their scripts and styles (`assets/`: Tracker, Location overview, In brief, Settings, with
  self-hosted fonts), the app's manifest and icon (`app.toml`, `icon.svg`), and its tests (`tests/`,
  plus `test_offsite_planner_ratchets.py`) with fixtures: a sample settings file and two research
  files covering eight real hotels' public group-sales contacts, taken from the hotels' own websites.
- `system/supervisord.conf.d/offsite-planner.conf` -- the supervisord program `offsite-planner`. It
  syncs the app's own venv, registers the app with `system/scripts/forward_port.py` from its
  `app.toml` (so it appears as a window in the workspace), then runs the server on port **8085**. The
  shell stops it a minute after its last window closes and starts it again on the next request.

At runtime the app reads hotel research, read-only, from JSON files in a research directory
(`OFFSITE_PLANNER_RESEARCH_DIR`, default `data/offsite-planner/research/`, one file per group of regions,
each region with its weather, travel and experience notes and a list of hotels; the files under
`tests/fixtures/research/` show the shape). Everything you record -- settings, statuses, quotes,
pasted replies, contacts, history, the email template, the events-team list and archived
destinations -- is saved in `data/.apps/offsite-planner/tracker.json` (`OFFSITE_PLANNER_DATA_DIR`).
Who sees what comes from the workspace's identity header: the owner can change everything; people
the owner lists as the "events team" see the Tracker read-only; anyone else the planner is shared
with sees only the Location overview and In brief pages, without contacts or notes. Every change a
non-owner makes is refused, and every change that goes through is logged in `access-log.jsonl`. The
Location overview loads hotel photos from the hotels' own websites in the viewer's browser.

## Recipe

This template is version `v1`. It is not a fork of the
workspace it came from -- it is DERIVED from it by a recipe: include these
paths, leave these out, apply these published-version rules. An update re-runs
the recipe against the current workspace and publishes the result as the next
version, so anything excluded stays excluded even though it still exists in the
source workspace.

The recipe is machine-read, so it lives in the sibling
[`template.toml`](template.toml) -- its `[recipe]` table -- along with
the structured requirements and the environment this template needs
installed. That file is authoritative for all of it; this one holds the prose.

## Requirements

Everything the adopting agent must deal with before this template is really
theirs. Two kinds of entry, handled at different times:

- **Activation** -- what must be SET UP before anything runs, in the
  machine-readable `requires_` forms below. The adopting agent acts on these
  ITSELF, first, before asking anything.
- **Adaptation** -- what must be DECIDED or REWIRED, in prose. Worked through
  interactively with the user, after activation.


No activation requirements: the app needs no permissions, no secrets and no LLM. It never sends
email or connects to Gmail; it only opens prefilled drafts that you send yourself.

Adaptation:

- **No hotel research is included.** The tracker is empty until research files exist. Supply your own
  JSON files in `data/offsite-planner/research/` (or point `OFFSITE_PLANNER_RESEARCH_DIR` at another
  folder), in the shape of `system/apps/offsite_planner/tests/fixtures/research/*.json`: regions, each
  with its weather, travel and experience notes and a list of hotels with their group-sales contacts.
  An agent can research the hotels and write these files for the destinations the user is considering.
- **The trip is not set up.** The app starts blank and a note points to Settings. The user enters the
  organisation, event title, the two date options, rooms, target nightly rate, home airport, longest
  acceptable travel time, the organiser's name for the email signature, and the candidate
  destinations with write-ups. Each destination's "match" must be the start of how the research names
  its region, so the hotels group under it.
- **One trip at a time.** There is no multi-project support; a second offsite means a fresh settings
  page and research folder (or a second copy of the app).

## Environment

What this template needs INSTALLED, beyond what the template already has.
Declared in `template.toml`'s `[environment]` table; an adopting agent
converges it at ITS OWN pinned apt snapshot timestamp, so package versions come
out consistent with the rest of that agent's environment rather than frozen to
whatever this publisher happened to have.

Nothing extra -- runs on the stock workspace environment.

## How to adapt it

Instructions for the NEXT agent -- the one adapting this template into a
new agent. This is the `use-template` skill's template path; in short:

1. Read this entire file first, especially "Requirements" below. It holds two
   kinds of entry and they are handled at different times: the machine-readable
   `requires_` lines are ACTIVATION (set them up before anything runs), and
   the prose bullets are ADAPTATION (decide or rewire them afterwards).
2. Present the template to the user in plain, non-technical language: what
   it is, what it does, and what it needs from them (name the activation
   requirements).
3. Ask whether they want to use the same connectors (e.g. their own Slack).
   If YES: ACTIVATE FIRST -- initiate every `requires_permission` line NOW
   via a latchkey permission request (see the `connect-external-service` skill; the request
   opens the approval/login flow in the Imbue Studio app), wire up any
   `requires_secret` values, start the services, and get the app showing
   THE USER'S OWN DATA. Done for a data-backed app means the user can open it
   and see their own data -- NOT that a service starts or an endpoint returns
   200. Then tell them it is live and to take a look.
4. Only AFTER that (or immediately, if they chose different connectors -- the
   swap is then the first adaptation) ask: "How do you want to adapt it?"
5. Work through each requirement interactively, one at a time. Translate each
   into plain language, ask for a decision only when you genuinely need one,
   and resolve the obvious ones yourself.
6. When done, append a dated entry to "Adaptation history" below (never
   rewrite earlier entries) and commit.

## Publication history

This template's changelog: what each published version changed. The PUBLISHER
appends one entry per version (newest last); earlier entries are never rewritten.
This is distinct from "Adaptation history" below, which is the ADOPTERS' log.

### v1 (2026-12-09) -- first version: the Offsite Planner app (Tracker, Location overview, In brief, Settings), starting blank with no trip data.

## Adaptation history

Each agent that adapts this template appends one dated entry below. Earlier
entries are never rewritten.
