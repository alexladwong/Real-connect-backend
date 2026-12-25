"""Server-side detection of external contact exchange in message text.

Normalizes common obfuscation (leetspeak, separators, zero-width chars) before
matching. Returns detected categories; callers decide the policy response.
"""
import re
import unicodedata

from apps.safety.models import ContactFilterConfig, DetectedCategory

_ZERO_WIDTH = re.compile(r"[​-‏‪-‮⁠﻿]")
_LEET = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s",
})

_EMAIL_RE = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}")
# Digit runs allowing spaces/dots/dashes/parens between them (7+ digits total).
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s().\-_/]{5,}\d)")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s]+", re.IGNORECASE)
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+(?:com|net|org|me|io|co|ly|gg|app|link|ru|xyz)\b", re.IGNORECASE)

_MESSAGING_DOMAINS = (
    "whatsapp", "wa.me", "t.me", "telegram", "telegram.me", "signal", "viber",
    "wechat", "line.me", "kik", "snapchat", "snap", "discord", "messenger",
    "m.me", "chat.whatsapp",
)
_SOCIAL_DOMAINS = (
    "instagram", "insta", "facebook", "fb.com", "fb.me", "twitter", "x.com",
    "tiktok", "onlyfans", "onlyfans.com", "threads.net", "linkedin", "pinterest",
    "reddit", "tumblr", "wechat", "wechat.com", "onlyfans", "fansly", "manyvids",
)
# Bare @handles are only suspicious on known platforms, so we don't flag
# ordinary "@username" mentions in conversation.
_PLATFORM_HANDLE_RE = re.compile(
    r"\b(?:insta|instagram|ig|snapchat|snap|tiktok|tt|facebook|fb|twitter|x)"
    r"(?:\s*(?:handle|user|name|id)?\s*[:=]?\s*@?)([a-z0-9_.]{3,30})\b",
    re.IGNORECASE,
)


def normalize_text(text: str, *, fold_leet: bool = True) -> str:
    """Lowercase, strip zero-width chars, optionally fold leetspeak, collapse
    whitespace. Phone/email detection must use ``fold_leet=False`` — the leet
    map rewrites digits and would destroy phone numbers."""
    text = unicodedata.normalize("NFKC", text or "")
    text = _ZERO_WIDTH.sub("", text).lower()
    if fold_leet:
        text = text.translate(_LEET)
    return re.sub(r"\s+", " ", text).strip()


def _domain_of(url_or_domain: str) -> str:
    s = url_or_domain.lower()
    s = re.sub(r"^https?://", "", s)
    s = s.split("/")[0].split("?")[0].split(":")[0]
    return s.lstrip(".")


def detect_contact_info(text: str, config: ContactFilterConfig | None = None) -> list[str]:
    """Return the list of DetectedCategory values found in `text`."""
    config = config or ContactFilterConfig.get()
    if not config.is_enabled or not text:
        return []

    # Digits must survive for phone/email detection — leet folding is only
    # useful for alphabetic handle matching.
    normalized = normalize_text(text, fold_leet=False)
    found: set[str] = set()

    if config.block_email and _EMAIL_RE.search(normalized):
        found.add(DetectedCategory.EMAIL)

    if config.block_phone:
        for match in _PHONE_RE.finditer(normalized):
            raw = match.group(0)
            digits = re.sub(r"\D", "", raw)
            # Phone-like shapes only: international "+…" (7+ digits), or runs
            # starting with trunk prefix "0" (Uganda 07XX XXX XXX = 9 digits),
            # or any 10+ digit run. Bare 9-digit numbers (order IDs etc.) are
            # ignored to avoid false positives.
            is_international = raw.lstrip().startswith("+")
            if (
                (is_international and len(digits) >= 7)
                or (not is_international and len(digits) >= 10)
                or (not is_international and len(digits) >= 9 and digits.startswith("0"))
            ):
                found.add(DetectedCategory.PHONE)
                break

    urls = _URL_RE.findall(normalized) + _DOMAIN_RE.findall(normalized)
    domains = {_domain_of(u) for u in urls}
    all_domains = set()
    for d in domains:
        all_domains.add(d)
        parts = d.split(".")
        all_domains.update(".".join(parts[i:]) for i in range(len(parts) - 1))

    if config.block_messaging_links:
        if any(any(md in d for md in _MESSAGING_DOMAINS) for d in all_domains):
            found.add(DetectedCategory.MESSAGING_LINK)

    if config.block_social_handles:
        if any(any(sd in d for sd in _SOCIAL_DOMAINS) for d in all_domains):
            found.add(DetectedCategory.SOCIAL_HANDLE)
        if _PLATFORM_HANDLE_RE.search(normalized):
            found.add(DetectedCategory.SOCIAL_HANDLE)

    return sorted(found)


_CATEGORY_LABELS = {
    DetectedCategory.PHONE: "a phone number",
    DetectedCategory.EMAIL: "an email address",
    DetectedCategory.MESSAGING_LINK: "an external messaging link",
    DetectedCategory.SOCIAL_HANDLE: "a social media handle or link",
}


def policy_message(categories: list[str]) -> str:
    labels = [_CATEGORY_LABELS.get(c, "external contact details") for c in categories]
    if len(labels) == 1:
        what = labels[0]
    else:
        what = ", ".join(labels[:-1]) + f" or {labels[-1]}"
    return (
        f"This message was blocked because it contains {what}. "
        "To keep the community safe, contact details and links that move "
        "conversations off Real-Connect aren't allowed. You can edit your "
        "message and send it again."
    )
