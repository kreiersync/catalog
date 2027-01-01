import unittest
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
        self.assertNotIn("private", str(payload))


if __name__ == "__main__":
    unittest.main()
