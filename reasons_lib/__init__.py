"""Backwards-compatibility shim — use ``import reasons`` instead."""
from reasons import *  # noqa: F401,F403


def __getattr__(name: str):
    """Lazily expose compatibility submodule shims (e.g. ``reasons_lib.api``)."""
    if not name.startswith("_"):
        import importlib
        import importlib.util

        try:
            spec = importlib.util.find_spec(f"{__name__}.{name}")
        except (ImportError, ValueError):
            spec = None
        if spec is not None:
            return importlib.import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
