r"""Generate `llms.txt` for standalone sites and package documentation.

`ship-docs` writes `_docs/llms.txt` and links to it from the homepage. To supply your own, put `llms.txt` in the site source directory. Run `ship-llms` to print the index or write it with `--out`.

Standalone sites list public pages even when the sidebar is off. For a blog, the homepage listing selects the posts. Each post links to its Markdown copy and includes the same excerpt as the listing card. Posts appear newest first.

Package documentation uses `pkg/skill.py` and the sidebar order (`sidebar-links` or discovered page order), with optional `llms-exclude` and `llms-extra` overrides in `ship.toml` or `[tool.fastship]`. Fastship writes companion `llms-*.txt` files without importing the target package. `ship-export` saves the same order in `pkg/_modidx.py` for installed `doc()`.

```bash
ship-llms
ship-llms --out _docs/llms.txt --base-url https://example.com/docs/
```
"""
# - order: 8
# - title: Generating llms.txt

from pathlib import Path

from fastcore.utils import *
from fastcore.docments import split_first_para
from fastcore.nbio import md_frontmatter, read_nb
from fastcore.pyparse import parse_py_file
from fastcore.script import call_parse
from pyskills.core import _first_para, _mod_docstr, norm_docs, render_docs

from .config import _index_mdoc, _parse_order, docs_base_url, get_config, page_nm
from .pydocs import py_frontmatter

__all__ = ['doc_meta', 'docs_tree', 'parse_skill', 'pkg_llms', 'project_llms', 'llms_cli']

"""## Resolving project doc trees

Extract `(title, description, order, has_body)` from `.ipynb`, `.qmd`, `.md`, and `.py` files and derive the LLM catalog from the single site reading order.
"""


def _stem_title(p: Path) -> str:
    nm = p.parent.name if p.stem == 'index' else page_nm(p)
    return nm.replace('_', ' ').replace('-', ' ').title()


def _meta_tuple(meta: dict, title_default: str, has_body: bool) -> tuple[str, str, float | tuple, bool]:
    o = _parse_order(meta.get('order'))
    return str(meta.get('title') or title_default), str(meta.get('description') or ''), float('inf') if o is None else o, has_body


def _md_meta(text: str, title_default: str) -> tuple[str, str, float, bool]:
    meta, body = frontmatter(text)
    if 'title' not in meta: meta = md_frontmatter(body) | meta
    return _meta_tuple(meta, title_default, bool(body.strip()) or 'listing' in meta)


def doc_meta(
    path: str | Path, # Path to `.ipynb`, `.qmd`, `.md`, or `.py`
) -> tuple[str, str, float | tuple, bool]: # `(title, desc, order, has_body)`
    "Extract `(title, desc, order, has_body)` from frontmatter, notebook headers, or Python docstrings."
    p = Path(path)
    if p.suffix == '.py':
        m = parse_py_file(p, safe=True)
        meta = py_frontmatter(m)
        if 'description' not in meta and m and m.doc: meta['description'] = _first_para(m.doc)
        return _meta_tuple(meta, p.stem, bool(m))
    if p.suffix == '.ipynb':
        from .pages import _nb_meta
        meta, has_body = _nb_meta(read_nb(p))
        return _meta_tuple(meta, _stem_title(p), has_body or 'listing' in meta)
    return _md_meta(p.read_text(encoding='utf-8'), _stem_title(p))


def _href_md(href: str) -> str:
    if href.startswith(('http://', 'https://')): return href
    p = Path(href.lstrip('/'))
    return p.with_suffix('.md').as_posix() if p.suffix == '.html' else p.as_posix()


def _nav_excluded(item: dict, excl: set[str]) -> bool:
    if not excl: return False
    txt = str(item.get('text') or '').strip().lower()
    if txt in excl: return True
    if href := item.get('href'):
        p = Path(str(href).lstrip('/'))
        if {p.as_posix().lower(), _href_md(str(href)).lower(), p.stem.lower(), *(pt.lower() for pt in p.parts)} & excl: return True
    return False


def _nav_to_tree(items: list[dict], url2mod: dict, excl: set[str], url_fn) -> tuple[list, dict]:
    def entry(text, href, desc):
        if not href or href.lstrip('/') == 'index.html': return
        if href.startswith(('http://', 'https://')): return text, href, desc
        url = url_fn(href)
        return url2mod.get(url, (text, url, desc))

    top, subs = [], {}
    for it in items:
        if _nav_excluded(it, excl): continue
        text, desc = str(it.get('text') or ''), str(it.get('desc') or '')
        children = it.get('children')
        link = entry(text, it.get('href'), '' if children else desc)
        if not children:
            if link is not None: top.append(link)
            continue
        pages, nested = _nav_to_tree(children, url2mod, excl, url_fn)
        if link is not None and link not in pages: pages.insert(0, link)
        if desc or nested:
            section = {'desc': desc} if desc else {}
            if pages: section['items'] = pages
            subs[text] = section | nested
        elif pages: subs[text] = pages
    return top, subs


