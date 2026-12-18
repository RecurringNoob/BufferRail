import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eda_features  # noqa: E402


def planted(seed=0, trains=40, days=240):
    """Per run: a train effect, a day effect, and an upstream delay that carries 0.8 of the junction delay."""
    rng = np.random.default_rng(seed)
    t_eff = rng.gamma(2, 6, trains)
    d_eff = rng.normal(0, 8, days)
    rows = []
    start = pd.Timestamp("2025-11-01")
    for t in range(trains):
        for d in range(days):
            junction = max(0.0, t_eff[t] + d_eff[d] + rng.normal(0, 8))
            upstream = 0.8 * junction + rng.normal(0, 4)
            for seq, code, a in ((1, "UP", upstream), (2, "JJJ", junction)):
                rows.append(dict(train_number=str(10000 + t), category="MEX", start_date=start + pd.Timedelta(days=d),
                                 seq=seq, station_code=code, a=a, s=0, arr_off=600.0 + 60 * seq))
    return pd.DataFrame(rows)


def test_eda_recovers_planted_structure():
    out = eda_features.run(planted(), "JJJ")
    assert "A1 by category" in out and "(empty)" not in out
    line = [x for x in out.splitlines() if "1 stop(s) before" in x][0]
    corr = float(line.split("corr ")[1].split(",")[0])
    assert 0.85 < corr < 0.99  # junction delay was built from upstream delay plus small noise
    day = [x for x in out.splitlines() if "explained by the day" in x][0]
    assert 0.05 < float(day.rsplit(": ", 1)[1]) < 0.9  # a day effect was planted
    # trains differ persistently, so a train's own history is stable across halves of a month
    assert "corr" in out.split("first half against second half")[1].split("C  persistence")[0]
