"""Project detection, unified TOML configuration, version bumping, and package metadata helpers for `fastship`.

Configure `fastship` in either `ship.toml` at the project root or `[tool.fastship]` inside `pyproject.toml` (never both; optional when defaults suffice). Packaging metadata (`name`, `version`, `description`, `authors`, `urls`, `entry-points`) is read directly from native manifests (`pyproject.toml`, `Cargo.toml`, `package.json`) and git remotes without duplication.

Use `ship-bump` from the command line or `ship_bump` in Python to increment semantic versions (`X.Y.Z`) or `.postN` suffixes in `Cargo.toml`, `package.json`, or `pyproject.toml`, syncing any `version-files` in the same step.

New Python and Zig projects store their version in `[project].version`. Fastship still bumps older setuptools projects that read `__version__` from `__init__.py`, but this convention is deprecated. Run `ship-clean --static-version` to move the current version to `pyproject.toml` without bumping it. Replace uses of `pkg.__version__` with `importlib.metadata.version("distribution-name")`.

```bash
ship-bump                  # bump patch (or .postN when present)
ship-bump --part 1         # bump minor and drop any .postN suffix
ship-bump --part 2 --unbump
```
"""
# - order: 1
# - title: Configuration and version bumping

__all__ = [
    "CFG_FILE", "PYPROJ", "INIT_PY", "DEFAULT_LABEL_GROUPS", "SHIP_DEFAULTS",
    "NB_KEYS", "RELEASE_KEYS", "SHIP_KEYS",
    "snake_keys", "parse_ship_cfg", "read_ship_cfg", "ship_cfg",
    "find_project", "project_type", "ship_src_dir", "find_pkg_path", "gh_only", "is_maturin_project",
    "ShipConfig", "get_config", "version_source", "bump_cfg", "ship_bump", "version_copies", "write_npm_version",
    "branch", "parse_repo", "repo_slug", "repo_branch", "repo_blob_base", "git_cmd",
    "gh_url", "pages_url", "docs_base_url", "modidx_settings", "project_defaults", "toml_set",
    "page_nm", "create_output", "show_src", "nbpath2html", "nbpath2docurl",
    "is_export_call", "update_init_mdoc", "import_obj", "write_cells",
]

from collections.abc import Callable
import ast, importlib, json, re, shlex, sys, subprocess, tomllib
import tomlkit
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse, urlsplit

from fastcore.all import *  # Path, nested_idx, partial, run, repo_details, call_parse, CliError, write_if_changed
from fastcore.nbio import is_export_call, read_nb
from fastcore.project import *
from fastcore.project import find_pkg_path as _fc_find_pkg_path
from fastcore.pyparse import parse_py

CFG_FILE = "ship.toml"
PYPROJ = "pyproject.toml"
INIT_PY = "__init__.py"
DEFAULT_LABEL_GROUPS = dict(breaking="Breaking Changes", enhancement="New Features", bug="Bug Fixes")
_MARKER_TYPES = {PYPROJ: "py", "package.json": "npm", "Cargo.toml": "crate", CFG_FILE: "site"}
_RE_PREFIX = re.compile(r"^(\d+)([a-zA-Z0-9]*)_")
_RE_ORDER = re.compile(r"^(\d+)([a-zA-Z][a-zA-Z0-9]*)$")

SHIP_DEFAULTS = dict(output="_docs", tst_flags="notest", recursive=True, readme_nb="index.ipynb",
    contributing_nb="contributing.ipynb", clean_ids=True, clear_all=False, jupyter_hooks=False, branch="main",
    doc_procs=[], export_procs=[], pre_docs=[], post_docs=[], to_meta=[], exec_all=False, test_use_ipython=False,
    cell_timeout=600, wheel_only=False, changelog_file="CHANGELOG.md", version_files=[], api_dir="api")

NB_KEYS = {"ship_path", "lib_path", "recursive", "tst_flags", "clean_ids", "clear_all", "to_meta",
    "allowed_metadata_keys", "allowed_cell_metadata_keys", "jupyter_hooks", "doc_procs", "export_procs",
    "pre_docs", "post_docs", "exec_all", "test_use_ipython", "cell_timeout", "cell_timing_min", "test_setup",
    "strip_libs", "readme_nb", "contributing_nb", "strip_magics", "llms_exclude", "llms_extra", "api_dir"}
RELEASE_KEYS = {"branch", "version_files", "wheel_only", "release", "changelog_file", "rs"}
SHIP_KEYS = NB_KEYS | RELEASE_KEYS


def snake_keys(o):
    "Return `o` with every `-` in dict keys replaced by `_`, recursively."
    if isinstance(o, dict): return {k.replace("-", "_") if isinstance(k, str) else k: snake_keys(v) for k, v in o.items()}
    if isinstance(o, list): return [snake_keys(v) for v in o]
    return o

