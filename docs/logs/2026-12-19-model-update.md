# 2026-12-19: model update

What changed in the model, and the experiments behind it. Numbers are CNB unless stated (section 5 repeats the checks at four other junctions), single connections, weekly
expanding window, same cases for every variant being compared. Brier change is paired, with a 95% bootstrap interval
over dates; below zero is better. Seven winter months: Oct, Nov, Dec 2025, Feb 2026, Oct, Nov, Dec 2026 (8,764
cases). **January 2026 was held out** of sections 1 to 7 and used once, for a rule fixed in advance (section 8).

Everything runs from the ingested store, no raw parquet:

```bash
python scripts/store_backtest.py build/store.json.gz --month 2026-11 [--out cases.csv]
```

It reproduces the saved backtests (Nov 2026: 1,790 cases, base miss 15.9%, 81% independent sampling).

## Changes

1. **The fixed calibration correction is retired** (`CALIBRATION = None`; the old fit is `LEGACY_CALIBRATION`).
   Shown probabilities are now the raw model's.
2. **The advised gap is solved at `limit * buffer_factor(trip date)`** instead of `limit`: factor 0.7, and 0.5 for trips
   in December and January (`BUFFER_FACTOR`, `BUFFER_FACTOR_BY_MONTH`; sections 2, 6, 7, 8). New optional
   `buffer_limit` argument on `assess_connection` and `assess_trip`; the default is unchanged.
3. **Kernel weighting of reported delays exists but is off** (`REPORT_BANDWIDTH = None`).
4. **The API returns `advice_limit`** (the risk the advised gap is solved for, `limit * factor`) and the page words
   its advice with it. Before, the page said things like "slack meets your 10% target (minimum needed: 75 min)" and
   "no buffer reaches 10% risk" even when the gap had been solved at a tighter risk, which is false for the cases
   that have a gap at 10% but not at 5%.
5. `scripts/store_backtest.py`, with a buffer check, and tests. `scripts/backtest.py` uses the same month rule.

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
seven. January 2026 is section 8.

## 6. Full traffic at DDU and LKO

Stores built from the raw parquet with `--stations DDU` and `--stations LKO`: every train calling there (DDU 513
trains, against 139 seen through CNB; LKO 326). Same seven months and harness; 4,805 cases at DDU, 5,771 at LKO.

| Station | Observed miss | Raw Brier | Old correction | Old minus raw | Predicted raw / old |
| --- | --- | --- | --- | --- | --- |
| DDU | 17.1% | 0.1014 | 0.1013 | -0.0001 [-0.0007, +0.0005] | 15.9% / 17.9% |
| LKO | 22.8% | 0.1326 | 0.1318 | -0.0008 [-0.0015, -0.0002] | 19.8% / 21.8% |

At LKO the retired correction is slightly better than raw, because the raw model underpredicts there; at DDU it is
neutral. The correction's effect depends on the station, so retiring it rests on CNB, PRYJ and DDU-through-CNB, and
on January 2026 (section 8), not on every junction. Full traffic is harder than the CNB-train view of the same
junction: DDU's observed miss rate was 13.8% and is 17.1%, and the gap at factor 0.7 failed 7.6% and now 10.2%.

Advised gap, share still failing and median gap, by factor (raw probabilities, buffer solved at 0.10 x factor):

| Factor | CNB | DDU | LKO | Pooled |
| --- | --- | --- | --- | --- |
| 1.0 | 11.6%, 80 min | 13.3%, 62 | 14.2%, 86 | 12.8%, 80 |
| 0.8 | 9.8%, 94 | 11.0%, 75 | 12.4%, 103 | 10.9%, 93 |
| 0.7 | 9.0%, 103 | 10.2%, 85 | 11.6%, 110 | 10.1%, 103 |
| 0.6 | 8.2%, 113 | 9.4%, 95 | 10.5%, 122 | 9.2%, 112 |
| 0.5 | 7.1%, 124 | 8.2%, 106 | 9.4%, 135 | 8.0%, 125 |
| 0.4 | 6.2%, 140 | 7.5%, 117 | 8.3%, 148 | 7.1%, 138 |

Cases with no feasible gap are left out of these shares: at factor 0.7, 5.0% of LKO cases and 0.0% of DDU's.

Reported delay still helps: Brier 41% lower at DDU (3,781 cases, 0.0978 to 0.0577) and 32% at LKO (4,030 cases,
0.1261 to 0.0858). The sparse-pair fallback ideas were rerun and the negative result holds. DDU: 52% of cases use the
fallback, predicted 18.9% against 19.4% observed; copula -0.0001 [-0.0007, +0.0005]; blending in shared dates -0.0014
[-0.0030, +0.0001]. LKO: 43% fallback, predicted 21.3% against 24.3%; copula +0.0005 [+0.0001, +0.0010] to +0.0012
[+0.0005, +0.0020]; blending +0.0001 [-0.0018, +0.0020].

