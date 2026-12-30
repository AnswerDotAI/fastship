r"""Convert Quarto sources and settings for Fastship.

`ship-migrate-quarto` converts a Quarto site or nbdev project in place. Read the migration instructions below before running it.

Python callers use `migrate_quarto(path)` and receive the source-to-destination rename mapping. Pass `extra_moves` for additional files to rename.

## Migration guide

`ship-migrate-quarto` handles the mechanical Quarto and `nbdev` conversions in place (commit or back up first):

- Renames static `.qmd` files (without `{python}` fences) to `.md` and updates relative `.qmd` and `.html.md` links to `.md`.
- Converts `{mermaid}` fences to `mermaid`, wraps HTML embeds in `{=html}` fences, and adds trailing slashes to directory aliases. Review embedded scripts before publishing.
- Converts `::: {.content-visible when-format=... / unless-format=...}` blocks to `{{#html}}` / `{{#md}}` / `{{^...}}` conditionals and callout `title="..."` attributes to leading `## Title` headings.
- Moves `subtitle` or legacy `summary` frontmatter keys to `description` and converts leading notebook `raw` YAML frontmatter cells to Markdown.
- Converts citations and a single local `bibliography: references.bib` in `.md` and `.qmd` files to mdhtml's inline format. Install `mdhtml[bibtex]` first. To convert bibliographies alone, run `ship-clean --bibtex`.
- Copies basic `_quarto.yml` / `nbdev.yml` settings (`title`, `description`, `site-url`, `favicon`, `open-graph`, `twitter-card`, `image`, `toc`, `toc-depth`, `output`, `math = "dollars"`) into `ship.toml` or `[tool.fastship]`.
- Migrates `[tool.nbdev]` and `[project.entry-points.nbdev]` in `pyproject.toml` to `fastship` (preserving custom providers and refusing to overwrite an existing `ship.toml`).

Review and update these manually after running `ship-migrate-quarto`:

- **Layout:** rename `nbs/` or `docs/` to `ship/` (the default source directory), or set explicit `ship-path` in `ship.toml` or `[tool.fastship]`.
- **Navigation and styling:** port custom Quarto navbars (`nav-links`, `tools`), explicit sidebars (`sidebar-links`), and site stylesheets (`css`, without Bootstrap).
- **Execution and publishing:** review `.qmd` files with `{python}` fences (Fastship executes `{python}` in `.qmd` at build time and has no Quarto `freeze`), convert disabled fences to plain `python`, and set `draft-mode = "unlinked"` or `exclude` globs where drafts or private files exist.
- **Quarto-only features:** replace unsupported shortcodes (such as `{{< include >}}`), merge any Quarto profiles or `_metadata.yml` into directory `index.md` frontmatter, and switch CI workflows to `AnswerDotAI/workflows/ship-docs@master` and `ship-ci@master`.
- **Verify:** run `ship-docs --strict` and `ship-preview`, compare rendered HTML and `.md` pages against the original site, then remove legacy `_quarto.yml` / `nbdev.yml` / `sidebar.yml` files.
"""
# - order: 15
# - title: migrate

import os, re, textwrap, tomlkit, yaml
from fastcore.utils import *
from fastcore.script import call_parse
from fastcore.nbio import read_nb, write_nb
from fastcore.xtras import frontmatter
from mdhtml import blocks, rewrite
from .config import CFG_FILE, PYPROJ, edit_toml, is_uv_workspace, read_ship_cfg
from .pages import source_files
from .pydocs import py_fences
from .site import DEFAULT_OUT

__all__ = ['repl_qmd_links', 'repl_html_md_links', 'repl_content_visible', 'repl_callout_titles', 'repl_frontmatter_keys',
    'migrate_md_file', 'migrate_bibtex', 'parse_quarto_config', 'read_quarto_config', 'quarto_config', 'convert_quarto_nb',
    'migrate_quarto_source', 'migrate_pyproject', 'migrate_quarto', 'ship_migrate_quarto']

