r"""Render Python modules, `{{< doc ... >}}` shortcodes, and live API signatures for `fastship`.

Use `render_mod` or `mod_page` to turn a Python module's docstring, `# - key: val` frontmatter comments, top-level Markdown strings, and public classes/callables into Markdown in AST definition order. Use `expand_docs` to expand `{{< doc sym [level=N] >}}` shortcodes in hand-written `.md` or `.qmd` pages, and `py_page_specs` to discover uncovered public modules in a package for automatic API documentation.

```{python}
py_frontmatter('"Mod."\n# - order: 6\n# - title: Python docs\nx = 1\n')
```
"""
# - order: 6
# - title: Python module docs

import ast, functools, importlib, inspect, types, yaml
from pathlib import Path

from fastcore.utils import *
from fastcore.basics import _clsmethod
from fastcore.docments import MarkdownRenderer, split_first_para
from mdhtml import blocks, rewrite
from pyskills.core import _first_para, mod_items, pkg_sources
from .config import _order_tuple, docs_base_url, find_pkg_path, project_defaults, read_ship_cfg, snake_keys

__all__ = [
    'DocRenderer', 'py_frontmatter', 'py_fences', 'clean_doc_md',
    'render_mod', 'mod_page', 'expand_docs', 'py_page_specs', 'project_defaults', 'docs_base_url',
]

_RE_DOC = re.compile(r'\{\{<\s*doc\s+([\w.]+)(?:\s+level=(\d+))?\s*>\}\}')
_RE_PY_FENCE = re.compile(r'^\{python(?:\b.*)?\}$')


"""## Frontmatter and `{python}` fences

Extract `# - key: val` module metadata and prepare ```` ```{python} ```` blocks for static documentation rendering.
"""


def py_frontmatter(
    src: str, # Python module source text
) -> dict: # Parsed YAML dict from leading `# - key: val` comments after the module docstring
    r"""Parse `# - key: val` frontmatter comments immediately after a module's docstring.

    ```{python}
    assert py_frontmatter('"Doc."\n# - order: 2\n# - title: Core\n') == {'order': 2, 'title': 'Core'}
    assert py_frontmatter('x = 1\n') == {}
    ```
    """
    return _parse_header(src)[1]


def _parse_header(src):
    try: tree = ast.parse(src)
    except SyntaxError: return None, {}
    return tree, _py_frontmatter(src, tree)


def _py_frontmatter(src, tree):
    start = tree.body[0].end_lineno if ast.get_docstring(tree, clean=False) is not None else 0
    kvs = []
    for ln in src.splitlines()[start:]:
        st = ln.strip()
        if not st: continue
        if (mt := re.match(r'^#\s*-\s+([^:\s]+)\s*:\s*(.*)$', st)): kvs.append(f'{mt.group(1)}: {mt.group(2)}')
        else: break
    return frontmatter_lines(kvs)


def py_fences(
    txt: str, # Markdown or docstring text to scan
) -> list[tuple[str, int]]: # `(code, line_offset)` pairs for each top-level `{python}` fence (`line_offset` is 0-based body start in `txt`)
    r"""Extract executable `{python}` fenced code blocks and their 0-based body line offsets from Markdown `txt`.

    ```{python}
    src = '> ```{python}\n> skip()\n> ```\n\n  ```{python}\n  x = 1\n```\n\n~~~{python}\nx'
    assert py_fences(src) == [('x = 1', 5), ('x', 9)]
    ```
    """
    return [(b['text'].removesuffix('\n'), b['fence_start']+1)
        for b in blocks(txt) if b['type']=='code_block' and _RE_PY_FENCE.match(b.get('info',''))]


def clean_doc_md(
    txt: str, # Markdown or rendered docstring text
) -> str: # Text with hidden `{python}` blocks dropped, `#| ` directives stripped, and `{python}` rendered as `python`
    r"""Prepare Markdown `txt` with `{python}` fences for static docs, dropping `#| hide` blocks and stripping `#| ` directives.

    ```{python}
    src = 'Intro\n\n```{python}\n#| hide\nx = 1\n```\n\n```{python}\n#| eval: false\ny = 2\n```\n'
    assert clean_doc_md(src) == 'Intro\n\n```python\ny = 2\n```'
    ```
    """
    if '{python' not in txt: return txt
    from .core import python_block
    return re.sub(r'\n{3,}', '\n\n', rewrite(txt, dict(code_block=python_block))).strip()


