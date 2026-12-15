"""Project scaffolding, existing-project adoption, and local native wheel builds.

`ship_new` creates a plain Python project by default, or selects another starter via `--kind` (`python`, `maturin`, `crate`, `zig`, `site`) with optional `--nb` notebook authoring in `ship/`. `ship_rs_init` and `ship_npm_init` wire packaging and CI in existing repositories without modifying application source files. `ship_rs_build` and `ship_zig_build` build local native wheels through `uv build --wheel` and the project's configured PEP 517 backend.

```bash
ship-new my-project
ship-new my-project --nb
ship-new my-rust-ext --kind maturin --nb
ship-new my-blog --kind site
```
"""
# - order: 3
# - title: Project scaffolding and native builds

__all__ = ["ship_new", "ship_rs_init", "ship_npm_init", "ship_rs_build", "ship_zig_build"]

import importlib.resources, json, re, shlex, shutil, subprocess
from pathlib import Path

from fastcore.all import *  # Path, nested_idx, call_parse, CliError, write_if_changed, ...

from .config import (DEFAULT_LABEL_GROUPS, branch as default_branch, find_project, get_config,
    gh_url, git_cmd, is_maturin_project, pages_url, project_type, read_ship_cfg, toml_set, write_npm_version)
from .ghpages import docs_workflow, fastws_docs_install
from .release import CHANGELOG_TMPL, _build_dist

_NEW_VERSION = "0.1.0"
_GH_ORG = "AnswerDotAI"
_LICENSE = "Apache-2.0"
_SETUPTOOLS_REQ = "setuptools>=77"
_ZIG_REQ = "ziglang==0.16.0"
_MATURIN_REQ = "maturin>=1.13,<2.0"
_FASTWS_REQ = "fastws-cli>=0.0.42"
_RS_DEV_DEPS = ["fastship", _MATURIN_REQ, _FASTWS_REQ, "pytest"]
_PIP_DEV = "uv pip install -e '.[dev]'"
_PY_CLASSIFIERS = ["Programming Language :: Python :: 3", "Programming Language :: Python :: 3 :: Only"]
_TAG_RELEASE = "`ship-release` pushes a `v<version>` tag, which starts the release workflow in GitHub Actions, then bumps the version."
_RS_EDITION = "2024"
_DEFAULT_DESCS = dict(python="A Python package", maturin="A PyO3 package", crate="A Rust crate",
    zig="A Zig-backed Python package", site="A fastship website")
_CRATES_FIRST = "For the first release, publish manually with a token (`cargo publish`), then add this repo's `ci.yml` as a trusted publisher in the crate's crates.io settings. Later tags publish through CI without a token."


def _slug(name: str, sep: str = "_", lower: bool = False) -> str:
    s = re.sub(r"[^0-9A-Za-z]+", sep, name.lower() if lower else name).strip(sep) or "pkg"
    return f"pkg{sep}{s}" if s[0].isdigit() else s


def _names(name: str, package: str = None) -> tuple[str, str]:
    dist = _slug(name, "-", lower=True)
    return dist, package or _slug(dist)


def _authors_toml(proj_name: str) -> str:
    import tomlkit
    name, email = git_cmd("config --get user.name"), git_cmd("config --get user.email")
    t = tomlkit.inline_table()
    t["name"] = name or f"{proj_name} contributors"
    if name and email: t["email"] = email
    return t.as_string()


def _read_asset(name: str) -> str: return importlib.resources.files("fastship").joinpath(*Path(name).parts).read_text(encoding="utf-8")


def _scaffold(root: Path, files: dict, force: bool = False) -> Path:
    root = root.expanduser()
    if root.exists():
        if not force: raise FileExistsError(f"{root} already exists (use force=True to overwrite)")
        shutil.rmtree(root)
    files = {"LICENSE": _read_asset("LICENSE"), ".gitignore": _template_gitignore(), **files}
    for name, text in files.items(): (root / name).mk_write(text)
    return root


def _created(root: Path, *cmds: str) -> Path:
    print(f"Created {root}")
    print(f"Next:\n  cd {root}")
    for o in cmds: print(f"  {o}")
    if (root / ".github/workflows/docs.yml").is_file(): print("  ship-pages  # Run once after adding a GitHub remote")
    return root


