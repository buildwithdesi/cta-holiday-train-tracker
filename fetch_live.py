#!/usr/bin/env python3
"""Fetch CTA GTFS Realtime feeds and write live.json for the tracker page.

Runs in GitHub Actions with CTA_GTFS_KEY provided as a repository secret
(environment variable here, never committed). Output live.json holds real
vehicle positions, canceled trips and active alerts for all rail routes.
"""
import os, sys, json, time, urllib.request
from google.transit import gtfs_realtime_pb2

KEY = os.environ.get("CTA_GTFS_KEY", "")
if not KEY:
    print("CTA_GTFS_KEY is not set", file=sys.stderr)
    sys.exit(1)

BASE = "https://transitdata.transitchicago.com/GtfsRealtime"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

def fetch(name):
    req = urllib.request.Request(f"{BASE}/{name}.pb?key={KEY}", headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(data)
    return feed

out = {"generated_at": int(time.time()), "vehicles": [], "canceled": [], "alerts": []}

vp = fetch("VehiclePositions")
for e in vp.entity:
    if not e.HasField("vehicle"):
        continue
    v = e.vehicle
    if not v.HasField("position"):
        continue
    out["vehicles"].append({
        "route": v.trip.route_id if v.HasField("trip") else "",
        "trip_id": v.trip.trip_id if v.HasField("trip") else "",
        "lat": round(v.position.latitude, 6),
        "lon": round(v.position.longitude, 6),
        "bearing": v.position.bearing if v.position.HasField("bearing") else None,
        "timestamp": v.timestamp if v.HasField("timestamp") else None,
    })

tu = fetch("TripUpdates")
for e in tu.entity:
    if not e.HasField("trip_update"):
        continue
    t = e.trip_update.trip
    if t.schedule_relationship == t.CANCELED:
        out["canceled"].append({
            "route": t.route_id, "trip_id": t.trip_id,
            "start_date": t.start_date, "start_time": t.start_time,
        })

sa = fetch("ServiceAlerts")
for e in sa.entity:
    if not e.HasField("alert"):
        continue
    a = e.alert
    hdr = a.header_text.translation[0].text if a.header_text.translation else ""
    routes = [ie.route_id for ie in a.informed_entity if ie.route_id]
    periods = [{"start": p.start if p.HasField("start") else None,
                "end": p.end if p.HasField("end") else None} for p in a.active_period]
    out["alerts"].append({"header": hdr, "routes": routes, "active_period": periods})

with open("live.json", "w") as f:
    json.dump(out, f)
print(f"live.json written: {len(out['vehicles'])} vehicles, "
      f"{len(out['canceled'])} canceled, {len(out['alerts'])} alerts")
