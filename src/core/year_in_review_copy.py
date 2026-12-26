"""
Deterministic Narrative Storytelling Copy Engine for Year in Review.

Produces concise, human, data-backed headlines and subtitles from a
``YearInReviewReport`` with zero LLM calls, zero Qt imports, and zero OpenCV
imports. Strictly leaf-only and privacy-safe when ``privacy_mode=True``.
"""

from __future__ import annotations

import statistics
from typing import Any

_MONTH_NAMES: tuple[str, ...] = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_NUMBER_WORDS: tuple[str, ...] = (
    "Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
)


def format_hour_12(hour: int) -> str:
    """Format a 24-hour index (0..23) as concise 12-hour lowercase text (e.g. '6 pm')."""
    h = int(hour) % 24
    if h == 0:
        return "12 am"
    if h < 12:
        return f"{h} am"
    if h == 12:
        return "12 pm"
    return f"{h - 12} pm"


def rhythm_narrative(report: Any) -> tuple[str, str]:
    """Return (headline, subline) describing the year's monthly shooting arc."""
    monthly = list(getattr(report, "monthly_counts", None) or [0] * 12)
    busiest = getattr(report, "busiest_month", None)
    active_days = int(getattr(report, "active_days", 0) or 0)
    streak = int(getattr(report, "longest_streak_days", 0) or 0)

    if streak > 1:
        subline = f"{active_days:,} active days · {streak}-day streak"
    elif active_days == 1:
        subline = "1 active day"
    else:
        subline = f"{active_days:,} active days"

    if not busiest or not any(monthly):
        return ("Calendar Rhythm", subline)

    m_idx, m_cnt = int(busiest[0]), int(busiest[1])
    peak_name = _MONTH_NAMES[max(0, min(11, m_idx - 1))]
    active_months = [c for c in monthly if c > 0]
    quiet_lead = 0
    for c in monthly:
        if c <= max(2, int(m_cnt * 0.04)):
            quiet_lead += 1
        else:
            break

    if 2 <= quiet_lead <= 8 and m_idx > quiet_lead:
        q_word = _NUMBER_WORDS[quiet_lead] if quiet_lead < len(_NUMBER_WORDS) else str(quiet_lead)
        headline = f"{q_word} quiet months, then {peak_name} took off."
    elif len(active_months) == 12:
        med = statistics.median(active_months)
        if med > 0 and m_cnt >= med * 2.2:
            headline = f"{peak_name} stole the show."
        else:
            headline = "Steady all year — every single month captured."
    elif active_months:
        med = statistics.median(active_months)
        if med > 0 and m_cnt >= med * 2.2:
            headline = f"{peak_name} stole the show."
        else:
            headline = f"{peak_name} was your busiest month."
    else:
        headline = f"{peak_name} was your busiest month."

    return (headline, subline)


def photo_clock_narrative(report: Any) -> tuple[str, str]:
    """Return (headline, subline) summarizing peak shooting hour and light habits."""
    peak_hour = getattr(report, "peak_hour", None)
    tod_counts: dict[str, int] = dict(getattr(report, "time_of_day_counts", None) or {})
    late_night = int(getattr(report, "late_night_count", 0) or 0)
    weekdays = list(getattr(report, "weekday_counts", None) or [0] * 7)

    if peak_hour is not None:
        pk_h = int(peak_hour[0])
        headline = f"Your peak hour was {format_hour_12(pk_h)}."
    else:
        headline = "Your Photo Clock"

    total_tod = sum(tod_counts.values())
    parts: list[str] = []
    if total_tod > 0:
        best_bucket, best_cnt = max(tod_counts.items(), key=lambda kv: kv[1])
        pct = round((best_cnt * 100.0) / float(total_tod))
        bucket_labels = {
            "Morning": "Morning light led your year",
            "Afternoon": "Afternoons claimed your year",
            "Golden Hour & Evening": "Golden hour claimed your year",
            "Night": "Nighttime claimed your year",
        }
        phrase = bucket_labels.get(best_bucket, f"{best_bucket} led your year")
        parts.append(f"{phrase} ({pct}%)")

    total_wk = sum(weekdays)
    weekend_pct = round(((weekdays[5] + weekdays[6]) * 100.0) / float(total_wk)) if total_wk > 0 else 0
    if late_night >= 5:
        parts.append(f"plus {late_night:,} late-night frames.")
    elif weekend_pct >= 40:
        parts.append(f"and weekends took {weekend_pct}%.")
    elif parts:
        parts[0] = parts[0] + "."

    subline = ", ".join(parts) if parts else "When you reached for the camera most."
    return (headline, subline)


def selfies_narrative(report: Any) -> str:
    """Return a concise playful subtitle for the Selfies & Close-Ups slide."""
    selfies = getattr(report, "selfies", None)
    count = int(getattr(selfies, "count", 0) or 0) if selfies is not None else 0
    if count >= 12:
        return "Selfies. Iconic."
    return "Times you turned the lens around."


def camera_narrative(report: Any) -> tuple[str, str]:
    """Return (headline, subline) highlighting camera loyalty or rotation."""
    cams = list(getattr(report, "top_cameras", None) or [])
    year_label = str(getattr(report, "year_label", ""))
    if not cams:
        return ("Camera Bag & Film DNA", year_label)

    total_cam = sum(int(getattr(c, "count", 0) or 0) for c in cams)
    top_c = cams[0]
    top_name = str(getattr(top_c, "name", ""))
    top_cnt = int(getattr(top_c, "count", 0) or 0)
    if total_cam > 0 and (top_cnt / float(total_cam)) >= 0.85:
        pct = round((top_cnt * 100.0) / float(total_cam))
        return ("Loyal to one camera.", f"{top_name} captured {pct}% of your frames.")
    if len(cams) >= 2:
        c2_name = str(getattr(cams[1], "name", ""))
        return (f"Your camera bag of {year_label}.", f"{top_name} led the year alongside {c2_name}.")
    return (f"Your camera bag of {year_label}.", f"Captured with {top_name}.")


def camera_signoff_note(report: Any, *, privacy_mode: bool = False) -> tuple[str, str]:
    """Return a short privacy-safe closing note and signature for the Summary Card."""
    total_items = int(getattr(report, "total_items", 0) or 0)
    active_days = int(getattr(report, "active_days", 0) or 0)
    countries = int(getattr(report, "countries_count", 0) or 0)
    cams = list(getattr(report, "top_cameras", None) or [])
    top_places = list(getattr(report, "top_places", None) or [])

    bits = [f"{total_items:,} moments across {active_days:,} day{'s' if active_days != 1 else ''}"]
    if countries >= 2:
        bits.append(f"in {countries:,} countries")
    elif not privacy_mode and top_places:
        bits.append(f"centered around {top_places[0].name}")

    note = " ".join(bits) + "."
    if cams:
        sig = f"— {cams[0].name}"
    else:
        sig = "— Essentials Photo Gallery"
    return (note, sig)
