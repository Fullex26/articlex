from __future__ import annotations

import builtins
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from articlex.auth import initialize_browser_profile
from articlex.errors import RetrievalError


def test_auth_rejects_unknown_publishers(tmp_path: Path) -> None:
    with pytest.raises(RetrievalError, match="unsupported"):
        initialize_browser_profile("unknown", profile_dir=tmp_path)


def test_auth_explains_missing_browser_extra(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    original_import = builtins.__import__

    def import_without_playwright(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> ModuleType:
        if name == "playwright.sync_api":
            raise ImportError("not installed")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", import_without_playwright)
    with pytest.raises(RetrievalError, match=r"articlex\[browser\]"):
        initialize_browser_profile("ft", profile_dir=tmp_path)
