r"""Convert Quarto sources and settings for Fastship.

`ship-migrate-quarto` converts a Quarto site or nbdev project in place. Read the migration instructions below before running it.

Python callers use `migrate_quarto(path)` and receive the source-to-destination rename mapping. Pass `extra_moves` for additional files to rename.

## Migration guide

`ship-migrate-quarto` handles the mechanical Quarto and `nbdev` conversions in place (commit or back up first):

- Renames static `.qmd` files (without `{python}` fences) to `.md` and updates relative `.qmd` and `.html.md` links to `.md`.
- Converts `::: {.content-visible when-format=... / unless-format=...}` blocks to `{{#html}}` / `{{#md}}` / `{{^...}}` conditionals and callout `title="..."` attributes to leading `## Title` headings.
- Moves `subtitle` or legacy `summary` frontmatter keys to `description` and converts leading notebook `raw` YAML frontmatter cells to Markdown.
- Copies basic `_quarto.yml` / `nbdev.yml` settings (`title`, `description`, `site-url`, `favicon`, `open-graph`, `twitter-card`, `image`, `toc`, `toc-depth`, `output`, `math = "dollars"`) into `ship.toml` or `[tool.fastship]`.
- Migrates `[tool.nbdev]` and `[project.entry-points.nbdev]` in `pyproject.toml` to `fastship` (preserving custom providers and refusing to overwrite an existing `ship.toml`).

Review and update these manually after running `ship-migrate-quarto`:

- **Layout:** rename `nbs/` or `docs/` to `ship/` (the default source directory), or set explicit `ship-path` in `ship.toml` or `[tool.fastship]`.
- **Navigation and styling:** port custom Quarto navbars (`nav-links`, `tools`), explicit sidebars (`sidebar-links`), and site stylesheets (`css`, without Bootstrap).
- **Execution and publishing:** review `.qmd` files with `{python}` fences (Fastship executes `{python}` in `.qmd` at build time and has no Quarto `freeze`), convert disabled fences to plain `python`, and set `draft-mode = "unlinked"` or `exclude` globs where drafts or private files exist.
- **Quarto-only features:** replace unsupported shortcodes (such as `{{< include >}}`), inline `bibliography` entries (see `mdhtml` citations), merge any Quarto profiles or `_metadata.yml` into directory `index.md` frontmatter, and switch CI workflows to `AnswerDotAI/workflows/ship-docs@master` and `ship-ci@master`.
- **Verify:** run `ship-docs --strict` and `ship-preview`, compare rendered HTML and `.md` pages against the original site, then remove legacy `_quarto.yml` / `nbdev.yml` / `sidebar.yml` files.
"""
# - order: 15
# - title: migrate

import os, re, tomlkit, yaml
from fastcore.utils import *
from fastcore.script import call_parse
from fastcore.nbio import read_nb, write_nb
from fastcore.xtras import frontmatter
from mdhtml import rewrite
from .config import CFG_FILE, PYPROJ, is_uv_workspace, read_ship_cfg
from .pages import source_files
from .pydocs import py_fences
from .site import DEFAULT_OUT

__all__ = ['repl_qmd_links', 'repl_html_md_links', 'repl_content_visible', 'repl_callout_titles', 'repl_frontmatter_keys',
    'migrate_md_file', 'parse_quarto_config', 'read_quarto_config', 'quarto_config', 'convert_quarto_nb',
    'migrate_quarto_source', 'migrate_pyproject', 'migrate_quarto', 'ship_migrate_quarto']

"## Source conversion"

def _qmd_moves(path):
    "Static QMD documents (without `{python}` blocks) under `path`, mapped to Markdown filenames."
    path = Path(path)
    return {p:p.with_suffix('.md') for p in sorted(path.rglob('*.qmd'))
        if not any(o[0] in '._' for o in p.relative_to(path).parts) and not py_fences(p.read_text(encoding='utf-8'))}

