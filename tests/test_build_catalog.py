import json
import os
import tempfile
import unittest
from datetime import date
from io import BytesIO
from unittest.mock import patch

from scripts import build_catalog


class BuildCatalogTests(unittest.TestCase):
    def test_private_repositories_are_excluded_across_pages(self):
        private_repo = {"name": "private", "private": True}
        public_repo = {"name": "public", "private": False}
        unknown_visibility = {"name": "unknown"}
        with patch.object(
            build_catalog,
            "github_json",
            side_effect=[
                ([private_repo, public_repo, unknown_visibility], {"Link": '<https://api.github.com/page/2>; rel="next"'}),
                ([{"name": "also-public", "private": False}], {}),
            ],
        ):
            result = build_catalog.fetch_public_repositories("kreiersync", "token")
        self.assertEqual(result, [public_repo, {"name": "also-public", "private": False}])

    def test_commit_count_reads_last_page_link(self):
        repo = {"full_name": "kreiersync/public", "default_branch": "main"}
        headers = {"Link": '<https://api.github.com/repos/kreiersync/public/commits?page=17>; rel="last"'}
        with patch.object(build_catalog, "github_json", return_value=([{"sha": "abc"}], headers)):
            self.assertEqual(build_catalog.fetch_commit_count(repo, "token"), 17)

    def test_graphql_request_authenticates_with_github_token(self):
        with patch.object(
            build_catalog.urllib.request, "urlopen", return_value=BytesIO(b'{"data": {}}')
        ) as urlopen:
            self.assertEqual(build_catalog.github_graphql("query", {}, "token"), {"data": {}})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer token")

    def test_contributions_payload_has_standard_shape_and_uses_github_token(self):
        response = {
            "data": {
                "user": {
                    "contributionsCollection": {
                        "totalCommitContributions": 5,
                        "totalIssueContributions": 0,
                        "totalPullRequestContributions": 0,
                        "totalPullRequestReviewContributions": 0,
                        "totalRepositoryContributions": 0,
                        "restrictedContributionsCount": 0,
                        "contributionCalendar": {
                            "totalContributions": 5,
                            "weeks": [{
                                "contributionDays": [
                                    {"date": "2027-01-03", "contributionCount": 0},
                                    {"date": "2027-01-04", "contributionCount": 2},
                                    {"date": "2027-01-05", "contributionCount": 3},
                                    {"date": "2027-01-06", "contributionCount": 99},
                                ],
                            }],
                        },
                    },
                },
            },
        }
        profile = {
            "login": "kreiersync",
            "id": 371171274,
            "name": "Kreier Sync",
            "html_url": "https://github.com/kreiersync",
            "created_at": "2027-01-01T00:00:00Z",
        }
        with (
            patch.object(build_catalog, "github_graphql", return_value=response) as graphql,
            patch.object(build_catalog, "utc_timestamp", return_value="2027-01-05T00:00:00Z"),
        ):
            payload = build_catalog.fetch_contributions(
                profile, "token", today=date(2027, 1, 5)
            )

        graphql.assert_called_once()
        self.assertEqual(graphql.call_args.args[1]["login"], "kreiersync")
        self.assertEqual(graphql.call_args.args[2], "token")
        self.assertEqual(payload["auth_mode"], "github_token")
        self.assertEqual(payload["totals"]["total_contributions"], 5)
        self.assertEqual(payload["totals"]["active_days"], 2)
        self.assertEqual(payload["totals"]["longest_streak_days"], 2)
        self.assertEqual(payload["totals"]["current_streak_days"], 2)
        self.assertEqual(
            payload["years"][0]["months"],
            [{"month": "2027-01", "total_contributions": 5, "active_days": 2}],
        )

    def test_payload_has_catalog_api_v1_shape_and_public_only_summary(self):
        repo = {
            "name": "public",
            "full_name": "kreiersync/public",
            "html_url": "https://github.com/kreiersync/public",
            "created_at": "2024-01-02T03:04:05Z",
            "updated_at": None,
            "pushed_at": None,
            "private": False,
            "size": 12,
            "stargazers_count": 3,
            "forks_count": 1,
            "open_issues_count": 2,
            "language": "Python",
            "license": {"spdx_id": "MIT"},
            "archived": False,
            "fork": False,
            "has_pages": True,
            "topics": ["catalog"],
        }
        with (
            patch.object(build_catalog, "fetch_profile", return_value={
                "login": "kreiersync",
                "id": 371171274,
                "html_url": "https://github.com/kreiersync",
            }),
            patch.object(build_catalog, "fetch_public_repositories", return_value=[repo]),
            patch.object(build_catalog, "fetch_commit_count", return_value=7),
        ):
            payload = build_catalog.build_catalog("kreiersync", "token")

        self.assertTrue({
            "schema_version", "api_spec", "generated_at", "account",
            "schedule", "links", "summary", "repositories", "sources",
        }.issubset(payload))
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["account"]["login"], "kreiersync")
        self.assertTrue({
            "name", "full_name", "html_url", "default_branch", "created_at",
            "size_kb", "commit_count", "stars", "forks", "open_issues",
            "archived", "fork", "has_pages", "data_source",
        }.issubset(payload["repositories"][0]))
        self.assertEqual(payload["repositories"][0]["commit_count"], 7)
        self.assertEqual(payload["summary"]["public_repositories"], 1)
        self.assertEqual(payload["summary"]["total_commits_default_branch"], 7)
        self.assertEqual(payload["summary"]["top_languages"], [{"name": "Python", "repository_count": 1}])
        self.assertEqual(
            payload["links"]["status"],
            "https://kreiersync.github.io/catalog/api/v1/status.json",
        )
        self.assertEqual(
            payload["links"]["contributions"],
            "https://kreiersync.github.io/catalog/api/v1/contributions.json",
        )
        self.assertNotIn("private", str(payload))

    def test_main_writes_catalog_and_contributions_endpoints(self):
        catalog = {
            "account": {"login": "kreiersync"},
            "summary": {"public_repositories": 1, "contributions_all_years": None},
            "sources": [],
        }
        contributions = {
            "generated_at": "2027-01-05T00:00:00Z",
            "totals": {"total_contributions": 12},
            "years": [{"year": 2027}],
        }
        with tempfile.TemporaryDirectory() as output_dir:
            with (
                patch("sys.argv", ["build_catalog.py", "--output-dir", output_dir]),
                patch.dict(os.environ, {"GITHUB_TOKEN": "token"}),
                patch.object(build_catalog, "build_catalog", return_value=catalog),
                patch.object(build_catalog, "fetch_contributions", return_value=contributions),
            ):
                build_catalog.main()

            api_dir = os.path.join(output_dir, "api", "v1")
            with open(os.path.join(api_dir, "catalog.json"), encoding="utf-8") as file:
                written_catalog = json.load(file)
            with open(os.path.join(api_dir, "contributions.json"), encoding="utf-8") as file:
                written_contributions = json.load(file)
        self.assertEqual(written_catalog["summary"]["contributions_all_years"], 12)
        self.assertEqual(written_catalog["sources"][0]["name"], "github_graphql_api")
        self.assertEqual(written_contributions, contributions)


if __name__ == "__main__":
    unittest.main()