"## Source conversion"

def _qmd_replacer(src, path, moves):
    "Build the link rewriter once for all Markdown cells in `src`."
    def _rel(p, start): return os.path.relpath(p, start).replace(os.sep, '/')
    res = {}
    for old,new in moves.items():
        res[_rel(old, path)] = _rel(new, path)
        res[_rel(old, src.parent)] = _rel(new, src.parent)
    changes = sorted(res.items(), key=lambda o: len(o[0]), reverse=True)
    def replace(txt):
        for old,new in changes: txt = txt.replace(old, new)
        return txt
    return replace

def repl_qmd_links(txt, moves, src, root):
    """Rewrite relative and root-relative `.qmd` link targets in `txt` to `.md`.

    Calculates replacement paths from both `root` and `src.parent` (for example `guide.qmd` beside the file versus `../guide.qmd` from a subdirectory). Uses text replacement rather than link parsing, so matching text outside link destinations can also change.

    ```{python}
    root = Path('/docs')
    moves = {root/'guide.qmd': root/'guide.md'}
    assert repl_qmd_links('See [Guide](../guide.qmd)', moves, root/'sub/page.md', root) == 'See [Guide](../guide.md)'
    ```
    """
    return _qmd_replacer(src, root, moves)(txt)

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

_embed = re.compile(r'<(?:iframe|script|style|video|audio|form)\b', re.I)

def _migrate_blocks(s, links):
    "Rewrite links outside literal blocks, normalize Mermaid fences and keep each HTML embed together."
    lines = s.splitlines(keepends=True)
    out, html, pos = [], [], 0
    for node in blocks(s, nested=True):
        i,j = node['start'],node['end']
        if node['type'] in ('code_block', 'raw_block'):
            out.append(_apply_procs(''.join(lines[pos:i]), links))
            if node.get('info')=='{mermaid}': lines[i] = lines[i].replace('{mermaid}', 'mermaid', 1)
            out.extend(lines[i:j])
            pos = j
        elif node['type'] in ('paragraph', 'html_block'):
            # A wrapper, the HTML it contains and the trailing script can parse as separate blocks.
            while i<j and not lines[i].lstrip().startswith('<'): i += 1
            if i==j or not lines[j-1].rstrip().endswith('>'): continue
            if html and not ''.join(lines[html[-1][1]:i]).strip(): html[-1][1] = j
            else: html.append([i,j])
    out.append(_apply_procs(''.join(lines[pos:]), links))
    lines = ''.join(out).splitlines(keepends=True)
    for i,j in reversed(html):
        src = ''.join(lines[i:j])
        if not _embed.search(src): continue
        pad = re.match(r'[ \t]*', src)[0]
        lines[i:j] = [textwrap.indent(fenced(textwrap.dedent(src), '{=html}'), pad) + ('\n' if src.endswith('\n') else '')]
    return ''.join(lines)

def _dump_fm(fm, body):
    body = body.lstrip('\n')
    if not fm: return body
    return f'---\n{yaml.dump(fm, sort_keys=False, allow_unicode=True, width=10**9)}---\n\n{body}'

def repl_frontmatter_keys(s):
    r"""Move Quarto's `subtitle`, or a legacy `summary`, to `description` if absent, and add a trailing slash to extensionless directory aliases.

    Fastship reads Quarto's other frontmatter keys as they are (`toc-depth`, `page-layout`, `categories`) and displays `description` under the title where Quarto displays `subtitle`.

    ```{python}
    out = repl_frontmatter_keys('---\nsubtitle: A guide\n---\n\nBody\n')
    assert frontmatter(out)[0]['description'] == 'A guide'
    ```
    """
    fm,body = frontmatter(s)
    new = fm.copy()
    if 'description' not in fm and (old := first(k for k in ('subtitle','summary') if k in fm)): new['description'] = new.pop(old)
    if aliases := fm.get('aliases'):
        new['aliases'] = [a if a.endswith('/') or Path(a).suffix else a+'/' for a in listify(aliases)]
    return _dump_fm(new, body) if new!=fm else s

