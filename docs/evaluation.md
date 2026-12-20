# Evaluation

How the model was tested, what held up, what did not, and what the tests cannot tell you. The method is in [methodology.md](methodology.md). The dated experiment logs are in [logs/](logs/) and the saved outputs in [results/](results/); this page is the consolidated view.

## Protocol

- **Weekly expanding window.** Each week is scored using only runs whose event happened before that week began. Nothing from the future is used. The planner is the same code the API runs (`Planner.assess`), so a backtest scores what a user would have seen.
- **Cases.** Scheduled connections at a junction with slack between the minimum transfer time and 180 minutes beyond it, up to 300 train pairs per month (seed 0), every day of the month. A case is one pair on one day.
- **Label.** Whether the connection was missed on that day under the engine's own rule (`Planner.outcome`, see [methodology §1](methodology.md#1-what-missing-a-connection-means-here)). This measures delay forecasting, not whether a real onward train waited.
- **Metrics.** Brier score (lower is better) for probabilities. For the advised gap: the share of cases in which the connection still failed when the advised gap was used, against a target of 10% or less, and the median gap. Brier changes are paired and come with a 95% bootstrap interval over dates (or station-days), so one very bad day cannot dominate.
- **Data.** Delay history for 2025-02-08 to 2026-12-17 from two configs of one public dataset (28.2 million stop rows). Experiments were run at Kanpur Central (CNB); later checks added PRYJ, DDU, TDL and LKO through trains that also call at CNB, and full traffic at DDU and LKO.
- **Months.** Seven winter months were used to compare variants: Oct, Nov, Dec 2025, Feb 2026, and Oct, Nov, Dec 2026 (8,764 cases at CNB). **January 2026 was held out** of every choice and run once, on a rule written down beforehand ([pre-registration](logs/2026-12-19-jan2026-preregistration.md)).

## Reported delay

The largest effect found. Reports are simulated from each run's actual delay at the stop K stops before the junction (a traveller could read that value on the day).

**At CNB, change in Brier against the same model without the report** (negative is better):

| Run | Cases | Change (95% CI by date) |
| --- | --- | --- |
| Dec 2025, 3 stops before | 1,072 | −0.0394 (−0.0562 to −0.0248) |
| Dec 2025, 6 stops before | 887 | −0.0258 (−0.0410 to −0.0117) |
| Nov 2026, 3 stops before | 1,115 | −0.0274 (−0.0359 to −0.0198) |
| Nov 2026, 6 stops before | 756 | −0.0293 (−0.0405 to −0.0193) |

**Across stations** (3 stops before, seven winter months, relative fall in Brier): CNB 35%, PRYJ 32%, DDU 35%, TDL 43%, LKO 39%, pooled 37% (22,751 cases). With full traffic: DDU 41% (3,781 cases, 0.0978 to 0.0577) and LKO 32% (4,030 cases, 0.1261 to 0.0858).

**Held-out January 2026:** Brier 34% lower (2,257 cases, 0.0968 to 0.0635).

**Why:** delay at CNB is explained by delay at an upstream stop with R² 0.89 (1 stop before), 0.78 (3 stops) and 0.63 (6 stops), against 0.42 to 0.47 from the train's own average. The slope is about 1.

**Where it is off:** slightly high at the low end in Nov 2026 (reports under 10 minutes late: about 5 to 7% predicted against 1% observed) and for 60+ minute reports in Dec 2025 (48% predicted against 41%). In a synthetic check where fog hit every train at once, the method overstated risk (Brier 0.0437 against 0.0232), which is why it is documented as a known weakness.

**Onward-train report (optional).** Dec 2025 alone −0.0049 (−0.0081 to −0.0013); Nov 2026 alone −0.0005 (−0.0024 to +0.0015). On Nov 2026's 661 cases with both reports, both against first-train only is −0.0025 (−0.0050 to −0.0002); both against none is −0.0310, of which the first-train report is −0.0285. It helps mainly when the onward train is reported 30+ minutes late (observed miss 7.7% against 15.8%) and is overconfident at the extremes. Kept as an optional input, not a headline.

## Advised gap

The target: of the connections where the advised gap was used, at most 10% should still fail. All shares leave out cases with no feasible gap.

**By factor, full traffic at three junctions, seven winter months** (share still failing, median gap):

| Factor | CNB | DDU | LKO | Pooled |
| --- | --- | --- | --- | --- |
| 1.0 (solve at the limit) | 11.6%, 80 min | 13.3%, 62 | 14.2%, 86 | 12.8%, 80 |
| 0.8 | 9.8%, 94 | 11.0%, 75 | 12.4%, 103 | 10.9%, 93 |
| **0.7** | 9.0%, 103 | 10.2%, 85 | 11.6%, 110 | 10.1%, 103 |
| 0.6 | 8.2%, 113 | 9.4%, 95 | 10.5%, 122 | 9.2%, 112 |
| 0.5 | 7.1%, 124 | 8.2%, 106 | 9.4%, 135 | 8.0%, 125 |
| 0.4 | 6.2%, 140 | 7.5%, 117 | 8.3%, 148 | 7.1%, 138 |

**December is the problem month.** At factor 0.7, December failed 10.7% to 17.1% at every junction in both winters (Dec 2025: CNB 13.9%, DDU 10.7%, LKO 12.9%; Dec 2026: 12.7%, 17.1%, 16.6%). December pooled: 13.6% at 0.7 and 11.4% at 0.5; every other month: 9.0% and 7.0%. That is why December and January use 0.5. The shipped rule (0.7, with 0.5 in December and January) failed 9.5% pooled over the seven months, with a median gap of 107 minutes. That figure is in sample: the same months were used to choose it.

