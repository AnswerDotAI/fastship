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
from mdhtml import rewrite
from pyskills.core import _first_para, _is_own, has_public_api, mod_items, pkg_mods
from .config import _order_tuple, docs_base_url, find_pkg_path, page_nm, project_defaults, read_ship_cfg

__all__ = [
    'DocRenderer', 'py_frontmatter', 'py_fences', 'clean_doc_md',
    'render_mod', 'mod_page', 'expand_docs', 'py_page_specs', 'project_defaults', 'docs_base_url',
]

_RE_DOC = re.compile(r'\{\{<\s*doc\s+([\w.]+)(?:\s+level=(\d+))?\s*>\}\}')
_RE_FENCE_OPEN = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
_RE_PY_FENCE = re.compile(r'^\{python(?:\b.*)?\}$')
_RE_ATX = re.compile(r'^ {0,3}(#{1,6})\s+\S')


"""## Frontmatter and `{python}` fences

Extract `# - key: val` module metadata and prepare ```` ```{python} ```` blocks for static documentation rendering.
"""


def py_frontmatter(
    src: str, # Python module source text
) -> dict: # Parsed YAML dict from leading `# - key: val` comments after the module docstring
    """Parse `# - key: val` frontmatter comments immediately after a module's docstring.

    ```{python}
    assert py_frontmatter('"Doc."\n# - order: 2\n# - title: Core\n') == {'order': 2, 'title': 'Core'}
    assert py_frontmatter('x = 1\n') == {}
    ```
    """
    try: body = ast.parse(src).body
    except SyntaxError: return {}
    b0 = body[0] if body else None
    has_doc = isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant) and isinstance(b0.value.value, str)
    start, kvs = b0.end_lineno if has_doc else 0, []
    for ln in src.splitlines()[start:]:
        st = ln.strip()
        if not st: continue
        if (mt := re.match(r'^#\s*-\s+([^:\s]+)\s*:\s*(.*)$', st)): kvs.append(f'{mt.group(1)}: {mt.group(2)}')
        else: break
    if not kvs: return {}
    try: return frontmatter('---\n' + '\n'.join(kvs) + '\n---\n')[0]
    except yaml.YAMLError as e:
        warn(f'Failed to create YAML dict for:\n{kvs}\n\n{e}\n')
        return {}


def _parse_fence(lines: list[str]) -> tuple[str, str, str]:
    m = _RE_FENCE_OPEN.match(lines[0])
    tok, info = (m.group(1), m.group(2).strip()) if m else ('```', '')
    closed = len(lines) > 1 and bool(re.match(rf'^ {{0,3}}{re.escape(tok[0])}{{{len(tok)},}}\s*$', lines[-1]))
    return tok, info, '\n'.join(lines[1:-1] if closed else lines[1:])


def py_fences(
    txt: str, # Markdown or docstring text to scan
) -> list[tuple[str, int]]: # `(code, line_offset)` pairs for each top-level `{python}` fence (`line_offset` is 0-based body start in `txt`)
    """Extract executable `{python}` fenced code blocks and their 0-based body line offsets from Markdown `txt`.

    ```{python}
    assert py_fences('Hi\n\n```{python}\nx = 1\n```\n') == [('x = 1', 3)]
    ```
    """
    res = []
    for b in md_blocks(txt):
        if b.kind != 'fence': continue
        _, info, body = _parse_fence(b.lines)
        if _RE_PY_FENCE.match(info): res.append((body, b.start + 1))
    return res


def clean_doc_md(
    txt: str, # Markdown or rendered docstring text
) -> str: # Text with hidden `{python}` blocks dropped, `#| ` directives stripped, and `{python}` rendered as `python`
    """Prepare Markdown `txt` with `{python}` fences for static docs, dropping `#| hide` blocks and stripping `#| ` directives.

    ```{python}
    src = 'Intro\n\n```{python}\n#| hide\nx = 1\n```\n\n```{python}\n#| eval: false\ny = 2\n```\n'
    assert clean_doc_md(src) == 'Intro\n\n```python\ny = 2\n```'
    ```
    """
    if '{python' not in txt: return txt
    from .core import _prep_code
    return re.sub(r'\n{3,}', '\n\n', rewrite(txt, dict(code_block=_prep_code))).strip()


"""## Rendering modules and shortcodes

Turn Python modules and `{{< doc ... >}}` shortcodes into Markdown pages with YAML frontmatter.
"""


def _ext_link(url: str, txt: str, xtra: str = '') -> str: return f'[{txt}]({url}){{target="_blank" {xtra}}}'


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
            if src := self._lookup.code(self.fn): doc += _ext_link(src, 'source', 'style="float:right; font-size:smaller"') + '\n\n'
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

def _render_one(obj, level: int, lookup=None) -> str:
    if _skip_sym(obj): return ''
    return clean_doc_md(DocRenderer(obj, title_level=level, lookup=lookup)._repr_markdown_())


