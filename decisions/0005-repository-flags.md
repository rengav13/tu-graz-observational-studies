# 0005: Repository flags for adoption persistence and merging regularity

## Context

The analysis of [0004](0004-established-repositories.md) uses all established repositories and defines adoption as the repository's first agentic PR. Three experiments on that sample (`phase-2/04_experiment_*.ipynb`) showed that two features of the repositories drive a large part of the results:

- **Many adoptions are a single trial** (`04_2_experiment_real_adopters.ipynb`).
  - Only 45% of the treated repositories (3,541 of 7,792) open another agentic PR in the three months after adoption. The other 4,251 are one-off triers.
  - After the adoption month, the triers fall back to their old level of merged PRs (donut jump −0.02). The repositories that keep using agents stay higher (+0.33).
  - The triers therefore dilute any lasting effect in the average over all treated repositories.
- **Time to merge depends on which repositories have a merge** (`04_1_experiment_trend_before_event.ipynb` and `04_3_experiment_time_to_merge_composition.ipynb`).
  - The outcome is the median hours to merge of a repository-month, so it only exists in months with a merge.
  - The adoption month always contains a PR, so many quiet repositories have a merge exactly then: 87% of the treated repositories at e = 0, against 72% at e = −1. These are small projects that merge very fast (median 1.7 h).
  - This composition shift creates most of the valley in time to merge at e = 0 (−0.37). With the same repositories in every month the valley shrinks to −0.10, and the lasting decrease of the main event study (−0.15) to −0.04, not significant.

Neither feature is visible in the panel itself. The experiments computed them separately, each with its own code.

## Decision

**`phase-2/05_build_study_panel.ipynb` adds three repository-level flags to the corrected panel of 03 and saves it as the study panel (`data/study_panel_flagged.parquet`). No repository is dropped. The flags only mark subsamples.**

| Flag | Definition | Measured | From experiment |
| --- | --- | --- | --- |
| `real_adopter` | treated repository with **≥ 1 agentic PR in months 1–3** after its adoption month. `False` = one-off trier. Empty for the controls | after adoption | `04_experiment_real_adopters` |
| `always_merging` | a merge in **every month** the repository is observed in the event study: April 2024 – December 2025 for the controls, e = −12 … 6 within that range for the treated | before and after adoption | `04_experiment_time_to_merge_composition`, option 1 |
| `regular_before_adoption` | a merge in **≥ 10 of the 12 months** April 2024 – March 2025 | before adoption | `04_experiment_time_to_merge_composition`, option 3 |

The definitions and thresholds live in `phase-2/study_flags.py`. 05 and the experiments import them from there, so they use exactly the same definitions.

**How 06 uses the flags:**

| Analysis | Sample |
| --- | --- |
| Main (static DiD, IPW event study, sections 4a/4b, 5) | all established repositories; event = first agentic PR (intention to treat) |
| Robustness (section 4c) | `regular_before_adoption`; `always_merging` |
| Secondary (section 4c) | treated restricted to `real_adopter`, all controls |

Why the flags are defined this way:

- **Months 1–3 for `real_adopter`.** Every cohort is observed for three months after adoption: the last cohort (December 2025) through March 2026, the end of the data. All cohorts get the same chance to qualify. A threshold of 2 of 3 months ("strict adopters", 1,755 repositories) gives the same pattern, only stronger.
- **`real_adopter` is empty for the controls.** They adopt in January – March 2026, so their months 1–3 after adoption lie partly after March 2026. Setting them to `False` would mislabel controls whose continued use is simply not observed.
- **One `always_merging` flag, based on all merged PRs.** A version based on non-agentic PRs differs by only 24 treated repositories.
- **April 2024 – March 2025 for `regular_before_adoption`.** This is the covariate window of 03. The earliest cohort adopts in May 2025, so the flag is measured entirely before treatment. That is the same principle as the screen in 0004.
- **10 of 12 months.** It removes most of the intermittently active repositories that drive the composition effect, and still keeps 56% of the repositories and 96% of the merged PRs. 6/12 and 12/12 are reported as sensitivity checks in `04_experiment_time_to_merge_composition`.

## Alternatives considered

- **Use `always_merging` and `real_adopter` as the main sample: rejected.**
  - Both are measured after adoption. Merged PRs are an outcome (H1), so selecting on merging in every month, including the post-period, selects partly on the outcome. Selecting on continued agent use conditions on how adoption went: repositories may keep using agents *because* they are busy or because the agents helped them. That is a per-protocol rather than an intention-to-treat comparison.
  - The controls cannot be given a matching `real_adopter` filter, so treated and controls would be selected differently.
  - Real adopters are about 2.5× larger before adoption and already grew faster than the controls (pre-adoption slope +0.008 vs. +0.006 per month).
  - Combined, the two filters leave 1,987 treated repositories spread over 8 cohorts.
- **Use `regular_before_adoption` as the main sample: not chosen.** It is a clean pre-treatment restriction, but it narrows the population to regularly merging projects. The main analysis keeps all established repositories, and the flag is reported as the most defensible robustness check, especially for time to merge.
- **Drop the one-off triers or the intermittent repositories from the panel: rejected.** Flags keep the full sample available, make every subsample reproducible from one file, and keep the selection visible in 06.
- **Fix the composition problem by weighting** (per PR, or by the number of merges in a repository-month): **not as a flag.** It changes the estimand rather than the sample. The PR-level model stays in `04_experiment_time_to_merge_composition` as a check.

## Consequences

- **Run order:** `03_corrected_study_panel` → (`04_experiment_*`, optional) → `05_build_study_panel` → `06_event_study_did`. 05 stores the flag settings in the file, and 06 refuses a study panel built with other settings.
- **The main results do not change.** 06 still uses all established repositories, and 05 passes the random stream of 03 through, so the bootstrap draws are the same.
- **Flag counts** (treated / controls):

  | Flag | Treated | Controls | Share of merged PRs |
  | --- | ---: | ---: | ---: |
  | `real_adopter` | 3,541 of 7,792 | (empty) | 52% |
  | `always_merging` | 3,281 | 1,757 | 89% |
  | `regular_before_adoption` | 4,635 | 2,987 | 96% |

  `always_merging` is almost a subset of `regular_before_adoption`: only 33 of its 5,038 repositories are not regular before adoption.

### Limitations to state in the report

- **`real_adopter` and `always_merging` are post-treatment.** Their rows in 4c show how sensitive the results are, not cleaner causal effects.
- **The IPW weights are not re-estimated per subsample.** 06 restricts the weights of the main specification to the kept controls. Balance within a subsample, especially among the larger real adopters, is not guaranteed.
- **`regular_before_adoption` describes active projects.** For small, intermittently active repositories, time to merge cannot be compared cleanly across months, since it is only observed in the months they are active.
- **The thresholds (months 1–3, 10 of 12) are choices.** The sensitivity checks in the experiments point the same way, but the size of the time-to-merge decrease depends on the threshold: −0.09 (6/12), −0.07 (10/12), −0.03 (12/12).
