from pathlib import Path

from fastcore.nbio import mk_cell, new_nb, read_nb, write_nb
from fastcore.test import expect_fail
from fastship.export import nb_export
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
