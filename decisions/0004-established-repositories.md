# 0004: Established repositories and an analysis window starting in April 2024

## Context

The panel from [0001](0001-study-timeline.md) gives every repository 27 months (January 2024 – March 2026), and months without PRs are filled with 0. The exploratory analysis in `phase-2/03_event_study_did.ipynb` (section 2a) showed that many of those zeros are not real "no activity" months. They are months before the repository existed or became active:

- **Many repositories start late.** Only about half of the repositories have a PR in January – March 2024 (52% of the controls, 60% of the treated). The rest have their first PR later, and 12–17% have it in their adoption month or later, so they have no pre-period at all.
- **A repository that starts up grows mechanically.** Repository fixed effects remove a constant level, not a trend, so start-up growth shows up as a gap between treated and controls before adoption and breaks parallel trends. On all repositories, the treated repositories' own pre-adoption slope was +0.021 log points per month. Among the repositories already active in early 2024 it is −0.003.
- **The adoption month is selected on activity.** It always contains at least one PR (the first agentic one). For a repository that was empty or dormant before, going from 0 to at least 1 looks like a large effect.
- **The groups enter at different times.** The SMD of the month of the first PR is −0.33 between treated and control repositories. Entry timing is imbalanced and also predicts the outcome trend, so it is a confounder.
- **Reweighting cannot fix this.** A repository with no pre-period has nothing that IPW could reweight.

`study_prs.csv` contains no repository creation date, and only PRs created from 2024-01-01 on (0003). Activity before January 2024 is therefore not observed in the current data.

## Decision

**The analysis only includes established repositories, and the analysis window starts in April 2024.**

| Element | Choice |
| --- | --- |
| Established repository | At least one PR created in **January – March 2024** (the screening period) |
| Analysis window | **April 2024 – March 2026** (24 months). The screening months are dropped from the panel after the screen |
| Pre-period | April 2024 up to the month before adoption: 13 months for the May 2025 cohort, 20 for the December 2025 cohort |
| Applies to | Treated and control repositories alike |
| Where | `phase-2/03_event_study_did.ipynb`, section 2a-ii|

Why it is defined this way:

- **Activity means at least one PR, not repository creation.** The problem is inactivity, not age:
  - an old repository that was dormant and came back around its adoption month causes the same artefact as a new one;
  - a repository created before 2024 with no PRs has no PR history to compare with.
- **The screening period lies outside the analysis window.** If the same months both select the repositories and serve as outcome months, the requirement "at least one PR" pushes those months up. The repositories then fall back towards their usual level, which shows up as an artificial decline at the start of the pre-period.
- **It is a pre-treatment restriction.** The screen is measured more than a year before the earliest adoption (May 2025), so treatment cannot influence it. It is not a bad control.

## Alternatives considered

- **Keep January 2024 as the start and screen on activity in late 2023: rejected for now.**
  - It is the most literal version of "active before the study starts" and keeps the 16-month pre-period.
  - It needs an extra collection pass: one PR count per repository for the screening period (~24.7k search queries).
  - It is still a possible robustness check. If it gives the same conclusions, the start date does not matter for the result.
- **Start earlier, e.g. January 2023: rejected.**
  - It doubles the collection cost of 0003.
  - The extra months lie long before agent adoption and say little about the counterfactual in 2025.
  - It does not solve the entry problem, only moves it to an earlier date.
- **Start later, July 2024 or after: rejected.**
  - It leaves less than a full year of pre-period, so seasonality can no longer be checked (as 0001 already concluded).
  - The earliest cohorts, the only ones with long post-periods, would lose most of their pre-adoption months.
- **Keep all repositories and control for entry timing: rejected.** For repositories with no pre-period, neither the fixed effects nor IPW can recover a comparable baseline.

## Consequences

- **The sample shrinks:** 13,589 of 24,149 repositories remain: 7,792 of 13,024 treated (60%) and 5,797 of 11,125 controls (52%). The panel has 326,136 repository-months.
- **The pre-period is three months shorter** than in 0001: 13 to 20 months instead of 16 to 23. The event study's pre-adoption differences (e = −12 … −2) still fit, and every cohort still has more than a full year before adoption.
- **Entry timing is no longer a confounder.** Every repository in the sample has its first PR in January – March 2024, so `first_pr_time` is dropped from the covariates.
- **Covariates are measured April 2024 – March 2025.** `growth_pre` changes from "January – March 2025 minus January – March 2024" to "January – March 2025 minus April – June 2024". The two quarters are no longer the same season, so the variable also picks up some seasonality. It is a control in the propensity score, not an outcome, so this matters little.
- **Balance improves.** After IPW, every covariate used in the propensity score has |SMD| ≤ 0.022.
- **The full sample is no longer used as a comparison** in the analysis (before, it appeared in the balance plot and as an event-study specification).
- **The estimates barely change** compared with the earlier version, which used the same screen but kept January – March 2024 in the panel. The event study's pre-adoption differences never reached those months, and the static DiD moves from 0.218 to 0.213 for merged PRs.

### Limitations to state in the report

- **The results apply to projects that were already active in early 2024.** They do not cover new projects, including ones started with agents, which may be where agents matter most.
- **The groups keep different shares** (60% vs. 52%), so the remaining sample leans towards older, larger, still-active projects.
- **Repositories can still go dormant inside the window.** The screen only guarantees activity at the start, not throughout (the pre-period active share still differs: SMD 0.12).
- **The restriction does not remove the anticipation ramp** (activity rising in the months just before adoption). That is handled by the choice of baseline in the event study.
