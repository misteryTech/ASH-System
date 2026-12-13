"""POS keyboard shortcuts: which key runs which cashier action.

The Administrator assigns them in Store Settings; they are kept in
StoreSettings.pos_shortcuts as {action: key}, with "" meaning switched off.
Actions missing from the saved dict use their default key."""

# (action, label, default key) in the order they are shown.
ACTIONS = [
    ("search", "Search / scan a product", "F2"),
    ("customer", "Find a customer", "F3"),
    ("exact_cash", "Exact cash", "F4"),
    ("discount", "Discount", "F6"),
    ("pay_cash", "Payment: Cash", "F7"),
    ("pay_ewallet", "Payment: E-wallet (GCash / Maya)", "F8"),
    ("pay_card", "Payment: Card", "F10"),
    ("pay_credit", "Payment: Store credit", ""),
    ("complete_sale", "Complete sale", "F9"),
    ("view_cart", "View cart items", "Alt+1"),
    ("clear_cart", "Clear cart", "F1"),
]
ACTION_LABELS = {action: label for action, label, _ in ACTIONS}
DEFAULTS = {action: key for action, _, key in ACTIONS}

# F5 (reload), F11 (full screen) and F12 (developer tools) are left to the
# browser. Alt+1..Alt+9 give extra keys.
KEYS = [f"F{n}" for n in (1, 2, 3, 4, 6, 7, 8, 9, 10)] + [f"Alt+{n}" for n in range(1, 10)]


def resolve(saved):
    """{action: key or ""} for every action, from the saved dict + defaults."""
    saved = saved if isinstance(saved, dict) else {}
    result = {}
    for action, default in DEFAULTS.items():
        key = saved.get(action, default)
        result[action] = key if key in KEYS else ""
    return result


# How the POS help window groups the shortcuts.
GROUPS = [
    ("Find items", "bi-search", ["search", "customer"]),
    ("Payment", "bi-wallet2", ["pay_cash", "pay_ewallet", "pay_card", "pay_credit", "exact_cash", "discount"]),
    ("Finish", "bi-check2-circle", ["view_cart", "complete_sale", "clear_cart"]),
]


def as_groups(rows):
    """Group as_rows() output (already filtered) for the help window; empty
    groups are left out."""
    by_action = {row["action"]: row for row in rows}
    groups = []
    for title, icon, actions in GROUPS:
        items = [by_action[a] for a in actions if a in by_action]
        if items:
            groups.append({"title": title, "icon": icon, "rows": items})
    return groups


def as_rows(saved):
    """[{"action", "label", "key"}] for templates."""
    keys = resolve(saved)
    return [{"action": a, "label": label, "key": keys[a]} for a, label, _ in ACTIONS]
