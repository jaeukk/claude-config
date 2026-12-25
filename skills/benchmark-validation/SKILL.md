---
name: benchmark-validation
description: Validate a numerical implementation or a scientific benchmark before relying on a comparison or launching a production sweep. Use for replicating published values, comparing a port to independent reference code, testing solver controls, or grading a benchmark contract. Skip timing-only profiling, conceptual questions, job polling and routine unit-test runs.
---

# Numerical benchmark validation

Start with the smallest test that could disprove the comparison. Use finding-unknowns for an unresolved definition. This skill checks measured evidence once the quantity and scope are defined.

1. **Freeze the comparison before fitting.** Locate the author's code or an independent analytic result. Pin its revision, table or equation and run the reference first when available. Record observable, units, normalization, parameters, admissible symmetries, initial conditions and random streams. If something material is unknown, return INSUFFICIENT and name the missing evidence. Never tune the tolerance to the discrepancy.
2. **Compare operations before endpoints.** Feed both implementations the same input. Check one update and an end condition, then compare paired trajectories or statistics. Report the first differing operation. For a stochastic paper result use an independently justified interval and trial count. A pixel shift, a free DC mode or a different FFT normalization can change the conclusion. Make the equivalence test explicit.
3. **Exercise the test itself.** Include a positive control with a known answer, a distinct negative control designed to violate the same assertion, and a representative test. A synthetic perturbation is fine when labeled. A failed search on a realizable target says nothing by itself about correctness. Compare budget exhaustion and feasibility separately. For different algorithms use a shared observable and comparison budget, and document any algorithm-specific inner stops.
4. **Run the checker.** Start from [the synthetic example](references/example.json). Build the real contract from independently sourced records and cite the input and output locations. Put reusable adapters in tracked experiments and generated evidence with the data. An existing experiment with a replay adapter can stream JSON directly.

```bash
python3 ~/.claude/skills/benchmark-validation/scripts/validate.py contract.json --verbose
# Or pipe one JSON object to validate.py - --json
```

Each case names a unique setup and observable in `input`. Supply the absolute error budget in the same units as the measurement. The acceptance rule is `abs(observed - expected) <= atol <= uncertainty`, with nonnegative bounds. A negative control must fall outside `atol`. Explain the bound in `basis`. Include paired `reference_parameters` and `parameters` for varying cases. Only a negative control may deliberately differ. Document which difference it tests. Add any unresolved evidence as a nonempty `limitations` list.

Set `reference.kind` to `paired` for matched implementations, `analytic` for a formula or `published` for a fixed result. Paired runs need the same stopping rule. Fixed targets still need a documented evaluation rule and a candidate stop. For older records, an implementation explicitly labeled analytic, closed form, published table or published value identifies a fixed target. Check the inferred type. Convert units before comparing and verify conversions against the raw records.

For a direct refinement bound, include e.g. `"refinement": {"coarse": 1.02, "fine": 1.021, "max_shift": 0.002, "evidence": "mesh log, rows 3 and 4"}` in each case that uses it. Verify the actual shift, the choice of `max_shift` and how it leads to the tolerance. The checker recognizes common mentions of grid refinement or resolution doubling and asks for this record. Inspect other derivations by hand, including extrapolation and standard errors. The checker compares declared metadata and residuals. Independently inspect sources, common ancestry, complete case coverage and the derivation of bounds. Two differently named wrappers around the same implementation do not establish independence.

5. **Stop and report.** Exit 1 means FAIL and exit 2 means INSUFFICIENT. Both block a recommendation to proceed. Exit 0 means the supplied comparisons passed. Recommend production only if the independent source and scope checks also held. An archive replay covers that recorded revision only. State the observed errors, failed or untested cases, estimated resources and stop condition. A grading request never submits jobs.
