"""The coin history's reasons in plain words (v0.10.0): one place, on the server, so a row written
years ago is named correctly and a filter offers only what can still appear.

A ledger row's `reason` says why coins moved. Since v0.9.0 only scanning, tagging and the market
move coins; every other reward is sealed packs and is recorded with amount 0 (not listed). The
rows from before keep their reasons, and those are named here too.
"""

from .config import EconomyConfig

LABELS: dict[str, str] = {
    # reasons that can still move coins
    "starting_grant": "Welcome coins",
    "ingest": "New photo or video",
    "tag": "Tagging",
    "tag_refund": "Tag removed (coins taken back)",
    "tag_removed": "Tagging (the tag was removed later)",
    "pack": "Pack bought",
    "sell": "Card sold on the market",
    "offer": "Card sold to a collector",
    "market_buy": "Card bought on the market",
    "upgrade_attempt": "Upgrade attempt",
    "dev_test": "Test coins",
    # reasons that paid coins in an earlier version and pay packs (or nothing) now
    "review": "Review of a rarer copy (paid coins before v0.10.0)",
    "milestone": "Collection milestone (paid coins before v0.9.0)",
    "category": "Category reward (paid coins before v0.9.0)",
    "streak": "Daily check-in (paid coins before v0.9.0)",
    "duplicate": "Duplicate from a pack (paid coins before v0.4.0)",
    "onboarding": "Getting-started step (paid coins before v0.9.0)",
    "tour": "Tour (paid coins before v0.9.0)",
    "goal": "Weekly goal (paid coins before v0.9.0)",
    "daily_goal": "Daily goal (paid coins before v0.9.0)",
    "mastery": "Collector level (paid coins before v0.9.0)",
    "set": "Set reward (paid coins before v0.9.0)",
}

# Reasons the code can still write with an amount other than 0.
ALWAYS_ACTIVE = frozenset({"starting_grant", "ingest", "tag", "tag_refund", "tag_removed", "pack", "sell", "offer",
                           "market_buy", "dev_test"})


def label(reason: str) -> str:
    """The plain-language name of a ledger reason (an unknown one is shown as written, spaced)."""
    if reason in LABELS:
        return LABELS[reason]
    text = reason.replace("_", " ").replace("-", " ").strip()
    return text[:1].upper() + text[1:] if text else "Other"


def active_reasons(cfg: EconomyConfig) -> set[str]:
    """The reasons that can still appear as a coin change under this config."""
    out = set(ALWAYS_ACTIVE)
    if cfg.upgrades.enabled:
        out.add("upgrade_attempt")
    if cfg.tagging.upgrade_review > 0:
        out.add("review")
    return out
