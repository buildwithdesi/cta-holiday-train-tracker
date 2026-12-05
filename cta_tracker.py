#!/usr/bin/env python3
"""
CTA GTFS Realtime tracker prototype.

Fetches CTA's three GTFS Realtime feeds (Protocol Buffers), parses them,
and prints a plain-language summary:

  - entity counts per feed
  - vehicle positions grouped by route
  - trip cancellations (schedule_relationship == CANCELED)
  - service alerts (header + description, affected routes when present)

Feeds (key is passed as a query parameter, never hardcode it):
  https://transitdata.transitchicago.com/GtfsRealtime/VehiclePositions.pb?key=KEY
  https://transitdata.transitchicago.com/GtfsRealtime/TripUpdates.pb?key=KEY
  https://transitdata.transitchicago.com/GtfsRealtime/ServiceAlerts.pb?key=KEY

Key handling:
  Set the environment variable CTA_GTFS_KEY. This script never stores,
  prints, or logs the key. The key is only used to build the request URL
  in memory, and error messages strip the query string.

Holiday Train note (honest limitation):
  GTFS Realtime does NOT label the CTA Holiday Train / Santa's Elves train
  specially. There is no holiday flag, route, or trip descriptor for it in
  these feeds. This tool can tell you a train on a given line is running,
  delayed, or canceled -- it cannot tell you it is the Holiday Train.
  Keep the CTA Train Tracker candy-cane-icon check as the fallback for
  identifying the Holiday Train specifically. See holiday-train-upgrade.md.

Usage:
  export CTA_GTFS_KEY="..."        # your own free key, from CTA
  python3 cta_tracker.py
  python3 cta_tracker.py --route Red
  python3 cta_tracker.py --route 22        # a bus route works too
  python3 cta_tracker.py --demo            # offline, synthetic data, no key
  python3 cta_tracker.py --json            # machine-readable summary

Dependencies:
  pip install gtfs-realtime-bindings
  (that package provides google.transit.gtfs_realtime_pb2 and protobuf)
  Everything else is Python standard library. Tested on Python 3.12.

Exit codes:
  0  ok (including demo mode)
  2  CTA_GTFS_KEY missing and --demo not given
  3  gtfs-realtime-bindings not installed
  4  a feed fetch / parse failed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections import Counter, defaultdict

FEED_URLS = {
    "vehicle_positions": "https://transitdata.transitchicago.com/GtfsRealtime/VehiclePositions.pb",
    "trip_updates": "https://transitdata.transitchicago.com/GtfsRealtime/TripUpdates.pb",
    "service_alerts": "https://transitdata.transitchicago.com/GtfsRealtime/ServiceAlerts.pb",
}

USER_AGENT = "cta-gtfs-realtime-prototype/0.1 (+local personal tracker)"
FETCH_TIMEOUT_SECONDS = 20


# --------------------------------------------------------------------------
# Binding import (deferred so --help / missing-key messages still work)
# --------------------------------------------------------------------------

def load_bindings():
    """Return the gtfs_realtime_pb2 module, or None if not installed."""
    try:
        from google.transit import gtfs_realtime_pb2

        return gtfs_realtime_pb2
    except ImportError:
        return None


def parse_feed(pb2, raw: bytes):
    feed = pb2.FeedMessage()
    feed.ParseFromString(raw)
    return feed


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------

def fetch_feed(name: str, url: str, key: str) -> bytes:
    """Fetch one feed. The key goes in the query string; errors never echo it."""
    full_url = f"{url}?key={key}"
    req = urllib.request.Request(full_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        # Deliberately report only the bare URL (no query string / key).
        raise RuntimeError(f"{name}: HTTP {exc.code} from {url}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"{name}: network error contacting {url}: {exc.reason}") from None


# --------------------------------------------------------------------------
# Summaries
# --------------------------------------------------------------------------

def _route_of_trip(trip) -> str:
    return (trip.route_id or "").strip() if trip else ""


def summarize_vehicle_positions(feed, route_filter: str | None) -> dict:
    by_route: Counter = Counter()
    vehicles = []
    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        vehicle = entity.vehicle
        route = _route_of_trip(vehicle.trip) if vehicle.HasField("trip") else ""
        if route_filter and route.lower() != route_filter.lower():
            continue
        by_route[route or "(no route)"] += 1
        pos = vehicle.position if vehicle.HasField("position") else None
        vehicles.append(
            {
                "vehicle_id": vehicle.vehicle.id if vehicle.HasField("vehicle") else "",
                "route_id": route,
                "trip_id": vehicle.trip.trip_id if vehicle.HasField("trip") else "",
                "latitude": pos.latitude if pos else None,
                "longitude": pos.longitude if pos else None,
                "timestamp": vehicle.timestamp or None,
            }
        )
    return {"count": len(vehicles), "by_route": dict(by_route.most_common()), "vehicles": vehicles}


def summarize_trip_updates(pb2, feed, route_filter: str | None) -> dict:
    total = 0
    canceled = []
    delayed_stop_updates = 0
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        route = _route_of_trip(tu.trip)
        if route_filter and route.lower() != route_filter.lower():
            continue
        total += 1
        # schedule_relationship lives on the TripDescriptor.
        # 3 == CANCELED in the GTFS Realtime enum.
        rel = tu.trip.schedule_relationship
        canceled_enum = pb2.TripDescriptor.ScheduleRelationship.Value("CANCELED")
        if rel == canceled_enum:
            canceled.append(
                {
                    "trip_id": tu.trip.trip_id,
                    "route_id": route,
                    "start_date": tu.trip.start_date,
                    "start_time": tu.trip.start_time,
                }
            )
        for stu in tu.stop_time_update:
            if stu.HasField("arrival") and stu.arrival.delay and stu.arrival.delay > 0:
                delayed_stop_updates += 1
            elif stu.HasField("departure") and stu.departure.delay and stu.departure.delay > 0:
                delayed_stop_updates += 1
    return {
        "count": total,
        "canceled_count": len(canceled),
        "canceled": canceled,
        "delayed_stop_updates": delayed_stop_updates,
    }


def _text(translated_string) -> str:
    if not translated_string or not translated_string.translation:
        return ""
    for t in translated_string.translation:
        if t.text:
            return t.text
    return ""


def summarize_service_alerts(feed, route_filter: str | None) -> dict:
    alerts = []
    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        alert = entity.alert
        routes = []
        for selector in alert.informed_entity:
            r = _route_of_trip(selector.trip) if selector.HasField("trip") else ""
            if selector.route_id:
                r = selector.route_id
            if r:
                routes.append(r)
        if route_filter and routes and route_filter.lower() not in [x.lower() for x in routes]:
            continue
        alerts.append(
            {
                "header": _text(alert.header_text),
                "description": _text(alert.description_text),
                "routes": sorted(set(routes)),
            }
        )
    return {"count": len(alerts), "alerts": alerts}


def summarize(pb2, feeds: dict, route_filter: str | None) -> dict:
    out: dict = {"route_filter": route_filter}
    if "vehicle_positions" in feeds:
        out["vehicle_positions"] = summarize_vehicle_positions(feeds["vehicle_positions"], route_filter)
    if "trip_updates" in feeds:
        out["trip_updates"] = summarize_trip_updates(pb2, feeds["trip_updates"], route_filter)
    if "service_alerts" in feeds:
        out["service_alerts"] = summarize_service_alerts(feeds["service_alerts"], route_filter)
    return out


def print_human(summary: dict) -> None:
    route = summary.get("route_filter")
    print("CTA GTFS Realtime summary" + (f" (route filter: {route})" if route else ""))
    print("=" * 60)

    vp = summary.get("vehicle_positions")
    if vp is not None:
        print(f"\nVehicle positions: {vp['count']} vehicles")
        for route_id, n in vp["by_route"].items():
            print(f"  {route_id}: {n}")

    tu = summary.get("trip_updates")
    if tu is not None:
        print(f"\nTrip updates: {tu['count']} trips")
        print(f"  Canceled trips: {tu['canceled_count']}")
        for c in tu["canceled"][:25]:
            print(f"    CANCELED route={c['route_id'] or '?'} trip={c['trip_id']} "
                  f"start={c['start_date']} {c['start_time']}")
        if tu["canceled_count"] > 25:
            print(f"    ... and {tu['canceled_count'] - 25} more")
        print(f"  Stop updates reporting a positive delay: {tu['delayed_stop_updates']}")

    sa = summary.get("service_alerts")
    if sa is not None:
        print(f"\nService alerts: {sa['count']}")
        for a in sa["alerts"][:25]:
            routes = f" [{', '.join(a['routes'])}]" if a["routes"] else ""
            print(f"  - {a['header'] or '(no header)'}{routes}")
            if a["description"]:
                desc = " ".join(a["description"].split())
                print(f"    {desc[:240]}")

    print("\nNote: GTFS Realtime does not label the Holiday Train specially.")
    print("Use the CTA Train Tracker candy-cane icon to identify it.")


# --------------------------------------------------------------------------
# Demo / offline mode: build a small synthetic feed with the real bindings,
# serialize it to bytes, then run it back through the exact same parse +
# summarize path the live feeds use. No network, no key.
# --------------------------------------------------------------------------

def build_demo_feeds(pb2) -> dict:
    # --- Vehicle positions -------------------------------------------------
    vp = pb2.FeedMessage()
    vp.header.gtfs_realtime_version = "2.0"
    vp.header.incrementality = pb2.FeedHeader.FULL_DATASET
    demo_vehicles = [
        ("v-red-1", "Red", "red-trip-1", 41.8781, -87.6298),
        ("v-red-2", "Red", "red-trip-2", 41.9778, -87.6589),
        ("v-org-1", "Org", "org-trip-1", 41.7867, -87.7522),  # Orange Line toward Midway
        ("v-bus-22", "22", "bus-trip-22", 41.9000, -87.6305),
    ]
    for vid, route, trip_id, lat, lon in demo_vehicles:
        e = vp.entity.add()
        e.id = vid
        e.vehicle.vehicle.id = vid
        e.vehicle.trip.route_id = route
        e.vehicle.trip.trip_id = trip_id
        e.vehicle.position.latitude = lat
        e.vehicle.position.longitude = lon

    # --- Trip updates (one canceled, one normal) ---------------------------
    tu = pb2.FeedMessage()
    tu.header.gtfs_realtime_version = "2.0"
    tu.header.incrementality = pb2.FeedHeader.FULL_DATASET

    e1 = tu.entity.add()
    e1.id = "tu-1"
    e1.trip_update.trip.trip_id = "org-trip-1"
    e1.trip_update.trip.route_id = "Org"
    e1.trip_update.trip.start_date = "20261205"
    e1.trip_update.trip.start_time = "15:08:00"
    stu = e1.trip_update.stop_time_update.add()
    stu.stop_id = "30089"
    stu.arrival.delay = 300

    e2 = tu.entity.add()
    e2.id = "tu-2"
    e2.trip_update.trip.trip_id = "red-trip-canceled"
    e2.trip_update.trip.route_id = "Red"
    e2.trip_update.trip.start_date = "20261205"
    e2.trip_update.trip.start_time = "17:30:00"
    e2.trip_update.trip.schedule_relationship = pb2.TripDescriptor.ScheduleRelationship.Value("CANCELED")

    # --- Service alerts ------------------------------------------------------
    sa = pb2.FeedMessage()
    sa.header.gtfs_realtime_version = "2.0"
    sa.header.incrementality = pb2.FeedHeader.FULL_DATASET
    ea = sa.entity.add()
    ea.id = "alert-1"
    sel = ea.alert.informed_entity.add()
    sel.route_id = "Org"
    tr = ea.alert.header_text.translation.add()
    tr.text = "Demo alert: Orange Line minor delays"
    tr.language = "en"
    trd = ea.alert.description_text.translation.add()
    trd.text = "Synthetic alert generated by --demo. Not real CTA data."
    trd.language = "en"

    # Serialize -> parse, exactly like a network fetch would be handled.
    return {
        "vehicle_positions": parse_feed(pb2, vp.SerializeToString()),
        "trip_updates": parse_feed(pb2, tu.SerializeToString()),
        "service_alerts": parse_feed(pb2, sa.SerializeToString()),
    }


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="CTA GTFS Realtime tracker prototype")
    parser.add_argument("--route", default=None,
                        help="Only show this route_id, e.g. Red, Org, Brn, Blue, 22, 79")
    parser.add_argument("--demo", action="store_true",
                        help="Offline test with synthetic data. No key or network needed.")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text")
    args = parser.parse_args(argv)

    pb2 = load_bindings()
    if pb2 is None:
        print(
            "gtfs-realtime-bindings is not installed.\n"
            "Install it with:\n"
            "  pip install --user gtfs-realtime-bindings\n"
            "On this VM (user site-packages are disabled when running as root) use:\n"
            "  pip install --break-system-packages gtfs-realtime-bindings",
            file=sys.stderr,
        )
        return 3

    if args.demo:
        print("[demo mode: synthetic data, no network, no key used]\n", file=sys.stderr)
        summary = summarize(pb2, build_demo_feeds(pb2), args.route)
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print_human(summary)
        return 0

    key = os.environ.get("CTA_GTFS_KEY", "").strip()
    if not key:
        print(
            "CTA_GTFS_KEY is not set, so live feeds were not fetched.\n\n"
            "To run live:\n"
            "  1. Request a free GTFS Realtime key from CTA:\n"
            "     https://lapi.transitchicago.com/developers/gtfs/\n"
            "  2. export CTA_GTFS_KEY=\"your-key\"   (never hardcode it in code)\n"
            "  3. python3 cta_tracker.py [--route Red]\n\n"
            "No key yet? Try the offline test:\n"
            "  python3 cta_tracker.py --demo",
            file=sys.stderr,
        )
        return 2

    feeds = {}
    try:
        for name, url in FEED_URLS.items():
            feeds[name] = parse_feed(pb2, fetch_feed(name, url, key))
    except RuntimeError as exc:
        print(f"Feed fetch failed: {exc}", file=sys.stderr)
        return 4

    summary = summarize(pb2, feeds, args.route)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print_human(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
