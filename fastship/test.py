"""Execute literate `.py` modules as tests by running top-level code interspersed with ```` ```{python} ```` docstring examples.

Run `ship-test` from the command line or `test_py` / `run_py_mod` in Python to execute each top-level AST statement in a fresh `execnb.shell.CaptureShell` alongside every ```` ```{python} ```` block in module, class, function, method, and top-level section docstrings (including compiled PyO3 extension docstrings on explicitly re-exported symbols). On `[tool.nbdev]` repositories, `ship-test` delegates to `nbdev-test`.

```bash
ship-test
ship-test --flags slow
ship-test --do-all
ship-test fastship/config.py
```

Plain ```` ```python ```` fences remain non-executed illustrative examples. Start a top-level string with `#| hide` to keep setup imports or inline assertions out of `doc()` and rendered docs while still running its ```` ```{python} ```` blocks. Inside ```` ```{python} ```` blocks, `fastcore.nbio` directives (`#| eval: false`, `#| slow`, `#| notest`, `#| hide`) and module frontmatter (`# - skip_exec: true`, `# - eval: false`) mirror `nbdev-test`. Installing `fastship[test]` also registers a `pytest11` plugin so `pytest -q` runs eligible literate modules alongside `tests/`.

Commands raise `CliError` when `execnb` or `nbdev` is missing, and `FileNotFoundError` when a target path or project package cannot be found.
"""
# - order: 4
# - title: Literate module testing

import ast, asyncio, importlib, inspect, os, re, sys, time
from pathlib import Path
from typing import Literal, NamedTuple

from fastcore.all import *  # L, call_parse, CliError, nested_idx, num_cpus, parallel, str2bool, working_directory, globtastic
from fastcore.nbio import does_cell_eval, fm_default_eval, mk_cell
from fastcore.project import project_root
from pyskills.docs import _cls_members, _member_name, py_fences, py_frontmatter

from fastship.config import find_pkg_path, is_nbdev, ship_cfg

__all__ = [
    "ship_test", "test_py", "run_py_mod",
    "PyStep", "py_steps", "native_doc_steps", "should_run_step", "has_py_tests", "find_test_mods",
]

_DEFAULT_TST_FLAGS = ("notest", "slow")
_SKIP_NAMES = {"skill.py", "guidance.py", "_modidx.py"}


def _import_capture_shell():
    try: from execnb.shell import CaptureShell
    except ImportError: raise CliError("execnb is required for `ship-test` (install `fastship[test]` or `fastship[all]`)")
    return CaptureShell


def _nbdev_test(data: dict):
    if not is_nbdev(data): return None
    try: import nbdev.test
    except ImportError: raise CliError("nbdev is required for `[tool.nbdev]` projects (install `nbdev` or `fastship[all]`)")
    return nbdev.test


def _tst_flags(data: dict) -> tuple[str, ...]:
    raw = ship_cfg(data).get("tst-flags") or ship_cfg(data).get("tst_flags")
    if raw is None: return _DEFAULT_TST_FLAGS
    return tuple(raw.split() if isinstance(raw, str) else raw)


def _mod_info(fn: Path, pkg_path: Path) -> tuple[str, str]:
    pkg_name = pkg_path.name
    rel = fn.relative_to(pkg_path)
    if rel.name == "__init__.py":
        nm = ".".join([pkg_name, *rel.parts[:-1]])
        return nm, nm
    parts = [pkg_name, *rel.with_suffix("").parts]
    return ".".join(parts), ".".join(parts[:-1])


"""## Running tests

Execute one module directly with `run_py_mod` or `test_py`, or run all eligible package modules in isolated worker processes via `ship_test`.
"""


