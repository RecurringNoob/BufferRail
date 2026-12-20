# Documentation

Start with the [project README](../README.md) for the summary, live links and how to run it. This folder holds the depth behind it.

## Read in this order

| If you want | Read |
| --- | --- |
| How a probability is produced, with a worked example | [methodology.md](methodology.md) |
| Whether the results can be trusted: protocol, every headline number, the failures, threats to validity | [evaluation.md](evaluation.md) |
| To call the API | [api.md](api.md) |
| Components, data model, security, known limits in the code | [architecture.md](architecture.md) |
| What the raw data looks like | [data-findings.md](data-findings.md) |
| Every experiment in the order it was run (to 18 Dec) | [model-experiments.md](model-experiments.md) |
| The plan we worked to | [implementation-plan.md](implementation-plan.md) |

## Work logs

Dated, in order. They record decisions as they were made, including the ones later reversed.

| File | Contents |
| --- | --- |
| [2026-12-17.md](logs/2026-12-17.md) | Data profiling and first findings |
| [2026-12-18.md](logs/2026-12-18.md) | Backtests, calibration, recency, fog, reported delay |
| [2026-12-19.md](logs/2026-12-19.md) | Code items: provenance, alternatives, one outcome rule |
| [2026-12-19-model-update.md](logs/2026-12-19-model-update.md) | Correction retired, advised gap rule, five stations, full traffic, the held-out January run |
| [2026-12-19-jan2026-preregistration.md](logs/2026-12-19-jan2026-preregistration.md) | The January rule and pass criteria, written before the run |
| [2026-12-19-reports-buffer.md](logs/2026-12-19-reports-buffer.md) | An open check: the advised gap given a reported delay |

Saved outputs for the experiments are in [results/](results/): backtest summaries (`backtest-*.txt`) and the per-case files they were computed from (`cases-*.csv`).

## Conventions

- **Brier** score is the mean squared error of a probability (lower is better). "Change" is paired with a 95% bootstrap interval over dates unless stated.
- **Factor** is the share of the risk limit that the advised gap is solved for (0.7, or 0.5 in December and January).
- **CNB, DDU, LKO, PRYJ, TDL** are Kanpur Central, Pt. Deen Dayal Upadhyaya Jn, Lucknow, Prayagraj Jn and Tundla. CNB is the main demo junction.
- Where a doc says a decision was made, the log of that day shows why. Where two files disagree, the later log wins; older pages carry a note when they were superseded.
