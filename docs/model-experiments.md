# Model experiments (Dec 18, 2026)

What was tried to improve the connection-miss predictions, what each result was, and what was kept. All
backtests are at CNB, single connections, weekly expanding window (see `scripts/backtest.py`). "Brier change"
is the paired difference on the same cases with a 95% bootstrap interval over dates; below zero is better.
Result files are in `docs/results/` (`backtest-*.txt`, `cases-*.csv`); suffixes `-hl<N>` mean recency weighting
with that half-life, `-nocal` means no calibration correction.

## Summary

- Nothing tried so far produced a gain that held on a winter it was not tuned on.
- **Superseded on 19 Dec:** this file records the CNB experiments up to 18 Dec, including the decision to keep the calibration correction. The correction was later retired (shown risk is raw) and the advised gap is solved at 0.7 times the limit, 0.5 in December and January; see [the model update](logs/2026-12-19-model-update.md). Sections below are kept as written.
- **Was kept then:** the calibration correction (0.0108, 0.8565), as a safety margin on the advised gap. Recency weighting exists as an option and is **off**.
- **Not built:** fog, recent junction delays, gradient-boosted trees.
- The correction did not improve Brier on November 2026 (the raw model scored 0.0025 better), but it keeps the
  advised gap near target in all three sets, so it stays. See "Decision: keep the correction".
- The error changes direction between winters (December 2025 underpredicted; November 2026 overpredicted by about
  5 points), and the base miss rate moves with it (23.3%, 21.5%, 15.9%). The model cannot see why.

## Test sets

| Set | Cases | Base miss rate | Pairs using independent sampling |
| --- | --- | --- | --- |
| Nov 2025 | 1,646 | 23.3% | 33% |
| Dec 2025 | 1,391 | 21.5% | 49% |
| Nov 2026 | 1,790 | 15.9% | 81% |
| Dec 2026 (to Dec 16, partial) | 743 | about 22% | not recorded |

November and December 2025 were used to fit the correction and to choose settings, so they are fit checks.
November 2026 is the first test on data nothing was tuned on (a different winter, from the newer delay folder).
January 2026 was held out of this file and run once on 19 Dec, for the advised-gap rule only (section 8 of the model update: 4.4% failing).

## 1. Headroom check on the case files

Done on the 3,037 cases from Nov and Dec 2025, without the raw data.

- **Day-level signal.** An oracle that knew the observed miss rate of the other connections on the same day
  (information no predictor has) improved Brier by 0.0005 within a month. The daily spread in observed miss rates
  (standard deviation 0.072) is mostly sampling noise on about 50 cases a day, so little is left for fog or live
  delays to explain at day level.
- **Extra features.** Adding scheduled gap, arrival hour, evening, pairing method, independent-sampling
  probability or the train's mean delay to the model, fitted on one month and scored on the other, never beat the
  current correction. The closest was the train's mean delay (scored 0.0931 on November against 0.0871 now, and 0.1343 on December against 0.1309).
- Conclusion: Brier near 0.13 (Dec) and 0.09 (Nov) is close to what these inputs can give.

## 2. Recency weighting of the delay history

A date `age` days before the trip counts `0.5 ** (age / half-life)`. Implemented in the engine (`Series.w`), the
planner (`HALF_LIFE`, default `None`) and the backtest (`--half-life`). With it off, results are bit-identical to
before (checked on 120 random connections).

| Half-life | Nov 2025 Brier | Dec 2025 Brier | Nov change | Dec change | Advised gap failed (Nov / Dec) | Median gap (Nov / Dec) |
| --- | --- | --- | --- | --- | --- | --- |
| off | 0.0871 | 0.1309 | | | 6.4% / 13.9% | 97 / 124 min |
| 60 days | 0.0802 | 0.1302 | -0.0069 | -0.0007 | 6.9% / 15.7% | 81 / 84 |
| 30 days | 0.0796 | 0.1284 | -0.0075 | -0.0024 | 7.0% / 15.0% | 78 / 87 |
| 21 days | 0.0796 | 0.1270 | -0.0075 (-0.0115 to -0.0039) | -0.0039 (-0.0090 to +0.0007) | 8.0% / 14.5% | 72 / 90 |
| 14 days | 0.0802 | 0.1252 | -0.0069 | -0.0057 (-0.0123 to -0.0000) | 9.0% / 14.6% | 65 / 90 |

- The gain in 2025 came mostly from connections using the independent-sampling fallback (November: -0.0161
  against -0.0034 for paired ones), where recent history matters most.
