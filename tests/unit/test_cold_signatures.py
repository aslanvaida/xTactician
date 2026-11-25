"""Invariant 2: every public cold-store query takes a required keyword-only ``as_of``."""

import inspect

from xtactician.stores import cold
from xtactician.stores.cold import AsOf, ColdStore

NON_QUERY_HELPERS = {"sqlalchemy_url", "make_engine"}


def _public_methods() -> list[str]:
    return [
        n for n, f in inspect.getmembers(ColdStore, inspect.isfunction) if not n.startswith("_")
    ]


def test_every_public_query_method_requires_as_of() -> None:
    names = _public_methods()
    assert len(names) >= 9, names
    for name in names:
        sig = inspect.signature(getattr(ColdStore, name))
        p = sig.parameters.get("as_of")
        assert p is not None, f"ColdStore.{name} has no as_of parameter"
        assert p.default is inspect.Parameter.empty, f"ColdStore.{name}: as_of has a default"
        assert p.kind is inspect.Parameter.KEYWORD_ONLY, (
            f"ColdStore.{name}: as_of must be keyword-only"
        )
        assert p.annotation in (AsOf, "AsOf"), f"ColdStore.{name}: as_of must be typed AsOf"


def test_no_other_public_module_functions_bypass_as_of() -> None:
    funcs = {
        n
        for n, f in inspect.getmembers(cold, inspect.isfunction)
        if f.__module__ == cold.__name__ and not n.startswith("_")
    }
    assert funcs == NON_QUERY_HELPERS, funcs - NON_QUERY_HELPERS


def test_cutoff_rejects_non_asof() -> None:
    import pytest

    with pytest.raises(TypeError):
        ColdStore._cutoff("2016-01-01")  # type: ignore[arg-type]  # pyright: ignore[reportPrivateUsage, reportArgumentType]
