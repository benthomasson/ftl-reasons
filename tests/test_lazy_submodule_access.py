"""Attribute access to submodules must work after a plain package import."""

import importlib

import pytest


def test_reasons_attribute_access_loads_submodule():
    import reasons

    api = reasons.api
    assert api is importlib.import_module("reasons.api")
    assert callable(api.init_db)


def test_reasons_lib_attribute_access_loads_compat_shim():
    import reasons_lib

    api = reasons_lib.api
    assert callable(api.init_db)
    assert reasons_lib.network is not None


def test_unknown_attribute_still_raises_attribute_error():
    import reasons
    import reasons_lib

    with pytest.raises(AttributeError, match="no attribute 'definitely_missing'"):
        reasons.definitely_missing
    with pytest.raises(AttributeError, match="no attribute 'definitely_missing'"):
        reasons_lib.definitely_missing
