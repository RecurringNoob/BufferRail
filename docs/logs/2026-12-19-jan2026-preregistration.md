# Pre-registered test: advised-gap rule on January 2026 (held out)

Written before January 2026 was run, on 2026-12-19. January 2026 has not been run, looked at or used for any choice
so far (every earlier experiment used Oct, Nov, Dec 2025, Feb 2026, Oct, Nov, Dec 2026 only).

## Rule under test
Advised gap solved at buffer_limit = 0.10 x factor, raw probabilities shown, where
  factor = 0.7 for Oct, Nov, Feb      (unchanged)
  factor = 0.5 for Dec and Jan        (the new part; December was the worst month at all three stations in both winters)
So January uses factor 0.5, i.e. buffer_limit 0.05.

## Data and method (identical to the earlier runs)
Stores: CNB (store_json.gz), DDU (store-ddu_json.gz), LKO (store-lko_json.gz), full traffic.
Same harness (exp7.run): weekly expanding window, at most 300 pairs per month chosen by seed 0, slack 10 to 190 min,
outcome by Planner.outcome, failing = connection missed when the advised gap is used. Cases with no feasible gap are
excluded from the failing share and reported separately. One run, no re-seeding, no changes after seeing results.

## Primary criterion (pooled over the three stations, January 2026)
  PASS      failing share <= 10.0%
  MARGINAL  10.0% to 11.0%  (not accepted)
  FAIL      > 11.0%
Also compared with December under the same rule (in-sample, 0.5): pooled 11.4%. If January at factor 0.5 is above
that, January is "worse than December" and the factor needs to be lower than 0.5 for the foggiest weeks.

## What counts as descriptive only (post-hoc, not used to accept the rule)
Per-station values, failing share at the other factors, median gaps, Brier of raw versus the retired correction,
the reported-delay gain, fallback share.

## If the rule fails
Any factor chosen after seeing January is no longer validated by January; it would need the next winter (or later
data) as its test. That will be stated in the log.
