# Experiment 01: synthetic coverage-aware attribution results

**The preregistered primary comparison did not support H1 under its overall accounting metric.** Across 20 held-out trace seeds, averaging the five 20%-loss patterns within each seed, mean P1 minus B3 normalized L1 was **+0.2790** (95% cluster-bootstrap percentile interval **+0.2712 to +0.2863**; two-sided paired sign-flip permutation p = **0.000050**, 20,000 draws). Positive means P1 had higher error against the complete-data weighted policy reference. This is far from the preregistered −0.05 practical-improvement threshold. It does not establish physical GPU cost accuracy. Seeds, generator, hypotheses, outcome, test and threshold were specified before held-out execution in [the protocol](EXPERIMENT01_PROTOCOL.md).

## Primary scenario details

Means below pool the five 20%-loss patterns within each of 20 held-out seeds. Overall L1 counts customer, unresolved and idle categories and divides by the $22 total; customer L1 omits the latter two. Costs are synthetic USD, not observed bills.

| Policy | Overall L1 | Customer L1 | Mean over-attributed | Mean unresolved | Attributed / total |
|---|---:|---:|---:|---:|---:|
| B1 request | 0.4343 | 0.4343 | $4.78 | $0 | 90.9% |
| B2 token | 0.2126 | 0.2126 | $2.34 | $0 | 90.9% |
| B3 workload weighted | 0.1935 | 0.1935 | $2.13 | $0 | 90.9% |
| B4 Vantage-style daily | 0.3856 | 0.2947 | $4.24 | $0 | 100.0% |
| B5 request coverage | 0.4044 | 0.2224 | $0.44 | $4.00 | 72.7% |
| P1 workload coverage | 0.4725 | 0.2362 | $0.00 | $5.20 | 67.3% |

Against each method’s own complete-data policy reference, the corresponding mean normalized L1 values are 0.1489 (request), 0.1941 (token), 0.1935 (weighted), 0.1912 (Vantage-style), 0.4044 (request coverage), and 0.4725 (P1). These isolate degradation under each policy rather than policy differences against the common reference.

B4 pools idle cost over the whole day; the common reference retains the $2 idle window separately, which is a deliberate policy difference included in overall L1. Its own complete-data policy reference is also reported in each raw result. It is a documented-formula reproduction, not a Vantage product measurement. P1's perfect-counter numerator and denominator use the same static weights as the primary reference; its zero over-attribution in this scenario is a consequence of those assumptions, not independent proof about GPU costs. Under-attribution averages $5.20 and contributes equally to the explicit unresolved category, explaining why total L1 rises. H2 is supported only for this idealized policy comparison: retaining unresolved cost avoids the baseline's observed customer over-attribution, at the cost of lower attributed coverage.

At 20% random loss, weighted baseline vs P1 customer L1 was **0.0576 vs 0.1799**; for customer-targeted loss it was **0.4435 vs 0.2683**, with P1's over-attribution $0 versus $4.88. In the latter case P1 improves customer error while its overall L1 is worse (0.5367 vs 0.4435) because unresolved cost is counted. For long-context targeted loss P1 overall L1 was 0.5999 versus 0.2018; output-targeted 0.5912 versus 0.2048; cache-targeted 0.2749 versus 0.0596. Thus H3 has a visible coverage/accuracy trade-off, but a useful operating point depends on the cost of unresolved expenditure and the objective; these data do not establish a generally better policy. All 5,320 method/scenario accounting outputs conserved the $22 known total exactly.

## Counter degradation and uncertainty

At 20% random loss, P1 marked all 20 gap, reset and mismatched-window cases unsupported and retained affected cost unresolved. It also marked all 20 unknown-request-cache cases unsupported. For −20% independent counter bias, 18/20 cases were detected as conflicting; for +20% bias, 0/20 were detectable from the supplied evidence. The latter is a negative result: plausible-looking aggregate overcount passed validation and increased P1's mean overall L1 from 0.3598 with exact aggregates to 0.4483. Aggregate agreement is not proof of completeness or accuracy. Of all 760 evaluated scenarios, P1 marked 98 unsupported; this proportion depends on the deliberately chosen scenario mixture, not an operational failure rate.

P2 reports per-customer conditional bounds from directly attributed cost up to directly attributed plus unresolved cost; all missing workload may belong to any one customer in the fixed registry. The bounds are individually plausible, not jointly independent or statistical confidence intervals. In the 100 primary scenarios all 400 customer reference values were contained; mean interval width was **$5.20**. All 760 scenarios contained all references in this specific simulation, with zero observed supported-but-noncontaining claims. This does not validate the bounds when the assumed counter model, workload weights, customer registry or policy reference is wrong. Wider intervals and abstention must be evaluated alongside coverage.

For the delayed-event synthetic pair, initial 20% missing records have the random-loss errors above. Once the same events are revealed at the next observation cutoff and assigned back to their original completion windows, B3 returns to zero and P1 to approximately 0.000001 overall L1 from conservative rounding. This is a two-cutoff simulation, not a production late-event replay.

Median single-call times on this host were approximately 164 µs for B3 and 250 µs for P1 in the last run; timings are illustrative Python wall-clock samples, include experiment overhead, vary between runs, and are not production latency measurements. Raw `runtime.json` is nondeterministic. Full per-customer errors, own-policy degradation, states, coverage, bounds and conservation checks are in `benchmarks/nvbench/experiment01/results/heldout.json`; seed-level statistics and the generator fingerprints are included. No interpretation relies on individual requests as independent statistical replicates. No correction is made for exploratory secondary comparisons.

**Recommendation:** continue a narrow feasibility investigation into independent, version-pinned aggregate counters and targeted-loss detection, but do not adopt P1 as a general accuracy improvement. The idealized denominator exposes a real trade-off and sometimes improves targeted customer error; the preregistered accounting metric worsened, and inaccurate yet plausible counters remained undetected. Obtain real synchronized serving measurements and cost evidence before making claims about shared GPU expenditure.
