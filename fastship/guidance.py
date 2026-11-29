r"""How to structure, configure, version, and document `fastship` projects.

## `fastship` vs `nbdev`

- `fastship`: plain `.py`, maturin/PyO3, pure Rust crate, Zig, npm, or GitHub-only projects; Markdown docs without Jupyter; flat layout (`mypkg/`, `tests/`, `docs/`, `pyproject.toml`), not `src/`
- `nbdev`: notebook-first Python libraries where executable Jupyter lessons are source and tests (`nbs/`, `[tool.nbdev]`); `ship-bump`, `ship-docs`, `ship-preview`, `ship-test`, and `ship-release` work on nbdev repos by delegating to `nbdev`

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

## Docs layout, sidebars, and `llms.txt`

- site inputs: `README.md` -> `index.md`; public `.py` modules auto-generate API pages under `docs/api/` via `pyskills.docs.mod_page` (skips `skill.py`, `guidance.py`, `_*.py`, and modules covered by a hand-written `docs/*.md`); optional `docs/*.md` / `docs/*.qmd` for cross-module guides
- module frontmatter: `# - order: 1` and `# - title: My Title` comments immediately after a module docstring (`pyskills.docs.py_frontmatter`); paragraph 1 becomes YAML `description:` (and `llms.txt` summary), paragraphs 2+ become the page body
- ordering and sections: numeric `order:` (`# - order:` or YAML frontmatter) sorts ahead of alphabetical; subfolders group into sidebar sections; `dir/index.md` sets section `title:` and `order:` (frontmatter-only creates no empty page; adding body prose creates a landing page); staged `docs/api/index.md` defaults to `title: API`
- `[tool.docs]`: omit by default; add in `pyproject.toml` only for explicit section overrides, external links, or `exclude`
- symbol links: `ship-docs` and `ship-preview` auto-link backticked symbols across the current repo (relative links) and installed `nbdev` entry-point packages via `pyskills.docs.DocLookup`; `ship-llms` and `ship-release` maintain `pkg/_modidx.py` (`d = ...`), and `ship-*-new` / `ship-pages` add `[project.entry-points.nbdev]` (`pkg = "pkg._modidx:d"`) for inbound cross-repo links
- LLM docs: `pkg/skill.py` + optional docstring-only `pkg/guidance.py` (`doc(pyskills.createskill)`); `ship-llms` and `ship-release` write repo-root `llms.txt` (linking `docs/` and `docs/api/*.html.md` when `.github/workflows/docs.yml` exists) and `llms-*.txt` companions, and sync `pkg/_modidx.py` (`docs = ...` and `d = ...`)
- preview: `ship-preview` runs `quarto preview`, re-staging on `README.md`, `pyproject.toml`, `llms.txt`, `docs/`, and package `.py` edits (clears cached package modules so docstring/docment edits live-reload)

## Writing module and API docstrings

- **GUIDANCE**, not rules: everything below is guidance, NEVER a mechanical rule; judge each docstring and signature in context across neighboring functions and the whole module, and discuss with the user when unsure
- single source: prefer keeping usage, examples, invariants, and edge cases in module, class, and function docstrings + docments over standalone `.md` stubs    /`doc()` runs locally; `.md`-only prose is invisible to `doc()` and drifts
- public surface first: before documenting, grep workspace callers; usually `_`-prefix single-use internal plumbing and drop from `__all__`, keeping reusable helpers with an independent contract public (bottom `## Helpers` if minor)    /every public symbol costs `doc(mod)` context and page noise
- density and completeness: aim for clear, helpful docs without bloat; document non-obvious contracts, units, defaults, and invariants so callers needn't read source; usually skip weightless docstrings on self-explanatory 1-line properties/methods; `r"..."` when backslashes appear
- module docstring: paragraph 1 = crisp 1-line summary (`doc(mod)`, `llms.txt`, Quarto `description:`); paragraphs 2+ = workflows, CLI/code examples, setup/auth, and module-wide exception conventions where useful
- order and sections: `__all__` sets public API boundary; AST source order sets reading order (top-to-bottom); non-first top-level string literals render as Markdown sections in `doc(mod)` and `mod_page` (symbols nest one level below preceding headings); use where sections aid scanning (classes already create headers; avoid `# ---` banners); constants and submodules skipped; classes render `__init__` plus own public methods/properties at `level + 1`
- docments and types: prefer trailing `# comment` docments (params, `)->Path: # ...`, dataclass fields via MRO) when meaning, units, defaults, or neighbor consistency benefit, and usually keep self-explanatory short signatures on one line; prefer concise annotations (`Literal[...]` for fixed options) over `Args:`/`Returns:` or RST (`:param:`, `.. note::`)    /judge alongside neighboring functions; mechanical line-count or arg-count cutoffs produce inconsistent or under-documented APIs
- shared params: when 3+ parameters repeat across functions, consider `@delegates(primary)` on siblings (or a real option helper or private `_shared_params`, rather than a public no-op in `__all__`); `docments` inherits types, defaults, and `#` comments automatically; optional module `__pyskill_params__ = {'group': ('p1', ...)}` collapses them into `**group` + `## shared params:` in `doc(mod)` while `doc(fn)` and `mod_page` keep full docments
- bodies and examples: paragraph 1 = 1-line summary (`doc(mod)` row); blank line + plain Markdown body (tight demos, small tables, backticks) where helpful; soft-wrap prose (single `\n` only for code, lists, tables, headings, doctests; hard-wrapping breaks Markdown/Quarto); prefer inline function-specific exceptions over boilerplate `Raises:`; blank line before `- ` lists after a label (`Attributes:`)
- PyO3 modules: wrapped `.py` follows the same guidance; pure Rust extensions: re-export `.py` (e.g. `pkg/__init__.py`) with explicit `from ._native import ...`, concise `##` section strings, and literal `__all__` auto-generates `docs/api/` with zero call overhead; soft-wrap Rust `///` prose and avoid Python keywords like `class` as param names so `inspect.signature` works

## Literate module testing

- executable blocks: ```` ```{python} ```` fences in module, class, function, method, and top-level section docstrings (plus compiled PyO3 Rust `///` docstrings on explicitly re-exported symbols) execute top-to-bottom interspersed with top-level code in `execnb.shell.CaptureShell`; plain ```` ```python ```` fences stay illustrative
- order: top-level code runs in order; each `def`/`class` runs before its own and its members' docstring blocks; non-first top-level strings run in place; `body[0]` module docstring blocks defer until after all definitions
- hidden setup and tests: top-level string starting with `#| hide` carrying ```` ```{python} ```` fences (hidden from `doc()` and `mod_page`, executed by `ship-test` and `pytest`)
- directives: `#| eval: false`, `#| slow`, `#| notest`, `#| hide` inside ```` ```{python} ```` blocks; `# - skip_exec: true` / `# - eval: false` in module frontmatter (`[tool.fastship].tst-flags` defaults to `notest slow`; override via `--flags` / `--do-all`)
- running: `ship-test` runs eligible modules in isolated processes (`[tool.nbdev]` delegates to `nbdev-test`); `fastship[test]` registers a `pytest11` plugin so bare `pytest -q` runs literate modules alongside `tests/` (including repos with `testpaths = ["tests"]`)

## Optional `docs/*.md` guides

- when: cross-module tutorials, workflows, or conceptual guides that don't map 1:1 to a single module
- shortcodes: `{{< doc pkg.mod.sym >}}` (default `level=3`), `{{< doc pkg.mod >}}` (default `level=2`); frontmatter `module: pkg.mod` resolves bare names and skips auto-generating `docs/api/<mod>.md`; `expand_docs` skips fenced and inline code
- prose: concise reference prose (`doc(aai_pyskills.write_docs)`); usually omit obvious `from <pkg> import ...` lines in examples
"""
