"""Operating margin from matching income-statement periods.

Only operating profit and consolidated revenue labels are accepted. Quarterly
values must cover four consecutive quarters. Annual statements are used only
for separately labelled history, never as a TTM fallback. Missing/invalid inputs never become zero or another profit measure.
"""
import math
from datetime import date
import pandas as pd
from annual_trends import add_annual_trends, ttm_quarter_windows
from formatter_service import format_large_number

OPERATING_LABELS = ("Operating Income", "Operating Income As Reported")
NET_INCOME_LABELS = ("Net Income",)
REVENUE_LABELS = (
    "Total Revenue", "Revenue", "Operating Revenue", "Net Revenue",
    "Total Operating Revenue", "Total Operating Revenues",
)
STATEMENT_FIELDS = {
    "operating_income": OPERATING_LABELS,
    "total_revenue": REVENUE_LABELS,
    "net_income": NET_INCOME_LABELS,
}


def _missing():
    return dict.fromkeys(("operating_income", "total_revenue", "operating_margin",
                          "operating_income_source", "total_revenue_source",
                          "operating_margin_period", "operating_margin_period_end",
                          "net_income", "net_income_source",
                          "financial_period", "financial_period_end"), "N/A")


def _values(statement, labels, columns, positive=False):
    for label in labels:
        if label not in statement.index:
            continue
        try:
            values = [float(value) for value in statement.loc[label, columns]]
        except (TypeError, ValueError):
            continue
        if all(math.isfinite(value) and (not positive or value > 0) for value in values):
            return label, values
    return None


def _statement_columns(statement):
    if statement is None or statement.empty or not statement.index.is_unique:
        return []
    dates = pd.DatetimeIndex(pd.to_datetime(statement.columns, errors="coerce"))
    if dates.isna().any() or not dates.is_unique:
        return []
    return sorted(zip(dates, statement.columns), key=lambda item: item[0], reverse=True)


def _pair(statement, selected, period, fields, currency):
    columns = [column for _, column in selected]
    period_end = selected[0][0].date().isoformat()
    result = _missing()
    result.update(financial_period=period, financial_period_end=period_end,
                  operating_margin_period=period, operating_margin_period_end=period_end)
    if currency:
        result["currency"] = currency
    # Each amount requires all observations for its own exact same period.
    # Missing net income must not hide valid revenue or operating income.
    for field, labels in fields.items():
        values = _values(statement, labels, columns)
        if values is None or (field == "total_revenue" and any(v < 0 for v in values[1])):
            continue
        amount = math.fsum(values[1])
        if math.isfinite(amount):
            result[field] = format_large_number(amount)
            result[field + "_source"] = values[0]
            result[field + "_raw"] = amount
    income = _values(statement, fields["operating_income"], columns)
    revenue = _values(statement, fields["total_revenue"], columns, positive=True)
    if income is not None and revenue is not None:
        margin = math.fsum(income[1]) / math.fsum(revenue[1]) * 100
        if math.isfinite(margin):
            result["operating_margin"] = round(margin, 2)
    return result


def get_operating_margin(ticker, *, fields=STATEMENT_FIELDS, currency=None):
    """TTM amounts and margin only; never access annual data as a fallback."""
    try:
        statement = ticker.quarterly_income_stmt
        windows = ttm_quarter_windows(_statement_columns(statement))
        current = next(windows, None)
        if current is None:
            return _missing()
        latest = _pair(statement, current, "TTM", fields, currency)
        history = [latest]
        for window in windows:
            try:
                history.append(_pair(statement, window, "TTM", fields, currency))
            except (ValueError, OverflowError):
                break
        add_annual_trends(
            history, fields, "financial_period_end",
            trend_key="ttm_trends", comparison_key="ttm_comparisons", match_sources=currency is not None,
        )
        return latest
    except Exception:
        # Provider failures must not break analysis of the remaining metrics.
        return _missing()


def get_annual_operating_margins(ticker, limit=3, *, fields=STATEMENT_FIELDS, currency=None):
    """Latest annual statement columns, preserving missing inputs and FY dates.

    Quarterly and YTD amounts cannot stand in for annual figures.
    Preserve independently available annual revenue even if profit is missing.
    """
    history = []
    try:
        statement = ticker.financials
        # Two earlier years let the oldest displayed year show a consecutive decline.
        columns = _statement_columns(statement)[:limit + 2]
        history = [_pair(statement, [column], "Annual", fields, currency) for column in columns]
        add_annual_trends(history, fields, "operating_margin_period_end", match_sources=currency is not None)
        history = history[:limit]
    except Exception:
        history = []
    # An unavailable period is not assigned a made-up year.
    while len(history) < limit:
        history.append(_missing())
    return history


