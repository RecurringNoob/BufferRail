# 2026-12-19: model update

What changed in the model, and the experiments behind it. Numbers are CNB unless stated (section 5 repeats the checks at four other junctions), single connections, weekly
expanding window, same cases for every variant being compared. Brier change is paired, with a 95% bootstrap interval
over dates; below zero is better. Seven winter months: Oct, Nov, Dec 2025, Feb 2026, Oct, Nov, Dec 2026 (8,764
cases). **January 2026 was not run** and is still the held-out test.

Everything runs from the ingested store, no raw parquet:

```bash
python scripts/store_backtest.py build/store.json.gz --month 2026-11 [--out cases.csv]
```

It reproduces the saved backtests (Nov 2026: 1,790 cases, base miss 15.9%, 81% independent sampling).

## Changes

1. **The fixed calibration correction is retired** (`CALIBRATION = None`; the old fit is `LEGACY_CALIBRATION`).
   Shown probabilities are now the raw model's.
2. **The advised gap is solved at `limit * BUFFER_FACTOR` (0.7)** instead of `limit`. New optional
   `buffer_limit` argument on `assess_connection` and `assess_trip`; the default is unchanged.
3. **Kernel weighting of reported delays exists but is off** (`REPORT_BANDWIDTH = None`).
4. `scripts/store_backtest.py`, with a buffer check, and three tests. `scripts/backtest.py` uses the same buffer rule.

## 1. The fixed correction scored worse than no correction

| Variant vs raw | All 7 months | 2026 only |
| --- | --- | --- |
| Fixed correction (0.0108, 0.8565) | +0.0008 [+0.0003, +0.0012] | +0.0011 [+0.0005, +0.0017] |
| Rolling intercept, last 28 days | -0.0006 [-0.0010, -0.0002] | -0.0009 [-0.0016, -0.0002] |
| Rolling intercept, all history | +0.0003 [-0.0001, +0.0006] | +0.0006 [+0.0003, +0.0010] |

The rolling intercept (refit each week on outcomes known before it) was not adopted: see section 2.
Mean predicted against observed miss rate for the fixed correction was too high in every 2026 month.

## 2. What the correction was really doing: a longer advised gap

Advised gap, share of cases that still failed (target 10% or less) and median gap:

| Variant | Pooled fail | Median gap |
| --- | --- | --- |
| Raw | 11.6% | 80 min |
| Fixed correction | 9.1% | 101 |
| Rolling intercept, 28 days | 11.7% | 78 |

So the correction passed the buffer target by lengthening the gap, at the cost of worse probabilities. Instead keep
the raw probabilities and solve the gap at a tighter limit. Chosen on the 2025 months, scored on 2026:

| Nominal limit | 2025 fail | 2025 median gap | 2026 fail | 2026 median gap |
| --- | --- | --- | --- | --- |
| 0.10 | 12.5% | 81 | 10.4% | 78 |
| 0.08 | 10.5% | 100 | 8.9% | 90 |
| **0.07** | **9.7%** | 106 | **8.2%** | 98 |
| 0.06 | 8.7% | 116 | 7.5% | 108 |
| 0.05 | 7.4% | 127 | 6.6% | 119 |

0.07 (factor 0.7) is the first limit meeting the target on 2025. On 2026 it gives 8.2% failing at a 98-minute
median gap, the same as the old correction (8.2%, 95 minutes). After this change the patched model gives: Nov 2025
6.4% (97 min), Dec 2025 13.9% (124), Nov 2026 7.4% (94), against 6.4%, 13.9%, 7.5% before.

**Limits.** December-like months still fail 12 to 16% at gaps near 100 minutes; Dec 2026 needs about 120 minutes
(limit 0.05) to reach 10.1%. The base miss rate moves between winters (23.3%, 21.5%, 15.9%, 21.8%) and no calibration
can anticipate it. The factor was tested at limit 0.10 only; scaling to other limits is untested.

## 3. Reported delay: the big gain is already in, kernel weighting is not worth it

6,261 cases with a report 3 stops before the junction (Brier): no report 0.0952; current method **0.0614**; kernel,
bandwidth 40 0.0604; bandwidth 20 0.0605; regression of recovery on lateness 0.0613.

- Kernel 40 against current: -0.0011 [-0.0019, -0.0002], better in 5 of 7 months, best of four variants tried.
- It was slightly worse at 121 to 180 minutes late (Brier 0.1160 against 0.1110) and made more of the worst
  underpredictions (14 missed connections predicted under 30%, against 9). On about 5% of reports over 120 minutes
  it predicted 15 or more points below the current method.
- It pairs the heavily delayed dates of train A with the same dates of train B, which is how it can move far in the
  tail (on the synthetic test data, 150 minutes late went from 0.87 to 0.57).
- Therefore off by default, like recency weighting. The mass check (`KERNEL_MIN_MASS`) falls back to the unweighted
  method when the report is outside the history.

## 4. Sparse-pair fallback: nothing to fix

3,568 of the 8,764 cases use independent sampling (fewer than 30 shared dates).

