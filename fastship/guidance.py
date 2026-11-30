r"""How to structure, configure, version, and release `fastship` projects.

## `fastship` vs `nbdev`

- `fastship`: plain `.py`, maturin/PyO3, pure Rust crate, Zig, npm, or GitHub-only projects; flat layout (`mypkg/`, `tests/`, `docs/`, `pyproject.toml`), not `src/`; docs, literate testing, `llms.txt`, and GitHub Pages are handled by `octavo`
- `nbdev`: notebook-first Python libraries where executable Jupyter lessons are source and tests (`nbs/`, `[tool.nbdev]`); `ship-bump` and `ship-release` work on nbdev repos by delegating to `nbdev`

## Project types and versioning

Type|Scaffold/init|Version source|`ship-release` flow
-|-|-|-
Plain Python|`ship-new`|`pkg/__init__.py` (`dynamic = ["version"]`) or static `[project].version`|changelog, push, local PyPI upload, GitHub release, bump
Maturin/PyO3|`ship-rs-new`, `ship-rs-init`|`Cargo.toml` (`[workspace.package]` or `[package]`); unpublished `py/` member via `[tool.maturin].manifest-path`|push `vX.Y.Z` tag (CI builds/publishes), bump
Rust crate|`ship-crate-new`|`Cargo.toml` (no `pyproject.toml`)|push `vX.Y.Z` tag (CI publishes), bump
Zig Python|`ship-zig-new`|`pkg/__init__.py` (wheel-only)|push `vX.Y.Z` tag (CI builds/publishes), bump
npm|`ship-npm-init`|`package.json`|push `vX.Y.Z` tag (OIDC CI publishes), bump
GitHub-only|`ship-new` + static version|static `[project].version`, no buildable package|GitHub release + bump (no PyPI)

- versions: strict `X.Y.Z` or `X.Y.Z.postN` only; list synced copies in `[tool.fastship].version-files` (exact single-match check)
- config: `[tool.fastship]` (`branch`, `package`, `wheel-only`, `version-files`, `changelog`); `[project.urls].Documentation` overrides the inferred GitHub Pages base URL
- docs, API docstrings, literate `.py` testing, `llms.txt`, and GitHub Pages: see `doc(octavo.guidance)` and `doc(octavo.skill)`
"""
