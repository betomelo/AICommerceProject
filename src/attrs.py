"""Helpers for gender/color normalization and word-level text matching.

Word-level matching matters: substring matching would make "men" match "women".
"""
import re

GENDER_ALIASES = {
    "men": "men", "mens": "men", "male": "men", "man": "men", "guys": "men",
    "women": "women", "womens": "women", "female": "women", "woman": "women", "ladies": "women",
    "kid": "kids", "kids": "kids", "child": "kids", "children": "kids", "youth": "kids",
    "boys": "kids", "girls": "kids", "boy": "kids", "girl": "kids", "toddler": "kids", "toddlers": "kids",
    "unisex": "unisex",
}
GENDER_LABEL = {"men": "men's", "women": "women's", "kids": "kids'"}  # unisex gets no label
SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL"]


def raw_tokens(text: str) -> list[str]:
    """Lowercase words; possessive 's removed, punctuation/hyphens split ("women's" -> "women")."""
    t = re.sub(r"[’']s\b", "", text.lower())
    return re.findall(r"[a-z0-9]+", t)


def singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


SYNONYMS = {"sneaker": "shoe", "trainer": "shoe", "kick": "shoe", "tee": "shirt", "tshirt": "shirt"}


def norm_word(word: str) -> str:
    """Singular form, with a few retail synonyms folded together ("sneakers" == "shoes")."""
    w = singular(word)
    return SYNONYMS.get(w, w)


def tokens(text: str) -> set[str]:
    return {norm_word(t) for t in raw_tokens(text)}


def normalize_gender(value: str) -> str | None:
    """'' stays '' (not applicable). Returns None for an unrecognized value."""
    toks = raw_tokens(value)
    if not toks:
        return ""
    return GENDER_ALIASES.get(toks[0]) if len(toks) == 1 else None


def size_key(size: str):
    """Natural order: numeric sizes ascending, then S/M/L..., then anything else."""
    try:
        return (0, float(size), "")
    except ValueError:
        s = size.upper()
        return (1, SIZE_ORDER.index(s) if s in SIZE_ORDER else 99, s)
