import fastship.test as ft

_DEMO_SRC = """'''Module doc.

```{python}
assert add(2, 3) == 5
assert Box(7).double() == 14
```
'''
from __future__ import annotations
from dataclasses import dataclass

'''#| hide
```{python}
OFFSET = 10
```
'''

def add(a: int, b: int) -> int:
    '''Add two ints.

    ```{python}
    assert add(1, OFFSET) == 11
    ```

    ```{python}
    #| eval: false
    raise RuntimeError("must not run")
    ```

    ```{python}
    #| slow
    raise RuntimeError("slow must not run by default")
    ```
    '''
    return a + b

@dataclass
class Box:
    '''Simple box.

    ```{python}
    assert Box(3).x == 3
    ```
    '''
    x: int

    def double(self) -> int:
        '''Double x.

        ```{python}
        assert Box(4).double() == 8
        ```
        '''
        return self.x * 2

'''## Async check
```{python}
async def _ping(): return 42
assert await _ping() == 42
```
'''
"""


def test_py_steps_order_and_directives():
    steps = ft.py_steps(_DEMO_SRC)
    doc_steps = [s for s in steps if s.kind == "doc"]
    assert [s.label for s in doc_steps] == [
        "L11 section", "add docstring", "add docstring", "add docstring",
        "Box docstring", "Box.double docstring", "L55 section", "module docstring"]
    assert ft.should_run_step(doc_steps[1], True, ("slow",), ())
    assert not ft.should_run_step(doc_steps[2], True, ("slow",), ())
    assert not ft.should_run_step(doc_steps[3], True, ("slow",), ())
    assert ft.should_run_step(doc_steps[3], True, ("slow",), ("slow",))


def test_run_py_mod_pass_fail_and_skip(tmp_path):
    demo = tmp_path/"demo.py"
    demo.write_text(_DEMO_SRC)
    ok, _, err = ft.run_py_mod(demo, mod_nm="demo", pkg="", root=tmp_path, skip_flags=("slow",))
    assert ok and not err

    bad = tmp_path/"bad.py"
    bad.write_text('def f():\n    """Bad.\n\n    ```{python}\n    assert 1 == 2\n    ```\n    """\n    return 1\n')
    ok2, _, err2 = ft.run_py_mod(bad, mod_nm="bad", pkg="", root=tmp_path)
    assert not ok2 and "bad.py:5 (f docstring)" in err2 and "AssertionError" in err2

    skip = tmp_path/"skip.py"
    skip.write_text('"""Skipped."""\n# - skip_exec: true\n\n"""\n```{python}\nraise RuntimeError("nope")\n```\n"""\n')
    assert not ft.has_py_tests(skip)
    ok3, _, err3 = ft.run_py_mod(skip, mod_nm="skip", pkg="", root=tmp_path)
    assert ok3 and not err3
