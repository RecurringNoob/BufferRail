# Methodology: how a probability is produced

This page explains each step from a request to a number, with the reason for each choice and what it cannot do. The code is `services/engine/risk.py` (the engine) and `services/common/planner.py` (what feeds it). Results are in [evaluation.md](evaluation.md).

## 1. What "missing a connection" means here

A traveller arrives on train A at the change station and leaves on train B. Take the scheduled slack, `slack = B departure − A arrival`, and a minimum transfer time `m` (default 10 minutes, set by the traveller). On one past run, the connection is **missed** when

```
arrival_delay(A) − max(departure_delay(B), 0) > slack − m
```

Three details matter:

- B's delay is clamped at zero. A train never leaves before its scheduled time, so an early departure gives no extra time.
- The test is the engine's own rule. It does not know whether a real onward train waited. The backtest label uses the same rule, so what we measure is how well we forecast delays, not railway operating decisions.
- A connection is also counted as missed if either train never served the change station, or train B never reached its destination (`Planner.outcome`). The replay and the backtest use this one function.

## 2. History is a set of scenarios, paired by date

Each past service date is one scenario: the pair (A's arrival delay that day, B's departure delay that day). The miss probability is the share of scenarios in which the rule above fires.

Pairing by date keeps shared bad days together. If fog delayed both trains on the same morning, that morning counts once, with both delays high, instead of being mixed with a calm morning for the other train. This is the main reason the model is not just two averages.

Dates are aligned by each train's service day, so a run that leaves the evening before and arrives after midnight lines up correctly. Only dates in the same season window are used (winter months). A replay or backtest only uses runs whose event happened before its cutoff.

## 3. When two trains share too few dates

Many real pairs have few shared dates. The engine needs at least 30. Below that, it falls back to **independent sampling**: it draws each train's delays from its own history separately (up to 300 samples per train, with a fixed seed so answers repeat) and says `method: "independent"` and `low_data: true`.

