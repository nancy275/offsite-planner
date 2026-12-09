<p align="center">
  <img alt="Offsite Planner" src="template.svg" width="480">
</p>

# Offsite Planner

<p align="center">
  <a href="https://studio.imbue.com/open?git_url=https://github.com/nancy275/offsite-planner"><img alt="Open in Imbue Studio" height="64" src="https://img.shields.io/badge/Open%20in%20Imbue%20Studio-D8D1C0?style=for-the-badge"></a>
</p>

Didn't work? Create a Studio workspace and paste this to your agent:
` /use-template https://github.com/nancy275/offsite-planner`

## Why you care

Getting group quotes for an offsite means emailing a dozen hotels, chasing replies, and comparing
rooms, rates and sign-by dates across two sets of dates and several cities -- usually in a
spreadsheet nobody else can read. This keeps all of it in one tracker and turns it into a clean
overview you can hand to leadership.

## How to use it

Open **Offsite Planner** from your workspace. It starts blank, with a note pointing to Settings.

1. **Settings** -- describe the trip: organisation, event title, two date options, how many rooms,
   the target nightly rate, the home airport and the longest acceptable trip, who signs the email,
   and the destinations you are comparing, each with a short write-up (fit, weather, what to watch).
2. **Research** -- put hotel research in `data/offsite-planner/research/` as JSON files (one per group
   of regions, each hotel with its group-sales contact). Ask your agent to research hotels in your
   destinations and write them; `system/apps/offsite_planner/tests/fixtures/research/` shows the shape.
3. **Tracker** -- hotels are listed by destination. For each one, open a prefilled request-for-proposal
   email in Gmail or your own mail app and send it yourself; mark it sent; when the hotel answers, paste
   the reply and log rooms and rate for each date option, fees, the point of contact and notes. Hotels
   with no answer after three days show as follow-up due. Archive a destination you have ruled out.
4. **Location overview** -- one band per destination with its write-up, travel time, weather, photos and
   the quotes logged so far.
5. **In brief** -- the plan on one screen: reply deadline and each quote's decide-by date, the quotes
   cheapest first with estimated totals, and one line per destination. **Present** hides the Tracker
   link while you show it on a screen.

**Sharing.** When you share the workspace, visitors get a read-only view. Name your **events team** by
email (on the Tracker) and they see the full tracker; anyone else, such as leadership, sees only the
Location overview and In brief pages, without hotel contacts or notes. Only you can change anything.

The app never sends email or signs in to a mail account, so it needs no accounts, permissions or keys.

## Ideas for making it yours

- Have your agent write the research files on a schedule, re-checking group-sales contacts and
  published rates for each destination every week.
- Change the follow-up nudge from three days to whatever your hotels' reply times call for.
- Add a third date option, or a per-night meeting-space budget alongside the room rate.
- Add a CSV or spreadsheet export of the quotes for finance.
- Restyle it in your company's colours and fonts.

## What this is

This repository is a published **Imbue Studio template**: a clean, bootable
snapshot of what an agent built, ready to adapt into your own. It is NOT the
generic workspace template -- it is this specific project.

[`template.md`](template.md) is the full manifest -- what it is, how it
works, what it needs to run, and what to adapt -- with the
machine-readable half (recipe, requirements, and the environment it needs
installed) in [`template.toml`](template.toml).
