r"""Build, test, document, and ship Python (notebooks or `.py`), Rust/maturin, Rust crate, Zig, npm, and web/blog projects fast.

notation: /why
- project layout, config, API docs, testing, release: `doc(fastship.guidance)`
- notebook authoring (code, docs, tests): MUST read `doc(fastship.notebooks)`
- module docstrings from existing notebooks: `doc(fastship.moddocs)`
- Quarto or `nbdev` migration: `doc(fastship.migrate)`

### CLIs

Area|Commands
-|-
Scaffold / adopt|`ship-new NAME [--kind python\|maturin\|crate\|zig\|site] [--nb]`, `ship-rs-init`, `ship-npm-init`, `ship-rs-build`, `ship-zig-build`
Notebooks|`ship-export [path]`, `ship-sync`, `ship-watch`, `ship-clean`, `ship-diff`, `ship-diff-driver`, `ship-merge`, `ship-fix`
Test / prep|`ship-test [path]` (notebooks + literate `.py` + `pytest` once), `ship-prepare` (`export` + `test` + `clean`)
Docs / sites|`ship-docs [path]`, `ship-preview [path]`, `ship-readme`, `ship-llms [path]`, `ship-pages`, `ship-migrate-quarto`
Release / git|`ship-bump`, `ship-changelog`, `ship-pypi`, `ship-gh`, `ship-release`, `ship-pr`, `ship-help`

### Conventions

- config: `ship.toml` or `[tool.fastship]` (never both; optional); packaging metadata in native manifests + git remote; no personal config file
- layout: source `ship/` (explicit `ship-path` overrides, e.g. `"."`); output `_docs/`
- formats: mix `.ipynb`, `.py`, `.md`, `.qmd`, render scripts (`*.md.py`, `*.qmd.py`, `*.svg.py`) freely; `.md`/`.py` `{python}` fences test under `ship-test` and render statically; `.qmd` executes `{python}` at build time via `execnb.minipy` (zero Jupyter)
- tracked vs built: `ship-export` → modules, `_modidx.py` (syms + `docs`), marker-guarded `README.md`/`CONTRIBUTING.md`, `export_procs`; `ship-watch` → saved module + `export_procs`; `ship-docs` → disposable `_docs/` (HTML, `.md`, `llms*.txt`; authored `ship/llms.txt` copied verbatim); `ship-readme` overwrites standalone; `ship-llms` prints `llms.txt` (or `--out`)
- nav & links: one order drives sidebar, `_docs/llms.txt`, `_modidx.docs` (final in `doc(pkg)`, `doc(pkg.skill)`); `.md` copies; entry points: write `fastship` only, `DocLookup` reads `fastship` + legacy `nbdev`
- git drivers: `ship-diff-driver` (text + notebooks) and `ship-merge` via git config + `.gitattributes`; Jupyter pre-save clean (`fastship.clean.clean_jupyter`): separate opt-in (`tutorials/git_friendly_jupyter.md`)
"""

__all__ = []
