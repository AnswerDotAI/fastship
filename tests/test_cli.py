import sys, tempfile, tomlkit
from pathlib import Path
from fastcore.test import expect_fail
from fastcore.utils import working_directory
from watchdog.events import FileModifiedEvent, FileMovedEvent, DirModifiedEvent, DirDeletedEvent
from fastship.cli import ship_docs, ship_readme, _rebuild, preview_change, _watch_changes
from fastcore.nbio import mk_cell, new_nb, read_nb, write_nb
from fastcore.pyparse import parse_py_file
from fastship.config import SHIP_KEYS, read_ship_cfg, toml_set
from fastship.export import ship_export
from fastship.llms import docs_tree, project_llms
from fastship.scaffold import ship_new
from fastship.pydocs import py_page_specs
from fastship.site import PAGE_KEYS, SITE_KEYS, Site, SiteSource, discover_project_pages, unknown_keys
from fastship.test import find_test_mods, run_py_mod


def test_cli_output_paths():
    with tempfile.TemporaryDirectory() as d:
        project = Path(d).resolve()
        docs = project/'docs'
        docs.mkdir()
        (docs/'ship.toml').write_text('ship-path = "."\noutput = "../_site"\n')
        (docs/'index.md').write_text('# Output paths')
        (docs/'logo.svg.py').write_text('from pathlib import Path\nPath(__file__).with_name("late.txt").touch()\nprint("<svg/>")')
        with working_directory(project): ship_docs('docs')
        assert (project/'_site/index.html').exists()
        assert (project/'_site/logo.svg').exists() and not (project/'_site/late.txt').exists()
        with working_directory(docs): ship_docs.__wrapped__()
        assert (project/'_site/index.html').exists()
        assert (project/'_site/late.txt').exists()
        with working_directory(project): ship_docs('docs', output='preview')
        assert (project/'preview/index.html').exists()
        assert not (docs/'preview').exists()
        (docs/'index.qmd').write_text('```{python}\nraise RuntimeError("page ran before validation")\n```\n')
        with expect_fail(ValueError, contains='sources'): ship_docs(str(docs), output=str(docs/'public'))


def test_rebuild_replaces_stale_output_on_error():
    with tempfile.TemporaryDirectory() as d:
        build_root = Path(d)
        build_out = build_root/'_site'
        build_out.mkdir()
        (build_out/'stale.html').write_text('Old build')
        _rebuild(build_root, build_out, [sys.executable, '-c', 'raise SystemExit(1)'])
        assert [o.name for o in build_out.iterdir()] == ['index.html']
        assert 'Build failed' in (build_out/'index.html').read_text()


def test_preview_change_filters():
    src = Path('preview-example').resolve()
    dest = src/'_site'
    cases = [('Page modified', FileModifiedEvent(str(src/'index.md')), True),
        ('Output modified', FileModifiedEvent(str(dest/'index.html')), False),
        ('Hidden file modified', FileModifiedEvent(str(src/'.draft.md')), False),
        ('Bytecode modified', FileModifiedEvent(str(src/'__pycache__/page.pyc')), False),
        ('Hidden file moved to page', FileMovedEvent(str(src/'.page.tmp'), str(src/'page.md')), True),
        ('Page moved outside sources', FileMovedEvent(str(src/'page.md'), str(src.parent/'page.md')), True),
        ('Directory modified', DirModifiedEvent(str(src)), False),
        ('Directory deleted', DirDeletedEvent(str(src/'posts')), True)]
    for label, event, expected in cases: assert preview_change(event, src, dest) == expected, label


def test_watch_changes_signals_on_write():
    with tempfile.TemporaryDirectory() as d:
        watched = Path(d).resolve()
        with _watch_changes(watched, watched/'_site') as changed:
            (watched/'index.md').write_text('# Preview example')
            assert changed.wait(5) is True


def test_output_guard_protects_package_and_project_root():
    with tempfile.TemporaryDirectory() as d:
        proj = Path(d).resolve()
        (proj/'pyproject.toml').write_text('[project]\nname = "demo"\nversion = "0.1.0"\n')
        pkg = proj/'demo'
        pkg.mkdir()
        (pkg/'__init__.py').write_text('"""Demo."""\n# - order: 1\ndef hi(): return 1\n')
        src = SiteSource(proj)
        for dest in (proj, proj.parent, pkg, pkg/'sub'):
            with expect_fail(ValueError, contains='sources'): src.output(dest)
        assert src.output() == proj/'_docs'


