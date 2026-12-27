"""Red days monthly tunnel computations (CRE deliberation n°2026-189).

Pure functions without Home Assistant dependencies to ease testing.
"""
from __future__ import annotations

import datetime
from typing import NamedTuple

from .const import (
    API_VALUE_RED,
    CYCLE_START_DAY,
    CYCLE_START_MONTH,
    RED_DAYS_EXCLUDED,
    RED_DAYS_TUNNEL,
    RED_DAYS_TUNNEL_START_YEAR,
)

# Months the tunnel applies to, for the human readable explanation
MONTH_NAMES = {
    11: "novembre",
    12: "décembre",
    1: "janvier",
    2: "février",
    3: "mars",
}


class RedDaysTunnelStatus(NamedTuple):
    """Red days tunnel status for the current month."""

    month_end: datetime.date
    cumulative_min: int
    cumulative_guide: int
    cumulative_max: int
    red_days_placed: int  # cumulative within the cycle, up to the end of the month
    eligible_days_left: int  # unknown days left this month that could be red
    min_left: int  # red days that must still be placed this month
    max_left: int  # red days that can still be placed this month


def easter_sunday(year: int) -> datetime.date:
    """Compute the gregorian easter sunday (anonymous gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    weekday_offset = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * weekday_offset) // 451
    month, day = divmod(h + weekday_offset - 7 * m + 114, 31)
    return datetime.date(year, month, day + 1)


def is_french_national_holiday(day: datetime.date) -> bool:
    """Return True if the day is a french national holiday."""
    if (day.month, day.day) in (
        (1, 1),
        (5, 1),
        (5, 8),
        (7, 14),
        (8, 15),
        (11, 1),
        (11, 11),
        (12, 25),
    ):
        return True
    easter = easter_sunday(day.year)
    return day in (
        easter + datetime.timedelta(days=1),  # easter monday
        easter + datetime.timedelta(days=39),  # ascension
        easter + datetime.timedelta(days=50),  # whit monday
    )


def can_be_red(day: datetime.date) -> bool:
    """Return True if the day can be selected as a red day."""
    if day.month not in RED_DAYS_TUNNEL:
        return False
    if day.weekday() >= 5:
        return False
    if (day.month, day.day) in RED_DAYS_EXCLUDED:
        return False
    return not is_french_national_holiday(day)


def _month_end(day: datetime.date) -> datetime.date:
    first_next = (day.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    return first_next - datetime.timedelta(days=1)


def compute_tunnel_status(
    today: datetime.date, tempo_days: list
) -> RedDaysTunnelStatus | None:
    """Compute the red days tunnel status for the month of `today`.

    `tempo_days` are TempoDay items with `datetime.date` starts (regular days).
    Returns None when the tunnel does not apply (outside november-march or
    before the first cycle using it).
    """
    if today.month not in RED_DAYS_TUNNEL:
        return None
    cycle_start_year = today.year if today.month >= CYCLE_START_MONTH else today.year - 1
    if cycle_start_year < RED_DAYS_TUNNEL_START_YEAR:
        return None
    cycle_start = datetime.date(cycle_start_year, CYCLE_START_MONTH, CYCLE_START_DAY)
    month_end = _month_end(today)
    cumulative_min, cumulative_guide, cumulative_max = RED_DAYS_TUNNEL[today.month]
    # Count red days already placed (including tomorrow if known) up to end of month
    red_days_placed = 0
    last_known = today - datetime.timedelta(days=1)
    for tempo_day in tempo_days:
        if tempo_day.Start < cycle_start or tempo_day.Start > month_end:
            continue
        last_known = max(last_known, tempo_day.Start)
        if tempo_day.Value == API_VALUE_RED:
            red_days_placed += 1
    # Count days left this month whose color is unknown and that could be red
    eligible_days_left = 0
    day = last_known + datetime.timedelta(days=1)
    while day <= month_end:
        if can_be_red(day):
            eligible_days_left += 1
        day += datetime.timedelta(days=1)
    min_left = max(0, cumulative_min - red_days_placed)
    max_left = max(0, min(cumulative_max - red_days_placed, eligible_days_left))
    return RedDaysTunnelStatus(
        month_end=month_end,
        cumulative_min=cumulative_min,
        cumulative_guide=cumulative_guide,
        cumulative_max=cumulative_max,
        red_days_placed=red_days_placed,
        eligible_days_left=eligible_days_left,
        min_left=min_left,
        max_left=max_left,
    )


def _red_days(count: int) -> str:
    return f"{count} jour rouge" if count == 1 else f"{count} jours rouges"


def explain_tunnel_status(status: RedDaysTunnelStatus | None) -> str:
    """Explain in french how to read the min and max values together.

    They are the two bounds of a single range and must not be added up. Red days
    already announced (including tomorrow) are not part of it.
    """
    if status is None:
        return "Aucun jour rouge possible en dehors de la période novembre-mars"
    low, high = status.min_left, status.max_left
    until = f"d'ici le {status.month_end.day} {MONTH_NAMES[status.month_end.month]}"
    if high == 0:
        text = f"Plus aucun jour rouge possible {until}"
    elif low == high:
        text = f"Exactement {_red_days(high)} encore à annoncer {until}"
    elif 0 < low < high:
        text = f"Entre {low} et {_red_days(high)} encore à annoncer {until}"
    else:
        text = f"Au maximum {_red_days(high)} encore à annoncer {until}"
    if low > high:
        text += (
            f" (le minimum de {status.cumulative_min} jours rouges cumulés"
            " ne peut plus être atteint)"
        )
    return text
