"""Turns an itinerary into engine inputs. Times are absolute minutes: date.toordinal() * 1440 + offset."""
import json, zlib
from bisect import bisect_right
from datetime import date

import numpy as np

from engine.risk import Connection, Series, assess_connection, assess_trip

RAN, FAILED = 0, 1
SEASON = {11, 12, 1, 2}
MIN_SEASON, MIN_STATUS = 30, 20
MIN_REPORT = 20  # past runs that must carry both stops before a reported delay is used
LOOK_BACK, LOOK_AHEAD, MAX_CANDIDATES = 360, 1440, 20
# The logistic correction of delay risk (intercept, slope) fitted on the November and December 2025 backtests at
# CNB is retired: on seven winter months it scored worse than the raw model (Brier +0.0008, 95% interval
# +0.0003 to +0.0012), and its only job, a longer advised gap, is now done by BUFFER_FACTOR. Kept for reference
# and for the engine tests. See docs/logs/2026-12-19-model-update.md.
LEGACY_CALIBRATION = (0.0108, 0.8565)
CALIBRATION = None
# The advised gap is solved for a miss risk of limit * buffer_factor(trip date), while the shown probabilities stay
# raw. BUFFER_FACTOR 0.7 reproduces what the retired correction did to the gap (8.2% of advised gaps failing on the
# 2026 backtests at CNB, median 98 min; chosen on the 2025 months only). December and January use 0.5: December was
# the worst month at CNB, DDU and LKO in both winters (13.6% of gaps failing at 0.7 against 9.0% in other months).
# The rule was written down before January 2026 was run (docs/logs/2026-12-19-jan2026-preregistration.md) and passed
# there: 4.4% failing, median gap 167 min, 2,948 cases at the three junctions. January turned out to be easy
# (factor 1.0 would have given 8.9%), so 0.5 is conservative there. Revisit with winter 2026-27 data.
BUFFER_FACTOR = 0.7
BUFFER_FACTOR_BY_MONTH = {12: 0.5, 1: 0.5}


def buffer_factor(trip_date) -> float:
    """Share of the requested miss risk that the advised gap is solved for, by the month of the trip date."""
    return BUFFER_FACTOR_BY_MONTH.get(trip_date.month, BUFFER_FACTOR)


# Reported delays, optional kernel weighting: past runs whose delay at the reported stop was close to the reported
# one count more (Gaussian kernel, bandwidth in minutes; None = every run counts the same). OFF: on seven winter
# months at CNB, bandwidth 40 gained only 0.0011 Brier (interval -0.0019 to -0.0002, best of four variants tried),
# was slightly worse at 121 to 180 minutes late, and made more of the worst underpredictions (14 against 9 missed
# connections predicted under 30%). If the report is far outside what past runs showed (less than KERNEL_MIN_MASS
# runs' worth of weight within reach), the weights would only pick out the few most extreme runs, so the
# unweighted method is used even when this is on.
REPORT_BANDWIDTH = None
KERNEL_MIN_MASS = 10
# Recency weighting of delay history: a date `age` days before the trip counts 0.5 ** (age / HALF_LIFE).
# None = off (every date counts the same). CALIBRATION was fitted without it, so check calibration again
# on a backtest before turning this on.
# The intervals are bootstrap ranges over the past runs. They show how much the estimate would move
# with a different draw of history, not how wrong the model can be on a new winter.
INTERVAL_BASIS = "sampling"
MAX_SHOWN = 6
HALF_LIFE = None


class BadRequest(ValueError):
    pass


def clock(t):
    return f"{date.fromordinal(t // 1440).isoformat()} {t % 1440 // 60:02d}:{t % 60:02d}"


