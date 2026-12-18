# Experiment 02: profitability decision reliability

## Executed results

The predeclared held-out comparison used 30 independent workload seeds and 150 paired 20%-loss cases spanning random, customer, long, output and cache targeting. Mean P2 minus B3 decision loss was **−0.1827** (bootstrap 95% interval **[−0.2513, −0.1077]**; two-sided paired seed-level permutation p = **0.00010**, 20,000 draws). This exceeds the preregistered 0.10 practical reduction in this simulated design. The negative sign means lower loss for P2, not improved physical GPU attribution. The bootstrap interval is simulation-sampling uncertainty across seeds; it is not a confidence interval for a real deployment.

At the preregistered 0.25 abstention penalty, the paired scenario averages were:

| Method | Decision loss | Definitive coverage | Correct / all | False profitable / all | False unprofitable / all |
|---|---:|---:|---:|---:|---:|
| Request | 0.673 | 1.000 | 0.609 | 0.071 | 0.263 |
| Token | 0.460 | 1.000 | 0.615 | 0.019 | 0.353 |
| Workload weighted B3 | 0.416 | 1.000 | 0.584 | 0.000 | 0.411 |
| Vantage-style reproduction | 0.449 | 1.000 | 0.551 | 0.000 | 0.431 |
| Request coverage | 1.125 | 1.000 | 0.664 | 0.197 | 0.123 |
| Workload coverage P1 | 0.163 | 1.000 | 0.901 | 0.016 | 0.021 |
| Conditional bounds P2 | 0.233 | 0.067 | 0.067 | 0.000 | 0.000 |
| Always abstain | 0.250 | 0.000 | 0.000 | 0.000 | 0.000 |

P2's 6.7% coverage makes its advantage principally an avoidance of decisions, not a broadly useful classifier. It makes no false profitable or false unprofitable declarations in these exact-counter cases, but neither does B3 make false-profitable declarations, so H2 is not supported as a reduction against B3 in this comparison. P1's 90.1% all-customer accuracy is exploratory and assumes the counter accurately captures the exact workload weighting used by the reference. P1 makes false-profitable declarations, illustrating why its point estimate is not a safe conclusion.

When the abstention penalty is 0.10, 0.25 and 0.50 respectively, losses are P2 **0.093, 0.233, 0.467**; B3 **0.416** at all three; P1 **0.163**; always abstain **0.10, 0.25, 0.50**. At the highest penalty B3 is preferable to P2; the costs are illustrative assumptions, not calibrated business losses. Long- and output-targeted scenarios give P2 zero definitive coverage; cache targeting gives 19.3%. These are negative evidence for H3's practical usefulness in those cases.

## Counter reliability and accounting

Under random 20% loss, P1 incorrect decisions increase from **12.0%** of customers with exact counters to **24.7%** with an undetected 20% overcount. The 20% undercount is detected in most seeds, leaving P1 only 6.7% definitive coverage; gaps, resets and mismatched windows yield no definitive P1/P2 decisions. For one of 4,960 reported customer bound sets across all scenarios, a reference component falls outside a conditional bound: seed 3110, undercount, high-loss customer, infrastructure cost bound. There were zero definitive P2 decisions with a failed reported bound in this run; this does not establish safety for other counter errors. P2's containment claim depends on correct independent counters, so H4 merits further investigation.

Every one of 9,360 method/scenario evaluations conserves **known** expenditure to $0.000001. Missing infrastructure windows remain unknown and all methods abstain on profitability. The synthetic $2 idle cost is separately retained except in the Vantage-style daily pooling reproduction. The data contain no independently measured GPU expenditure. Unresolved values are an accounting category, not necessarily idle cost or physical waste.

## Interpretation

H1 is supported for this predeclared asymmetric loss and synthetic exact-counter scenarios, but not as a general claim of classification accuracy: P2 makes only 6.7% of decisions. H2 is inconclusive against B3 because both had zero false-profitable outcomes; H3 depends strongly on abstention costs, and H4 has an explicit synthetic counterexample. The plausible-counter fault is a stress case, not an estimated frequency. The complete-data weighted policy is a reference chosen by design and cannot establish physical accuracy or competitor performance.

A request-coverage implementation defect found during result verification initially weighted customers by workload; it was corrected to observed request count / aggregate request count and all held-out artifacts regenerated. This control correction does not change the prespecified P2-versus-B3 primary comparison. The protocol was written and rate cards frozen before the held-out run.

Recommend further research, contingent on measuring independent counter semantics and failure rates in a real deployment and establishing defensible operational costs of abstention. Prioritize independent telemetry validation, realistic pricing drift, delayed/windowed counters, stronger bounds that do not presuppose exact aggregate workloads, and external validation before any production use.

## Additional diagnostics and verification

For the same 20% paired scenarios, the mean P2 gross-profit interval is **$10.235** wide and all **750/750** reported customer bound sets contain their reference revenue, cost, profit and defined margin. Mean unresolved active expenditure for P1/P2 is **$4.996** of $20, plus the separately retained $2 idle window. These intervals are wide relative to the synthetic expenditure.

Mean absolute gross-profit errors by customer, in descending request volume (35, 24, 16, 9 and 5 requests per active window), are: B3 **$2.421, $1.625, $1.162, $0.463, $0.177** and P1 **$0.883, $0.146, $0.049, $0.042, $0.114**. These values are correlated with the synthetic rate cards and workload mix; they do not isolate traffic volume causally. Scenario-level per-customer revenue, profit and gross-margin errors are in the raw results.

The existing regression suite passed **72 tests, one live Stripe test skipped**, using isolated PostgreSQL test databases, and the separately invoked experiment tests passed **16 tests**. Repository-wide Ruff passed. The isolated sandbox run stalled during SQLite-backed tests; the regression run outside that sandbox completed normally. The exact command was `NVTRACKER_GENERATION_PG_TEST_URL=postgresql+asyncpg://nvtracker:nvtracker@localhost:5433/nvtracker_5b2a_test timeout 120s .venv/bin/python -m pytest -q`; PostgreSQL integration tests also use the configured default isolated `nvtracker_test`. This run emits a pytest-asyncio configuration deprecation and a Starlette deprecation warning. No production database was used. The held-out JSON was regenerated with the same SHA-256 recorded in the experiment README. Original Experiment 01 artifacts were left untouched.