- Delays are only weakly dependent: median rank correlation of A's arrival and B's departure delay 0.13 (IQR 0.01
  to 0.24; 22% of pairs negative). Forcing independence on paired cases costs 0.0011 Brier (0.0916 against 0.0905).
- The fallback is calibrated: predicted 19.3% against 19.8% observed for trains with under 30 history dates;
  Brier 0.0995 there against 0.1040 for 30 to 59 dates, so short histories are not the weak spot.
- Gaussian copula with pooled correlation 0.1 to 0.5: +0.0001 to +0.0003, intervals include zero.
- Blending in the pair's own shared dates: -0.0016 overall (Nov 2025 0.0860 to 0.0764), but 0.0000 on 2026.
- Shrinking toward the observed miss rate of the same 15-minute slack bin: worse at every strength.
- The Nov 2026 overprediction is a base-rate shift across all pairs, not a fallback problem.

## 5. Other stations

Same checks at PRYJ, DDU, TDL and LKO, same seven months, 31,590 cases with CNB (5,244 to 8,764 per station). The store
only holds trains that also call at CNB, so these are corridor trains seen at other junctions, not each junction's
full traffic (a real second station needs its own ingest, `--stations DDU`). The 0.7 factor and the decision to
retire the correction were made on CNB, so this is out of sample by station. The same command runs any of them:

```bash
python scripts/store_backtest.py build/store.json.gz --station DDU --month 2026-11
```

**Probabilities.** Brier of the raw model and of the retired correction; "old minus raw" is paired, 95% interval
over station-days.

| Station | Cases | Observed miss | Raw | Old correction | Old minus raw |
| --- | --- | --- | --- | --- | --- |
| CNB | 8,764 | 20.1% | 0.0955 | 0.0963 | +0.0008 [+0.0003, +0.0012] |
| PRYJ | 5,781 | 14.1% | 0.0974 | 0.0983 | +0.0009 [+0.0003, +0.0015] |
| DDU | 5,315 | 13.8% | 0.1007 | 0.1017 | +0.0010 [+0.0004, +0.0016] |
| TDL | 6,486 | 15.1% | 0.0974 | 0.0970 | -0.0004 [-0.0011, +0.0003] |
| LKO | 5,244 | 23.1% | 0.1204 | 0.1200 | -0.0004 [-0.0012, +0.0004] |
| All | 31,590 | 17.4% | 0.1012 | 0.1017 | +0.0004 [+0.0001, +0.0007] |

The correction hurts at CNB, PRYJ and DDU and is neutral at TDL and LKO (slightly better, not significant). It
adds about 2 points of predicted risk everywhere: too much where the miss rate is lower (DDU: 17.3% predicted,
13.8% observed) and about right at LKO, where the raw model underpredicts (19.8% against 23.1%). A fit made on CNB
does not transfer, which supports retiring it, but the pooled gain (0.0004) is much smaller than CNB's alone, so
section 1 should be read as a CNB result.

**Advised gap.** Share of cases that still failed (target 10% or less) and median gap:

| Station | Raw, limit 0.10 | Old correction | Shipped (raw, limit 0.07) |
| --- | --- | --- | --- |
| CNB | 11.6%, 80 min | 9.1%, 101 | 9.0%, 103 |
| PRYJ | 10.8%, 71 | 8.2%, 93 | 8.0%, 93 |
| DDU | 10.5%, 78 | 7.6%, 103 | 7.6%, 104 |
| TDL | 12.7%, 46 | 9.9%, 61 | 9.7%, 62 |
| LKO | 14.0%, 85 | 11.4%, 104 | 11.4%, 104 |
| All | 11.9%, 72 | 9.2%, 95 | 9.1%, 96 |

The shipped rule matches the old correction at every station to within about 0.2 points and a few minutes, and meets
the target pooled and at 4 of 5 stations; LKO is at 11.4%. By month (shipped rule) the failing share ranges from
2.6% (DDU, Feb 2026) to 19.5% (LKO, Oct 2026). December 2025 is the worst month at four of five stations (CNB
13.9%, PRYJ 12.3%, DDU 11.7%, TDL 17.6%); at LKO it is second (14.5%) after Oct 2026.

**Reported delay.** Brier falls with a report 3 stops before the junction at every station: CNB 35%, PRYJ 32%,
DDU 35%, TDL 43%, LKO 39% (37% pooled, 22,751 cases).

**Conclusions.** Nothing in section 1 to 3 needs reverting. The buffer rule transfers; the reported-delay gain is
the most consistent result; retiring the correction is right overall but is only clearly better at three of five
stations. The kernel was not rerun here (it stays off).

**Limits.** Not five independent stations: the trains overlap across junctions, so the intervals are somewhat too
narrow, and the corridor is the same (Delhi to Howrah main line). The months used to choose 0.7 are among the
seven. January 2026 is still untouched.

## Caveats

CNB for the choices above, and four other junctions seen only through CNB-calling trains (section 5). The label is the engine's own rule (arrival delay minus onward departure delay above the slack
left), so this measures delay forecasting, not whether a real onward train waited. The months used to pick 0.7 are
also among the seven used to compare variants. Several variants were tried in each experiment, so the intervals are
somewhat optimistic. January 2026 is still the one untouched test.