- Shorter half-lives raised the advised-gap failure rate (two-month average: 10.2% off, 11.2% at 21 days).
- **Validation on Nov 2026, half-life 21:** Brier 0.0785 against 0.0775 off (change +0.0011, interval -0.0014 to
  +0.0036); advised gap failed 9.2% against 7.5%; median gap 77 against 91 minutes. **No gain.**
- Decision: leave `HALF_LIFE = None`. The 2025 gains did not show up on a new winter.

## 3. Calibration correction

Logistic correction of delay risk, `(intercept, slope) = (0.0108, 0.8565)`, fitted on Nov and Dec 2025 together.

| Test set | Brier, correction | Brier, no correction | Verdict |
| --- | --- | --- | --- |
| Nov 2025 | 0.0871 | 0.0859 | raw better by 0.0012 |
| Dec 2025 | 0.1309 | 0.1319 | correction better by 0.0010 |
| Nov 2026 | 0.0775 | 0.0750 | raw better by 0.0025 (interval -0.0033 to -0.0016) |

- A correction fitted on one month made the other worse, in both directions (Dec fit on Nov: 0.0954 against
  0.0859; Nov fit on Dec: 0.1340 against 0.1319). Refitting on the half-life-30 cases behaved the same.
- On Nov 2026 the model predicted 20.7% on average against 15.9% observed. Connections predicted at 10-40%
  (661 cases) were missed 9.8% of the time against 21.4% predicted. A fit on 2026 alone would be
  (intercept -0.454, slope 0.917), which is not close to the 2025 fit.
- The correction helps in one of three months, by 0.001, and hurts in two.

## 4. Fog (Open-Meteo ERA5 reanalysis)

Fog hour: visibility under 1,000 m if available, else humidity at least 95% with dew point within 1.5 C of the
temperature and wind at most 10 km/h. Features: fog hours in the 6 hours up to arrival, and fog hours that day.
The weather is observed, a proxy for a forecast the app would not have.

| Test | Fog share of cases | Observed miss with / without fog | Best Brier change |
| --- | --- | --- | --- |
| Dec 2025, leave one week out | about 28% | 23.7% / 20.7% | -0.0026 (interval -0.0051 to -0.0000, best of three tries) |
| Nov 2025 | 2.1% | 23.5% / 23.3% | worse (+0.0015 to +0.0068) |
| Fit on Dec 2025, score Dec 2026 (`fog_transfer.py`) | 3.5% | 19.2% / 21.9% | worse: +0.0017 (+0.0000 to +0.0036) window; +0.0041 (+0.0009 to +0.0074) day |
| Fit on Nov 2025, score Dec 2025 | 27.6% in test | 23.7% / 20.7% | worse: +0.0021 (+0.0004 to +0.0042) |

- Fog hours exist almost only in December, so a fog effect can be learned from one month and has little to apply
  to in the others. Not built.

## 5. Recent junction delays

Share of trains arriving 30+ minutes late at CNB over the previous 3 or 7 days. Bad days cluster (correlation
0.70 with the previous week), but adding the signal changed Brier by about -0.0005 within a month (interval
crossing zero) and by +0.008 to +0.012 when fitted on one month and scored on the other. Not built
(`scripts/recent_test.py`).

## 6. Other

- **Winter filter:** removing it did not help (Brier 0.1348 against 0.1319, within noise). Kept.
- **Gradient-boosted trees:** not tried; one past winter is too little data, and no added signal generalised.
- **Pairing by date:** the model is level with independent sampling in every set (Nov 2026: 0.0775 against 0.0752
  raw). Pairing adds no measurable value yet; most real connections have too few shared dates.

## Decision at the time: keep the correction (checked with `--no-calibration`; retired on 19 Dec, see the top of this file)

Same three backtests with the raw model (`-nocal` files), against the corrected runs:

| Test set | Brier, corrected / raw | Advised gap failed, corrected / raw | Median advised gap, corrected / raw |
| --- | --- | --- | --- |
| Nov 2025 | 0.0871 / 0.0859 | 6.4% / 9.2% | 97 / 75 min |
| Dec 2025 | 0.1309 / 0.1319 | 13.9% / 16.4% | 124 / 101 min |
| Nov 2026 | 0.0775 / 0.0750 | 7.5% / 9.3% | 91 / 78 min |
| Mean of three | 0.0985 / 0.0976 | 9.3% / 11.6% | 104 / 85 min |

- On Brier the correction is a wash (about 0.001 either way, worse by 0.0025 on Nov 2026).
- On the advised gap it is not: it lowers the share of broken gaps in all three sets (by 1.8 to 2.8 points) and brings the
  three-month mean to 9.3%, inside the 10% target. The raw model's mean is 11.6%. The price is a gap about 19 minutes longer.