**Factor choice is not very sensitive but not free.** A time split (pick on Oct 2025 to Feb 2026, score on Oct to Dec 2026) took factor 0.7 from 9.6% to 10.6% failing. Leaving one station out, the best factor per station was 0.8, 0.6 and 0.5. More stations would not settle it, because they share the same weather.

### Held-out January 2026

Rule, criteria and data fixed first. Pass meant 10.0% or less pooled over CNB, DDU and LKO.

**Result: pass.** 2,948 cases, advised gap failed **4.4%** (95% interval 3.6 to 5.3%). CNB 4.0% (1,448 cases, median gap 179 min), DDU 3.7% (701, 139 min), LKO 5.9% (799, 168 min); no case lacked a gap.

**January was an easy month, so the test does not separate the rules.** Observed miss 18.6% (December 22.5%); the raw model predicted 18.9%. By factor, January only, descriptive: 1.0 failed 8.9% (109 min), 0.8 7.5% (127), 0.7 6.7% (139), 0.6 5.5% (148), **0.5 4.4% (167)**, 0.4 3.5% (179). Even no extra margin would have passed. The rule advises gaps about 58 minutes longer than factor 1.0 in January. A December-only rule (0.7 in January) would have failed 6.7%, but choosing it now would be picking it after seeing January. There is exactly one January in the data. Winter 2026-27 is the first real out-of-sample test of the December and January factor.

## Calibration of probabilities

Shown probabilities are the raw model's. A fixed two-parameter logistic correction (fitted on Nov and Dec 2025 at CNB) was used until 19 December and then retired.

- At CNB over seven months: raw Brier 0.0955, with the correction 0.0963 (correction minus raw +0.0008, interval +0.0003 to +0.0012). Pooled over five stations: raw 0.1012, corrected 0.1017 (+0.0004, +0.0001 to +0.0007).
- It adds about 2 points of predicted risk everywhere, which is too much where the miss rate is low and about right at LKO, where the raw model underpredicts (19.8% predicted against 23.1% observed). A fit on one station does not transfer.
- On held-out January it overpredicted (21.2% against 18.6% observed) and scored slightly worse than raw (0.1044 against 0.1033).

Raw predictions are close to observed miss rates overall (January: 18.9% against 18.6%), but not at every station (LKO is underpredicted, DDU overpredicted). A fixed correction cannot anticipate a bad month.

## Negative results

Each of these was built and tested, helped somewhere, and did not hold on a winter it was not tuned on. All are off.

| Idea | What happened | Where |
| --- | --- | --- |
| Recency weighting (half-life 14 to 60 days) | Helped in 2025 (Nov −0.0075 at 21 or 30 days; Dec −0.0039 at 21, −0.0057 at 14). Did not validate on Nov 2026 (+0.0011, interval −0.0014 to +0.0036) and the advised gap failed more often (9.2% against 7.5%). | [model-experiments.md](model-experiments.md) |
| Fog from reanalysis weather | Fit on Dec 2025, scored on Dec 2026: worse (+0.0017 window, +0.0041 day). | [model-experiments.md](model-experiments.md) |
| Recent junction delays | No gain within a month, worse across months. | [model-experiments.md](model-experiments.md) |
| Kernel weighting of reported delays | Past runs with a delay near the reported one weigh more. Bandwidth 40 gained only 0.0011 Brier on seven months (best of four variants, so optimistic). Present in code, off. | [logs/2026-12-19-model-update.md](logs/2026-12-19-model-update.md) |
| Fixes for sparse pairs (copula, blending shared dates) | No reliable gain at DDU or LKO, where 43 to 52% of cases use the independent fallback. LKO copula +0.0005 to +0.0012 (worse). | [logs/2026-12-19-model-update.md](logs/2026-12-19-model-update.md) |
| Fixed calibration correction | Retired, see above. | here |

A day-level oracle signal (knowing which days are bad) would have gained only about 0.0005 Brier, and miscalibration accounts for only 0.003 to 0.006 of Brier. So the room is in discrimination, and the one input that adds it is the traveller's own report.

## What the data shows

At CNB (41,870 runs, 40.3% late by 30+ minutes): the previous run's delay has correlation 0.44 with the next after removing the train's mean (a 7-run mean gives 0.34); the day explains about 11% of the variance; each train's late share is stable but its 90th percentile is not. The monthly late-30 share moved a lot: 40% Nov 2025, 55% Dec 2025, 52% Jan 2026, 47% Nov 2026, 35% Dec 2026 (partial). One winter is not a reliable guide to the next, which is the reason for the conservative advised gap. Details in [data-findings.md](data-findings.md).

## Threats to validity

- **One corridor.** CNB, DDU and LKO (and PRYJ, TDL through CNB trains) are all on the Delhi to Howrah line. The stations are not independent: trains overlap and they share weather, so intervals across stations are somewhat too narrow.
- **Simulated reports.** The reported-delay gains replay actual delays as if reported. A real traveller's report is noisier and may be late or wrong.
- **Choices made on the test months.** Factor 0.7 was chosen on 2025 months, and 0.5 for December and January from the two Decembers. The seven-month results for the shipped rule are in sample. Several variants were tried per experiment, so intervals are somewhat optimistic.
- **January was easy and is used once.** It passed, but it would also have passed without the extra margin. It cannot be reused.
- **The label is the engine's own rule.** It does not capture whether a real onward train waited.
- **The factor is untested with a reported delay**, and was checked at limit 0.10 only. A check is written ([logs/2026-12-19-reports-buffer.md](logs/2026-12-19-reports-buffer.md)); its result is not recorded.
- **Older data has no cancellations** and drops runs more than 12 hours late, so tail risk is a lower bound.
- **Only two winters** exist in the data. Winter 2026-27 is the next out-of-sample test.
