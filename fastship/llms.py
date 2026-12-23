r"""Generate `llms.txt`, companion `llms-*.txt` files, and `docs_tree` metadata from `pkg/skill.py` and the single site reading order.

`ship-docs` builds `llms.txt` and `llms-*.txt` companion files directly into `_docs/` without importing the target package, while `ship-export` persists the same reading order into `pkg/_modidx.py` for installed `doc()`. Run `ship-llms` to print `llms.txt` to stdout or write it with `--out`. Page order matches the site sidebar (`sidebar-links` or discovered page order), with optional `llms-exclude` and `llms-extra` overrides in `ship.toml` or `[tool.fastship]`.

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

from .config import _index_mdoc, _parse_order, docs_base_url, get_config, page_nm, read_ship_cfg, ship_src_dir
from .doclinks import write_pkg_docs
from .pydocs import _py_frontmatter

__all__ = ['doc_meta', 'docs_tree', 'parse_skill', 'pkg_llms', 'project_llms', 'sync_pkg_docs', 'llms_cli']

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
        meta = _py_frontmatter(m.source, m.node) if m and m.source else {}
        if 'description' not in meta and m and m.doc: meta['description'] = _first_para(m.doc)
        return _meta_tuple(meta, p.stem, bool(m))
    if p.suffix == '.ipynb':
        from .frontmatter import extract_nb_frontmatter
        nb = read_nb(p)
        meta = extract_nb_frontmatter(nb, strip=True)
        hb = 'listing' in meta or any((c.get('source') or '').strip() for c in nb.cells)
        return _meta_tuple(meta, _stem_title(p), hb)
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


def _href_entry(text: str, href: str, desc: str, url2mod: dict, url_fn):
    if href.startswith(('http://', 'https://')): return (text, href, desc)
    url = url_fn(href)
    return url2mod[url] if url in url2mod else (text, url, desc)


# chkstyle: ignore
def _nav_to_tree(items: list[dict], url2mod: dict, excl: set[str], url_fn) -> tuple[list, dict]:
    top, subs = [], {}
    for it in items:
        if _nav_excluded(it, excl): continue
        children = it.get('children')
        href = it.get('href')
        text = str(it.get('text') or '')
        desc = str(it.get('desc') or '')
        if children:
            si, ss = _nav_to_tree(children, url2mod, excl, url_fn)
            if href and href.lstrip('/') != 'index.html':
                entry = _href_entry(text, href, '', url2mod, url_fn)
                if entry not in si: si = [entry, *si]
            if desc or ss:
                if d := ({'desc': desc} if desc else {}) | ({'items': si} if si else {}) | ss: subs[text] = d
            elif si: subs[text] = si
        elif href and href.lstrip('/') != 'index.html': top.append(_href_entry(text, href, desc, url2mod, url_fn))
    return top, subs


def _merge_extra(tree: dict, extra: dict | None) -> dict:
    if not extra: return tree
    for sec, vals in extra.items():
        add = [tuple(x) if isinstance(x, list) else x for x in L(vals)]
        if sec not in tree: tree[sec] = add
        elif isinstance(tree[sec], list): tree[sec] = [*tree[sec], *[x for x in add if x not in tree[sec]]]
        elif isinstance(tree[sec], dict):
            its = tree[sec].get('items', [])
            tree[sec]['items'] = [*its, *[x for x in add if x not in its]]
    return tree



def _has_mod(v, mod: str) -> bool:
    if isinstance(v, dict): return any(_has_mod(x, mod) for k, x in v.items() if k != 'desc')
    return mod in (v or ())


def _add_guidance(tree: dict, pkg_dir: Path | None, excl: set[str]) -> dict:
    if not pkg_dir: return tree
    if not ((pkg_dir/'guidance.py').is_file() or (pkg_dir/'guidance'/'__init__.py').is_file()): return tree
    gmod = f'{pkg_dir.name}.guidance'
    if gmod.lower() in excl or 'guidance' in excl or _has_mod(tree, gmod): return tree
    if 'Docs' not in tree: return {'Docs': [gmod], **tree}
    d = tree['Docs']
    return {**tree, 'Docs': {**d, 'items': [gmod, *d.get('items', [])]} if isinstance(d, dict) else [gmod, *d]}


def docs_tree(
    root: str | Path, # Project or site root directory
    docs_dir: str | Path = None, # Content directory (`ship/`, `nbs/`, `docs/`, or `.`)
    *,
    mod_urls: dict = None, # Optional `{module: rel_url}` map
    url_fn: callable = None, # Maps HTML dest path to published Markdown URL (defaults to `.md`)
    pages: list = None, # Optional pre-discovered `Page` objects (skips rescanning `docs_dir`)
    sidebar_links: list = None, # Optional explicit reading order overriding site config
    llms_exclude: list | set = None, # Optional section/path names excluded from `llms.txt`
    llms_extra: dict = None, # Optional `{section: [mod | [title, href[, desc]], ...]}` entries appended to `llms.txt`
    settings: dict = None, # Optional site settings dict passed to `resolve_nav`
) -> dict:
    "Resolve project docs into `{section: items | {desc?, items?, Sub: ...}}` from the single site reading order."
    root = Path(root).expanduser().resolve()
    ship = settings if settings is not None else read_ship_cfg(root)[0]
    if sidebar_links is None: sidebar_links = ship.get('sidebar_links')
    if llms_exclude is None: llms_exclude = ship.get('llms_exclude')
    if llms_extra is None: llms_extra = ship.get('llms_extra')
    excl = {str(x).strip('/').lower() for x in L(llms_exclude)}
    if pages is None:
        from .site import SiteSource, discover_project_pages
        src = SiteSource(root)
        ddir = Path(docs_dir).expanduser().resolve() if docs_dir else ship_src_dir(root, ship)
        if src.proj:
            pages, d_urls = discover_project_pages(src.proj, docs_dir=ddir or src.docs, pkg_path=src.pkg, excl=ship.get('exclude'), data=src.data, settings=ship)
            if mod_urls is None: mod_urls = d_urls
        elif ddir and ddir.is_dir():
            from .pages import discover_pages
            pages = discover_pages(ddir, exclude=ship.get('exclude'))
        else: pages = L()
    if pages or sidebar_links:
        from .site import resolve_nav
        nav = resolve_nav(pages, sidebar_links=sidebar_links, settings=ship)
        top, subs = _nav_to_tree(nav, {u: m for m, u in (mod_urls or {}).items()}, excl, url_fn or _href_md)
        tree = ({'Docs': top} if top else {}) | subs
    else: tree = {}
    return _merge_extra(tree, llms_extra)


"""## Building `llms.txt`