- Why: the slope below 1 raises the probability shown for low-risk connections (3% becomes about 4.9%), and the advised
  gap is read from that low-risk end. So the correction works as a tail safety margin, not as a calibration of the
  average, which is why it does not look right on Brier.
- Decision: keep `CALIBRATION = (0.0108, 0.8565)`. Describe it as a safety margin on the advised gap, fitted on
  2025, and say it does not improve probability scores on a new winter.

## 7. Feature analysis on the raw data (`scripts/eda_features.py`, CNB)

41,870 runs with an arrival delay, 444 trains, Feb 2025 to Dec 16 2026. Overall 40.3% of runs are 30+ minutes late
(median 20 min, 95th percentile 250 min).

| Signal | Result | Verdict |
| --- | --- | --- |
| Delay already carried upstream | R² for the delay at CNB: 0.89 from the delay 1 stop before, 0.78 from 3 stops, 0.63 from 6 stops; the train's own average gives 0.42 to 0.47. Slope about 1.0. Of runs already 30+ min late 3 stops before, 73% are 30+ late at CNB; of runs under 10 min late, 18%. | Strongest signal; built (section 8) |
| Same train's previous run | Correlation 0.44 with today's delay after removing the train's average; the mean of the previous 7 runs gives 0.34. | Not yet tested in a backtest; needs daily data refresh |
| Train's own history | Late share is stable: 0.90 between halves of a month, 0.68 across winters. The 90th percentile is not: 0.19 (Nov against Dec 2025), 0.50 across winters. | Already in the model; the unstable tail explains the December 2025 surprises |
| Junction-wide bad days | The day explains 11% of the variance; the daily share of late runs has lag-1 autocorrelation 0.80 and lag-7 0.49. | Consistent with the earlier negative result |
| Category, hour, weekday | Category differs widely (VNDB 15% late, MEMU 68%, TOD 83%) but each train's history already holds it; hour and weekday are flat. | Little to add |

Level differs between winters: late-30 share is 40% in Nov 2025, 55% in Dec 2025, 52% in Jan 2026, 47% in Nov 2026
and 35% in Dec 2026 so far. A model built on last winter's history will overstate a milder December.

## 8. Reported delay (new input, validated on real data)

The traveller on train A can say how late the train already is at an earlier stop. API: `POST /v1/assess` accepts
`"current": {"station": "AAA", "delay_min": 45}` for the first leg. The response carries `current_report`
(`used`, `history_days`).

- **Method.** Train A's arrival delays at the junction are replaced by the reported delay plus what the train added or lost
  between the two stops on each past date. The dates stay aligned, so the pairing with the onward train is kept. At
  least 20 past runs with both stops are needed (`MIN_REPORT`); otherwise the report is ignored and `used` is false.
- **No correction.** The calibration correction is not applied to a conditional estimate (it was fitted without reports).
- **Only the first connection** of a trip uses the report: it is the train the traveller is on.
- **Synthetic check** (known structure, 248 cases per row, report 1 stop before; Brier without a report against with one):

| Disruption shared by all trains | Without report | With report |
| --- | --- | --- |
| none | 0.0878 | 0.0473 |
| half the days | 0.0918 | 0.0417 |
| all of it | 0.0417 | 0.0588 |

- **Known weakness.** Delays of the onward train are taken from other dates, so if a disruption hits both trains at once
  (fog across the junction), a late train A makes the model overstate the risk. The data so far suggests weak sharing
  at CNB (pairing by date scored the same as independent sampling), but only a real-data backtest can say. Check the
  "reported 60+ min late" line of the report for this: conditional should not sit far above observed.
- **Backtest:** `--report-stops K` in `scripts/backtest.py` simulates a report from the train's actual delay K stops
  before the junction on the same run, and scores it against the unconditional raw prediction on the same cases
  (`conditional` column in the cases CSV).

Real-data results (CNB, simulated report; Brier on the cases that have a record K stops before, which are 42% to 77% of all):

| Run | Cases | Without report | With report | Change (95% CI by date) |
| --- | --- | --- | --- | --- |
| Dec 2025, 3 stops before | 1,072 | 0.1204 | 0.0810 | -0.0394 (-0.0562 to -0.0248) |
| Dec 2025, 6 stops before | 887 | 0.1018 | 0.0760 | -0.0258 (-0.0410 to -0.0117) |
| Nov 2026, 3 stops before | 1,115 | 0.0699 | 0.0425 | -0.0274 (-0.0359 to -0.0198) |
| Nov 2026, 6 stops before | 756 | 0.0698 | 0.0405 | -0.0293 (-0.0405 to -0.0193) |