def _qmd_repls(src, path, moves):
    "Old and new spellings of each moved document, as seen from `src`."
    def _rel(p, start): return os.path.relpath(p, start).replace(os.sep, '/')
    res = {}
    for old,new in moves.items():
        res[_rel(old, path)] = _rel(new, path)
        res[_rel(old, src.parent)] = _rel(new, src.parent)
    return sorted(res.items(), key=lambda o: len(o[0]), reverse=True)

def repl_qmd_links(txt, moves, src, root):
    """Rewrite relative and root-relative `.qmd` link targets in `txt` to `.md`.

    Calculates replacement paths from both `root` and `src.parent` (for example `guide.qmd` beside the file versus `../guide.qmd` from a subdirectory). Uses text replacement rather than link parsing, so matching text outside link destinations can also change.

    ```{python}
    root = Path('/docs')
    moves = {root/'guide.qmd': root/'guide.md'}
    assert repl_qmd_links('See [Guide](../guide.qmd)', moves, root/'sub/page.md', root) == 'See [Guide](../guide.md)'
    ```
    """
    for old,new in _qmd_repls(src, root, moves): txt = txt.replace(old, new)
    return txt

def repl_html_md_links(txt):
    """Rewrite Quarto `.html.md` Markdown-copy targets in `txt` to Fastship's `.md`.

    Quarto publishes `page.html.md` beside `page.html`, while Fastship publishes `page.md`. Hand-written indexes such as `llms.txt` often link these copies.

    ```{python}
    assert repl_html_md_links('[API](api.html.md)') == '[API](api.md)'
    ```
    """
    return re.sub(r'\.html\.md\b', '.md', txt)

def _norm_fmt(s): return 'md' if s.lower() in ('markdown', 'commonmark', 'gfm', 'md') else s.lower()

def _repl_cv(node):
    attrs = node.get('attrs') or {}
    if 'content-visible' not in attrs.get('classes', ()): return None
    pairs = dict(attrs.get('pairs', ()))
    if 'unless-format' in pairs: prefix, key = '^', _norm_fmt(pairs['unless-format'])
    else: prefix, key = '#', _norm_fmt(pairs.get('when-format', 'html'))
    lines = node['source'].splitlines()
    if len(lines) < 2: return None
    body = repl_content_visible('\n'.join(lines[1:-1]).strip())
    hdr = lines[0].split('{', 1)[1].rsplit('}', 1)[0]
    rem = re.sub(r'\.content-visible|\b(?:when|unless)-format=(?:"[^"]*"|\'[^\']*\'|\S+)', '', hdr).strip()
    if rem: body = f'::: {{{rem}}}\n{body}\n:::'
    end = '\n' if node['source'].endswith('\n') else ''
    return f'{{{{{prefix}{key}}}}}\n{body}\n{{{{/{key}}}}}{end}'

def repl_content_visible(s):
    r"""Convert Quarto `::: {.content-visible when-format=... / unless-format=...}` divs to `{{#html}}`, `{{#md}}`, `{{^html}}`, or `{{^md}}`.

    Keeps any remaining div attributes as an inner fenced div, preserves fenced code blocks, and handles nested divs.

    ```{python}
    out = repl_content_visible('::: {.content-visible when-format="html"}\nWeb note\n:::')
    assert out == '{{#html}}\nWeb note\n{{/html}}'
    ```
    """
    return rewrite(s, dict(div=_repl_cv))

def _callout_title(node):
    attrs = dict(node.get('attrs', {}).get('pairs', ()))
    if not (title := attrs.get('title')): return None
    lines = node['source'].splitlines(keepends=True)
    if len(lines) < 2: return None
    body = ''.join(lines[1:-1])
    if re.match(r'\s*#{1,6}\s', body): return None
    first = re.sub(r'\s*\btitle=(?:"[^"]*"|\'[^\']*\'|\S+)', '', lines[0])
    return f'{first}## {title}\n\n{body.lstrip(chr(10))}{lines[-1]}'

def repl_callout_titles(s):
    r"""Move Quarto callout `title="..."` attributes into a leading `## Title` heading inside the callout when no heading is present.

    ```{python}
    out = repl_callout_titles('::: {.callout-note title="Heads up"}\nCheck links.\n:::')
    assert out == '::: {.callout-note}\n## Heads up\n\nCheck links.\n:::'
    ```
    """
    return rewrite(s, dict(panel=_callout_title))

