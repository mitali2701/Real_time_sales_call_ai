#!/usr/bin/env python3
"""Update docs/PROJECT_STATUS.md from live GitHub repository state via gh CLI."""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO = "mitali2701/Real_time_sales_call_ai"
ROOT = Path(__file__).resolve().parent.parent
STATUS_PATH = ROOT / "docs" / "PROJECT_STATUS.md"

MILESTONE_ORDER = [
    "M0 Foundation",
    "M1 Identity and Tenancy",
    "M2 Configuration and Knowledge",
    "M3 AI and Speech",
    "M4 UI and CRM",
    "M5 Workflows and Security",
    "M6 Release 0.1.0",
]


def run_cmd(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}"
        )
    return proc.stdout


def gh_api_paginated(endpoint: str) -> list[dict]:
    out = run_cmd(["gh", "api", "--paginate", endpoint])
    if not out.strip():
        return []
    return json.loads(out)


def extract_cnv_id(title: str) -> str:
    m = re.search(r"\[(CNV-\d{3})\]", title)
    return m.group(1) if m else ""


def extract_dependencies(body: str) -> list[str]:
    m = re.search(r"## Dependencies\s*\r?\n(.*?)(?:\r?\n## |\Z)", body or "", flags=re.S)
    if not m:
        return []
    block = m.group(1)
    if block.strip().lower() == "none":
        return []
    ids: list[str] = []
    for r_match in re.finditer(r"CNV-(\d{3})\s+to\s+CNV-(\d{3})", block):
        start, end = int(r_match.group(1)), int(r_match.group(2))
        ids.extend(f"CNV-{n:03d}" for n in range(start, end + 1))
    for s_match in re.finditer(r"CNV-\d{3}", block):
        cid = s_match.group(0)
        if cid not in ids:
            ids.append(cid)
    return ids


def has_label(issue: dict, name: str) -> bool:
    return any(lbl.get("name") == name for lbl in issue.get("labels", []))


def determine_next_recommended(issues: list[dict]) -> str:
    by_cnv = {extract_cnv_id(i["title"]): i for i in issues if extract_cnv_id(i["title"])}
    open_issues = [i for i in issues if i["state"] == "open"]
    open_issues.sort(key=lambda i: (extract_cnv_id(i["title"]) or "ZZZ", i["number"]))

    for iss in open_issues:
        if has_label(iss, "status:blocked"):
            continue
        deps = extract_dependencies(iss.get("body", ""))
        unmet = [d for d in deps if d in by_cnv and by_cnv[d]["state"] != "closed"]
        if not unmet:
            return f"#{iss['number']} — {iss['title']}"

    if open_issues:
        first = open_issues[0]
        return f"#{first['number']} — {first['title']} (check dependencies)"
    return "All tracked issues are closed."


