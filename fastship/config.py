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
    "gh_url", "pages_url", "docs_base_url", "modidx_settings", "project_defaults", "edit_toml", "toml_set",
    "page_nm", "create_output", "show_src", "nbpath2html", "nbpath2docurl",
    "is_export_call", "update_init_mdoc", "import_obj", "import_objs", "write_cells",
]

from collections.abc import Callable
from contextlib import contextmanager
import ast, importlib, json, re, shlex, sys, tomllib
import tomlkit
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

from fastcore.all import *  # Path, nested_idx, partial, run, repo_details, call_parse, CliError, write_if_changed
from fastcore.nbio import is_export_call, read_nb
from fastcore.project import *
from fastcore.project import find_pkg_path as _fc_find_pkg_path
from fastcore.pyparse import parse_py
from fastgit import Git

CFG_FILE = "ship.toml"
PYPROJ = "pyproject.toml"
INIT_PY = "__init__.py"
DEFAULT_LABEL_GROUPS = dict(breaking="Breaking Changes", enhancement="New Features", bug="Bug Fixes")
_MARKER_TYPES = {PYPROJ: "py", "package.json": "npm", "Cargo.toml": "crate", CFG_FILE: "site"}
_RE_PREFIX = re.compile(r"^(\d+)([a-zA-Z0-9]*)_")
_RE_ORDER = re.compile(r"^(\d+)([a-zA-Z][a-zA-Z0-9]*)$")

SHIP_DEFAULTS = dict(output="_docs", tst_flags="notest", recursive=True, readme_nb="index.ipynb",
    contributing_nb="contributing.ipynb", clean_ids=True, clear_all=False, jupyter_hooks=False, branch="main",
    doc_procs=[], export_procs=[], pre_docs=[], post_docs=[], to_meta=[], exec_all=False,
    cell_timeout=600, wheel_only=False, changelog_file="CHANGELOG.md", version_files=[], api_dir="api")

