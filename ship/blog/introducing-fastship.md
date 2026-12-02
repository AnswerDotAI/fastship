---
title: Introducing fastship
description: One Python tool to build, test, document, and publish Python, Rust, Zig, npm, and web projects without Quarto or a Jupyter server.
date: 2026-12-02
author: Jeremy Howard
categories: [release, fastship]
---

`fastship` builds, tests, documents, and publishes Python, Rust, Zig, npm, and web projects from one package. It succeeds `nbdev` and builds on ideas from `nbdev` and Quarto, replacing separate tools for exporting, testing, docs, and publishing with one Python library that needs neither Quarto nor a Jupyter server.

![](/images/card.svg)

Over the past few years, our repositories stopped fitting into a neat split between notebook libraries and plain packages. A single project often mixes Jupyter notebooks, ordinary `.py` modules, Rust or Zig extensions, Markdown guides, a documentation site, and `llms.txt`. Keeping `nbdev`, Quarto, `twine`, `build`, custom GitHub Actions, and release scripts aligned across a hundred repositories meant repeating the same configuration in every one. `fastship` combines them in one package with one config schema and one command prefix (`ship-`).

## Mix notebooks, Python, and Markdown in one repo

In a `fastship` project, authored source files live in `ship/`. You can mix `.ipynb` notebooks, `.md` guides, executable `.qmd` pages, and Python render scripts (`*.md.py`, `*.svg.py`) in the same folder. If a plain Python package has no `ship/` directory, `ship-docs` still builds its site from `README.md` and its `.py` files.

Notebook authoring keeps the full `nbdev` workflow. `ship-export` writes Python modules stamped with cell IDs. `ship-sync` pulls edits made in your editor back into the source notebooks. `ship-clean` strips noisy Jupyter metadata before commits. For Git diffs and merges, `ship-diff-driver` handles both notebooks and plain text files, and `ship-merge` resolves notebook conflicts.

`fastship` documents plain `.py` modules without a notebook wrapper. It reads each public module in source order and renders the module docstring, top-level Markdown strings, classes, functions, and trailing docment comments into `api/` pages using the same `DocRenderer` behind `show_doc`.

## Fast docs, blogs, and LLM output without Quarto

`ship-docs` builds HTML and `.md` copies of every page into `_docs/` directly in Python using `mdhtml`, indexes them with Pagefind, and links backticked Python symbols across `fastship` and legacy `nbdev` packages. Pure-Python projects build in under a second. Multi-notebook sites preprocess notebooks in parallel so full sites like `ship.fast.ai` finish in a couple of seconds.

Code execution follows the file extension. `{python}` fences inside `.md` files and `.py` docstrings render statically during `ship-docs` and execute during `ship-test`. Only `.qmd` files execute `{python}` blocks at site-build time, running in `execnb.minipy` without starting a Jupyter server.

One navigation order produces the HTML sidebar, `_docs/llms.txt` (plus companion `llms-*.txt` files from skill and guidance modules), and the installed `_modidx.py` catalog that `pyskills` `doc()` reads. Blogs use the same static site engine. Add a `listing` block to `ship/blog/index.md` with `sidebar: false` and `feed: true` to publish dated cards, category filters, and an RSS feed at `/blog/index.xml`. Set `draft-mode = "unlinked"` to share draft posts by direct URL while hiding them from listings, feeds, and search.

## One test command and one release loop

`ship-test` runs notebook lessons, executable `{python}` blocks inside `.py` docstrings (in isolated `execnb.minipy` processes), and `pytest` suites under one command. You can write runnable examples in a module's docstrings and test them in CI alongside notebooks and unit tests.

Configuration stays minimal. Optional site and tool settings live in either `ship.toml` (for standalone sites, blogs, or Rust crates) or `[tool.fastship]` in `pyproject.toml`, while package metadata stays in its native manifest (`pyproject.toml`, `Cargo.toml`, or `package.json`).

`ship-release` reads those native manifests and handles both local and tag-based publishing:

- For pure-Python and notebook packages, it updates `CHANGELOG.md` from labeled pull requests and issues, builds and uploads locally with `uv build` and `uv publish`, creates the GitHub release, and pushes the version bump.
- For Rust/maturin workspaces, Rust crates, Zig CFFI packages, and npm packages, it pushes an annotated `vX.Y.Z` tag for GitHub Actions to build and publish platform artifacts, then bumps the version immediately.

Run `ship-pages` once to configure GitHub Pages workflow deployment. The reusable `AnswerDotAI/workflows/ship-ci@master` and `ship-docs@master` actions run CI and docs with one `fastship` install.

## Getting started

Install `fastship` with `uv` or `pip` and scaffold a new project:

```sh
uv pip install fastship
ship-new my-pkg                # plain Python package
ship-new my-pkg --nb           # Python package with notebooks in ship/
ship-new my-pkg --kind maturin # Rust/PyO3 workspace (add --nb for notebooks)
ship-new my-site --kind site   # standalone website or blog
```

Inside a project, the daily loop is four commands:

```sh
ship-export    # export notebooks, _modidx.py, and generated README.md
ship-test      # run notebooks, literate .py docstring examples, and pytest
ship-preview   # live-preview docs at http://localhost:8000
ship-release   # changelog, publish, GitHub release, and version bump
```

See [Getting Started](/getting_started.ipynb), the [end-to-end walkthrough](/tutorials/tutorial.ipynb), or the [blogging guide](/tutorials/blogging.ipynb) for details. For an existing `nbdev` or Quarto repository, `ship-migrate-quarto` handles the mechanical rewrites, and the [migration guide](/tutorials/migrating_quarto.md) covers the remaining steps.
