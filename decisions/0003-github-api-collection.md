# 0003: Collecting PR data from the GitHub API

## Context

The research question compares PR throughput and time to merge before and after a repository starts using coding agents. AIDev alone cannot answer it:

- **AIDev only has agentic PRs.** The extract from [0002](0002-aidev-study-extract.md) holds 364,191 agentic PRs from 25,402 repositories, but none of their human PRs. Without them there is no baseline: no pre-period (January 2024 – April 2025), no human PRs in post-adoption months, and no months in which a repository had no agentic PRs.
- **AIDev's PR states are frozen at its April 2026 snapshot.** PRs created in late March 2026 had at most a week to merge. [0001](0001-study-timeline.md) requires every PR to have at least 8 months of follow-up.
- **AIDev cannot measure experience for human authors outside its own PRs.** `all_user.parquet` covers only authors of agentic PRs.
- **GH Archive / ClickHouse was ruled out** (0001). It captured only 14% of opened PRs in March 2026 and has no `merged_at` from November 2025.

So we need our own collection of **all** PRs (human, bot and agentic) for the sample repositories, taken directly from the GitHub API.

### What the cost test measured

A test on 150 randomly drawn main-sample repositories:

- **Lookup by ID works.** 149 of 150 repositories were found (one returns 404). 5 had been renamed since AIDev's snapshot, and looking them up by `repo_id` found them under the new name.
- **Search counts are exact.** For 3 fully paged repositories, the number of PRs returned by search matched the paginated count exactly.
- **The volume is very skewed.** PRs created in the window per repository have a median of 109 and a mean of 741. The top 5% of repositories need 62% of the requests. At this rate, the 25.4k repositories hold about **18.8M PRs, ~214k requests of 100 PRs each**.
- **Every request costs 1 point**, whichever fields it asks for. One token has 5,000 points per hour, so the full collection takes **~43 hours** at one token.
- **Fields change the response time, not the points.** Extra seconds per 100-PR page, compared with a minimal query (IDs, dates, state):

  | Fields | Extra s/page |
  | --- | ---: |
  | PR size (`additions`, `deletions`, `changedFiles`) | +5.08 |
  | Reviews (count, first review) | +1.35 |
  | Comments count | +0.50 |
  | Merged by | +0.49 |
  | Author details (id, account creation, followers) | +0.07 |
  | `authorAssociation`, `isCrossRepository`, author login / type | ~0 |

  The full query (without size) takes 3.4 s per page. With 6 parallel workers that is ~0.57 s per page, below the 0.72 s per page the quota allows, so the quota, not the fields, sets the run time. PR size would make the requests heavy enough to cause 502 errors and roughly triple the run time.

### Repositories without a language

653 of the 25,402 repositories (2.6%) have no `repo_language` in AIDev: 250 in the main sample, 402 in the controls and 1 early adopter. Most of them are not software projects. The largest are curated lists and collections (`sindresorhus/awesome`, `punkpeye/awesome-mcp-servers`, `x1xhlol/system-prompts-and-models-of-ai-tools`, `vuejs/awesome-vue`) and practice repositories (`firstcontributions/first-contributions`). A PR there usually adds a link or a line of text, so throughput and time to merge mean something different from a code repository. They are only 0.8% of the requests in the cost-test sample, so dropping them hardly changes the cost; the reason is the study itself.

## Decision

Two scripts in `dataset/` at the project root build the study dataset from the 0002 extract and the GitHub API. The output is written to `dataset/` as well. Whether and how the dataset is committed is decided separately.

### Sample

- **All three cohorts are collected**, so the not-yet-treated controls from 0001 can be used.
- **Repositories without a `repo_language` are excluded** (653 repositories, 2.6%). This leaves 24,749 repositories: 13,154 main, 11,264 control and 331 early. The script can still include them with `--include-no-language`, e.g. for a robustness check.
- **Extreme repositories are kept.** No cap on PRs per repository, because a cap would remove exactly the most active projects.

### Order

Repositories are fetched by relevance to the study, then by popularity, so a partial collection still covers the most useful repositories:

1. `cohort == "main"`, then `"control"`, then `"early"`
2. within a cohort, by `repo_stars`, most first

Each repository gets a `priority` rank in this order.

### Main collection: `dataset/collect_github_prs.py`

