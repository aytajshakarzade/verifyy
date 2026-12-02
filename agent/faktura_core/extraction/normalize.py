"""Text folding and value normalization for extraction.

Every normalizer returns (value, status, note). status is one of the schema's
field statuses: "present", "ambiguous" or "unreadable". Nothing is guessed:
when a value has two plausible readings it is returned as "ambiguous".
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation


def fold_char(c: str) -> str:
    """Lowercase and strip diacritics, always returning exactly one character.

    Keeping a 1:1 length mapping lets us match labels on folded text and cut
    values out of the original text at the same positions. 'ə' is a base
    letter and stays 'ə'; 'Ö'→'o', 'Ş'→'s', 'İ'→'i', 'Ё'→'е'.
    """
    base = unicodedata.normalize("NFD", c)[0]
    low = base.lower()
    return low[0] if low else c


def fold(text: str) -> str:
    return "".join(fold_char(c) for c in text)


# ---------------------------------------------------------------- numbers
_NUM_TOKEN = re.compile(r"^[-−]?\d{1,3}(?:[ .,  ]\d{3})*(?:[.,]\d+)?%?$|^[-−]?\d+(?:[.,]\d+)?%?$")
_CURRENCY_NOISE = re.compile(r"(azn|man\.?|manat|₼|usd|eur|rub|руб\.?|try|gbp|\$|€|£)", re.IGNORECASE)


def is_number_token(tok: str) -> bool:
    t = _CURRENCY_NOISE.sub("", tok).strip()
    return bool(t) and bool(_NUM_TOKEN.match(t))


def normalize_amount(raw: str) -> tuple[str | None, str, str | None]:
    """'1 234,50' -> '1234.50'. Returns (value, status, note)."""
    if raw is None:
        return None, "unreadable", None
    t = _CURRENCY_NOISE.sub("", raw).strip().replace("−", "-").rstrip("%").strip()
    t = t.replace(" ", " ").replace(" ", " ")
    neg = t.startswith("-")
    t = t.lstrip("-").strip()
    if re.fullmatch(r"\d{1,3}( \d{3})+([.,]\d+)?", t):
        t = t.replace(" ", "")
    if not re.fullmatch(r"[\d.,]+", t) or not re.search(r"\d", t):
        return None, "unreadable", f"not a number: {raw!r}"
    has_dot, has_comma = "." in t, ","in t
    note = None
    if has_dot and has_comma:
        dec = "." if t.rfind(".") > t.rfind(",") else ","
        thou = "," if dec == "." else "."
        int_part, frac = t.rsplit(dec, 1)
        if not re.fullmatch(r"\d{1,3}(\%s\d{3})*" % thou, int_part):
            return None, "ambiguous", f"unusual digit grouping: {raw!r}"
        t = int_part.replace(thou, "") + "." + frac
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = t.split(sep)
        if len(parts) > 2:
            if all(len(p) == 3 for p in parts[1:]) and 1 <= len(parts[0]) <= 3:
                t = "".join(parts)  # 1.234.567 -> thousands separators
            else:
                return None, "ambiguous", f"unusual digit grouping: {raw!r}"
        else:
            int_part, frac = parts
            if len(frac) == 3 and 1 <= len(int_part) <= 3 and int_part != "0":
                # '1,234' / '1.234': thousands separator or 3 decimals? Do not guess.
                return t.replace(sep, "."), "ambiguous", (
                    f"'{raw}' could be {int_part}{frac} or {int_part}.{frac}; confirm on the document")
            t = int_part + "." + frac
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None, "unreadable", f"not a number: {raw!r}"
    s = format(d, "f")
    if neg:
        s = "-" + s
    return s, "present", note


def normalize_rate(raw: str) -> tuple[str | None, str, str | None]:
    """'20%' -> '0.20'; '0.18' -> '0.18'."""
    if raw is None:
        return None, "unreadable", None
    t = raw.strip()
    had_percent = t.endswith("%")
    val, status, note = normalize_amount(t.rstrip("%"))
    if val is None or status != "present":
        return val, status, note
    d = Decimal(val)
    if had_percent or d > 1:
        d = d / Decimal(100)
    if d < 0 or d > 1:
        return None, "ambiguous", f"rate out of range: {raw!r}"
    s = format(d.normalize(), "f")
    if "." not in s:
        s += ".00"
    elif len(s.split(".")[1]) < 2:
        s += "0"
    return s, "present", None


# ------------------------------------------------------------------ dates
_MONTHS = {
    # English
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    # Azerbaijani (folded: diacritics removed, ə kept)
    "yanvar": 1, "fevral": 2, "mart": 3, "aprel": 4, "may.": 5, "iyun": 6, "iyul": 7, "avqust": 8,
    "sentyabr": 9, "oktyabr": 10, "noyabr": 11, "dekabr": 12,
    # Russian (genitive and nominative, folded)
    "января": 1, "январь": 1, "февраля": 2, "февраль": 2, "марта": 3, "март": 3, "апреля": 4, "апрель": 4,
    "мая": 5, "май": 5, "июня": 6, "июнь": 6, "июля": 7, "июль": 7, "августа": 8, "август": 8,
    "сентября": 9, "сентябрь": 9, "октября": 10, "октябрь": 10, "ноября": 11, "ноябрь": 11,
    "декабря": 12, "декабрь": 12,
}


def normalize_date(raw: str) -> tuple[str | None, str, str | None]:
    if raw is None:
        return None, "unreadable", None
    t = raw.strip().rstrip(".,;")
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        y, mo, d = map(int, m.groups())
        return _mk(y, mo, d, raw)
    m = re.search(r"(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})", t)
    if m:
        a, sep, b, y = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
        year = int(y) if len(y) == 4 else None
        if year is None:
            return None, "ambiguous", f"two-digit year in {raw!r}"
        if sep == "." or a > 12:
            return _mk(year, b, a, raw)  # day-first (AZ/RU/EU convention for dots)
        if b > 12:
            return _mk(year, a, b, raw)
        if a == b:
            return _mk(year, a, b, raw)
        return None, "ambiguous", f"{raw!r} could be day/month or month/day"
    m = re.search(r"(\d{1,2})\s+([^\W\d_]+\.?)\s+(\d{4})", fold(t))
    if m:
        d, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
        mo = _MONTHS.get(mon) or _MONTHS.get(mon.rstrip("."))
        if mo:
            return _mk(y, mo, d, raw)
    m = re.search(r"([^\W\d_]+)\s+(\d{1,2}),?\s+(\d{4})", fold(t))
    if m and _MONTHS.get(m.group(1)):
        return _mk(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)), raw)
    return None, "unreadable", f"date not recognized: {raw!r}"


def _mk(y, mo, d, raw):
    try:
        return date(y, mo, d).isoformat(), "present", None
    except ValueError:
        return None, "ambiguous", f"impossible date: {raw!r}"


# --------------------------------------------------------------- currency
_CURRENCIES = {"AZN", "USD", "EUR", "RUB", "TRY", "GBP", "GEL", "KZT", "UZS", "CNY", "JPY"}
_CURRENCY_ALIASES = {"₼": "AZN", "man": "AZN", "man.": "AZN", "manat": "AZN", "манат": "AZN",
                     "$": "USD", "€": "EUR", "£": "GBP", "руб": "RUB", "руб.": "RUB", "рубль": "RUB", "₽": "RUB", "tl": "TRY", "₺": "TRY"}


def normalize_currency(raw: str) -> tuple[str | None, str, str | None]:
    if raw is None:
        return None, "unreadable", None
    found = set()
    for tok in re.findall(r"[A-Za-z]{3}|[₼$€£₽₺]|[^\W\d_]+\.?", raw):
        if tok.upper() in _CURRENCIES:
            found.add(tok.upper())
        elif fold(tok) in _CURRENCY_ALIASES:
            found.add(_CURRENCY_ALIASES[fold(tok)])
    if len(found) == 1:
        return found.pop(), "present", None
    if not found:
        return None, "unreadable", f"currency not recognized: {raw!r}"
    return None, "ambiguous", f"several currencies in {raw!r}: {sorted(found)}"


def find_currency_codes(text: str) -> set[str]:
    return {t for t in re.findall(r"\b[A-Z]{3}\b", text) if t in _CURRENCIES}


def normalize_identifier_text(raw: str) -> str:
    return re.sub(r"\s+", " ", raw or "").strip(" :.;,-#№")