@call_parse(pos=["path"])
def ship_test(
    path: str = None,      # Project directory or single `.py` file (defaults to nearest `pyproject.toml`)
    flags: str = "",       # Space-separated test flags to enable (e.g. `"slow"`)
    do_all: bool = False,  # Run all flagged blocks regardless of `tst-flags`
    n_workers: int = None, # Parallel worker processes (defaults to `0` for one module, else up to 8)
    timing: bool = False,  # Print per-module elapsed time sorted slowest first
    do_print: bool = False,# Print start and completion lines for each module
    pause: float = 0.01,   # Seconds to pause between launching parallel workers
    verbose: bool = False, # Stream stdout and stderr from executed code blocks
    timeout: int = 600,    # Per-step timeout in seconds (`0` disables timeout)
    file_re: str = None,   # Only run modules whose path matches this regex
) -> None:
    "Run literate `.py` module tests in parallel, each in an isolated process; delegates `[tool.nbdev]` repos to `nbdev-test`."
    target = Path(path).expanduser() if path else None
    root, data, _ = project_root(target.parent if target and target.is_file() else target)
    if nbt := _nbdev_test(data):
        return nbt.nbdev_test(path=path or str(root), flags=flags, n_workers=n_workers, timing=timing,
            do_print=do_print, pause=pause, verbose=verbose, cell_timeout=timeout or None, file_re=file_re)
    _import_capture_shell()
    mods = find_test_mods(path, file_re=file_re)
    if not mods: return print("No modules with executable `{python}` blocks were found.")
    skip_flags = () if do_all else _tst_flags(data)
    force_flags = tuple(flags.split())
    nw = (0 if len(mods) == 1 else min(num_cpus(), 8)) if n_workers is None else n_workers
    results = parallel(_run_mod_task, mods, skip_flags=skip_flags, force_flags=force_flags, do_print=do_print,
        verbose=verbose, timeout=timeout or None, n_workers=nw, pause=pause, max_tasks_per_child=1)
    passed, times = zip(*results)
    if all(passed): print("Success.")
    else:
        failed = "\n\t".join(str(m[0].relative_to(m[3])) for ok, m in zip(passed, mods) if not ok)
        sys.stderr.write(f"\nfastship Tests Failed On The Following Modules:\n{'=' * 50}\n\t{failed}\n")
        sys.exit(1)
    if timing:
        for i, dt in sorted(enumerate(times), key=lambda o: o[1], reverse=True): print(f"{mods[i][0].relative_to(mods[i][3])}: {dt:.2f}s")


def _run_mod_task(item, skip_flags=(), force_flags=(), do_print=False, verbose=False, timeout=600):
    fn, mod_nm, pkg, root = item
    return test_py(fn, mod_nm=mod_nm, pkg=pkg, root=root, skip_flags=skip_flags, force_flags=force_flags,
        do_print=do_print, showerr=True, verbose=verbose, timeout=timeout)


def test_py(
    fn: str | Path,         # Path to the `.py` module to execute
    mod_nm: str = None,     # Importable module name (inferred from project layout when omitted)
    pkg: str = None,        # Parent package name for relative imports (inferred from `mod_nm`)
    root: Path = None,      # Working directory during execution (defaults to project root or `fn.parent`)
    skip_flags=None,        # Directive flags that skip a `{python}` block unless forced
    force_flags=None,       # Directive flags forced to run despite `skip_flags`
    do_print: bool = False, # Print start and completion lines
    showerr: bool = True,   # Write failure traceback to stderr
    verbose: bool = False,  # Stream stdout and stderr from executed blocks
    timeout: int = 600,     # Per-step timeout in seconds (`None` disables timeout)
) -> tuple[bool, float]:    # `(passed, elapsed_seconds)`
    "Execute literate tests in `fn`, printing formatted tracebacks to stderr on failure."
    fn = Path(fn)
    if do_print: print(f"Starting {fn}")
    ok, dt, err = run_py_mod(fn, mod_nm=mod_nm, pkg=pkg, root=root, skip_flags=skip_flags, force_flags=force_flags,
        verbose=verbose, timeout=timeout)
    if err and showerr: sys.__stderr__.write(err.rstrip() + "\n")
    if do_print: print(f"- Completed {fn}")
    return ok, dt


def _infer_mod_ctx(fn: Path, mod_nm: str | None, pkg: str | None, root: Path | None) -> tuple[str, str, Path]:
    if root is None:
        try: root, data, _ = project_root(fn.parent)
        except Exception: root, data = fn.parent, {}
    else: data = (root/"pyproject.toml").read_toml() if (root/"pyproject.toml").is_file() else {}
    if mod_nm is None:
        try:
            pkg_path = find_pkg_path(root, data) if data else None
            if pkg_path and fn.resolve().is_relative_to(pkg_path.resolve()):
                mod_nm, inferred_pkg = _mod_info(fn.resolve(), pkg_path.resolve())
                if pkg is None: pkg = inferred_pkg
        except Exception: pass
    if mod_nm is None: mod_nm = fn.stem
    if pkg is None: pkg = mod_nm.rpartition(".")[0]
    return mod_nm, pkg, root


