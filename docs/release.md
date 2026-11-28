---
title: Releases and scaffolding
description: Version bumping, changelog generation, PyPI and GitHub releases, and project scaffolding
order: 1
module: fastship.release
---

`fastship` automates version bumps, changelogs, PyPI uploads, GitHub releases, and project scaffolding for Python, nbdev, maturin/PyO3, Rust crate, Zig, and npm repositories.

## Releasing

`ship_release` detects the project layout and runs the full release flow. For Python and nbdev projects it updates `CHANGELOG.md`, commits and pushes, builds and uploads to PyPI, creates the GitHub release, and bumps the version. For maturin/PyO3, Zig, npm, and pure-Rust crate projects it pushes a `vX.Y.Z` tag so CI builds and publishes artifacts, then bumps the version.

```bash
ship-release
ship-release --yes --no-editor
```

{{< doc ship_release >}}

Run individual release stages with `ship_changelog`, `ship_pypi`, and `ship_release_gh`, or subclass `Release` to customize GitHub issue changelog grouping.

{{< doc ship_changelog >}}

{{< doc ship_pypi >}}

{{< doc ship_release_gh >}}

{{< doc Release >}}

## Version bumping

`ship_bump` increments a semantic version component (`0` major, `1` minor, `2` patch) or `.postN` suffix in `Cargo.toml`, `package.json`, static `[project].version`, or `pkg/__init__.py`, synchronizing any paths listed in `[tool.fastship].version-files`.

```bash
ship-bump
ship-bump --part 1
ship-bump --part 2 --unbump
```

{{< doc fastship.config.ship_bump >}}

{{< doc fastship.config.cargo_bump >}}

## Scaffolding and project setup

Create a new repository layout with `ship_new`, `ship_rs_new`, `ship_crate_new`, or `ship_zig_new`. Configure existing repositories with `ship_rs_init` or `ship_npm_init`, build local platform wheels with `ship_rs_build` or `ship_zig_build`, and squash-merge pull requests with `ship_pr`.

{{< doc ship_new >}}

{{< doc ship_rs_new >}}

{{< doc ship_crate_new >}}

{{< doc ship_zig_new >}}

{{< doc ship_rs_init >}}

{{< doc ship_npm_init >}}

{{< doc ship_rs_build >}}

{{< doc ship_zig_build >}}

{{< doc ship_pr >}}

## Helpers

{{< doc fastship.config.find_project >}}

{{< doc fastship.config.get_config >}}

{{< doc fastship.config.get_rs_config >}}

{{< doc fastship.config.get_npm_config >}}

{{< doc fastship.config.get_crate_config >}}