def parse_ship_cfg(
    text: str, # TOML configuration text
    root: str | Path = ".", # Base directory for resolving relative `output`
    path: str | Path = CFG_FILE, # Path shown in error messages
) -> dict: # Snake-case settings dict with resolved `output` when set
    "Parse `ship.toml` TOML `text` into snake-case settings with an absolute `output` path; empty text gives `{}`."
    res = tomllib.loads(text) if text.strip() else {}
    if not isinstance(res, dict): raise ValueError(f"{path} must contain a TOML table")
    res = snake_keys(res)
    if out := res.get("output"): res["output"] = (Path(root).expanduser() / Path(out).expanduser()).resolve()
    return res


def read_ship_cfg(
    root: str | Path, # Project or site root directory
    data: dict = None, # Optional parsed `pyproject.toml` dict (read from `root/pyproject.toml` when None)
) -> tuple[dict, Path | None]: # `(settings_dict, config_file_path)`
    "Read fastship settings from `root/ship.toml` or `[tool.fastship]` in `root/pyproject.toml`, erroring if both exist."
    root = Path(root).expanduser().resolve()
    pyproj = root / PYPROJ
    if data is None and pyproj.is_file(): data = pyproj.read_toml()
    st = root / CFG_FILE
    fs = ((data or {}).get("tool") or {}).get("fastship")
    if st.is_file() and fs is not None: raise ValueError(f"Configure fastship in either {st} or [tool.fastship] in {pyproj}, not both")
    if st.is_file(): return parse_ship_cfg(st.read_text(encoding="utf-8"), root, st), st
    if fs is not None:
        res = snake_keys(dict(fs))
        if out := res.get("output"): res["output"] = (root / Path(out).expanduser()).resolve()
        return res, (pyproj if pyproj.is_file() else None)
    return {}, None


def ship_cfg(
    data: dict, # Parsed `pyproject.toml` dict
    root: str | Path = None, # Optional project root to also check `ship.toml` with mutual-exclusion validation
) -> dict: # Normalized snake-case fastship settings dict
    "Return normalized fastship settings from `root/ship.toml` or `[tool.fastship]` in `data`."
    if root is not None: return read_ship_cfg(root, data)[0]
    return snake_keys(nested_idx(data or {}, "tool", "fastship") or {})


def _version_files(root: Path, ship: dict) -> list[Path]:
    "Synchronized version copies from `version-files`, resolved against `root`."
    files = ship.get("version_files") or []
    if not isinstance(files, list) or not all(isinstance(o, str) for o in files):
        raise ValueError("fastship version-files must be a list of paths")
    return [root / o for o in files]


def _cargo_version_section(manifest: Path) -> str:
    "The version section in `Cargo.toml`: package, inherited workspace, or virtual workspace."
    data = manifest.read_toml()
    ver = (data.get("package") or {}).get("version")
    inherited = isinstance(ver, dict) and ver.get("workspace") is True
    virtual = "workspace" in data and "package" not in data
    return "workspace.package" if inherited or virtual else "package"


def _cargo_version(manifest: Path) -> str:
    "Read the version from `Cargo.toml`, following `version.workspace = true` to `[workspace.package]`."
    sec = _cargo_version_section(manifest)
    ver = nested_idx(manifest.read_toml(), *sec.split("."), "version")
    if not isinstance(ver, str) or not ver: raise ValueError(f"Could not find [{sec}].version in {manifest}")
    return ver


def _read_version(init_file: Path) -> str:
    if not init_file.exists(): raise FileNotFoundError(f"Missing {init_file}")
    if (v := read_version(init_file)) is None: raise ValueError(f'Could not find __version__ = "..." in {init_file}')
    return v


def _urls(data: dict) -> dict[str, str]:
    return {k.lower(): v.strip() for k, v in (nested_idx(data or {}, "project", "urls") or {}).items() if isinstance(v, str)}


"""## Configuration

Unified project configuration and orthogonal version resolution for Python, hybrid, Rust/maturin, crate, npm, and standalone site projects.
"""


