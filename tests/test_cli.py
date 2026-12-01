import sys, tempfile
from pathlib import Path
from fastcore.test import expect_fail
from fastcore.utils import working_directory
from watchdog.events import FileModifiedEvent, FileMovedEvent, DirModifiedEvent, DirDeletedEvent
from fastship.cli import ship_docs, _rebuild, preview_change, _watch_changes
from fastship.site import Site, _SiteSource


def test_cli_output_paths():
    with tempfile.TemporaryDirectory() as d:
        project = Path(d).resolve()
        docs = project/'docs'
        docs.mkdir()
        (docs/'ship.toml').write_text('ship-path = "."\noutput = "../_site"\n')
        (docs/'index.md').write_text('# Output paths')
        with working_directory(project): ship_docs('docs')
        assert (project/'_site/index.html').exists()
        with working_directory(docs): ship_docs.__wrapped__()
        assert (project/'_site/index.html').exists()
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
    for _, event, expected in cases: assert preview_change(event, src, dest) == expected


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
        src = _SiteSource(proj)
        for dest in (proj, proj.parent, pkg, pkg/'sub'):
            with expect_fail(ValueError, contains='sources'): src.output(dest)
        assert src.output() == proj/'_docs'


def test_native_site_defaults(tmp_path):
    (tmp_path/'Cargo.toml').write_text('[package]\nname = "cards"\ndescription = "A card game"\n')
    docs = tmp_path/'docs'
    docs.mkdir()
    (docs/'index.md').write_text('# Rules')
    site = Site.from_dir(docs)
    assert (site.settings.title, site.settings.description) == ('cards', 'A card game')
    assert not Site.from_dir(docs, py_docs=False).settings.get('title')