def _mod_names(mod) -> list[str]:
    if (names := getattr(mod, '__all__', None)) is not None: return list(names)
    return [n for n in vars(mod) if not n.startswith('_') and _is_own(mod, n)]


def _cls_members(cls) -> list:
    res = []
    for n, raw in vars(cls).items():
        if n.startswith('_'): continue
        if isinstance(raw, property) or inspect.isgetsetdescriptor(raw) or inspect.ismemberdescriptor(raw): res.append(raw)
        elif isinstance(raw, functools.cached_property): res.append(raw.func)
        elif isinstance(raw, (classmethod, _clsmethod, types.ClassMethodDescriptorType)): res.append(getattr(cls, n))
        elif isinstance(raw, staticmethod): res.append(raw.__func__)
        elif inspect.isfunction(raw) or isinstance(raw, (types.MethodDescriptorType, types.BuiltinFunctionType)): res.append(raw)
    return res


def _member_name(m) -> str | None: return getattr(m, '__name__', None) or getattr(getattr(m, 'fget', None), '__name__', None)


def _doc_items(mod, src=None):
    "Yield (qualified name, object) in page order, or (None, markdown) for section text."
    for kind, *item in mod_items(mod, _mod_names(mod), src=src):
        if kind == 'md':
            yield None, item[0]
            continue
        name, obj = item
        if isinstance(obj, types.ModuleType) or not callable(obj) or _skip_sym(obj): continue
        yield name, obj
        if isinstance(obj, type):
            for member in _cls_members(obj):
                if mn := _member_name(member): yield f'{name}.{mn}', member


def _last_heading_level(txt: str) -> int | None:
    lvls = [len(m.group(1)) for b in md_blocks(txt) if b.kind == 'block' for l in b.lines if (m := _RE_ATX.match(l))]
    return lvls[-1] if lvls else None


def render_mod(
    mod: types.ModuleType, # Imported Python module to document
    level: int = 2, # Base heading level for top-level symbols (class methods use `sym_level + 1`)
    lookup=None, # Optional `DocLookup` instance reused for source links
    skip_first: bool = False, # Omit paragraph 1 of the module docstring (when already in YAML `description:`)
    src: str = None, # Optional module source text (defaults to reading `mod.__file__`)
) -> str:
    "Render a module's docstring, top-level Markdown strings, and public classes/callables in definition order."
    parts, sym_level = [], level
    if doc_txt := inspect.cleandoc(mod.__doc__ or '').strip():
        body = clean_doc_md(split_first_para(doc_txt)[1].strip() if skip_first else doc_txt)
        if body: parts.append(body)
    for name, obj in _doc_items(mod, src):
        if name is None:
            txt = clean_doc_md(obj)
            if txt: parts.append(txt)
            if (hl := _last_heading_level(txt)) is not None: sym_level = max(level, min(6, hl + 1))
        elif s := _render_one(obj, min(6, sym_level+1) if '.' in name else sym_level, lookup): parts.append(s)
    return '\n\n'.join(parts)


def _py_page_meta(mod_nm: str, py: Path | None, src: str | None, raw_meta: dict = None, doc: str = '') -> tuple[dict, bool]:
    if raw_meta is None: raw_meta = py_frontmatter(src) if src else {}
    has_desc = 'description' in raw_meta
    if not doc and src:
        try: doc = ast.get_docstring(ast.parse(src)) or ''
        except SyntaxError: doc = ''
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
    mod = importlib.import_module(mod_nm)
    py = Path(path) if path else (Path(mod.__file__) if getattr(mod, '__file__', None) else None)
    src = py.read_text(encoding='utf-8') if py and py.is_file() else None
    fm, has_desc = _py_page_meta(mod_nm, py, src, doc=mod.__doc__ or '')
    head = f'---\n{yaml.safe_dump(fm, sort_keys=False, allow_unicode=True)}---\n'
    body = render_mod(mod, level=level, skip_first=bool(fm.get('description')) and not has_desc, src=src, lookup=lookup)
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

def _is_autogenerated(p: Path | str) -> bool:
    try: txt = p.read_text(encoding='utf-8') if isinstance(p, Path) else p
    except Exception: return False
    return bool(re.search(r'^# AUTOGENERATED!', txt, re.M))


def _doc_files(docs_dir: Path | None) -> list[Path]:
    if not docs_dir or not docs_dir.is_dir(): return []
    return globtastic(docs_dir, skip_folder_re=r'^[_.]', skip_file_re=r'^[_.]').map(Path)


def _covered_mods(docs_dir: Path | None, mod_names: set[str]) -> tuple[dict[str, Path], set[tuple[Path, str]]]:
    covered, existing_stems = {}, set()
    for p in _doc_files(docs_dir):
        if p.suffix not in ('.md', '.qmd', '.ipynb'): continue
        rel = p.relative_to(docs_dir)
        existing_stems.add((rel.parent, page_nm(rel)))
        txt = p.read_text(encoding='utf-8')
        if p.suffix == '.ipynb':
            if 'module:' not in txt: continue
            from fastcore.nbio import read_nb
            from .frontmatter import extract_nb_frontmatter
            try: meta = extract_nb_frontmatter(read_nb(p))
            except Exception: meta = {}
        else:
            try: meta, _ = frontmatter(txt)
            except Exception: meta = {}
        if (m := meta.get('module')) and m in mod_names: covered.setdefault(m, rel)
    return covered, existing_stems