def _dump_fm(fm): return yaml.dump(fm, sort_keys=False, allow_unicode=True, width=10**9)

def repl_frontmatter_keys(s):
    r"""Move Quarto's `subtitle`, or a legacy `summary`, to `description` unless the page already has a `description`.

    Fastship reads Quarto's other frontmatter keys as they are (`toc-depth`, `page-layout`, `categories`) and displays `description` under the title where Quarto displays `subtitle`.

    ```{python}
    out = repl_frontmatter_keys('---\nsubtitle: A guide\n---\n\nBody\n')
    assert frontmatter(out)[0]['description'] == 'A guide'
    ```
    """
    fm,body = frontmatter(s)
    if not fm or 'description' in fm or not (old := first(k for k in ('subtitle','summary') if k in fm)): return s
    fm['description'] = fm.pop(old)
    return f'---\n{_dump_fm(fm)}---\n\n{body.lstrip(chr(10))}'

def _apply_procs(txt, procs):
    for p in procs: txt = p(txt)
    return txt

def migrate_md_file(path, procs):
    "Apply `procs` to a Markdown, QMD, or text file in place as UTF-8, writing only when changed."
    path = Path(path)
    txt = path.read_text(encoding='utf-8')
    new_txt = _apply_procs(txt, procs)
    if new_txt!=txt: path.write_text(new_txt, encoding='utf-8')

_WEBSITE_KEYS = ('title', 'site-url', 'favicon', 'description', 'open-graph', 'twitter-card', 'image')
_HTML_KEYS = ('toc', 'toc-depth')

def parse_quarto_config(text:str, path:str='_quarto.yml'):
    "Parse Quarto YAML `text` into a mapping; empty text gives empty settings and non-mappings raise `ValueError`."
    settings = yaml.safe_load(text)
    if settings is not None and not isinstance(settings, dict): raise ValueError(f'{path} must contain a YAML mapping')
    return settings or {}

def read_quarto_config(path):
    "Read a Quarto YAML mapping from `path`; missing or empty files give empty settings."
    path = Path(path)
    return parse_quarto_config(path.read_text(encoding='utf-8'), path) if path.exists() else {}

def quarto_config(qy, overrides=None):
    """Convert basic Quarto website and HTML keys (`title`, `description`, `site-url`, `favicon`, `open-graph`, `twitter-card`, `image`, `toc`, `toc-depth`, `output`) to Fastship settings and enable `math = "dollars"`.

    ```{python}
    cfg = quarto_config(dict(project={'output-dir': '../_site'}, website={'title': 'Demo', 'site-url': 'https://ex.org/'}))
    assert cfg == dict(math='dollars', title='Demo', output='../_site') | {'site-url': 'https://ex.org'}
    ```
    """
    ny = overrides or {}
    ws = {**(qy.get('website') or {}), **(ny.get('website') or {})}
    html = nested_idx(qy, 'format', 'html') or {}
    cfg = {'math': 'dollars'}
    cfg |= {k: ws[k] for k in _WEBSITE_KEYS if ws.get(k)} | {k: html[k] for k in _HTML_KEYS if k in html}
    if 'site-url' in cfg: cfg['site-url'] = cfg['site-url'].rstrip('/')
    if out := (nested_idx(ny, 'project', 'output-dir') or nested_idx(qy, 'project', 'output-dir')): cfg['output'] = out
    return cfg

"## Applying the migration"

def convert_quarto_nb(nb, procs, path='notebook.ipynb'):
    r"""Convert a leading `raw` YAML frontmatter cell to Markdown and apply `procs` to Markdown cells in place without touching code cells or saved outputs.

    ```{python}
    from fastcore.nbio import mk_cell, new_nb
    post = new_nb([mk_cell('---\ntitle: Post\nsubtitle: Sub\n---', 'raw'), mk_cell('1 + 1')])
    assert convert_quarto_nb(post, [repl_frontmatter_keys], 'post.ipynb')
    assert post.cells[0].cell_type == 'markdown' and frontmatter(post.cells[0].source)[0]['description'] == 'Sub'
    ```
    """
    c = first(nb.cells)
    changed = bool(c and c.cell_type=='raw' and c.source.startswith('---'))
    if changed:
        c.cell_type = 'markdown'
        print(f'{path}: converted raw frontmatter cell to Markdown')
    for c in nb.cells:
        if c.cell_type != 'markdown' or not c.get('source'): continue
        new = _apply_procs(c.source, procs)
        if new != c.source: c.source, changed = new, True
    return changed

