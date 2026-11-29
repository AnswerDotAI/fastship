r"""Pure-Markdown Quarto site generation, live preview, and `llms.txt` refresh for `fastship` projects.

`ship_docs` and `ship_preview` build Quarto documentation websites (HTML, `.html.md`, and `llms.txt`) from `README.md`, optional `docs/*.md` guides, public package modules, and `pkg/skill.py` without running Jupyter. In `[tool.nbdev]` projects, both delegate to `nbdev-docs` and `nbdev-preview`.

```bash
ship-docs
ship-docs --out _site
ship-preview --port 4200
ship-llms
```

Public `.py` modules (excluding `skill.py`, `guidance.py`, `_*.py`, and modules already covered by a hand-written page under `docs/`) become API pages under `docs/api/` automatically in source definition order. Add `# - order: 1` or `# - title: My Title` comment lines right after a module docstring to control page ordering and titles, and use top-level string literals for Markdown sections. Embed individual symbols or whole modules in hand-written `docs/*.md` files with `{{< doc sym >}}` shortcodes (set `module: mypkg.core` in YAML frontmatter to omit the module prefix). Run `ship-pages` (in `fastship.release`) once to add `.github/workflows/docs.yml`, set `[project.urls].Documentation`, and enable GitHub Pages workflow builds. Commands raise `CliError` when `quarto` or `nbdev` is missing or a render fails, and `FileNotFoundError` when no `pyproject.toml` is found.
"""
# - order: 2
# - title: Documentation sites

__all__ = ["ship_docs", "ship_preview", "ship_llms", "refresh_llms", "docs_base_url"]

import json, shutil, subprocess, sys, tempfile, threading
from urllib.parse import urlsplit

from fastcore.all import *  # Path, L, re, frontmatter, md_blocks, nested_idx, call_parse, CliError, repo_details, write_if_changed, globtastic
from fastcore.project import find_pyproject, project_root
from pyskills.core import clear_mod, has_public_api, pkg_mods
from pyskills.docs import DocLookup, doc_meta, docs_tree, expand_docs, mod_page, mod_syms, to_sidebar, write_modidx
from pyskills.llms import pkg_llms, update_llms_txt
from fastship.config import branch, find_pkg_path, gh_url, is_nbdev, pages_url, parse_repo, ship_cfg

_DOC_SC_RE = re.compile(r"\{\{<\s*doc\s+([\w.]+)(?:\s+level=\d+)?\s*>\}\}")


def _urls(data: dict) -> dict[str, str]:
    return {k.lower(): v.strip() for k, v in (nested_idx(data, "project", "urls") or {}).items() if isinstance(v, str)}


def _repo_slug(root: Path, data: dict) -> tuple[str | None, str | None]:
    urls = _urls(data)
    for k in ("repository", "source", "homepage"):
        if "github.com/" in (u := urls.get(k, "")):
            try:
                if all(slug := repo_details(u.rstrip("/"))): return tuple(slug)
            except Exception: pass
    return parse_repo(path=root)


def _doc_url(rel: Path) -> str: return (Path("docs")/rel).with_suffix(".html.md").as_posix()


def _doc_files(docs_dir: Path) -> list[Path]:
    return globtastic(docs_dir, skip_folder_re=r"^[_.]", skip_file_re=r"^(?:[_.]|sidebar\.yml$|llms.*\.txt$)").map(Path) if docs_dir.is_dir() else []


def _covered_mods(docs_dir: Path, mod_names: set[str]) -> tuple[dict[str, Path], set[Path]]:
    covered, rels = {}, set()
    for p in _doc_files(docs_dir):
        rel = p.relative_to(docs_dir)
        rels.add(rel)
        if p.suffix not in (".md", ".qmd"): continue
        txt = p.read_text(encoding="utf-8")
        try: meta, body = frontmatter(txt)
        except Exception: meta, body = {}, txt
        if (m := meta.get("module")) and m in mod_names: covered.setdefault(m, rel)
        plain = "\n".join(l for b in md_blocks(body) if b.kind != "fence" for l in b.lines)
        for m in _DOC_SC_RE.findall(plain):
            if m in mod_names: covered.setdefault(m, rel)
    return covered, rels