def _exec_step(k, step: "PyStep", fn: Path, verbose: bool, timeout: int | None) -> str:
    k.run(step.code, verbose=verbose, timeout=timeout)
    if k.exc is None: return ""
    loc = f"{fn}:{step.lineno} ({step.label})"
    return k.prettytb(fname=loc) or f"{type(k.exc).__name__} in {loc}: {k.exc}\n"


def _run_steps(k, steps: list["PyStep"], fn: Path, pkg: str, default_eval: bool, skip_flags, force_flags, verbose: bool, timeout: int | None) -> str:
    for step in steps:
        if not should_run_step(step, default_eval, skip_flags, force_flags): continue
        if err := _exec_step(k, step, fn, verbose, timeout): return err
        if step.kind == "code" and pkg and step.code.lstrip().startswith("from "):
            for ns_step in native_doc_steps(step.code, k.user_ns, pkg, step.lineno):
                if not should_run_step(ns_step, default_eval, skip_flags, force_flags): continue
                if err := _exec_step(k, ns_step, fn, verbose, timeout): return err
    return ""


def run_py_mod(
    fn: str | Path,        # Path to the `.py` module to execute
    mod_nm: str = None,    # Importable module name (inferred from project layout when omitted)
    pkg: str = None,       # Parent package name for relative imports (inferred from `mod_nm`)
    root: Path = None,     # Working directory during execution (defaults to project root or `fn.parent`)
    skip_flags=None,       # Directive flags that skip a `{python}` block unless forced
    force_flags=None,      # Directive flags forced to run despite `skip_flags`
    verbose: bool = False, # Stream stdout and stderr from executed blocks
    timeout: int = 600,    # Per-step timeout in seconds (`None` disables timeout)
) -> tuple[bool, float, str]: # `(passed, elapsed_seconds, error_text)`
    "Execute top-level code and ```` ```{python} ```` blocks in `fn` inside a fresh `CaptureShell`."
    fn = Path(fn).resolve()
    src = fn.read_text(encoding="utf-8")
    fm = py_frontmatter(src)
    if str2bool(fm.get("skip_exec", False)): return True, 0.0, ""
    mod_nm, pkg, root = _infer_mod_ctx(fn, mod_nm, pkg, root)
    default_eval = fm_default_eval(fm)
    steps = py_steps(src)
    CaptureShell = _import_capture_shell()
    if pkg and fn.name != "__init__.py" and pkg not in sys.modules:
        try: importlib.import_module(pkg)
        except Exception: pass
    prev_test, prev_mod = os.environ.get("IN_TEST"), sys.modules.get(mod_nm)
    os.environ["IN_TEST"] = "1"
    t0 = time.monotonic()
    try:
        k = CaptureShell(fn, timeout=timeout)
        k.user_module.__name__, k.user_module.__package__, k.user_module.__file__ = mod_nm, pkg, str(fn)
        if fn.name == "__init__.py": k.user_module.__path__ = [str(fn.parent)]
        sys.modules[mod_nm] = k.user_module
        k.user_ns.update(__name__=mod_nm, __package__=pkg, __file__=str(fn))
        before = asyncio.all_tasks(k.loop)
        with working_directory(root):
            err = _run_steps(k, steps, fn, pkg, default_eval, skip_flags or (), force_flags or (), verbose, timeout)
        if leaks := k._reap(before, 5): err = f"{err}{fn}: {len(leaks)} leaked task(s) survived cancellation\n"
        return not err, time.monotonic() - t0, err
    finally:
        if prev_mod is None: sys.modules.pop(mod_nm, None)
        else: sys.modules[mod_nm] = prev_mod
        if prev_test is None: os.environ.pop("IN_TEST", None)
        else: os.environ["IN_TEST"] = prev_test


"""## Discovering and extracting steps

Pure helpers for turning a module's AST and docstrings into ordered `PyStep` objects, filtering by directives, and finding eligible test modules.
"""