"""## Rendering modules and shortcodes

Turn Python modules and `{{< doc ... >}}` shortcodes into Markdown pages with YAML frontmatter.
"""


class DocRenderer(MarkdownRenderer):
    "Markdown renderer for Python module pages, `{{< doc ... >}}` shortcodes, and `show_doc`."
    def __init__(self, sym, name: str | None = None, title_level: int = 3, maxline: int = 110, source_link: bool = True, lookup=None):
        super().__init__(sym, name=name, title_level=title_level, maxline=maxline)
        self.source_link, self._lookup = source_link, lookup

    def _repr_markdown_(self):
        doc = ''
        if self.source_link:
            if self._lookup is None:
                from . import doclinks as _dl
                self._lookup = _dl._active_lookup or _dl.DocLookup()
            if src := self._lookup.code(self.fn): doc = f'[source]({src}){{target="_blank" style="float:right; font-size:smaller"}}\n\n'
        name = self.nm.replace('__', r'\_\_')
        return f'{doc}{"#"*self.title_level} {name}\n\n{super()._repr_markdown_()}'


def _import_sym(name: str):
    parts = name.split('.')
    for i in range(len(parts), 0, -1):
        mod_nm = '.'.join(parts[:i])
        try:
            obj = importlib.import_module(mod_nm)
            for a in parts[i:]: obj = getattr(obj, a)
            return obj
        except ModuleNotFoundError as e:
            if e.name and not mod_nm.startswith(e.name): raise
        except (ImportError, AttributeError): pass
    raise ImportError(f"Cannot resolve symbol: {name}")


def _skip_sym(sym) -> bool: return isinstance_str(sym, 'Function')

def _render_one(obj, level: int, lookup, name=None) -> str:
    if _skip_sym(obj): return ''
    return clean_doc_md(DocRenderer(obj, name=name, title_level=level, lookup=lookup)._repr_markdown_())


def _obj_items(name, obj):
    yield name, obj
    if not isinstance(obj, type): return
    for n, raw in vars(obj).items():
        if n.startswith('_'): continue
        if isinstance(raw, functools.cached_property): member = raw.func
        elif isinstance(raw, (classmethod, _clsmethod, types.ClassMethodDescriptorType)): member = getattr(obj, n)
        elif isinstance(raw, staticmethod): member = raw.__func__
        elif isinstance(raw, (property, types.GetSetDescriptorType, types.MemberDescriptorType, types.MethodDescriptorType,
            types.FunctionType, types.BuiltinFunctionType)): member = raw
        else: continue
        yield f'{name}.{n}', member


def _doc_items(mod, src=None):
    "Yield (qualified name, object) in page order, or (None, markdown) for section text."
    for item in mod_items(mod, src=src):
        match item:
            case 'md', text: yield None, text
            case 'sym', name, obj if callable(obj) and not _skip_sym(obj): yield from _obj_items(name, obj)


def _last_heading_level(txt: str) -> int | None:
    lvls = [b['level'] for b in blocks(txt) if b['type']=='heading']
    return lvls[-1] if lvls else None


def render_mod(
    mod: types.ModuleType, # Imported Python module to document
    level: int = 2, # Base heading level for top-level symbols (class methods use `sym_level + 1`)
    lookup=None, # Optional `DocLookup` instance reused for source links
    skip_first: bool = False, # Omit paragraph 1 of the module docstring (when already in YAML `description:`)
    src: str = None, # Optional module source text (defaults to reading `mod.__file__`)
) -> str:
    """Render a module's docstring, top-level Markdown strings, and public classes/callables in definition order.

    ```{python}
    class Store:
        def fetch(self): pass
        read = fetch
    module = types.ModuleType('example')
    module.Store, module.__all__ = Store, ['Store']
    headings = [b['text'] for b in blocks(render_mod(module)) if b['type']=='heading']
    assert 'Store.read' in headings and 'Store.fetch' in headings
    ```
    """
    return _render_items(mod, _doc_items(mod, src), level, lookup, skip_first)