@dataclass
class ShipConfig:
    "Unified configuration for Python, notebook, hybrid, Rust/maturin, crate, Zig, npm, GitHub-only, and standalone site projects."
    root: Path # Project root directory
    pyproject: Path | None # Resolved path to `pyproject.toml`, or `None` for non-Python projects
    data: dict # Parsed `pyproject.toml` dictionary (or `{}`)
    branch: str # Release git branch
    changelog_file: Path # Path to `CHANGELOG.md` (or configured `changelog-file`)
    version_files: list[Path] # Extra files from `version-files` updated on bump
    pkg: str | None # Package import directory name, or `None` for GitHub-only, non-Python, or site projects
    pkg_path: Path | None # Path to the package directory, or `None` when absent
    init_file: Path | None # Path to `pkg/__init__.py`, or `None` when absent
    wheel_only: bool # Whether `wheel-only` skips sdist builds
    ship: dict = field(default_factory=dict) # Normalized snake-case `ship.toml` / `[tool.fastship]` settings
    ship_file: Path | None = None # Resolved `ship.toml` or `pyproject.toml` providing fastship config
    ship_path: Path | None = None # Resolved content directory (`root/ship` by default, or configured `ship-path`)
    output: Path | None = None # Resolved site build output directory (defaults to `root/_docs`)
    lib_name: str = "" # Distribution or project name
    title: str = "" # Display title
    description: str = "" # Short project description
    keywords: list[str] = field(default_factory=list) # Project keywords
    min_python: str = "3.11" # Minimum Python version string
    author: str | None = None # Primary author name from package metadata
    author_email: str | None = None # Primary author email from package metadata
    git_url: str = "" # Repository URL (without trailing `/`)
    doc_url: str = "" # Published documentation URL
    user: str = "" # Repository owner/org
    repo: str = "" # Repository name
    doc_host: str = "" # Documentation scheme + host (e.g. `https://ship.fast.ai`)
    doc_baseurl: str = "/" # Documentation URL path prefix (e.g. `/` or `/fastship`)

    @property
    def config_path(self) -> Path: return self.root
    @property
    def config_file(self) -> Path: return self.ship_file or self.pyproject or (self.root / CFG_FILE)
    @property
    def lib_path(self) -> Path:
        if self.pkg_path is not None: return self.pkg_path
        lp = self.ship.get("lib_path") or norm_mod(self.lib_name or self.root.name)
        return (self.root / lp).resolve()
    @property
    def version(self) -> str:
        "Current version read fresh from the authoritative manifest (`Cargo.toml`, `package.json`, `[project].version`, or `__version__`)."
        try: return version_source(self)[0]
        except (FileNotFoundError, CliError): return "0.0.1"
    @property
    def gh_only(self) -> bool:
        "Return `True` when this project has no Python package and releases on GitHub only."
        return self.pkg is None
    @property
    def d(self) -> dict:
        return {**SHIP_DEFAULTS, **self.ship, "lib_name": self.lib_name, "title": self.title,
            "description": self.description, "keywords": self.keywords, "min_python": self.min_python,
            "author": self.author, "author_email": self.author_email, "git_url": self.git_url, "doc_url": self.doc_url,
            "user": self.user, "repo": self.repo, "doc_host": self.doc_host, "doc_baseurl": self.doc_baseurl,
            "branch": self.branch, "lib_path": self.lib_path, "ship_path": self.ship_path, "output": self.output}

    def get(self, k: str, default=None):
        if k in ("lib_path", "ship_path", "output"): return getattr(self, k)
        if k in self.ship: return self.ship[k]
        if k in SHIP_DEFAULTS: return SHIP_DEFAULTS[k]
        if k in self.__dataclass_fields__: return getattr(self, k)
        return default

    def path(self, k: str, default=None) -> Path | None:
        v = self.get(k, default)
        if v is None: return None
        return v if isinstance(v, Path) else (self.root / v).resolve()

    def __getitem__(self, k: str):
        if k in ("lib_path", "ship_path", "output") or k in self.__dataclass_fields__ or k in self.ship or k in SHIP_DEFAULTS:
            return self.get(k)
        raise KeyError(k)

    def __getattr__(self, k: str):
        if k in self.ship: return self.ship[k]
        if k in SHIP_DEFAULTS: return SHIP_DEFAULTS[k]
        raise AttributeError(k)


def _manifest_project(root, data):
    if proj := data.get("project"): return proj
    if (p := root/"Cargo.toml").is_file(): pkg = p.read_toml().get("package") or {}
    elif (p := root/"package.json").is_file(): pkg = p.read_json()
    else: return {}
    repo = pkg.get("repository")
    urls = dict(Repository=repo.get("url") if isinstance(repo, dict) else repo, Documentation=pkg.get("homepage"))
    return dict(name=pkg.get("name", ""), description=pkg.get("description", ""), urls={k:v for k,v in urls.items() if v})


def _manifest_meta(root: Path, data: dict, ship: dict) -> dict:
    proj = _manifest_project(root, data)
    lib_name = proj.get("name") or root.name
    auths = proj.get("authors") or [{}]
    a0 = auths[0] if isinstance(auths[0], dict) else {}
    manifest = {"project": proj}
    urls = _urls(manifest)
    owner, rnm = repo_slug(root, manifest)
    git_u = (urls.get("repository") or urls.get("source") or (gh_url(owner, rnm) if owner and rnm else "")).rstrip("/")
    doc_u = ship.get("site_url") or docs_base_url(root, manifest, ship=ship)
    u = urlparse(doc_u or "")
    doc_host = f"{u.scheme}://{u.netloc}" if u.scheme else ""
    doc_baseurl = u.path.rstrip("/") or "/"
    out = ship.get("output")
    output = out if isinstance(out, Path) else (root / (out or "_docs")).resolve()
    return dict(lib_name=lib_name, title=str(ship.get("title") or lib_name),
        description=str(ship.get("description") or proj.get("description") or ""),
        keywords=list(proj.get("keywords") or []), min_python=str(proj.get("requires-python") or ">=3.11").lstrip(">="),
        author=a0.get("name"), author_email=a0.get("email"),
        git_url=git_u, doc_url=doc_u, user=owner or "", repo=rnm or "",
        doc_host=doc_host, doc_baseurl=doc_baseurl, output=output)