This is a worse estimate and the response says so. We tested alternatives for sparse pairs (a copula and blending in the shared dates). Neither helped, see [evaluation.md](evaluation.md#negative-results).

## 4. Intervals

The interval on each probability is a bootstrap over the scenarios (2,000 resamples). It tells you how much the estimate would move with a different draw of history. It does **not** include model error on a new winter, so the API labels it `interval_basis: "sampling"`.

Whole-trip success combines the connections. Where legs share no dates it uses products and scaled bounds rather than a joint bootstrap (finding F8 in [architecture.md](architecture.md#known-limits-in-the-code)), so its interval can be too narrow.

## 5. Cancellations

Where the newer data source covers the trains (at least 20 runs), the chance that a train never serves its station is added, assuming independence between the delay risk and each cancellation risk:

```
P(miss) = 1 − (1 − p_delay) · (1 − q_1) · (1 − q_2) · …
```

with one `q` for each train that has to serve a station for the connection to work (A at the change station if it is the first leg, B at the change station, and B at its destination).

Without coverage the answer is delay-only and `cancellation_risk` is `null`. The older data has no cancellations, so tail risk is a lower bound.

## 6. The advised gap

The advised gap is the smallest slack that keeps the miss risk at or below a target. The target is not the traveller's limit. It is `limit × factor`, where the factor is 0.7, and 0.5 for trips in December and January. The shown probabilities stay raw.

Why tighter: a gap solved exactly at 10% on average history fails more often than 10% in practice, because delay risk is not the same every week. Across seven winter months the exact-limit rule failed 11.9% of the time at five stations. At factor 0.7, December still failed 10.7% to 17.1% at every junction. Factor 0.7 was chosen on the 2025 months, 0.5 for December and January from the two Decembers, and January 2026 was then run once as held out. The factor was tested at limit 0.10 only, and not with a reported delay. See [evaluation.md](evaluation.md#advised-gap).

If cancellation or tail risk alone exceeds the target at every slack, no gap reaches it and `recommended_slack_min` is `null`. The page then explains this and says whether your limit itself is still met. The response gives `advice_limit` (the target actually used) so wording can be exact.

## 7. A reported delay

The traveller can say how late train A is at a stop before the change station. The engine then replaces A's arrival-delay history with a conditional one:

```
conditional arrival delay at change  =  reported delay at stop S
                                        + (past delay at change station − past delay at S), per past date
```

The second term is how much a train typically gains or loses between S and the change station, taken from past runs that have both stops, with the date alignment kept. A report needs at least 20 such past runs, otherwise it is ignored and the response says `used: false`. The fixed calibration correction is not applied to a conditional estimate.

Why it works: delay one stop upstream explains about 89% of the variance in delay at CNB (R² 0.89), 0.78 from three stops, 0.63 from six, against 0.42 to 0.47 from the train's own average. Once you know where the train is now, most of the uncertainty is gone.

An optional report for the **onward** train works the same way using a stop before the change station. Its effect is small (see evaluation) because B's departure delay is already tightly tied to its schedule.

**Known weakness.** If disruption is shared by every train at once, the method overstates risk. A synthetic check where fog hit all trains gave Brier 0.0437 against 0.0232 for the plain model. With partial sharing it works well. On real data the gains held in every run, but predictions were slightly high for small reports (about 5 to 7% predicted against 1% observed for reports under 10 minutes in Nov 2026), and for 60+ minute reports in Dec 2025 (48% against 41%).

## 8. Alternatives and replay

**Alternatives.** For the last leg, trains leaving the change station from 6 hours before to 24 hours after A's scheduled arrival are scored (up to 20), and six are returned: within-limit ones first by likely arrival, then the rest by miss risk. The traveller's planned train always appears, replacing the last row if it would otherwise fall out. A train with no arrival history is shown with its timetable arrival and `low_data: true`.

**Replay.** Given a past date, the planner is run with a cutoff: only runs whose event was before that date are used. It then reports what happened that day by the same outcome rule. The response's `data.history_to` is the day before the replay date.

**Repeatability.** Randomness is seeded from the request, the data version and the cutoff, so the same question gives the same answer.

## 9. A worked example (illustrative numbers, not real data)

A and B share five past dates. Take slack 40 minutes and `m = 10`, so a miss needs `arrival_A − max(departure_B, 0) > 30`.

| Date | A arrival delay | B departure delay | A − B | Missed? |
| --- | --- | --- | --- | --- |
| d1 | 0 | 0 | 0 | no |
| d2 | 15 | 0 | 15 | no |
| d3 | 50 | 5 | 45 | **yes** |
| d4 | 20 | 40 | −20 | no |
| d5 | 90 | 10 | 80 | **yes** |

Date-paired miss probability: 2 of 5 = **40%**. Mixing the dates independently (all 25 combinations) gives 9 of 25 = 36%. Here the difference is small, but on real corridors a shared bad day makes the paired number noticeably higher than the independent one, which is the case the pairing exists for.

Now the traveller reports A is 60 minutes late at a stop S. Suppose that on these past dates A gained or lost, between S and the change station, −5, 0, +10, +5 and −10 minutes. The conditional arrival delays become 55, 60, 70, 65 and 50. With B's delays as above, four of the five dates have `A − B` above 30 (the exception is d4, at 65 − 40 = 25), so the risk is 80% at this slack, against 40% without the report. The advised gap rises accordingly. That is the whole mechanism: the history says how a late train tends to evolve, and the report says where it is now.

## 10. What this method does not do

- It does not know the railway's real operating decisions, such as holding a train.
- It does not model weather. We tested reanalysis fog and it did not help on a new winter.
- It cannot see events that have no analogue in the history. A new timetable or a disruption of a new kind is outside it.
- It assumes the past winters resemble the next one. The monthly late share moved from 35% to 55% across months in our data, which is why the advised gap is deliberately conservative.
