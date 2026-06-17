from __future__ import annotations

from typing import Dict, List, Optional

from flask import g, has_request_context

from . import processor_info
from .i18n import translate


def _current_language() -> Optional[str]:
    """Return the current language code if available."""
    try:
        return getattr(g, "current_language", None)
    except RuntimeError:
        return None


def _translate(key: str, default: str, **params: str) -> str:
    """Translate a mailbox string with English as the fallback."""
    return translate(_current_language(), key, default=default, **params)


def _current_owner(owner_id: Optional[str] = None) -> Optional[str]:
    owner = (owner_id or "").strip()
    if owner:
        return owner
    if has_request_context():
        ctx = getattr(g, "supabase_owner_id", None)
        if ctx:
            ctx_owner = (ctx or "").strip()
            if ctx_owner:
                return ctx_owner
    return None


def list_mailboxes(owner_id: Optional[str] = None) -> List[Dict[str, str]]:
    owner = _current_owner(owner_id)
    rows = processor_info.list_for_owner(owner, archivo=False)
    mailboxes: List[Dict[str, str]] = []
    fallback_name = _translate("mailbox.default_processor_name", "Processor")
    for row in rows:
        pid = (row.get("processor_id") or "").strip()
        if not pid:
            continue
        mailboxes.append({
            "id": pid,
            "name": (row.get("title") or "").strip() or fallback_name,
            "desc": (row.get("description") or "").strip(),
            "company_name": (row.get("company_name") or "").strip(),
            "company_tax_id": (row.get("company_tax_id") or "").strip(),
        })
    return mailboxes


def get_mailbox(mailbox_id: str, *, owner_id: Optional[str] = None) -> Dict[str, str]:
    pid = (mailbox_id or "").strip()
    default_name = _translate("mailbox.default_processor_name", "Processor")
    fallback_title = (
        _translate("mailbox.fallback_title", f"Mailbox: {pid}", id=pid)
        if pid else default_name
    )
    base: Dict[str, str] = {"id": pid, "name": fallback_title, "desc": ""}
    owner = _current_owner(owner_id)
    base["owner_id"] = owner
    try:
        info = processor_info.get_one(pid, owner_id=owner)
    except Exception:
        info = None
    if info:
        base["name"] = (info.get("title") or "").strip() or default_name
        base["desc"] = (info.get("description") or "").strip()
        base["company_name"] = (info.get("company_name") or "").strip()
        base["company_tax_id"] = (info.get("company_tax_id") or "").strip()
    else:
        base.setdefault("company_name", "")
        base.setdefault("company_tax_id", "")
    return base
