# 0002: AIDev study extract

## Context

[0001](0001-study-timeline.md) decided that AIDev v5 is only used to label which PRs are agentic and to fix each repository's treatment month. PR states (`createdAt`, `mergedAt`, `closedAt`) for all PRs, human and agentic, come from the GitHub API instead. The raw AIDev files are large (`all_pull_request.parquet` alone is 6.7 GB, 7.69M PRs across 957k repositories) and mostly hold data the study does not use. We need one small, fixed extract that the rest of the pipeline reads, and we need to decide which information goes into it.

Facts from AIDev v5 that shape the choice:

- **The sample frame is `repository.parquet`.** Its 25,402 repositories have 364,191 agentic PRs in `all_pull_request.parquet`. Every one of them has at least one agentic PR, and `(repo_id, number)` is unique.
- **The repository name and PR number link AIDev to the GitHub API.** The API identifies PRs by `owner/repo` + PR number, and `repository.parquet` provides `full_name`.
- **About a third of agentic PRs come from bot accounts.** 32.4% of PRs in the sample are opened by accounts such as `Copilot`, `devin-ai-integration[bot]`, `google-labs-jules[bot]`, `claude[bot]` and `cursor[bot]`. Most of these accounts are missing from `all_user.parquet`, so author data covers only 72.9% of all PRs. For PRs by human accounts, coverage is 99.9%.
- **`all_user.parquet` is a snapshot.** `followers` was captured when AIDev was built, not when each PR was opened. Only `created_at` (account creation) can be related exactly to the PR date.

## Decision

AIDev is turned into **one CSV, `phase-2/data/aidev_study_prs.csv`, with one row per agentic PR** from the 25,402 repositories in `repository.parquet`. Repository and author columns are repeated on each row so the file can be used on its own. One row per repository is `drop_duplicates("repo_id")`. The extract is built by `phase-2/02_prepare_aidev_for_study.ipynb` from revision `v5`. The file is git-ignored and rebuilt from that notebook.

### Columns kept

| Purpose | Columns | Source |
| --- | --- | --- |
| Join key to the GitHub API data | `repo_full_name`, `pr_number` (plus the stable ids `repo_id`, `pr_id`) | `repository.parquet`, `all_pull_request.parquet` |
| Treatment label | `agent`, `created_at`, `created_month` (calendar month, UTC) | `all_pull_request.parquet` |
| Treatment timing and sample | `first_agentic_month`, `cohort` | derived |
| Repository controls | `repo_language`, `repo_stars`, `repo_forks`, `repo_is_fork` | `repository.parquet` |
| Author experience controls | `author_id`, `author_login`, `author_is_bot`, `author_created_at`, `author_account_age_days`, `author_followers` | `all_pull_request.parquet`, `all_user.parquet` |
| Check against the API data | `aidev_state`, `aidev_merged_at`, `aidev_closed_at` | `all_pull_request.parquet` (April 2026 snapshot) |

### Derived columns

- `first_agentic_month`: the month of the repository's earliest agentic PR, which is its treatment month (0001).
- `cohort`, following 0001:

  | Cohort | First agentic PR | Repositories | Agentic PRs |
  | --- | --- | ---: | ---: |
  | `early` (sensitivity only) | before May 2025 | 332 | 21,678 |
  | `main` | May – December 2025 | 13,404 | 265,586 |
  | `control` (not yet treated) | January – March 2026 | 11,666 | 76,927 |

- `author_account_age_days`: whole days from the author's account creation to the PR's `created_at`.
- `author_is_bot`: the login ends in `[bot]` or is `Copilot`.

### Dropped

- PR `title` and `body`: large free text the study does not use.
- `repo_url`, `html_url` and the repository `url`: these can be rebuilt from `full_name` and the PR number.
- Repository `license` and the author's `following` count: not part of the research design.
- PRs from repositories outside `repository.parquet` (~7.3M PRs).
- The `aidev_*` state columns are kept for checks only and are **not** used as outcomes. Outcomes come from the GitHub API (0001).

## Consequences

- Later steps read one 76 MB CSV instead of 6.7 GB of parquet, and the extract can be rebuilt by running one notebook.
- The extract is the input of the GitHub API collection ([0003](0003-github-api-collection.md), `dataset/collect_github_prs.py`). The repositories to collect are `drop_duplicates("repo_id")`, looked up by `repo_id`. The `cohort` and `repo_stars` columns set the order in which they are fetched.
- API PRs are matched to AIDev on `(repo_id, pr_number)`, which still works for renamed repositories. Any API PR without a match counts as non-agentic.
- `aidev_merged_at` and `aidev_closed_at` can be compared with the API values for the same PRs. Differences should only appear for PRs whose state changed after April 2026.

### Limitations to state in the report

- The extract only contains agentic PRs. Human PRs, and the months in which a repository had no agentic PRs, have to come from the GitHub API.
- The experience controls are not defined for bot-authored PRs (32.4%). Analyses that use them either drop these PRs or treat bot authorship as a category of its own.
- `author_followers` and the repository's `stars` / `forks` were measured at AIDev's snapshot (around April 2026), after treatment. They partly reflect the outcome period and should be read as rough controls, not as pre-treatment values.
- A repository renamed after AIDev's snapshot has an outdated `repo_full_name`. Using `repo_id` for the API lookup avoids this.
