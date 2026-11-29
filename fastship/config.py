"""Project detection, configuration loading, and version bumping for `fastship`.

Use `ship-bump` from the command line or `ship_bump` in Python to increment semantic versions (`X.Y.Z`) or `.postN` suffixes in `Cargo.toml`, `package.json`, static `[project].version`, or `pkg/__init__.py`. Synchronized copies listed in `[tool.fastship].version-files` update in the same step, and `nbdev` Python projects run `nbdev-export` afterward.

```bash
ship-bump                  # bump patch (or .postN when present)
ship-bump --part 1         # bump minor and drop any .postN suffix
ship-bump --part 2 --unbump
```

Load project settings programmatically with `find_project`, `project_type`, and the typed config loaders (`get_config`, `get_rs_config`, `get_npm_config`, `get_crate_config`). Loaders and version helpers raise `FileNotFoundError` for missing project markers, packages, or `version-files`, `ValueError` for invalid versions or `[tool.fastship]` settings, and `CliError` on a uv workspace root.
"""
# - order: 3
# - title: Configuration and version bumping

__all__ = [
    "ship_bump", "cargo_bump", "version_copies", "write_npm_version",
    "find_project", "project_type", "get_config", "get_rs_config", "get_npm_config", "get_crate_config",
    "PyprojectConfig", "ShipConfig", "RustConfig", "NpmConfig", "CrateConfig",
    "find_pkg_path", "ship_cfg", "gh_only", "is_maturin_project", "is_nbdev", "is_nbdev_py",
    "branch", "parse_repo", "git_cmd", "gh_url", "pages_url", "toml_set",
    "DEFAULT_LABEL_GROUPS", "PYPROJ", "INIT_PY",
]

import json, os, re, shlex, subprocess
import tomlkit
from dataclasses import dataclass, field
from typing import Literal

from fastcore.all import *  # Path, nested_idx, partial, run, repo_details, call_parse, CliError
from fastcore.project import *
from fastcore.project import find_pkg_path as _fc_find_pkg_path

DEFAULT_LABEL_GROUPS = dict(breaking="Breaking Changes", enhancement="New Features", bug="Bugs Squashed")
PYPROJ = "pyproject.toml"
INIT_PY = "__init__.py"
_MARKER_TYPES = {PYPROJ: "py", "package.json": "npm", "Cargo.toml": "crate"}


def _req_marker(fname: str, start: Path | None = None) -> Path:
    if d := find_file_parents(fname, start): return (d/fname).resolve()
    raise FileNotFoundError(f"Could not find {fname} (searched parents from {Path(start or '.').expanduser().resolve()})")


def _version_files(root: Path, ship: dict) -> list[Path]:
    "Synchronized version copies from `[tool.fastship].version-files`, resolved against `root`."
    files = ship.get("version-files") or []
    if not isinstance(files, list) or not all(isinstance(o, str) for o in files):
        raise ValueError("[tool.fastship].version-files must be a list of paths")
    return [root/o for o in files]


def _cargo_version_section(manifest: Path) -> str:
    "The version section in Cargo.toml: package, inherited workspace, or virtual workspace."
    data = manifest.read_toml()
    ver = (data.get("package") or {}).get("version")
    inherited = isinstance(ver, dict) and ver.get("workspace") is True
    virtual = "workspace" in data and "package" not in data
    return "workspace.package" if inherited or virtual else "package"


def _cargo_version(manifest: Path) -> str:
    "Read the version from Cargo.toml, following `version.workspace = true` to `[workspace.package]`."
    sec = _cargo_version_section(manifest)
    ver = nested_idx(manifest.read_toml(), *sec.split("."), "version")
    if not isinstance(ver, str) or not ver: raise ValueError(f"Could not find [{sec}].version in {manifest}")
    return ver


def _read_version(init_file: Path) -> str:
    if not init_file.exists(): raise FileNotFoundError(f"Missing {init_file}")
    if (v := read_version(init_file)) is None: raise ValueError(f'Could not find __version__ = "..." in {init_file}')
    return v


"""## Configuration

Each config dataclass reads its `version` property fresh from disk on every access."""


@dataclass
class PyprojectConfig:
    "Common settings loaded from a `pyproject.toml` project and its `[tool.fastship]` table."
    root: Path # Project root directory containing `pyproject.toml`
    pyproject: Path # Resolved path to `pyproject.toml`
    data: dict # Parsed `pyproject.toml` dictionary
    branch: str # Release git branch
    changelog_file: Path # Path to `CHANGELOG.md` (or `[tool.fastship].changelog_file`)
    version_files: list[Path] # Extra files from `[tool.fastship].version-files` updated on bump