def _bash(*cmds: str) -> str: return "```bash\n%s\n```" % "\n".join(cmds)


def _md(title: str, intro: str, sections: dict) -> str:
    return "\n\n".join([f"# {title}", *([intro] if intro else []), *(f"## {k}\n\n{v}" for k, v in sections.items())]) + "\n"


def _tag_readme(proj: str, intro: str, test: str, notes: str, setup: tuple = (_PIP_DEV,), build: str = None) -> str:
    sections = {"Development": _bash(*setup, test)}
    if build: sections["Build"] = _bash(build)
    sections["Release"] = f"{_bash(test, 'ship-release')}\n\n{_TAG_RELEASE} {notes}"
    return _md(proj, intro, sections)


def _nb_json(cells: list) -> str:
    from fastcore.nbio import nb2str, new_nb
    return nb2str(new_nb(cells)) + "\n"


def _starter_nbs(proj: str, pkg: str, desc: str) -> dict[str, str]:
    from fastcore.nbio import mk_cell
    idx = [mk_cell(f"# {proj}\n\n> {desc}", "markdown"),
        mk_cell(f"## Install\n\n```bash\npip install {proj}\n```", "markdown")]
    core = [mk_cell("# core\n\n> Core functionality", "markdown"),
        mk_cell("#| default_exp core"),
        mk_cell('def hello(name: str) -> str:\n    "Return a greeting for `name`."\n    return f"Hello, {name}!"', metadata={"nbdev": {"export": "true"}}),
        mk_cell('assert hello("fastship") == "Hello, fastship!"'),
        mk_cell("#| hide\n#| eval: false\nimport fastship; fastship.ship_export()")]
    return {"ship/index.ipynb": _nb_json(idx), "ship/00_core.ipynb": _nb_json(core)}


def _pyproject(proj: str, desc: str, gh_org: str, classifiers: list, dev: list, tool: list = (),
    deps: list = (), requires: list = (_SETUPTOOLS_REQ,), backend: str = "setuptools.build_meta",
    license: str = None, ship: dict = None, extras: dict = None, pkg: str = None) -> str:
    import tomlkit
    url = gh_url(gh_org, proj)
    tv = lambda v: tomlkit.item(list(v) if isinstance(v, tuple) else v).as_string()
    fs = ["[tool.fastship]\n" + "\n".join(f"{k} = {tv(v)}" for k, v in ship.items())] if ship else []
    ep = [f'[project.entry-points.fastship]\n{pkg} = "{pkg}._modidx:d"'] if pkg else []
    return "\n\n".join([
        f"[build-system]\nrequires = {tv(requires)}\nbuild-backend = {tv(backend)}",
        f"""[project]
name = {tv(proj)}
dynamic = ["version"]
description = {tv(desc)}
readme = "README.md"
requires-python = ">=3.11"
license = {license or tv(_LICENSE)}
authors = [{_authors_toml(proj)}]
classifiers = {tv(classifiers)}
dependencies = {tv(deps)}""",
        "[project.optional-dependencies]\n" + "\n".join(f"{k} = {tv(v)}" for k, v in ({**(extras or {}), "dev": dev}).items()),
        f'[project.urls]\nHomepage = {tv(url)}\nDocumentation = {tv(pages_url(gh_org, proj))}\nRepository = {tv(url)}\nIssues = {tv(f"{url}/issues")}',
        *ep, *fs, *tool,
    ]) + "\n"


def _setuptools_tables(pkg: str) -> list[str]:
    return [f'[tool.setuptools.dynamic]\nversion = {{ attr = "{pkg}.__version__" }}', f'[tool.setuptools.packages.find]\ninclude = ["{pkg}"]']


def _cargo_package(proj: str, desc: str, gh_org: str, inherit: bool = False) -> str:
    version, edition = ("version.workspace = true", "edition.workspace = true") if inherit else (f'version = "{_NEW_VERSION}"', f'edition = "{_RS_EDITION}"')
    return "\n".join(["[package]", f'name = "{proj}"', version, edition, f'license = "{_LICENSE}"',
        f'description = "{desc}"', f'repository = "{gh_url(gh_org, proj)}"'])