def test_notebook_starter_exports(tmp_path):
    for kind,subdir in [('python',''), ('maturin','python'), ('zig','')]:
        root = ship_new(f'demo-{kind}', kind=kind, nb=True, path=tmp_path)
        ship_export(root)
        assert (root/subdir/f'demo_{kind}'/'core.py').is_file()
    src, index = root/'ship/00_core.ipynb', root/'demo_zig/_modidx.py'
    nb = read_nb(src)
    nb.cells[0].source += '\n- output-file: library.html'
    write_nb(nb, src)
    ship_export(root)
    assert 'library.html#hello' in index.read_text()
    nb.cells[0].source += '\n- draft: true'
    write_nb(nb, src)
    toml_set(root/'pyproject.toml', 'tool.fastship', {'draft-mode':'unlinked', 'sidebar-links':['00_core.ipynb']})
    (index.parent/'skill.py').write_text('"""Example package."""')
    ship_export(root)
    assert parse_py_file(index).literals['docs'] == {}
    assert 'demo_zig.core' not in project_llms(root)[0]['llms.txt']
    project = SiteSource(root).project_pages(settings={'exclude':['00_core.ipynb', 'api']})
    assert 'demo_zig.core' in project_llms(root, discovered=project)[0]['llms.txt']
    toml_set(root/'pyproject.toml', 'tool.fastship', {'math':'dollars', 'exclude':['00_core.ipynb']})
    ship_export(root)
    assert 'demo_zig.core.hello' not in index.read_text()
    ship_readme(root)
    intro = root/'index.ipynb'
    nb = read_nb(root/'ship/index.ipynb')
    nb.cells[-1].source += '\n\nProject introduction: $x^2$.'
    write_nb(nb, intro)
    ship_export(intro)
    assert 'Project introduction: $x^2$.' in (root/'README.md').read_text()


def test_modidx_repository_url(tmp_path):
    root = ship_new('demo', nb=True, gh_org='example', path=tmp_path)
    gh, gl = 'https://github.com/example/demo', 'https://gitlab.com/group/sub/demo'
    cases = [({'Repository':gl}, gl), ({'Repository':gl+'.git'}, gl), ({'Source':gl+'/'}, gl), ({'Repository':gl, 'Source':gh}, gl),
        ({'Repository':gh+'.git'}, gh), ({'Homepage':gh}, gh)]
    for urls, expected in cases:
        doc = tomlkit.parse((root/'pyproject.toml').read_text())
        doc['project']['urls'] = urls
        (root/'pyproject.toml').write_text(tomlkit.dumps(doc))
        ship_export(root)
        assert parse_py_file(root/'demo/_modidx.py').literals['d']['settings']['git_url'] == expected, urls


def test_native_site_defaults(tmp_path):
    desc = 'Play "🂡"'
    root = ship_new('cards', kind='crate', description=desc, gh_org='example', path=tmp_path)
    docs = root/'docs'
    docs.mkdir()
    write_nb(new_nb([mk_cell('#| export\n# Rules', 'markdown')]), docs/'index.ipynb')
    (docs/'draft.md').write_text('---\ndraft: true\n---\n\nNot for publication')
    site = Site.from_dir(docs, nbproc=False, draft_mode='unlinked')
    assert 'draft.md' not in next(f.content for f in site.files if f.dest=='llms.txt')
    assert (site.settings.title, site.settings.description) == ('cards', desc)
    (root/'DEV.md').write_text('# Development')
    assert site.linker(site.pages[0])('DEV.md').startswith('https://github.com/example/cards/blob/')
    assert not Site.from_dir(docs, py_docs=False).settings.get('title')
    guide = ship_new('guide', kind='site', description=desc, path=tmp_path)
    assert SiteSource(guide).ship['description'] == desc


def test_blog_llms(tmp_path):
    (tmp_path/'ship.toml').write_text('title = "News"\ndescription = "Weekly"\nsite-url = "https://site.test/"\nsidebar = false\ndraft-mode = "unlinked"')
    src = tmp_path/'ship'
    (src/'index.md').mk_write('---\nlisting:\n  contents: posts\n---')
    (src/'about.md').mk_write('# About')
    (src/'posts/a.md').mk_write('---\ntitle: First\ndate: 2026-01-01\ndescription: Intro\n---')
    (src/'posts/b/index.md').mk_write('---\ntitle: Next\ndate: 2026-01-02\n---\nFirst *paragraph*.\n\nEnd.')
    (src/'posts/draft.md').mk_write('---\ndraft: true\n---\nHidden')
    out = tmp_path/'_docs'
    Site.from_dir(tmp_path).build(out)
    txt = (out/'llms.txt').read_text()
    assert txt.startswith('# News\n\n> Weekly') and 'draft.md' not in txt and 'about.md' in txt
    assert txt.index('[Next](https://site.test/posts/b/index.md): First paragraph.') < txt.index('[First](https://site.test/posts/a.md): Intro')
    assert project_llms(tmp_path)[0]['llms.txt'] == txt
    (src/'llms.txt').write_text('Handwritten')
    Site.from_dir(tmp_path).build(out)
    assert (out/'llms.txt').read_text() == 'Handwritten'