class PyStep(NamedTuple):
    "One executable unit from a Python module: top-level code (`kind='code'`) or a ```` ```{python} ```` block (`kind='doc'`)."
    kind: Literal["code", "doc"] # `'code'` for top-level statement, `'doc'` for a docstring/section `{python}` block
    code: str                    # Source code to run in `CaptureShell`
    lineno: int                  # 1-based starting line number in the `.py` file
    label: str                   # Human-readable step label (e.g. `'ship_bump docstring'`, `'module docstring'`)
    directives: dict[str, str]   # Parsed `#| key: val` directives (empty for `'code'` steps)


def _is_str_expr(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _node_span(node: ast.AST) -> tuple[int, int]:
    start = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", ()))])
    return start, getattr(node, "end_lineno", node.lineno)


def _blocks_from_doc(doc: str, base_lineno: int, label: str, defaults: dict = None) -> list[PyStep]:
    if not doc: return []
    clean = inspect.cleandoc(doc)
    base_dirs = {k: v for k, v in (defaults or {}).items() if k != "hide"}
    res = []
    for code, off in py_fences(clean):
        dirs = base_dirs | mk_cell(code).directives
        res.append(PyStep("doc", code, base_lineno + off, label, dirs))
    return res


def _def_doc_steps(node: ast.AST, prefix: str = "") -> list[PyStep]:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) or not node.body: return []
    qual = f"{prefix}{node.name}"
    res = _blocks_from_doc(node.body[0].value.value, node.body[0].lineno, f"{qual} docstring") if _is_str_expr(node.body[0]) else []
    if isinstance(node, ast.ClassDef):
        for sub in node.body: res += _def_doc_steps(sub, f"{qual}.")
    return res


def py_steps(
    src: str, # Python module source text
) -> list[PyStep]: # Ordered `PyStep` items ready for execution
    "Extract top-level code statements and ```` ```{python} ```` docstring blocks in execution order."
    lines = src.splitlines()
    body = ast.parse(src).body
    steps, deferred = [], []
    start_idx = 0
    if body and _is_str_expr(body[0]):
        start_idx = 1
        doc_val = body[0].value.value
        steps.append(PyStep("code", f"__doc__ = {doc_val!r}", body[0].lineno, "module docstring", {}))
        deferred = _blocks_from_doc(doc_val, body[0].lineno, "module docstring")
    for node in body[start_idx:]:
        if _is_str_expr(node):
            clean = inspect.cleandoc(node.value.value)
            top_dirs = mk_cell(clean).directives
            steps += _blocks_from_doc(clean, node.lineno, f"L{node.lineno} section", defaults=top_dirs)
            continue
        s, e = _node_span(node)
        steps.append(PyStep("code", "\n".join(lines[s - 1 : e]), s, getattr(node, "name", f"L{s}"), {}))
        steps += _def_doc_steps(node)
    return steps + deferred


def _native_source_mod(node: ast.ImportFrom, pkg: str):
    if not pkg: return None
    target = ("." * node.level + (node.module or "")) if node.level else (node.module or "")
    if not target: return None
    try: mod_nm = importlib.util.resolve_name(target, pkg)
    except Exception: return None
    top = pkg.split(".")[0]
    if mod_nm != top and not mod_nm.startswith(f"{top}."): return None
    mod = sys.modules.get(mod_nm)
    if mod is None: return None
    mf = getattr(mod, "__file__", None) or ""
    return mod if not mf.endswith(".py") else None


def _obj_doc_steps(name: str, obj, lineno: int) -> list[PyStep]:
    res = _blocks_from_doc(getattr(obj, "__doc__", "") or "", lineno, f"{name} docstring")
    if isinstance(obj, type):
        for m in _cls_members(obj):
            if mnm := _member_name(m): res += _blocks_from_doc(getattr(m, "__doc__", "") or "", lineno, f"{name}.{mnm} docstring")
    return res


def native_doc_steps(
    code: str,      # Single top-level `from ... import ...` statement source
    ns: dict,       # Execution namespace after running `code`
    pkg: str,       # Package name used to resolve relative imports
    lineno: int = 1,# 1-based line number of the import statement
) -> list[PyStep]:  # Extracted `{python}` steps from compiled native extension docstrings
    "Extract ```` ```{python} ```` blocks from compiled native extension symbols imported by `code`."
    try: body = ast.parse(code).body
    except SyntaxError: return []
    if len(body) != 1 or not isinstance(body[0], ast.ImportFrom): return []
    return _import_native_steps(body[0], ns, pkg, lineno)


