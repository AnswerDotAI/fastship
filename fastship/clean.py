"""Strip superfluous metadata, execution counts, and volatile output details from notebooks.

Clean notebooks before committing to remove execution counts, stray metadata, and volatile object addresses that cause unnecessary merge conflicts. Cleaning also adds missing cell IDs required by nbformat 4.5+ and can migrate listed `#|` comment directives into cell metadata via `to_meta`. See [Git-friendly Jupyter](/tutorials/git_friendly_jupyter.md) to configure Git diff and merge drivers or opt-in Jupyter pre-save cleaning.
"""
# - order: 9
# - title: clean

import re, sys
from functools import partial
from json import loads
from pathlib import Path
from warnings import warn

from fastcore.basics import nested_idx
from fastcore.nbio import dict2nb, join_out, nb2dict, nb2str, repair_nb, write_nb, _directive, _unparse_dir
from fastcore.script import CliError, bool_arg, call_parse
from fastcore.xtras import globtastic, rtoken_hex

from .config import _static_version, get_config

__all__ = ['clean_nb', 'process_write', 'ship_clean', 'clean_jupyter']

_repr_id_re = re.compile(r'(<.*?)( at 0x[0-9a-fA-F]+)(>)')

def _skip_or_sub(x): return _repr_id_re.sub(r'\1\3', x) if "at 0x" in x else x

def _clean_cell_output_id(lines): return _skip_or_sub(lines) if isinstance(lines, str) else [_skip_or_sub(o) for o in lines]

def _clean_cell_output(cell, clean_ids):
    "Remove `cell` output execution counts, optional object addresses in text reprs, and mimetypes listed under `fastship.strip` or `nbdev.strip`."
    for o in cell.get('outputs', []):
        if 'execution_count' in o: o['execution_count'] = None
        data = o.get('data', {})
        data.pop("application/vnd.google.colaboratory.intrinsic+json", None)
        for ns in ('fastship', 'nbdev'):
            for k in nested_idx(o, 'metadata', ns, 'strip') or []: data.pop(k, None)
        for k in data:
            if k.startswith('text') and clean_ids: data[k] = _clean_cell_output_id(data[k])
            if k.startswith('image') and "svg" not in k: data[k] = join_out(data[k]).rstrip()
        if 'text' in o and clean_ids: o['text'] = _clean_cell_output_id(o['text'])
        if 'metadata' in o: o['metadata'] = {}

def _clean_cell(cell, clear_all, allowed_metadata_keys, clean_ids):
    "Clean `cell` by removing superfluous metadata, or outputs and non-`nbdev` cell metadata if `clear_all`."
    if 'execution_count' in cell: cell['execution_count'] = None
    if 'outputs' in cell:
        if clear_all: cell['outputs'] = []
        else: _clean_cell_output(cell, clean_ids)
    if cell['source'] == ['']: cell['source'] = []
    keep = {'nbdev'} if clear_all else allowed_metadata_keys
    cell['metadata'] = {k:v for k,v in cell['metadata'].items() if k in keep}
    if 'id' not in cell: cell['id'] = rtoken_hex(4)