- **Input:** `phase-2/data/aidev_study_prs.csv` (0002) and the observation window, by default 2024-01-01 – 2026-03-31 (0001). Both can be changed on the command line.
- **Repositories are looked up by `repo_id`**, 100 per GraphQL query, using the node ID derived from the numeric ID. This follows renames and marks deleted or private repositories as `not_found` instead of dropping them silently.
- **PRs are fetched with the GraphQL search API**, `repo:<name> is:pr created:<start>..<end>`, 100 PRs per page. Only PRs created in the window are downloaded. Search returns at most 1,000 results per query, so a date range with more results is split in half until each part fits.
- **Fields collected (one row per PR, `dataset/study_prs.csv`):**

  | Level | Columns | Used for |
  | --- | --- | --- |
  | Repository | `repo_id`, `repo_full_name`, `repo_current_name`, `cohort`, `first_agentic_month`, `repo_language`, `repo_stars`, `repo_forks`, `repo_is_fork` | Treatment timing, sample, controls (from 0002) |
  | PR | `pr_id`, `pr_node_id`, `pr_number`, `created_at`, `created_month`, `closed_at`, `merged_at`, `state`, `is_draft`, `is_cross_repository` | Join key; outcomes: merged within 30 / 90 days, time to merge (0001); PRs from forks |
  | Author | `author_login`, `author_type`, `author_id`, `author_is_bot`, `author_association`, `author_created_at`, `author_account_age_days`, `author_followers` | Bot flag and experience controls for **all** PRs, human and agentic |
  | Review | `merged_by_login`, `comments_count`, `reviews_count`, `first_review_at`, `first_review_author_login` | Review cycle time; telling self-merges and automated merges apart (e.g. Codex's ~40-second median time to merge) |
  | AIDev | `is_agentic`, `agent`, `aidev_state`, `aidev_merged_at`, `aidev_closed_at` | Treatment label; check against AIDev's snapshot |

  A PR is agentic if `(repo_id, pr_number)` matches a PR in the AIDev extract. Every other PR is non-agentic. `author_is_bot` is true for GitHub `Bot` accounts, `Copilot` and logins ending in `[bot]`.
- **`dataset/study_repos.csv`** has one row per repository: current name, status (`done`, `not_found`, `error`), archive flag, PRs fetched, agentic PRs expected and matched, requests used. It is also the progress log.

### PR size: `dataset/collect_pr_sizes.py`

PR size (`additions`, `deletions`, `changed_files`) is collected in a **separate pass after the main collection**, because it is by far the slowest field. The script reads `study_prs.csv`, looks PRs up by `pr_node_id` (100 per query) in the same priority order, and writes `dataset/study_pr_sizes.csv`, joined on `(repo_id, pr_number)`. It can be limited with `--cohorts` and `--only-merged`.

AIDev's `pr_commit_details.parquet` has per-commit sizes for 98.8% of the agentic PRs, but not for human PRs, and the sum of commits is not the final diff. It cannot give a size that is comparable between human and agentic PRs.

### Operational rules

- **6 parallel workers** by default, which keeps the run limited by the quota rather than by response time.
- **Rate limits are respected.** The scripts read `rateLimit { remaining resetAt }` from each response and pause all workers until the reset when fewer than 100 points are left. They back off and retry on secondary limits (403/429) and 5xx errors. A page that keeps failing with 5xx is retried with half the page size.
- **Both scripts resume.** Output is appended per repository (main) or per batch (size). A restart skips finished work and cuts off a partly written last write. Repositories that end in `error` are retried on the next run.
- **The token comes from `GITHUB_TOKEN`**, or from the GitHub CLI (`gh auth token`). It is never written to code, logs or output.

## Consequences

- Every PR in the sample repositories has the same source and the same follow-up rule, whether it is human or agentic, so the outcomes in 0001 can be built for every repository-month.
- Experience controls and the bot flag now exist for human PRs as well, measured the same way as for agentic PRs.
- Review timing makes it possible to look at review cycle time directly, not only time to merge.
- Expected run time at one token: **~43 h** for the main collection (24.7k repositories) and **~81 h** for the size pass over all PRs. The size pass is shorter with `--only-merged` or `--cohorts main`. With 4 group members' tokens, each running a share of the repositories, it is about a quarter of that.
- Because of the priority order, stopping early still leaves a usable main sample, ordered by popularity.
- Excluding repositories without a language loses 250 main-sample and 402 control repositories. These are mostly lists and collections, so the remaining sample is closer to the population the research question is about: software projects.
- `aidev_merged_at` / `aidev_closed_at` can be compared with the API values for the same PRs as a check of the join and the script. `agentic_prs_matched` vs `agentic_prs_in_window` in `study_repos.csv` shows how many AIDev PRs search did not return.

### Limitations to state in the report

- The API returns PRs as they exist at collection time (December 2026). PRs deleted since then, and repositories deleted or made private, are missing. This is a small survivorship bias.
- `author_followers` is measured at collection time, not when the PR was opened. Account age is exact.
- PRs that an agent created but AIDev did not recognise count as non-agentic. This dilutes the treatment slightly.
- The language filter uses GitHub's automatic language detection at AIDev's snapshot. A real software project can have no language (e.g. an archived repository whose code moved elsewhere, such as `dotnet/roslyn-analyzers`), and a list repository can have one. The filter removes most non-software repositories, not all of them.
- Rate limits make the collection slow. The data is a snapshot taken over several days, not at a single moment.