def _mod_src(pkg_path: Path, pkg_name: str, mod_nm: str) -> Path:
    if mod_nm == pkg_name: return pkg_path/"__init__.py"
    rel = pkg_path.joinpath(*mod_nm[len(pkg_name)+1:].split("."))
    return rel/"__init__.py" if (rel/"__init__.py").is_file() else rel.with_suffix(".py")


def _project_mods(root: Path, pkg_path: Path | None, excl: set = ()) -> tuple[list, dict[str, tuple[str, str]]]:
    if not pkg_path or not pkg_path.is_dir(): return [], {}
    pkg_name = pkg_path.name
    _, submods = pkg_mods(pkg_path, pkg_name)
    cands = ([pkg_name] if has_public_api(pkg_path/"__init__.py") else []) + list(submods)
    covered, existing = _covered_mods(root/"docs", set(cands))
    auto = []
    for m in cands:
        if m in covered: continue
        rel_parts = [pkg_name] if m == pkg_name else m[len(pkg_name)+1:].split(".")
        rel_md = Path("api", *rel_parts).with_suffix(".md")
        if rel_md in existing or rel_md.with_suffix(".qmd") in existing: continue
        if "api" in excl or rel_md.as_posix() in excl: continue
        py = _mod_src(pkg_path, pkg_name, m)
        if py.is_file(): auto.append((m, py, rel_md))
    auto.sort(key=lambda x: (doc_meta(x[1])[2], x[1].name))
    pages = {m: ((Path("docs")/rel).with_suffix(".html").as_posix(), py.relative_to(root).as_posix()) for m, py, rel in auto}
    for m, rel in covered.items():
        if rel.as_posix() in excl: continue
        py = _mod_src(pkg_path, pkg_name, m)
        if py.is_file(): pages.setdefault(m, ((Path("docs")/rel).with_suffix(".html").as_posix(), py.relative_to(root).as_posix()))
    return auto, pages


def _mod_urls(auto) -> dict[str, str]: return {m: _doc_url(rel) for m, _, rel in auto}


def _modidx_settings(root: Path, data: dict, pkg_path: Path) -> dict:
    site = docs_base_url(root, data)
    u = urlsplit(site) if site else None
    owner, repo = _repo_slug(root, data)
    s = {"branch": branch(ship_cfg(data)), "lib_path": pkg_path.relative_to(root).as_posix()}
    if owner and repo: s["git_url"] = gh_url(owner, repo)
    if u and u.scheme and u.netloc:
        s["doc_host"] = f"{u.scheme}://{u.netloc}"
        s["doc_baseurl"] = u.path.rstrip("/") or "/"
    return s


def _llms_docs(root: Path, data: dict, pkg_path: Path | None) -> tuple[dict[str, str], dict, dict[str, tuple[str, str]]]:
    excl = set(L(nested_idx(data, "tool", "docs", "exclude")))
    auto, mod_pages = _project_mods(root, pkg_path, excl=excl)
    mod_urls = _mod_urls(auto)
    tree = docs_tree(root, root/"docs", mod_urls=mod_urls, url_fn=_doc_url)
    if auto:
        mods = [m for m, _, _ in auto]
        if "API" not in tree: tree["API"] = mods
        elif isinstance(tree["API"], list): tree["API"] = [*tree["API"], *[m for m in mods if m not in tree["API"]]]
        elif isinstance(tree["API"], dict):
            its = tree["API"].get("items", [])
            tree["API"]["items"] = [*its, *[m for m in mods if m not in its]]
    return mod_urls, tree, mod_pages


def _linkify_md(txt: str, lookup: DocLookup | None, rel_to: str | None) -> str:
    if not lookup: return txt
    _, body = frontmatter(txt)
    pre = txt[:len(txt) - len(body)]
    return pre + lookup.linkify(body, rel_to=rel_to)


def _write_md(src: Path, dst: Path, lookup: DocLookup | None = None, rel_to: str | None = None):
    txt = src.read_text(encoding="utf-8")
    if "{{<" in txt: txt = expand_docs(txt)
    write_if_changed(dst, _linkify_md(txt, lookup, rel_to))