def get_config(
    start: str | Path | None = None, # Starting file or directory (defaults to current working directory)
) -> ShipConfig:
    """Load unified `ShipConfig` from the nearest project or site marker (`pyproject.toml`, `package.json`, `Cargo.toml`, `ship.toml`).

    Reads fastship settings from either `ship.toml` or `[tool.fastship]` (erroring if both exist), infers packaging facts from native manifests and git remotes, and refuses uv workspace roots (`CliError`). Outside any project, returns a default `ShipConfig` rooted at `start`.
    """
    try: ftype, marker = find_project(Path(start) if start else None)
    except FileNotFoundError:
        root = Path(start or ".").expanduser().resolve()
        return ShipConfig(root=root, pyproject=None, data={}, branch=branch({}, path=root),
            changelog_file=root / "CHANGELOG.md", version_files=[], pkg=None, pkg_path=None, init_file=None,
            wheel_only=False, ship={}, ship_file=None, ship_path=ship_src_dir(root, {}, {}), **_manifest_meta(root, {}, {}))
    root = marker.parent
    pyproj = marker if ftype == "py" else None
    data = pyproj.read_toml() if pyproj else {}
    ship, ship_file = read_ship_cfg(root, data)
    if ship.get("release") not in (None, "tag"): raise ValueError('fastship release must be "tag" when set')
    pkg = pkg_path = init_file = None
    if pyproj is not None:
        if gh_only(root, data, ship):
            if is_uv_workspace(data): raise CliError(f"{pyproj} is a uv workspace root. It has no package to release.")
        else:
            try: pkg_path = find_pkg_path(root, data, ship)
            except FileNotFoundError:
                if lp := ship.get("lib_path") or norm_mod((data.get("project") or {}).get("name", "")): pkg_path = (root / lp).resolve()
                else: raise
            pkg, init_file = pkg_path.name, pkg_path / INIT_PY
    return ShipConfig(root=root, pyproject=pyproj, data=data, branch=branch(ship, path=root),
        changelog_file=root / ship.get("changelog_file", "CHANGELOG.md"), version_files=_version_files(root, ship),
        pkg=pkg, pkg_path=pkg_path, init_file=init_file, wheel_only=bool(ship.get("wheel_only", False)),
        ship=ship, ship_file=ship_file, ship_path=ship_src_dir(root, ship, data), **_manifest_meta(root, data, ship))


"## Version bumping"


def _cargo_manifest(cfg: ShipConfig) -> Path: return cfg.root / (nested_idx(cfg.ship, "rs", "manifest_path") or "Cargo.toml")


def version_source(cfg: ShipConfig) -> tuple[str, Callable]:
    "Resolve `(current_version, writer)` for `cfg` from Cargo TOML, `package.json`, static `[project].version`, or `__version__`."
    if cfg.pyproject and cfg.pyproject.is_file():
        data = cfg.pyproject.read_toml()
        if project_type(cfg.root, data) == "rust":
            proj = data.get("project") or {}
            if proj.get("version") is not None: raise ValueError(f"{cfg.pyproject} must use Cargo.toml for ship-rs versions; remove [project].version")
            dyn = proj.get("dynamic") or []
            if not isinstance(dyn, list) or "version" not in dyn: raise ValueError(f'{cfg.pyproject} must set [project].dynamic = ["version"] for ship-rs commands')
            mp = _cargo_manifest(cfg)
            return _cargo_version(mp), lambda v: toml_set(mp, _cargo_version_section(mp), {"version": v})
        if (v := nested_idx(data, "project", "version")) is not None:
            return v, lambda new: toml_set(cfg.pyproject, "project", {"version": new})
        if cfg.init_file is not None: return _read_version(cfg.init_file), partial(set_version, cfg.init_file)
        if (p := cfg.lib_path / INIT_PY).is_file(): return _read_version(p), partial(set_version, p)
    if (pj := cfg.root / "package.json").is_file():
        v = pj.read_json().get("version")
        if not v: raise ValueError(f"No version field found in {pj}")
        return v, partial(write_npm_version, pj)
    if (mp := _cargo_manifest(cfg)).is_file(): return _cargo_version(mp), lambda v: toml_set(mp, _cargo_version_section(mp), {"version": v})
    raise CliError(f"No package manifest found at {cfg.root}; nothing to bump.")


def _bump(old: str, write, version_files: list[Path] = (), part: int = None, unbump: bool = False) -> str:
    "Bump `old`, write the new version with `write`, and replace `old` in each of `version_files`, printing both versions."
    print(f"Old version: {old}")
    new = bump_version(old, part=part, unbump=unbump)
    copies = version_copies(old, version_files)
    write(new)
    for p, text in copies.items(): p.write_text(text.replace(old, new), encoding="utf-8")
    print(f"New version: {new}")
    return new


