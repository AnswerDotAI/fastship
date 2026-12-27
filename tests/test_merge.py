import os, shlex, subprocess, sys
from copy import deepcopy

from fastcore.nbio import dict2nb, mk_cell, read_nb, write_nb
from fastship.config import create_output

def test_git_merge_driver(tmp_path):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    def git(*args, check=True): return subprocess.run(['git', *args], cwd=tmp_path, env=env, capture_output=True, text=True, check=check)

    driver = tmp_path/'merge_driver.py'
    driver.write_text('import sys\nfrom fastship.merge import ship_merge\nsys.exit(ship_merge())\n', encoding='utf-8')
    git('init', '-q')
    git('config', 'user.email', 'fastship@fast.ai')
    git('config', 'user.name', 'fastship')
    git('config', 'merge.jupyternotebook.name', 'resolve conflicts with ship_fix')
    git('config', 'merge.jupyternotebook.driver', f'{shlex.join([sys.executable, str(driver)])} %O %A %B %P')
    (tmp_path/'.gitattributes').write_text('*.ipynb merge=jupyternotebook\n', encoding='utf-8')
    (tmp_path/'pyproject.toml').write_text('[tool.fastship]\nship-path = "nbs"\n', encoding='utf-8')
    nbs = tmp_path/'nbs'
    nbs.mkdir()

    meta = dict(nbformat=4, nbformat_minor=5, metadata=dict(kernelspec=dict(display_name='Python 3', language='python', name='python3')))
    base = dict2nb(dict(cells=[mk_cell('import random'), mk_cell('random.random()')], **meta))
    base.cells[-1].outputs = create_output('0.3314001088639852\n0.20280244713400464', 'plain')

    ours = deepcopy(base)
    ours.cells[0].source += ',os'
    ours.cells.insert(1, mk_cell('Calculate a random number:', cell_type='markdown'))
    ours.cells[-1].outputs = create_output('0.3379097372590093\n0.7379492349993123', 'plain')

    thrs = deepcopy(base)
    thrs.cells[0].source += ',sys'
    thrs.cells.insert(0, mk_cell('# Random numbers', cell_type='markdown'))
    thrs.cells[-1].outputs = create_output('0.6587181429602441\n0.5962200692415515', 'plain')

    p = nbs/'random.ipynb'
    write_nb(base, p)
    git('add', '.')
    git('commit', '-qm', 'add random.ipynb')
    default = git('branch', '--show-current').stdout.strip()

    git('checkout', '-qb', 'add-heading')
    write_nb(thrs, p)
    git('commit', '-qam', 'heading')

    git('checkout', '-q', default)
    write_nb(ours, p)
    git('commit', '-qam', 'docs')

    proc = git('merge', 'add-heading', check=False)
    assert proc.stderr == '' and proc.returncode != 0
    nb = read_nb(p)
    assert len({c['id'] for c in p.read_json()['cells']}) == len(nb.cells)
    assert [o.source for o in nb.cells] == [
        '# Random numbers', '`<<<<<<< HEAD`', 'import random,os', 'Calculate a random number:',
        '`=======`', 'import random,sys', '`>>>>>>> add-heading`', 'random.random()']
    assert nb.cells[-1].outputs[0]['data']['text/plain'] == '0.3379097372590093\n0.7379492349993123'
