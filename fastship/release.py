"""Changelog generation, PyPI and GitHub releases, and quick pull requests.

Pure-Python packages build and publish locally with `uv build --clear` and `uv publish`. Tag-published packages (Rust/maturin, Zig, npm, pure-Rust crates, or `release = "tag"`) push an annotated `vX.Y.Z` tag for CI publication. Both flows bump the version.

For a standalone site, set `release = "tag"` in `ship.toml` before running `ship-pages`. Commit and push the site, then run `ship-release` to deploy that revision with a UTC timestamp tag (`vYYYYMMDD-HHMMSS`). Fastship pushes only the tag.

To redeploy a site after a dependency update with no source changes, run `git commit --allow-empty -m "Rebuild site with updated dependencies"`, then `git push` and `ship-release`. The GitHub Pages action uses the commit SHA as its build ID. If you tag the same commit again, GitHub can report success while still serving the old site.

```bash
ship-release
ship-release --yes --no-editor
```

GitHub commands resolve authentication in order: `--token` / `token`, `$FASTSHIP_TOKEN`, a `./token` file (checked in the project root, then the current directory), and `$GITHUB_TOKEN`. PyPI uploads use `UV_PUBLISH_TOKEN` (or `UV_PUBLISH_USERNAME`/`UV_PUBLISH_PASSWORD`) when set, falling back to `~/.pypirc` for `[pypi]` unless `UV_PUBLISH_URL` or `UV_PUBLISH_INDEX` selects an alternate destination. Commands raise `CliError` for missing credentials or invalid project state, `ValueError` for invalid config or `version-files`, and `APIError` or `subprocess.CalledProcessError` when GitHub API or build commands fail.
"""
# - order: 2
# - title: Releasing and pull requests

__all__ = [
    "CHANGELOG_MARKER", "CHANGELOG_TMPL", "update_changelog", "Release",
    "ship_release", "ship_changelog", "ship_pypi", "ship_release_gh", "ship_pr",
]

import asyncio, configparser, os, re, subprocess, sys
from pathlib import Path
from time import gmtime, strftime

from fastcore.all import *  # Path, nested_idx, call_parse, CliError, ...
from fastgit import Git

from .config import DEFAULT_LABEL_GROUPS, ShipConfig, branch as default_branch, bump_cfg, get_config, parse_repo, project_type, version_copies, version_source

CHANGELOG_MARKER = "<!-- do not remove -->\n"
CHANGELOG_TMPL = f"# Release notes\n\n{CHANGELOG_MARKER}"

def _get_token(root: Path) -> str | None:
    "Find GitHub token from env vars or a `./token` file."
    if tok := os.getenv("FASTSHIP_TOKEN"): return tok
    for p in root / "token", Path("token"):
        if p.exists(): return p.read_text(encoding="utf-8").strip()
    return os.getenv("GITHUB_TOKEN")


def _gh_api(token: str, root: Path, owner: str = None, repo: str = None):
    "Return an authenticated `GhApi` for `owner`/`repo`, inferring from `repo` or git `origin` when omitted."
    from ghapi.core import GhApi
    if not owner: owner, repo = parse_repo(repo, root)
    if not owner or not repo: raise CliError("Could not infer GitHub owner/repo. Pass --repo OWNER/REPO or set a git remote `origin`.")
    token = token or _get_token(root)
    if not token: raise CliError("Failed to find token (FASTSHIP_TOKEN, GITHUB_TOKEN, or a ./token file)")
    return GhApi(owner, repo, token)


def _closed_since(issue, since):
    if "pull_request" in issue: date = issue["pull_request"].get("merged_at")
    elif issue.get("state_reason") == "not_planned": return False
    else: date = issue["closed_at"]
    return date is not None and date > since


def _issue_txt(issue):
    res = f"- {issue.title.strip()} ([#{issue.number}]({issue.html_url}))"
    if hasattr(issue, "pull_request"): res += f", thanks to [@{issue.user.login}]({issue.user.html_url})"
    return res


