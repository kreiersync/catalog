# Changelog

Notable changes to this project are documented here.

This changelog follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.0] - 2027-01-01

### Added

- Contributions API v1 endpoint with yearly/monthly totals and contribution streaks.
- Recommended status API v1 metadata during GitHub Pages deployment.
- License and release badges in the README.
- Tests covering contributions payload generation and endpoint output.

## [0.1.0] - 2027-01-01

### Added

- Searchable GitHub Pages site listing public repositories owned by `kreiersync`.
- Catalog API v1 JSON endpoint with account and repository metadata, aggregate statistics, and source/build timestamps.
- GitHub Actions workflow to test, build, and deploy the catalog on pushes to `main`, monthly, or by manual dispatch.
- Unit tests covering public repository filtering, commit counts, and the API response shape.
- Documentation for the API, update schedule, local builds, and tests.
