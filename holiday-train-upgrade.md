# Holiday Train Tracking — GTFS Realtime Upgrade Path

How Desi's existing CTA Holiday Train tracking could be augmented
once a free CTA GTFS Realtime key exists — and, just as important,
what the new feeds **cannot** do.

## Where things stand now (Dec 2026)

- Tracking is **manual**: scheduled day-of reminders, each carrying
  the day's line, terminal departure times, the best station from
  Maywood, and an instruction to check the **CTA Train Tracker
  candy-cane icon** live — that icon is how you know a given train
  is Santa's train.
- Remaining run days covered by reminders: **Dec 5, 8, 9, 10, 11,
  12, 19, 22** (2026), each firing about 2 hours before the day's
  first departure.
- Schedule source: https://www.transitchicago.com/holidayfleet/
- Normal fare ($2.50). The Holiday Train runs as regular service
  and stops at all stations on its line that day.

That system works. This upgrade does not replace it. It adds an
automated "is anything wrong on today's line?" layer underneath it.

## The hard limit, stated first

**GTFS Realtime does not identify the Holiday Train.**

There is no holiday flag, special `route_id`, special `trip_id`
pattern, or vehicle label for it in Vehicle Positions, Trip Updates,
or Service Alerts. To those feeds it is an ordinary train on an
ordinary trip on that line.

Therefore:

- ❌ No "Santa's train is at Clark/Lake right now" from GTFS-RT.
- ❌ No automated replacement for the candy-cane check.
- ✅ The **Train Tracker candy-cane icon stays the fallback** and
  the only positive ID for the Holiday Train itself. Keep it in
  every reminder, unchanged.

Anyone (or any tool) claiming GTFS-RT can pick out the Holiday
Train specifically is inventing a field that does not exist.

## What GTFS Realtime CAN add, once `CTA_GTFS_KEY` exists

All of this is per-line, not per-Holiday-Train — and per-line is
exactly what decides whether a trip out to the Loop is worth it.

### 1. Cancellation watch on the day's line (Trip Updates)

Poll Trip Updates on each run day, filtered to that day's line
(e.g. `--route Org` for an Orange + Brown day — note Brown is a
separate `route_id`, `Brn`, so poll both):

- Any trip with `schedule_relationship == CANCELED` on that line in
  the run window → flag it in the day-of reminder output.
- Honest framing for the alert: "N trips canceled on the Orange
  Line this afternoon" — **not** "the Holiday Train is canceled,"
  because the feed cannot say that. A cancellation on the line is a
  reason to check the candy-cane tracker before leaving, not proof
  about Santa's train either way.
- CTA's caveat applies: trips can be un-canceled. Treat a
  cancellation as a live status at poll time, re-poll before
  alerting twice about the same trip_id.

### 2. "Is the line actually moving?" (Vehicle Positions)

Poll Vehicle Positions for the day's line(s):

- Count of live vehicles on the line, and their positions /
  timestamps. A line that should be running and shows **zero**
  vehicles, or only stale timestamps, is a real signal something
  is wrong — worth surfacing before Desi leaves Maywood.
- A train's position on the line is still not a Holiday Train ID.
  Do not present the nearest / right-timed train as Santa's train.
  Timing + schedule is a guess, and guesses get labelled as guesses.

### 3. Delay signal (Trip Updates, stop time updates)

- Count stop updates on the line reporting positive arrival /
  departure delay (the prototype already counts these). A line-wide
  delay pile-up in the hour before a Holiday Train run changes the
  advice: leave earlier, expect the run to drift late.
- Without the static GTFS Schedule joined in, this is a line-level
  "delays are happening" signal, not "your train is 7 minutes late
  at your station." Per-station countdowns need `stops.txt` /
  `stop_times.txt` from the schedule file — future step, see README.

### 4. Service alerts (Service Alerts feed)

- Filter alerts to the day's line(s). Planned work, reroutes, and
  station closures on that line are directly relevant to catching
  the train (e.g. a Loop station closure changes the best catch
  station from Maywood).
- This is the highest-value, lowest-risk addition: alert text is
  human-readable straight from CTA, no inference needed.

## Proposed augmented reminder flow

For each remaining run day (Dec 5, 8, 9, 10, 11, 12, 19, 22), once
a key exists:

```text
T-2h   Existing reminder fires (unchanged): line, terminal times,
       best station from Maywood, candy-cane check instruction.
       + NEW automated pre-check, run at the same moment:
           cta_tracker.py --route <line1> --json
           cta_tracker.py --route <line2> --json   (most days run 2 lines)
         Append, only if non-empty:
           - canceled trips on those lines (trip_id, start time)
           - live vehicle count per line (0 = red flag)
           - service alerts naming those lines (header, short text)
         Append, always:
           "GTFS-RT can't ID the Holiday Train itself —
            candy-cane check in Train Tracker is still the way."

T-30m  (optional, new) Second poll. If status changed since T-2h
       (new cancellation, new alert, vehicles dropped to zero),
       send one short update. If nothing changed, stay silent —
       no duplicate noise.

During No alerting based on vehicle position alone. Position data
the run  answers "is the line moving," never "here comes Santa."
```

Polling cadence: every 5–15 minutes on a run day afternoon is more
than enough. This is a handful of requests against a free feed;
do not poll every 30 seconds all December.

## Implementation notes

- The prototype already supports everything the pre-check needs:
  `--route` filtering, `--json` output, canceled-trip extraction,
  per-route vehicle counts, and alert extraction. The missing
  pieces are (a) the key, (b) a small wrapper that runs it on the
  reminder schedule and formats the append block, and (c) joining
  the day's line pair (from the Holiday Fleet schedule) to the
  two `--route` calls.
- Run the wrapper wherever the reminders run, or on the homelab
  tower (see `home-assistant.md`) — not on the MSI daily driver.
- Keep a log of each run day's polls (timestamped JSON). If a run
  is missed, that log is how you find out whether the line was
  canceled, delayed, or fine and the miss was timing.
- Do not auto-cancel or auto-move a reminder based on GTFS-RT.
  Surface the signal; Desi decides. A line-level cancellation is
  not a Holiday-Train cancellation (see the hard limit above).

## After Dec 22

The same polling pattern generalises past the holidays: a daily
"my lines today" check (cancellations + alerts on the lines Desi
actually rides from Maywood) is the natural non-holiday version,
and it is what the Home Assistant sensors in `home-assistant.md`
are pointed at. The Holiday Train layer retires on Dec 22; the
line-health layer does not have to.