def _require_release_branch(branch: str) -> str:
    if not branch: raise SystemExit("Cannot release from detached HEAD; create a maintenance branch first")
    return branch


def _remote_shas(s: str) -> set[str]: return {o.split()[0] for o in s.splitlines()}


def _check_changelog_base(g: Git, tag: str):
    if not g.merge_base("--is-ancestor", tag, "HEAD", ok_exit=(1, 128)).returncode: return
    raise SystemExit(f"HEAD does not contain the latest release ({tag}). Write CHANGELOG.md manually, then run with --no-changelog.")


def _release_head(g: Git) -> str:
    head = g.rev_parse("HEAD").stdout.strip()
    if head not in _remote_shas(g.ls_remote("--heads", "origin").stdout):
        raise SystemExit(f"Release commit {head[:7]} is not on origin; push the current branch first")
    return head


r"""#| hide
```{python}
from fastcore.test import test_eq, test_fail
test_eq(_require_release_branch('1.x'), '1.x')
test_fail(lambda: _require_release_branch(''), contains='detached HEAD', exc=SystemExit)
test_eq(_remote_shas('abc\trefs/heads/main\ndef\trefs/heads/1.x\n'), {'abc', 'def'})
_check_changelog_base(Git('.'), 'HEAD')
test_fail(lambda: _check_changelog_base(Git('.'), '__missing_release_tag__'), contains='--no-changelog', exc=SystemExit)
```
"""


def update_changelog(
    txt: str, # Existing `CHANGELOG.md` contents
    ver: str, # Release version heading to insert or replace
    notes: str, # Formatted Markdown notes starting with `## <ver>`
    marker: str = CHANGELOG_MARKER, # Anchor comment after which release sections are inserted
) -> str:
    r"""Insert `notes` into changelog `txt` after `marker`, replacing any existing section for `ver`.

    ```{python}
    from fastcore.test import test_eq, test_fail
    log = "# Release notes\n\n<!-- do not remove -->\n\n## 0.0.1\n\n- First release\n"
    test_eq(update_changelog(CHANGELOG_TMPL, '0.0.1', '\n## 0.0.1\n\n- First release'), log)
    upd = update_changelog(log, '0.0.2', '\n## 0.0.2\n\n- New feature')
    assert upd.index('## 0.0.2') < upd.index('## 0.0.1')
    assert '- New feature\n\n\n## 0.0.1' in upd
    test_fail(lambda: update_changelog("# Release notes\n", '0.0.1', '\n## 0.0.1\n\n- First release'), contains='do not remove', exc=ValueError)
    upd2 = update_changelog(upd, '0.0.2', '\n## 0.0.2\n\n- Improved feature\n')
    test_eq(upd2, update_changelog(log, '0.0.2', '\n## 0.0.2\n\n- Improved feature\n'))
    test_eq(upd2.count('## 0.0.2'), 1)
    assert 'New feature' not in upd2 and '## 0.0.1' in upd2
    ```
    """
    if marker not in txt: raise ValueError(f"The changelog has no {marker.strip()!r} marker: add it near the top")
    txt = re.sub(rf"\n## {re.escape(ver)}\n.*?(?=\n## |\Z)", "", txt, flags=re.S)
    return txt.replace(marker, marker + notes.rstrip("\n") + "\n\n").rstrip("\n") + "\n"


def _pypirc_auth() -> dict[str, str]:
    if any(os.getenv(k) for k in ("UV_PUBLISH_TOKEN", "UV_PUBLISH_PASSWORD", "UV_PUBLISH_URL", "UV_PUBLISH_INDEX")): return {}
    p = Path.home() / ".pypirc"
    if not p.is_file(): return {}
    cp = configparser.ConfigParser()
    cp.read(p, encoding="utf-8")
    if not cp.has_section("pypi") or not (pwd := cp.get("pypi", "password", fallback="").strip()): return {}
    user = cp.get("pypi", "username", fallback="").strip()
    return {"UV_PUBLISH_TOKEN": pwd} if (not user or user == "__token__") else {"UV_PUBLISH_USERNAME": user, "UV_PUBLISH_PASSWORD": pwd}


