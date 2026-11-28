"""How to structure, configure, version, and document `fastship` projects.

## `fastship` vs `nbdev`

- `fastship`: plain `.py`, maturin/PyO3, pure Rust crate, Zig, npm, or GitHub-only projects; Markdown docs without Jupyter; flat layout (`mypkg/`, `tests/`, `docs/`, `pyproject.toml`), not `src/`
- `nbdev`: notebook-first Python libraries where executable Jupyter lessons are source and tests (`nbs/`, `[tool.nbdev]`); `ship-bump`, `ship-docs`, `ship-preview`, and `ship-release` work on nbdev repos by delegating to `nbdev`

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

- site inputs: `README.md` -> `index.md`; guides and API pages in `docs/*.md` or `docs/*.qmd`
- ordering and sections: numeric `order:` in YAML frontmatter sorts ahead of alphabetical; subfolders group into sidebar sections; `dir/index.md` sets section `title:` and `order:` (frontmatter-only creates no empty page; adding body prose creates a section landing page)
- `[tool.docs]`: omit by default; add in `pyproject.toml` only for explicit section overrides, external links, or `exclude`
- LLM docs: `pkg/skill.py` + optional docstring-only `pkg/guidance.py` (`doc(pyskills.createskill)`); `ship-llms` and `ship-release` write repo-root `llms.txt` (and `llms-*.txt` for docstring-only companions) and sync non-module doc links into `pkg/_modidx.py` (`docs = ...`)

## Writing curated `docs/*.md` pages

- frontmatter: `title:`, `description:`, optional `order:`, optional `module: pkg.mod` (resolves bare `{{< doc sym >}}` and `{{< doc Cls.meth >}}` against `module`, falling back to full dotted paths)
- organization: group by concept or workflow (as nbdev notebooks), never alphabetical or full-module dumps; interleave concise prose (`doc(aai_pyskills.write_docs)`) and realistic examples with `{{< doc ... >}}` (default `level=3`, override with `level=2`)
- snippet imports: omit obvious `from <documented_pkg> import ...` lines (documented API is implied); when examples need a non-obvious import (un-re-exported submodule or external helper used across sections), put one short import block near the top with a one-line note explaining why
- scope: document public API users call; minor utilities go under `## Helpers` at the bottom, internal/unimportant symbols omitted
- escaping: `expand_docs` skips fenced code blocks and inline code spans, so shortcode examples render verbatim
- preview: `ship-preview` runs `quarto preview`, re-staging on `README.md`, `pyproject.toml`, `docs/`, and package `.py` edits (clears cached package modules so docstring/docment edits live-reload)
"""
