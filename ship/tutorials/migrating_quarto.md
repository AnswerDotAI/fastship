---
title: Migrating from Quarto or nbdev
description: Convert an existing Quarto website or nbdev project to fastship
order: 8
---

`fastship` builds static websites directly in Python with `mdhtml` and Pagefind — no Quarto installation required.

If a `.md` or `.qmd` file names a local BibTeX file in its frontmatter, install `mdhtml[bibtex]` before migrating. For example, `bibliography: references.bib` reads `references.bib` beside the document. Fastship rewrites the citations and replaces the frontmatter field with an inline bibliography at the end of the document. It leaves the `.bib` file unchanged.

To convert bibliographies without migrating the site, run `ship-clean --bibtex`. Pass `--fname posts` to limit the conversion to a directory or `--fname posts/paper.md` for one file.

To migrate an existing Quarto site or Quarto-based `nbdev` repository in place (commit or back up your repository first):

```bash
ship-migrate-quarto
```

`ship-migrate-quarto`:

- Copies basic `_quarto.yml` and `[tool.nbdev]` site settings into `ship.toml` or `[tool.fastship]` (renaming `[project.entry-points.nbdev]` to `[project.entry-points.fastship]` while preserving custom providers).
- Renames static `.qmd` files to `.md`, rewrites `.qmd` and `.html.md` links to `.md`, converts `::: {.content-visible}` blocks to `{{#html}}`/`{{#md}}` conditionals, moves callout `title="..."` attributes to `## Title`, converts notebook raw YAML frontmatter cells to Markdown, and normalizes `subtitle`/`summary` to `description`.
- Converts `{mermaid}` fences to `mermaid` and wraps HTML embeds in `{=html}` fences. Review scripts and forms before publishing.
- Adds trailing slashes to extensionless aliases. For example, `/news` becomes `/news/` to keep the redirect at `news/index.html`. An explicit `/news.html` stays unchanged.
- Leaves navbars, sidebars, drafts, `freeze`, CSS, and directory renames (`nbs/` -> `ship/`, or explicit `ship-path`) for manual review.

After converting, run `ship-docs` and `ship-preview` to verify the built site. See the full [migration reference and AI checklist](../api/migrate.html) (or `doc(fastship.migrate)` in Python) for step-by-step verification checks.
