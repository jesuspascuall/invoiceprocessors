from typing import Any, Dict, List, Optional
from .normalization import (
    is_number as _is_number,
    normalize_percentage as _normalize_percentage_rates,
)

def _almost_equal(a: float, b: float, abs_tol: float = 0.02, rel_tol: float = 1e-6) -> bool:
    try:
        if a is None or b is None:
            return False
        a1 = float(a)
        b1 = float(b)
        if abs(a1 - b1) <= abs_tol:
            return True
        # Fallback relative tolerance for larger numbers
        denom = max(1.0, abs(a1), abs(b1))
        return abs(a1 - b1) / denom <= rel_tol
    except Exception:
        return False

# Extend equality rule to treat 0 = 0 as invalid when evaluating filters.
def _rule_equal(lhs: Any, rhs: Any) -> bool:
    """Equality helper honoring tolerance and treating 0 == 0 as False."""
    if lhs is None or rhs is None:
        return False
    try:
        left = float(lhs)
        right = float(rhs)
    except Exception:
        return False
    if left == 0.0 and right == 0.0:
        return False
    return _almost_equal(left, right)

# Validation filters ensure fields were extracted correctly or flagged for manual review.
def compute_validation(header: Dict[str, Any], items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute verification status for invoice fields.

    Rules:
    - Per item: quantity * net_price * (1 - discount_rate) == net_total (discount_rate defaults to 0)
    - Per item: (quantity * net_price * (1 - discount_rate)) * (1 + vat_rate) == gross_total
    - Per item: net_total * (1 + vat_rate) == gross_total
    - Header: sum(net_total_i) == net_worth
    - Header: sum(gross_total_i) == gross_worth
    - Header: sum(quantity_i * net_price_i * discount_rate_i) == header_discount
    - Header: sum(net_total_i * vat_rate_i) == total_vat
    - Header: net_worth + total_vat == gross_worth
    - Header: processor_identity_id must be present (not null) for multi-identity processors

    Returns a structure with status per header field and per-item fields.
    A field status is 'ok' if it participates in any rule that passes,
    'fail' if it participates in at least one rule but none pass, else None.
    When both sides of a rule evaluate to 0, the rule is considered failing for
    all participating fields even if the equality holds numerically.
    """
    header = dict(header or {})
    items = [dict(it or {}) for it in (items or [])]

    # Initialize per-field status accumulators
    header_status: Dict[str, Dict[str, bool]] = {}
    item_status_list: List[Dict[str, Dict[str, bool]]] = []

    def mark(acc: Dict[str, Dict[str, bool]], key: str, ok: bool) -> None:
        st = acc.setdefault(key, {"ok": False, "fail": False})
        if ok:
            st["ok"] = True
        else:
            st["fail"] = True
        # Status states: not evaluated (ok=False, fail=False), valid (ok=True, fail=False),
        # invalid (ok=False, fail=True), mixed/contradictory (ok=True, fail=True when rules disagree).

    # Per-item rules
    for it in items:
        acc: Dict[str, Dict[str, bool]] = {}
        q = it.get("quantity")
        p = it.get("net_price")
        nt = it.get("net_total")
        vr = it.get("vat_rate")
        gt = it.get("gross_total")
        dr = it.get("discount_rate")
        rate = _normalize_percentage_rates(dr)
        if rate is None:
            rate = 0.0

        # Rule 1: quantity * net_price * (1 - discount_rate) == net_total
        if _is_number(q) and _is_number(p) and _is_number(nt):
            try:
                lhs = float(q) * float(p) * (1.0 - rate)
                ok1 = _rule_equal(lhs, float(nt))
            except Exception:
                ok1 = False
            for k in ("quantity", "net_price", "discount_rate", "net_total"):
                mark(acc, k, ok1)

        vat_fraction = _normalize_percentage_rates(vr)

        # Rule 2: quantity * net_price * (1 - discount_rate) * (1 + vat_rate) == gross_total
        if _is_number(q) and _is_number(p) and vat_fraction is not None and _is_number(gt):
            try:
                base = float(q) * float(p) * (1.0 - rate)
                lhs = base * (1.0 + vat_fraction)
                ok2 = _rule_equal(lhs, float(gt))
            except Exception:
                ok2 = False
            for k in ("quantity", "net_price", "discount_rate", "vat_rate", "gross_total"):
                mark(acc, k, ok2)

        # Rule 3: net_total * (1 + vat_rate) == gross_total
        if _is_number(nt) and vat_fraction is not None and _is_number(gt):
            try:
                lhs = float(nt) * (1.0 + vat_fraction)
                ok3 = _rule_equal(lhs, float(gt))
            except Exception:
                ok3 = False
            for k in ("net_total", "vat_rate", "gross_total"):
                mark(acc, k, ok3)

        item_status_list.append(acc)

    # Header rules require item aggregates
    net_totals = [float(it.get("net_total")) for it in items if _is_number(it.get("net_total"))]
    gross_totals = [float(it.get("gross_total")) for it in items if _is_number(it.get("gross_total"))]
    vat_contribs = []
    for it in items:
        vat_fraction = _normalize_percentage_rates(it.get("vat_rate"))
        if vat_fraction is not None and _is_number(it.get("net_total")):
            vat_contribs.append(float(it.get("net_total")) * vat_fraction)

    sum_net = sum(net_totals) if net_totals else None
    sum_gross = sum(gross_totals) if gross_totals else None
    sum_vat = sum(vat_contribs) if vat_contribs else None
    net_worth = header.get("net_worth")
    total_vat = header.get("total_vat")
    gross_worth = header.get("gross_worth")
    header_discount_keys: list[str] = []
    if "header_discount" in header:
        header_discount_keys.append("header_discount")
    if "discount" in header:
        header_discount_keys.append("discount")
    if not header_discount_keys:
        header_discount_keys.append("header_discount")
    header_discount = header.get("header_discount")
    if header_discount is None:
        header_discount = header.get("discount")

    # Rule 4: sum(net_total_i) == net_worth
    if sum_net is not None and _is_number(net_worth):
        ok3 = _rule_equal(sum_net, float(net_worth))
        # Affect header net_worth and all item net_total fields
        mark(header_status, "net_worth", ok3)
        for acc in item_status_list:
            mark(acc, "net_total", ok3)

    # Rule 5: sum(gross_total_i) == gross_worth
    if sum_gross is not None and _is_number(gross_worth):
        ok4_new = _rule_equal(sum_gross, float(gross_worth))
        mark(header_status, "gross_worth", ok4_new)
        for acc in item_status_list:
            mark(acc, "gross_total", ok4_new)

    # Rule 6: sum(discount_amount_i) == header_discount
    item_discounts: List[float] = []
    for it in items:
        q = it.get("quantity")
        p = it.get("net_price")
        dr = _normalize_percentage_rates(it.get("discount_rate"))
        if dr is None:
            dr = 0.0
        if _is_number(q) and _is_number(p):
            try:
                item_discounts.append(float(q) * float(p) * dr)
            except Exception:
                continue
    sum_item_discounts = sum(item_discounts) if item_discounts else None
    if sum_item_discounts is not None and _is_number(header_discount):
        ok4 = _rule_equal(sum_item_discounts, float(header_discount))
        for key_name in header_discount_keys:
            mark(header_status, key_name, ok4)
        for acc in item_status_list:
            mark(acc, "discount_rate", ok4)

    # Rule 7: sum(net_total_i * vat_rate_i) == total_vat
    if sum_vat is not None and _is_number(total_vat):
        ok5 = _rule_equal(sum_vat, float(total_vat))
        mark(header_status, "total_vat", ok5)
        # Also mark each item net_total and vat_rate as they contribute
        for acc in item_status_list:
            mark(acc, "net_total", ok5)
            mark(acc, "vat_rate", ok5)

    # Rule 8: net_worth + total_vat == gross_worth
    if _is_number(net_worth) and _is_number(total_vat) and _is_number(gross_worth):
        ok6 = _rule_equal(float(net_worth) + float(total_vat), float(gross_worth))
        for k in ("net_worth", "total_vat", "gross_worth"):
            mark(header_status, k, ok6)

    # Rule 9: processor_identity_id must be present (not null)
    # For processors with multiple identities, this field should be populated
    # If no identity match was found above threshold, it will be null and should fail
    processor_identity_id = header.get("processor_identity_id")
    if processor_identity_id is not None:
        # Field has a value - mark as ok
        mark(header_status, "processor_identity_id", True)
    else:
        # Field is null - mark as fail
        mark(header_status, "processor_identity_id", False)

    # Collapse accumulators to final statuses with precedence: ok > fail > None
    def collapse(acc: Dict[str, Dict[str, bool]]) -> Dict[str, str | None]:
        out: Dict[str, str | None] = {}
        for k, st in acc.items():
            if st.get("ok"):
                out[k] = "ok"
            elif st.get("fail"):
                out[k] = "fail"
            else:
                out[k] = None
        return out

    header_collapsed = collapse(header_status)
    items_collapsed = [collapse(acc) for acc in item_status_list]

    return {
        "header": header_collapsed,
        "items": items_collapsed,
    }
