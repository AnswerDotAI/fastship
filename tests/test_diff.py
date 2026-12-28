import os, re, shlex, subprocess, sys
from fastcore.nbio import new_nb, write_nb
from fastcore.diff import render_file_diff, render_source_diff


def test_long_line_changes():
    prefix = ' '.join(f'word{i}' for i in range(80))+' '
    tail = ' '.join(f'tail{i}' for i in range(80))
    old, new = prefix+'green '+tail+' old\n', prefix+'blue '+tail+' new\n'
    for color in (False, True):
        result = render_source_diff(old, new, maxlen=80, color=color)
        visible = re.sub(r'\x1b\[[\d;]*m', '', result)
        _,removed,added = visible.splitlines()
        assert all(len(line)<=80 for line in visible.splitlines())
        assert removed.startswith('-…[') and 'green' in removed
        assert added.startswith('+…[') and 'blue' in added
        assert 'word0 ' not in result and ' new' not in result
    full = render_source_diff(old, new, maxlen=0)
    assert 'word0 ' in full and '[-old-]{+new+}' in full
    # Past the token limit for word matching, both excerpts must still show the edit.
    result = render_source_diff(prefix*10+'green', prefix*10+'blue', maxlen=80)
    assert 'green' in result and 'blue' in result


def test_final_newline():
    removed = render_source_diff('hello\n', 'hello')
    assert 'new file' in removed and len(removed.splitlines()) == 3
    added = render_source_diff('hello', 'world\n')
    assert 'old file' in added and '\n\n' not in added


def test_render_file_diff(tmp_path):
    a,b = tmp_path/'a',tmp_path/'b'
    a.write_text('hello green\n')
    b.write_text('hello blue\n')
    assert '[-green-]{+blue+}' in render_file_diff(a, b)
    for x,y,exp in ((b'\xff', b'\xff', ''), (b'\xff', b'\xfe', 'Binary files differ'), (b'a\x00b', b'a\x00c', 'Binary files differ')):
        a.write_bytes(x)
        b.write_bytes(y)
        assert render_file_diff(a, b) == exp


def test_git_driver(tmp_path):
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
    def git(*args): return subprocess.run(['git', *args], cwd=tmp_path, env=env, capture_output=True, text=True, check=True).stdout
    driver = tmp_path/'driver.py'
    driver.write_text('from fastship.diff import ship_diff_driver\nship_diff_driver()')
    git('init', '-q')
    git('config', 'user.name', 'fastship')
    git('config', 'user.email', 'fastship@fast.ai')
    git('config', 'diff.fastship.command', shlex.join([sys.executable, str(driver), '--maxlen', '80']))
    (tmp_path/'.gitattributes').write_text('*.md diff=fastship\n*.py diff=fastship\n*.ipynb diff=fastship\n')
    note, source = tmp_path/'note.md', tmp_path/'source.py'
    prefix = 'A notebook has words. '*20
    note.write_text(prefix+'This is a green notebook.\n')
    source.write_text('#| export\nx=1\n')
    nb_path = tmp_path/'demo.ipynb'
    nb = new_nb(['#| export\nx=1'])
    write_nb(nb, nb_path)
    git('add', '.')
    git('commit', '-qm', 'initial')
    note.write_text(prefix+'This is a blue notebook.\n')
    source.write_text('#| exports\nx=100\n')
    nb.cells[0].source = '#| export\nx=100'
    write_nb(nb, nb_path)
    result = git('diff')
    assert 'green notebook.' in result and 'blue notebook.' in result
    assert all(len(line)<=80 for line in result.splitlines() if line.startswith(('!', '-', '+')))
    assert '-#| export\n+#| exports' in result and '## modified' in result and '[export]' in result
    assert '[-1-]{+100+}' in result
    git('add', '.')
    git('commit', '-qm', 'edited')
    git('mv', 'note.md', 'renamed.md')
    git('update-index', '--chmod=+x', 'source.py')
    result = git('diff', '--cached', '--find-renames')
    assert 'note.md' in result and 'renamed.md' in result
    assert '100644' in result and '100755' in result
