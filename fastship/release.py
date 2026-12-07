"""Changelog generation, PyPI and GitHub releases, and quick pull requests.

`ship_release` discovers project metadata once, prepares the release, and branches once at publication. Pure-Python packages (including notebook-authored packages) build and publish locally with `uv build --clear` and `uv publish`, create the GitHub release, and push a `[skip ci]` version bump. Tag-published projects (Rust/maturin, Zig, npm, pure-Rust crates, or `release = "tag"`) push an annotated `vX.Y.Z` tag for CI publication, bump the version, and return immediately without polling CI.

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

from fastcore.all import *  # Path, nested_idx, run, call_parse, CliError, ...
from fastgit import Git

from .config import DEFAULT_LABEL_GROUPS, ShipConfig, branch as default_branch, bump_cfg, get_config, parse_repo, project_type, version_copies, version_source

CHANGELOG_MARKER = "<!-- do not remove -->\n"
CHANGELOG_TMPL = f"# Release notes\n\n{CHANGELOG_MARKER}"

def _get_token(root: Path = None) -> str | None:
    "Find GitHub token from env vars or a `./token` file."
    if tok := os.getenv("FASTSHIP_TOKEN"): return tok
    for p in ([root / "token"] if root else []) + [Path("token")]:
        if p.exists(): return p.read_text(encoding="utf-8").strip()
    return os.getenv("GITHUB_TOKEN")


def _gh_api(owner: str = None, repo: str = None, token: str = None, root: Path = None):
    "Return an authenticated `GhApi` for `owner`/`repo`, inferring from `repo` or git `origin` when omitted."
    from ghapi.core import GhApi
    if root: root = Path(root).expanduser()
    if not owner: owner, repo = parse_repo(repo, root)
    if not owner or not repo: raise CliError("Could not infer GitHub owner/repo. Pass --repo OWNER/REPO or set a git remote `origin`.")
    token = token or _get_token(root)
    if not token: raise CliError("Failed to find token (FASTSHIP_TOKEN, GITHUB_TOKEN, or a ./token file)")
    return GhApi(owner, repo, token)


def _issue_txt(issue):
    res = f"- {issue.title.strip()} ([#{issue.number}]({issue.html_url}))"
    if hasattr(issue, "pull_request"): res += f", thanks to [@{issue.user.login}]({issue.user.html_url})"
    return res


def _issues_txt(iss, label):
    if not iss: return ""
    return f"### {label}\n\n" + "\n".join(map(_issue_txt, iss))


def _require_release_branch(branch: str) -> str:
    if not branch: raise SystemExit("Cannot release from detached HEAD; create a maintenance branch first")
    return branch


def _release_branch() -> str: return _require_release_branch(run("git branch --show-current").strip())
def _is_ancestor(ref: str) -> bool: return subprocess.run(["git", "merge-base", "--is-ancestor", ref, "HEAD"], capture_output=True).returncode == 0
def _remote_shas(s: str) -> set[str]: return {o.split()[0] for o in s.splitlines()}


def _check_changelog_base(tag: str):
    if _is_ancestor(tag): return
    raise SystemExit(f"HEAD does not contain the latest release ({tag}). Write CHANGELOG.md manually, then run with --no-changelog.")


def _release_head() -> str:
    _release_branch()
    head = run("git rev-parse HEAD").strip()
    if head not in _remote_shas(run("git ls-remote --heads origin")):
        raise SystemExit(f"Release commit {head[:7]} is not on origin; push the current branch first")
    return head


r"""#| hide
```{python}
from fastcore.test import test_eq, test_fail
test_eq(_require_release_branch('1.x'), '1.x')
test_fail(lambda: _require_release_branch(''), contains='detached HEAD', exc=SystemExit)
test_eq(_remote_shas('abc\trefs/heads/main\ndef\trefs/heads/1.x\n'), {'abc', 'def'})
assert _is_ancestor('HEAD')
test_fail(lambda: _check_changelog_base('__missing_release_tag__'), contains='--no-changelog', exc=SystemExit)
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


def _load_release_target():
    "Load project config once and resolve its publication path (`'local'` or `'tag'`) and version source."
    cfg = get_config()
    pub = _publisher(cfg)
    return cfg, pub, version_source(cfg)


def _refresh_artifacts(cfg) -> list[Path]:
    from .export import ship_export
    return ship_export(cfg.root) or []


def _stage_artifacts(root: Path, paths: list[Path]):
    root = root.resolve()
    rels = list(dict.fromkeys(p.resolve().relative_to(root).as_posix() for p in paths if p and p.resolve().is_relative_to(root)))
    if not rels: return None, []
    g = Git(root, raise_exc=True)
    ign = set(g.check_ignore("--", *rels, ok_exit=(0, 1)).splitlines())
    rels = [r for r in rels if r not in ign]
    if rels: g.add("-A", "--", *rels)
    return g, rels


def _commit_artifacts(root: Path, paths: list[Path], msg: str = "update generated files"):
    g, rels = _stage_artifacts(root, paths)
    if rels and g.diff("--cached", "--name-only", "--", *rels).strip(): g.commit("--only", "-m", msg, "--", *rels)


def _build_dist(cfg, wheel_only: bool = False, quiet: bool = False):
    cmd = ["uv", "build", "--clear", "--out-dir", str(Path(cfg.root) / "dist")]
    if wheel_only or getattr(cfg, "wheel_only", False): cmd.append("--wheel")
    if quiet: cmd.append("--quiet")
    subprocess.run(cmd, cwd=cfg.root, check=True)


def _upload_dist(root: Path = Path("."), quiet: bool = False, verbose: bool = False):
    dist = Path(root) / "dist"
    files = sorted(str(p) for p in dist.iterdir() if p.is_file() and p.name.endswith((".whl", ".tar.gz"))) if dist.is_dir() else []
    if not files: raise CliError(f"No built distributions found in {dist}")
    cmd = ["uv", "publish"]
    if quiet: cmd.append("--quiet")
    if verbose: cmd.append("--verbose")
    subprocess.run([*cmd, *files], cwd=root, env={**os.environ, **_pypirc_auth()}, check=True)


async def _prepare_release(rel, no_changelog: bool = False, no_editor: bool = False, yes: bool = False):
    if rel.cfg.gh_only: no_changelog = no_editor = True
    if not no_changelog: await rel.changelog()
    if not no_editor: subprocess.run([os.environ.get("EDITOR", "nano"), rel.changefile])
    if not yes and not input("Make release now? (y/n) ").lower().startswith("y"): sys.exit(1)


def _commit_release(root: Path = Path(".")):
    g = Git(root, raise_exc=True)
    if g.status(porcelain=True, untracked_files="no").strip(): g.commit("-am", "release")
    g.push()


def _bump_and_push(cfg: ShipConfig, version_src=None):
    "Bump `cfg`'s version, then commit and push it with a message that skips GitHub Actions `push` workflows."
    bump_cfg(cfg, version_src=version_src)
    g = Git(cfg.root, raise_exc=True)
    g.commit("-am", "bump [skip ci]")
    g.push()


def _tag_release(cfg: ShipConfig, version_src) -> str:
    "Push an annotated `v<version>` tag for CI publication, bump to the next dev version, and return without waiting for CI."
    version, _ = version_src
    version_copies(version, cfg.version_files)
    os.chdir(cfg.root)
    g = Git(cfg.root, raise_exc=True)
    if g.status(porcelain=True, untracked_files="no").strip(): raise CliError("Uncommitted changes: commit or stash before releasing")
    if cfg.pyproject is not None and (changed := _refresh_artifacts(cfg)): _commit_artifacts(cfg.root, changed)
    tag = f"v{version}"
    if re.search(r"\[(?:skip ci|ci skip|no ci|skip actions|actions skip)\]|skip-checks:\s*true", g.log("-1", "--format=%B"), re.I):
        g.commit("--allow-empty", "-m", f"release {tag}")
    g.tag("-a", tag, "-m", tag)
    g.push("origin", cfg.branch)
    g.push("origin", tag)
    _bump_and_push(cfg, version_src)
    print(f"Release started: {tag}")
    return version


"""## Releasing

Run the full release workflow, individual changelog/PyPI/GitHub stages, or squash-merge a quick PR.
"""


class Release:
    """Create `CHANGELOG.md` entries and GitHub releases for a `fastship` project.

    Groups closed issues and pull requests under the fixed `breaking`, `enhancement`, and `bug` headings in `DEFAULT_LABEL_GROUPS`. Changes working directory to `cfg.root` during initialization.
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
        os.chdir(self.cfg.root)
        self.gh = _gh_api(owner, repo, token, self.cfg.root)

    async def _issues(self, label: str):
        its = await self.gh.issues.list_for_repo(state="closed", sort="created", since=self.commit_date, labels=label)
        return [o for o in its if (pr.get("merged_at") if (pr := o.get("pull_request")) else o.get("state_reason") != "not_planned")]

    async def _issue_groups(self): return await asyncio.gather(*map(self._issues, self.groups.keys()))

    async def changelog(
        self,
        debug: bool = False, # Return proposed release notes instead of updating `CHANGELOG.md`
    ):
        "Generate release notes from closed labeled GitHub issues since the latest GitHub release."
        from ghapi.core import APIError
        from packaging.version import Version
        if not self.changefile.exists(): self.changefile.write_text(CHANGELOG_TMPL, encoding="utf-8")
        try: self.commit_date = (lr := await self.gh.repos.get_latest_release()).published_at
        except APIError as e:
            if e.status_code != 404: raise
            lr, self.commit_date = None, "2000-01-01T00:00:00Z"
        if lr:
            run("git fetch --tags --quiet")
            _check_changelog_base(lr.tag_name)
            if Version(self.cfg.version) <= Version(lr.tag_name):
                print(f"Error: Version bump required: expected: >{lr.tag_name}, got: {self.cfg.version}.")
                raise SystemExit(1)
        res = f"\n## {self.cfg.version}\n\n"
        issues = await self._issue_groups()
        res += "\n\n".join(filter(None, (_issues_txt(*o) for o in zip(issues, self.groups.values()))))
        if debug: return res
        updated = update_changelog(self.changefile.read_text(encoding="utf-8"), self.cfg.version, res)
        self.changefile.write_text(updated, encoding="utf-8")
        Git(self.cfg.root, raise_exc=True).add(str(self.changefile))

    def latest_notes(self) -> str:
        "Return the latest `## <version>` entry from `CHANGELOG.md`."
        if not self.changefile.exists(): return ""
        its = re.split(r"^## ", self.changefile.read_text(encoding="utf-8"), flags=re.MULTILINE)
        return "\n".join(its[1].splitlines()[1:]).strip() if len(its) >= 2 else ""

    async def release(self) -> "Release":
        "Tag and create a GitHub release for `cfg.version` at the current pushed commit."
        notes = dict(generate_release_notes=True) if self.cfg.gh_only else dict(body=self.latest_notes())
        default = (await self.gh.repos.get()).default_branch
        latest = "true" if _release_branch() == default else "false"
        await self.gh.create_release(self.cfg.version, branch=_release_head(), make_latest=latest, **notes)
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
    """Run the release workflow for the current project, then bump and push the version.

    - Local Python packages (including notebook-authored packages): updates `CHANGELOG.md`, refreshes tracked exports, builds with `uv build --clear`, commits and pushes, creates the GitHub release, publishes via `uv publish`, and commits a `[skip ci]` version bump.
    - Package-less projects (`gh_only`): creates a GitHub release with auto-generated notes and bumps the static version.
    - Tag-published projects (Rust/maturin, Zig, npm, pure-Rust crates, or `release = "tag"`): verifies a clean git tree and `version-files`, refreshes tracked exports when applicable, pushes an annotated `v<version>` tag for CI, and commits a `[skip ci]` version bump.
    """
    cfg, pub, version_src = _load_release_target()
    if pub == "tag": return _tag_release(cfg, version_src)
    _release_branch()
    rel = Release(repo=repo, token=token, cfg=cfg)
    await _prepare_release(rel, no_changelog=no_changelog, no_editor=no_editor, yes=yes)
    _stage_artifacts(cfg.root, _refresh_artifacts(cfg))
    if not cfg.gh_only: _build_dist(cfg, wheel_only=wheel_only)
    _commit_release(cfg.root)
    version = version_src[0]
    await rel.release()
    print(f"GitHub release created: {version}")
    if not cfg.gh_only: _upload_dist(cfg.root, verbose=verbose)
    _bump_and_push(cfg, version_src)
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
    _release_branch()
    rel = Release(repo=repo, token=token)
    await _prepare_release(rel, no_changelog=no_changelog, no_editor=no_editor, yes=yes)
    _commit_release(rel.cfg.root)
    print(f"GitHub release created: {(await rel.release()).cfg.version}")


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

    Run from the default branch with no unpulled commits on `origin`. Creates a branch, commits tracked changes, pushes, opens and labels the PR, and squash-merges it. Afterward it deletes both remote and local PR branches and resets the default branch to `origin/<default>`.

    ```bash
    ship-pr "Add new feature"
    ship-pr "Fix bug" --label bug --body notes.md
    ```
    """
    g = Git(path, raise_exc=True)
    if not g.exists: raise CliError("Not a git repository")

    default = default_branch(path=Path(path))

    current = g.branch(show_current=True).strip()
    if current != default: raise CliError(f"Must be on {default} branch (currently on {current})")

    g.fetch("origin")
    try: behind = bool(g.log(f"HEAD..origin/{default}", oneline=True).strip())
    except Exception: behind = False
    if behind: raise CliError(f"Local {default} is behind origin. Run: git pull")

    try: has_commits = bool(g.log(f"origin/{default}..HEAD", oneline=True).strip())
    except Exception: has_commits = False
    has_changes = bool(g.status(porcelain=True, untracked_files="no"))
    if not has_commits and not has_changes: raise CliError("Nothing to PR: no unpushed commits and no uncommitted changes")

    slug = re.sub(r"[^a-zA-Z0-9]+", "-", title.lower()).strip("-")[:50]
    if len(slug) == 50: slug = slug.rsplit("-", 1)[0]
    pr_branch = branch or f"pr/{slug}"
    g.switch("-c", pr_branch)

    try:
        if has_changes: g.commit("-am", title)
        g.push("-u", "origin", pr_branch)

        gh = _gh_api(repo=repo, token=token, root=Path(path))
        if body == "-": pr_body = sys.stdin.read().strip()
        else: pr_body = Path(body).read_text(encoding="utf-8").strip() if body and "\n" not in body and os.path.exists(body) else body
        pr = await gh.pulls.create(title=title, head=pr_branch, base=default, body=pr_body)
        print(f"Created PR #{pr.number}: {pr.html_url}")

        await gh.issues.add_labels(pr.number, labels=[label])

        await gh.pulls.merge(pr.number, merge_method="squash", commit_title=title)
        print(f"Merged PR #{pr.number}")

        try: await gh.git.delete_ref(f"heads/{pr_branch}")
        except Exception: pass

    finally: g.switch(default)

    g.fetch("origin")
    g.reset("--hard", f"origin/{default}")
    g.branch("-D", pr_branch)
    print(f"Done! {default} updated to include squashed commit.")