def migrate_quarto_source(path, procs):
    "Convert one Markdown/QMD document or notebook in place using `procs`, leaving notebook code cells and outputs untouched."
    path = Path(path)
    if path.suffix == '.ipynb':
        nb = read_nb(path)
        if convert_quarto_nb(nb, procs, path): write_nb(nb, path)
    else: migrate_md_file(path, procs)

def _find_proj(p:Path) -> Path|None:
    if (p/PYPROJ).is_file(): return p
    pp = p.parent/PYPROJ
    if pp.is_file() and not (p/'.git').exists() and not is_uv_workspace(pp.read_toml()): return p.parent
    return None

_NBDEV_KEY_RENAMES = dict(nbs_path='ship-path', doc_path='output', package='lib-path')
_NBDEV_KEY_DROPS = {'custom_sidebar', 'put_version_in_init', 'conda_requirements', 'conda_user', 'requirements'}

def migrate_pyproject(
    proj_root:Path, # Project directory containing `pyproject.toml`
    extra_cfg:dict=None, # Additional `[tool.fastship]` settings to merge in
) -> bool:
    """Migrate `[project.entry-points.nbdev]` to `fastship` (preserving custom providers) and `[tool.nbdev]` to `[tool.fastship]` in `pyproject.toml`.

    Renames legacy nbdev keys (`nbs_path`, `doc_path`, `package`), drops obsolete keys, and raises `FileExistsError` if `ship.toml` already exists alongside settings to migrate.
    """
    proj_root = Path(proj_root)
    pyproj = proj_root/PYPROJ
    if not pyproj.is_file(): return False
    doc = tomlkit.parse(pyproj.read_text(encoding='utf-8'))
    tool = doc.get('tool')
    has_nb = isinstance(tool, dict) and 'nbdev' in tool
    has_settings = bool(has_nb or extra_cfg)
    if has_settings and (proj_root/CFG_FILE).is_file():
        raise FileExistsError(f"Cannot migrate {pyproj} settings while {proj_root/CFG_FILE} already exists")
    changed = False
    eps = nested_idx(doc, 'project', 'entry-points')
    if isinstance(eps, dict) and 'nbdev' in eps:
        old_ep = dict(eps.pop('nbdev'))
        fs_ep = eps.setdefault('fastship', tomlkit.table())
        for k, v in old_ep.items():
            if k not in fs_ep: fs_ep[k] = v
        changed = True
    if has_settings:
        cleaned = {}
        if has_nb:
            for k, v in dict(tool.pop('nbdev')).items():
                nk = k.replace('-', '_')
                if nk in _NBDEV_KEY_DROPS: continue
                cleaned[_NBDEV_KEY_RENAMES.get(nk, k.replace('_', '-'))] = v
        if extra_cfg: cleaned |= extra_cfg
        if cleaned or has_nb:
            fs_tbl = doc.setdefault('tool', tomlkit.table()).setdefault('fastship', tomlkit.table())
            for k, v in cleaned.items():
                if k not in fs_tbl: fs_tbl[k] = v
        changed = True
    if changed: pyproj.write_text(tomlkit.dumps(doc), encoding='utf-8')
    return changed

def _convert_sources(path, extra_moves):
    "Convert and rename the documents under `path`, returning the rename mapping."
    moves = _qmd_moves(path) | extra_moves
    for new in moves.values():
        if new.exists(): raise FileExistsError(f'Cannot rename to existing file: {new}')
    srcs = source_files(path).map(lambda o: path/o).filter(lambda p: p.suffix in ('.ipynb','.qmd','.md','.txt'))
    for src in srcs:
        procs = [partial(repl_qmd_links, moves=moves, src=src, root=path), repl_html_md_links]
        if src.suffix=='.txt': migrate_md_file(src, procs)
        else: migrate_quarto_source(src, procs+[repl_content_visible, repl_callout_titles, repl_frontmatter_keys])
    for old,new in moves.items(): old.rename(new)
    return moves

