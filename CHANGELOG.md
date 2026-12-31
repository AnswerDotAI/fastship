# Release notes

<!-- do not remove -->

## 0.1.56

### New Features

- Migrate release issue listing to `op.pages()` and pass `ProjectPages` to site/llms helpers ([#108](https://github.com/AnswerDotAI/fastship/pull/108)), thanks to [@jph00](https://github.com/jph00)


## 0.1.55

### Breaking Changes

- Share project page discovery and preserve Quarto source filenames ([#107](https://github.com/AnswerDotAI/fastship/pull/107)), thanks to [@jph00](https://github.com/jph00)


## 0.1.54

### Bug Fixes

- Refresh cached stylesheets when bundled CSS changes ([#106](https://github.com/AnswerDotAI/fastship/pull/106)), thanks to [@jph00](https://github.com/jph00)


## 0.1.53

### New Features

- Switch journal theme to IBM Plex fonts and refine sidebar and listing styles ([#105](https://github.com/AnswerDotAI/fastship/issues/105))


## 0.1.52

### New Features

- Inline listing categories into meta byline, style category badges, and add header nav divider ([#104](https://github.com/AnswerDotAI/fastship/issues/104))


## 0.1.51

### New Features

- Add a Journal theme, standalone site publishing and Quarto bibliography import ([#103](https://github.com/AnswerDotAI/fastship/pull/103)), thanks to [@jph00](https://github.com/jph00)


## 0.1.50

### New Features

- Create the docs workflow in ship-pages and show both sides of long edits ([#102](https://github.com/AnswerDotAI/fastship/pull/102)), thanks to [@jph00](https://github.com/jph00)


## 0.1.49

### New Features

- Share site navigation with documentation catalogs and update npm versions by field ([#101](https://github.com/AnswerDotAI/fastship/pull/101)), thanks to [@jph00](https://github.com/jph00)


## 0.1.48

### New Features

- Share page discovery across site builds and llms.txt, and preserve local edits during ship-pr ([#100](https://github.com/AnswerDotAI/fastship/pull/100)), thanks to [@jph00](https://github.com/jph00)


## 0.1.47

### Bug Fixes

- Honor project settings in documentation, migration and release workflows ([#99](https://github.com/AnswerDotAI/fastship/pull/99)), thanks to [@jph00](https://github.com/jph00)


## 0.1.46

### Bug Fixes

- Respect Python source boundaries and distinguish page metadata from content ([#98](https://github.com/AnswerDotAI/fastship/pull/98)), thanks to [@jph00](https://github.com/jph00)


## 0.1.45

### Bug Fixes

- Exclude previously released changes from changelogs ([#97](https://github.com/AnswerDotAI/fastship/pull/97)), thanks to [@jph00](https://github.com/jph00)


## 0.1.44

### New Features

- Export notebook app JavaScript and CSS with source references ([#88](https://github.com/AnswerDotAI/fastship/pull/88)), thanks to [@jph00](https://github.com/jph00)


## 0.1.43

### Bug Fixes

- Fix notebook watching, source links and test cleanup ([#87](https://github.com/AnswerDotAI/fastship/pull/87)), thanks to [@jph00](https://github.com/jph00)


## 0.1.42

### Bug Fixes

- Preserve filtered documentation and check for conflicts before replacing files ([#86](https://github.com/AnswerDotAI/fastship/pull/86)), thanks to [@jph00](https://github.com/jph00)


## 0.1.41

### Bug Fixes

- Fix notebook symbol links for renamed and excluded pages ([#85](https://github.com/AnswerDotAI/fastship/pull/85)), thanks to [@jph00](https://github.com/jph00)


## 0.1.40

### Bug Fixes

- Fix extra line breaks in diffs when the final newline changes ([#84](https://github.com/AnswerDotAI/fastship/pull/84)), thanks to [@jph00](https://github.com/jph00)


## 0.1.39

### New Features

- Share page discovery and scope test and release commands ([#83](https://github.com/AnswerDotAI/fastship/pull/83)), thanks to [@jph00](https://github.com/jph00)


## 0.1.38

### New Features

- Share notebook frontmatter discovery with Fastcore ([#82](https://github.com/AnswerDotAI/fastship/pull/82)), thanks to [@jph00](https://github.com/jph00)


## 0.1.37

### Bug Fixes

- Fix macOS notebook workers and starter exports ([#81](https://github.com/AnswerDotAI/fastship/pull/81)), thanks to [@jph00](https://github.com/jph00)


## 0.1.36

### Bug Fixes

- Fix import rewriting after Unicode characters and earlier imports on the same line ([#80](https://github.com/AnswerDotAI/fastship/pull/80)), thanks to [@jph00](https://github.com/jph00)


## 0.1.35

### Bug Fixes

- Resolve string highlighters before dict check in _load_highlight ([#79](https://github.com/AnswerDotAI/fastship/pull/79)), thanks to [@jph00](https://github.com/jph00)


## 0.1.34

### New Features

- Remove use-ipython flags and close CaptureShell cleanly across tests and docs ([#78](https://github.com/AnswerDotAI/fastship/pull/78)), thanks to [@jph00](https://github.com/jph00)


## 0.1.33

### New Features

- Add ship-clean --static-version and use static versions for new Python projects ([#77](https://github.com/AnswerDotAI/fastship/pull/77)), thanks to [@jph00](https://github.com/jph00)


## 0.1.32

### New Features

- Enable social meta tags by default, default homepage description to site description, and print ship-pages hint in scaffold ([#75](https://github.com/AnswerDotAI/fastship/issues/75))
- Refactor core modules by extracting helpers and simplifying control flow ([#74](https://github.com/AnswerDotAI/fastship/issues/74))


## 0.1.31

### New Features

- Skip gitignored files in `_stage_artifacts` and extract Site.`sidebar_items` property ([#73](https://github.com/AnswerDotAI/fastship/issues/73))


## 0.1.30

### Bug Fixes

- Fix ModuleMaker.`make_all` dropping @app.patch routes from `__all__` ([#72](https://github.com/AnswerDotAI/fastship/pull/72)), thanks to [@jph00](https://github.com/jph00)


## 0.1.29

### New Features

- Restrict `_do_eval` import detection to top-level and if/try blocks ([#71](https://github.com/AnswerDotAI/fastship/issues/71))
- Add `merge_ranges`, `context_ranges`, and `is_export_call`; pass args/kwargs in instantiate ([#70](https://github.com/AnswerDotAI/fastship/issues/70))


## 0.1.28

### New Features

- Support `api_dir`, per-module dir/path placement, alphanumeric frontmatter order, and root CaptureShell for py modules ([#69](https://github.com/AnswerDotAI/fastship/issues/69))


## 0.1.27

### New Features

- Mark code output divs .unnumbered as well as .unlisted ([#68](https://github.com/AnswerDotAI/fastship/pull/68)), thanks to [@jph00](https://github.com/jph00)


## 0.1.26

### Bug Fixes

- Resolve the default branch instead of the active branch in `branch()` ([#67](https://github.com/AnswerDotAI/fastship/pull/67)), thanks to [@jph00](https://github.com/jph00)


## 0.1.25

### Bug Fixes

- Mark notebook outputs and panel tabsets as .unlisted ([#66](https://github.com/AnswerDotAI/fastship/pull/66)), thanks to [@jph00](https://github.com/jph00)


## 0.1.24

### Bug Fixes

- Restore MIME output stripping in ship-clean ([#65](https://github.com/AnswerDotAI/fastship/pull/65)), thanks to [@jph00](https://github.com/jph00)
- Normalize relative listing image paths and exclude unmerged PRs from changelogs ([#64](https://github.com/AnswerDotAI/fastship/pull/64)), thanks to [@jph00](https://github.com/jph00)


## 0.1.23

### Bug Fixes

- Skip gitignored files in source_files ([#63](https://github.com/AnswerDotAI/fastship/pull/63)), thanks to [@jph00](https://github.com/jph00)


## 0.1.22

### Bug Fixes

- Require mdhtml>=0.1.56 and fix homepage logo heights and heading typography ([#62](https://github.com/AnswerDotAI/fastship/pull/62)), thanks to [@jph00](https://github.com/jph00)


## 0.1.21

### Bug Fixes

- Only auto-run pytest on tests/ directories containing Python test files ([#61](https://github.com/AnswerDotAI/fastship/pull/61)), thanks to [@jph00](https://github.com/jph00)


## 0.1.19

### Bug Fixes

- Restrict ship-readme symbol links to local packages and remove octavo mentions ([#60](https://github.com/AnswerDotAI/fastship/pull/60)), thanks to [@jph00](https://github.com/jph00)


## 0.1.18

### New Features

- Unify nbdev, octavo, and fastship into a single project ([#59](https://github.com/AnswerDotAI/fastship/pull/59)), thanks to [@jph00](https://github.com/jph00)


## 0.1.17

### Breaking Changes

- Move docs, Pages setup, and literate tests to aai-octavo; fix tag-release [skip ci] ([#58](https://github.com/AnswerDotAI/fastship/pull/58)), thanks to [@jph00](https://github.com/jph00)


## 0.1.16

### New Features

- Add ship-test CLI, pytest11 plugin, and  extra for literate Python module testing ([#56](https://github.com/AnswerDotAI/fastship/issues/56))


## 0.1.15

### New Features

- Auto-generate API pages, linkify symbols via DocLookup, maintain `_modidx`.py, and wire nbdev entry points ([#55](https://github.com/AnswerDotAI/fastship/issues/55))


## 0.1.14

### New Features

- Add ship-preview, shortcode expansion, nbdev delegation, pyskills entry point, ship-pages runner option, and tomlkit/fastgit refactors ([#54](https://github.com/AnswerDotAI/fastship/issues/54))


## 0.1.13

### New Features

- Add ship-docs and ship-llms, extract config module, switch ship-pages to Actions workflow, and split optional extras ([#53](https://github.com/AnswerDotAI/fastship/issues/53))


## 0.1.12

### New Features

- Add ship-npm-init command to configure tag-triggered OIDC release workflows for Python+npm and npm-only projects ([#52](https://github.com/AnswerDotAI/fastship/issues/52))


## 0.1.11

### New Features

- Bump version uniformly for all Python projects then export nbdev notebooks; use nbdev `lib_path`; validate version-files before tag releases ([#51](https://github.com/AnswerDotAI/fastship/issues/51))


## 0.1.10

### New Features

- Subclass nbdev.release.Release for changelog generation, drop duplicated changelog code, expand root path ([#50](https://github.com/AnswerDotAI/fastship/issues/50))
- Split ship-rs-new scaffold into pure Rust root crate and py/ PyO3 workspace member; publish crate to crates.io in CI; add arm64 Linux wheels ([#49](https://github.com/AnswerDotAI/fastship/issues/49))


## 0.1.9

### New Features

- Bump last version part by default for 4+ part versions; only delegate to nbdev when version lives in `__init__`.py, not static project.version ([#48](https://github.com/AnswerDotAI/fastship/issues/48))


## 0.1.8

### New Features

- Build ship-rs-build wheels via PEP 517 backend with python -m build, replacing release flag with --profile option ([#47](https://github.com/AnswerDotAI/fastship/issues/47))


## 0.1.7

### New Features

- Refactor release internals into shared helpers, mark bump commits with , and symlink LICENSE and site assets into the package ([#46](https://github.com/AnswerDotAI/fastship/issues/46))


## 0.1.6

### New Features

- Add GitHub-only release mode for projects with a static version and no package; refuse uv workspace roots ([#44](https://github.com/AnswerDotAI/fastship/issues/44))

### Bugs Squashed

- `ship_release` no longer treats a workspace member as the root's package ([#45](https://github.com/AnswerDotAI/fastship/pull/45)), thanks to [@jph00](https://github.com/jph00)
- fix license ([#43](https://github.com/AnswerDotAI/fastship/issues/43))


## 0.1.5

### New Features

- Support Cargo workspace versions and version-files in Rust projects ([#41](https://github.com/AnswerDotAI/fastship/pull/41)), thanks to [@ncoop57](https://github.com/ncoop57)

### Bugs Squashed

- Preserve independent Cargo workspace package versions ([#42](https://github.com/AnswerDotAI/fastship/pull/42)), thanks to [@jph00](https://github.com/jph00)


## 0.1.4

### New Features

- `ship_pr` takes a path ([#39](https://github.com/AnswerDotAI/fastship/pull/39)), thanks to [@jph00](https://github.com/jph00)
- Generate separate local and distribution Rust profiles ([#38](https://github.com/AnswerDotAI/fastship/pull/38)), thanks to [@jph00](https://github.com/jph00)
- Generate efficient Rust build cache configuration ([#37](https://github.com/AnswerDotAI/fastship/pull/37)), thanks to [@jph00](https://github.com/jph00)

### Bugs Squashed

- Raise `CliError` instead of `SystemExit` from release steps ([#40](https://github.com/AnswerDotAI/fastship/pull/40)), thanks to [@jph00](https://github.com/jph00)


## 0.1.3

### New Features

- Add tag-driven releases for Python platform wheels ([#34](https://github.com/AnswerDotAI/fastship/pull/34)), thanks to [@jph00](https://github.com/jph00)
- Refactor Cargo version bumping into shared _cargo_bump helper; skip nbdev release flow for nbdev-docs-over-maturin projects ([#33](https://github.com/AnswerDotAI/fastship/issues/33))
- Add pure-Rust crate support: ship-crate-new and Cargo.toml tag releases ([#31](https://github.com/AnswerDotAI/fastship/pull/31)), thanks to [@jph00](https://github.com/jph00)
- verbose flag ([#30](https://github.com/AnswerDotAI/fastship/issues/30))

### Bugs Squashed

- ship_pr accepts a long single-line body ([#36](https://github.com/AnswerDotAI/fastship/pull/36)), thanks to [@jph00](https://github.com/jph00)
- Update CLI flags for fastcore.script hyphenation ([#35](https://github.com/AnswerDotAI/fastship/pull/35)), thanks to [@jph00](https://github.com/jph00)
- Correct first-release instructions in crate README template ([#32](https://github.com/AnswerDotAI/fastship/pull/32)), thanks to [@jph00](https://github.com/jph00)


## 0.1.2

### New Features

- ship-release dispatches npm and Rust/Zig tag-push flows flag-free, with dirty-tree guards, replacing ship-rs-release ([#29](https://github.com/AnswerDotAI/fastship/pull/29)), thanks to [@jph00](https://github.com/jph00)


## 0.1.1

### New Features

- Add Zig project scaffolding, GitHub Pages setup, wheel-only builds, git-derived authors, and unified release workflow across project types ([#28](https://github.com/AnswerDotAI/fastship/issues/28))
- Add expanduser() to `_prepare_new_root` for ~-relative path support ([#27](https://github.com/AnswerDotAI/fastship/issues/27))
- Remove silent error suppression in `ship_pr`: enable Git exceptions, require label success, support stdin body, and delete merged branch ([#26](https://github.com/AnswerDotAI/fastship/issues/26))
- Remove ship-rs-test command in favor of maturin develop && pytest -q ([#25](https://github.com/AnswerDotAI/fastship/issues/25))
- Add --`no_editor` and --yes flags to skip editor/confirmation in release workflow ([#24](https://github.com/AnswerDotAI/fastship/issues/24))
- ship-release now generates changelog itself; changelog insertion is idempotent via nbdev `update_changelog` ([#23](https://github.com/AnswerDotAI/fastship/issues/23))
- Add nbdev delegation to ship-bump, ship-pypi, ship-changelog, and ship-gh ([#22](https://github.com/AnswerDotAI/fastship/issues/22))


## 0.1.0

### New Features

- ghapi v2 compat ([#21](https://github.com/AnswerDotAI/fastship/issues/21))
- Consolidate Rust CLI wrappers into their base functions ([#20](https://github.com/AnswerDotAI/fastship/issues/20))
- Unify ship-rs-bump into ship-bump with automatic Cargo.toml detection ([#19](https://github.com/AnswerDotAI/fastship/issues/19))
- After bumping Cargo.toml version, refresh the local editable install via maturin develop ([#18](https://github.com/AnswerDotAI/fastship/issues/18))


## 0.0.15

### New Features

- Remove native Rust binary bundling and ship-rs-prep; simplify Rust workflow to maturin-only builds ([#17](https://github.com/AnswerDotAI/fastship/issues/17))


## 0.0.14

### New Features

- Split `ship_rs_`* functions into callable core + CLI wrappers; replace maturin develop with wheel build/install in `ship_rs_test` ([#16](https://github.com/AnswerDotAI/fastship/issues/16))


## 0.0.13

### New Features

- Split Rust CI into platform-specific jobs and refactor tests to use structured TOML assertions ([#15](https://github.com/AnswerDotAI/fastship/issues/15))
- Add explicit pyo3 feature mapping to dep:pyo3 in Cargo template ([#14](https://github.com/AnswerDotAI/fastship/issues/14))


## 0.0.12

### New Features

- Use project optional-dependencies extras for CI installs instead of separate pip install commands ([#13](https://github.com/AnswerDotAI/fastship/issues/13))


## 0.0.11

### New Features

- Add ship-rs-new and ship-rs-init commands for scaffolding and configuring maturin/PyO3 projects, using Cargo.toml as the version source ([#12](https://github.com/AnswerDotAI/fastship/issues/12))


## 0.0.10

### New Features

- Add PyO3/maturin support with ship-rs-* commands for Rust CLI bin bundling ([#11](https://github.com/AnswerDotAI/fastship/issues/11))
- Add package find config to project template and simplify fastship package discovery ([#10](https://github.com/AnswerDotAI/fastship/issues/10))


## 0.0.9

### New Features

- Add `CHANGELOG_MARKER` constant and validate its presence before inserting release notes ([#9](https://github.com/AnswerDotAI/fastship/issues/9))


## 0.0.8

### New Features

- Allow changelog review even with --no-changelog and skip commit when worktree is clean ([#8](https://github.com/AnswerDotAI/fastship/issues/8))


## 0.0.7

### New Features

- Replace underscore with hyphen ([#7](https://github.com/AnswerDotAI/fastship/issues/7))


## 0.0.6

### New Features

- Add ship_release for full release workflow ([#6](https://github.com/AnswerDotAI/fastship/pull/6)), thanks to [@jph00](https://github.com/jph00)


## 0.0.5

### New Features

- Add ship_changelog and improve Release API ([#5](https://github.com/AnswerDotAI/fastship/pull/5)), thanks to [@jph00](https://github.com/jph00)


## 0.0.4

### New Features

- project.urls in `ship_new` template with `gh_org` param ([#4](https://github.com/AnswerDotAI/fastship/pull/4)), thanks to [@jph00](https://github.com/jph00)


## 0.0.3

### New Features

- `ship_release_gh`: only include issue/PR titles in changelog ([#3](https://github.com/AnswerDotAI/fastship/pull/3)), thanks to [@jph00](https://github.com/jph00)


## 0.0.2

### New Features

- Add `ship_pr` command for quick PR workflow ([#1](https://github.com/AnswerDotAI/fastship/pull/1)), thanks to [@jph00](https://github.com/jph00)

### Bugs Squashed

- Fix body path check for multiline strings ([#2](https://github.com/AnswerDotAI/fastship/pull/2)), thanks to [@jph00](https://github.com/jph00)


## 0.0.1

- init commit
