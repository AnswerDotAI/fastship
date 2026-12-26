import io, json, warnings
from copy import deepcopy
from pathlib import Path

from fastcore.nbio import dict2nb, mk_cell, nb2dict, nb2str, new_nb, read_nb, validate_nb, write_nb
from fastcore.utils import working_directory
from fastship.clean import _clean_cell_output_id, clean_jupyter, clean_nb, process_write, ship_clean

TESTS_DIR = Path(__file__).parent

def test_clean_nb_metadata_outputs_and_repair():
    img_nb = read_nb(TESTS_DIR/'image.ipynb')
    assert img_nb.cells[0].outputs[0].data['image/png'].endswith('\n')
    clean_nb(img_nb)
    assert not img_nb.cells[0].outputs[0].data['image/png'].endswith('\n')

    meta_nb = read_nb(TESTS_DIR/'metadata.ipynb')
    nb1 = deepcopy(meta_nb)
    clean_nb(nb1)
    assert set(nb1.metadata) == {'kernelspec', 'nbdev'} and set(nb1.cells[1].metadata) == {'nbdev'}

    nb2 = deepcopy(meta_nb)
    clean_nb(nb2, allowed_metadata_keys={'my_extra_key'}, allowed_cell_metadata_keys={'my_extra_cell_key'})
    assert set(nb2.metadata) == {'kernelspec', 'nbdev', 'my_extra_key'}
    assert set(nb2.cells[1].metadata) == {'nbdev', 'my_extra_cell_key'}

    nb3 = deepcopy(meta_nb)
    clean_nb(nb3, clear_all=True)
    assert nb3.cells[1].metadata == dict(nbdev=dict(hide='true')) and nb3.cells[1].outputs == []

    inp = [
        'Lambda(func=<function _add2 at 0x7f8252378820>)',
        '[<PIL.Image.Image image mode=RGB size=320x240 at 0x7FAC4E2CF610>,\n',
        '(<a at 0x7f8252378820>, <b at 0x7EFE94247550>, <c at 0x7f8252378820>)']
    assert _clean_cell_output_id(inp) == [
        'Lambda(func=<function _add2>)', '[<PIL.Image.Image image mode=RGB size=320x240>,\n', '(<a>, <b>, <c>)']
    assert _clean_cell_output_id('foo\n<fn at 0x7f8252378820>\nbar') == 'foo\n<fn>\nbar'

    out_cell = dict(cell_type='code', source='x=1', metadata={}, execution_count=3, outputs=[
        dict(output_type='display_data', execution_count=3,
            data={'text/plain': ['<Obj at 0x1a2b>\n'], 'image/png': ['abc', 'def\n'], 'image/svg+xml': '<svg/>\n',
                'text/html': '<b>big</b>', 'application/x-custom': 'drop'},
            metadata=dict(fastship=dict(strip=['text/html']), nbdev=dict(strip=['application/x-custom']))),
        dict(output_type='stream', name='stdout', text='<stream at 0xdead>\n')])
    nb4 = dict(cells=[out_cell, dict(cell_type='markdown', source='hi', outputs=[], execution_count=1, metadata={})],
        metadata=dict(kernelspec=dict(name='python3', display_name='Python 3')), nbformat=4, nbformat_minor=4)
    clean_nb(nb4)
    o0 = nb4['cells'][0]['outputs'][0]
    assert o0['execution_count'] is None and o0['metadata'] == {}
    assert o0['data'] == {'text/plain': ['<Obj>\n'], 'image/png': 'abcdef', 'image/svg+xml': '<svg/>\n'}
    assert nb4['cells'][0]['outputs'][1]['text'] == '<stream>\n'
    assert nb4['nbformat_minor'] == 5 and nb4['cells'][0].get('id') and 'outputs' not in nb4['cells'][1]
    validate_nb(nb4)

    keep_id = dict(cells=[dict(cell_type='code', source='', metadata={}, outputs=[
        dict(output_type='stream', name='stdout', text='<x at 0x1234>')])], metadata={}, nbformat=4, nbformat_minor=5)
    clean_nb(keep_id, clean_ids=False)
    assert keep_id['cells'][0]['outputs'][0]['text'] == '<x at 0x1234>'

