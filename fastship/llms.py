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
from .pydocs import _py_frontmatter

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


def _section_items(tree, name):
    section = tree.setdefault(name, [])
    return section.setdefault('items', []) if isinstance(section, dict) else section


def _has_mod(v, mod: str) -> bool:
    if isinstance(v, dict): return any(_has_mod(x, mod) for k, x in v.items() if k != 'desc')
    return mod in (v or ())


def _add_guidance(tree: dict, pkg_dir: Path | None, excl: set[str]) -> dict:
    if not pkg_dir: return tree
    if not ((pkg_dir/'guidance.py').is_file() or (pkg_dir/'guidance'/'__init__.py').is_file()): return tree
    gmod = f'{pkg_dir.name}.guidance'
    if gmod.lower() in excl or 'guidance' in excl or _has_mod(tree, gmod): return tree
    if 'Docs' not in tree: return {'Docs': [gmod], **tree}
    _section_items(tree, 'Docs').insert(0, gmod)
    return tree


def _exclusions(names): return {str(x).strip('/').lower() for x in L(names)}


def _catalog(pages, mod_urls, ship, excl, url_fn=_href_md):
    from .site import Site
    nav = Site(pages, **ship).sidebar_items
    top, subs = _nav_to_tree(nav, {u:m for m,u in (mod_urls or {}).items()}, excl, url_fn)
    tree = ({'Docs': top} if top else {}) | subs
    for sec, vals in (ship.get('llms_extra') or {}).items():
        items = _section_items(tree, sec)
        add = [tuple(x) if isinstance(x, list) else x for x in L(vals)]
        items.extend([x for x in add if x not in items])
    return tree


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
    settings: dict = None, # Optional site settings dict for the sidebar
) -> dict:
    "Resolve project docs into `{section: items | {desc?, items?, Sub: ...}}` from the single site reading order."
    from .site import SiteSource, discover_project_pages
    src = SiteSource(root) if pages is None else None
    ship = settings
    if ship is None: ship = src.ship if src and src.work_dir == src.root else read_ship_cfg(root)[0]
    if src:
        ddir = Path(docs_dir).expanduser().resolve() if docs_dir else ship_src_dir(src.root, ship)
        if src.proj:
            pages, urls = discover_project_pages(src.proj, ddir, src.pkg, ship.get('exclude'), src.data, ship)
            mod_urls = ifnone(mod_urls, urls)
        else:
            from .pages import discover_pages
            pages = discover_pages(ddir, exclude=ship.get('exclude'))
    if sidebar_links is not None: ship = ship | {'sidebar_links': sidebar_links}
    if llms_extra is not None: ship = ship | {'llms_extra': llms_extra}
    excl = _exclusions(ifnone(llms_exclude, ship.get('llms_exclude')))
    return _catalog(pages, mod_urls, ship, excl, url_fn or _href_md)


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



def _project_dirs(cfg, ship_path, pkg_path=None):
    docs = Path(ship_path).expanduser().resolve() if ship_path else cfg.ship_path
    if pkg_path is not None: pkg_path = Path(pkg_path).expanduser().resolve()
    elif cfg.pkg_path and cfg.pkg_path.is_dir(): pkg_path = cfg.pkg_path
    return docs, pkg_path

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
    data, ship = ifnone(data, cfg.data), ifnone(ship, cfg.ship)
    ddir, pkg_path = _project_dirs(cfg, ship_path, pkg_path)
    if pages is None or mod_urls is None:
        from .site import discover_project_pages
        found, urls = discover_project_pages(cfg.root, ddir, pkg_path, set(L(ship.get('exclude'))), data, ship)
        pages, mod_urls = ifnone(pages, found), ifnone(mod_urls, urls)
    url = docs_base_url(cfg.root, data, ship) if base_url is None else base_url
    return _page_llms(cfg.root, ddir, pkg_path, ship, pages, mod_urls, url, cfg.description)


def page_catalog(pkg_path, ship, pages, mod_urls):
    "An explicit sidebar or visibility filter can leave an empty catalog. Otherwise fall back to module discovery when no entries remain."
    excl = _exclusions(ship.get('llms_exclude'))
    tree = _add_guidance(_catalog(pages, mod_urls, ship, excl), pkg_path, excl)
    if tree or excl or ship.get('sidebar_links') is not None or ship.get('draft_mode'): return tree


def _page_llms(r, ddir, pkg_path, ship, pages, mod_urls, url, description):
    target = pkg_path or r
    tree = page_catalog(pkg_path, ship, pages, mod_urls)
    kw = dict(base_url=url, mod_urls=mod_urls, docs=tree)
    if not (target/'skill.py').is_file() and ddir and ddir.is_dir():
        if intro := _index_mdoc(ddir / ship.get('readme_nb', 'index.ipynb')): kw |= dict(summary=description, body=intro)
    txt, comps = pkg_llms(target, **kw)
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