def _apply_procs(txt, procs):
    for p in procs: txt = p(txt)
    return txt

def migrate_md_file(path, procs):
    "Apply `procs` to a Markdown, QMD, or text file in place as UTF-8, writing only when changed."
    path = Path(path)
    txt = path.read_text(encoding='utf-8')
    new_txt = _apply_procs(txt, procs)
    if new_txt!=txt: path.write_text(new_txt, encoding='utf-8')

def _inline_bibtex(src, s):
    fm,body = frontmatter(s)
    bib = fm.pop('bibliography', None)
    if not isinstance(bib, str) or not bib.endswith('.bib') or '://' in bib: return s
    from mdhtml.bibtex import bibtex2md
    return _dump_fm(fm, bibtex2md(body, src.parent/bib))

def migrate_bibtex(path, procs=()):
    "Apply `procs` then inline local BibTeX references in a Markdown or QMD file, or all such files under a directory."
    path = Path(path)
    sources = (path/o for o in source_files(path)) if path.is_dir() else [path]
    for src in sources:
        if src.suffix in ('.md','.qmd'): migrate_md_file(src, [*procs, partial(_inline_bibtex, src)])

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
    else: migrate_bibtex(path, procs)

def _find_proj(p:Path):
    root = p if (p/PYPROJ).is_file() else p.parent
    if not (root/PYPROJ).is_file() or (root!=p and (p/'.git').exists()): return
    doc = tomlkit.parse((root/PYPROJ).read_text(encoding='utf-8'))
    if root==p or not is_uv_workspace(doc): return root,doc

_NBDEV_KEY_RENAMES = dict(nbs_path='ship-path', doc_path='output', package='lib-path')
_NBDEV_KEY_DROPS = {'custom_sidebar', 'put_version_in_init', 'conda_requirements', 'conda_user', 'requirements'}

def _nbdev_settings(settings):
    cleaned = {}
    for k,v in settings.items():
        key = k.replace('-', '_')
        if key not in _NBDEV_KEY_DROPS: cleaned[_NBDEV_KEY_RENAMES.get(key, k.replace('_', '-'))] = v
    return cleaned

def migrate_pyproject(
    proj_root:Path, # Project directory containing `pyproject.toml`
    extra_cfg:dict=None, # Additional `[tool.fastship]` settings to merge in
) -> bool:
    """Migrate `[project.entry-points.nbdev]` to `fastship` (preserving custom providers) and `[tool.nbdev]` to `[tool.fastship]` in `pyproject.toml`.

    Renames legacy nbdev keys (`nbs_path`, `doc_path`, `package`), drops obsolete keys, and raises `FileExistsError` if `ship.toml` already exists alongside settings to migrate.
    """
    pyproj = Path(proj_root)/PYPROJ
    if not pyproj.is_file(): return False
    with edit_toml(pyproj) as doc: return _migrate_project(doc, pyproj.parent, extra_cfg)

def _migrate_project(doc, proj, extra_cfg, source=None):
    tool = doc.get('tool')
    has_nb = isinstance(tool, dict) and 'nbdev' in tool
    eps = nested_idx(doc, 'project', 'entry-points')
    has_ep = isinstance(eps, dict) and 'nbdev' in eps
    if not (has_ep or has_nb or extra_cfg): return False
    if has_nb or extra_cfg:
        for folder in {proj,source}:
            if folder and (folder/CFG_FILE).is_file(): raise FileExistsError(f"Cannot migrate {proj/PYPROJ} settings while {folder/CFG_FILE} already exists")
    if has_ep:
        old_ep = dict(eps.pop('nbdev'))
        fs_ep = eps.setdefault('fastship', tomlkit.table())
        for k,v in old_ep.items(): fs_ep.setdefault(k, v)
    if has_nb or extra_cfg:
        cleaned = _nbdev_settings(tool.pop('nbdev')) if has_nb else {}
        fs_tbl = doc.setdefault('tool', tomlkit.table()).setdefault('fastship', tomlkit.table())
        for k,v in (cleaned | (extra_cfg or {})).items(): fs_tbl.setdefault(k, v)
    return True

