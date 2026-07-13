"""One-time, user-controlled authenticated browser profile setup."""

from __future__ import annotations

from pathlib import Path

from articlex.cache import articlex_home
from articlex.errors import RetrievalError

_LOGIN_URLS = {
    "ft": "https://accounts.ft.com/login",
}


def initialize_browser_profile(site: str, *, profile_dir: Path | None = None) -> Path:
    login_url = _LOGIN_URLS.get(site)
    if login_url is None:
        raise RetrievalError(f"unsupported authentication site: {site}")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RetrievalError("browser support is not installed; install articlex[browser]") from exc

    profile = profile_dir or articlex_home() / "browser-profiles" / site
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    print(
        "A local Chrome window will open. Sign in using your own subscription, "
        "then return here and press Enter. Credentials are entered only in the publisher page."
    )
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile),
            channel="chrome",
            headless=False,
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(login_url, wait_until="domcontentloaded")
        input("Press Enter after sign-in is complete: ")
        context.close()
    return profile