def _template_npm_workflow(py: bool = True, has_build: bool = False, has_deps: bool = False) -> str:
    steps = ["      - uses: actions/checkout@v7"]
    if py: steps.append("      - uses: AnswerDotAI/workflows/setup-uv@master\n        with:\n          python-version: '3.13'")
    steps.append("      - uses: actions/setup-node@v7\n        with:\n          node-version: 'lts/*'\n          registry-url: https://registry.npmjs.org")
    if py and has_build: steps.append("      - run: uv pip install --system -e '.[dev]'")
    if has_build and has_deps: steps.append("      - run: npm install")
    if has_build: steps.append("      - run: npm run build")
    if py: steps.append("      - run: uv build --clear")
    steps.append("      - run: npm publish")
    if py: steps.append("      - uses: pypa/gh-action-pypi-publish@release/v1")
    gh_with = "\n          files: dist/*" if py else ""
    steps.append(f"      - uses: softprops/action-gh-release@v3\n        with:{gh_with}\n          generate_release_notes: true")
    return _read_asset("templates/ci-npm.yml").replace("__STEPS__", "\n".join(steps))


_RS_HELLO = """pub fn hello(name: &str) -> String {
    format!("Hello, {name}!")
}
"""


def _template_init_hdr(desc: str) -> str: return f"{json.dumps(desc)}\n# - title: Top-level API\n\n"


def _template_pyproject(proj_name: str, pkg_name: str, desc: str, gh_org: str, nb: bool = False) -> str:
    ship = {"lib-path": pkg_name, "to-meta": ["export"]} if nb else None
    return _pyproject(proj_name, desc, gh_org, _PY_CLASSIFIERS, ["fastship"], _setuptools_tables(pkg_name), ship=ship, pkg=pkg_name)


def _template_readme(proj_name: str, pkg_name: str, desc: str) -> str:
    labels = ", ".join(f"`{o}`" for o in DEFAULT_LABEL_GROUPS)
    bump = _bash("ship-bump --part 2   # patch", "ship-bump --part 1   # minor", "ship-bump --part 0   # major")
    return _md(proj_name, desc, dict(
        Development=_bash(_PIP_DEV, "ship-test"),
        Versioning=f"Version lives in `{pkg_name}/__init__.py` as `__version__`.\nBump it with:\n\n{bump}",
        Release=f"1) Ensure your GitHub issues are labeled ({labels}).\n2) Run:\n\n{_bash('ship-release')}"))


def _template_gitignore() -> str:
    return """__pycache__/
*.py[cod]
*.so
*.egg-info/
tags
target/
dist/
build/
_docs/
.venv/
venv/
.env
.DS_Store
.ipynb_checkpoints/
Cargo.lock
"""


def _template_manifest(*extra: str) -> str: return "\n".join(["include README.md", "include LICENSE", *extra]) + "\n"


def _template_rs_pyproject(proj_name: str, pkg_name: str, desc: str, gh_org: str, nb: bool = False) -> str:
    maturin = f'[tool.maturin]\nmanifest-path = "py/Cargo.toml"\npython-source = "python"\nmodule-name = "{pkg_name}._core"'
    uv = '[tool.uv]\ncache-keys = [{ file = "pyproject.toml" }, { file = "Cargo.toml" }, { file = "py/Cargo.toml" }]'
    classifiers = ["Programming Language :: Rust", "Programming Language :: Python :: Implementation :: CPython"]
    ship = {"lib-path": f"python/{pkg_name}", "to-meta": ["export"]} if nb else None
    return _pyproject(proj_name, desc, gh_org, classifiers, ["fastship", _MATURIN_REQ, f"{proj_name}[test]"],
        [maturin, uv, '[tool.pytest.ini_options]\ntestpaths = ["tests"]'], extras=dict(test=[_FASTWS_REQ, "pytest"]),
        requires=[_MATURIN_REQ, _FASTWS_REQ], backend="fastws.build_backend", license='{text = "%s"}' % _LICENSE, ship=ship, pkg=pkg_name)


