import fastship.config as cfgmod, fastship.release as relmod
from fastgit import Git


def test_static_version_bump_synchronizes_copies_without_changing_init(tmp_path, monkeypatch):
    pyproject = tmp_path/"pyproject.toml"
    before = '''[project]
name = "demo"
version = "1.0.0.post1"
[tool.fastship]
branch = "main"
version-files = ["version.txt"]
'''
    pyproject.write_text(before)
    package = tmp_path/"demo"
    package.mkdir()
    init = package/"__init__.py"
    init_before = '__version__ = "9.9.9"\n'
    init.write_text(init_before)
    copy = tmp_path/"version.txt"
    copy.write_text("release: 1.0.0.post1\n")
    monkeypatch.chdir(tmp_path)
    cfgmod.ship_bump()
    assert pyproject.read_text() == before.replace("1.0.0.post1", "1.0.0.post2")
    assert copy.read_text() == "release: 1.0.0.post2\n"
    assert init.read_text() == init_before


def test_branch_uses_default_not_current_branch(tmp_path):
    g = Git(tmp_path, raise_exc=True)
    g.init("-b", "pr/demo")
    assert cfgmod.branch(path=tmp_path) == "main"
    g.symbolic_ref("refs/remotes/origin/HEAD", "refs/remotes/origin/master")
    cfg = cfgmod.get_config(tmp_path)
    assert cfg['branch'] == cfg.branch == 'master'
    assert cfgmod.branch({"branch": "release"}, path=tmp_path) == "release"


def test_stage_artifacts_skips_gitignored(tmp_path):
    g = Git(tmp_path, raise_exc=True)
    g.init("-b", "main")
    (tmp_path/".gitignore").write_text("pkg/ignored.py\n")
    pkg = tmp_path/"pkg"
    pkg.mkdir()
    kept, ign = pkg/"kept.py", pkg/"ignored.py"
    kept.write_text("x = 1\n")
    ign.write_text("y = 2\n")
    rels = relmod._stage_artifacts(g, [kept, ign])
    assert rels == ["pkg/kept.py"]
    assert g.diff("--cached", "--name-only").splitlines() == ["pkg/kept.py"]
    assert relmod._stage_artifacts(g, [ign]) == []


def test_changelog_cutoff():
    old,new = '2026-12-24','2026-12-25'
    assert relmod._closed_since(dict(closed_at=new), old)
    assert not relmod._closed_since(dict(closed_at=old, updated_at=new), old)
    assert not relmod._closed_since(dict(pull_request=dict(merged_at=old), updated_at=new), old)
    assert not relmod._closed_since(dict(pull_request=dict(merged_at=None), closed_at=new), old)


def test_site_release(tmp_path, monkeypatch):
    import asyncio, re, pytest
    root, origin = tmp_path/'site', tmp_path/'origin.git'
    root.mkdir()
    monkeypatch.chdir(root)
    g = Git(root, raise_exc=True)
    g.init('-b', 'master')
    g.config('user.name', 'fastship')
    g.config('user.email', 'fastship@example.com')
    g.init('--bare', str(origin))
    g.remote('add', 'origin', str(origin))
    (root/'ship.toml').write_text('release = "tag"')
    g.add('ship.toml')
    g.commit(m='post')
    head = g.head_sha
    with pytest.raises(SystemExit, match='not on origin'): asyncio.run(relmod.ship_release())
    g.push('origin', 'master')
    version = asyncio.run(relmod.ship_release())
    assert re.fullmatch(r'\d{8}-\d{6}', version)
    assert Git(origin).rev_parse(f'v{version}^{{}}').strip() == g.head_sha == head
    assert not g.status(porcelain=True)
