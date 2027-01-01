"""Matched-period cash generation, capital spending and remaining free cash flow."""
import math

import pandas as pd

from annual_trends import add_annual_trends, add_ttm_fiscal_comparison, ttm_quarter_windows
from formatter_service import format_large_number


OPERATING_CASH_LABELS = ('Operating Cash Flow', 'Total Cash From Operating Activities')
CAPEX_LABELS = ('Capital Expenditure',)
AMOUNT_FIELDS = ('operating_cash_flow', 'cash_capital_expenditure', 'free_cash_flow_remaining')
TREND_FIELDS = (*AMOUNT_FIELDS, 'capex_to_operating_cash_flow')
SPENDING_FIELDS = ('cash_capital_expenditure', 'capex_to_operating_cash_flow')


def _empty(period):
    return {
        'period': period, 'period_end': 'N/A', 'statement_dates': [],
        **{field: 'N/A' for field in AMOUNT_FIELDS},
        **{field + '_raw': None for field in AMOUNT_FIELDS},
        'capex_to_operating_cash_flow': 'N/A',
        'operating_cash_flow_source': 'N/A',
        'cash_capital_expenditure_source': 'N/A',
    }


def _columns(statement):
    if statement is None or statement.empty or not statement.index.is_unique:
        return []
    dates = pd.DatetimeIndex(pd.to_datetime(statement.columns, errors='coerce'))
    if dates.isna().any() or not dates.is_unique:
        return []
    return sorted(zip(dates, statement.columns), key=lambda item: item[0], reverse=True)


def _values(statement, labels, columns):
    for label in labels:
        if label not in statement.index:
            continue
        try:
            values = [float(value) for value in statement.loc[label, columns]]
        except (TypeError, ValueError, OverflowError):
            continue
        if all(math.isfinite(value) for value in values):
            return label, values
    return None


def _total(values):
    try:
        value = math.fsum(values)
        return value if math.isfinite(value) else None
    except (ValueError, OverflowError):
        return None


def _period(statement, selected, period):
    row = _empty(period)
    row['period_end'] = selected[0][0].date().isoformat()
    row['statement_dates'] = [end.date().isoformat() for end, _ in selected]
    columns = [column for _, column in selected]
    operating = _values(statement, OPERATING_CASH_LABELS, columns)
    capex = _values(statement, CAPEX_LABELS, columns)
    operating_total = _total(operating[1]) if operating else None
    capex_total = None
    if capex:
        # Yahoo normally reports spending as negative cash movements. Also
        # support a consistently positive spending series, but never turn a
        # mixed inflow/outflow series into spending by taking each absolute.
        values = capex[1]
        if all(value <= 0 for value in values):
            capex_total = _total([-value for value in values])
        elif all(value >= 0 for value in values):
            capex_total = _total(values)
    for field, amount, source in (
        ('operating_cash_flow', operating_total, operating[0] if operating else 'N/A'),
        ('cash_capital_expenditure', capex_total, capex[0] if capex else 'N/A'),
    ):
        if amount is not None:
            row[field] = format_large_number(amount)
            row[field + '_raw'] = amount
            row[field + '_source'] = source
    if operating_total is not None and capex_total is not None:
        remaining = _total([operating_total, -capex_total])
        if remaining is not None:
            row['free_cash_flow_remaining'] = format_large_number(remaining)
            row['free_cash_flow_remaining_raw'] = remaining
        if operating_total < 0:
            row['capex_to_operating_cash_flow'] = 'Operating cash outflow'
        elif operating_total == 0:
            row['capex_to_operating_cash_flow'] = 'Not meaningful (zero operating cash flow)'
        else:
            ratio = capex_total / operating_total * 100
            if math.isfinite(ratio):
                row['capex_to_operating_cash_flow'] = round(ratio, 2)
                row['capex_to_operating_cash_flow_raw'] = ratio
    return row


def get_cash_generation(annual_cashflow, quarterly_cashflow, limit=3):
    """TTM plus latest annual observations; never mix periods or fill gaps.

    Annual inputs reuse the statement already obtained for the FCF trend.
    TTM requires the latest four distinct consecutive quarterly observations.
    Missing inputs remain missing even if reported provider FCF is available.
    """
    ttm_history = []
    try:
        for quarters in ttm_quarter_windows(_columns(quarterly_cashflow)):
            ttm_history.append(_period(quarterly_cashflow, quarters, 'TTM'))
    except (AttributeError, TypeError, ValueError, KeyError, OverflowError):
        pass
    add_annual_trends(
        ttm_history, TREND_FIELDS, 'period_end', lower_is_better=SPENDING_FIELDS,
        trend_key='ttm_trends', comparison_key='ttm_comparisons',
    )
    ttm = ttm_history[0] if ttm_history else _empty('TTM')
    annual = []
    try:
        # Two earlier years let the oldest displayed year show a consecutive decline.
        for selected in _columns(annual_cashflow)[:limit + 2]:
            annual.append(_period(annual_cashflow, [selected], 'Annual'))
    except (AttributeError, TypeError, ValueError, KeyError, OverflowError):
        pass
    add_annual_trends(annual, TREND_FIELDS, 'period_end', lower_is_better=SPENDING_FIELDS)
    add_ttm_fiscal_comparison(ttm, annual, TREND_FIELDS, 'period_end', lower_is_better=SPENDING_FIELDS)
    annual = annual[:limit]
    while len(annual) < limit:
        annual.append(_empty('Annual'))
    return {'ttm': ttm, 'annual': annual}
