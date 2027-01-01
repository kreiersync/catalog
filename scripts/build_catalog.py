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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GITHUB_API = "https://api.github.com"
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
            "status": None,
            "contributions": None,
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
    output = args.output_dir / "api" / "v1" / "catalog.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {output} ({payload['summary']['public_repositories']} public repositories)")


if __name__ == "__main__":
    main()
