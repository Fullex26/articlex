"""Small local JSON cache for complete article results."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from platformdirs import user_cache_path

from articlex.models import ResolveResult


def articlex_home() -> Path:
    configured = os.environ.get("ARTICLEX_HOME")
    if configured:
        return Path(configured).expanduser()
    return user_cache_path("articlex")


class ResultCache:
    def __init__(self, root: Path | None = None, *, max_age_days: int = 7) -> None:
        self.root = root or articlex_home() / "cache"
        self.max_age_seconds = max_age_days * 86_400

    def _path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.root / f"{digest}.json"

    def load(self, url: str) -> ResolveResult | None:
        path = self._path(url)
        try:
            if time.time() - path.stat().st_mtime > self.max_age_seconds:
                return None
            payload = json.loads(path.read_text(encoding="utf-8"))
            result = ResolveResult.from_dict(payload)
        except (OSError, ValueError, TypeError, KeyError):
            return None
        if not result.ok or result.article is None:
            return None
        result.cached = True
        return result

    def store(self, result: ResolveResult) -> None:
        if not result.ok or result.article is None:
            return
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self._path(result.input_url)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        temporary.replace(path)
