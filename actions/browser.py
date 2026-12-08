"""Browser URL opening actions (Stage 4)."""

from __future__ import annotations

from typing import Callable
import webbrowser

from actions.apps import ActionError

SITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
}


def resolve_url(target: str) -> str:
    """Resolve a known site shortcut or validate an http/https URL."""
    cleaned = target.strip()
    key = cleaned.lower()
    if key in SITE_SHORTCUTS:
        return SITE_SHORTCUTS[key]

    if key.startswith(("http://", "https://")):
        return cleaned

    if "://" in key or key.startswith(("javascript:", "data:", "file:")):
        raise ActionError(f"Unsupported URL scheme in '{target}'. Only http/https are allowed.")

    if "." in cleaned and " " not in cleaned:
        return f"https://{cleaned}"

    raise ActionError(f"Unknown website or invalid URL: '{target}'.")


def open_url(
    target: str,
    open_fn: Callable[[str], bool] = webbrowser.open,
) -> str:
    """Open a validated URL in the default browser (never fills forms or types)."""
    url = resolve_url(target)
    opened = open_fn(url)
    if not opened:
        raise ActionError(f"Browser could not open {url}.")
    return f"Opening {url}."