Parse `skill.py` via AST, render `llms.txt` and `llms-*.txt` companion files into `_docs/`, and persist `docs` into `pkg/_modidx.py`.
"""


def parse_skill(
    path: str | Path, # Path to a `skill.py` file
) -> AttrDict: # `AttrDict(summary, body, docs, base_url)`
    "Parse `skill.py`'s docstring and literal `__docs__` / `__base_url__` via AST without importing it."
    m = parse_py_file(path)
    p1, rest = split_first_para(m.doc or '')
    return AttrDict(summary=p1.strip(), body=rest.strip(),
        docs=m.literals.get('__docs__'), base_url=m.literals.get('__base_url__', ''))


def _mod_doc(mod_nm: str, pkg_dir: Path, pkg_name: str) -> str:
    if mod_nm.startswith(pkg_name + '.'):
        base = pkg_dir.joinpath(*mod_nm[len(pkg_name)+1:].split('.'))
        for p in (base.with_suffix('.py'), base/'__init__.py'):
            if p.exists(): return m.doc if (m := parse_py_file(p, safe=True)) else ''
    return _mod_docstr(mod_nm)


def _mod_line(nm: str, pkg_dir: Path, pkg_name: str, urls: dict, comps: dict) -> str:
    doc = _mod_doc(nm, pkg_dir, pkg_name)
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
) -> tuple[str, dict[str, str]]: # `(llms_txt, {companion_filename: content})`
    "Build `llms.txt` and pure-docstring companion files from `path/skill.py` (or `summary`/`body` fallback) without importing it."
    pkg_dir = Path(path).expanduser().resolve()
    sk_path = pkg_dir/'skill.py'
    if sk_path.exists(): sk = parse_skill(sk_path)
    elif summary or body: sk = AttrDict(summary=summary, body=body, docs=None, base_url='')
    else: return '', {}
    pkg_name, urls, comps = pkg_dir.name, mod_urls or {}, {}
    base = (sk.base_url or base_url).strip()
    if base: base = base.rstrip('/') + '/'
    parts = [f'# {pkg_name}']
    if sk.summary: parts.append(f'> {sk.summary}')
    if base: parts.append(f'Base URL: {base}')
    if sk.body: parts.append(sk.body)
    sects = norm_docs(docs) if docs is not None else norm_docs(sk.docs, pkg_dir, pkg_name, mod_urls=urls or None)
    mod_fn = partial(_mod_line, pkg_dir=pkg_dir, pkg_name=pkg_name, urls=urls, comps=comps)
    parts.extend(render_docs(sects, mod_fn))
    return '\n\n'.join(parts) + '\n', comps



def project_llms(
    root: str | Path = None, # Project root directory (defaults to current project)
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    base_url: str = None, # Override published docs base URL
    ship_path: str | Path = None, # Optional content directory override (defaults to `cfg.ship_path`)
    *,
    pkg_path: str | Path = None, # Optional package directory override
    pages: list = None, # Optional pre-built `Page` list
    mod_urls: dict = None, # Optional pre-computed `{module: rel_url}` map
    ship: dict = None, # Optional parsed fastship settings dict
) -> tuple[dict[str, str], dict | None]: # `({filename: content}, docs_for_modidx)`
    "Build the project's `llms.txt` and `llms-*.txt` files in memory from the single page list."
    cfg = get_config(root)
    r, data, ship = cfg.root, (cfg.data if data is None else data), (cfg.ship if ship is None else ship)
    pkg_path = (cfg.pkg_path if cfg.pkg_path and cfg.pkg_path.is_dir() else None) if pkg_path is None else Path(pkg_path).expanduser().resolve()
    ddir = Path(ship_path).expanduser().resolve() if ship_path else cfg.ship_path
    if pages is None or mod_urls is None:
        from .site import discover_project_pages
        d_pages, d_urls = discover_project_pages(r, docs_dir=ddir, pkg_path=pkg_path, excl=set(L(ship.get('exclude'))), data=data, settings=ship)
        if pages is None: pages = d_pages
        if mod_urls is None: mod_urls = d_urls
    url = docs_base_url(r, data, ship) if base_url is None else base_url
    return _page_llms(r, ddir, pkg_path, ship, pages, mod_urls, url, cfg.description)


def page_catalog(r, ddir, pkg_path, ship, pages, mod_urls):
    "Resolve the installed documentation catalog from the same pages as the site."
    excl = {str(x).strip('/').lower() for x in L(ship.get('llms_exclude'))}
    tree = docs_tree(r, ddir, mod_urls=mod_urls, pages=pages, settings=ship) if pages or mod_urls else {}
    return _add_guidance(tree, pkg_path, excl)


def _page_llms(r, ddir, pkg_path, ship, pages, mod_urls, url, description):
    target = pkg_path or r
    tree = page_catalog(r, ddir, pkg_path, ship, pages, mod_urls)
    kw = dict(base_url=url, mod_urls=mod_urls, docs=tree or None)
    if not (target/'skill.py').is_file() and ddir and ddir.is_dir():
        if intro := _index_mdoc(ddir / ship.get('readme_nb', 'index.ipynb')): kw |= dict(summary=description, body=intro)
    txt, comps = pkg_llms(target, **kw)
    return ({'llms.txt': txt} if txt else {}) | comps, tree


def sync_pkg_docs(
    root: str | Path = None, # Project root directory (defaults to current project)
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    ship_path: str | Path = None, # Optional content directory override (defaults to `cfg.ship_path`)
) -> Path | None: # Path to `pkg/_modidx.py` when updated, else `None`
    "Persist the project's resolved `docs` catalog into `pkg/_modidx.py` for installed `doc()`."
    cfg = get_config(root)
    pkg_path = cfg.pkg_path if cfg.pkg_path and cfg.pkg_path.is_dir() else None
    if not pkg_path: return None
    eps = nested_idx(data or cfg.data, 'project', 'entry-points') or {}
    if not (pkg_path/'_modidx.py').is_file() and 'fastship' not in eps: return None
    from .site import discover_project_pages
    ddir = Path(ship_path).expanduser().resolve() if ship_path else cfg.ship_path
    pages, urls = discover_project_pages(cfg.root, ddir, pkg_path, cfg.get('exclude'), data or cfg.data, cfg.ship)
    tree = page_catalog(cfg.root, ddir, pkg_path, cfg.ship, pages, urls)
    return write_pkg_docs(pkg_path, tree or None)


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
