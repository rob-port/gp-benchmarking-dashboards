"""
Practices: names tidied for display, and the practices offered in a benchmark page's
Practice drop-down.
"""

from __future__ import annotations

import re

from common import settings

# Abbreviations kept in capitals in practice, PCN and ICB names
ABBREVIATIONS = ["PCN", "ICB", "BNSSG", "NHS", "GP", "GPS", "MVMG", "HC", "UK", "MC"]


def nice_name(s: str) -> str:
    """'ST JOHN'S SURGERY' -> "St John's Surgery". Keeps the ABBREVIATIONS in capitals (also
    PCN straight after a number, e.g. '1PCN'), and the spellings in settings.NAME_SPELLINGS."""
    out = re.sub(r"(?<![\w'’])([a-z])", lambda m: m.group(1).upper(), str(s).lower())
    out = re.sub(r"\b(" + "|".join(a.title() for a in ABBREVIATIONS) + r")\b", lambda m: m.group(1).upper(), out)
    out = re.sub(r"(\d)pcn\b", r"\1PCN", out)
    for plain, spelt in settings.NAME_SPELLINGS.items():
        out = re.sub(rf"\b{re.escape(plain)}\b", spelt, out)
    return out


def short_icb(name: str) -> str:
    """'NHS Bristol, ... Integrated Care Board' -> 'Bristol, ...'; blank if there's no name."""
    s = name.strip() if isinstance(name, str) else ""
    if s.startswith("NHS "):
        s = s[4:]
    for tail in (" Integrated Care Board", " ICB"):
        if s.endswith(tail):
            s = s[: -len(tail)]
    return s.strip()


def dropdown_choices(practice: str, wanted: list[str], idx: dict[str, int], icb: list[int]) -> list[int]:
    """The practices (by number) for a benchmark page's drop-down: the page's own practice
    first, then the other wanted practices that are in the same ICB (any that aren't are
    skipped, with a note)."""
    choices = [idx[practice]]
    for c in wanted:
        if c not in idx or idx[c] not in icb:
            print(f"Note: {c} isn't a practice in the same ICB as {practice}, so it's left out of the drop-down")
        elif idx[c] not in choices:
            choices.append(idx[c])
    return choices
