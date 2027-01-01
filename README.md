# kreiersync repository catalog

A searchable list of the public repositories owned by [@kreiersync](https://github.com/kreiersync), refreshed by GitHub Actions and published with GitHub Pages.

## Catalog API v1

The required endpoint is:

```text
https://kreiersync.github.io/catalog/api/v1/catalog.json
```

Its JSON follows the required `CatalogResponse` shape from the shared [kreier/catalog OpenAPI 3.1 specification](https://kreier.github.io/catalog/api/v1/openapi.yaml). It includes repository metadata, default-branch commit counts, aggregate statistics, account information, and source/build timestamps. Only public repositories are included; private repository names and metadata are filtered out.

The website is available at <https://kreiersync.github.io/catalog/>. The workflow rebuilds on pushes to `main`, monthly, and on manual dispatch. It uses GitHub's built-in `GITHUB_TOKEN`; no personal access token or extra repository secrets are required.

## Local build

```bash
GITHUB_TOKEN="$(gh auth token)" python3 scripts/build_catalog.py --owner kreiersync --output-dir _site
cp index.html _site/index.html
```

Run the builder's tests with `python3 -m unittest discover -s tests -v`.