def test_process_write_streams_and_files(tmp_path, capsys):
    raw = nb2str(dict2nb(dict(cells=[mk_cell('1+1', execution_count=5)], metadata=dict(extra=1), nbformat=4, nbformat_minor=4)))
    out = io.StringIO()
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        process_write('Failed', clean_nb, io.StringIO(raw), out)
    assert not w
    parsed = json.loads(out.getvalue())
    assert parsed['nbformat_minor'] == 5 and parsed['metadata'] == {} and parsed['cells'][0]['execution_count'] is None

    nb_p = tmp_path/'demo.ipynb'
    nb_p.write_text(raw, encoding='utf-8')
    process_write('Failed', clean_nb, nb_p, disp=True)
    assert json.loads(capsys.readouterr().out)['metadata'] == {}
    assert json.loads(nb_p.read_text(encoding='utf-8'))['metadata'] == dict(extra=1)

    process_write('Failed', clean_nb, nb_p)
    assert json.loads(nb_p.read_text(encoding='utf-8'))['metadata'] == {}

def test_to_meta_ship_clean_and_clean_jupyter(tmp_path):
    c = mk_cell('#| hide\n#| eval: false\n#| export: utils\n1+1')
    c.directives_to_meta(['hide', 'eval'])
    assert c.metadata['nbdev'] == dict(hide='true', eval='false') and c.source == '#| export: utils\n1+1'
    c2 = mk_cell('#| export\n\n1+1')
    c2.directives_to_meta(['export'])
    assert (c2.source, c2.metadata['nbdev']) == ('1+1', dict(export='true'))

    proj, other = tmp_path/'proj', tmp_path/'other'
    for d in (proj, other): d.mkdir()
    (proj/'pyproject.toml').write_text(
        '[project]\nname="t"\n[tool.fastship]\nto_meta=["export"]\nallowed_metadata_keys=["keep_me"]\njupyter_hooks=true\n',
        encoding='utf-8')
    nb_p = proj/'a.ipynb'
    write_nb(dict2nb(dict(cells=[mk_cell('#| export\n1+1')], metadata=dict(keep_me=1, drop_me=2), nbformat=4, nbformat_minor=5)), nb_p)
    with working_directory(other): ship_clean.__wrapped__(str(nb_p))
    cleaned = read_nb(nb_p)
    assert cleaned.cells[0].source == '1+1' and cleaned.cells[0].metadata['nbdev'] == dict(export='true')
    assert set(cleaned.metadata) == {'keep_me'}

    nb_p2 = proj/'b.ipynb'
    write_nb(new_nb(['#| export\n1+1']), nb_p2)
    with working_directory(other): ship_clean.__wrapped__(str(nb_p2), to_meta='')
    kept = read_nb(nb_p2)
    assert kept.cells[0].source == '#| export\n1+1' and kept.cells[0].metadata == {}

    model = dict(type='notebook', content=nb2dict(new_nb(['#| export\n1+1'])))
    model['content']['cells'][0]['outputs'] = ['junk']
    clean_jupyter(nb_p, model)
    assert ''.join(model['content']['cells'][0]['source']) == '1+1'
    assert model['content']['cells'][0]['metadata']['nbdev'] == dict(export='true')
    validate_nb(model['content'])
    assert set(model['content']['cells'][0]) <= {'id', 'cell_type', 'source', 'metadata', 'outputs', 'execution_count'}

    (proj/'pyproject.toml').write_text('[project]\nname="t"\n[tool.fastship]\njupyter_hooks=false\n', encoding='utf-8')
    untouched = dict(type='notebook', content=nb2dict(new_nb(['#| export\n1+1'])))
    clean_jupyter(nb_p, untouched)
    assert ''.join(untouched['content']['cells'][0]['source']) == '#| export\n1+1'

def test_static_version(tmp_path):
    pkg = tmp_path/'demo'
    pkg.mkdir()
    init, manifest = pkg/'__init__.py', tmp_path/'pyproject.toml'
    init.write_text('"""Demo.\u2028Versioned."""\n__version__ = "1.2.3.post0"\nfrom .core import f\n')
    manifest.write_text('''[build-system]
build-backend = "setuptools.build_meta"

[project]
name = "demo"  # keep this
dynamic = ["version"]

[tool.setuptools.dynamic]
version = {attr = "demo.__version__"}

[tool.setuptools.packages.find]
include = ["demo"]
''')
    for _ in range(2): ship_clean(str(tmp_path), static_version=True)
    data = manifest.read_toml()
    assert data['project']==dict(name='demo', version='1.2.3.post0')
    assert data['tool']['setuptools']==dict(packages=dict(find=dict(include=['demo'])))
    assert 'name = "demo"  # keep this' in manifest.read_text()
    assert init.read_text()=='"""Demo.\u2028Versioned."""\nfrom .core import f\n'