- The gain is the largest of anything tried and holds on Nov 2026, a winter nothing was tuned on. The method was fixed
  before these runs.
- Predicted against observed miss rate, by reported delay (with report):

| Reported delay | Dec 2025, 3 stops | Nov 2026, 3 stops | Nov 2026, 6 stops |
| --- | --- | --- | --- |
| under 10 min | 0.037 against 0.037 | 0.053 against 0.012 | 0.068 against 0.014 |
| 10 to 59 min | 0.098 against 0.111 | 0.095 against 0.076 | 0.099 against 0.069 |
| 60+ min | 0.483 against 0.411 | 0.576 against 0.589 | 0.516 against 0.523 |

  Without a report the same buckets were off by much more (60+ min in Nov 2026: 0.430 predicted against 0.589
  observed). With a report the estimate is slightly high for trains reported on time in 2026 (2026 miss rates ran
  low overall) and for 60+ minutes late in December 2025 (7 to 8 points high, as the shared-disruption weakness above
  would predict). Neither is large.
- **Limits.** The report in the backtest is exact and is the delay the train actually had at the last stop; a traveller's
  number may be rounded or stale. Only one junction and two winters. Only runs with a record at that stop are scored.
  Reports taken 1 stop before were not run: they are close to a trivial case. The estimate stays a delay-only risk: it
  carries no correction, and no cancellation adjustment beyond the usual one.

## 9. Onward-train report (built and tested Dec 19)

The same idea for train B: if the traveller can read B's current delay at an earlier stop (a live-status app), B's
departure delay at the change station is that delay plus what B added or lost between the two stops on each past
date. A late B saves a connection, so this is the other half of the risk. API: `"onward": {"station", "delay_min"}`;
the train must have a stop before the change station. Without a report on A, the estimate uses A's usual delays.

- **Backtest:** `--report-onward K` simulates it from B's actual delay K stops before the change station on the run
  that leaves it. With `--report-stops` as well, the report also scores both reports together (`conditional_both`);
  the rows then use only cases where every report exists, so the three predictions compare on the same cases.
- **Synthetic check only** (every stop of a train shares one delay, so this overstates the effect): both reported,
  Brier 0.0100 against 0.0901 unreported; one report alone was worse than none because disruption is shared between
  trains in that generator, the weakness described in section 8. Real data decides.
- **Real-data results** (CNB, report 3 stops before the change station, simulated from the actual run; Brier change
  against the unreported raw prediction on the same cases, 95% CI by date):

| Run | Cases | Brier change |
| --- | --- | --- |
| Dec 2025, onward report alone | 1,053 | -0.0049 (-0.0081 to -0.0013) |
| Nov 2026, onward report alone | 1,016 | -0.0005 (-0.0024 to +0.0015) |
| Nov 2026, first-train report alone (same 661 cases as below) | 661 | -0.0285 (-0.0422 to -0.0175) |
| Nov 2026, both reports, against first-train report alone | 661 | -0.0025 (-0.0050 to -0.0002) |
| Nov 2026, both reports, against no report | 661 | -0.0310 (-0.0449 to -0.0200) |

- **The onward report is a small effect**, roughly a tenth of the first-train report. It helps in December 2025, is
  indistinguishable from zero alone in Nov 2026, and adds 0.0025 on top of the first-train report.
- **Where it helps:** when the onward train is reported 30+ minutes late, and on gaps under 60 minutes (Brier change
  -0.008 in Dec 2025 and -0.0026 in Nov 2026 when it was 30+ late; +0.0002 and +0.0008 when it was not). Observed miss
  rate was lower when it was late (7.7% against 15.8% in Nov 2026; 17.2% against 26.0% in Dec 2025).
- **Where it is off:** reported on time or under 10 minutes late, it predicts 18% to 20% where 13.5% (Nov 2026) and
  25% (Dec 2025) were observed; reported 60+ minutes late in Dec 2025 it predicts 8.0% against 14.3% observed, so it
  trusts a late onward train too much. The first train can still be later than the onward train, even then.
- **Decision:** keep it as an optional input, documented as a modest effect. It is not a headline result; the first-train
  report is.

## Caveats for the writeup

- One junction (CNB); two winters; the 2025 months are fit checks, not independent tests.
- The advised gap exceeded the 10% target in December 2025 (13.9%), and in every half-life variant of it.
- Dec 2025 misses rose from about 18% in the first week to 32% in the last while predictions stayed near 18%.
- November 2026 used mostly independent sampling (81% of cases), because the newer data has few shared dates.
- The backtest scores single connections, not whole trips.
