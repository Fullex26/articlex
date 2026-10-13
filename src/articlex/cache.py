"""Small local JSON cache for complete article results."""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from platformdirs import user_cache_path

from articlex.extract import is_obfuscated_article_body
from articlex.models import ResolveResult

_CACHE_VERSION = 3


@dataclass(frozen=True, slots=True)
class CachePolicy:
    min_words: int
    third_party: bool
    providers: tuple[str, ...]
    access_modes: tuple[str, ...] = ()


def articlex_home() -> Path:
    configured = os.environ.get("ARTICLEX_HOME")
    if configured:
        return Path(configured).expanduser()
    return user_cache_path("articlex")


class ResultCache:
    def __init__(self, root: Path | None = None, *, max_age_days: int = 7) -> None:
        self.root = root or articlex_home() / "cache"
        self.max_age_seconds = max_age_days * 86_400

    def _path(self, url: str, policy: CachePolicy) -> Path:
        key = json.dumps(
            {
                "version": _CACHE_VERSION,
                "url": url,
                "policy": asdict(policy),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.root / f"{digest}.json"

    def load(self, url: str, policy: CachePolicy) -> ResolveResult | None:
        path = self._path(url, policy)
        try:
            if time.time() - path.stat().st_mtime > self.max_age_seconds:
                return None
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("cache_version") != _CACHE_VERSION:
                return None
            result = ResolveResult.from_dict(payload["result"])
        except (OSError, ValueError, TypeError, KeyError):
            return None
        if (
            not result.ok
            or result.article is None
            or result.article.completeness != "full"
            or result.article.word_count < policy.min_words
            or is_obfuscated_article_body(result.article.markdown)
        ):
            return None
        result.cached = True
        return result

    def store(self, result: ResolveResult, policy: CachePolicy) -> None:
        if (
            not result.ok
            or result.article is None
            or result.article.completeness != "full"
            or result.article.word_count < policy.min_words
            or is_obfuscated_article_body(result.article.markdown)
        ):
            return
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        path = self._path(result.input_url, policy)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "cache_version": _CACHE_VERSION,
                    "policy": asdict(policy),
                    "result": result.to_dict(),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        temporary.replace(path)
