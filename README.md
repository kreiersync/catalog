# kreiersync repository catalog

![GitHub License](https://img.shields.io/github/license/kreiersync/catalog)
![GitHub Release](https://img.shields.io/github/v/release/kreiersync/catalog)

A searchable directory of the public repositories owned by [@kreiersync](https://github.com/kreiersync). The site and its JSON API are published with GitHub Pages.

## Use the catalog

- **Website:** <https://kreiersync.github.io/catalog/>
- **Catalog API v1:** <https://kreiersync.github.io/catalog/api/v1/catalog.json>
- **Contributions API v1:** <https://kreiersync.github.io/catalog/api/v1/contributions.json>
- **Build status API v1:** <https://kreiersync.github.io/catalog/api/v1/status.json>
- **API specification:** [Catalog OpenAPI 3.1 specification](https://kreier.github.io/catalog/api/v1/openapi.yaml)

The API response follows the specification's `CatalogResponse` shape. It provides account information, repository metadata, aggregate statistics, source information, and generation timestamps. Repositories are sourced from GitHub's public REST API; entries marked private are excluded.

The response includes the default branch commit count and common repository fields such as stars, forks, language, topics, license, and archive/fork status. Some fields are intentionally `null` or empty when this catalog does not obtain that information (for example, release version, detailed languages, and Pages statistics). Commit counts are a snapshot of the default branch and can change between builds.

The contributions endpoint includes yearly and monthly GitHub contribution totals and streaks. The status endpoint contains GitHub Pages build metadata compatible with `kreier/status-api` v1.

## Updates and deployment

GitHub Actions runs the build and deploy workflow when a commit is pushed to `main`, on the first day of each month, or when manually dispatched from the Actions tab. The workflow runs the test suite, generates the catalog and public contribution JSON, creates status metadata, and publishes the site to GitHub Pages. It uses the repository-provided `GITHUB_TOKEN`; no personal access token or additional secret is needed.

## Build locally

Requirements: Python 3 and a GitHub token with permission to read public repository data. For an authenticated `gh` CLI session:

```bash
mkdir -p _site
cp index.html _site/index.html
GITHUB_TOKEN="$(gh auth token)" python3 scripts/build_catalog.py \
  --owner kreiersync \
  --output-dir _site
```

The generated API files are `_site/api/v1/catalog.json` and `_site/api/v1/contributions.json`; the Pages workflow also generates `_site/api/v1/status.json`. To build for a different account, pass its login to `--owner`.

Run the tests with:

```bash
python3 -m unittest discover -s tests -v
```

## License

This project is distributed under the terms in [LICENSE](LICENSE).
