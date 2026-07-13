"""Public package surface for articlex."""

from articlex.models import Article, Attempt, ResolveResult
from articlex.service import resolve_url

__all__ = ["Article", "Attempt", "ResolveResult", "resolve_url"]
__version__ = "0.1.0"