def test_py_page_placement_and_order(tmp_path):
    (tmp_path/'pyproject.toml').write_text('[project]\nname = "demo"\nversion = "0.1.0"\n[tool.fastship]\napi-dir = ""\nllms-exclude = ["docments"]\n')
    ship, pkg = tmp_path/'ship', tmp_path/'demo'
    for p in (ship, pkg): p.mkdir()
    (ship/'03c_aio.md').write_text('# Async')
    (ship/'04_docments.md').write_text('# Docments')
    (pkg/'__init__.py').write_text('')
    (pkg/'guidance.py').write_text('"""Usage notes."""')
    (pkg/'diff.py').write_text('"""Text diffs."""\n# - order: 03d\n# - title: Text diffs\ndef f(): return 1\n')
    (pkg/'extra.py').write_text('"""Extra."""\n# - dir: ref\n# - output-file: renamed.html\n# - order: 2\ndef g(): return 1\n')
    (pkg/'custom.py').write_text('"""Custom."""\n# - path: guides/notes\n# - order: 1\ndef h(): return 1\n')
    cfg = read_ship_cfg(tmp_path)[0]
    project = SiteSource(tmp_path).project_pages()
    pages, urls = project.pages(), project.urls
    assert urls == {'demo.diff': 'diff.md', 'demo.extra': 'ref/renamed.md', 'demo.custom': 'guides/notes.md'}
    assert not unknown_keys(cfg, SITE_KEYS | SHIP_KEYS) and not any(unknown_keys(p.meta, PAGE_KEYS) for p in pages)
    top = [o.nm for o in Site(pages, **cfg).sections if hasattr(o, 'nm')]
    assert top == ['index', 'aio', 'diff', 'docments'] and not any(p.rel == 'api/index.md' for p in pages)
    tree = docs_tree(ship)
    assert 'demo.guidance' in tree['Docs']
    assert tree == docs_tree(tmp_path) == docs_tree(ship, discovered=project) == project_llms(tmp_path, discovered=project)[1]
    (pkg/'diff.py').write_text('"""Text diffs."""\n# - dir:\n# - order: 3d\ndef f(): return 1\n')
    assert py_page_specs(tmp_path, pkg, docs_dir=ship, api_dir='api')['demo.diff'][1].dest == 'diff.html'
    (ship/'03d_diff.md').write_text('# Existing')
    assert 'demo.diff' not in py_page_specs(tmp_path, pkg, docs_dir=ship, api_dir='api')
    (ship/'guide.md').write_text('---\nmodule: demo.diff\n---\n')
    assert py_page_specs(tmp_path)['demo.diff'][1].dest == 'guide.html'
    assert discover_project_pages(tmp_path)[1]['demo.diff'] == 'guide.md'
    pages, urls = discover_project_pages(tmp_path, ship, pkg, excl=['03*.md','guide.md','ref/*.md'], settings=cfg)
    assert urls == {'demo.custom':'guides/notes.md', 'demo.diff':'diff.md'} and 'diff.html' in pages.attrgot('dest')


def test_live_source_links():
    src = SiteSource(Path(__file__).parents[1])
    proc, _, pages = src._proj_setup(src.project_pages())
    assert any('/fastship/doclinks.py#L' in text for _,text in pages)
    assert '/fastship/maker.py#L' in proc.nl.code('fastship.maker.ModuleMaker')


def test_run_py_mod_no_stdlib_shadow(tmp_path):
    (tmp_path/'pyproject.toml').write_text('[project]\nname = "shadowdemo"\nversion = "0.1.0"\n')
    pkg = tmp_path/'shadowdemo'
    pkg.mkdir()
    init = pkg/'__init__.py'
    init.write_text('from .mod import f\n')
    (pkg/'xml.py').write_text('raise RuntimeError("shadowed stdlib xml")\n')
    (pkg/'mod.py').write_text('"""Mod.\n\n```{python}\nimport importlib.machinery as im, sys\nfrom pathlib import Path\nassert str(Path(__file__).parent) not in sys.path\nassert im.PathFinder.find_spec("xml").origin != str(Path(__file__).with_name("xml.py"))\nassert f() == 1\n```\n"""\ndef f(): return 1\n')
    ok, _, err = run_py_mod(init, mod_nm='shadowdemo')
    assert ok, err
    ok, _, err = run_py_mod(pkg/'mod.py')
    assert ok, err
    (pkg/'nested').mkdir()
    assert find_test_mods(tmp_path) and not find_test_mods(pkg/'nested')
