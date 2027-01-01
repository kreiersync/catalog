#!/usr/bin/env python3
"""Build the static Catalog API v1 endpoint for GitHub Pages."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

GITHUB_API = "https://api.github.com"
GITHUB_GRAPHQL = "https://api.github.com/graphql"
API_SPEC_URL = "https://kreier.github.io/catalog/api/v1/openapi.yaml"
PAGES_URL = "https://kreiersync.github.io/catalog/"
SCHEDULE_CRON = "14 3 1 * *"


def utc_timestamp(value: str | None = None) -> str:
    if value:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def github_json(url: str, token: str | None) -> tuple[Any, dict[str, str]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "kreiersync-catalog",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response), dict(response.headers.items())
    except urllib.error.HTTPError as error:
        if error.code == 409 and "/commits?" in url:
            return [], dict(error.headers.items())
        raise RuntimeError(f"GitHub API request failed ({error.code}): {url}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"GitHub API request failed: {url}: {error.reason}") from error


def next_page(link_header: str) -> str | None:
    for part in link_header.split(","):
        match = re.search(r'<([^>]+)>;\s*rel="([^"]+)"', part.strip())
        if match and match.group(2) == "next":
            return match.group(1)
    return None


def fetch_profile(owner: str, token: str | None) -> dict[str, Any]:
    url = f"{GITHUB_API}/users/{urllib.parse.quote(owner)}"
    profile, _ = github_json(url, token)
    return profile


def github_graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    request = urllib.request.Request(
        GITHUB_GRAPHQL,
        data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "kreiersync-catalog",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"GitHub GraphQL request failed ({error.code})") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"GitHub GraphQL request failed: {error.reason}") from error
    if payload.get("errors"):
        raise RuntimeError(f"GitHub GraphQL returned errors: {payload['errors']}")
    return payload


def compute_streaks(days_by_date: dict[str, int], today_iso: str) -> tuple[int, int]:
    positive_days = sorted(
        date.fromisoformat(day) for day, count in days_by_date.items()
        if count > 0 and day <= today_iso
    )
    longest = 0
    running = 0
    previous_day: date | None = None
    for current_day in positive_days:
        if previous_day is not None and current_day - previous_day == timedelta(days=1):
            running += 1
        else:
            running = 1
        longest = max(longest, running)
        previous_day = current_day

    today = date.fromisoformat(today_iso)
    cursor = today if days_by_date.get(today_iso, 0) > 0 else today - timedelta(days=1)
    current = 0
    while days_by_date.get(cursor.isoformat(), 0) > 0:
        current += 1
        cursor -= timedelta(days=1)
    return longest, current


def fetch_contributions(
    profile: dict[str, Any],
    token: str,
    today: date | None = None,
) -> dict[str, Any]:
    today_date = today or datetime.now(timezone.utc).date()
    today_iso = today_date.isoformat()
    created_at = profile.get("created_at")
    from_year = max(2007, int(created_at[:4])) if created_at else today_date.year
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          totalIssueContributions
          totalPullRequestContributions
          totalPullRequestReviewContributions
          totalRepositoryContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    totals = {
        "total_contributions": 0,
        "commit_contributions": 0,
        "issue_contributions": 0,
        "pull_request_contributions": 0,
        "pull_request_review_contributions": 0,
        "repository_contributions": 0,
        "restricted_contributions": 0,
    }
    years = []
    days_by_date: dict[str, int] = {}
    for year in range(from_year, today_date.year + 1):
        response = github_graphql(
            query,
            {
                "login": profile["login"],
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
            token,
        )
        user = (response.get("data") or {}).get("user")
        if not user:
            raise RuntimeError(f"GitHub GraphQL returned no user for {profile['login']}")
        collection = user["contributionsCollection"]
        calendar = collection["contributionCalendar"]
        month_totals: dict[str, dict[str, int]] = {}
        year_active_days = 0
        for week in calendar.get("weeks") or []:
            for contribution_day in week.get("contributionDays") or []:
                day = contribution_day["date"]
                if day > today_iso or day[:4] != str(year):
                    continue
                count = int(contribution_day["contributionCount"])
                days_by_date[day] = count
                month = day[:7]
                month_total = month_totals.setdefault(
                    month, {"total_contributions": 0, "active_days": 0}
                )
                month_total["total_contributions"] += count
                if count > 0:
                    year_active_days += 1
                    month_total["active_days"] += 1

        year_totals = {
            "total_contributions": int(calendar.get("totalContributions") or 0),
            "commit_contributions": int(collection.get("totalCommitContributions") or 0),
            "issue_contributions": int(collection.get("totalIssueContributions") or 0),
            "pull_request_contributions": int(collection.get("totalPullRequestContributions") or 0),
            "pull_request_review_contributions": int(
                collection.get("totalPullRequestReviewContributions") or 0
            ),
            "repository_contributions": int(collection.get("totalRepositoryContributions") or 0),
            "restricted_contributions": int(collection.get("restrictedContributionsCount") or 0),
        }
        for key, value in year_totals.items():
            totals[key] += value
        years.append({
            "year": year,
            **year_totals,
            "active_days": year_active_days,
            "months": [
                {"month": month, **month_total}
                for month, month_total in sorted(month_totals.items())
            ],
        })

    longest_streak, current_streak = compute_streaks(days_by_date, today_iso)
    start_date = min(days_by_date) if days_by_date else f"{from_year}-01-01"
    end_date = max(days_by_date) if days_by_date else today_iso
    return {
        "schema_version": 1,
        "api_spec": API_SPEC_URL,
        "generated_at": utc_timestamp(),
        "account": {
            "login": profile["login"],
            "id": profile.get("id"),
            "name": profile.get("name"),
            "html_url": profile["html_url"],
            "catalog_url": PAGES_URL,
            "created_at": utc_timestamp(created_at) if created_at else None,
        },
        "auth_mode": "github_token",
        "has_restricted_contributions": totals["restricted_contributions"] > 0,
        "date_range": {
            "from_year": from_year,
            "to_year": today_date.year,
            "start_date": start_date,
            "end_date": end_date,
        },
        "totals": {
            **totals,
            "active_days": sum(1 for count in days_by_date.values() if count > 0),
            "longest_streak_days": longest_streak,
            "current_streak_days": current_streak,
        },
        "years": years,
    }


def fetch_public_repositories(owner: str, token: str | None) -> list[dict[str, Any]]:
    url: str | None = (
        f"{GITHUB_API}/users/{urllib.parse.quote(owner)}/repos"
        "?type=owner&sort=created&direction=desc&per_page=100"
    )
    repositories: list[dict[str, Any]] = []
    while url:
        page, headers = github_json(url, token)
        repositories.extend(repo for repo in page if repo.get("private") is False)
        url = next_page(headers.get("Link", headers.get("link", "")))
    return repositories


def fetch_commit_count(repo: dict[str, Any], token: str | None) -> int:
    owner, name = repo["full_name"].split("/", 1)
    branch = urllib.parse.quote(repo.get("default_branch") or "main", safe="")
    url = (
        f"{GITHUB_API}/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(name)}"
        f"/commits?per_page=1&sha={branch}"
    )
    commits, headers = github_json(url, token)
    link_header = headers.get("Link", headers.get("link", ""))
    last_page = None
    for part in link_header.split(","):
        match = re.search(r'<([^>]+)>;\s*rel="([^"]+)"', part.strip())
        if match and match.group(2) == "last":
            last_page = match.group(1)
            break
    if last_page:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(last_page).query)
        return int(query.get("page", ["0"])[0])
    return len(commits)


def repository_entry(repo: dict[str, Any], commit_count: int) -> dict[str, Any]:
    created_at = repo.get("created_at")
    if not created_at:
        raise ValueError(f"Repository {repo.get('full_name', repo.get('name'))} has no created_at")
    license_info = repo.get("license") or {}
    license_id = license_info.get("spdx_id")
    return {
        "name": repo["name"],
        "full_name": repo["full_name"],
        "html_url": repo["html_url"],
        "description": repo.get("description"),
        "default_branch": repo.get("default_branch") or "main",
        "created_at": utc_timestamp(created_at),
        "updated_at": utc_timestamp(repo["updated_at"]) if repo.get("updated_at") else None,
        "pushed_at": utc_timestamp(repo["pushed_at"]) if repo.get("pushed_at") else None,
        "last_commit_at": utc_timestamp(repo["pushed_at"]) if repo.get("pushed_at") else None,
        "size_kb": int(repo.get("size") or 0),
        "commit_count": commit_count,
        "stars": int(repo.get("stargazers_count") or 0),
        "forks": int(repo.get("forks_count") or 0),
        "open_issues": int(repo.get("open_issues_count") or 0),
        "primary_language": repo.get("language"),
        "languages": [],
        "license": license_id if license_id not in ("", "NOASSERTION") else None,
        "version": None,
        "archived": bool(repo.get("archived")),
        "fork": bool(repo.get("fork")),
        "has_pages": bool(repo.get("has_pages")),
        "site_url": None,
        "status_url": None,
        "pages_stats": None,
        "topics": sorted(str(topic) for topic in repo.get("topics", [])),
        "data_source": "github_api",
    }


def build_catalog(owner: str, token: str | None) -> dict[str, Any]:
    profile = fetch_profile(owner, token)
    repositories = fetch_public_repositories(owner, token)
    with ThreadPoolExecutor(max_workers=8) as executor:
        commit_counts = list(executor.map(lambda repo: fetch_commit_count(repo, token), repositories))
    entries = [
        repository_entry(repo, count)
        for repo, count in zip(repositories, commit_counts, strict=True)
    ]

    languages: dict[str, int] = {}
    for entry in entries:
        language = entry["primary_language"]
        if language:
            languages[language] = languages.get(language, 0) + 1

    summary = {
        "public_repositories": len(entries),
        "archived_repositories": sum(entry["archived"] for entry in entries),
        "fork_repositories": sum(entry["fork"] for entry in entries),
        "pages_enabled_repositories": sum(entry["has_pages"] for entry in entries),
        "total_commits_default_branch": sum(entry["commit_count"] for entry in entries),
        "total_size_kb": sum(entry["size_kb"] for entry in entries),
        "total_stars": sum(entry["stars"] for entry in entries),
        "total_forks": sum(entry["forks"] for entry in entries),
        "total_pages_size_bytes": None,
        "contributions_all_years": None,
        "top_languages": [
            {"name": name, "repository_count": count}
            for name, count in sorted(languages.items(), key=lambda item: (-item[1], item[0]))[:10]
        ],
    }
    return {
        "schema_version": 1,
        "api_spec": API_SPEC_URL,
        "generated_at": utc_timestamp(),
        "account": {
            "login": profile["login"],
            "id": profile.get("id"),
            "name": profile.get("name"),
            "html_url": profile["html_url"],
            "catalog_url": PAGES_URL,
            "created_at": utc_timestamp(profile["created_at"]) if profile.get("created_at") else None,
        },
        "schedule": {"cadence": "monthly", "cron": SCHEDULE_CRON},
        "links": {
            "self": f"{PAGES_URL}api/v1/catalog.json",
            "status": f"{PAGES_URL}api/v1/status.json",
            "contributions": f"{PAGES_URL}api/v1/contributions.json",
            "accounts": None,
            "openapi": API_SPEC_URL,
        },
        "summary": summary,
        "repositories": entries,
        "sources": [
            {
                "name": "github_rest_api",
                "url": f"{GITHUB_API}/users/{urllib.parse.quote(owner)}/repos",
                "generated_at": utc_timestamp(),
                "status": "ok",
            }
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="kreiersync", help="GitHub account login.")
    parser.add_argument("--output-dir", default="_site", type=Path, help="Built site directory.")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    if not token:
        print("GITHUB_TOKEN is required to build the catalog.", file=sys.stderr)
        raise SystemExit(1)

    payload = build_catalog(args.owner, token)
    contributions = fetch_contributions(payload["account"], token)
    payload["summary"]["contributions_all_years"] = contributions["totals"]["total_contributions"]
    payload["sources"].append({
        "name": "github_graphql_api",
        "url": GITHUB_GRAPHQL,
        "generated_at": contributions["generated_at"],
        "status": "ok",
    })
    api_dir = args.output_dir / "api" / "v1"
    api_dir.mkdir(parents=True, exist_ok=True)
    catalog_output = api_dir / "catalog.json"
    catalog_output.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    contributions_output = api_dir / "contributions.json"
    contributions_output.write_text(
        json.dumps(contributions, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Wrote {catalog_output} ({payload['summary']['public_repositories']} public repositories)")
    print(
        f"Wrote {contributions_output} "
        f"({contributions['totals']['total_contributions']} contributions across "
        f"{len(contributions['years'])} years)"
    )


if __name__ == "__main__":
    main()
