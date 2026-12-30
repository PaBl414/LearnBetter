"""Optional modules shared by the API and navigation."""

OPTIONAL = ("documents", "assistant", "studio", "rooms", "offline")
ACCOUNT_READY = frozenset(OPTIONAL)


def feature_capabilities(private):
    reason = "unavailable_for_accounts" if private else None
    return {"version": 1, "features": {
        "exercise_takeover": {"available": private, "reason": None},
        "card_workshop": {"available": private, "reason": None if private else "private_account_required"},
        "contrast_practice": {"available": private, "reason": None if private else "private_account_required"},
        "image_recall": {"available": private, "reason": None if private else "private_account_required"},
        "study_capacity": {"available": private, "reason": None if private else "private_account_required"},
        **{
            name: {"available": not private or name in ACCOUNT_READY,
                   "reason": None if name in ACCOUNT_READY else reason} for name in OPTIONAL
        },
    }}
