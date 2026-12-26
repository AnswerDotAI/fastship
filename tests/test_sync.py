from pathlib import Path

from fastcore.nbio import mk_cell, new_nb, read_nb, write_nb
from fastcore.test import expect_fail
from fastship.export import nb_export, ship_export
from fastship.sync import _update_mod, ship_update

def test_sync_roundtrip(tmp_path):
    with expect_fail(ValueError): ship_update(Path('04_sync.ipynb'))
    (tmp_path/'pyproject.toml').write_text('[project]\nname = "mypkg"\nversion = "0.1.0"\n', encoding='utf-8')
    nb_p, lib_p = tmp_path/'ship'/'00_demo.ipynb', tmp_path/'mypkg'
    for d in (nb_p.parent, lib_p): d.mkdir()
    nb = new_nb([
        mk_cell('#| default_exp sub.demo', id='c0'),
        mk_cell('#| export\nfrom mypkg import bar\nfrom mypkg.sub.other import foo\n\ndef add(a, b): return a + b', id='c1'),
        mk_cell('def sub(a, b): return a - b', id='c2', metadata=dict(nbdev=dict(export='true')))])
    write_nb(nb, nb_p)
    nb_export(nb_p, lib_path=lib_p)
    py_p = lib_p/'sub'/'demo.py'
    txt = py_p.read_text(encoding='utf-8')
    py_p.write_text(txt.replace('a + b', 'a + b + 1').replace('a - b', 'a - b - 1'), encoding='utf-8')
    ship_update(py_p)
    cells = {c.id: c.source for c in read_nb(nb_p).cells}
    assert cells['c1'] == '#| export\nfrom mypkg import bar\nfrom mypkg.sub.other import foo\n\ndef add(a, b): return a + b + 1'
    assert cells['c2'] == 'def sub(a, b): return a - b - 1'

    link = tmp_path/'alias'
    link.symlink_to(tmp_path)
    py_p.write_text(py_p.read_text(encoding='utf-8').replace('a - b - 1', 'a - b - 2'), encoding='utf-8')
    _update_mod(py_p, link)
    assert read_nb(nb_p).cells[2].source == 'def sub(a, b): return a - b - 2'

    py_p.write_text(txt.replace('# %% #c2', '# %% #missing'), encoding='utf-8')
    with expect_fail(ValueError): ship_update(py_p)

def _scrub_project(tmp_path, *cells):
    "Export `cells` from a project using `scrub_magics`, returning the notebook and module paths"
    toml = '[project]\nname = "mypkg"\nversion = "0.1.0"\n\n[tool.fastship]\nexport_procs = ["fastship.maker:scrub_magics"]\n'
    (tmp_path/'pyproject.toml').write_text(toml, encoding='utf-8')
    nb_p = tmp_path/'ship'/'00_demo.ipynb'
    for d in (nb_p.parent, tmp_path/'mypkg'): d.mkdir()
    (tmp_path/'mypkg'/'__init__.py').touch()
    write_nb(new_nb([mk_cell('#| default_exp demo', id='c0')] + [mk_cell(o, id=f'c{i}') for i,o in enumerate(cells, 1)]), nb_p)
    ship_export(str(tmp_path))
    return nb_p, tmp_path/'mypkg'/'demo.py'

def _edit_sync(py_p, *edits):
    txt = py_p.read_text(encoding='utf-8')
    for old,new in edits:
        assert old in txt
        txt = txt.replace(old, new)
    py_p.write_text(txt, encoding='utf-8')
    ship_update(py_p)

def _srcs(nb_p): return [c.source for c in read_nb(nb_p).cells[1:]]

def test_sync_keeps_magics(tmp_path):
    cells = ['#| export\n%matplotlib inline\ndef f(): return 1',
             '%%time\n#| export\nfrom mypkg.other import foo\n\nx = 1\n%time foo(x)\n%time foo(x)\ny = 1',
             '#| export\n%%time\na = 1\nb = 2\n\n%matplotlib inline\nc = 3\n%time print(c)\n',
             '#| export\n%load_ext autoreload\n%autoreload 2\n\nfrom mypkg.other import bar\nz = bar\n%time z']
    nb_p, py_p = _scrub_project(tmp_path, *cells)
    nb_txt = nb_p.read_text(encoding='utf-8')
    ship_update(py_p)
    assert nb_p.read_text(encoding='utf-8') == nb_txt

    _edit_sync(py_p, ('return 1', 'return 2'))
    assert _srcs(nb_p) == ['#| export\n%matplotlib inline\ndef f(): return 2', *cells[1:]]

    _edit_sync(py_p, ('from .other import foo', 'import os\nfrom .other import foo, baz'), ('y = 1', 'y = 2\nw = 3'),
        ('a = 1\nb = 2', 'a = 10'), ('c = 3', 'c = 30'), ('z = bar', 'z = bar()'))
    assert _srcs(nb_p)[1:] == [
        '%%time\n#| export\nimport os\nfrom mypkg.other import foo, baz\n\nx = 1\n%time foo(x)\n%time foo(x)\ny = 2\nw = 3',
        '#| export\n%%time\na = 10\n\n%matplotlib inline\nc = 30\n%time print(c)\n',
        '#| export\n%load_ext autoreload\n%autoreload 2\n\nfrom mypkg.other import bar\nz = bar()\n%time z']

def test_sync_keeps_magics_when_lines_deleted(tmp_path):
    nb_p, py_p = _scrub_project(tmp_path, '#| export\na = 1\n%time a\nb = 2\nc = 3')
    _edit_sync(py_p, ('a = 1\nb = 2\n', ''))
    assert _srcs(nb_p) == ['#| export\n%time a\nc = 3']

def test_sync_without_scrub_magics_deletes_magics(tmp_path):
    (tmp_path/'pyproject.toml').write_text('[project]\nname = "mypkg"\nversion = "0.1.0"\n', encoding='utf-8')
    nb_p, lib_p = tmp_path/'ship'/'00_demo.ipynb', tmp_path/'mypkg'
    for d in (nb_p.parent, lib_p): d.mkdir()
    write_nb(new_nb([mk_cell('#| default_exp demo', id='c0'), mk_cell('#| export\nx = 1\n%time x', id='c1')]), nb_p)
    nb_export(nb_p, lib_path=lib_p)
    _edit_sync(lib_p/'demo.py', ('\n%time x', ''))
    assert _srcs(nb_p) == ['#| export\nx = 1']
