# CTA GTFS Realtime Tracker — Prototype

A small, dependency-light prototype that reads CTA's new GTFS Realtime
feeds and prints what is actually happening on the system: where vehicles
are (by route), which trips are canceled, and what service alerts are live.

Built 2026-12-04. It has **not** been run against live CTA data yet,
because that needs a free CTA key (see below). It has been tested offline
with synthetic data generated through the real GTFS Realtime bindings —
see "Testing" at the bottom.

## The feeds

GTFS Realtime is the open standard (gtfs.org) for live transit data.
CTA publishes three Protocol Buffers (`.pb`, binary) feeds covering
**both buses and trains in one system** — that is the change from the
old setup, where Bus Tracker and Train Tracker were separate APIs.

| Feed | URL (append `?key=YOUR_KEY`) | What is in it |
|---|---|---|
| Vehicle Positions | `https://transitdata.transitchicago.com/GtfsRealtime/VehiclePositions.pb` | Live vehicle locations, vehicle id, trip / route it is on |
| Trip Updates | `https://transitdata.transitchicago.com/GtfsRealtime/TripUpdates.pb` | Arrival / departure delays per stop, and **trip cancellations** |
| Service Alerts | `https://transitdata.transitchicago.com/GtfsRealtime/ServiceAlerts.pb` | Alert header + description, affected routes / stops |

Source page: https://lapi.transitchicago.com/developers/gtfs/

Two things this adds over the old Train Tracker API:

1. **Train trip cancellations.** Train Tracker never exposed them.
   In Trip Updates they appear as a trip whose
   `schedule_relationship` is `CANCELED`. CTA's own caveat: a canceled
   trip can be "un-canceled" (relief operator, mechanical fix), so a
   day's canceled count is not a clean service-delivered measure.
2. **Matching to the schedule.** `trip_id` values in Realtime usually
   match the same values in the static GTFS Schedule file
   (https://www.transitchicago.com/downloads/sch_data/), so a live trip
   can be tied back to its full scheduled run.

The static GTFS Schedule file is separate and is not used by this
prototype yet — it is what you would add to resolve stop names,
scheduled times, and route long names.

## The key — `CTA_GTFS_KEY`

- The key is **free**. Request it from CTA's GTFS page:
  https://lapi.transitchicago.com/developers/gtfs/
  ("Request your key for free access").
- This project **never hardcodes a key**. The script reads it from one
  place only:

  ```bash
  export CTA_GTFS_KEY="your-key-here"
  ```

- The key is passed to CTA as a query parameter (`?key=...`). It is
  never printed, logged, written to a file, or included in error
  messages by this script.
- Do not commit the key. If this folder ever becomes a git repo, keep
  `CTA_GTFS_KEY` in the environment (or a local, git-ignored `.env`
  you load yourself) — there is intentionally no `.env` file here.
- With no key set, the script does not fail silently: it prints how to
  get one and exits with code 2, and `--demo` still works.

## Install

```bash
pip install --user gtfs-realtime-bindings
```

That provides `google.transit.gtfs_realtime_pb2` plus `protobuf`.
Everything else is the Python standard library. Python 3.12 was used
for testing.

VM quirk found while building this (2026-12-04): on this machine,
`pip install --user` lands in a root-owned user site that Python then
refuses to load (`ENABLE_USER_SITE: False` when running as root).
The working install here was:

```bash
pip install --break-system-packages gtfs-realtime-bindings
# installed: gtfs-realtime-bindings 3.0.0, protobuf 7.36.2
```

## Run

```bash
cd ~/workspace/cta-gtfs-realtime

# Offline, no key, no network — synthetic data through the real parser
python3 cta_tracker.py --demo

# Live (needs CTA_GTFS_KEY exported)
python3 cta_tracker.py

# One route / line only. Rail route_ids are names, bus route_ids are numbers.
python3 cta_tracker.py --route Red
python3 cta_tracker.py --route Org
python3 cta_tracker.py --route 22

# Machine-readable, for piping into other tools / automations
python3 cta_tracker.py --json
python3 cta_tracker.py --demo --route Org
```

Rail `route_id` values in CTA GTFS are typically: `Red`, `Blue`, `Brn`,
`G`, `Org`, `P`, `Pink`, `Y`. Bus `route_id` values are the route
numbers as strings (`"22"`, `"79"`, ...). If a filter returns zero,
try the other form before assuming the feed is empty — run once with
no filter and read the "by route" counts.

## What it outputs

Text mode (default):

- **Vehicle positions:** total vehicle count, then a count per route.
- **Trip updates:** total trips, a list of canceled trips
  (route, trip_id, start date/time, first 25), and how many stop
  updates are reporting a positive delay.
- **Service alerts:** count, then each alert's header, affected
  routes when CTA provides them, and a truncated description.

JSON mode (`--json`) returns the same data structured, including
individual vehicle lat/lon and timestamps, for use by other scripts,
a dashboard, or a Home Assistant / homelab pipeline.

Exit codes: `0` ok · `2` no key set · `3` bindings not installed ·
`4` a feed fetch or parse failed.

## Holiday Train — honest limitation

GTFS Realtime does **not** identify the CTA Holiday Train. There is no
holiday / Santa flag, special route, or special trip descriptor in
Vehicle Positions, Trip Updates, or Service Alerts.

So this tool can answer: "Is an Orange Line train running toward
Kimball right now, and is anything on that line canceled or delayed?"
It cannot answer: "Is that train the Holiday Train?"

For that, keep the existing fallback: the CTA Train Tracker
candy-cane icon. See `holiday-train-upgrade.md` for how the two
combine, and what an automated version could and could not do.

## Files

| File | What it is |
|---|---|
| `cta_tracker.py` | The tracker. Fetch, parse, summarize, `--demo`, `--route`, `--json`. |
| `README.md` | This file. |
| `home-assistant.md.PARKED` | PARKED per Desi, Dec 4, 2026: no separate Home Assistant / homelab work right now. Home Assistant REST sensor YAML + homelab notes, parked untouched. |
| `holiday-train-upgrade.md` | How the Dec Holiday Train reminders could be augmented once a key exists, and the limits. |

## Testing (what was actually run, 2026-12-04)

- `python3 cta_tracker.py` with no key → clean message explaining the
  key, exit code 2. No network call made.
- `python3 cta_tracker.py --demo` → synthetic VehiclePositions,
  TripUpdates (including one `CANCELED` Red Line trip and one Orange
  Line trip with a 300-second arrival delay), and ServiceAlerts feeds
  were built with the real bindings, serialized to protobuf bytes, and
  parsed back through the same code path as live data.
- `python3 cta_tracker.py --demo --route Org` → filter test.
- `python3 cta_tracker.py --demo --json` → JSON output test.
- Live feeds were **not** tested: no CTA key was requested or used
  (by design — requesting one is a form submission for Desi to do).

Exact outputs from the test run are in the build report that delivered
this folder, not pasted here, so this README does not go stale.

## Next steps (not done, on purpose)

1. Desi requests the free key and exports `CTA_GTFS_KEY`.
2. First live run, no filter — confirm CTA's real `route_id` values
   and entity counts, and adjust the route examples above if needed.
3. Add the static GTFS Schedule file to resolve stop names and
   scheduled times (needed for a real "next train at X" answer).
4. Then wire the polling in `holiday-train-upgrade.md` into the
   Holiday Train reminders. (Home Assistant sensors are parked —
   see `home-assistant.md.PARKED`.)
