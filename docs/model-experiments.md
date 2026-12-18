# Model experiments (Dec 18, 2026)

What was tried to improve the connection-miss predictions, what each result was, and what was kept. All
backtests are at CNB, single connections, weekly expanding window (see `scripts/backtest.py`). "Brier change"
is the paired difference on the same cases with a 95% bootstrap interval over dates; below zero is better.
Result files are in `docs/results/` (`backtest-*.txt`, `cases-*.csv`); suffixes `-hl<N>` mean recency weighting
with that half-life, `-nocal` means no calibration correction.

## Summary

- Nothing tried so far produced a gain that held on a winter it was not tuned on.
- **Kept:** the calibration correction (0.0108, 0.8565), for now. Recency weighting exists as an option and is **off**.
- **Not built:** fog, recent junction delays, gradient-boosted trees.
- The correction did not transfer to November 2026 (the raw model scored better there). A `--no-calibration`
  backtest was added to decide whether to drop it; see "Open decision".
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
January 2026 is untouched and reserved for one final run.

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

## Open decision: drop the correction?

Run the three backtests with the raw model and compare the advised-gap failure rate (target 10% or less) with
the corrected runs above:

```bash
for m in 2025-11 2025-12 2026-11; do
  python scripts/backtest.py "data/raw/**/*.parquet" --stations CNB --month $m --no-calibration
done
```

Corrected runs for comparison (advised gap failed, median gap): Nov 2025 6.4%, 97 min; Dec 2025 13.9%, 124 min;
Nov 2026 7.5%, 91 min. If the raw model's failure rate is similar or better in all three, set
`CALIBRATION = None` in `services/common/planner.py`.

## Caveats for the writeup

- One junction (CNB); two winters; the 2025 months are fit checks, not independent tests.
- The advised gap exceeded the 10% target in December 2025 (13.9%), and in every half-life variant of it.
- Dec 2025 misses rose from about 18% in the first week to 32% in the last while predictions stayed near 18%.
- November 2026 used mostly independent sampling (81% of cases), because the newer data has few shared dates.
- The backtest scores single connections, not whole trips.
