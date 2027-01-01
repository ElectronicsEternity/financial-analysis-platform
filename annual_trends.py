"""Year-over-year direction for metrics with annual period-end dates."""

from datetime import date


def consecutive_fiscal_years(current_end, previous_end):
    """Accept adjacent fiscal periods, including 52/53-week calendars."""
    try:
        gap = (date.fromisoformat(current_end) - date.fromisoformat(previous_end)).days
    except (TypeError, ValueError):
        return False
    return 350 <= gap <= 380


def ttm_quarter_windows(columns):
    """Yield the latest four quarters and up to two year-earlier groups."""
    for offset in (0, 4, 8):
        window = columns[offset:offset + 4]
        span = columns[max(0, offset - 1):offset + 4]
        if len(window) != 4 or not all(
            70 <= (newer[0] - older[0]).days <= 110
            for newer, older in zip(span, span[1:])
        ):
            break
        yield window


def _trend(amount, prior_amount, previous_trend, lower_is_better):
    if amount == prior_amount:
        return None

    if lower_is_better:
        improving = amount < prior_amount
        favorable, unfavorable, streak = "favorable-decline", "unfavorable-increase", "continued-increase"
    else:
        improving = amount > prior_amount
        favorable, unfavorable, streak = "up", "down", "continued-decline"

    if improving:
        return favorable
    return streak if previous_trend in (unfavorable, streak) else unfavorable


def add_annual_trends(
    history, fields, period_end_key, *, lower_is_better=(), trend_key="annual_trends", comparison_key=None, match_sources=False,
):
    """Compare consecutive fiscal years, processing the oldest rows first."""
    for current, previous in zip(reversed(history[:-1]), reversed(history[1:])):
        if current.get("currency") != previous.get("currency"):
            continue
        prior_end = previous.get(period_end_key)
        if not consecutive_fiscal_years(current.get(period_end_key), prior_end):
            continue

        trends = {}
        comparisons = {}
        prior_trends = previous.get(trend_key, {})
        for field in fields:
            if match_sources and any(current.get(field + suffix) != previous.get(field + suffix)
                                     for suffix in ("_provider", "_source")):
                continue
            amount = current.get(field + "_raw")
            prior_amount = previous.get(field + "_raw")
            if amount is None or prior_amount is None:
                continue
            comparisons[field] = prior_end
            trend = _trend(amount, prior_amount, prior_trends.get(field), field in lower_is_better)
            if trend:
                trends[field] = trend
        current[trend_key] = trends
        if comparison_key:
            current[comparison_key] = comparisons


def add_ttm_fiscal_comparison(ttm, annual, fields, period_end_key, *, lower_is_better=(), match_sources=False):
    """Use a completed fiscal year for metrics lacking a matching prior TTM."""
    try:
        ttm_end = date.fromisoformat(ttm.get(period_end_key))
    except (TypeError, ValueError):
        return

    for year in annual:
        fiscal_end = year.get(period_end_key)
        try:
            gap = (ttm_end - date.fromisoformat(fiscal_end)).days
        except (TypeError, ValueError):
            continue
        # Within a week can be the same report on a normalized 52/53-week calendar.
        if 7 < gap <= 380 and ttm.get("currency") == year.get("currency"):
            break
    else:
        return

    ttm_comparisons = ttm.get("ttm_comparisons", {})
    fiscal_comparisons = {}
    trends = ttm.setdefault("ttm_trends", {})
    prior_trends = year.get("annual_trends", {})
    for field in fields:
        if match_sources and any(ttm.get(field + suffix) != year.get(field + suffix)
                                 for suffix in ("_provider", "_source")):
            continue
        amount = ttm.get(field + "_raw")
        prior_amount = year.get(field + "_raw")
        if field in ttm_comparisons or amount is None or prior_amount is None:
            continue
        fiscal_comparisons[field] = fiscal_end
        trend = _trend(amount, prior_amount, prior_trends.get(field), field in lower_is_better)
        if trend:
            trends[field] = trend
    ttm["ttm_fiscal_comparisons"] = fiscal_comparisons
