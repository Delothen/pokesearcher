"""Multilingual content filter for user-typed names (usernames, Pokémon
nicknames, team names).

Word lists: LDNOOBW (CC BY 4.0), ~27 languages, in data/bad_words.json, plus
the hand-tuned English lists in views.py. Text is normalised first so tricks
work in any script: full-width forms, accents, zero-width characters,
look-alike Cyrillic/Greek letters, leetspeak, separators ("f.u.c.k"), and
stretched letters ("fuuuck")."""
import json
import re
import unicodedata
from pathlib import Path

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s",
                       "7": "t", "8": "b", "@": "a", "$": "s", "!": "i"})
# Cyrillic / Greek letters that look like Latin ones
_HOMOGLYPH = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
    "і": "i", "ѕ": "s", "ј": "j", "к": "k", "м": "m", "н": "h", "т": "t",
    "в": "b", "α": "a", "ε": "e", "ο": "o", "ρ": "p", "ι": "i", "κ": "k",
    "ν": "v", "τ": "t", "υ": "u", "χ": "x", "β": "b", "η": "n",
})
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")


def _norm(text):
    """Lower-case, NFKC, drop accents on Latin/Greek/Cyrillic, drop
    zero-width/format characters, map look-alike letters to Latin."""
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    out = []
    for c in text:
        cat = unicodedata.category(c)
        if cat == "Cf":
            continue
        if cat.startswith("L") and ord(c) > 127:
            nm = unicodedata.name(c, "")
            if nm.startswith(("LATIN", "GREEK", "CYRILLIC")):
                c = "".join(x for x in unicodedata.normalize("NFKD", c)
                            if unicodedata.category(x) != "Mn")
        out.append(c)
    return "".join(out).translate(_HOMOGLYPH)


def _squash(text):
    """Letters and digits only, repeated characters collapsed."""
    s = "".join(c for c in text if c.isalnum())
    return re.sub(r"(.)\1+", r"\1", s)


# The upstream lists miss common stems (e.g. Russian "пизда", Japanese "くそ"),
# so a few well-known ones are added here. Substring-matched in their script.
_SUPPLEMENT = [
    "пизд", "хуй", "хуе", "ебат", "ебан", "ебал", "ебуч", "сучк", "сука",
    "мудак", "залуп", "пидор", "пидар", "гандон", "блядь",
    "くそ", "クソ", "死ね", "ちんこ", "チンコ", "まんこ", "マンコ", "ファック",
    "操你", "他妈的", "傻逼", "妈逼", "草泥马", "去死",
    "씨발", "시발", "개새끼", "병신", "지랄",
    "puto", "putos", "orospu", "siktir", "kurwa", "pierdol", "scheisse",
    "scheiße", "arschloch", "hurensohn", "merde", "putain", "connard",
    "salope", "cabron", "pendejo", "mierda", "coglione", "vaffanculo",
    "madarchod", "bhenchod", "chutiya", "harami",
]
# Ordinary names that happen to be on an upstream list.
_NAME_EXCEPTIONS = frozenset("""
peter anita bob bobs bobe bobo mama nicht rand cris regina franc pale mona
pina pico pinto hard bite stake trio poker tate tete musa sala pana bale cone
pipa pipi pora vaca rysa loda mose nute tati pele pili ariano amador aranha
gerber gerbe escort lolita concha tapete monade marica tavara pataca fan pot
pal pau muna orina nude sexy cona cono corno coza saco comer
""".split())


def _load():
    path = Path(__file__).parent / "data" / "bad_words.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))["words"]
    except (OSError, ValueError, KeyError):
        return frozenset(), frozenset()
    exact, sub = set(), set()
    allwords = [w for ws in data.values() for w in ws] + _SUPPLEMENT
    for w in allwords:
        # judge script / length on the ORIGINAL letters: Cyrillic words are
        # turned into Latin look-alikes by _norm but must keep their rules
        raw = _squash(unicodedata.normalize("NFKC", w).casefold())
        s = _squash(_norm(w))
        if len(raw) < 2 or s in _NAME_EXCEPTIONS:
            continue
        if raw.isascii() and (len(raw) < 4 or raw.isdigit()):
            continue  # too ambiguous ("as", "13", "bw")
        exact.add(s)
        if raw.isascii():
            if len(raw) >= 6:
                sub.add(s)
        elif _CJK.search(raw) or len(raw) >= 4:
            sub.add(s)
    return frozenset(exact), frozenset(sub)


_EXACT, _SUBSTR = _load()


def _load_allow():
    """Every Pokémon / move / ability / item / nature name word, so a
    nickname like "Tyranitar" or "Inferno" is never flagged by a rude word
    in another language that happens to match."""
    allow = set()
    base = Path(__file__).parent / "data"
    for f in ("pokemon_list", "move_list", "ability_list", "item_list",
              "battle_item_list", "nature_list"):
        try:
            data = json.loads((base / (f + ".json")).read_text("utf-8"))
        except (OSError, ValueError):
            continue
        for x in (data if isinstance(data, list) else data.values()):
            n = x.get("name") if isinstance(x, dict) else x
            if isinstance(n, str):
                for tok in re.split(r"[\W_]+", _norm(n)):
                    t = _squash(tok)
                    if len(t) >= 3:
                        allow.add(t)
    return frozenset(allow)


ALLOW = _load_allow()


def is_offensive_multilingual(text):
    """True if `text` matches the multilingual lists in any language."""
    base = _norm(text)
    if not base.strip():
        return False
    toks = [_squash(t) for t in re.split(r"[\W_]+", base)]
    toks = [t for t in toks if t and t not in ALLOW]
    for variant in (toks, [t.translate(_LEET) for t in toks]):
        if any(t in _EXACT for t in variant):
            return True
        rest = "".join(variant)  # spaces removed: catches "f u c k"
        if rest in _EXACT or any(w in rest for w in _SUBSTR):
            return True
    return False


def mask_game_words(text):
    """`text` without the whitespace-separated words that are Pokémon / move /
    item / ability / nature name words ("Spicy", "Thick Fat"), so a rude
    substring inside an ordinary game word is not a false positive."""
    keep = [w for w in str(text or "").split()
            if _squash(_norm(w)) not in ALLOW]
    return " ".join(keep)