def _uses_init_version(cfg):
    if nested_idx(cfg.data, 'build-system', 'build-backend')!='setuptools.build_meta': return False
    if nested_idx(cfg.data, 'project', 'dynamic')!=['version']: return False
    dynamic = nested_idx(cfg.data, 'tool', 'setuptools', 'dynamic')
    return dynamic==dict(version=dict(attr=f'{cfg.pkg}.__version__')) and project_type(cfg.root, cfg.data)!='rust'


def _static_version(cfg):
    if nested_idx(cfg.data, 'project', 'version') is not None: return
    if not _uses_init_version(cfg): raise CliError('Expected a setuptools project with a version from package.__version__')
    src = cfg.init_file.read_text(encoding='utf-8')
    mod = parse_py(src)
    node, version = mod.assigns.get('__version__'), mod.literals.get('__version__')
    lines = src.splitlines(keepends=True)
    if not (isinstance(version, str) and isinstance(node, ast.Assign) and len(node.targets)==1
        and lines[node.lineno-1].strip()==ast.get_source_segment(src, node)):
        raise CliError(f'Expected a standalone __version__ string assignment in {cfg.init_file}')
    del lines[node.lineno-1]
    doc = tomlkit.parse(cfg.pyproject.read_text(encoding='utf-8'))
    del doc['project']['dynamic'], doc['tool']['setuptools']['dynamic']
    doc['project']['version'] = version
    write_if_changed(cfg.pyproject, tomlkit.dumps(doc))
    write_if_changed(cfg.init_file, ''.join(lines))

def bump_cfg(
    cfg: ShipConfig, # Already-loaded project configuration
    part: int = None, # Semver part from the left (`0` major, `1` minor, `2` patch); defaults to `.postN` when present, else patch (`2`)
    unbump: bool = False, # Decrement instead of incrementing
    version_src: tuple[str, Callable] = None, # Optional pre-resolved `(old, write)` from `version_source(cfg)`
) -> str: # The new version string
    "Bump the authoritative version file for `cfg` and sync configured `version-files`."
    old, write = version_src or version_source(cfg)
    if _uses_init_version(cfg):
        print("Warning: Versioning via __version__ is deprecated. Update any references to __version__ and run ship-clean --static-version.", file=sys.stderr)
    return _bump(old, write, cfg.version_files, part=part, unbump=unbump)


@call_parse
def ship_bump(
    part: int = None, # Semver part from the left (`0` major, `1` minor, `2` patch); defaults to `.postN` when present, else patch (`2`)
    unbump: bool = False, # Decrement instead of incrementing
):
    "Bump the authoritative project version in place and sync configured `version-files`."
    bump_cfg(get_config(), part=part, unbump=unbump)


def version_copies(old: str, version_files: list[Path]) -> dict[Path, str]:
    "Read synchronized `version_files` and raise `ValueError` unless `old` appears exactly once in each before any write."
    copies = {p: p.read_text(encoding="utf-8") for p in version_files}
    for p, text in copies.items():
        if text.count(old) != 1: raise ValueError(f"Expected exactly one {old!r} in {p}")
    return copies


def write_npm_version(pkg_json: Path, version: str):
    "Rewrite the top-level `version` field in `pkg_json`, preserving existing indentation."
    txt = pkg_json.read_text(encoding="utf-8")
    data = json.loads(txt)
    if "version" not in data: raise ValueError(f"No version field found in {pkg_json}")
    data["version"] = version
    m = re.search(r'^\n*\{\r?\n([ \t]+)"', txt)
    pkg_json.write_text(json.dumps(data, indent=m.group(1) if m else 2, ensure_ascii=False) + "\n", encoding="utf-8")


"## Project detection"


def find_project(start: Path | None = None) -> tuple[Literal["py", "npm", "crate", "site"], Path]:
    """Find the nearest project or site marker walking up from `start`.

    Checks `pyproject.toml` (`"py"`), `package.json` (`"npm"`), `Cargo.toml` (`"crate"`), and `ship.toml` (`"site"`). When multiple markers live in the same directory, priority follows that order.
    """
    hits = [(d, f) for f in _MARKER_TYPES if (d := find_file_parents(f, start))]
    if not hits: raise FileNotFoundError(f"Could not find {' or '.join(_MARKER_TYPES)}")
    d, f = max(hits, key=lambda x: len(x[0].parts))
    return _MARKER_TYPES[f], (d / f).resolve()


def project_type(root: Path, data: dict) -> Literal["rust", "zig", "python"]:
    "Classify a `pyproject.toml` project as `'rust'`, `'zig'`, or `'python'`."
    if (root / "Cargo.toml").exists() or is_maturin_project(data): return "rust"
    reqs = nested_idx(data, "build-system", "requires") or []
    if any(re.match(r"^ziglang(?:\W|$)", o) for o in reqs): return "zig"
    return "python"