def clean_nb(
    nb, # Notebook dict or `AttrDict` to clean in place
    clear_all=False, # Remove cell outputs and non-`nbdev` cell metadata?
    allowed_metadata_keys:list=None, # Extra top-level notebook metadata keys to preserve
    allowed_cell_metadata_keys:list=None, # Extra per-cell metadata keys to preserve
    clean_ids=True, # Remove `at 0x...` object memory addresses from text outputs?
    repair:bool=True, # Fix structural notebook problems first via `repair_nb`?
):
    """Clean `nb` in place by stripping volatile metadata, execution counts, and noisy output details.

    Preserves `kernelspec`, `jupytext`, `doc`, `widgets`, and `nbdev` at the notebook level and `nbdev` on cells, plus any keys passed in `allowed_metadata_keys` or `allowed_cell_metadata_keys`. Strips trailing newlines from non-SVG image outputs, strips mimetypes listed under `fastship.strip` or `nbdev.strip` in output metadata, removes `at 0x...` addresses when `clean_ids=True`, adds missing cell IDs, and bumps `nbformat` 4 notebooks to minor version 5.

    ```{python}
    from fastcore.nbio import validate_nb
    nb = dict2nb(dict(
        cells=[dict(cell_type='markdown', source='hi', outputs=[], execution_count=1, metadata=dict(extra=1))],
        metadata=dict(kernelspec=dict(name='python3', display_name='Python 3'), custom=1, drop=2),
        nbformat=4, nbformat_minor=4))
    clean_nb(nb, allowed_metadata_keys={'custom'})
    assert set(nb.metadata) == {'kernelspec', 'custom'} and nb.nbformat_minor == 5
    assert 'outputs' not in nb.cells[0] and nb.cells[0].get('id')
    validate_nb(nb)
    ```
    """
    if repair: repair_nb(nb)
    metadata_keys = {"kernelspec", "jupytext", "doc", "widgets", "nbdev"}
    if allowed_metadata_keys: metadata_keys.update(allowed_metadata_keys)
    cell_metadata_keys = {"nbdev"}
    if allowed_cell_metadata_keys: cell_metadata_keys.update(allowed_cell_metadata_keys)
    for c in nb['cells']: _clean_cell(c, clear_all, cell_metadata_keys, clean_ids)
    if nb.get('metadata', {}).get('kernelspec', {}).get('name', None):
        nb['metadata']['kernelspec']['display_name'] = nb["metadata"]["kernelspec"]["name"]
    nb['metadata'] = {k:v for k,v in nb['metadata'].items() if k in metadata_keys}
    # Cell IDs were added in nbformat 4.5
    if nb.get('nbformat') == 4 and nb.get('nbformat_minor', 0) < 5: nb['nbformat_minor'] = 5

def _reconfigure(*strms):
    for s in strms:
        if hasattr(s, 'reconfigure'): s.reconfigure(encoding='utf-8')

def process_write(
    warn_msg:str, # Warning prefix emitted if reading, processing, or writing fails
    proc_nb, # In-place transform callable receiving the parsed notebook dict
    f_in, # Input notebook path or readable text stream
    f_out=None, # Output path or writable text stream (defaults to `f_in`)
    disp:bool=False, # Write transformed JSON to `sys.stdout` instead of `f_out`?
):
    """Read a notebook from `f_in`, transform it in place with `proc_nb`, and write the result to `f_out` or stdout.

    ```{python}
    import io
    from fastcore.nbio import new_nb
    out = io.StringIO()
    process_write('Failed', clean_nb, io.StringIO(nb2str(new_nb(['1+1']))), out)
    assert '"nbformat_minor": 5' in out.getvalue()
    ```
    """
    if disp: f_out = sys.stdout
    elif not f_out: f_out = f_in
    try:
        _reconfigure(f_in, f_out)
        txt = Path(f_in).read_text(encoding='utf-8') if isinstance(f_in, (str, Path)) else f_in.read()
        nb = loads(txt)
        proc_nb(nb)
        write_nb(nb, f_out) if isinstance(f_out, (str, Path)) else f_out.write(nb2str(nb))
    except Exception as e:
        warn(f'{warn_msg}')
        warn(e)

"""## Commands and directive migrations

Set `to_meta = ["export"]` in `ship.toml` or under `[tool.fastship]` in `pyproject.toml` to move listed directives from `#|` comments to cell metadata on every clean.
"""

def _cmt_dirs(cell):
    "Comment directives in `cell` as `{name: value}`, plus the partitioned `(dirs, code)` lines."
    dirs,code = cell._partition()
    return dict(t for t in (_directive(s, cell.lang_) for s in dirs) if t),dirs,code

def _rm_dir_lines(cell, dirs, code, names):
    "Rewrite `cell` source without the directive lines in `names`."
    keep = [o for o in dirs if (t := _directive(o, cell.lang_)) is None or t[0] not in names]
    while keep and not keep[0].strip(): keep.pop(0)
    cell.set_source(''.join(keep + code))