def _sync_docs(docs_dir: Path, dst_root: Path, auto=(), lookup: DocLookup | None = None):
    keep = set()
    for src in _doc_files(docs_dir):
        rel = src.relative_to(docs_dir)
        dst = dst_root/rel
        keep.add(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix in (".md", ".qmd"): _write_md(src, dst, lookup=lookup, rel_to=(Path("docs")/rel).as_posix())
        elif not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime: shutil.copy2(src, dst)
    if auto:
        api_idx = dst_root/"api"/"index.md"
        if not (docs_dir/"api"/"index.md").is_file() and not (docs_dir/"api"/"index.qmd").is_file():
            api_idx.parent.mkdir(parents=True, exist_ok=True)
            write_if_changed(api_idx, "---\ntitle: API\n---\n")
            keep.add(api_idx)
        for mod_nm, py, rel in auto:
            dst = dst_root/rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            write_if_changed(dst, _linkify_md(mod_page(mod_nm, path=py), lookup, (Path("docs")/rel).as_posix()))
            keep.add(dst)
    if dst_root.is_dir():
        for p in sorted(dst_root.rglob("*"), reverse=True):
            if p.is_file() and p not in keep: p.unlink()
            elif p.is_dir() and not any(p.iterdir()): p.rmdir()


def _stage_project(root: Path, data: dict, pkg_path: Path | None, stage: Path) -> Path:
    proj_name, desc = nested_idx(data, "project", "name") or root.name, nested_idx(data, "project", "description") or ""
    site_url = docs_base_url(root, data)
    owner, repo = _repo_slug(root, data)
    repo_url = gh_url(owner, repo) if owner and repo else ""
    excl = set(L(nested_idx(data, "tool", "docs", "exclude")))
    auto, mod_pages = _project_mods(root, pkg_path, excl=excl)
    extra = mod_syms(mod_pages)
    lookup = DocLookup(strip_libs=(pkg_path.name,) if pkg_path else (), extra=extra)
    if (readme := root/"README.md").is_file(): _write_md(readme, stage/"index.md", lookup=lookup, rel_to="index.md")
    else: write_if_changed(stage/"index.md", f"# {proj_name}\n\n{desc}\n")

    _sync_docs(root/"docs", stage_docs := stage/"docs", auto, lookup=lookup)
    mod_urls = _mod_urls(auto)
    sd = stage_docs if stage_docs.is_dir() else None

    if pkg_path is not None and (pkg_path/"skill.py").exists():
        tree = docs_tree(root, sd, mod_urls=mod_urls, url_fn=_doc_url)
        txt, comps = pkg_llms(pkg_path, base_url=site_url, mod_urls=mod_urls, docs=tree)
        if txt: write_if_changed(stage/"llms.txt", txt)
        for nm, body in comps.items(): write_if_changed(stage/nm, body)
    elif (llms := root/"llms.txt").is_file(): write_if_changed(stage/"llms.txt", llms.read_text(encoding="utf-8"))

    sidebar = to_sidebar(root, sd, prefix="docs/")
    if not any(it == "index.md" or (isinstance(it, dict) and it.get("href") == "index.md") for it in sidebar):
        sidebar.insert(0, {"href": "index.md", "text": "Overview"})
    website = {"title": proj_name, "twitter-card": True, "open-graph": True,
        "navbar": {"background": "primary", "search": True}, "sidebar": {"style": "floating", "contents": sidebar}}
    if desc: website["description"] = desc
    if site_url: website["site-url"] = site_url.rstrip("/")
    if repo_url: website |= {"repo-url": repo_url, "repo-branch": branch(ship_cfg(data)), "repo-actions": ["issue"]}
    cfg = {"project": {"type": "website", "output-dir": "_docs", "resources": ["llms*.txt"]},
        "format": {"html": {"theme": "cosmo", "toc": True}, "commonmark": {"output-ext": "html.md", "wrap": "preserve"}},
        "format-links": ["html", {"format": "commonmark", "text": "Markdown"}], "website": website}
    write_if_changed(stage/"_quarto.yml", json.dumps(cfg, indent=2) + "\n")
    return stage


def _watch_state(root: Path, pkg_path: Path | None) -> tuple[dict[Path, int], dict[Path, int]]:
    docs = {p: p.stat().st_mtime_ns for p in (root/"README.md", root/"pyproject.toml", root/"llms.txt") if p.is_file()}
    docs |= {p: p.stat().st_mtime_ns for p in _doc_files(root/"docs")}
    pys = {p: p.stat().st_mtime_ns for p in globtastic(pkg_path, file_glob="*.py", skip_folder_re=r"^__pycache__$").map(Path)} if pkg_path and pkg_path.is_dir() else {}
    return docs, pys


def _nbdev_quarto(data: dict):
    if not is_nbdev(data): return None
    try: import nbdev.quarto
    except ImportError: raise CliError("nbdev is required for `[tool.nbdev]` projects (install `nbdev` or `fastship[all]`)")
    return nbdev.quarto


def _prepare_docs(root: Path, data: dict) -> Path | None:
    if not shutil.which("quarto"): raise CliError("quarto is not installed (see https://quarto.org)")
    try: return find_pkg_path(root, data) if data else None
    except FileNotFoundError: return None


@call_parse
def ship_docs(
    path: str = None,   # Project directory (defaults to nearest `pyproject.toml` or current directory)
    out: str = "_docs", # Output directory for rendered site (relative to project root unless absolute)
) -> None:
    r"""Build a Quarto documentation website with HTML, `.html.md` pages, and `llms.txt`.

    Stages `README.md` as `index.md`, syncs and expands `{{< doc ... >}}` shortcodes in `docs/`, generates API pages under `docs/api/` for uncovered public modules, renders `llms.txt` when `pkg/skill.py` exists, and runs `quarto render` into `out` (replacing any existing directory). Delegates `[tool.nbdev]` projects to `nbdev-docs` (`out` is ignored in favor of nbdev's configured `doc_path`).

    ```bash
    ship-docs
    ship-docs --out _site
    ```
    """
    root, data, _ = project_root(path)
    if nbq := _nbdev_quarto(data): return nbq.nbdev_docs(path=path or str(root))
    pkg_path = _prepare_docs(root, data)
    out_dir = Path(out).expanduser()
    if not out_dir.is_absolute(): out_dir = root/out_dir
    with tempfile.TemporaryDirectory(prefix="fastship-docs-") as td:
        stage = _stage_project(root, data, pkg_path, Path(td))
        cmd = ["quarto", "render", "--output-dir", "_docs"]
        r = subprocess.run(cmd, cwd=stage)
        if r.returncode != 0: raise CliError(f"{' '.join(cmd)} failed with exit code {r.returncode}")
        if out_dir.exists(): shutil.rmtree(out_dir)
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(stage/"_docs"), str(out_dir))
        print(f"Docs built: {out_dir}")