def ship_src_dir(
    root: str | Path, # Project or site root directory
    ship: dict = None, # Optional already-loaded normalized fastship config dict
    data: dict = None, # Optional parsed `pyproject.toml` dict
) -> Path: # Resolved content directory (`root/ship` by default, or configured `ship-path`)
    "Resolve the project's content directory: configured `ship-path`, else `root/ship`."
    root = Path(root).expanduser().resolve()
    if ship is None: ship, _ = read_ship_cfg(root, data)
    else: ship = snake_keys(ship)
    return (root / (ship.get("ship_path") or "ship")).resolve()


def find_pkg_path(
    root: str | Path, # Project root directory
    data: dict = None, # Optional parsed `pyproject.toml` dict
    ship: dict = None, # Optional normalized fastship config dict
) -> Path:
    "Locate the Python package directory under `root`, honoring `lib-path` before falling back to `fastcore.project.find_pkg_path`."
    root = Path(root).expanduser().resolve()
    if data is None and (root / PYPROJ).is_file(): data = (root / PYPROJ).read_toml()
    if ship is None: ship, _ = read_ship_cfg(root, data)
    else: ship = snake_keys(ship)
    if lp := ship.get("lib_path"):
        if (p := root / lp).is_dir() and (p / INIT_PY).exists(): return p.resolve()
        return _fc_find_pkg_path(root, data or {}, pkg=lp)
    return _fc_find_pkg_path(root, data or {})


def gh_only(root: Path, data: dict, ship: dict = None) -> bool:
    "Return `True` when a project defines a static `[project].version` and has no Python package to build."
    ship = read_ship_cfg(root, data)[0] if ship is None else snake_keys(ship)
    if nested_idx(data, "project", "version") is None or ship.get("lib_path"): return False
    try: find_pkg_path(root, data, ship)
    except FileNotFoundError: return True
    return False


def is_maturin_project(data: dict) -> bool:
    "Return `True` when `pyproject.toml` `data` configures a maturin/PyO3 build."
    bs = (data or {}).get("build-system") or {}
    return "maturin" in (bs.get("build-backend") or "") or any("maturin" in r for r in bs.get("requires") or ()) or bool(nested_idx(data or {}, "tool", "maturin"))


"## Git, URL, and TOML helpers"


def branch(ship: dict = None, path: Path = None) -> str:
    "Resolve the default git branch: configured `branch`, else `origin/HEAD`, else `'main'`."
    return (ship or {}).get("branch") or git_cmd("symbolic-ref --short refs/remotes/origin/HEAD", path=path).removeprefix("origin/") or "main"


def parse_repo(
    repo: str = None, # Explicit `"OWNER/REPO"` slug, bare repo name, or `None`
    path: Path = None, # Directory to inspect git `remote.origin.url` in
) -> tuple[str | None, str | None]: # `(owner, repo_name)`, with `None` elements if unresolved
    """Parse an `'OWNER/REPO'` string, falling back to the git `origin` remote in `path`.

    ```{python}
    assert parse_repo("AnswerDotAI/fastship") == ("AnswerDotAI", "fastship")
    ```
    """
    if repo and "/" in repo: return tuple(repo.split("/", 1))
    try: g_owner, g_repo = repo_details(git_cmd("config --get remote.origin.url", path=path))
    except Exception: g_owner = g_repo = None
    return g_owner, repo or g_repo


def _proj_data(root: str | Path, data: dict = None, ship: dict = None) -> tuple[Path, dict, dict]:
    root = Path(root).expanduser().resolve()
    if data is None and (root / PYPROJ).is_file(): data = (root / PYPROJ).read_toml()
    if ship is None: ship, _ = read_ship_cfg(root, data)
    return root, data or {}, ship


def repo_slug(root: str | Path, data: dict = None) -> tuple[str | None, str | None]:
    "Infer `(owner, repo)` from `[project.urls]` GitHub links, falling back to git `origin` remote."
    root = Path(root).expanduser().resolve()
    if data is None and (root / PYPROJ).is_file(): data = (root / PYPROJ).read_toml()
    urls = _urls(data or {})
    for k in ("repository", "source", "homepage"):
        if "github.com/" in (u := urls.get(k, "")):
            try:
                if all(slug := repo_details(u.rstrip("/"))): return tuple(slug)
            except Exception: pass
    return parse_repo(path=root)


def repo_branch(root: str | Path, data: dict = None, ship: dict = None) -> str:
    "Return the project's configured or default git branch."
    root, _, ship = _proj_data(root, data, ship)
    return branch(ship, path=root)


def repo_blob_base(root: str | Path, data: dict = None, ship: dict = None) -> str:
    "Return the GitHub blob base URL (`https://github.com/owner/repo/blob/branch/`), or `''` when unresolved."
    owner, repo = repo_slug(root, data)
    return f"https://github.com/{owner}/{repo}/blob/{repo_branch(root, data, ship)}/" if owner and repo else ""


def git_cmd(
    cmd: str, # Git arguments string, split with `shlex.split` (e.g. `"branch --show-current"`)
    default: str = "", # Value returned when git fails or outputs only whitespace
    path: Path = None, # Working directory for git (defaults to current working directory)
) -> str: # Stripped stdout, or `default`
    "Run `git <cmd>` in `path` and return stripped stdout, falling back to `default` on failure or empty output."
    try:
        r = subprocess.run(["git", *shlex.split(cmd)], cwd=path, capture_output=True, text=True, check=True)
        return r.stdout.strip() or default
    except Exception: return default