def _nbdev_quarto_cfg(nbs_path:Path, proj_root:Path) -> dict:
    qy, ny = read_quarto_config(nbs_path/'_quarto.yml'), read_quarto_config(nbs_path/'nbdev.yml')
    cfg = quarto_config(qy, overrides=ny)
    if out := cfg.get('output'):
        out_p = (proj_root/Path(out).expanduser()).resolve()
        if out_p == (proj_root/DEFAULT_OUT).resolve(): cfg.pop('output')
        else: cfg['output'] = os.path.relpath(out_p, proj_root.resolve()).replace(os.sep, '/')
    return cfg

def migrate_quarto(
    path, # Source directory or project root
    extra_moves=None, # Additional source-to-destination `Path` pairs
):
    """Convert Quarto or nbdev sources and basic settings in place, returning the source rename mapping.

    For a standalone Quarto site, writes `ship.toml` unless Fastship settings already exist. For an nbdev project, merges `_quarto.yml` and `nbdev.yml` settings into `[tool.fastship]` in `pyproject.toml`. Entries in `extra_moves` map filesystem `Path` pairs that join document renames for collision checks, link updates, and renaming without reading or converting non-document files.
    """
    p = Path(path).expanduser().absolute()
    if not p.is_dir(): raise NotADirectoryError(p)
    proj, root = _find_proj(p), p
    if proj == p and not any((p/f).is_file() for f in ('_quarto.yml', 'nbdev.yml')):
        for cand in ('ship', 'nbs', 'docs', 'docsrc'):
            if any((p/cand/f).is_file() for f in ('_quarto.yml', 'nbdev.yml')):
                root = p/cand
                break
    py_data = (proj/PYPROJ).read_toml() if proj else {}
    qy, ny = root/'_quarto.yml', root/'nbdev.yml'
    has_nb = proj and (ny.is_file() or nested_idx(py_data, 'tool', 'nbdev') is not None)
    source_cfg = read_ship_cfg(root)[1]
    project_cfg = read_ship_cfg(proj, py_data)[1] if proj and proj != root else source_cfg
    cfg = None
    if has_nb:
        for f in (source_cfg, project_cfg):
            if f and f.name == CFG_FILE: raise FileExistsError(f"Cannot migrate {proj/PYPROJ} settings while {f} already exists")
        if not (qy.is_file() or ny.is_file()): raise FileNotFoundError(qy)
        cfg = _nbdev_quarto_cfg(root, proj)
        if not qy.is_file():
            migrate_pyproject(proj, cfg)
            return {}
    elif not (source_cfg or project_cfg):
        if not qy.is_file(): raise FileNotFoundError(qy)
        cfg = quarto_config(read_quarto_config(qy))

    scripts = source_files(root).map(lambda o: root/o).filter(lambda x: x.name.endswith('.qmd.py'))
    script_moves = {s: s.with_name(s.name.removesuffix('.qmd.py') + '.md.py') for s in scripts}
    moves = _convert_sources(root, script_moves | (extra_moves or {}))
    if has_nb: migrate_pyproject(proj, cfg)
    elif cfg: (root/CFG_FILE).write_text(tomlkit.dumps(cfg), encoding='utf-8')
    return moves

"## Command line"

@call_parse(pos=['path'])
def ship_migrate_quarto(
    path:str='.', # Source directory or project root containing `_quarto.yml` or `nbdev.yml`
):
    """Convert a Quarto or Quarto-nbdev project to Fastship in place; commit or back up first.

    Defaults to the current directory. Navbars, sidebars, drafts, `freeze`, CSS, bibliographies, profiles, and render scripts are left for manual review.
    """
    for old, new in migrate_quarto(path).items(): print(f'{old} -> {new}')