@dataclass
class ShipConfig(PyprojectConfig):
    "Configuration for a Python, `nbdev`, Zig, or GitHub-only project."
    pkg: str | None # Package import directory name, or `None` for GitHub-only projects
    pkg_path: Path | None # Path to the package directory, or `None` for GitHub-only projects
    init_file: Path | None # Path to `pkg/__init__.py`, or `None` for GitHub-only projects
    wheel_only: bool # Whether `[tool.fastship].wheel-only` skips sdist builds

    @property
    def version(self) -> str:
        "Current version read fresh from `[project].version`, or `__version__` in `init_file`."
        return nested_idx(self.pyproject.read_toml(), "project", "version") or _read_version(self.init_file)

    @property
    def gh_only(self) -> bool:
        "Return `True` when this project has no Python package and releases on GitHub only."
        return self.pkg is None


@dataclass
class RustConfig(PyprojectConfig):
    "Configuration for a maturin/PyO3 project whose version lives in `Cargo.toml`."
    manifest_path: Path # Path to the Cargo manifest holding the package or workspace version

    @property
    def version(self) -> str:
        "Current version read fresh from `[package]` or `[workspace.package]` in `manifest_path`."
        return _cargo_version(self.manifest_path)


@dataclass
class NpmConfig:
    "Configuration for an npm-only project (`package.json` with no closer `pyproject.toml`)."
    root: Path # Project root directory containing `package.json`
    pkg_json: Path # Resolved path to `package.json`
    name: str # Package `name` field from `package.json`
    branch: str # Release git branch

    @property
    def version(self) -> str:
        "Current `version` string read fresh from `pkg_json`."
        v = self.pkg_json.read_json().get("version")
        if not v: raise ValueError(f"No version field found in {self.pkg_json}")
        return v


@dataclass
class CrateConfig:
    "Configuration for a pure-Rust crate (`Cargo.toml` with no closer `pyproject.toml`)."
    root: Path # Crate root directory containing `Cargo.toml`
    manifest_path: Path # Resolved path to `Cargo.toml`
    name: str # Crate `[package].name` from `Cargo.toml`
    branch: str # Release git branch
    version_files: list[Path] = field(default_factory=list) # Optional extra synchronized version files

    @property
    def version(self) -> str:
        "Current version read fresh from `[package]` or `[workspace.package]` in `manifest_path`."
        return _cargo_version(self.manifest_path)


def _pyproject_settings(pyproj: Path, data: dict) -> dict:
    "Fields shared by `ShipConfig` and `RustConfig`, read from `pyproj` and its `[tool.fastship]` table."
    root, ship = pyproj.parent, ship_cfg(data)
    return dict(root=root, pyproject=pyproj, data=data, branch=branch(ship),
        changelog_file=root/ship.get("changelog_file", "CHANGELOG.md"), version_files=_version_files(root, ship))


def get_config(
    start: str | Path | None = None, # Directory to search upward from (defaults to current working directory)
) -> ShipConfig: # Loaded Python or GitHub-only project configuration
    """Load `ShipConfig` from the nearest `pyproject.toml`.

    Supports dynamic `__init__.py` versions, static `[project].version`, and GitHub-only projects with no package directory. Refuses uv workspace roots (`CliError`) and requires `[tool.fastship].release` to be `"tag"` when set.
    """
    pyproj = find_pyproject(start)
    root, data = pyproj.parent, pyproj.read_toml()
    pkg = pkg_path = init_file = None
    if gh_only(root, data):
        if is_uv_workspace(data): raise CliError(f"{pyproj} is a uv workspace root. It has no package to release.")
    else:
        pkg_path = find_pkg_path(root, data)
        pkg, init_file = pkg_path.name, pkg_path/INIT_PY
    ship = ship_cfg(data)
    if ship.get("release") not in (None, "tag"): raise ValueError('[tool.fastship].release must be "tag" when set')
    return ShipConfig(pkg=pkg, pkg_path=pkg_path, init_file=init_file, wheel_only=ship.get("wheel-only", False), **_pyproject_settings(pyproj, data))