def _template_cargo_toml(proj_name: str, pkg_name: str, desc: str, gh_org: str) -> str:
    return f"""[workspace]
members = ["py"]
default-members = [".", "py"]

[workspace.package]
version = "{_NEW_VERSION}"
edition = "{_RS_EDITION}"

{_cargo_package(proj_name, desc, gh_org, inherit=True)}

[lib]
name = "{pkg_name}"
test = false
doctest = false

[dependencies]

[profile.test]
inherits = "release"

[profile.release]
lto = false
codegen-units = 16

[profile.release.package.{proj_name}]
incremental = true

[profile.release.package.{proj_name}-py]
incremental = true

[profile.dist]
inherits = "release"
lto = "thin"
incremental = false
strip = true

[profile.dist.package.{proj_name}]
incremental = false

[profile.dist.package.{proj_name}-py]
incremental = false
"""


def _template_py_cargo_toml(proj_name: str) -> str:
    return f"""[package]
name = "{proj_name}-py"
version.workspace = true
edition.workspace = true
publish = false

[lib]
crate-type = ["cdylib", "rlib"]
test = false
doctest = false

[dependencies]
{proj_name} = {{ path = ".." }}
pyo3 = {{ version = ">=0.29", features = ["extension-module", "abi3-py311"] }}

[build-dependencies]
pyo3-build-config = ">=0.29"
"""


def _template_rs_lib(pkg_name: str) -> str:
    return f"""use pyo3::prelude::*;

#[pyfunction(name = "hello")]
fn py_hello(name: &str) -> String {{
    {pkg_name}::hello(name)
}}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {{
    m.add_function(wrap_pyfunction!(py_hello, m)?)?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}}
"""


def _template_rs_init(desc: str) -> str:
    return _template_init_hdr(desc) + """from ._core import __version__, hello

__all__ = ["__version__", "hello"]
"""


def _template_rs_test(pkg_name: str) -> str:
    return f"""from {pkg_name} import hello

def test_hello():
    assert hello("fastship") == "Hello, fastship!"
"""


def _template_rs_rust_test(pkg_name: str) -> str:
    return f"""#[test]
fn hello_works() {{
    assert_eq!({pkg_name}::hello("fastship"), "Hello, fastship!");
}}
"""


def _template_rs_readme(proj_name: str, desc: str, test: str, build: str) -> str:
    return _tag_readme(proj_name, desc, test,
        "On a version tag, the workflow builds the wheels and sdist, then publishes the crate to crates.io and the wheels and sdist to GitHub and PyPI. " + _CRATES_FIRST, build=build)


def _template_rs_dev(test: str, build: str) -> str:
    return _md("Development", "", {
        "Commands": _bash(test, build),
        "Layout": "The root package is a pure Rust crate, published to crates.io. Rust users who depend on it never build PyO3. The Python extension is the `py` package. It depends on the root crate, is never published, and maturin builds it through `[tool.maturin].manifest-path`.",
        "Versioning": 'The canonical version lives in `[workspace.package]` in `Cargo.toml`, which both crates inherit. `pyproject.toml` gets the Python package version from Cargo via `dynamic = ["version"]`.',
        "Build profiles": "uv builds, `cargo develop`, and `cargo test --release` share the incremental `release` profile (`lto = false`, 16 codegen units) for fast local iteration. CI builds distributed wheels with `dist`, which enables thin LTO, disables incremental compilation, and strips the result.",
        "Release": f"1. Run `{test}`.\n2. Confirm the release version in `Cargo.toml` (`[workspace.package].version`).\n3. Run `ship-release`.\n\n{_TAG_RELEASE}"})

def _template_zig_pyproject(proj_name: str, pkg_name: str, desc: str, gh_org: str, nb: bool = False) -> str:
    ship = {"wheel-only": True, **({"lib-path": pkg_name, "to-meta": ["export"]} if nb else {})}
    return _pyproject(proj_name, desc, gh_org, _PY_CLASSIFIERS, ["fastship", "cibuildwheel~=3.4", _ZIG_REQ, "pytest"],
        _setuptools_tables(pkg_name) + [f'[tool.setuptools.package-data]\n{pkg_name} = ["_lib/*"]',
            '[tool.cibuildwheel]\nbuild = "cp311-*"\nskip = "*-musllinux_* *-win32"\ntest-requires = "pytest"\ntest-command = "pytest {project}/tests"',
            '[tool.cibuildwheel.macos]\nenvironment = { MACOSX_DEPLOYMENT_TARGET = "13.0" }'],
        deps=["cffi"], requires=[_SETUPTOOLS_REQ, _ZIG_REQ], ship=ship, pkg=pkg_name)