@call_parse
def ship_preview(
    path: str = None,         # Project directory (defaults to nearest `pyproject.toml` or current directory)
    port: int = None,         # Port to serve preview on
    host: str = None,         # Host interface to bind preview server to
    no_browser: bool = False, # Do not open a browser automatically
) -> None:
    r"""Serve a live Quarto preview and re-stage automatically when files change.

    Stages the project into a temporary directory, starts `quarto preview`, and polls `README.md`, `pyproject.toml`, `llms.txt`, `docs/`, and package `.py` files every 0.5 seconds. When `.py` files change, cached package modules are cleared so edited docstrings and docments reload live. Delegates `[tool.nbdev]` projects to `nbdev-preview`.

    ```bash
    ship-preview
    ship-preview --port 4200 --no-browser
    ```
    """
    root, data, _ = project_root(path)
    if nbq := _nbdev_quarto(data): return nbq.nbdev_preview(path=path or str(root), port=port, host=host, no_browser=no_browser)
    pkg_path = _prepare_docs(root, data)
    with tempfile.TemporaryDirectory(prefix="fastship-docs-") as td:
        stage = _stage_project(root, data, pkg_path, Path(td))
        stop = threading.Event()
        def _watch():
            prev = _watch_state(root, pkg_path)
            while not stop.wait(0.5):
                try:
                    cur = _watch_state(root, pkg_path)
                    if cur == prev: continue
                    if cur[1] != prev[1] and pkg_path: clear_mod(pkg_path.name)
                    _, cur_data, _ = project_root(root)
                    _stage_project(root, cur_data, pkg_path, stage)
                    prev = cur
                except Exception as e: print(f"ship-preview watch error: {e}", file=sys.stderr)
        threading.Thread(target=_watch, daemon=True).start()
        cmd = ["quarto", "preview"] + (["--port", str(port)] if port else []) + (["--host", host] if host else []) + (["--no-browser"] if no_browser else [])
        try:
            r = subprocess.run(cmd, cwd=stage)
            if r.returncode not in (0, 130, -2): raise CliError(f"{' '.join(cmd)} failed with exit code {r.returncode}")
        except KeyboardInterrupt: pass
        finally: stop.set()