def _render_items(mod, items, level, lookup, skip_first):
    parts, sym_level = [], level
    if doc_txt := inspect.cleandoc(mod.__doc__ or '').strip():
        body = clean_doc_md(split_first_para(doc_txt)[1].strip() if skip_first else doc_txt)
        if body: parts.append(body)
    for name, obj in items:
        if name is None:
            txt = clean_doc_md(obj)
            if txt: parts.append(txt)
            if (hl := _last_heading_level(txt)) is not None: sym_level = max(level, min(6, hl + 1))
        elif s := _render_one(obj, min(6, sym_level+1) if '.' in name else sym_level, lookup, name): parts.append(s)
    return '\n\n'.join(parts)


def _py_page_meta(mod_nm: str, py: Path | None, raw_meta: dict, doc: str | None) -> tuple[dict, bool]:
    has_desc = 'description' in raw_meta
    title = str(raw_meta.get('title') or (py.stem if py and py.stem != '__init__' else mod_nm.rsplit('.', 1)[-1]))
    desc = str(raw_meta.get('description') or (_first_para(doc) if doc else ''))
    fm = {'title': title}
    if desc: fm['description'] = desc
    for k, v in raw_meta.items():
        if k not in ('title', 'description', 'publish', 'dir', 'path'): fm[k] = v
    return fm, has_desc


def mod_page(
    mod_nm: str, # Dotted module name to import and render
    path: str | Path = None, # Optional `.py` path (defaults to `mod.__file__`)
    level: int = 2, # Heading level for top-level module symbols (class methods use `level + 1`)
    lookup=None, # Optional `DocLookup` instance reused for source links
) -> str:
    "Render a standalone Markdown page (YAML frontmatter + module docs) for `mod_nm`."
    return _ModuleDoc(mod_nm, Path(path) if path else None).render(lookup, level)


class _ModuleDoc:
    "Keep discovery import-free. At build time, use the same live symbols for links and headings."
    def __init__(self, name, py, parsed=None, meta=None):
        self.name = name
        if parsed is not None: self.tree, doc = parsed.node, parsed.doc
        else:
            if not py and getattr(self.mod, '__file__', None): py = Path(self.mod.__file__)
            self.tree,meta = _parse_header(py.read_text(encoding='utf-8') if py and py.is_file() else '')
            doc = self.mod.__doc__ or (ast.get_docstring(self.tree) if self.tree else '')
        self.fm,has_desc = _py_page_meta(name, py, meta, doc)
        self.skip_first = bool(self.fm.get('description')) and not has_desc

    @functools.cached_property
    def mod(self): return importlib.import_module(self.name)

    @functools.cached_property
    def items(self): return list(_doc_items(self.mod, self.tree))

    def render(self, lookup, level=2):
        head = f'---\n{yaml.safe_dump(self.fm, sort_keys=False, allow_unicode=True)}---\n'
        body = _render_items(self.mod, self.items, level, lookup, self.skip_first)
        return f'{head}\n{body}\n' if body else head


def expand_docs(
    text: str, # Markdown or Quarto source text
    lookup=None, # Optional `DocLookup` instance reused for source links
) -> str:
    "Expand `{{< doc sym [level=N] >}}` shortcodes in `text`, skipping code blocks and inline code."
    if '{{<' not in text: return text
    fm, body = frontmatter(text)
    pre, mod = text[:len(text) - len(body)], fm.get('module')
    def _sub(m):
        sym, obj = m.group(1), None
        if mod:
            try: obj = _import_sym(f'{mod}.{sym}')
            except ModuleNotFoundError: raise
            except ImportError: pass
        if obj is None: obj = _import_sym(sym)
        if isinstance(obj, types.ModuleType): return render_mod(obj, level=int(m.group(2) or 2), lookup=lookup)
        return _render_one(obj, int(m.group(2) or 3), lookup=lookup)
    return pre + md_sub(_RE_DOC, _sub, body)


"""## Package discovery

Discover uncovered hand-written `.py` modules for generated `api/` pages.
"""

def _is_autogenerated(src: str) -> bool: return bool(re.search(r'^# AUTOGENERATED!', src, re.M))


def _covered_mods(pages, mod_names):
    covered, existing = {}, set()
    for page in pages:
        existing.add(page.dest)
        if (mod := page.meta.get('module')) in mod_names: covered.setdefault(mod, page)
    return covered, existing