def _mod_src(pkg_path: Path, pkg_name: str, mod_nm: str) -> Path:
    if mod_nm == pkg_name: return pkg_path/'__init__.py'
    rel = pkg_path.joinpath(*mod_nm[len(pkg_name)+1:].split('.'))
    return rel/'__init__.py' if (rel/'__init__.py').is_file() else rel.with_suffix('.py')


def _publish_meta(src: str) -> dict | None:
    if _is_autogenerated(src): return None
    try: tree = ast.parse(src)
    except SyntaxError: return None
    if not (ast.get_docstring(tree) or '').strip(): return None
    meta = py_frontmatter(src)
    if not meta or ('publish' in meta and not str2bool(meta['publish'])): return None
    return meta


def _py_rel_md(pkg_name: str, mod_nm: str, meta: dict, api_dir: str) -> Path:
    if (p := meta.get('path')) not in (None, ''):
        rel = Path(str(p).strip('/'))
        if rel.suffix in ('.html', '.htm'): return rel.with_suffix('.md')
        return rel if rel.suffix == '.md' else rel.with_name(rel.name + '.md')
    parts = [pkg_name] if mod_nm == pkg_name else mod_nm[len(pkg_name)+1:].split('.')
    d = meta['dir'] if 'dir' in meta else api_dir
    d = '' if d is None else str(d).strip('/')
    return (Path(d, *parts) if d and d != '.' else Path(*parts)).with_suffix('.md')


def _module_spec(m, pkg_path, api_dir, existing_stems, excl):
    py = _mod_src(pkg_path, pkg_path.name, m)
    if not py.is_file(): return
    try:
        src = py.read_text(encoding='utf-8')
        meta = _publish_meta(src)
    except Exception: return
    if meta is None: return
    rel = _py_rel_md(pkg_path.name, m, meta, api_dir)
    if (rel.parent, page_nm(rel)) in existing_stems or rel.as_posix() in excl or excl.intersection(rel.parts[:-1]): return
    fm, _ = _py_page_meta(m, py, src, meta)
    return m, py, rel, fm


def py_page_specs(
    root: str | Path, # Project root directory
    pkg_path: str | Path = None, # Package directory (inferred from `pyproject.toml` when omitted)
    docs_dir: str | Path = None, # Docs or notebooks directory to check for existing/covered pages
    excl: set | list = (), # Relative paths or directory names to exclude
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    api_dir: str = None, # Default directory for `.py` pages (`""` for root; defaults to `api-dir` config or `"api"`)
) -> tuple[list, dict, dict]: # `(specs, mod_pages, mod_urls)`, with `(module, py_path, md_path, frontmatter)` per spec
    "Discover uncovered and covered `.py` modules and their page frontmatter via AST without importing package code."
    root = Path(root).expanduser().resolve()
    if data is None: data = (root/'pyproject.toml').read_toml() if (root/'pyproject.toml').is_file() else {}
    if pkg_path is None:
        try: pkg_path = find_pkg_path(root, data)
        except FileNotFoundError: return [], {}, {}
    pkg_path = Path(pkg_path).expanduser().resolve()
    if not pkg_path.is_dir(): return [], {}, {}
    ddir = Path(docs_dir).expanduser().resolve() if docs_dir else None
    excl = set(L(excl))
    pkg_name = pkg_path.name
    _, submods = pkg_mods(pkg_path, pkg_name)
    cands = ([pkg_name] if has_public_api(pkg_path/'__init__.py') else []) + list(submods)
    covered, existing_stems = _covered_mods(ddir, set(cands))
    skills = {v.split(':')[0] for v in (nested_idx(data, 'project', 'entry-points', 'pyskills') or {}).values()}
    if api_dir is None: api_dir = read_ship_cfg(root, data)[0].get('api_dir', 'api')
    skip = covered.keys() | (skills - {pkg_name})
    specs = [s for m in cands if m not in skip and (s := _module_spec(m, pkg_path, api_dir, existing_stems, excl))]
    specs.sort(key=lambda s: (_order_tuple(s[3].get('order'), float('inf')), s[0]))
    destinations = {m: (rel.with_name(f'{page_nm(rel)}.md'), py) for m,py,rel,_ in specs}
    for m, rel in covered.items():
        if rel.as_posix() in excl: continue
        py = _mod_src(pkg_path, pkg_name, m)
        if py.is_file(): destinations[m] = rel.with_suffix('.md'), py
    pages = {m: (rel.with_suffix('.html').as_posix(), py.relative_to(root).as_posix()) for m,(rel,py) in destinations.items()}
    urls = {m: rel.as_posix() for m,(rel,_) in destinations.items()}
    return specs, pages, urls