def _publisher(cfg: ShipConfig) -> str:
    if cfg.pyproject is None:
        if (cfg.root / "package.json").is_file() or (cfg.root / "Cargo.toml").is_file(): return "tag"
        raise CliError(f"{cfg.config_file} is a standalone site with no package to release")
    kind = project_type(cfg.root, cfg.data)
    return "tag" if cfg.ship.get("release") == "tag" or kind != "python" else "local"


def _stage_exports(g: Git):
    from .export import ship_export
    return _stage_artifacts(g, ship_export(g.d))


def _stage_artifacts(g: Git, paths: list[Path]):
    root = g.d.resolve()
    resolved = (f.resolve() for f in paths if f)
    rels = list(dict.fromkeys(p.relative_to(root).as_posix() for p in resolved if p.is_relative_to(root)))
    if not rels: return []
    ign = set(g.check_ignore("--", *rels, ok_exit=(0, 1)).splitlines())
    rels = [r for r in rels if r not in ign]
    if rels: g.add("-A", "--", *rels)
    return rels


def _build_dist(cfg, wheel_only: bool, quiet: bool = False):
    cmd = ["uv", "build", "--clear", "--out-dir", str(Path(cfg.root) / "dist")]
    if wheel_only or getattr(cfg, "wheel_only", False): cmd.append("--wheel")
    if quiet: cmd.append("--quiet")
    subprocess.run(cmd, cwd=cfg.root, check=True)


def _upload_dist(root: Path, verbose: bool, quiet: bool = False):
    dist = Path(root) / "dist"
    files = sorted(str(p) for p in dist.iterdir() if p.is_file() and p.name.endswith((".whl", ".tar.gz"))) if dist.is_dir() else []
    if not files: raise CliError(f"No built distributions found in {dist}")
    cmd = ["uv", "publish"]
    if quiet: cmd.append("--quiet")
    if verbose: cmd.append("--verbose")
    subprocess.run([*cmd, *files], cwd=root, env={**os.environ, **_pypirc_auth()}, check=True)


async def _prepare_release(rel, no_changelog: bool, no_editor: bool, yes: bool):
    _require_release_branch(rel.git.current_branch)
    if rel.cfg.gh_only: no_changelog = no_editor = True
    if not no_changelog: await rel.changelog()
    if not no_editor: subprocess.run([os.environ.get("EDITOR", "nano"), rel.changefile], cwd=rel.cfg.root)
    if not yes and not input("Make release now? (y/n) ").lower().startswith("y"): sys.exit(1)


def _tracked_changes(g: Git): return bool(g.status(porcelain=True, untracked_files="no").stdout)


def _commit_release(g: Git):
    if _tracked_changes(g): g.commit("-am", "release")
    g.push()


def _bump_and_push(g: Git, cfg: ShipConfig, version_src):
    "Bump `cfg`'s version, then commit and push it with a message that skips GitHub Actions `push` workflows."
    bump_cfg(cfg, version_src=version_src)
    g.commit("-am", "bump [skip ci]")
    g.push()