def _import_native_steps(node: ast.ImportFrom, ns: dict, pkg: str, lineno: int = None) -> list[PyStep]:
    if _native_source_mod(node, pkg) is None: return []
    ln = node.lineno if lineno is None else lineno
    return [s for a in node.names if a.name != "*" and not (nm := a.asname or a.name).startswith("_") and nm in ns
        for s in _obj_doc_steps(nm, ns[nm], ln)]


def should_run_step(
    step: PyStep,           # Step returned by `py_steps` or `native_doc_steps`
    default_eval: bool = True, # Module-level default eval flag from frontmatter
    skip_flags=(),          # Flag names that skip matching `{python}` blocks
    force_flags=(),         # Flag names that override `skip_flags`
) -> bool:                  # `True` when `step` should execute
    "Return `True` when `step` participates in a test run under the given `default_eval` and flags."
    if step.kind == "code": return True
    cell = mk_cell(step.code)
    if step.directives and step.directives != cell.directives: cell.directives = step.directives
    if not does_cell_eval(cell, default_eval): return False
    active_skip = set(L(skip_flags)) - set(L(force_flags))
    return not (active_skip & set(step.directives))


def _has_native_sibling(path: Path) -> bool: return any(path.parent.glob("*.so")) or any(path.parent.glob("*.pyd"))


def has_py_tests(
    path: str | Path,   # Path to a `.py` source file
    mod_nm: str = None, # Optional importable module name (used only for native `.so` re-export checks)
    pkg: str = None,    # Optional package name for relative import resolution
) -> bool:              # `True` when `path` contains runnable `{python}` blocks and is not `skip_exec`
    "Return `True` when `path` is eligible for literate module testing."
    p = Path(path)
    if not p.is_file() or p.suffix != ".py" or p.name in _SKIP_NAMES: return False
    if p.name.startswith("_") and p.name != "__init__.py": return False
    try: src = p.read_text(encoding="utf-8")
    except Exception: return False
    if str2bool(py_frontmatter(src).get("skip_exec", False)): return False
    if "{python" in src:
        try:
            if any(s.kind == "doc" for s in py_steps(src)): return True
        except SyntaxError: return False
    if not _has_native_sibling(p): return False
    return _has_native_py_tests(p, src, mod_nm, pkg)


def _has_native_py_tests(p: Path, src: str, mod_nm: str | None, pkg: str | None) -> bool:
    if not mod_nm: return False
    try:
        mod = importlib.import_module(mod_nm)
        body = ast.parse(src).body
    except Exception: return False
    ns = vars(mod)
    pkg_nm = pkg or (mod_nm if p.name == "__init__.py" else mod_nm.rpartition(".")[0])
    return any(_import_native_steps(n, ns, pkg_nm) for n in body if isinstance(n, ast.ImportFrom))


def find_test_mods(
    path: str | Path | None = None, # Project directory or single `.py` file (defaults to nearest `pyproject.toml`)
    file_re: str = None,            # Optional regex filter matched against repo-relative paths
) -> list[tuple[Path, str, str, Path]]: # `(py_path, mod_nm, pkg_nm, root)` tuples in sorted path order
    "Find eligible literate-test `.py` modules under a `fastship` project (or a single specified `.py` file)."
    target = Path(path).expanduser().resolve() if path else None
    if target and target.is_file():
        mod_nm, pkg, root = _infer_mod_ctx(target, None, None, None)
        return [(target, mod_nm, pkg, root)] if has_py_tests(target, mod_nm, pkg) else []
    root, data, _ = project_root(target)
    if is_nbdev(data): return []
    try: pkg_path = find_pkg_path(root, data).resolve()
    except FileNotFoundError: return []
    pat = re.compile(file_re) if file_re else None
    files = sorted(globtastic(pkg_path, file_glob="*.py", skip_folder_re=r"^__pycache__$").map(Path))
    res = []
    for f in files:
        if pat and not pat.search(f.relative_to(root).as_posix()): continue
        mod_nm, pkg = _mod_info(f, pkg_path)
        if has_py_tests(f, mod_nm, pkg): res.append((f, mod_nm, pkg, root))
    return res
