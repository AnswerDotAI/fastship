---
title: Documentation sites
description: Pure-Markdown Quarto site generation, live preview, GitHub Pages setup, and llms.txt refresh
order: 2
module: fastship.docs
---

`fastship` builds Quarto documentation websites (HTML, `.html.md`, and `llms.txt`) directly from `README.md`, `docs/*.md`, and `pkg/skill.py` without running Jupyter.

## Building and previewing sites

`ship_docs` stages `README.md` as `index.md`, copies and expands files under `docs/`, generates `llms.txt` when `pkg/skill.py` exists, and renders the site with Quarto. `ship_preview` runs `quarto preview` on the staged directory and re-stages automatically when `README.md`, `pyproject.toml`, `docs/`, or package `.py` files change. In `[tool.nbdev]` projects, both delegate to `nbdev-docs` and `nbdev-preview`.

```bash
ship-docs
ship-docs --out _site
ship-preview --port 4200
```

Embed API signatures and docments anywhere inside `docs/*.md` using `{{< doc ... >}}` shortcodes. Set `module:` in YAML frontmatter to refer to symbols without repeating the module prefix:

```markdown
---
title: My API
description: Core helpers
module: mypkg.core
---

{{< doc my_func >}}
{{< doc MyClass.method level=2 >}}
```

{{< doc ship_docs >}}

{{< doc ship_preview >}}

## GitHub Pages and `llms.txt`

`ship_pages` adds `.github/workflows/docs.yml`, removes legacy Jekyll config files, sets `[project.urls].Documentation`, enables GitHub Pages Actions builds, and updates the repository homepage. `ship_llms` refreshes repo-root `llms.txt` from `pkg/skill.py`.

{{< doc fastship.release.ship_pages >}}

{{< doc ship_llms >}}

{{< doc refresh_llms >}}

## Helpers

{{< doc docs_base_url >}}