def align_annual_margin_dates(history, pe_history):
    """Reuse already collected SEC annual dates; no additional SEC requests.

    Yahoo can normalize 52/53-week fiscal ends to calendar month-end. Only
    accept one unique annual EPS period within seven days; otherwise the UI
    shows the provider's statement year instead of claiming an exact FY day.
    """
    for row in history:
        provider_end = row.get('operating_margin_period_end', 'N/A')
        row['annual_statement_date'] = provider_end
        row['financial_year_end_confirmed'] = False
        try:
            provider_date = date.fromisoformat(provider_end)
        except (TypeError, ValueError):
            continue
        matches = set()
        for observation in pe_history or []:
            try:
                end = date.fromisoformat(observation.get('eps_date', ''))
                if abs((end - provider_date).days) <= 7:
                    matches.add(end.isoformat())
            except (TypeError, ValueError):
                continue
        if len(matches) == 1:
            row['operating_margin_period_end'] = matches.pop()
            row['financial_year_end_confirmed'] = True
    return history


def _same_income_period(first, second):
    try:
        first_end = date.fromisoformat(first["financial_period_end"])
        second_end = date.fromisoformat(second["financial_period_end"])
    except (KeyError, TypeError, ValueError):
        return False
    return abs((first_end - second_end).days) <= 7


def _yahoo_income_row(row):
    result = dict(row, income_period_provider="Yahoo Finance")
    for field in STATEMENT_FIELDS:
        if row.get(field + "_raw") is not None:
            result[field + "_provider"] = "Yahoo Finance"
    if row.get("operating_margin") not in (None, "N/A"):
        result["operating_margin_provider"] = "Yahoo Finance"
    return result


def _fill_income_amounts(sec, yahoo):
    result = dict(sec)
    for field in STATEMENT_FIELDS:
        raw_key = field + "_raw"
        if sec.get(raw_key) is None and yahoo.get(raw_key) is not None:
            result[field] = yahoo[field]
            result[raw_key] = yahoo[raw_key]
            result[field + "_source"] = yahoo[field + "_source"]
            result[field + "_provider"] = "Yahoo Finance"
    return result


def add_local_yahoo_income(ticker, sec, yahoo_currency):
    """Keep filed SEC figures and fill gaps from matching local Yahoo statements."""
    if sec is None:
        return {
            "source": "Yahoo Finance",
            "currency": yahoo_currency,
            "ttm": get_operating_margin(ticker),
            "annual": get_annual_operating_margins(ticker),
        }
    if not yahoo_currency or yahoo_currency != sec["currency"]:
        return sec

    ttm = sec["ttm"]
    annual = sec["annual"]
    if ttm["operating_margin"] == "N/A" or any(ttm.get(field + "_raw") is None for field in STATEMENT_FIELDS):
        yahoo_ttm = get_operating_margin(ticker, currency=yahoo_currency)
        if yahoo_ttm["financial_period"] == "TTM":
            if not any(ttm.get(field + "_raw") is not None for field in STATEMENT_FIELDS):
                ttm = _yahoo_income_row(yahoo_ttm)
            elif _same_income_period(ttm, yahoo_ttm):
                ttm = _fill_income_amounts(ttm, yahoo_ttm)
                if ttm["operating_margin"] == "N/A" and yahoo_ttm["operating_margin"] != "N/A":
                    # Reuse Yahoo's own complete pair for the margin.
                    ttm["operating_margin"] = yahoo_ttm["operating_margin"]
                    ttm["operating_margin_period_end"] = yahoo_ttm["operating_margin_period_end"]
                    ttm["operating_margin_provider"] = "Yahoo Finance"

    if any(row.get(field + "_raw") is None for row in annual for field in STATEMENT_FIELDS):
        yahoo_annual = [row for row in get_annual_operating_margins(ticker, limit=len(annual) + 2, currency=yahoo_currency)
                        if row["financial_period"] == "Annual"]
        real_sec_rows = [row for row in annual if row["financial_period"] == "Annual"]
        combined = []
        for row in real_sec_rows:
            matches = [candidate for candidate in yahoo_annual if _same_income_period(row, candidate)]
            combined.append(_fill_income_amounts(row, matches[0]) if len(matches) == 1 else row)
        for row in yahoo_annual:
            if not any(_same_income_period(row, filed) for filed in real_sec_rows):
                combined.append(dict(_yahoo_income_row(row), annual_trends={}))
        combined.sort(key=lambda row: row["financial_period_end"], reverse=True)
        # Compare the actual displayed provider for each field. Retain SEC
        # trends already calculated using the original filing history.
        combined = [dict(row) for row in combined]
        add_annual_trends(
            combined, STATEMENT_FIELDS, "operating_margin_period_end",
            trend_key="merged_annual_trends", match_sources=True,
        )
        for row in combined[:len(annual)]:
            merged = row.pop("merged_annual_trends", {})
            trends = dict(row.get("annual_trends", {}))
            for field in STATEMENT_FIELDS:
                if row.get(field + "_provider") == "Yahoo Finance" and field in merged:
                    trends[field] = merged[field]
            row["annual_trends"] = trends
        annual = (combined + [_missing() for _ in annual])[:len(annual)]

    return dict(sec, ttm=ttm, annual=annual)