def get_rs_config(
    start: str | Path | None = None, # Directory to search upward from (defaults to current working directory)
) -> RustConfig: # Loaded maturin/PyO3 project configuration
    """Load `RustConfig` for a maturin/PyO3 project.

    Reads the Cargo manifest path from `[tool.fastship.rs].manifest_path`, defaulting to `Cargo.toml` next to `pyproject.toml`. Requires `[project].dynamic` to include `"version"` with no static `[project].version`.
    """
    pyproj = find_pyproject(start)
    data = pyproj.read_toml()
    proj = data.get("project") or {}
    if proj.get("version") is not None: raise ValueError(f'{pyproj} must use Cargo.toml for ship-rs versions; remove [project].version')
    dyn = proj.get("dynamic") or []
    if not isinstance(dyn, list) or "version" not in dyn: raise ValueError(f'{pyproj} must set [project].dynamic = ["version"] for ship-rs commands')
    manifest_path = pyproj.parent / (nested_idx(ship_cfg(data), "rs", "manifest_path") or "Cargo.toml")
    return RustConfig(manifest_path=manifest_path, **_pyproject_settings(pyproj, data))


def get_npm_config(
    start: str | Path | None = None, # Directory to search upward from (defaults to current working directory)
) -> NpmConfig: # Loaded npm project configuration
    "Load `NpmConfig` from the nearest `package.json`."
    pkg_json = _req_marker("package.json", start)
    return NpmConfig(root=pkg_json.parent, pkg_json=pkg_json, name=pkg_json.read_json().get("name", ""), branch=branch())


def get_crate_config(
    start: str | Path | None = None, # Directory to search upward from (defaults to current working directory)
) -> CrateConfig: # Loaded pure-Rust crate configuration
    "Load `CrateConfig` from the nearest `Cargo.toml`."
    manifest = _req_marker("Cargo.toml", start)
    name = nested_idx(manifest.read_toml(), "package", "name") or ""
    return CrateConfig(root=manifest.parent, manifest_path=manifest, name=name, branch=branch())


"## Version bumping"


def _write_config_version(cfg: ShipConfig, version: str):
    "Write `version` to `[project].version` when the pyproject sets it statically, else to `__version__` in the package's `__init__.py`."
    if nested_idx(cfg.pyproject.read_toml(), "project", "version") is not None: toml_set(cfg.pyproject, "project", {"version": version})
    else: set_version(cfg.init_file, version)


def _bump(old: str, write, version_files: list[Path] = (), part: int = None, unbump: bool = False) -> str:
    "Bump `old`, write the new version with `write`, and replace `old` in each of `version_files`, printing both versions."
    print(f"Old version: {old}")
    new = bump_version(old, part=part, unbump=unbump)
    copies = version_copies(old, version_files)
    write(new)
    for p, text in copies.items(): p.write_text(text.replace(old, new), encoding="utf-8")
    print(f"New version: {new}")
    return new


def _npm_bump(part: int = None, unbump: bool = False):
    cfg = get_npm_config()
    return _bump(cfg.version, partial(write_npm_version, cfg.pkg_json), part=part, unbump=unbump)


@call_parse
def ship_bump(
    part: int = None, # Semver part from the left (`0` major, `1` minor, `2` patch); defaults to `.postN` when present, else patch (`2`)
    unbump: bool = False, # Decrement instead of incrementing
):
    """Bump the project version in place and sync `[tool.fastship].version-files`.

    Detects the project type from the nearest marker (`package.json`, `Cargo.toml`, or `pyproject.toml`), updates the owning version file, and runs `nbdev-export` afterward for `nbdev` Python projects whose version lives in `__init__.py`.

    Supplying `part` drops any `.postN` suffix before bumping that component.

    ```bash
    ship-bump                  # 0.1.0 -> 0.1.1, or 0.1.0.post1 -> 0.1.0.post2
    ship-bump --part 1         # 0.1.0.post2 -> 0.2.0
    ship-bump --part 2 --unbump
    ```
    """
    ftype, pyproj = find_project()
    if ftype == "npm": _npm_bump(part=part, unbump=unbump)
    elif ftype == "crate": cargo_bump(get_crate_config(), part=part, unbump=unbump)
    elif project_type(pyproj.parent, (data := pyproj.read_toml())) == "rust": cargo_bump(get_rs_config(), part=part, unbump=unbump)
    else:
        cfg = get_config()
        _bump(cfg.version, partial(_write_config_version, cfg), cfg.version_files, part, unbump)
        if is_nbdev_py(pyproj.parent, data): run("nbdev-export")