def _template_zig_setup() -> str:
    return """import subprocess,sys
from pathlib import Path
from setuptools import Distribution,setup
from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel

class BinaryDistribution(Distribution):
    def has_ext_modules(self): return True

class BinaryWheel(_bdist_wheel):
    def get_tag(self):
        _,_,plat = super().get_tag()
        return 'py3','none',plat

    def run(self):
        subprocess.run([sys.executable, str(Path(__file__).with_name('build_lib.py'))], check=True)
        super().run()

setup(cmdclass={'bdist_wheel': BinaryWheel}, distclass=BinaryDistribution)
"""


def _template_zig_libpath(pkg_name: str) -> str:
    return """import sys
from pathlib import Path

LIB_PATH = Path(__file__).parent/"_lib"/{"darwin": "lib%(pkg)s.dylib", "win32": "%(pkg)s.dll"}.get(sys.platform, "lib%(pkg)s.so")
""" % dict(pkg=pkg_name)


def _template_zig_build(pkg_name: str) -> str:
    return """import importlib.metadata,runpy,subprocess,sys,tomllib
from pathlib import Path

ROOT = Path(__file__).parent

def main():
    with open(ROOT/"pyproject.toml", "rb") as f: reqs = tomllib.load(f)["build-system"]["requires"]
    version = next(o.split("==")[1] for o in reqs if o.startswith("ziglang=="))
    if (found := importlib.metadata.version("ziglang")) != version: sys.exit(f"ziglang is {found}; expected {version}")
    out = runpy.run_path(str(ROOT/"%s"/"_libpath.py"))["LIB_PATH"]
    out.parent.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-m", "ziglang", "build-lib", "src/lib.zig", "-dynamic", "-O", "ReleaseFast", f"-femit-bin={out}"], cwd=ROOT, check=True)
    print(f"Bundled: {out.name}")

if __name__ == "__main__": main()
""" % pkg_name


def _template_zig_lib() -> str:
    return """export fn add(a: c_int, b: c_int) c_int {
    return a + b;
}
"""


def _template_zig_ffi() -> str:
    return """from cffi import FFI
from ._libpath import LIB_PATH

ffi = FFI()
ffi.cdef("int add(int a, int b);")
lib = ffi.dlopen(str(LIB_PATH))

def add(a, b): return lib.add(a, b)
"""


def _template_zig_init(desc: str) -> str:
    return _template_init_hdr(desc) + f"""__version__ = "{_NEW_VERSION}"

from ._ffi import add

__all__ = ["add"]
"""


def _template_zig_test(pkg_name: str) -> str:
    return f"""from {pkg_name} import add

def test_add(): assert add(2, 3) == 5
"""


def _template_zig_readme(proj_name: str, desc: str, test: str, build: str) -> str:
    return _tag_readme(proj_name, desc, test,
        "The workflow builds one Python-ABI-independent wheel for each supported platform and publishes the wheels to GitHub and PyPI.", build=build)


def _template_zig_dev(test: str, build: str) -> str:
    return _md("Development", "`src/lib.zig` exports the C ABI consumed by the CFFI declarations in the Python package. `build_lib.py` compiles the shared library to the path in `_libpath.py`, which the package loads.",
        {"Commands": _bash(test, build), "Release": _TAG_RELEASE})

def _template_crate_lib() -> str:
    return _RS_HELLO + """
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hello_works() {
        assert_eq!(hello("fastship"), "Hello, fastship!");
    }
}
"""


def _template_crate_readme(proj_name: str, desc: str, test: str) -> str:
    return _tag_readme(proj_name, desc, test, "The workflow publishes the crate to crates.io and creates the GitHub release. " + _CRATES_FIRST, setup=())

