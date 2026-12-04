r"""Display symbol documentation in notebooks and generated docs.

`show_doc` renders functions, classes, `@patch` methods, and properties with their signature, `docments`, docstring, and source link via `DocRenderer`.
"""
# - order: 6
# - title: showdoc

from .pydocs import DocRenderer, _skip_sym

__all__ = ['show_doc']


def show_doc(
    sym, # Symbol to document
    name:str|None=None, # Optionally override displayed name of `sym`
    title_level:int=3, # Heading level to use for symbol name
    lookup=None, # Optional `DocLookup` instance to reuse for source links
):
    """Show signature and docstring for `sym`, returning `None` for skipped symbols such as `plum.dispatch` functions.

    Works on functions, classes, `@patch` methods, and properties. Passing a falsy `sym` documents `show_doc` itself.

    ```{python}
    from fastcore.basics import patch

    class Foo:
        def __init__(self, d:str, e:int): "Create a `Foo`."
        @property
        def some_prop(self): "Return a property value."

    @patch
    def a_method(
        self:Foo,
        a:list, # param a
        b:dict, c):
        "Run a patched method."

    res = show_doc(Foo.a_method)
    assert 'a:list' in str(res) and 'param a' in str(res)
    assert 'some_prop' in str(show_doc(Foo.some_prop))
    ```
    """
    if _skip_sym(sym): return None
    return DocRenderer(sym or show_doc, name=name, title_level=title_level, lookup=lookup)


"""## Numpy docstrings

When a symbol uses a [Numpy docstring](https://numpydoc.readthedocs.io/en/latest/format.html) instead of `docments`, `show_doc` renders its parameter and return descriptions inline in the signature. Numpy docstring formatting is strict. Malformed sections will not parse into the signature, so prefer `docments` when you control the source.

```{python}
def f(x=1):
    '''Example with a Numpy docstring.

    Parameters
    ----------
    x : int
        The parameter x.
    '''

md = str(show_doc(f))
assert 'x:int=1' in md and 'The parameter x.' in md
```
"""