NB_KEYS = {"ship_path", "lib_path", "recursive", "tst_flags", "clean_ids", "clear_all", "to_meta",
    "allowed_metadata_keys", "allowed_cell_metadata_keys", "jupyter_hooks", "doc_procs", "export_procs",
    "pre_docs", "post_docs", "exec_all", "cell_timeout", "cell_timing_min", "test_setup",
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
    return _ship_settings(tomllib.loads(text), root, path)


def _ship_settings(res, root, path):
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
    settings = nested_idx(data or {}, "tool", "fastship")
    if st.is_file():
        if settings is not None: raise ValueError(f"Configure fastship in either {st} or [tool.fastship] in {pyproj}, not both")
        return parse_ship_cfg(st.read_text(encoding="utf-8"), root, st), st
    if settings is None: return {}, None
    return _ship_settings(settings, root, pyproj), (pyproj if pyproj.is_file() else None)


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


def _cargo_version_source(manifest: Path) -> tuple[str, Callable]:
    "Read and update the version in `[package]` or `[workspace.package]`."
    data = manifest.read_toml()
    ver = (data.get("package") or {}).get("version")
    inherited = isinstance(ver, dict) and ver.get("workspace") is True
    virtual = "workspace" in data and "package" not in data
    sec = "workspace.package" if inherited or virtual else "package"
    ver = nested_idx(data, *sec.split("."), "version")
    if not isinstance(ver, str) or not ver: raise ValueError(f"Could not find [{sec}].version in {manifest}")
    return ver, lambda v: toml_set(manifest, sec, {"version": v})


def _read_version(init_file: Path) -> str:
    if not init_file.exists(): raise FileNotFoundError(f"Missing {init_file}")
    if (v := read_version(init_file)) is None: raise ValueError(f'Could not find __version__ = "..." in {init_file}')
    return v


def _urls(proj: dict) -> dict[str, str]:
    return {k.lower(): v.strip() for k, v in (proj.get("urls") or {}).items() if isinstance(v, str)}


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
    tag_site: bool = False # Standalone site deployed by pushing a timestamp tag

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
    _resolved = ('lib_name', 'title', 'description', 'keywords', 'min_python', 'author', 'author_email', 'git_url', 'doc_url',
        'user', 'repo', 'doc_host', 'doc_baseurl', 'branch', 'lib_path', 'ship_path', 'output')

    @property
    def d(self) -> dict:
        return SHIP_DEFAULTS | self.ship | {k:getattr(self, k) for k in self._resolved}

    def get(self, k: str, default=None):
        try: return self[k]
        except KeyError: return default

    def path(self, k: str, default=None) -> Path | None:
        v = self.get(k, default)
        if v is None: return None
        return v if isinstance(v, Path) else (self.root / v).resolve()

    def __getitem__(self, k: str):
        if k in self._resolved: return getattr(self, k)
        if k in self.ship: return self.ship[k]
        if k in SHIP_DEFAULTS: return SHIP_DEFAULTS[k]
        if k in self.__dataclass_fields__: return getattr(self, k)
        raise KeyError(k)

    def __getattr__(self, k: str):
        try: return self[k]
        except KeyError: raise AttributeError(k) from None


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
    urls = _urls(proj)
    owner, repo = _repo_slug(root, urls)
    git_u = (urls.get("repository") or urls.get("source") or (gh_url(owner, repo) if owner and repo else "")).rstrip("/")
    doc_u = _docs_url(root, urls, ship, (owner, repo))
    u = urlparse(doc_u)
    doc_host = f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""
    doc_baseurl = u.path.rstrip("/") or "/"
    return dict(lib_name=lib_name, title=str(ship.get("title") or lib_name),
        description=str(ship.get("description") or proj.get("description") or ""),
        keywords=list(proj.get("keywords") or []), min_python=str(proj.get("requires-python") or ">=3.11").lstrip(">="),
        author=a0.get("name"), author_email=a0.get("email"),
        git_url=git_u, doc_url=doc_u, user=owner or "", repo=repo or "",
        doc_host=doc_host, doc_baseurl=doc_baseurl)


def get_config(
    start: str | Path | None = None, # Starting file or directory (defaults to current working directory)
) -> ShipConfig:
    """Load unified `ShipConfig` from the nearest project or site marker (`pyproject.toml`, `package.json`, `Cargo.toml`, `ship.toml`).

    Reads fastship settings from either `ship.toml` or `[tool.fastship]` (erroring if both exist), infers packaging facts from native manifests and git remotes, and refuses uv workspace roots (`CliError`). Outside any project, returns a default `ShipConfig` rooted at `start`.
    """
    try: ftype, marker = find_project(Path(start) if start else None)
    except FileNotFoundError:
        ftype = None
        root = Path(start or ".").expanduser().resolve()
        pyproj, data, ship, ship_file = None, {}, {}, None
    else:
        root = marker.parent
        pyproj = marker if ftype == "py" else None
        data = pyproj.read_toml() if pyproj else {}
        ship, ship_file = read_ship_cfg(root, data)
    if ship.get("release") not in (None, "tag"): raise ValueError('fastship release must be "tag" when set')
    pkg = init_file = None
    pkg_path = _package_path(root, data, ship) if pyproj else None
    if pkg_path: pkg, init_file = pkg_path.name, pkg_path / INIT_PY
    elif is_uv_workspace(data): raise CliError(f"{pyproj} is a uv workspace root. It has no package to release.")
    output = ship.get("output") or (root / SHIP_DEFAULTS["output"]).resolve()
    return ShipConfig(root=root, pyproject=pyproj, data=data, branch=branch(ship, path=root),
        changelog_file=root / ship.get("changelog_file", SHIP_DEFAULTS["changelog_file"]), version_files=_version_files(root, ship),
        tag_site=ftype == "site" and ship.get("release") == "tag",
        pkg=pkg, pkg_path=pkg_path, init_file=init_file, wheel_only=bool(ship.get("wheel_only")), output=output,
        ship=ship, ship_file=ship_file, ship_path=ship_src_dir(root, ship), **_manifest_meta(root, data, ship))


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
            return _cargo_version_source(_cargo_manifest(cfg))
        if (v := nested_idx(data, "project", "version")) is not None:
            return v, lambda new: toml_set(cfg.pyproject, "project", {"version": new})
        p = cfg.init_file or cfg.lib_path / INIT_PY
        if cfg.init_file or p.is_file(): return _read_version(p), partial(set_version, p)
    if (pj := cfg.root / "package.json").is_file():
        v = pj.read_json().get("version")
        if not v: raise ValueError(f"No version field found in {pj}")
        return v, partial(write_npm_version, pj)
    if (mp := _cargo_manifest(cfg)).is_file(): return _cargo_version_source(mp)
    raise CliError(f"No package manifest found at {cfg.root}; nothing to bump.")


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
    lines = mod.src.lines
    if not (isinstance(version, str) and isinstance(node, ast.Assign) and len(node.targets)==1
        and lines[node.lineno-1].strip()==mod.src.segment(node)):
        raise CliError(f'Expected a standalone __version__ string assignment in {cfg.init_file}')
    del lines[node.lineno-1]
    with edit_toml(cfg.pyproject) as doc:
        del doc['project']['dynamic'], doc['tool']['setuptools']['dynamic']
        doc['project']['version'] = version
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
    print(f"Old version: {old}")
    new = bump_version(old, part=part, unbump=unbump)
    copies = version_copies(old, cfg.version_files, new)
    write(new)
    for p, text in copies.items(): p.write_text(text, encoding="utf-8")
    print(f"New version: {new}")
    return new


@call_parse
def ship_bump(
    part: int = None, # Semver part from the left (`0` major, `1` minor, `2` patch); defaults to `.postN` when present, else patch (`2`)
    unbump: bool = False, # Decrement instead of incrementing
):
    "Bump the authoritative project version in place and sync configured `version-files`."
    bump_cfg(get_config(), part=part, unbump=unbump)


def version_copies(old: str, version_files: list[Path], new: str = None) -> dict[Path, str]:
    "Validate each copy of the old version before writing. Return the file contents with the new version when supplied."
    copies = {}
    for p in version_files:
        text = p.read_text(encoding="utf-8")
        if p.name == 'package.json': text = _npm_text(p, text, new, old)
        elif text.count(old) != 1: raise ValueError(f"Expected exactly one {old!r} in {p}")
        elif new is not None: text = text.replace(old, new)
        copies[p] = text
    return copies


def _npm_text(path, text, version, expected=None):
    data = json.loads(text)
    if "version" not in data: raise ValueError(f"No version field found in {path}")
    if expected is not None and data["version"] != expected: raise ValueError(f"Expected version {expected!r} in {path}")
    if version is None: return text
    data["version"] = version
    m = re.search(r'^\n*\{\r?\n([ \t]+)"', text)
    return json.dumps(data, indent=m.group(1) if m else 2, ensure_ascii=False) + "\n"


def write_npm_version(pkg_json: Path, version: str):
    "Rewrite the top-level `version` field in `pkg_json`, preserving existing indentation."
    pkg_json.write_text(_npm_text(pkg_json, pkg_json.read_text(encoding="utf-8"), version), encoding="utf-8")


"## Project detection"


def find_project(start: Path | None = None) -> tuple[Literal["py", "npm", "crate", "site"], Path]:
    """Find the nearest project or site marker walking up from `start`.

    Checks `pyproject.toml` (`"py"`), `package.json` (`"npm"`), `Cargo.toml` (`"crate"`), and `ship.toml` (`"site"`). When multiple markers live in the same directory, priority follows that order.
    """
    if f := find_file_parents(_MARKER_TYPES.keys(), start, as_file=True): return _MARKER_TYPES[f.name], f.resolve()
    raise FileNotFoundError(f"Could not find {' or '.join(_MARKER_TYPES)}")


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
    return nested_idx(data, "project", "version") is not None and _package_path(root, data, ship) is None


def _package_path(root, data, ship):
    try: return find_pkg_path(root, data, ship)
    except FileNotFoundError:
        if lib := ship.get("lib_path"): return (Path(root) / lib).resolve()
        if nested_idx(data, "project", "version") is not None: return
        if name := nested_idx(data, "project", "name"): return (root / norm_mod(name)).resolve()
        raise


def is_maturin_project(data: dict) -> bool:
    "Return `True` when `pyproject.toml` `data` configures a maturin/PyO3 build."
    bs = (data or {}).get("build-system") or {}
    return "maturin" in (bs.get("build-backend") or "") or any("maturin" in r for r in bs.get("requires") or ()) or bool(nested_idx(data or {}, "tool", "maturin"))


"## Git, URL, and TOML helpers"


def branch(ship: dict = None, path: Path = None) -> str:
    "Resolve the default git branch: configured `branch`, else `origin/HEAD`, else `'main'`."
    return (ship or {}).get("branch") or Git(path or '.').origin_branch or "main"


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


def _proj_data(root: str | Path, data: dict, ship: dict) -> tuple[Path, dict, dict]:
    root = Path(root).expanduser().resolve()
    if data is None and (root / PYPROJ).is_file(): data = (root / PYPROJ).read_toml()
    if ship is None: ship, _ = read_ship_cfg(root, data)
    return root, data or {}, ship


def repo_slug(root: str | Path, data: dict = None) -> tuple[str | None, str | None]:
    "Infer `(owner, repo)` from the package manifest, falling back to git `origin` remote."
    root = Path(root).expanduser().resolve()
    if data is None and (root / PYPROJ).is_file(): data = (root / PYPROJ).read_toml()
    return _repo_slug(root, _urls(_manifest_project(root, data or {})))


def _repo_slug(root, urls):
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
    return f"{gh_url(owner,repo)}/blob/{repo_branch(root, data, ship)}/" if owner and repo else ""


def git_cmd(
    cmd: str, # Git arguments string, split with `shlex.split` (e.g. `"branch --show-current"`)
    default: str = "", # Value returned when git fails or outputs only whitespace
    path: Path = None, # Working directory for git (defaults to current working directory)
) -> str: # Stripped stdout, or `default`
    "Run `git <cmd>` in `path` and return stripped stdout, falling back to `default` on failure or empty output."
    try: res = Git(path or '.')(*shlex.split(cmd), mute_errors=True, ok_exit=0)
    except (OSError, ValueError): return default
    return (res.stdout.strip() or default) if res else default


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
    "Return the published docs base URL from `site-url`, the package manifest, or inferred GitHub Pages URL."
    root, data, ship = _proj_data(root, data, ship)
    return _docs_url(root, _urls(_manifest_project(root, data)), ship)


def _docs_url(root, urls, ship, slug=None):
    if doc := ship.get("site_url") or urls.get("documentation"): return str(doc).rstrip("/") + "/"
    owner, repo = slug or _repo_slug(root, urls)
    return pages_url(owner, repo) if owner and repo else ""


def modidx_settings(cfg: ShipConfig) -> dict:
    "Build the settings for `pkg/_modidx.py` from the resolved project configuration."
    s = dict(branch=cfg.branch, lib_path=cfg.lib_path.relative_to(cfg.root).as_posix())
    url = cfg.git_url.removesuffix('.git')
    if 'github.com/' in url and cfg.user and cfg.repo: url = gh_url(cfg.user, cfg.repo)
    if url: s['git_url'] = url
    if cfg.doc_host: s |= dict(doc_host=cfg.doc_host, doc_baseurl=cfg.doc_baseurl)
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


@contextmanager
def edit_toml(path: Path):
    "Edit one TOML document, preserving comments. Write the changes on successful exit."
    doc = tomlkit.parse(path.read_text(encoding="utf-8"))
    yield doc
    write_if_changed(path, tomlkit.dumps(doc))


def toml_set(
    p: Path | tomlkit.TOMLDocument, # TOML file or open document from `edit_toml`
    section: str, # Empty for root keys, otherwise a dotted table name (e.g. `"tool.fastship"` or `"project.urls"`)
    items: dict, # Key/value pairs to write into `[section]`
    replace: bool = True, # Overwrite keys that already exist (matched case-insensitively)
):
    "Set `items` in a dotted TOML section, preserving comments and formatting."
    if isinstance(p, Path):
        with edit_toml(p) as doc: return toml_set(doc, section, items, replace)
    parts, tbl = section.split(".") if section else [], p
    for i,k in enumerate(parts): tbl = tbl.setdefault(k, tomlkit.table(is_super_table=i<len(parts)-1))
    existing = {k.lower(): k for k in tbl}
    for k, v in items.items():
        key = existing.get(k.lower())
        if replace or key is None: tbl[key or k] = v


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
    """Convert a notebook or Markdown path to its default HTML path, stripping the numeric prefix and preserving case.

    ```{python}
    assert nbpath2html(Path("foo/bar/012abc_my.notebook.ipynb")) == Path("foo/bar/my.notebook.html")
    ```
    """
    p = Path(p)
    return p.with_name(page_nm(p) + ".html")


def nbpath2docurl(nb_path: str | Path, cfg: ShipConfig = None) -> str:
    "Hosted Markdown docs URL (`.md`) for notebook `nb_path`, or `''` if no `doc_host`."
    if cfg is None: cfg = get_config()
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
    def section(c):
        if not {"export", "exportd"}.intersection(c.directives): return
        body = c.source_without_directives().strip()
        if body: return body if c.cell_type == "markdown" else fenced(body, "python")
    return "\n\n".join(filter(None, map(section, nb.cells)))


def _doc_literal(text):
    if '"""' in text or text.endswith(('"', '\\')): return repr(text)
    prefix = 'r' if '\\' in text else ''
    return f'{prefix}"""{text}"""'

def _set_init_mdoc(txt: str, intro: str, desc: str) -> str | None:
    if not intro: return None
    m = parse_py(txt)
    doc = _doc_literal("\n\n".join(filter(None, [desc, intro])))
    if not m.doc_node: return doc + ("\n\n" + txt if txt else "\n")
    start,end = m.src.span(m.node.body[0])
    return txt[:start] + doc + txt[end:]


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
    s = _set_init_mdoc('__version__ = "1.0"\n', intro, "Test\u2028pkg")
    assert s == f'"""Test\u2028pkg\n\n{intro}"""\n\n__version__ = "1.0"\n'
    src = '# Copyright\n("Doc.\u2028More."\n); from .core import x\n'
    assert _set_init_mdoc(src, "Updated.", "Test pkg") == '# Copyright\n"""Test pkg\n\nUpdated."""; from .core import x\n'
    assert _set_init_mdoc('"""Hand written."""\n\n__version__ = "1.0"\n', "", "Test pkg") is None
    for text in ('print("""hello""")', 'Use "done"', r'Print \n', 'Line break\\'):
        assert parse_py(_set_init_mdoc("", text, "")).doc == text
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


def import_objs(names):
    "Load each configured processor from a list of names or a space-separated string."
    return [import_obj(name) for name in (names.split() if isinstance(names, str) else names)]


def write_cells(cells, hdr: str, file, solo_nb: bool = False):
    "Write exported code `cells` to `file` with cell-origin header `hdr`."
    for cell in cells:
        if cell.cell_type == "code" and cell.source.strip() and "exportd" not in getattr(cell, "directives_", {}):
            cell_id = f" #{cell.id}" if cell.get("id") else ""
            file.write(f"\n\n{hdr}{cell_id}\n{cell.source}") if not solo_nb else file.write(f"\n\n{cell.source}")