def page_catalog(site, mod_urls, pkg_path=None, url_fn=_href_md):
    "Project the visible sidebar onto the published catalog. An explicit empty selection suppresses module discovery."
    ship = site.settings
    excl = {str(x).strip('/').lower() for x in L(ship.get('llms_exclude'))}
    top, subs = _nav_to_tree(site.sidebar_items, {u:m for m,u in mod_urls.items()}, excl, url_fn)
    docs = ({'Docs': top} if top else {}) | subs
    tree = norm_docs(docs, pkg_path, mod_urls={}, extra=ship.get('llms_extra'), exclude=excl)
    if tree or excl or ship.get('sidebar_links') is not None or ship.get('draft_mode'): return tree


def docs_tree(
    root: str | Path, # Project or site root directory
    docs_dir: str | Path = None, # Content directory (`ship/`, `nbs/`, `docs/`, or `.`)
    *,
    discovered: tuple = None, # (pages, module URLs) from SiteSource.discover instead of scanning docs_dir
    url_fn: callable = None, # Maps HTML dest path to published Markdown URL (defaults to `.md`)
    sidebar_links: list = None, # Optional explicit reading order overriding site config
    llms_exclude: list | set = None, # Optional section/path names excluded from `llms.txt`
    llms_extra: dict = None, # Optional `{section: [mod | [title, href[, desc]], ...]}` entries appended to `llms.txt`
    settings: dict = None, # Optional site settings dict for the sidebar
) -> dict:
    "Resolve project docs into `{section: items | {desc?, items?, Sub: ...}}` from the single site reading order."
    from .site import Site, SiteSource
    src = SiteSource(root) if discovered is None or settings is None else None
    ship = src.ship if settings is None else settings
    if discovered is None: discovered = src.discover(docs_dir, settings)
    if sidebar_links is not None: ship = ship | {'sidebar_links': sidebar_links}
    if llms_extra is not None: ship = ship | {'llms_extra': llms_extra}
    if llms_exclude is not None: ship = ship | {'llms_exclude': llms_exclude}
    pages, mod_urls = discovered
    return page_catalog(Site(pages, **ship), mod_urls, url_fn=url_fn or _href_md) or {}


"""## Building `llms.txt`

Parse `skill.py` via AST, render `llms.txt` and `llms-*.txt` companion files into `_docs/`, and persist `docs` into `pkg/_modidx.py`.
"""


def parse_skill(
    path: str | Path, # Path to a `skill.py` file
) -> AttrDict: # `AttrDict(summary, body, docs, base_url)`
    "Parse `skill.py`'s docstring and literal `__docs__` / `__base_url__` via AST without importing it."
    return _skill(parse_py_file(path))


def _skill(m):
    p1, rest = split_first_para(m.doc or '')
    return AttrDict(summary=p1.strip(), body=rest.strip(),
        docs=m.literals.get('__docs__'), base_url=m.literals.get('__base_url__', ''))


def _mod_doc(mod_nm: str, pkg_dir: Path, pkg_name: str) -> str:
    if mod_nm.startswith(pkg_name + '.'):
        base = pkg_dir.joinpath(*mod_nm[len(pkg_name)+1:].split('.'))
        for p in (base.with_suffix('.py'), base/'__init__.py'):
            if p.exists(): return m.doc if (m := parse_py_file(p, safe=True)) else ''
    return _mod_docstr(mod_nm)


def _mod_line(nm: str, pkg_dir: Path, pkg_name: str, urls: dict, comps: dict, sources: dict) -> str:
    doc = sources[nm][1].doc if nm in sources else _mod_doc(nm, pkg_dir, pkg_name)
    summ = _first_para(doc)
    href = urls.get(nm, '')
    if not href and doc and ' '.join(doc.split()) != summ:
        href = f"llms-{nm.split('.')[-1]}.txt"
        comps[href] = doc.strip() + '\n'
    lbl = f'[{nm}]({href})' if href else f'`{nm}`'
    return f'- {lbl}: {summ}' if summ else f'- {lbl}'


def pkg_llms(
    path: str | Path, # Package directory containing `skill.py`
    base_url: str = '', # Published docs base URL (normalized to end with `/`)
    mod_urls: dict = None, # Optional `{module_name: rel_url}` for modules with web doc pages
    docs: dict = None, # Resolved project docs catalog (used as final when passed; else falls back to `skill.py` + autodiscovery)
    summary: str = '', # Fallback summary when `skill.py` is absent
    body: str = '', # Fallback body (e.g. exported index markdown) when `skill.py` is absent
    *, sources: dict = None, # `ProjectPages.sources` for an already scanned package
) -> tuple[str, dict[str, str]]: # `(llms_txt, {companion_filename: content})`
    "Build `llms.txt` and pure-docstring companion files from `path/skill.py` (or `summary`/`body` fallback) without importing it."
    pkg_dir = Path(path).expanduser().resolve()
    sk_path = pkg_dir/'skill.py'
    sources = sources or {}
    if sk_mod := sources.get(f'{pkg_dir.name}.skill'): sk = _skill(sk_mod[1])
    elif sk_path.exists(): sk = parse_skill(sk_path)
    elif summary or body: sk = AttrDict(summary=summary, body=body, docs=None, base_url='')
    else: return '', {}
    pkg_name, urls, comps = pkg_dir.name, mod_urls or {}, {}
    base = (sk.base_url or base_url).strip()
    if base: base = base.rstrip('/') + '/'
    parts = [f'# {pkg_name}']
    if sk.summary: parts.append(f'> {sk.summary}')
    if base: parts.append(f'Base URL: {base}')
    if sk.body: parts.append(sk.body)
    sects = docs if docs is not None else norm_docs(sk.docs, pkg_dir, pkg_name, mod_urls=urls or None)
    mod_fn = partial(_mod_line, pkg_dir=pkg_dir, pkg_name=pkg_name, urls=urls, comps=comps, sources=sources)
    parts.extend(render_docs(sects, mod_fn))
    return '\n\n'.join(parts) + '\n', comps


