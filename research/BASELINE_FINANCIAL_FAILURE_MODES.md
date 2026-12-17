# Baseline financial failure modes

All findings below refer to synthetic scenarios on isolated SQLite through the API, with no live billing.

| Fault | Observed application behavior | Limit |
|---|---|---|
| Identical repeated request | HTTP 200, `created=false` | One selected duplicate; comparison checks selected fields. |
| Changed output for existing ID | HTTP 409, original remains the financial input | Other conflicting fields require separate tests. |
| Random/customer/cache-workload event loss | All three reconciliations `complete`; full observed cost allocated | Coverage was known only to the benchmark; no inference of completeness is justified. |
| Missing cost window | All three `complete` despite one omitted window | Missing dollar amount is unavailable from observed data alone. |
| Unknown cache | Weighted window unresolved $4; affected customer partial and preview rejected | Other customers were complete even though that window remained unresolved. |
| Zero cost window | Accepted and allocated with zero customer cost | Zero and missing are economically different. |
| Out-of-order arrival | Accepted before allocation, matching oracle | Does not test late arrival after snapshot. |
| Price change | Observed revenues matched per-event time-dependent oracle | One controlled non-overlapping change. |

For complete-status cases preview stopped on missing Stripe mappings, so neither export success nor actual finalization coverage was established. Partial status rejection was verified. Idle and unresolved amounts in the mathematical experiments are explicit; missing-window cost is only known in the simulator. Gross-margin differences and policy sensitivity must not be interpreted as physical cost estimation errors.