@call_parse
def ship_llms(
    path: str = None,     # Project directory (defaults to nearest `pyproject.toml`)
    base_url: str = None, # Fallback base URL when `skill.py` omits `__base_url__`
) -> None:
    r"""Generate or refresh repo-root `llms.txt` from `pkg/skill.py` for non-nbdev projects.

    CLI wrapper around `refresh_llms`. Skips `[tool.nbdev]` projects (where `nbdev-export` owns `nbs/llms.txt`) and never overwrites a hand-written `llms.txt` lacking a generator comment.

    ```bash
    ship-llms
    ship-llms --base-url https://example.com/docs/
    ```
    """
    pyproj = find_pyproject(path)
    refresh_llms(pyproj.parent, pyproj.read_toml(), base_url=base_url)


def refresh_llms(
    root: Path,           # Project root directory containing `pyproject.toml`
    data: dict,           # Parsed `pyproject.toml` mapping
    base_url: str = None, # Override published docs base URL (defaults to `docs_base_url` when a docs workflow exists)
) -> list[Path]: # Paths written or removed (empty when unchanged or skipped)
    r"""Generate or refresh repo-root `llms.txt`, `llms-*.txt` companions, and `pkg/_modidx.py`.

    Returns `[]` for `[tool.nbdev]` projects. When `.github/workflows/docs.yml` (or `docs.yaml`) exists, links `llms.txt` to published `docs/` and `docs/api/` `.html.md` pages, syncs non-module doc links into `pkg/_modidx.py` (`docs = ...`), and writes the public symbol index `d = ...` in `pkg/_modidx.py`. Preserves hand-written `llms.txt` files lacking a generator comment.
    """
    if is_nbdev(data): return []
    try: target = find_pkg_path(root, data)
    except FileNotFoundError: target = root
    pkg_path = target if target != root else None
    wfs = Path(root)/".github"/"workflows"
    has_docs = (wfs/"docs.yml").exists() or (wfs/"docs.yaml").exists()
    mod_pages = {}
    if has_docs:
        mod_urls, tree, mod_pages = _llms_docs(root, data, pkg_path)
        kw = dict(base_url=docs_base_url(root, data), mod_urls=mod_urls, docs=tree)
    else: kw = {}
    if base_url is not None: kw["base_url"] = base_url
    changed = update_llms_txt(target, fn=Path(root)/"llms.txt", **kw)
    if has_docs and pkg_path and (idx := write_modidx(pkg_path, mod_syms(mod_pages), _modidx_settings(root, data, pkg_path))) and idx not in changed:
        changed.append(idx)
    return changed


def docs_base_url(
    root: Path, # Project root directory (used for git remote fallback)
    data: dict, # Parsed `pyproject.toml` mapping
) -> str: # Published docs base URL ending with `/`, or `""` when unresolved
    r"""Return the published docs base URL ending with `/`, or `""` when unknown.

    Reads `[project.urls].Documentation` first (case-insensitive). Otherwise extracts an `owner/repo` slug from `[project.urls]` (`Repository`, `Source`, `Homepage`) or the local git `origin` remote and returns `https://{owner}.github.io/{repo}/`.
    """
    if doc := _urls(data).get("documentation"): return doc.rstrip("/") + "/"
    owner, repo = _repo_slug(root, data)
    return pages_url(owner, repo) if owner and repo else ""