def gh_url(org: str, proj: str) -> str:
    "Build the GitHub repository URL `https://github.com/{org}/{proj}`."
    return f"https://github.com/{org}/{proj}"


def pages_url(org: str, proj: str) -> str:
    "Build the GitHub Pages URL `https://{org}.github.io/{proj}/`."
    return f"https://{org}.github.io/{proj}/"


def docs_base_url(
    root: str | Path, # Project root directory
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    ship: dict = None, # Optional normalized fastship settings dict
) -> str: # Published docs base URL ending with `/`, or `""` when unknown
    "Return the published docs base URL from `site-url`, `[project.urls].Documentation`, or inferred GitHub Pages URL."
    root, data, ship = _proj_data(root, data, ship)
    if site := ship.get("site_url"): return str(site).rstrip("/") + "/"
    if doc := _urls(data).get("documentation"): return doc.rstrip("/") + "/"
    owner, repo = repo_slug(root, data)
    return pages_url(owner, repo) if owner and repo else ""


def modidx_settings(root: str | Path, data: dict = None, pkg_path: Path = None, ship: dict = None) -> dict:
    "Build the `settings` dict stored inside `pkg/_modidx.py`."
    root, data, ship = _proj_data(root, data, ship)
    if pkg_path is None: pkg_path = find_pkg_path(root, data, ship)
    site = docs_base_url(root, data, ship)
    u = urlsplit(site) if site else None
    owner, repo = repo_slug(root, data)
    s = {"branch": branch(ship, path=root), "lib_path": Path(pkg_path).resolve().relative_to(root).as_posix()}
    if owner and repo: s["git_url"] = gh_url(owner, repo)
    if u and u.scheme and u.netloc: s |= {"doc_host": f"{u.scheme}://{u.netloc}", "doc_baseurl": u.path.rstrip("/") or "/"}
    return s


def project_defaults(
    root: str | Path, # Project root containing `pyproject.toml` or `ship.toml`
    data: dict = None, # Optional parsed `pyproject.toml` mapping
    ship: dict = None, # Optional normalized fastship settings dict
) -> dict: # Default site settings (snake-case) derived from native project metadata
    "Derive default site settings (`title`, `description`, `site_url`, `tools`) from native manifests and git remote."
    meta = _manifest_meta(*_proj_data(root, data, ship))
    res = {"title": meta["title"]}
    if desc := meta["description"]: res["description"] = desc
    if url := meta["doc_url"]: res["site_url"] = url.rstrip("/")
    if meta["user"] and meta["repo"]: res["tools"] = [dict(icon="github", href=gh_url(meta["user"], meta["repo"]), label="GitHub")]
    return res


def toml_set(
    p: Path, # Path to the TOML file to update in place
    section: str, # Dotted table name (e.g. `"tool.fastship"` or `"project.urls"`)
    items: dict, # Key/value pairs to write into `[section]`
    replace: bool = True, # Overwrite keys that already exist (matched case-insensitively)
):
    "Write `items` into dotted `[section]` of TOML file `p`, preserving comments and formatting."
    doc = tomlkit.parse(p.read_text(encoding="utf-8"))
    parts, tbl = section.split("."), doc
    for k in parts[:-1]: tbl = tbl.setdefault(k, tomlkit.table(is_super_table=True))
    tbl = tbl.setdefault(parts[-1], tomlkit.table())
    existing = {k.lower(): k for k in tbl}
    for k, v in items.items():
        if k.lower() in existing:
            if replace: tbl[existing[k.lower()]] = v
        else: tbl[k] = v
    write_if_changed(p, tomlkit.dumps(doc))


"## Notebook and package helpers"


def page_nm(rel: str | Path) -> str:
    "Output name of `rel`: its stem without any leading numeric prefix."
    return _RE_PREFIX.sub("", Path(rel).stem)


def _parse_order(v):
    "Parse frontmatter `order` (`int`, `float`, `(num, suffix)` tuple, or `'03d'` string), else `None`."
    if v is None or isinstance(v, bool): return None
    if isinstance(v, (int, float, tuple)): return v
    s = str(v).strip()
    if m := _RE_ORDER.match(s): return (int(m[1]), m[2])
    try:
        f = float(s)
        return int(f) if f.is_integer() and "." not in s else f
    except ValueError: return None


def _order_tuple(v, default=999):
    v = _parse_order(v)
    if v is None: return (default, "")
    return v if isinstance(v, tuple) else (v, "")


def create_output(txt, mime: str) -> list[dict]:
    "Build a notebook `execute_result` cell output containing `txt` of MIME type `text/{mime}`."
    return [dict(data={f"text/{mime}": str(txt).splitlines(True)}, execution_count=1, metadata={}, output_type="execute_result")]