class Planner:
    def __init__(self, store):
        self.store, self.cache = store, {}

    def _load(self, table, keys):
        missing = [k for k in keys if (table, k) not in self.cache]
        if missing:
            got = self.store.get_many(table, missing)
            for k in missing:
                self.cache[(table, k)] = got.get(k)
        return [self.cache[(table, k)] for k in keys]

    def meta(self):
        return self._load("timetable", [("META", "META")])[0] or {"data_version": "none"}

    @staticmethod
    def training(meta, cutoff=None):
        """What the answer was built from: the history window actually used, and where it came from.
        A replay only sees runs before its date, so its window ends the day before."""
        out = dict(meta)
        out.setdefault("sources", [])
        last = meta.get("to")
        if cutoff is not None and last:
            out["history_to"] = min(last, date.fromordinal(cutoff - 1).isoformat())
        elif last:
            out["history_to"] = last
        return out

    def train(self, number):
        return self._load("timetable", [(f"T#{number}", "META")])[0]

    def scheduled(self, number, station, field, start, default):
        """Scheduled offset in force for the run starting on `start`, and whether that run is on record.
        field: 'ar' arrival or 'dp' departure."""
        h = self.history(number, station)
        if h and field in h:
            for k in range(bisect_right(h["d"], start) - 1, -1, -1):
                if h[field][k] is not None:
                    return h[field][k], h["d"][k] == start
        return default, False

    def leg(self, spec, earliest=None, on=None, dated=False):
        """One run of a train between two halts: boarding on date `on`, or first departure >= `earliest`.
        With `dated`, use the schedule of that date instead of the latest one (replay and backtest)."""
        number, frm, to = spec["train"], spec["from"].upper(), spec["to"].upper()
        t = self.train(number)
        if not t:
            raise BadRequest(f"train {number} is not in the data")
        codes = [s[0] for s in t["stops"]]
        if frm not in codes or to not in codes[codes.index(frm) + 1:]:
            raise BadRequest(f"train {number} does not call at {frm} and then {to}")
        i = codes.index(frm)
        j = codes.index(to, i + 1)
        dep_off, arr_off = t["stops"][i][2], t["stops"][j][1]
        if dep_off is None or arr_off is None:
            raise BadRequest(f"train {number} has no scheduled time at {frm} or {to}")
        if on is not None:
            starts = [on.toordinal() - dep_off // 1440]
        else:  # a full week, so weekly trains are found; one day early in case an older schedule was later
            first = (earliest - dep_off + 1439) // 1440
            starts = range(first - 1, first + 8)
        for start in starts:
            d, r, recorded = dep_off, arr_off, False
            if dated:
                d, recorded = self.scheduled(number, frm, "dp", start, dep_off)
                r, _ = self.scheduled(number, to, "ar", start, arr_off)
            if earliest is not None and start * 1440 + d < earliest:
                continue
            if recorded or date.fromordinal(start).weekday() in t["days"]:
                return dict(train=number, name=t["name"], category=t["category"], frm=frm, to=to, start=start,
                            dep_off=d, arr_off=r, dep=start * 1440 + d, arr=start * 1440 + r)
        raise BadRequest(f"train {number} does not run from {frm} at that time")

    def history(self, number, station):
        return self._load("delay_stats", [(f"T#{number}", f"S#{station}")])[0]

    def series(self, leg, station, field, offset, trip_day, cutoff):
        """field: 'a' arrival or 'p' departure. With a cutoff, only events that happened before it are used."""
        h = self.history(leg["train"], station)
        day_off = offset // 1440
        rows = [(d, v) for d, v, s in zip(h["d"], h[field], h["s"])
                if s == RAN and v is not None and (cutoff is None or d + day_off < cutoff)] if h else []
        return self._series_from(rows, leg, trip_day)

    def _series_from(self, rows, leg, trip_day, weights=None):
        """(date, delay) rows to a Series: winter filter, alignment to the trip date, optional weights
        (`weights`, one per row) and optional recency weights."""
        keep = list(range(len(rows)))
        season = [i for i in keep if date.fromordinal(rows[i][0]).month in SEASON]
        if date.fromordinal(trip_day).month in SEASON and len(season) >= MIN_SEASON:
            keep = season
        d = np.array([rows[i][0] for i in keep], int) - (leg["start"] - trip_day)
        v = np.array([rows[i][1] for i in keep], float)
        w = None if weights is None else np.asarray(weights, float)[keep]
        if HALF_LIFE and len(d):  # d is aligned to the trip date, so both legs of a pair get the same weight
            recent = 0.5 ** (np.maximum(trip_day - d, 0) / HALF_LIFE)
            w = recent if w is None else w * recent
        return Series(d, v, v, w)

    def report_series(self, leg, report, trip_day, cutoff, onward=False):
        """Delays of `leg` at the change station, given that the train is already `report["delay_min"]` late at
        another stop: that delay plus what the train added or lost between the two stops on each past date.
        First train (onward False): arrival delays at the end of the leg, report taken before it.
        Onward train (onward True): departure delays at the start of the leg, report taken before it.
        None where fewer than MIN_REPORT past runs have both stops (the report is then not used)."""
        end, field, offset = (leg["frm"], "p", leg["dep_off"]) if onward else (leg["to"], "a", leg["arr_off"])
        h_end, h_up = self.history(leg["train"], end), self.history(leg["train"], report["station"])
        if not h_end or not h_up:
            return None
        up = {d: (a if a is not None else p) for d, a, p, s in zip(h_up["d"], h_up["a"], h_up["p"], h_up["s"])
              if s == RAN and (a is not None or p is not None)}
        day_off = offset // 1440
        found = [(d, v, up[d]) for d, v, s in zip(h_end["d"], h_end[field], h_end["s"])
                 if s == RAN and v is not None and d in up and (cutoff is None or d + day_off < cutoff)]
        if len(found) < MIN_REPORT:
            return None
        rows = [(d, report["delay_min"] + v - u) for d, v, u in found]
        weights = None
        if REPORT_BANDWIDTH:  # runs that were as late at the reported stop as this one count more
            gap = np.array([u for _, _, u in found], float) - report["delay_min"]
            near = np.exp(-0.5 * (gap / REPORT_BANDWIDTH) ** 2)
            weights = near + 1e-6 if near.sum() >= KERNEL_MIN_MASS else None  # else too few look like this one
        return self._series_from(rows, leg, trip_day, weights)

    def parse_report(self, req, leg, key="current"):
        """The traveller's report: {"station": code, "delay_min": minutes} or None.
        key "current": the first train, a stop before the change station. key "onward": the onward train,
        a stop before the one where it leaves the change station."""
        raw = req.get(key)
        if raw is None:
            return None
        try:
            station, delay = str(raw["station"]).upper(), float(raw["delay_min"])
        except (KeyError, TypeError, ValueError) as e:
            raise BadRequest(f'{key} must be {{"station": code, "delay_min": number}}') from e
        codes = [x[0] for x in self.train(leg["train"])["stops"]]
        if not -60 <= delay <= 1440:
            raise BadRequest(f"{key} delay_min must be between -60 and 1440")
        end = leg["frm"] if key == "onward" else leg["to"]
        if station not in codes or codes.index(station) >= codes.index(end):
            where = f"before it leaves {end}" if key == "onward" else f"before {end}"
            raise BadRequest(f"train {leg['train']} does not call at {station} {where}")
        return {"station": station, "delay_min": delay}

    def fail_rate(self, leg, station, offset, cutoff):
        """Share of runs that never served the station. None where only the older source has data.
        `offset` is the scheduled minutes from the run's start to the event, so a run counts once its event
        (not its start) is before the cutoff, as in series()."""
        h = self.history(leg["train"], station)
        if not h:
            return None
        day_off = offset // 1440
        s = [s for d, s, n in zip(h["d"], h["s"], h["n"])
             if n and s in (RAN, FAILED) and (cutoff is None or d + day_off < cutoff)]
        return s.count(FAILED) / len(s) if len(s) >= MIN_STATUS else None

    def connection(self, a, b, first, trip_day, cutoff, a_series=None, b_series=None):
        """a_series, b_series: replace train A's arrival and train B's departure delays (reported delays, see
        report_series)."""
        station = a["to"]
        rates = [self.fail_rate(b, station, b["dep_off"], cutoff), self.fail_rate(b, b["to"], b["arr_off"], cutoff)]
        rate_a = self.fail_rate(a, station, a["arr_off"], cutoff) if first else 0.0
        covered = rate_a is not None and None not in rates
        p = 1 - (1 - (rate_a or 0.0)) * (1 - max(r or 0.0 for r in rates))
        conn = Connection(a_series if a_series is not None else self.series(a, station, "a", a["arr_off"], trip_day, cutoff),
                          b_series if b_series is not None else self.series(b, station, "p", b["dep_off"], trip_day, cutoff),
                          float(b["dep"] - a["arr"]), p if covered else 0.0)
        return conn, covered

    def assess(self, req, cutoff=None):
        try:
            legs_in = req["legs"]
            day = date.fromisoformat(req["date"])
            m = float(req.get("min_transfer", 10))
            limit = float(req.get("limit", 0.10))
            if not 2 <= len(legs_in) <= 4 or not 0 <= m <= 240 or not 0 < limit < 1:
                raise BadRequest("need 2-4 legs, min_transfer 0-240 and limit between 0 and 1")
            dated = cutoff is not None
            legs = [self.leg(legs_in[0], on=day, dated=dated)]
            for spec in legs_in[1:]:
                if spec["from"].upper() != legs[-1]["to"]:
                    raise BadRequest("each leg must start where the previous one ends")
                legs.append(self.leg(spec, earliest=legs[-1]["arr"], dated=dated))
        except (KeyError, TypeError, AttributeError) as e:
            raise BadRequest(f"malformed request: {e}") from e
        except BadRequest:
            raise
        except ValueError as e:
            raise BadRequest(str(e)) from e

        meta = self.meta()
        seed = zlib.crc32(json.dumps([req, meta["data_version"], cutoff], sort_keys=True).encode())
        report = self.parse_report(req, legs[0])
        a_series = self.report_series(legs[0], report, day.toordinal(), cutoff) if report else None
        onward = self.parse_report(req, legs[1], "onward")
        b_series = self.report_series(legs[1], onward, day.toordinal(), cutoff, onward=True) if onward else None
        # A reported delay changes what the history means, so the correction fitted without it is not applied.
        calibration = CALIBRATION if a_series is None and b_series is None else None
        built = [self.connection(a, b, i == 0, day.toordinal(), cutoff, a_series if i == 0 else None,
                                 b_series if i == 0 else None)
                 for i, (a, b) in enumerate(zip(legs, legs[1:]))]
        try:
            trip = assess_trip([c for c, _ in built], m, limit, seed=seed, calibration=calibration,
                               buffer_limit=limit * buffer_factor(day))
        except ValueError as e:
            raise BadRequest(str(e)) from e

        connections = []
        for (a, b), r, (conn, covered) in zip(zip(legs, legs[1:]), trip.connections, built):
            connections.append(dict(
                station=a["to"], from_train=a["train"], to_train=b["train"],
                arrives=clock(a["arr"]), departs=clock(b["dep"]), slack_min=conn.slack,
                p_miss=r.p_miss, interval=[r.ci_low, r.ci_high], interval_basis=INTERVAL_BASIS,
                history_days=r.n_paired, method=r.method,
                low_data=r.low_data, recommended_slack_min=r.buffer_min,
                cancellation_risk=r.p_cancel if covered else None))
        return dict(
            connections=connections,
            trip=dict(p_success=trip.p_success, interval=[trip.ci_low, trip.ci_high], method=trip.method,
                      interval_basis=INTERVAL_BASIS),
            alternatives=self.alternatives(legs, day.toordinal(), m, limit, cutoff, seed, a_series, calibration, b_series),
            limit=limit, advice_limit=round(limit * buffer_factor(day), 4), min_transfer=m,
            data=self.training(meta, cutoff),
            current_report=None if report is None else dict(
                **report, used=a_series is not None, history_days=0 if a_series is None else len(a_series.arr)),
            onward_report=None if onward is None else dict(
                **onward, used=b_series is not None, history_days=0 if b_series is None else len(b_series.arr))), legs

    def alternatives(self, legs, trip_day, m, limit, cutoff, seed, a_series=None, calibration=CALIBRATION,
                     b_series=None):
        """Other trains for the last connection."""
        a, planned = legs[-2], legs[-1]
        station, dest = a["to"], planned["to"]
        numbers = [sk.rsplit("#", 1)[1] for sk, _ in self.store.query("departures", f"ST#{station}")]
        self._load("timetable", [(f"T#{n}", "META") for n in numbers])
        if cutoff is not None:  # dated schedules need the histories up front; fetch them in batches
            self._load("delay_stats", [(f"T#{n}", f"S#{s}") for n in numbers for s in (station, dest)])
        found = []
        for n in numbers:
            if n in (a["train"], planned["train"]):
                continue
            try:
                leg = self.leg({"train": n, "from": station, "to": dest}, earliest=a["arr"] - LOOK_BACK,
                               dated=cutoff is not None)
            except BadRequest:
                continue
            if leg["dep"] <= a["arr"] + LOOK_AHEAD:
                found.append(leg)
        found = sorted(found, key=lambda x: x["dep"])[:MAX_CANDIDATES]
        self._load("delay_stats", [(f"T#{x['train']}", f"S#{s}") for x in found for s in (station, dest)])
        out = []
        for leg in [planned] + found:
            two = len(legs) == 2  # reports describe the planned pair, so only the last connection of a 2-leg trip uses them
            conn, _ = self.connection(a, leg, two, trip_day, cutoff, a_series if two else None,
                                      b_series if two and leg is planned else None)
            arrival = self.series(leg, dest, "a", leg["arr_off"], trip_day, cutoff)
            if not len(arrival.arr) and leg is not planned:
                continue
            try:
                r = assess_connection(conn, m, limit, seed=seed, n_boot=500, calibration=calibration)
            except ValueError:
                continue
            typical = int(np.median(arrival.arr)) if len(arrival.arr) else 0  # no history: the timetable's time
            out.append(dict(train=leg["train"], name=leg["name"], departs=clock(leg["dep"]),
                            likely_arrival=clock(leg["arr"] + typical),
                            p_miss=r.p_miss, within_limit=r.p_miss <= limit, low_data=r.low_data or not len(arrival.arr),
                            planned=leg is planned))
        ranked = sorted(out, key=lambda x: (not x["within_limit"],
                                            x["likely_arrival"] if x["within_limit"] else x["p_miss"]))
        top = ranked[:MAX_SHOWN]
        if not any(x["planned"] for x in top):  # the traveller's own train is always shown, so it can be compared
            own = next((x for x in ranked if x["planned"]), None)
            if own:
                top = top[:MAX_SHOWN - 1] + [own]
        return top

    def outcome(self, a, b, m):
        """What happened on these two runs, by the engine's own rule: the connection is missed when the arrival
        delay minus the onward departure delay (never below zero) exceeds the slack left after the minimum
        transfer. Also missed if either train never served the change station or B never reached its destination.
        Delays are minutes against the schedule; missed is None where the run has no record."""
        def on_record(leg, station, field):
            h = self.history(leg["train"], station)
            if not h or leg["start"] not in h["d"]:
                return None, None
            i = h["d"].index(leg["start"])
            return h["s"][i], (h[field][i] if h["s"][i] == RAN else None)

        station = a["to"]
        state_a, arrived = on_record(a, station, "a")
        state_b, departed = on_record(b, station, "p")
        state_end = on_record(b, b["to"], "a")[0]
        if FAILED in (state_a, state_b, state_end):
            return dict(arrived=arrived, departed=departed, missed=True)
        if arrived is None or departed is None:
            return dict(arrived=arrived, departed=departed, missed=None)
        missed = bool(arrived - max(departed, 0) > b["dep"] - a["arr"] - m)
        return dict(arrived=arrived, departed=departed, missed=missed)

    def replay(self, req):
        """What would have been said using only earlier events, then what happened."""
        try:
            cutoff = date.fromisoformat(req["date"]).toordinal()
        except (KeyError, ValueError) as e:
            raise BadRequest("date must be YYYY-MM-DD") from e
        said, legs = self.assess(req, cutoff=cutoff)
        outcome = []
        for a, b in zip(legs, legs[1:]):
            o = self.outcome(a, b, said["min_transfer"])
            outcome.append(dict(
                station=a["to"],
                arrived=None if o["arrived"] is None else clock(a["arr"] + o["arrived"]),
                departed=None if o["departed"] is None else clock(b["dep"] + o["departed"]),
                missed=o["missed"]))
        return dict(known_then=said, outcome=outcome)