def _to_meta(cell, names):
    "Move comment directives in `names` to the cell's `nbdev` metadata key."
    cmts,dirs,code = _cmt_dirs(cell)
    move = {k:v for k,v in cmts.items() if k in names}
    if not move: return
    cell.setdefault('metadata', {}).setdefault('nbdev', {}).update({k:_unparse_dir(v) for k,v in move.items()})
    _rm_dir_lines(cell, dirs, code, move)

def _split_names(x): return x.split() if isinstance(x, str) else list(x or ())

def _dir_moves(nb, to_meta=None):
    "Move listed comment directives in `to_meta` to cell metadata in place."
    nbo = dict2nb(nb)
    names = _split_names(to_meta)
    for c in nbo.cells: _to_meta(c, names)
    nb['cells'] = nb2dict(nbo)['cells']

def _ship_clean(nb, path=None, clear_all=None, repair=True, to_meta=None):
    cfg = get_config(path)
    to_m = _split_names(cfg.get("to_meta") if to_meta is None else to_meta)
    if to_m: _dir_moves(nb, to_m)
    clean_nb(nb, clear_all or cfg.clear_all, cfg.get("allowed_metadata_keys") or [],
        cfg.get("allowed_cell_metadata_keys") or [], cfg.clean_ids, repair=repair)

@call_parse
def ship_clean(
    fname:str=None, # Notebook file or directory to clean (defaults to `config.ship_path`)
    clear_all:bool=False, # Remove cell outputs and non-`nbdev` cell metadata?
    disp:bool=False, # Print cleaned notebook JSON to stdout instead of writing files?
    stdin:bool=False, # Read notebook JSON from `sys.stdin` and write to `sys.stdout`?
    repair:bool_arg=True, # Fix structural problems such as stray outputs on non-code cells?
    to_meta:str=None, # Space-separated directive names to move to cell metadata (defaults to config `to_meta`)
    static_version:bool=False, # Move the setuptools version from __init__.py to pyproject.toml instead of cleaning notebooks
):
    """Clean all notebooks in `fname` to avoid merge conflicts.

    To migrate an older setuptools project, run `ship-clean --static-version` at the root. This moves the literal `__version__` from the package's `__init__.py` into `[project].version` in `pyproject.toml` instead of cleaning notebooks. Replace uses of `pkg.__version__` with `importlib.metadata.version("distribution-name")`.

    Defaults to `config.ship_path` when `fname` is omitted, and resolves each file's own project configuration. Configure `allowed_metadata_keys`, `allowed_cell_metadata_keys`, and `to_meta` in `ship.toml` or under `[tool.fastship]` in `pyproject.toml`:

    ```toml
    [tool.fastship]
    allowed_metadata_keys = ["k1", "k2"]
    allowed_cell_metadata_keys = ["k1", "k2"]
    to_meta = ["export"]
    ```
    """
    if static_version:
        if stdin or disp: raise CliError('--static-version cannot be combined with --stdin or --disp')
        return _static_version(get_config(fname))
    _clean = partial(_ship_clean, clear_all=clear_all, repair=repair, to_meta=to_meta)
    if stdin: return process_write('Failed to clean notebook', _clean, f_in=sys.stdin, f_out=sys.stdout)
    if fname is None: fname = get_config().ship_path
    if not fname: return
    for f in globtastic(fname, file_glob='*.ipynb', skip_folder_re='^[_.]'):
        process_write('Failed to clean notebook', partial(_clean, path=f), f_in=f, disp=disp)

"## Jupyter"

def clean_jupyter(
    path, # Notebook path passed by Jupyter's pre-save hook
    model, # Jupyter content model dict cleaned in place
    **kwargs
):
    """Clean Jupyter `model` before saving to `path` when `jupyter_hooks = true` is configured for the project.

    Implements a `pre_save_hook` for Jupyter's [file save hook API](https://jupyter-server.readthedocs.io/en/latest/developers/savehooks.html). See [Git-friendly Jupyter](/tutorials/git_friendly_jupyter.md#opt-in-jupyter-pre-save-cleaning) for opt-in setup.
    """
    if not (model['type']=='notebook' and model['content']['nbformat']==4): return
    if get_config(path).jupyter_hooks: _ship_clean(model['content'], path=path)