def _convert_sources(path, extra_moves):
    "Convert and rename the documents under `path`, returning the rename mapping."
    sources = [path/o for o in source_files(path)]
    moves = {s:s.with_suffix('.md') for s in sources if s.suffix=='.qmd' and not py_fences(s.read_text(encoding='utf-8'), nested=True)}
    moves.update({s:s.with_name(s.name.removesuffix('.qmd.py') + '.md.py') for s in sources if s.name.endswith('.qmd.py')})
    moves.update(extra_moves or {})
    destinations = set()
    for new in map(Path.resolve, moves.values()):
        if new in destinations or new.exists(): raise FileExistsError(f'Cannot rename to occupied destination: {new}')
        destinations.add(new)
    for src in sources:
        if src.suffix not in ('.ipynb','.qmd','.md','.txt'): continue
        procs = [_qmd_replacer(src, path, moves), repl_html_md_links]
        if src.suffix=='.txt': migrate_md_file(src, procs)
        else: migrate_quarto_source(src, [partial(_migrate_blocks, links=procs), repl_content_visible, repl_callout_titles, repl_frontmatter_keys])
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

def _quarto_root(path, proj):
    if path == proj:
        for subdir in ('.', 'ship', 'nbs', 'docs', 'docsrc'):
            root = path/subdir
            if (root/'_quarto.yml').is_file() or (root/'nbdev.yml').is_file(): return root
    return path

def migrate_quarto(
    path, # Source directory or project root
    extra_moves=None, # Additional source-to-destination `Path` pairs
):
    """Convert Quarto or nbdev sources and basic settings in place, returning the source rename mapping.

    For a standalone Quarto site, writes `ship.toml` unless Fastship settings already exist. For an nbdev project, merges `_quarto.yml` and `nbdev.yml` settings into `[tool.fastship]` in `pyproject.toml`. Entries in `extra_moves` map filesystem `Path` pairs that join document renames for collision checks, link updates, and renaming without reading or converting non-document files.
    """
    p = Path(path).expanduser().absolute()
    if not p.is_dir(): raise NotADirectoryError(p)
    proj, py_data = _find_proj(p) or (None, {})
    root = _quarto_root(p, proj)
    qy, ny = root/'_quarto.yml', root/'nbdev.yml'
    has_nb = proj and (ny.is_file() or nested_idx(py_data, 'tool', 'nbdev') is not None)
    source_cfg = read_ship_cfg(root, py_data if root==proj else None)[1]
    project_cfg = read_ship_cfg(proj, py_data)[1] if proj and proj != root else source_cfg
    target = None
    if has_nb:
        if not (qy.is_file() or ny.is_file()): raise FileNotFoundError(qy)
        if _migrate_project(py_data, proj, _nbdev_quarto_cfg(root, proj), root):
            target, cfg = proj/PYPROJ, py_data
    elif not (source_cfg or project_cfg):
        if not qy.is_file(): raise FileNotFoundError(qy)
        if cfg := quarto_config(read_quarto_config(qy)): target = root/CFG_FILE

    if target: text = tomlkit.dumps(cfg)
    moves = {} if has_nb and not qy.is_file() else _convert_sources(root, extra_moves)
    if target: write_if_changed(target, text)
    return moves

"## Command line"

@call_parse(pos=['path'])
def ship_migrate_quarto(
    path:str='.', # Source directory or project root containing `_quarto.yml` or `nbdev.yml`
):
    """Convert a Quarto or Quarto-nbdev project to Fastship in place; commit or back up first.

    Defaults to the current directory. Navbars, sidebars, drafts, `freeze`, CSS, profiles, and render scripts are left for manual review.
    """
    for old, new in migrate_quarto(path).items(): print(f'{old} -> {new}')
