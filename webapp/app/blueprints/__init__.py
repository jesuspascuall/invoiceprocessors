"""Expose blueprints for easier test patching."""

# Importing modules registers them on this package so tests can patch using
# paths such as ``app.blueprints.stripe_api.supabase_client``.
from . import auth, health, home, mailbox, profile, stripe_api  # noqa: F401

__all__ = ["auth", "health", "home", "mailbox", "profile", "stripe_api"]