def cargo_bump(
    cfg: RustConfig | CrateConfig, # Loaded Rust or crate configuration
    part: int = None, # Semver part from the left (`0` major, `1` minor, `2` patch); `None` bumps `.postN` if present else patch
    unbump: bool = False, # Decrement the version instead of incrementing
) -> str: # The new version string
    """Bump the version in `cfg.manifest_path` (`[package]` or `[workspace.package]` when inherited) and any `cfg.version_files`.

    Prints old and new versions and updates `Cargo.toml` in place without rebuilding.
    """
    write = lambda v: toml_set(cfg.manifest_path, _cargo_version_section(cfg.manifest_path), {"version": v})
    return _bump(cfg.version, write, cfg.version_files, part, unbump)


def version_copies(
    old: str, # Exact current version string expected once per file
    version_files: list[Path], # Synchronized files to validate and read
) -> dict[Path, str]: # Mapping of each path to its full text
    "Read synchronized `version_files` and raise `ValueError` unless `old` appears exactly once in each before any write."
    copies = {p: p.read_text(encoding="utf-8") for p in version_files}
    for p, text in copies.items():
        if text.count(old) != 1: raise ValueError(f"Expected exactly one {old!r} in {p}")
    return copies


def write_npm_version(
    pkg_json: Path, # Path to `package.json`
    version: str, # New version string to write
):
    "Rewrite the top-level `version` field in `pkg_json`, preserving existing indentation."
    txt = pkg_json.read_text(encoding="utf-8")
    data = json.loads(txt)
    if "version" not in data: raise ValueError(f"No version field found in {pkg_json}")
    data["version"] = version
    m = re.search(r'^\n*\{\r?\n([ \t]+)"', txt)
    pkg_json.write_text(json.dumps(data, indent=m.group(1) if m else 2, ensure_ascii=False) + "\n", encoding="utf-8")


"## Project detection"

def find_project(
    start: Path | None = None, # Starting directory (defaults to current working directory)
) -> tuple[Literal["py", "npm", "crate"], Path]: # `(kind, marker_path)` for the nearest project marker
    """Find the nearest project marker walking up from `start`.

    Checks `pyproject.toml` (`"py"`), `package.json` (`"npm"`), and `Cargo.toml` (`"crate"`). When multiple markers live in the same directory, priority follows that order.
    """
    hits = [(d, f) for f in _MARKER_TYPES if (d := find_file_parents(f, start))]
    if not hits: raise FileNotFoundError(f"Could not find {' or '.join(_MARKER_TYPES)}")
    d, f = max(hits, key=lambda x: len(x[0].parts))
    return _MARKER_TYPES[f], (d/f).resolve()


def project_type(
    root: Path, # Project root directory
    data: dict, # Parsed `pyproject.toml` dictionary
) -> Literal["rust", "zig", "python"]: # Detected project kind
    """Classify a `pyproject.toml` project as `"rust"`, `"zig"`, or `"python"`.

    Returns `"rust"` when `Cargo.toml` exists in `root` or `is_maturin_project(data)` is true, `"zig"` when `[build-system].requires` includes `ziglang`, and `"python"` otherwise.
    """
    if (root/"Cargo.toml").exists() or is_maturin_project(data): return "rust"
    reqs = nested_idx(data, "build-system", "requires") or []
    if any(re.match(r"^ziglang(?:\W|$)", o) for o in reqs): return "zig"
    return "python"


def find_pkg_path(
    root: Path, # Project root directory
    data: dict, # Parsed `pyproject.toml` dictionary
) -> Path: # Path to the Python package directory
    """Locate the Python package directory under `root`.

    Honors `[tool.fastship].package` before falling back to `fastcore.project.find_pkg_path` (`[project].name` and setuptools discovery).
    """
    return _fc_find_pkg_path(root, data, pkg=ship_cfg(data).get("package"))


def gh_only(
    root: Path, # Project root directory
    data: dict, # Parsed `pyproject.toml` dictionary
) -> bool: # `True` when released on GitHub only (no PyPI build)
    """Return `True` when a project defines a static `[project].version` and has no Python package to build.

    Projects with `[tool.fastship].package` set always return `False`.
    """
    if nested_idx(data, "project", "version") is None or ship_cfg(data).get("package"): return False
    try: find_pkg_path(root, data)
    except FileNotFoundError: return True
    return False


