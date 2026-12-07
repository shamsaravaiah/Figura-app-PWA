"""A column the database computes on UPDATE must be read back in the same statement.

Otherwise it is left expired after a flush and the next read needs lazy IO, which
raises MissingGreenlet under asyncio (issue #1). No database needed.
"""
import importlib
import pkgutil

import app.modules
from app.core.db import Base


def _import_all_models() -> None:
    for mod in pkgutil.walk_packages(app.modules.__path__, "app.modules."):
        if mod.name.endswith(".models"):
            importlib.import_module(mod.name)


def test_every_model_with_a_server_onupdate_column_reads_it_back():
    _import_all_models()
    offenders = [
        m.class_.__name__
        for m in Base.registry.mappers
        if any((c.onupdate is not None and c.onupdate.is_clause_element)  # e.g. func.now()
               or c.server_onupdate is not None
               for c in m.columns)
        and m.eager_defaults is not True
    ]
    assert offenders == []