def _ensure_project_dynamic_version(p: Path):
    "Make `[project]` use maturin's `Cargo.toml`-derived version."
    import tomlkit
    doc = tomlkit.parse(p.read_text(encoding="utf-8"))
    if "project" not in doc: raise ValueError(f"Could not find [project] in {p}")
    proj = doc["project"]
    proj.pop("version", None)
    dyn = proj.get("dynamic")
    if dyn is None: proj["dynamic"] = ["version"]
    elif not isinstance(dyn, list): raise ValueError(f"{p} [project].dynamic must be a list")
    elif "version" not in dyn: dyn.append("version")
    write_if_changed(p, tomlkit.dumps(doc))


"""## Creating and adopting projects

Create new repositories with `ship_new`, or wire packaging and CI into existing repositories with `ship_rs_init` and `ship_npm_init`.
"""


@call_parse(pos=["name"])
def ship_new(
    name: str, # Project or site name, e.g. `"my-project"`
    kind: str = "python", # Starter kind: `"python"`, `"maturin"`, `"crate"`, `"zig"`, or `"site"`
    nb: bool = False, # Include notebook authoring starter (`ship/index.ipynb` and `ship/00_core.ipynb`, or `index.ipynb` for `site`)
    package: str = None, # Python package import name, e.g. `"my_project"` (defaults from `name`)
    description: str = None, # Short project description (defaults per `kind`)
    path: str = ".", # Parent directory to create the project folder in
    gh_org: str = _GH_ORG, # GitHub organization for repository and docs URLs
    force: bool = False, # Overwrite the target folder if it already exists
) -> Path: # Path to the created project directory
    """Create a new `fastship` project or standalone site.

    `kind` selects the starter template: `"python"` (default), `"maturin"` (PyO3/Cargo workspace with `fastws.build_backend`), `"crate"` (pure Rust crate), `"zig"` (CFFI/Zig shared library), or `"site"` (standalone `ship.toml` website/blog with content in `ship/`). Pass `--nb` to add notebook authoring (`ship/index.ipynb` and `ship/00_core.ipynb` with a manual export cell, or `ship/index.ipynb` for `"site"`).

    ```bash
    ship-new my-project
    ship-new my-project --nb
    ship-new my-ext --kind maturin --nb
    ship-new my-site --kind site
    ```
    """
    if kind not in _DEFAULT_DESCS: raise CliError(f"Unknown kind {kind!r}; expected one of: {', '.join(_DEFAULT_DESCS)}")
    if nb and kind == "crate": raise CliError("--nb is not supported with --kind crate")
    desc = description or _DEFAULT_DESCS[kind]
    proj, pkg = _names(name, package)
    target = Path(path) / proj

    if kind == "site":
        from fastcore.nbio import mk_cell
        home = {"ship/index.ipynb": _nb_json([mk_cell(f"# {proj}\n\n> {desc}", "markdown")])} if nb else {
            "ship/index.md": f"---\ntitle: {json.dumps(proj)}\ndescription: {json.dumps(desc)}\n---\n\nWelcome to **{proj}**.\n"}
        ship_toml = f"title = {json.dumps(proj)}\ndescription = {json.dumps(desc)}\n"
        root = _scaffold(target, {"ship.toml": ship_toml, **home, ".github/workflows/docs.yml": docs_workflow(install="")}, force)
        return _created(root, "ship-preview")

    if kind == "crate":
        test = "cargo test"
        root = _scaffold(target, {
            "Cargo.toml": _cargo_package(proj, desc, gh_org) + "\n\n[dependencies]\n",
            "src/lib.rs": _template_crate_lib(),
            "README.md": _template_crate_readme(proj, desc, test),
            ".github/workflows/ci.yml": _read_asset("templates/ci-crate.yml")}, force)
        return _created(root, test)

    nb_files = _starter_nbs(proj, pkg, desc) if nb else {}

    if kind == "python":
        files = {
            "pyproject.toml": _template_pyproject(proj, pkg, desc, gh_org, nb=nb),
            "README.md": _template_readme(proj, pkg, desc),
            "CHANGELOG.md": CHANGELOG_TMPL,
            "MANIFEST.in": _template_manifest("include CHANGELOG.md"),
            f"{pkg}/__init__.py": _template_init_hdr(desc) + f'__version__ = "{_NEW_VERSION}"\n',
            ".github/workflows/ci.yml": _read_asset("templates/ci-python.yml"),
            ".github/workflows/docs.yml": docs_workflow(),
            **nb_files}
        root = _scaffold(target, files, force)
        return _created(root, _PIP_DEV, *(["ship-export", "ship-test"] if nb else ["ship-test"]))

    if kind == "maturin":
        test, build = "cargo test --release && cargo develop && ship-test", "ship-rs-build"
        files = {
            "pyproject.toml": _template_rs_pyproject(proj, pkg, desc, gh_org, nb=nb),
            "Cargo.toml": _template_cargo_toml(proj, pkg, desc, gh_org),
            "src/lib.rs": _RS_HELLO,
            "py/Cargo.toml": _template_py_cargo_toml(proj),
            "py/build.rs": "fn main() { pyo3_build_config::add_extension_module_link_args(); }\n",
            "py/src/lib.rs": _template_rs_lib(pkg),
            f"python/{pkg}/__init__.py": _template_rs_init(desc),
            "tests/test_basic.py": _template_rs_test(pkg),
            "tests/hello.rs": _template_rs_rust_test(pkg),
            "README.md": _template_rs_readme(proj, desc, test, build),
            "DEV.md": _template_rs_dev(test, build),
            ".github/workflows/ci.yml": _read_asset("templates/ci-maturin.yml").replace("__PROJ__", proj),
            ".github/workflows/docs.yml": docs_workflow(rust=True, install=fastws_docs_install(proj)),
            **nb_files}
        root = _scaffold(target, files, force)
        return _created(root, _PIP_DEV, test)

    test, build = "python build_lib.py && ship-test", "ship-zig-build"
    files = {
        "pyproject.toml": _template_zig_pyproject(proj, pkg, desc, gh_org, nb=nb),
        "setup.py": _template_zig_setup(),
        "build_lib.py": _template_zig_build(pkg),
        "src/lib.zig": _template_zig_lib(),
        f"{pkg}/__init__.py": _template_zig_init(desc),
        f"{pkg}/_libpath.py": _template_zig_libpath(pkg),
        f"{pkg}/_ffi.py": _template_zig_ffi(),
        "tests/test_basic.py": _template_zig_test(pkg),
        "README.md": _template_zig_readme(proj, desc, test, build),
        "DEV.md": _template_zig_dev(test, build),
        "MANIFEST.in": _template_manifest("include build_lib.py", "include setup.py", "recursive-include src *.zig", f"recursive-exclude {pkg}/_lib *"),
        ".github/workflows/ci.yml": _read_asset("templates/ci-zig.yml"),
        ".github/workflows/docs.yml": docs_workflow(),
        **nb_files}
    root = _scaffold(target, files, force)
    return _created(root, _PIP_DEV, test)