def is_maturin_project(
    data: dict, # Parsed `pyproject.toml` dictionary
) -> bool: # `True` when `maturin` is configured as build backend, build requirement, or `[tool.maturin]`
    "Return `True` when `pyproject.toml` `data` configures a maturin/PyO3 build."
    bs = data.get("build-system") or {}
    return "maturin" in (bs.get("build-backend") or "") or any("maturin" in r for r in bs.get("requires") or ()) or bool(nested_idx(data, "tool", "maturin"))


def is_nbdev(
    data: dict, # Parsed `pyproject.toml` dictionary
) -> bool: # `True` when `[tool.nbdev]` is present
    "Return `True` when `pyproject.toml` `data` defines a `[tool.nbdev]` table."
    return "nbdev" in (data.get("tool") or {})


def is_nbdev_py(
    root: Path, # Project root directory
    data: dict, # Parsed `pyproject.toml` dictionary
) -> bool: # `True` for `nbdev` Python projects storing `__version__` in `__init__.py`
    "Return `True` for `nbdev` Python projects without a static `[project].version`."
    return (nested_idx(data, "project", "version") is None and is_nbdev(data)
        and project_type(root, data) == "python" and not gh_only(root, data))


def ship_cfg(
    data: dict, # Parsed `pyproject.toml` dictionary
) -> dict: # `[tool.fastship]` table, or `{}` when absent
    "Return the `[tool.fastship]` table from parsed `pyproject.toml` `data`."
    return nested_idx(data, "tool", "fastship") or {}


"## Git and TOML helpers"

def branch(
    ship: dict = None, # `[tool.fastship]` table from `ship_cfg(data)`
) -> str: # Release branch name
    """Resolve the target git branch.

    Checks `[tool.fastship].branch`, then `$FASTSHIP_BRANCH`, then the current git branch, falling back to `"main"`.
    """
    return (ship or {}).get("branch") or os.getenv("FASTSHIP_BRANCH") or git_cmd("branch --show-current", "main")


def parse_repo(
    repo: str = None, # Explicit `"OWNER/REPO"` slug, bare repo name, or `None`
    path: Path = None, # Directory to inspect git `remote.origin.url` in
) -> tuple[str | None, str | None]: # `(owner, repo_name)`, with `None` elements if unresolved
    """Parse an `'OWNER/REPO'` string, falling back to the git `origin` remote in `path`.

    ```{python}
    parse_repo("AnswerDotAI/fastship")  # ('AnswerDotAI', 'fastship')
    ```
    """
    if repo and "/" in repo: return tuple(repo.split("/", 1))
    try: g_owner, g_repo = repo_details(git_cmd("config --get remote.origin.url", path=path))
    except Exception: g_owner = g_repo = None
    return g_owner, repo or g_repo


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


def gh_url(
    org: str, # GitHub owner or organization
    proj: str, # Repository name
) -> str: # Repository URL without trailing slash
    "Build the GitHub repository URL `https://github.com/{org}/{proj}`."
    return f"https://github.com/{org}/{proj}"


def pages_url(
    org: str, # GitHub owner or organization
    proj: str, # Repository name
) -> str: # GitHub Pages URL ending with `/`
    "Build the GitHub Pages URL `https://{org}.github.io/{proj}/`."
    return f"https://{org}.github.io/{proj}/"


def toml_set(
    p: Path, # Path to the TOML file to update in place
    section: str, # Dotted table name, e.g. `"tool.fastship"` or `"project.urls"`
    items: dict, # Key/value pairs to write into `[section]`
    replace: bool = True, # Overwrite keys that already exist (matched case-insensitively)
):
    """Write `items` into dotted `[section]` of TOML file `p`, preserving comments and formatting.

    Creates missing parent tables as super-tables and skips rewriting `p` when nothing changed.
    """
    doc = tomlkit.parse(p.read_text(encoding="utf-8"))
    tbl, parts = doc, section.split(".")
    for k in parts[:-1]: tbl = tbl.setdefault(k, tomlkit.table(is_super_table=True))
    tbl = tbl.setdefault(parts[-1], tomlkit.table())
    existing = {k.lower(): k for k in tbl}
    for k, v in items.items():
        if k.lower() in existing:
            if replace: tbl[existing[k.lower()]] = v
        else: tbl[k] = v
    write_if_changed(p, tomlkit.dumps(doc))


r"""#| hide
```{python}
assert parse_repo("AnswerDotAI/fastship") == ("AnswerDotAI", "fastship")
assert gh_url("AnswerDotAI", "fastship") == "https://github.com/AnswerDotAI/fastship"
assert pages_url("AnswerDotAI", "fastship") == "https://AnswerDotAI.github.io/fastship/"
```
"""
