"Pytest plugin (`pytest11`) that collects and runs literate `.py` modules containing ```` ```{python} ```` blocks."

from pathlib import Path
import importlib.util, subprocess, sys, pytest

from fastcore.project import project_root

from fastship.config import find_pkg_path, is_nbdev


def _execnb_available() -> bool: return importlib.util.find_spec("execnb") is not None


class LiterateModuleError(Exception):
    "Raised when a literate `.py` module test fails under pytest."


class LiterateModuleItem(pytest.Item):
    "Pytest item executing one literate `.py` module in an isolated worker process."
    def __init__(self, name, parent, mod_nm: str, pkg: str, root: Path, skip_flags: tuple):
        super().__init__(name, parent)
        self.mod_nm, self.pkg, self.root, self.skip_flags = mod_nm, pkg, root, skip_flags

    def runtest(self):
        cmd = [sys.executable, "-m", "fastship._pytest_plugin", str(self.path), self.mod_nm, self.pkg, str(self.root), *self.skip_flags]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0: raise LiterateModuleError((res.stderr or res.stdout).rstrip())

    def repr_failure(self, excinfo, style=None):
        if isinstance(excinfo.value, LiterateModuleError): return str(excinfo.value)
        return super().repr_failure(excinfo, style=style)

    def reportinfo(self): return self.path, 0, f"literate: {self.mod_nm}"


class LiterateModuleFile(pytest.File):
    "Pytest collector wrapping a single `.py` file with ```` ```{python} ```` blocks."
    def __init__(self, *args, mod_nm: str, pkg: str, root: Path, skip_flags: tuple, **kwargs):
        super().__init__(*args, **kwargs)
        self.mod_nm, self.pkg, self.root, self.skip_flags = mod_nm, pkg, root, skip_flags

    def collect(self):
        yield LiterateModuleItem.from_parent(self, name=self.mod_nm, mod_nm=self.mod_nm, pkg=self.pkg,
            root=self.root, skip_flags=self.skip_flags)


def pytest_configure(config):
    "Append the project package dir when bare `pytest` uses `testpaths` that exclude literate modules."
    if not _execnb_available(): return
    args_src = getattr(type(config), "ArgsSource", None)
    if not args_src or getattr(config, "args_source", None) != args_src.TESTPATHS: return
    try:
        root, data, _ = project_root(config.rootpath)
        if is_nbdev(data): return
        pkg_path = find_pkg_path(root, data).resolve()
    except Exception: return
    from fastship.test import find_test_mods
    if not find_test_mods(root): return
    existing = [Path(a).resolve() for a in config.args if Path(a).exists()]
    if any(pkg_path == p or pkg_path.is_relative_to(p) for p in existing): return
    config.args.append(str(pkg_path))


def pytest_collect_file(file_path: Path, parent):
    "Collect non-test package `.py` files containing runnable ```` ```{python} ```` blocks."
    if file_path.suffix != ".py" or not _execnb_available(): return None
    nm = file_path.name
    if nm.startswith("test_") or nm.endswith("_test.py") or nm == "conftest.py": return None
    if "tests" in file_path.relative_to(parent.config.rootpath).parts: return None
    try:
        root, data, _ = project_root(file_path.parent)
        if is_nbdev(data): return None
        pkg_path = find_pkg_path(root, data).resolve()
        if not file_path.resolve().is_relative_to(pkg_path): return None
    except Exception: return None
    from fastship.test import _mod_info, _tst_flags, has_py_tests
    mod_nm, pkg = _mod_info(file_path.resolve(), pkg_path)
    if not has_py_tests(file_path, mod_nm, pkg): return None
    return LiterateModuleFile.from_parent(parent, path=file_path, mod_nm=mod_nm, pkg=pkg, root=root,
        skip_flags=_tst_flags(data))


if __name__ == "__main__":
    from fastship.test import run_py_mod
    fn, mod_nm, pkg, root, *skip = sys.argv[1:]
    ok, _, err = run_py_mod(fn, mod_nm=mod_nm, pkg=pkg, root=Path(root), skip_flags=tuple(skip))
    if not ok:
        sys.stderr.write(err)
        sys.exit(1)
