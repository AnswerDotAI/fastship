"Quarto site generator and `llms.txt` helper for `fastship` projects (delegates `[tool.nbdev]` docs to `nbdev`)."

__all__ = ["docs_base_url", "refresh_llms", "ship_llms", "ship_docs", "ship_preview"]

import json, shutil, subprocess, sys, tempfile, threading

from fastcore.all import *  # Path, nested_idx, call_parse, CliError, repo_details, write_if_changed, globtastic
from fastcore.project import find_pyproject, project_root
from pyskills.core import clear_mod
from pyskills.docs import docs_tree, expand_docs, to_sidebar
from pyskills.llms import pkg_llms, update_llms_txt
from fastship.config import branch, find_pkg_path, gh_url, is_nbdev, pages_url, parse_repo, ship_cfg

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


def docs_base_url(root: Path, data: dict) -> str:
    "Published docs base URL (ending with `/`): `[project.urls].Documentation` else GitHub Pages URL."
    if doc := _urls(data).get("documentation"): return doc.rstrip("/") + "/"
    owner, repo = _repo_slug(root, data)
    return pages_url(owner, repo) if owner and repo else ""


def _docs_tree(root: Path) -> dict:
    return docs_tree(root, root/"docs", url_fn=lambda rel: (Path("docs")/rel).with_suffix(".html.md").as_posix())


def refresh_llms(root: Path, data: dict, base_url: str = None) -> list[Path]:
    "Generate or refresh repo-root `llms.txt` from `pkg/skill.py` for non-nbdev repos; return changed paths."
    if is_nbdev(data): return []
    try: target = find_pkg_path(root, data)
    except FileNotFoundError: target = root
    wfs = Path(root)/".github"/"workflows"
    kw = dict(base_url=docs_base_url(root, data), docs=_docs_tree(root)) if (wfs/"docs.yml").exists() or (wfs/"docs.yaml").exists() else {}
    if base_url is not None: kw["base_url"] = base_url
    return update_llms_txt(target, fn=Path(root)/"llms.txt", **kw)


@call_parse
def ship_llms(
    path: str = None,     # Project directory (defaults to nearest pyproject.toml)
    base_url: str = None, # Fallback base URL when skill.py omits __base_url__
):
    "Generate repo-root `llms.txt` from `pkg/skill.py` for non-nbdev projects."
    pyproj = find_pyproject(path)
    refresh_llms(pyproj.parent, pyproj.read_toml(), base_url=base_url)


def _write_md(src: Path, dst: Path):
    txt = src.read_text(encoding="utf-8")
    if "{{<" in txt: txt = expand_docs(txt)
    write_if_changed(dst, txt)


def _doc_files(docs_dir: Path) -> list[Path]:
    return globtastic(docs_dir, skip_folder_re=r"^[_.]", skip_file_re=r"^(?:[_.]|sidebar\.yml$|llms.*\.txt$)").map(Path) if docs_dir.is_dir() else []


def _sync_docs(docs_dir: Path, dst_root: Path):
    keep = set()
    for src in _doc_files(docs_dir):
        dst = dst_root/src.relative_to(docs_dir)
        keep.add(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix in (".md", ".qmd"): _write_md(src, dst)
        elif not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime: shutil.copy2(src, dst)
    if dst_root.is_dir():
        for p in sorted(dst_root.rglob("*"), reverse=True):
            if p.is_file() and p not in keep: p.unlink()
            elif p.is_dir() and not any(p.iterdir()): p.rmdir()


def _stage_project(root: Path, data: dict, pkg_path: Path | None, stage: Path) -> Path:
    proj_name, desc = nested_idx(data, "project", "name") or root.name, nested_idx(data, "project", "description") or ""
    site_url = docs_base_url(root, data)
    owner, repo = _repo_slug(root, data)
    repo_url = gh_url(owner, repo) if owner and repo else ""
    if (readme := root/"README.md").is_file(): _write_md(readme, stage/"index.md")
    else: write_if_changed(stage/"index.md", f"# {proj_name}\n\n{desc}\n")
    _sync_docs(docs_dir := root/"docs", stage/"docs")

    if pkg_path is not None and (pkg_path/"skill.py").exists():
        txt, comps = pkg_llms(pkg_path, base_url=site_url, docs=_docs_tree(root))
        if txt: write_if_changed(stage/"llms.txt", txt)
        for nm, body in comps.items(): write_if_changed(stage/nm, body)
    elif (llms := root/"llms.txt").is_file(): write_if_changed(stage/"llms.txt", llms.read_text(encoding="utf-8"))

    sidebar = to_sidebar(root, docs_dir if docs_dir.is_dir() else None, prefix="docs/")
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
    path: str = None,   # Project directory (defaults to nearest pyproject.toml or current directory)
    out: str = "_docs", # Output directory for rendered site (relative to project root unless absolute)
):
    "Build a Quarto website (HTML + `.html.md` + `llms.txt`), delegating `[tool.nbdev]` projects to `nbdev-docs`."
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
    path: str = None,         # Project directory (defaults to nearest pyproject.toml or current directory)
    port: int = None,         # Port to serve preview on
    host: str = None,         # Host interface to bind preview server to
    no_browser: bool = False, # Do not open a browser automatically
):
    "Preview docs locally with `quarto preview` (re-staging on file changes), delegating `[tool.nbdev]` projects to `nbdev-preview`."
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