@call_parse
def ship_rs_init(
    branch: str = None, # Release branch for `[tool.fastship]` (defaults to existing or default branch)
    force: bool = False, # Overwrite existing `[tool.fastship]` keys
):
    """Configure an existing maturin/PyO3 project's `pyproject.toml` for `fastship` without modifying application source files.

    Removes any static `[project].version`, adds `"version"` to `[project].dynamic`, adds `[project.optional-dependencies].dev` when absent, sets `[tool.fastship].branch`, and prints the lines to add manually if you want runtime `__version__` exposed from Cargo.
    """
    from fastcore.project import find_pyproject
    pyproj = find_pyproject()
    root, data = pyproj.parent, pyproj.read_toml()
    if not is_maturin_project(data): raise CliError(f"{pyproj} does not look like a maturin project")
    if not (root / "Cargo.toml").exists(): raise CliError(f"Missing {root / 'Cargo.toml'}")
    _ensure_project_dynamic_version(pyproj)
    toml_set(pyproj, "project.optional-dependencies", dict(dev=_RS_DEV_DEPS), replace=False)
    ship, _ = read_ship_cfg(root, data)
    toml_set(pyproj, "tool.fastship", dict(branch=branch or default_branch(ship, path=root)), replace=force)
    print(f"Updated {pyproj}")
    print('To expose Cargo version at runtime, add in your PyO3 module:\n  m.add("__version__", env!("CARGO_PKG_VERSION"))?;\nAnd re-export `__version__` from your Python package `__init__.py` if wrapped.')