## 7. Choosing the factor

More stations would not settle it. At factor 0.7 the failing share varies 1.2 points (standard deviation) between
stations and 2.9 between months, and the stations share the same weather.

- **Leave one station out** (pick on the other two, pooled 10% or less, score on the held-out one): CNB 0.6 gave 8.2%
  (113 min); DDU 0.6 gave 9.4% (95 min); LKO 0.7 gave 11.6% (110 min). The best factor per station is 0.8, 0.6, 0.5.
- **Time split** (pick on Oct 2025 to Feb 2026, score on Oct to Dec 2026): factor 0.7 went from 9.6% to 10.6%; 0.6
  from 8.6% to 9.8%; 0.5 from 7.3% to 9.0%. The next winter fails about a point more than the fit period.
- **December is the problem month.** At factor 0.7, December failed 10.7% to 17.1% at every junction in both winters
  (Dec 2025: CNB 13.9%, DDU 10.7%, LKO 12.9%; Dec 2026: 12.7%, 17.1%, 16.6%). December pooled: 13.6% at 0.7 and 11.4%
  at 0.5; all other months: 9.0% and 7.0%. At factor 0.5, 16 of 21 station-months were within 10% (0.7: 12 of 21).
- In sample, with only two Decembers: 0.7 everywhere pooled 10.1%, 103 min, worst calendar month 13.6%; 0.6
  everywhere 9.2%, 112 min, 12.7%; 0.5 everywhere 8.0%, 125 min, 11.4%; 0.7 with 0.5 in December 9.5%, 107 min, 11.4%.
- In December at factor 0.5, 5.1% of cases (CNB 1.5%, DDU 1.9%, LKO 12.9%) have no gap that reaches 5% risk, because
  cancellation and tail risk alone exceed it. They are left out of the failing shares above; this is what the new
  `advice_limit` wording in the page is for.

The month-aware rule below was written down before January was run.

## 8. January 2026, held out and run once

Rule, criteria and data fixed first: `docs/logs/2026-12-19-jan2026-preregistration.md`. Factor 0.7 for Oct, Nov and
Feb; 0.5 for Dec and Jan. Pass: failing share 10.0% or less pooled over CNB, DDU, LKO (10.0 to 11.0% marginal, above
that a fail); worse than December's 11.4% under the same rule would mean the factor goes lower.

**Result: PASS.** 2,948 cases, advised gap (factor 0.5) failed **4.4%** (95% interval 3.6 to 5.3%), not worse than
December. CNB 4.0% (1,448 cases, median gap 179 min), DDU 3.7% (701, 139 min), LKO 5.9% (799, 168 min); no case was
without a gap. `store_backtest.py --month 2026-01 --station X` reproduces these through the shipped code path.

**But January was an easy month, so the test does not tell the rules apart.** Observed miss 18.6% (December 22.5%),
raw model predicted 18.9%. Failing share and median gap at each factor, January only (descriptive, not used to accept
the rule): 1.0 8.9%, 109 min; 0.8 7.5%, 127; 0.7 6.7%, 139; 0.6 5.5%, 148; **0.5 4.4%, 167**; 0.4 3.5%, 179. Even no
extra margin would have passed, and the rule advises gaps about 58 minutes longer than factor 1.0 and 28 longer than
0.7. A December-only rule (0.7 in January) would have failed 6.7% at 139 min, but choosing it now would be picking it
after seeing January, so it is untested. Only one January exists (the data starts in February 2025).

Other fresh-data checks: the retired correction overpredicts (21.2% against 18.6% observed) and scores slightly worse
than raw (Brier 0.1044 against 0.1033); reported delay lowers Brier 34% (2,257 cases, 0.0968 to 0.0635); 47% of cases
use the fallback.

**Decision: ship the rule as written** (the only rule validated as specified), accepting the long January gaps as the
safe side. **Revisit with winter 2026-27 data**: that is the first out-of-sample test of the 0.5 December and January
factor and of a December-only alternative.

## Caveats

Three junctions (CNB, DDU, LKO) on the Delhi to Howrah corridor, and at most two winters: the data starts in February
2025, so there is exactly one January. The label is the engine's own rule (arrival delay minus onward departure delay
above the slack left), so this measures delay forecasting, not whether a real onward train waited. Failing shares leave
out cases with no feasible gap (section 7). The factor was tested at limit 0.10 only; scaling to other limits is
untested. Several variants were tried in each experiment, so the intervals are somewhat optimistic. January 2026 has
now been used once; a change to the factor made after seeing it can only be validated by winter 2026-27.
