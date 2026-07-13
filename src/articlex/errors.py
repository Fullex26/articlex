"""Domain-specific errors."""


class ArticlexError(Exception):
    """Base exception for expected articlex failures."""


class InvalidURLError(ArticlexError):
    """Raised when a URL is malformed or unsafe to request."""


class RetrievalError(ArticlexError):
    """Raised when a provider cannot retrieve a representation."""


class BodyTooLargeError(RetrievalError):
    """Raised when a response exceeds the configured byte limit."""
