"""
Months: sums with months, the month names NHS England uses in its page addresses
(e.g. "october-2026"), and reading the dates written in the patients files.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

MONTH_NAMES = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                            "august", "september", "october", "november", "december"], 1)}


def month_add(d: date, n: int) -> date:
    """First day of the month n months after d (n can be negative)."""
    m = d.year * 12 + (d.month - 1) + n
    return date(m // 12, m % 12 + 1, 1)


def month_slug(d: date) -> str:
    """1 October 2026 -> 'october-2026', as in NHS England's publication page addresses."""
    return f"{d.strftime('%B').lower()}-{d.year}"


def parse_month_slug(s: str) -> date | None:
    """'october-2026' (any capitals) -> 1 October 2026; None if it isn't a month and year."""
    try:
        name, year = s.rsplit("-", 1)
        return date(int(year), MONTH_NAMES[name.lower()], 1)
    except (ValueError, KeyError):
        return None


def parse_extract_dates(s: pd.Series) -> pd.Series:
    """The patients files' EXTRACT_DATE, which some editions write as 2026-04-01 and others
    day-first as 01/04/2026. Anything else is left blank (NaT)."""
    return pd.to_datetime(s, format="%Y-%m-%d", errors="coerce").fillna(
        pd.to_datetime(s, format="%d/%m/%Y", errors="coerce"))


def check_fresh(newest: date | None, max_lag: int, what: str, today: date | None = None) -> None:
    """Stop with an error if the newest data is more than `max_lag` months older than this
    month: usually NHS England has moved or renamed its pages, so the downloads can't find
    new editions any more. Without this the pages would quietly stop updating."""
    this_month = (today or date.today()).replace(day=1)
    if newest is not None and newest >= month_add(this_month, -max_lag):
        return
    found = f"the newest found is {newest:%B %Y}" if newest else "none were found"
    raise SystemExit(
        f"STALE DATA: expected {what} from {month_add(this_month, -max_lag):%B %Y} or later, but {found}. "
        "NHS England may have moved or renamed its pages or files: check the publication page and the "
        "link patterns in this script. (The allowed delay is MAX_LAG_MONTHS in common/settings.py.)")