@call_parse
def ship_npm_init(
    branch: str = None, # Release branch for `[tool.fastship]` (defaults to existing or default branch)
    force: bool = False, # Overwrite an existing `.github/workflows/ci.yml`
) -> Path: # Path to the generated `.github/workflows/ci.yml`
    """Configure an existing Python+npm or npm-only project for tag-triggered OIDC releases via GitHub Actions.

    Writes `.github/workflows/ci.yml` (running `npm run build` when defined, `uv build --clear` for Python+npm, and publishing on `v*` tags). For Python+npm projects, syncs `package.json`'s version to Python's version, sets `[tool.fastship] release = "tag"`, and adds `"package.json"` to `version-files`.
    """
    ftype, marker = find_project()
    root = marker.parent
    pkg_json = root / "package.json"
    if not pkg_json.exists(): raise CliError(f"Missing {pkg_json}")
    pkg = pkg_json.read_json()
    if not pkg.get("name") or not pkg.get("version"): raise CliError(f"{pkg_json} must define name and version")
    wf = root / ".github" / "workflows" / "ci.yml"
    if wf.exists() and not force: raise CliError(f"{wf} already exists (use --force to overwrite)")
    is_py = ftype == "py"
    if is_py:
        data = marker.read_toml()
        kind = project_type(root, data)
        if kind != "python": raise CliError(f"{marker} is a {kind} project; ship-npm-init supports Python+npm and npm-only projects")
        cfg = get_config(root)
        if cfg.gh_only: raise CliError(f"{marker} has no Python package to publish")
        if pkg["version"] != cfg.version:
            write_npm_version(pkg_json, cfg.version)
            print(f"Synced {pkg_json} version: {pkg['version']} -> {cfg.version}")
        ship, _ = read_ship_cfg(root, data)
        vf = list(ship.get("version_files") or [])
        if "package.json" not in vf: vf.append("package.json")
        toml_set(marker, "tool.fastship", {"branch": branch or default_branch(ship, path=root), "release": "tag", "version-files": vf}, replace=True)
        print(f"Updated {marker}")
    has_build = bool((pkg.get("scripts") or {}).get("build"))
    has_deps = bool(pkg.get("dependencies") or pkg.get("devDependencies"))
    wf.mk_write(_template_npm_workflow(py=is_py, has_build=has_build, has_deps=has_deps))
    print(f"Wrote {wf}")
    return wf


"""## Local native builds

Build native wheels locally for maturin/PyO3 and Zig projects through `uv build --wheel` and the configured PEP 517 backend.
"""


@call_parse
def ship_rs_build(
    profile: str = "release", # Cargo build profile (`"release"`, `"dist"`, `"dev"`, etc.)
    target: str = None, # Optional Rust target triple
    outdir: str = "dist", # Directory to write the built wheel into
    args: str = "", # Extra CLI arguments forwarded to maturin's build backend
):
    """Build a maturin/PyO3 wheel through `uv build --wheel` and the configured PEP 517 backend.

    Passes `--profile` (and `--target` / `args` when given) via `-C maturin.build-args=...`, preserving `fastws.build_backend` native binary staging when configured.
    """
    cfg = get_config()
    if not cfg.pyproject or project_type(cfg.root, cfg.data) != "rust": raise CliError("Not a maturin/PyO3 project")
    options = ["--profile", profile] + (["--target", target] if target else []) + (shlex.split(args) if args else [])
    subprocess.run(["uv", "build", "--wheel", "--out-dir", outdir, "-C", "maturin.build-args=" + " ".join(options)], cwd=cfg.root, check=True)


@call_parse
def ship_zig_build(
    quiet: bool = False, # Reduce `uv build` output verbosity
):
    "Build the current platform wheel for a `fastship` Zig project (`ziglang` in `[build-system].requires`) via `uv build --clear --wheel`."
    cfg = get_config()
    if project_type(cfg.root, cfg.data) != "zig": raise CliError("Not a fastship Zig project")
    _build_dist(cfg, wheel_only=True, quiet=quiet)