def _site_llms(site):
    "Standalone sites list visible pages, with blog posts newest first, independently of sidebar settings."
    from .site import _plain
    s, home = site.settings, site.home
    title = s.get('title') or (home.title if home else 'Site')
    parts = [f'# {title}']
    if desc := s.get('description') or (home and home.meta.get('description')): parts.append(f'> {_plain(desc)}')
    posts = site.listing_pages(home, 'date desc') if home and 'listing' in home.meta else []
    listed = set(posts)
    def entry(p):
        href = _href_md(p.dest)
        if s.get('site_url'): href = site.abs_url(href)
        desc = site._listing_intro(p)[0] if p in listed else p.meta.get('description')
        return p.title, href, _plain(desc) if desc else ''
    sections = {}
    pages = [entry(p) for p in site.discoverable_pages if p not in listed and not (p is home and posts)]
    if pages: sections['Pages'] = pages
    if posts: sections['Posts'] = [entry(p) for p in posts]
    parts.extend(render_docs(sections, None))
    return {'llms.txt': '\n\n'.join(parts) + '\n'}, sections

def project_llms(
    root: str | Path = None, # Project root directory (defaults to current project)
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    base_url: str = None, # Override published docs base URL
    ship_path: str | Path = None, # Optional content directory override (defaults to `cfg.ship_path`)
    *,
    pkg_path: str | Path = None, # Optional package directory override
    discovered: tuple = None, # (pages, module URLs) from SiteSource.discover instead of scanning the project
    ship: dict = None, # Optional parsed fastship settings dict
) -> tuple[dict[str, str], dict | None]: # `({filename: content}, docs_for_modidx)`
    "Build the project's `llms.txt` and `llms-*.txt` files in memory from the single page list."
    cfg = get_config(root)
    ddir = Path(ship_path).expanduser().resolve() if ship_path else cfg.ship_path
    if ddir and (ddir/'llms.txt').is_file(): return {'llms.txt': (ddir/'llms.txt').read_text(encoding='utf-8')}, None
    from .site import Site, SiteSource
    ship = ifnone(ship, cfg.ship)
    if data is None and cfg.pyproject: data = cfg.data
    src = SiteSource(cfg.root, data=data, pkg_path=pkg_path or cfg.pkg_path)
    src.docs = ddir
    project = src.project_pages(ddir, ship) if discovered is None else None
    if project: pages, mod_urls = (project.pages() if src.proj else project.inputs.pages), project.urls
    else: pages, mod_urls = discovered
    url = docs_base_url(cfg.root, src.data, ship) if base_url is None else base_url
    site = Site(pages, **(ship | dict(site_url=url, description=cfg.description)))
    return _page_llms(src, site, project, mod_urls)


def _page_llms(src, site, project, mod_urls=None):
    if src.proj is None: return _site_llms(site)
    ship = site.settings
    if project:
        mod_urls, sources, intro = project.urls, project.sources, project.intro
    else:
        sources = {}
        intro = _index_mdoc(src.docs / ship.get('readme_nb', 'index.ipynb')) if src.docs else ''
    tree = page_catalog(site, mod_urls, src.pkg)
    txt, comps = pkg_llms(src.pkg or src.proj, ship.get('site_url', ''), mod_urls, tree,
        summary=ship.get('description', '') if intro else '', body=intro, sources=sources)
    return ({'llms.txt': txt} if txt else {}) | comps, tree


@call_parse(pos=['path'])
def llms_cli(
    path: str = None, # Project directory (defaults to current project)
    out: str = None, # Output file or directory to write `llms.txt` and companions (prints `llms.txt` to stdout when omitted)
    base_url: str = None, # Override published docs base URL
) -> None:
    "Print or write generated `llms.txt` (and companion files with `--out`) for a project."
    files, _ = project_llms(path, base_url=base_url)
    if not files: return
    if out is None:
        if txt := files.get('llms.txt'): print(txt, end='')
        return
    dst = Path(out).expanduser()
    out_dir, main = (dst, dst/'llms.txt') if dst.is_dir() or not dst.suffix else (dst.parent, dst)
    out_dir.mkdir(parents=True, exist_ok=True)
    for nm, body in files.items(): (main if nm == 'llms.txt' else out_dir/nm).write_text(body, encoding='utf-8')