def build_status_markdown(
    issues: list[dict],
    milestones: list[dict],
    prs: list[dict],
    branch: str,
    commit_sha: str,
) -> str:
    total = len(issues)
    closed = [i for i in issues if i["state"] == "closed"]
    open_issues = [i for i in issues if i["state"] == "open"]
    blocked = [i for i in open_issues if has_label(i, "status:blocked")]
    in_progress = [
        i
        for i in open_issues
        if not has_label(i, "status:blocked")
        and (has_label(i, "status:in-progress") or any(extract_cnv_id(i["title"]) in (pr.get("title", "") + pr.get("body", "")) for pr in prs if pr.get("state") == "open"))
    ]
    not_started_count = len(open_issues) - len(blocked) - len(in_progress)
    pct = (len(closed) / total * 100.0) if total else 0.0

    closed_sorted = sorted(
        closed, key=lambda i: i.get("closed_at") or "", reverse=True
    )
    latest_completed = (
        f"#{closed_sorted[0]['number']} — {closed_sorted[0]['title']}"
        if closed_sorted
        else "None yet (repository baseline & planning stage)"
    )

    ms_by_title = {m["title"]: m for m in milestones}
    current_milestone = "M0 Foundation"
    for m_title in MILESTONE_ORDER:
        m = ms_by_title.get(m_title)
        if m and m.get("open_issues", 0) > 0:
            current_milestone = m_title
            break

    blocker_text = (
        ", ".join(f"#{i['number']} ({extract_cnv_id(i['title']) or i['title']})" for i in blocked)
        if blocked
        else "Baseline prototype import defect (`CNV-003` — `codebase/app.py` fails with `ModuleNotFoundError` on missing `stt`/`utils`/`nlp` packages); GitHub CLI token requires `project` scope (`gh auth refresh -s project,read:project`) for automated Project v2 Board API setup."
    )

    next_task = determine_next_recommended(issues)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Milestone breakdown table
    ms_rows = []
    for m_title in MILESTONE_ORDER:
        m = ms_by_title.get(m_title)
        if not m:
            continue
        m_open = m.get("open_issues", 0)
        m_closed = m.get("closed_issues", 0)
        m_total = m_open + m_closed
        m_pct = (m_closed / m_total * 100.0) if m_total else 0.0
        ms_rows.append(
            f"| {m_title} | {m_total} | {m_closed} | {m_open} | {m_pct:.1f}% |"
        )

    prio_counts = Counter()
    class_counts = Counter()
    for iss in issues:
        for lbl in iss.get("labels", []):
            name = lbl["name"]
            if name.startswith("priority:"):
                prio_counts[name] += 1
            elif name.startswith("class:"):
                class_counts[name] += 1

    open_prs = [p for p in prs if p.get("state") == "open"]
    pr_lines = (
        "\n".join(f"- #{p['number']} — {p['title']} ({p['html_url']})" for p in open_prs)
        if open_prs
        else "- None"
    )

    return f"""# CONVORA AI — Project Status

> **Source of Truth:** Live GitHub Issues, Milestones, and Pull Requests from [`{REPO}`](https://github.com/{REPO})  
> **Generated by:** [`scripts/update_project_status.py`](../scripts/update_project_status.py)

## Overview

| Metric | Value |
|---|---|
| **Current Project Phase** | Phase 0 — Repository Audit, Foundation & Tracking Setup |
| **Current Milestone** | {current_milestone} |
| **Git Branch / Latest Commit** | `{branch}` (`{commit_sha}`) |
| **Total Planned Tasks** | {total} |
| **Completed Tasks** | {len(closed)} |
| **In-Progress Tasks** | {len(in_progress)} |
| **Blocked Tasks** | {len(blocked)} |
| **Not-Started Tasks** | {not_started_count} |
| **Completion Percentage** | {pct:.1f}% ({len(closed)}/{total}) |
| **Latest Completed Task** | {latest_completed} |
| **Current Blocker** | {blocker_text} |
| **Next Recommended Task** | {next_task} |
| **Last Updated** | {now_utc} |

---

## Milestone Progress

| Milestone | Total Issues | Closed | Open | Completion |
|---|---:|---:|---:|---:|
{chr(10).join(ms_rows)}

---

## Backlog Breakdown by Priority & Class

- **Priority:** `priority:P0`: {prio_counts['priority:P0']} | `priority:P1`: {prio_counts['priority:P1']} | `priority:P2`: {prio_counts['priority:P2']}
- **Class:** `class:A`: {class_counts['class:A']} | `class:B`: {class_counts['class:B']}

---

## Open Pull Requests

{pr_lines}

---

## How to Refresh This File

```powershell
python scripts/update_project_status.py
```

This script queries the authenticated GitHub CLI (`gh`) and recomputes all counts directly from GitHub state without hardcoded progress figures.
"""


def main() -> int:
    try:
        raw_issues = gh_api_paginated(f"repos/{REPO}/issues?state=all&per_page=100")
        issues = [i for i in raw_issues if "pull_request" not in i]
        milestones = gh_api_paginated(f"repos/{REPO}/milestones?state=all&per_page=100")
        prs = gh_api_paginated(f"repos/{REPO}/pulls?state=all&per_page=100")
    except Exception as exc:
        print(f"Error fetching GitHub state: {exc}", file=sys.stderr)
        return 1

    try:
        branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"]).strip()
        commit_sha = run_cmd(["git", "rev-parse", "--short", "HEAD"]).strip()
    except Exception:
        branch = "unknown"
        commit_sha = "unknown"

    content = build_status_markdown(issues, milestones, prs, branch, commit_sha)
    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATUS_PATH.write_text(content, encoding="utf-8")
    print(f"Updated {STATUS_PATH} ({len(issues)} issues, {len(milestones)} milestones, {len(prs)} PRs).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
