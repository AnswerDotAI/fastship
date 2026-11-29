"""Local-first scaffolding, versioning, Quarto docs, `llms.txt`, and releases for non-nbdev Python, maturin/PyO3, Rust crate, Zig, and npm projects.

- Creating or documenting a fastship project: MUST read `doc(fastship.guidance)`
- extras: core (`fastship.config`, `ship-bump`); `[docs]` (`fastship.docs`, `ship-docs`, `ship-preview`, `ship-llms`, adds `pyskills`); `[test]` (`fastship.test`, `ship-test`, `pytest11` plugin, adds `execnb`, `pyskills`); `[release]`/`[all]` (`fastship.release`, adds `ghapi`, `fastgit`, `build`, `twine`, `nbdev`, `pyyaml`)

### CLIs

- `ship-bump`: bump `X.Y.Z` (`0` major, `1` minor, `2` patch) or `.postN` in `Cargo.toml`, `package.json`, static `[project].version`, or `pkg/__init__.py`, syncing `[tool.fastship].version-files`; exports nbdev notebooks on nbdev Python repos
- `ship-docs`, `ship-preview`: stage `README.md` (`index.md`), auto-generated `docs/api/` pages from public `.py` modules, optional `docs/` guides (`{{< doc ... >}}`), and `llms.txt` into a Quarto site (HTML + `.html.md`, zero Jupyter); `ship-preview` live-reloads `.py` edits; `[tool.nbdev]` delegates to `nbdev-docs`/`nbdev-preview`
- `ship-llms`, `ship-pages`: refresh repo-root `llms.txt` from `pkg/skill.py` (skipped on `[tool.nbdev]`); `ship-pages` adds `.github/workflows/docs.yml`, removes legacy Jekyll files, sets `[project.urls].Documentation`, enables GitHub Pages workflow builds
- `ship-test`: run literate `.py` modules (top-level code + ```` ```{python} ```` blocks) in isolated `execnb` processes; `[tool.nbdev]` delegates to `nbdev-test`; `[test]` registers `pytest11` plugin
- `ship-release`, `ship-pypi`, `ship-gh`, `ship-changelog`: Python/nbdev -> changelog, push, PyPI upload, GitHub release, bump; Rust/Zig/npm/crate/gh-only -> push `vX.Y.Z` tag for CI publish, then bump; `ship-release` refreshes `llms.txt` before tagging
- `ship-new`, `ship-rs-new`, `ship-crate-new`, `ship-zig-new`: scaffold plain Python, maturin/PyO3 Cargo workspace, pure Rust crate, or Zig-backed Python project
- `ship-rs-init`, `ship-npm-init`, `ship-rs-build`, `ship-zig-build`, `ship-pr`: wire existing maturin/npm repos, build local wheels, squash-merge PRs

### Modules

- `fastship.config`: project detection (`find_project`, `project_type`, `find_pkg_path`), config loaders (`get_config`, `get_rs_config`, `get_npm_config`, `get_crate_config`), `ship_bump`, `cargo_bump`
- `fastship.docs`: `ship_docs`, `ship_preview`, `ship_llms`, `refresh_llms`, `docs_base_url`
- `fastship.release`: `Release` (`nbdev.release.Release` subclass for `ShipConfig`), release/scaffolding/pages/PR CLIs
- `fastship.test`: `ship_test`, `test_py`, `run_py_mod`, `py_steps`, `find_test_mods`, `has_py_tests`
"""
