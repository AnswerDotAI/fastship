"""Local-first scaffolding, versioning, and releases for non-nbdev Python, maturin/PyO3, Rust crate, Zig, and npm projects.

- Creating or structuring a fastship project: MUST read `doc(fastship.guidance)`
- extras: core (`fastship.config`, `ship-bump`); `[release]`/`[all]` (`fastship.release`, adds `aai-octavo`, `ghapi`, `fastgit`, `build`, `twine`, `nbdev`, `pyyaml`)
- docs, literate testing, `llms.txt`, and GitHub Pages live in `octavo` (`doc(octavo.skill)`, `doc(octavo.guidance)`)

### CLIs

- `ship-bump`: bump `X.Y.Z` (`0` major, `1` minor, `2` patch) or `.postN` in `Cargo.toml`, `package.json`, static `[project].version`, or `pkg/__init__.py`, syncing `[tool.fastship].version-files`; exports nbdev notebooks on nbdev Python repos
- `ship-release`, `ship-pypi`, `ship-gh`, `ship-changelog`: Python/nbdev -> changelog, push, PyPI upload, GitHub release, bump; Rust/Zig/npm/crate/gh-only -> push `vX.Y.Z` tag for CI publish, then bump; `ship-release` refreshes `llms.txt` via `octavo.llms` before tagging
- `ship-new`, `ship-rs-new`, `ship-crate-new`, `ship-zig-new`: scaffold plain Python, maturin/PyO3 Cargo workspace, pure Rust crate, or Zig-backed Python project
- `ship-rs-init`, `ship-npm-init`, `ship-rs-build`, `ship-zig-build`, `ship-pr`: wire existing maturin/npm repos, build local wheels, squash-merge PRs

### Modules

- `fastship.config`: project detection (`find_project`, `project_type`, `find_pkg_path`), config loaders (`get_config`, `get_rs_config`, `get_npm_config`, `get_crate_config`), `ship_bump`, `cargo_bump`
- `fastship.release`: `Release` (`nbdev.release.Release` subclass for `ShipConfig`), release/scaffolding/PR CLIs
"""
