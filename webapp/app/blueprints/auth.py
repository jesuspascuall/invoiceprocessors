from __future__ import annotations

from flask import Blueprint, render_template, session


bp = Blueprint("auth", __name__)


@bp.get("/login")
def login():
    # Client-side Supabase handles auth; no server-side protection needed here
    return render_template("login.html", title="Sign in", require_auth=False)


@bp.get("/auth/callback")
def auth_callback():
    # OAuth return page (e.g., Google). Supabase JS reads the hash and stores the session.
    return render_template("auth_callback.html", title="Connecting…", require_auth=False)


@bp.get("/logout")
def logout():
    # Intermediate page where the client calls supabase.auth.signOut.
    session.clear()
    return render_template("logout.html", title="Signing out…", require_auth=False)
