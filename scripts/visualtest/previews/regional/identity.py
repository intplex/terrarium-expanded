"""Production checkout identity shared by planning and batch publication."""

from __future__ import annotations

from visualtest.previews.source_identity import code_identity as _code_identity


def code_identity(project, output):
    return _code_identity(project, output, production_only=True)
