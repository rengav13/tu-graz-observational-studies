"""Add PR size (additions, deletions, changed files) to the study dataset, as a separate pass.

Reads `study_prs.csv` (from `collect_github_prs.py`) and looks each PR up by its `pr_node_id`, 100 PRs per GraphQL
query. GitHub computes the size from the diff, which makes these queries slow; that is why this is not part of the
main collection. PRs are processed in the same priority order as the main script (cohort, then stars), so a partial
run covers the most relevant repositories first. If the run stops, the next run continues where it left off.

Output (in --dir, default: this folder):
  study_pr_sizes.csv  repo_id, pr_number, additions, deletions, changed_files
                      Join to study_prs.csv on (repo_id, pr_number). Empty sizes: PR no longer accessible.

Examples:
  python dataset/collect_pr_sizes.py                          # all PRs in study_prs.csv
  python dataset/collect_pr_sizes.py --cohorts main --only-merged
"""
from __future__ import annotations

import argparse
import csv
import os
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import pandas as pd

from collect_github_prs import GitHub, ServerError, github_token, log

DEFAULT_DIR = Path(__file__).resolve().parent
COLUMNS = ["repo_id", "pr_number", "additions", "deletions", "changed_files"]
SIZE_QUERY = """query($ids: [ID!]!) { RATE_LIMIT nodes(ids: $ids) { ... on PullRequest {
                  additions deletions changedFiles } } }"""


def fetch_sizes(gh: GitHub, batch: list[tuple[int, int, str]]) -> list[dict]:
    """Sizes for a batch of (repo_id, pr_number, node_id). Halves the batch if GitHub keeps timing out."""
    try:
        nodes = gh.query(SIZE_QUERY, {"ids": [b[2] for b in batch]})["nodes"]
    except ServerError:
        if len(batch) == 1:
            nodes = [None]
        else:
            half = len(batch) // 2
            return fetch_sizes(gh, batch[:half]) + fetch_sizes(gh, batch[half:])
    return [{"repo_id": rid, "pr_number": num,
             "additions": (n or {}).get("additions"), "deletions": (n or {}).get("deletions"),
             "changed_files": (n or {}).get("changedFiles")}
            for (rid, num, _), n in zip(batch, nodes)]


def load_todo(directory: Path, out_path: Path, cohorts: list[str] | None, only_merged: bool) -> pd.DataFrame:
    prs = pd.read_csv(directory / "study_prs.csv",
                      usecols=["repo_id", "pr_number", "pr_node_id", "cohort", "merged_at"],
                      dtype_backend="pyarrow")
    if cohorts:
        prs = prs[prs["cohort"].isin(cohorts)]
    if only_merged:
        prs = prs[prs["merged_at"].notna()]
    prs = prs[prs["pr_node_id"].notna()]

    priority = pd.read_csv(directory / "study_repos.csv", usecols=["repo_id", "priority"]).drop_duplicates("repo_id")
    prs = prs.merge(priority, on="repo_id", how="left").sort_values(["priority", "pr_number"])

    if out_path.exists():
        done = pd.read_csv(out_path, usecols=["repo_id", "pr_number"], dtype_backend="pyarrow")
        prs = prs.merge(done.assign(_done=True), on=["repo_id", "pr_number"], how="left")
        prs = prs[prs["_done"].isna()]
    return prs[["repo_id", "pr_number", "pr_node_id"]]


def prepare_output(out_path: Path):
    """Create the file, or cut off a half-written last line left by an interrupted run."""
    if not out_path.exists():
        with open(out_path, "w", newline="") as f:
            csv.writer(f).writerow(COLUMNS)
        return
    with open(out_path, "rb+") as f:
        data_end = f.seek(0, os.SEEK_END)
        if data_end == 0:
            return
        f.seek(max(0, data_end - 65536))
        tail = f.read()
        if not tail.endswith(b"\n"):
            f.truncate(data_end - len(tail) + tail.rfind(b"\n") + 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, default=DEFAULT_DIR,
                   help="folder with study_prs.csv / study_repos.csv; the output is written there too")
    p.add_argument("--cohorts", nargs="+", choices=["main", "control", "early"], help="default: all cohorts")
    p.add_argument("--only-merged", action="store_true", help="only merged PRs (enough for time-to-merge models)")
    p.add_argument("--workers", type=int, default=6, help="queries in parallel")
    p.add_argument("--limit", type=int, help="only the first N PRs in priority order (for testing)")
    args = p.parse_args()

    out_path = args.dir / "study_pr_sizes.csv"
    prepare_output(out_path)
    todo = load_todo(args.dir, out_path, args.cohorts, args.only_merged)
    if args.limit:
        todo = todo.head(args.limit)
    log(f"{len(todo):,} PRs to fetch, {args.workers} workers")
    if todo.empty:
        return

    gh = GitHub(github_token())
    rows_iter = zip(todo["repo_id"].astype(int), todo["pr_number"].astype(int), todo["pr_node_id"].astype(str))
    batches = iter(lambda: [b for _, b in zip(range(100), rows_iter)], [])

    t0, done = time.time(), 0
    with ThreadPoolExecutor(args.workers) as pool, open(out_path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)

        def submit():
            batch = next(batches, None)
            return pool.submit(fetch_sizes, gh, batch) if batch else None

        pending = {fut for fut in (submit() for _ in range(args.workers * 2)) if fut}
        while pending:
            finished, pending = wait(pending, return_when=FIRST_COMPLETED)
            for fut in finished:
                rows = fut.result()
                writer.writerows(rows)
                f.flush()
                done += len(rows)
                if done % 10_000 < len(rows) or done == len(todo):
                    rate = done / (time.time() - t0)
                    log(f"{done:,}/{len(todo):,} PRs, quota {gh.remaining}, "
                        f"ETA {(len(todo) - done) / rate / 3600:.1f} h")
                nxt = submit()
                if nxt:
                    pending.add(nxt)
    log(f"Finished: {out_path}")


if __name__ == "__main__":
    main()
