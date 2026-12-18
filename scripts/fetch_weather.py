"""Download hourly weather near a junction from Open-Meteo (ERA5 reanalysis) to a CSV. Standard library only.

  python scripts/fetch_weather.py CNB --start 2025-02-08 --end 2026-02-10
  python scripts/fetch_weather.py DDU --start 2025-02-08 --end 2026-02-10

Writes data/weather/<STATION>.csv with local (IST) hourly rows. Open-Meteo's free tier is non-commercial and
needs attribution: "Weather data by Open-Meteo.com" (CC BY 4.0). Check https://open-meteo.com/en/terms.
Coordinates are for the town, not the station. Add more with --lat and --lon.
"""
import argparse, csv, json, ssl, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

PLACES = {"CNB": (26.45, 80.35), "DDU": (25.28, 83.12), "NDLS": (28.64, 77.22), "LKO": (26.85, 80.92),
          "ALD": (25.44, 81.83), "PRYJ": (25.44, 81.83), "HWH": (22.58, 88.34), "BSB": (25.32, 82.99)}
HOURLY = ["temperature_2m", "relative_humidity_2m", "dew_point_2m", "wind_speed_10m", "visibility"]
URL = "https://archive-api.open-meteo.com/v1/archive"

try:  # Windows Pythons often lack a current certificate list: use certifi's if it is installed
    import certifi
    CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CONTEXT = ssl.create_default_context()


def fetch(lat, lon, start, end, variables):
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
                                "hourly": ",".join(variables), "timezone": "Asia/Kolkata"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{URL}?{q}", timeout=60, context=CONTEXT) as r:
                return json.load(r)["hourly"]
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 400 and "visibility" in detail and "visibility" in variables:
                print("visibility is not offered by this endpoint: continuing without it", file=sys.stderr)
                return fetch(lat, lon, start, end, [v for v in variables if v != "visibility"])
            if e.code == 429 or e.code >= 500:  # rate limited: wait and retry
                time.sleep(20 * (attempt + 1))
                continue
            sys.exit(f"Open-Meteo refused the request ({e.code}): {detail}")
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLCertVerificationError):
                sys.exit(f"certificate problem: {e.reason}\nCheck that your computer's date and time are right, then run: "
                         "pip install --upgrade certifi")
            time.sleep(5 * (attempt + 1))
            err = e
    sys.exit(f"could not reach Open-Meteo: {err}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("station")
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lon", type=float)
    ap.add_argument("--out", default="data/weather")
    a = ap.parse_args()
    code = a.station.upper()
    lat, lon = (a.lat, a.lon) if a.lat is not None and a.lon is not None else PLACES.get(code, (None, None))
    if lat is None:
        sys.exit(f"no coordinates for {code}: pass --lat and --lon")
    h = fetch(lat, lon, a.start, a.end, HOURLY)
    cols = ["time"] + [c for c in HOURLY if c in h]
    Path(a.out).mkdir(parents=True, exist_ok=True)
    path = Path(a.out) / f"{code}.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(zip(*(h[c] for c in cols)))
    print(f"{len(h['time'])} hourly rows -> {path} (columns: {', '.join(cols[1:])})")