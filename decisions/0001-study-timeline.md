# 0001: Study timeline

## Context

AIDev v5 only contains agent-authored PRs, so the human-PR baseline (and the months in which a repository had no agentic PRs) has to come from the GitHub API. GH Archive / ClickHouse was ruled out as that source. For 9 AIDev repositories, it captured 92% of opened PRs in March 2025 but only 14% in March 2026, and `merged_at` is empty from November 2025 onwards. Before collecting data, we need to fix the period and the time unit, decide when a repository counts as treated, and choose which repositories form the sample.

Facts from AIDev v5 that shape the choice (computed from `all_pull_request.parquet` and `repository.parquet`):

- **Agent adoption starts in May 2025.** Until April 2025 almost all agentic PRs come from Devin (3–5k per month). In May 2025 Codex (63k) and Copilot (5k) appear, and by June there are ~460k agentic PRs per month.
- **Adoption is staggered.** Among the 25,402 repositories in `repository.parquet`, the month of the first agentic PR is spread out: 332 before May 2025, 819 in May 2025, 1.5k–2.1k per month through December 2025, and 2.7k / 4.0k / 5.0k in January / February / March 2026.
- **AIDev ends on 2026-03-31.** No PRs created after that date are included, and PR states were captured around 2026-04-07. After March 2026 we cannot tell which PRs are agentic.
- **Agentic PRs merge fast.** Of the merged agentic PRs, only 0.24% took more than 30 days and 0.05% more than 90 days.

## Decision

| Element | Choice |
| --- | --- |
| Observation window | **January 2024 – March 2026** (27 months). Amended by [0004](0004-established-repositories.md): the analysis uses April 2024 – March 2026; January – March 2024 only selects established repositories |
| Time unit | Calendar month (UTC), assigned by the PR's `created_at` |
| Pre-period | January 2024 – April 2025 (before agent use was widespread); April 2024 – April 2025 after [0004](0004-established-repositories.md) |
| Treatment | A repository is treated from the month of its first agentic PR in AIDev (staggered adoption) |
| Main sample | Repositories whose first agentic PR falls in **May – December 2025** (~13.4k of the 25.4k in `repository.parquet`), giving at least 16 pre-months and 3 post-months |
| Controls | Repositories adopting in January – March 2026 act as not-yet-treated controls until their adoption month |
| Excluded (sensitivity only) | Repositories adopting before May 2025 (332, mostly Devin): too few, and a different kind of early adopter |

### Measuring merges

- PR states (`createdAt`, `mergedAt`, `closedAt`) for **all** PRs, human and agentic, are collected fresh from the GitHub API (December 2026). AIDev is only used to label which PRs are agentic. Every PR then has at least 8 months of follow-up, which avoids AIDev's April 2026 snapshot (late-March PRs had at most a week to merge).
- The merge outcome is "merged within 30 days of creation". Time to merge is capped at 30 days. The same rule applies to human and agentic PRs. A 90-day cap is run as a robustness check.

## Consequences

- The 16-month pre-period lets us check whether treated and control repositories moved in parallel before adoption, and covers a full year of seasonality before agent use took off.
- A May 2025 – December 2025 cohort supports a staggered difference-in-differences / event-study design rather than a cross-sectional comparison of adoption intensity.
- Data collection covers about 350k repository-months (13.4k repositories × 27 months), or about 680k if all 25.4k repositories are collected so that the not-yet-treated controls are included.
- Starting in July 2024 instead would cut that cost by about a quarter, but would leave less than a full year of pre-period. We rejected this.

### Limitations to state in the report

- "Untreated" means no agentic PRs, not no AI. Copilot code completion and ChatGPT were already common in 2024 and cannot be observed.
- AIDev starts in December 2024, so any earlier agentic PRs (e.g. from early Devin) cannot be seen.
- Repositories adopting in late 2025 have few post-adoption months, because AIDev cannot label agentic PRs after March 2026.
- GitHub returns PRs as they exist today, so PRs deleted since then are missing. This is a small bias.