def _py_rel_md(pkg_name: str, mod_nm: str, meta: dict, api_dir: str) -> Path:
    if (p := meta.get('path')) not in (None, ''):
        rel = Path(str(p).strip('/'))
        if rel.suffix in ('.html', '.htm'): return rel.with_suffix('.md')
        return rel if rel.suffix == '.md' else rel.with_name(rel.name + '.md')
    parts = [pkg_name] if mod_nm == pkg_name else mod_nm[len(pkg_name)+1:].split('.')
    d = meta['dir'] if 'dir' in meta else api_dir
    d = '' if d is None else str(d).strip('/')
    return (Path(d, *parts) if d and d != '.' else Path(*parts)).with_suffix('.md')


def _module_spec(name, py, mod, pkg_name, api_dir, existing, excl):
    from .pages import Page, _excluded
    if not mod.doc or not mod.doc.strip() or _is_autogenerated(mod.source): return
    try:
        meta = _py_frontmatter(mod.source, mod.node)
        if not meta or ('publish' in meta and not str2bool(meta['publish'])): return
    except (ValueError, yaml.YAMLError): return
    rel = _py_rel_md(pkg_name, name, meta, api_dir)
    doc = _ModuleDoc(name, py, mod, meta)
    page = Page(rel.as_posix(), 'body', meta=snake_keys(doc.fm))
    if page.dest in existing or any(_excluded(p.as_posix(), excl) for p in (rel, *rel.parents)): return
    page.module_doc = doc
    return name, py, page


def py_page_specs(
    root: str | Path, # Project root directory
    pkg_path: str | Path = None, # Package directory (inferred from `pyproject.toml` when omitted)
    docs_dir: str | Path = None, # Docs or notebooks directory to check for existing/covered pages
    excl: set | list = (), # Relative paths or directory names to exclude
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    api_dir: str = None, # Default directory for `.py` pages (`""` for root; defaults to `api-dir` config or `"api"`)
    pages: list = None, # Discovered pages instead of scanning `docs_dir`
) -> tuple[list, dict, dict]: # `(specs, mod_pages, mod_urls)`, with `(module, py_path, page)` per spec
    "Discover uncovered and covered `.py` modules and their page frontmatter via AST without importing package code."
    root = Path(root).expanduser().resolve()
    if data is None: data = (root/'pyproject.toml').read_toml() if (root/'pyproject.toml').is_file() else {}
    if pkg_path is None:
        try: pkg_path = find_pkg_path(root, data)
        except FileNotFoundError: return [], {}, {}
    pkg_path = Path(pkg_path).expanduser().resolve()
    if not pkg_path.is_dir(): return [], {}, {}
    if pages is None:
        from .pages import discover_pages
        pages = discover_pages(docs_dir, exclude=excl)
    excl = set(L(excl))
    pkg_name = pkg_path.name
    skip = {f'{pkg_name}.skill', f'{pkg_name}.guidance'}
    sources = {nm:(py,m) for nm,py,m in pkg_sources(pkg_path, pkg_name) if py and nm not in skip}
    covered, existing = _covered_mods(pages, sources)
    skills = {v.split(':')[0] for v in (nested_idx(data, 'project', 'entry-points', 'pyskills') or {}).values()}
    if api_dir is None: api_dir = read_ship_cfg(root, data)[0].get('api_dir', 'api')
    skip = covered.keys() | (skills - {pkg_name})
    specs = [s for nm,(py,m) in sources.items() if nm not in skip and (s := _module_spec(nm, py, m, pkg_name, api_dir, existing, excl))]
    specs.sort(key=lambda s: (_order_tuple(s[2].meta.get('order'), float('inf')), s[0]))
    destinations = {m: (page.dest, py) for m,py,page in specs}
    destinations.update({m:(page.dest, sources[m][0]) for m,page in covered.items()})
    mod_pages = {m: (Path(rel).as_posix(), py.relative_to(root).as_posix()) for m,(rel,py) in destinations.items()}
    urls = {m: Path(rel).with_suffix('.md').as_posix() for m,(rel,_) in destinations.items()}
    return specs, mod_pages, urls
