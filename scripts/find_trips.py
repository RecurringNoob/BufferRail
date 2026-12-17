"""List connections at a junction that have enough shared history to try in the app.

  python scripts/find_trips.py CNB [--date 2026-12-25] [--store build/store.json.gz]

Run scripts/ingest.py first. Only trains that run every day and appear in the newer data are listed,
so any travel date works. The risk shown is what the app would say, with the same known limits.
"""
import argparse, sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from common.planner import RAN, BadRequest, Planner  # noqa: E402
from common.store import LocalStore  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("station")
ap.add_argument("--date", default=str(date.today() + timedelta(days=7)))
ap.add_argument("--store", default="build/store.json.gz")
args = ap.parse_args()
station = args.station.upper()

if not Path(args.store).exists():
    sys.exit(f"{args.store} not found: run scripts/ingest.py first")
store = LocalStore(args.store)


def dates(number, field):
    """Service dates with a delay recorded at the junction, if the train is also in the newer data."""
    h = store.data["delay_stats"].get((f"T#{number}", f"S#{station}"))
    if not h or not any(h["n"]):
        return set()
    return {d for d, v, s in zip(h["d"], h[field], h["s"]) if s == RAN and v is not None}


arriving, leaving = [], []
for (pk, sk), t in store.data["timetable"].items():
    if sk != "META" or not pk.startswith("T#") or len(t["days"]) < 7:
        continue
    number, codes = pk[2:], [s[0] for s in t["stops"]]
    if station not in codes:
        continue
    i = codes.index(station)
    _, arr, dep = t["stops"][i]
    if i > 0 and arr is not None and t["stops"][0][2] is not None:
        arriving.append((number, arr, codes, dates(number, "a")))
    if i < len(codes) - 1 and dep is not None and t["stops"][-1][1] is not None:
        leaving.append((number, dep, codes, dates(number, "p")))

pairs = []
for a, arr, codes_a, days_a in arriving:
    for b, dep, codes_b, days_b in leaving:
        slack = (dep - arr) % 1440
        destination = codes_b[-1]
        if a == b or not 20 <= slack <= 180 or destination in codes_a:
            continue
        shift = (arr + slack - dep) // 1440  # second train's start date minus the first's
        shared = len(days_a & {d - shift for d in days_b})
        if shared >= 30:
            pairs.append((shared, slack, a, codes_a[0], b, destination))

planner, found, used = Planner(store), [], set()
for shared, slack, a, origin, b, destination in sorted(pairs, reverse=True):
    if a in used or b in used:
        continue
    legs = [{"train": a, "from": origin, "to": station}, {"train": b, "from": station, "to": destination}]
    try:
        result = planner.assess({"date": args.date, "legs": legs})[0]
    except BadRequest:
        continue
    used |= {a, b}
    found.append((result["connections"][0]["p_miss"], shared, slack, a, origin, b, destination))
    if len(found) == 40:
        break

if not found:
    sys.exit(f"no daily pairs with 30 shared dates at {station} ({len(arriving)} arriving, {len(leaving)} leaving)")

# Show a spread from low to high risk rather than near-identical rows
found.sort()
step = max(1, len(found) // 10)
print(f"Travel date {args.date}. Change at {station}.\n")
print(f"{'train 1':8}{'from':7}{'train 2':8}{'to':7}{'gap min':>8}{'shared days':>12}{'miss risk':>10}")
for p, shared, slack, a, origin, b, destination in found[::step][:10]:
    print(f"{a:8}{origin:7}{b:8}{destination:7}{slack:8}{shared:12}{p:10.0%}")