def _skips_ci(g):
    return re.search(r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|skip-checks:\s*true", g.log("-1", "--format=%B"), re.I)


def _push_tag(g, tag, branch=None):
    g.tag("-a", tag, "-m", tag)
    if branch: g.push("origin", branch)
    g.push("origin", tag)


def _site_release(cfg: ShipConfig) -> str:
    g = Git(cfg.root, raise_exc=True)
    if g.status(porcelain=True).stdout: raise CliError("Uncommitted changes: commit or stash before releasing")
    _release_head(g)
    if _skips_ci(g): raise CliError("HEAD skips CI; push a commit that allows deployment")
    version = strftime("%Y%m%d-%H%M%S", gmtime())
    _push_tag(g, f"v{version}")
    print(f"Release started: v{version}")
    return version

def _tag_release(cfg: ShipConfig, version_src) -> str:
    "Push an annotated `v<version>` tag for CI publication, bump to the next dev version, and return without waiting for CI."
    version, _ = version_src
    g = Git(cfg.root, raise_exc=True)
    if _tracked_changes(g): raise CliError("Uncommitted changes: commit or stash before releasing")
    if cfg.pyproject is not None:
        rels = _stage_exports(g)
        if rels and g.diff("--cached", "--name-only", "--", *rels).stdout:
            g.commit("--only", "-m", "update generated files", "--", *rels)
    tag = f"v{version}"
    if _skips_ci(g): g.commit("--allow-empty", "-m", f"release {tag}")
    _push_tag(g, tag, cfg.branch)
    _bump_and_push(g, cfg, version_src)
    print(f"Release started: {tag}")
    return version


"""## Releasing

Run the full release workflow, individual changelog/PyPI/GitHub stages, or squash-merge a quick PR.
"""


class Release:
    """Create `CHANGELOG.md` entries and GitHub releases for a `fastship` project.

    Groups closed issues and merged pull requests under the fixed `breaking`, `enhancement`, and `bug` headings in `DEFAULT_LABEL_GROUPS`. Git operations use the project root without changing the working directory.
    """
    def __init__(
        self,
        owner: str = None, # GitHub owner or organization (inferred from `repo` or git `origin` when omitted)
        repo: str = None, # Repository name or `"OWNER/REPO"` slug
        token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
        cfg: ShipConfig | None = None, # Explicit `ShipConfig` (loads via `get_config()` when omitted)
    ):
        self.cfg = cfg or get_config()
        self.changefile = self.cfg.changelog_file
        self.groups = DEFAULT_LABEL_GROUPS
        self.git = Git(self.cfg.root, raise_exc=True)
        self.version = self.cfg.version
        self.gh = _gh_api(token, self.cfg.root, owner, repo)

    async def _issue_section(self, label, title, since):
        from ghapi.page import paged
        pages = paged(self.gh.issues.list_for_repo, state="closed", sort="created", since=since, labels=label, per_page=100)
        lines = [_issue_txt(o) async for page in pages for o in page if _closed_since(o, since)]
        if lines: return f"### {title}\n\n" + "\n".join(lines)

    async def changelog(
        self,
        debug: bool = False, # Return proposed release notes instead of updating `CHANGELOG.md`
    ):
        "Generate release notes from closed labeled GitHub issues since the latest GitHub release."
        from ghapi.core import APIError
        from packaging.version import Version
        try: lr = await self.gh.repos.get_latest_release()
        except APIError as e:
            if e.status_code != 404: raise
            lr = None
        if lr:
            self.git.fetch("--tags", "--quiet")
            _check_changelog_base(self.git, lr.tag_name)
            if Version(self.version) <= Version(lr.tag_name):
                print(f"Error: Version bump required: expected: >{lr.tag_name}, got: {self.version}.")
                raise SystemExit(1)
        since = lr.published_at if lr else "2000-01-01T00:00:00Z"
        groups = await asyncio.gather(*(self._issue_section(label, title, since) for label,title in self.groups.items()))
        res = f"\n## {self.version}\n\n" + "\n\n".join(filter(None, groups))
        if debug: return res
        original = self.changefile.read_text(encoding="utf-8") if self.changefile.exists() else CHANGELOG_TMPL
        self.changefile.write_text(update_changelog(original, self.version, res), encoding="utf-8")
        self.git.add(str(self.changefile))

    def latest_notes(self) -> str:
        "Return the latest `## <version>` entry from `CHANGELOG.md`."
        if not self.changefile.exists(): return ""
        its = re.split(r"^## ", self.changefile.read_text(encoding="utf-8"), flags=re.MULTILINE)
        return "\n".join(its[1].splitlines()[1:]).strip() if len(its) >= 2 else ""

    async def release(self) -> "Release":
        "Tag and create a GitHub release for `cfg.version` at the current pushed commit."
        notes = dict(generate_release_notes=True) if self.cfg.gh_only else dict(body=self.latest_notes())
        default = await self.gh.default_branch()
        latest = "true" if _require_release_branch(self.git.current_branch) == default else "false"
        await self.gh.create_release(self.version, branch=_release_head(self.git), make_latest=latest, **notes)
        return self


@call_parse
async def ship_release(
    token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
    repo: str = None, # Override repo (`"OWNER/REPO"`)
    no_changelog: bool = False, # Skip changelog generation (local release flow only)
    no_editor: bool = False, # Skip opening `CHANGELOG.md` in `$EDITOR` (local release flow only)
    yes: bool = False, # Skip confirmation prompt (local release flow; tag flows never prompt)
    wheel_only: bool = False, # Build only a wheel without an sdist (local release flow)
    verbose: bool = False, # Pass `--verbose` to `uv publish`
):
    """Run the release workflow for the current project. Sites publish by tag without a version bump.

    In `version-files`, a `package.json` must match the project version in its top-level `version` field. Other files must contain the current version exactly once.

    - Local Python packages (including notebook-authored packages): updates `CHANGELOG.md`, refreshes tracked exports, builds with `uv build --clear`, commits and pushes, creates the GitHub release, publishes via `uv publish`, and commits a `[skip ci]` version bump.
    - Package-less projects (`gh_only`): creates a GitHub release with auto-generated notes and bumps the static version.
    - Tag-published packages (Rust/maturin, Zig, npm, pure-Rust crates, or `release = "tag"`): verifies a clean git tree, refreshes tracked exports when applicable, pushes an annotated `v<version>` tag for CI, and commits a `[skip ci]` version bump.
    - Standalone sites with `release = "tag"`: pushes an annotated `vYYYYMMDD-HHMMSS` tag (UTC) for the clean, already pushed commit. No package or version bump.
    """
    cfg = get_config()
    if cfg.tag_site: return _site_release(cfg)
    pub, version_src = _publisher(cfg), version_source(cfg)
    version = version_src[0]
    version_copies(version, cfg.version_files)
    if pub == "tag": return _tag_release(cfg, version_src)
    rel = Release(repo=repo, token=token, cfg=cfg)
    await _prepare_release(rel, no_changelog, no_editor, yes)
    _stage_exports(rel.git)
    if not cfg.gh_only: _build_dist(cfg, wheel_only=wheel_only)
    _commit_release(rel.git)
    await rel.release()
    print(f"GitHub release created: {version}")
    if not cfg.gh_only: _upload_dist(cfg.root, verbose=verbose)
    _bump_and_push(rel.git, cfg, version_src)
    print(f"Released {version}")


@call_parse
async def ship_changelog(
    token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
    repo: str = None, # Override repo (`"OWNER/REPO"`)
    debug: bool = False, # Print proposed notes without modifying `CHANGELOG.md`
):
    "Create or update `CHANGELOG.md` from closed labeled GitHub issues since the last release."
    rel = Release(repo=repo, token=token)
    res = await rel.changelog(debug=debug)
    if debug: print(res)
    else: print(f"Updated {rel.changefile}")


@call_parse
def ship_pypi(
    quiet: bool = False, # Reduce `uv build` and `uv publish` output verbosity
    wheel_only: bool = False, # Build only a wheel without an sdist (also honored via `wheel-only`)
    verbose: bool = False, # Pass `--verbose` to `uv publish`
):
    "Build distributions with `uv build --clear` and upload with `uv publish` without bumping the version."
    cfg = get_config()
    _build_dist(cfg, wheel_only=wheel_only, quiet=quiet)
    _upload_dist(cfg.root, quiet=quiet, verbose=verbose)


@call_parse
async def ship_release_gh(
    token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
    repo: str = None, # Override repo (`"OWNER/REPO"`)
    no_changelog: bool = False, # Skip changelog generation (assumes `CHANGELOG.md` is ready)
    no_editor: bool = False, # Skip opening `CHANGELOG.md` in `$EDITOR` (defaults to `nano`)
    yes: bool = False, # Release without prompting for confirmation
):
    "Update `CHANGELOG.md`, optionally edit it, commit and push tracked changes, and create a GitHub release."
    rel = Release(repo=repo, token=token)
    await _prepare_release(rel, no_changelog, no_editor, yes)
    _commit_release(rel.git)
    print(f"GitHub release created: {(await rel.release()).version}")


@call_parse
async def ship_pr(
    title: str, # PR title (also used as commit message for uncommitted changes and squash title)
    branch: str = None, # Branch name to create (defaults to `pr/<slug-from-title>`)
    label: str = "enhancement", # GitHub label added to the PR
    body: str = "", # PR body text, path to an existing file containing it, or `"-"` to read stdin
    token: str = None, # GitHub token (else `$FASTSHIP_TOKEN`, `./token`, or `$GITHUB_TOKEN`)
    repo: str = None, # Override repo (`"OWNER/REPO"`)
    path: str = ".", # Repository directory (defaults to current working directory)
):
    """Create a pull request from uncommitted or unpushed work, squash-merge it, and reset the default branch.

    Run from the default branch with no unpulled commits on `origin`. Creates a branch, commits tracked changes, pushes, opens and labels the PR, and squash-merges it. After merging it switches to `origin/<default>` on the default branch and deletes the PR branches. Local edits made during the PR carry over unless they conflict, in which case Git refuses the switch.

    ```bash
    ship-pr "Add new feature"
    ship-pr "Fix bug" --label bug --body notes.md
    ```
    """
    g = Git(Path(path).expanduser(), raise_exc=True)
    if not g.exists: raise CliError("Not a git repository")

    default = default_branch(path=g.d)
    current = g.current_branch
    if current != default: raise CliError(f"Must be on {default} branch (currently on {current})")

    g.fetch("origin")
    ahead, behind = map(int, g.rev_list("--count", "--left-right", f"HEAD...origin/{default}").stdout.split())
    if behind: raise CliError(f"Local {default} is behind origin. Run: git pull")

    has_changes = _tracked_changes(g)
    if not ahead and not has_changes: raise CliError("Nothing to PR: no unpushed commits and no uncommitted changes")

    if not branch:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50]
        if len(slug) == 50: slug = slug.rsplit("-", 1)[0]
        branch = f"pr/{slug}"
    gh = _gh_api(token, g.d, repo=repo)
    if body == "-": body = sys.stdin.read().strip()
    elif body and "\n" not in body and os.path.isfile(body): body = Path(body).read_text(encoding="utf-8").strip()
    g.switch("-c", branch)

    try:
        if has_changes: g.commit("-am", title)
        g.push("-u", "origin", branch)

        pr = await gh.pulls.create(title=title, head=branch, base=default, body=body)
        print(f"Created PR #{pr.number}: {pr.html_url}")

        await gh.issues.add_labels(pr.number, labels=[label])

        await gh.pulls.merge(pr.number, merge_method="squash", commit_title=title)
        print(f"Merged PR #{pr.number}")

        try: await gh.delete_branch(branch)
        except Exception: pass
        g.fetch("origin")
    except BaseException:
        g.switch(default)
        raise
    g.switch("-C", default, f"origin/{default}")
    g.branch("-D", branch)
    print(f"Done! {default} updated to include squashed commit.")
