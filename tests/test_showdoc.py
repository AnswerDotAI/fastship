import pytest
from fastship.showdoc import show_doc


def test_show_doc_skips_plum_dispatch():
    dispatch = pytest.importorskip('plum').dispatch
    @dispatch
    def _f(a:list): return a
    @dispatch
    def _f(a:str): return a
    assert show_doc(_f) is None
