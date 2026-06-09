from __future__ import annotations

import re

# Display order for category breakdown (unknown labels sort last).
CATEGORY_ORDER: tuple[str, ...] = (
    "Tennis",
    "Soccer",
    "Basketball",
    "Baseball",
    "Football",
    "Hockey",
    "MMA",
    "Sports",
    "CS2",
    "LoL",
    "Dota 2",
    "Valorant",
    "Esports",
    "Crypto",
    "Up/Down",
    "Politics",
    "Weather",
    "Economics",
    "Entertainment",
    "Science",
    "Games",
    "General",
)


def _contains(text: str, *needles: str) -> bool:
    return any(n in text for n in needles)


_CRYPTO_UPDOWN_5M_SLUG = re.compile(r"updown-5m", re.I)


def is_crypto_updown_5m_market(*, slug: str | None = None, title: str | None = None) -> bool:
    """Polymarket recurring crypto up/down 5-minute windows (excluded from consensus)."""
    if _CRYPTO_UPDOWN_5M_SLUG.search(slug or ""):
        return True
    return False


def _label_from_category_token(token: str) -> str | None:
    t = token.strip().lower()
    if not t or t in ("unknown", "hide from new", "recurring"):
        return None
    if t in ("up or down", "up/down", "up-down"):
        return "Up/Down"
    if "crypto" in t:
        return "Crypto"
    if t in ("esports", "e-sports"):
        return "Esports"
    if "counter strike" in t or t == "cs2":
        return "CS2"
    if "league of legends" in t or t == "lol":
        return "LoL"
    if "dota" in t:
        return "Dota 2"
    if "valorant" in t:
        return "Valorant"
    if t == "tennis":
        return "Tennis"
    if t == "soccer" or t == "football":
        return "Soccer"
    if "basketball" in t:
        return "Basketball"
    if "baseball" in t:
        return "Baseball"
    if t == "hockey":
        return "Hockey"
    if t in ("mma", "ufc", "boxing"):
        return "MMA"
    if t == "sports":
        return "Sports"
    if "politic" in t or "election" in t:
        return "Politics"
    if "weather" in t or "rain" in t or "temperature" in t:
        return "Weather"
    if t in ("games", "game"):
        return "Games"
    if t in ("finance", "economics", "economy", "fed", "macro"):
        return "Economics"
    if t in ("entertainment", "culture", "music", "movies"):
        return "Entertainment"
    if t in ("science", "tech", "ai"):
        return "Science"
    return token.strip().title() if len(t) > 2 else None


def classify_market(
    *,
    market_category: str | None = None,
    title: str | None = None,
    slug: str | None = None,
    wallet_category: str | None = None,
) -> str:
    """
    Classify a consensus signal by market (not wallet focus).
    Avoids a catch-all 'Other' bucket — falls back to 'General'.
    """
    title_l = (title or "").lower()
    slug_l = (slug or "").lower()
    blob = " ".join(
        x
        for x in (market_category or "", title or "", slug or "", wallet_category or "")
        if x
    ).lower()

    # Title/slug-specific (most precise for Polymarket sports/esports titles).
    if _contains(blob, "counter-strike", "counter strike", "cs2", "csgo"):
        return "CS2"
    if _contains(blob, "league of legends", "lol:"):
        return "LoL"
    if _contains(blob, "dota 2", "dota2"):
        return "Dota 2"
    if "valorant" in blob:
        return "Valorant"
    if _contains(blob, "tennis", "roland garros", "wimbledon", "australian open", "us open"):
        return "Tennis"
    if _contains(blob, "premier league", "champions league", " la liga", "serie a", "bundesliga", "mls ", "soccer", " fc ", " vs. ", "football match"):
        if "american football" not in blob and "nfl" not in blob:
            return "Soccer"
    if _contains(blob, "nba", "basketball"):
        return "Basketball"
    if _contains(blob, "mlb", "baseball"):
        return "Baseball"
    if _contains(blob, "nfl", "super bowl", "american football"):
        return "Football"
    if _contains(blob, "nhl", "hockey", "stanley cup"):
        return "Hockey"
    if _contains(blob, "ufc", "mma", "boxing"):
        return "MMA"
    if _contains(blob, "bitcoin", "btc", "ethereum", "eth ", "crypto", "solana", "doge"):
        return "Crypto"
    if _contains(blob, "up or down", "up/down", "up-down") or re.search(r"\bupdown\b", slug_l):
        return "Up/Down"
    if _contains(blob, "election", "president", "senate", "congress", "trump", "biden", "politic"):
        return "Politics"
    if _contains(blob, "rain", "temperature", "weather", "hurricane", "snow"):
        return "Weather"
    if _contains(blob, "fed ", "interest rate", "inflation", "gdp", "cpi", "economy"):
        return "Economics"
    if _contains(blob, "oscar", "grammy", "movie", "album"):
        return "Entertainment"

    # Polymarket category string (comma-separated tags).
    if market_category:
        parts = [p.strip() for p in market_category.split(",") if p.strip()]
        # Prefer specific tokens later in the list (often more precise).
        ranked: list[str] = []
        for part in reversed(parts):
            label = _label_from_category_token(part)
            if label and label not in ranked:
                ranked.append(label)
        if ranked:
            # Pick most specific: CS2/LoL over Esports, Tennis over Sports.
            for preferred in CATEGORY_ORDER:
                if preferred in ranked:
                    return preferred
            return ranked[0]

    if _contains(blob, "esport", " esport"):
        return "Esports"
    if _contains(blob, "sport"):
        return "Sports"

    if wallet_category:
        wc = wallet_category.lower()
        if "esport" in wc:
            return "Esports"
        if "sport" in wc:
            return "Sports"
        if "politic" in wc:
            return "Politics"
        if "weather" in wc:
            return "Weather"
        if "crypto" in wc:
            return "Crypto"

    return "General"


def category_sort_key(label: str) -> tuple[int, str]:
    label = label or "General"
    try:
        return (CATEGORY_ORDER.index(label), label)
    except ValueError:
        return (len(CATEGORY_ORDER), label)