def show_src(src: str, lang: str = "python"):
    "Return an IPython Markdown display object fencing `src` in `lang`."
    from IPython.display import Markdown
    return Markdown(f"```{lang}\n{src}\n```")


def nbpath2html(p: str | Path) -> Path:
    """Convert notebook path `p` to its HTML doc path, stripping any numeric prefix.

    ```{python}
    assert nbpath2html(Path("foo/bar/012abc_my.notebook.ipynb")) == Path("foo/bar/my.notebook.html")
    ```
    """
    p = Path(p)
    return p.with_name(_RE_PREFIX.sub("", p.name.lower())).with_suffix(".html")


def nbpath2docurl(nb_path: str | Path) -> str:
    "Hosted Markdown docs URL (`.md`) for notebook `nb_path`, or `''` if no `doc_host`."
    cfg = get_config()
    if not cfg.doc_host or not cfg.ship_path: return ""
    try: rel = Path(nb_path).resolve().relative_to(cfg.ship_path.resolve())
    except ValueError: return ""
    base = nbpath2html(rel).with_suffix("") if rel.suffix == ".ipynb" else rel.with_suffix("")
    return f"{cfg.doc_host.rstrip('/')}{cfg.doc_baseurl.rstrip('/')}/{base.as_posix()}.md"


def _index_mdoc(idx) -> str:
    "Package docstring intro: bodies of exported Markdown cells and fenced `exportd` cells from the index notebook."
    if not idx: return ""
    nb = idx if isinstance(idx, dict) else (read_nb(idx) if Path(idx).exists() else None)
    if not nb: return ""
    docs = []
    for c in nb.cells:
        if not ({"export", "exportd"} & set(c.directives)): continue
        lines = c.source.splitlines()
        n = 0
        while n < len(lines) and lines[n].startswith("#|"): n += 1
        body = "\n".join(lines[n:]).strip()
        if body: docs.append(body if c.cell_type == "markdown" else fenced(body, "python"))
    return "\n\n".join(docs)


def _set_init_mdoc(txt: str, intro: str, desc: str = "") -> str | None:
    if not intro: return None
    m = parse_py(txt)
    rest = "".join(txt.splitlines(keepends=True)[m.doc_node.end_lineno:]) if m.doc_node else txt
    mdoc = "\n\n".join(filter(None, [desc, intro]))
    res = f'"""{mdoc}"""\n'
    return res + "\n" + rest.lstrip("\n") if rest.strip() else res


def update_init_mdoc(path: str | Path = None, desc: str = None):
    r'''Write an explicitly exported index-notebook intro to `path/__init__.py` without clobbering hand-written docstrings.

    ```{python}
    #| hide
    from fastcore.nbio import new_nb, mk_cell
    idx = new_nb([mk_cell("# Pkg\n> tagline", "markdown"), mk_cell("#| export\nIntro para.", "markdown"),
        mk_cell("Meta intro.", "markdown", metadata={"nbdev": {"export": "true"}}),
        mk_cell("#| exportd\nprint(1)"), mk_cell("Untagged prose.", "markdown")])
    intro = _index_mdoc(idx)
    assert intro == "Intro para.\n\nMeta intro.\n\n```python\nprint(1)\n```"
    s = _set_init_mdoc('__version__ = "1.0"\n', intro, "Test pkg")
    assert s == f'"""Test pkg\n\n{intro}"""\n\n__version__ = "1.0"\n'
    assert _set_init_mdoc(s, "Updated.", "Test pkg") == '"""Test pkg\n\nUpdated."""\n\n__version__ = "1.0"\n'
    assert _set_init_mdoc('"""Hand written."""\n\n__version__ = "1.0"\n', "", "Test pkg") is None
    ```
    '''
    cfg = get_config(path)
    path = Path(path or cfg.lib_path)
    fn = path / INIT_PY
    if not fn.is_file(): return None
    index_nb = cfg.ship_path / cfg.readme_nb if cfg.ship_path and path.resolve() == cfg.lib_path.resolve() else None
    intro = _index_mdoc(index_nb)
    res = _set_init_mdoc(fn.read_text(encoding="utf-8"), intro, cfg.description if desc is None else desc)
    return fn if (res is not None and write_if_changed(fn, res)) else None

def import_obj(s: str):
    "Import and return the object named by a `'module:attr'` or `'module.attr'` string."
    mod_nm, obj_nm = s.split(":", 1) if ":" in s else s.rsplit(".", 1)
    return getattr(importlib.import_module(mod_nm), obj_nm)


def write_cells(cells, hdr: str, file, solo_nb: bool = False):
    "Write exported code `cells` to `file` with cell-origin header `hdr`."
    for cell in cells:
        if cell.cell_type == "code" and cell.source.strip() and "exportd" not in getattr(cell, "directives_", {}):
            cell_id = f" #{cell.id}" if cell.get("id") else ""
            file.write(f"\n\n{hdr}{cell_id}\n{cell.source}") if not solo_nb else file.write(f"\n\n{cell.source}")
