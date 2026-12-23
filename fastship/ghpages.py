"""Configure GitHub Pages workflow deployment and docs metadata for `fastship` sites.

Run `ship-pages` once in a repository to write `.github/workflows/docs.yml` (when absent), enable workflow-based GitHub Pages via the GitHub API, set the repository homepage and `[project.urls].Documentation`, and register `[project.entry-points.fastship]` for Python packages.

```bash
ship-pages
ship-pages --runner macos-latest
```
"""
# - order: 5
# - title: GitHub Pages deployment

import importlib.resources, json
from pathlib import Path

from fastcore.utils import *
from fastcore.project import project_root
from fastcore.script import call_parse

from .config import find_pkg_path, gh_only, project_type, toml_set
from .release import _gh_api

__all__ = ["ship_pages", "docs_workflow", "fastws_docs_install"]

_DOCS_ACTION = "AnswerDotAI/workflows/ship-docs@master"
_RUNNER = "ubuntu-latest"


def fastws_docs_install(
    proj: str, # Package name in `pyproject.toml`
) -> str: # Shell install command for `fastws` maturin projects in CI
    "Return the CI install snippet for a `fastws`-backed maturin project."
    return f"uv pip install --system --config-settings-package {proj}:metadata-only=1 -e . fastws-cli\ncargo develop"


def docs_workflow(
    rust: bool = False, # Include Rust toolchain and sccache settings for maturin/PyO3 projects
    install: str = None, # Optional custom install shell script (`""` skips package installation)
    runner: str = _RUNNER, # GitHub Actions runner label (e.g. `"macos-latest"`)
    action: str = _DOCS_ACTION, # Composite GitHub Action building and deploying docs
) -> str: # Rendered `.github/workflows/docs.yml` YAML text
    """Build the `.github/workflows/docs.yml` workflow YAML for GitHub Pages deployment.

    ```{python}
    wf = docs_workflow()
    assert 'pages: write' in wf and 'ubuntu-latest' in wf
    ```
    """
    opts = ["          rust: 'true'", "          r2-url: ${{ secrets.SCCACHE_R2 }}"] if rust else []
    if install is not None:
        if "\n" in install: opts.append("          install: |\n" + "\n".join(f"            {l}" for l in install.splitlines()))
        else: opts.append(f"          install: {json.dumps(install)}" if install else "          install: ''")
    with_block = ("\n        with:\n" + "\n".join(opts)) if opts else ""
    tmpl = importlib.resources.files("fastship").joinpath("templates", "docs.yml").read_text(encoding="utf-8")
    return tmpl.replace("__RUNNER__", runner).replace("__ACTION__", action).replace("__WITH__", with_block)


def _write_docs_workflow(root: Path, package: dict | None, runner: str = _RUNNER):
    "Create the workflow from the installable package's pyproject, or use None for a site without a package."
    wf = root / ".github/workflows/docs.yml"
    if wf.exists(): return
    rust = package is not None and project_type(root, package) == "rust"
    install = "" if package is None else None
    if rust and "fastws.build_backend" in (nested_idx(package, "build-system", "build-backend") or ""):
        install = fastws_docs_install(nested_idx(package, "project", "name") or root.name)
    wf.mk_write(docs_workflow(rust=rust, install=install, runner=runner))


@call_parse
async def ship_pages(
    token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
    runner: str = _RUNNER, # Runner when creating a new workflow (e.g. `"macos-latest"`)
) -> str: # Published GitHub Pages URL
    """Configure GitHub Pages Actions docs deployment and enable Pages on the GitHub repository.

    Creates `.github/workflows/docs.yml` only when absent. To change the runner of an existing workflow, edit that file. Enables GitHub Pages with `build_type="workflow"` (updating existing legacy Pages sites on HTTP 409), sets the repository homepage, fills `[project.urls].Documentation` if unset, and adds `[project.entry-points.fastship]` for Python packages.
    """
    from ghapi.core import APIError
    root, data, pyproj = project_root()
    gh = _gh_api(token=token, root=root)
    skip_install = not data or nested_idx(data, "tool", "maturin", "bindings") == "bin" or gh_only(root, data)
    _write_docs_workflow(root, None if skip_install else data, runner)
    try: pages = await gh.repos.create_pages_site(build_type="workflow")
    except APIError as e:
        if e.status_code != 409: raise
        await gh.repos.update_information_about_pages_site(build_type="workflow")
        pages = await gh.repos.get_pages()
    await gh.repos.update(homepage=pages.html_url)
    if pyproj is not None: toml_set(pyproj, "project.urls", {"Documentation": pages.html_url.rstrip("/") + "/"}, replace=False)
    if pyproj is not None and not skip_install:
        try: pkg = find_pkg_path(root, data).name
        except FileNotFoundError: pkg = None
        if pkg: toml_set(pyproj, "project.entry-points.fastship", {pkg: f"{pkg}._modidx:d"}, replace=False)
    print(f"GitHub Pages enabled: {pages.html_url}")
    return pages.html_url
