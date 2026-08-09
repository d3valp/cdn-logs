#!/usr/bin/env python3
"""EdgeCast Nord log generator (final project kit: cdn-logs).

Usage:
    python3 generate.py --batch 5000    # deterministic batch, then exit
    python3 generate.py                 # continuous (~20 events/s), Ctrl-C to stop

Writes logs/edge-access.log, logs/cache.log, logs/origin-health.log.
~2% of lines are malformed. Do not edit.
"""
import argparse
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

SEED = 20260726
BASE = datetime(2026, 7, 26, 0, 0, 0, tzinfo=timezone.utc)
EDGES = ["edge-par-1", "edge-ams-1", "edge-fra-1", "edge-fra-2", "edge-mad-1", "edge-waw-1"]
OBJECTS = (["/assets/hero.jpg", "/assets/app.js", "/assets/style.css",
            "/index.html", "/assets/logo.svg"] * 6 +
           [f"/api/v2/prices?page={i}" for i in range(1, 8)] +
           [f"/video/seg-{i:03d}.ts" for i in range(1, 30)])
UAS = ['"Mozilla/5.0"', '"curl/8.5"', '"Mobile Safari/604.1"', '"okhttp/4.12"']

# The anomaly: one edge's cache is wiped mid-stream (bad purge) -> MISS storm
# there, origin RTT climbs and origin-2 flaps unhealthy.
SICK_EDGE = "edge-fra-1"
ANOMALY_WINDOW = (0.50, 0.75)  # fraction of the batch


def mangle(rng, line):
    cut = rng.randint(5, max(6, len(line) - 10))
    return line[:cut] if rng.random() < 0.7 else line.replace('"', "", 2)[:cut]


def emit(rng, t, frac, access, cache, health, state):
    iso = t.strftime("%Y-%m-%dT%H:%M:%SZ")
    apache_ts = t.strftime("%d/%b/%Y:%H:%M:%S +0000")
    in_anomaly = ANOMALY_WINDOW[0] <= frac <= ANOMALY_WINDOW[1]

    edge = rng.choice(EDGES)
    obj = rng.choice(OBJECTS)
    ip = f"{rng.randint(1, 223)}.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
    status = rng.choices([200, 200, 200, 206, 301, 404, 500], [70, 10, 8, 5, 3, 3, 1])[0]
    size = rng.randint(500, 900000)
    aline = (f'{ip} - - [{apache_ts}] "GET {obj} HTTP/1.1" {status} {size} '
             f'"-" {rng.choice(UAS)} {edge}')
    if rng.random() < 0.02:
        aline = mangle(rng, aline)
    access.write(aline + "\n")

    miss = rng.random() < (0.92 if (in_anomaly and edge == SICK_EDGE) else 0.15)
    cline = (f"{iso}|cache|edge={edge}|obj={obj.split('?')[0]}"
             f"|result={'MISS' if miss else 'HIT'}"
             f"|age={0 if miss else rng.randint(1, 3600)}")
    if rng.random() < 0.02:
        cline = mangle(rng, cline)
    cache.write(cline + "\n")

    # health probe roughly every 5 simulated seconds per origin
    if (t - state["last_probe"]).total_seconds() >= 5:
        state["last_probe"] = t
        for origin in ("origin-1", "origin-2"):
            rtt = rng.gauss(140, 40) if in_anomaly else rng.gauss(24, 6)
            unhealthy = in_anomaly and origin == "origin-2" and rng.random() < 0.3
            health.write(json.dumps({"ts": iso, "origin": origin,
                                     "healthy": not unhealthy,
                                     "rtt_ms": max(1, round(rtt))}) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, help="emit N access events, then exit")
    args = ap.parse_args()
    rng = random.Random(SEED)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs")
    os.makedirs(out, exist_ok=True)

    access = open(os.path.join(out, "edge-access.log"), "a")
    cache = open(os.path.join(out, "cache.log"), "a")
    health = open(os.path.join(out, "origin-health.log"), "a")
    state = {"last_probe": BASE - timedelta(seconds=10)}
    try:
        if args.batch:
            t = BASE
            for i in range(args.batch):
                t += timedelta(seconds=rng.expovariate(20))
                emit(rng, t, i / args.batch, access, cache, health, state)
        else:
            i = 0
            state["last_probe"] = datetime.now(timezone.utc) - timedelta(seconds=10)
            while True:
                emit(rng, datetime.now(timezone.utc), (i % 1000) / 1000,
                     access, cache, health, state)
                access.flush(); cache.flush(); health.flush()
                time.sleep(0.05)
                i += 1
    except KeyboardInterrupt:
        pass
    finally:
        access.close(); cache.close(); health.close()
    print("done", file=sys.stderr)


if __name__ == "__main__":
    main()
