"""SEC assets and financing-debt presentation, plus legacy fixture helper."""
import math

import pandas as pd

from annual_trends import add_annual_trends
from formatter_service import format_large_number


def _amount(statement, label, column):
    if label not in statement.index:
        return None
    try:
        raw = statement.loc[label, column]
        if isinstance(raw, bool):
            return None
        amount = float(raw)
        return amount if math.isfinite(amount) and amount >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _empty(currency):
    return {
        'period_end': 'N/A', 'currency': currency,
        'total_assets_raw': None, 'total_debt_raw': None,
        'cash_and_equivalents_raw': None,
        'total_assets': 'N/A', 'total_debt': 'N/A', 'assets_to_debt': 'N/A',
    }


def get_balance_sheet_metrics(statement, currency='N/A', limit=3):
    """Latest three annual columns; no debt subtotal or liability substitution.

    Net debt uses only the latest column, never older cash or a partial SEC
    borrowing line. All monetary values remain in the statement's currency.
    """
    annual = []
    try:
        if statement is not None and not statement.empty and statement.index.is_unique:
            dates = pd.DatetimeIndex(pd.to_datetime(statement.columns, errors='coerce'))
            if not dates.isna().any() and dates.is_unique:
                selected = sorted(zip(dates, statement.columns), key=lambda pair: pair[0], reverse=True)[:limit]
                for end, column in selected:
                    row = _empty(currency)
                    assets = _amount(statement, 'Total Assets', column)
                    debt = _amount(statement, 'Total Debt', column)
                    cash = _amount(statement, 'Cash And Cash Equivalents', column)
                    if cash is not None and assets is not None and cash > assets:
                        cash = None
                    row.update(period_end=end.date().isoformat(), total_assets_raw=assets,
                               total_debt_raw=debt, cash_and_equivalents_raw=cash,
                               total_assets=format_large_number(assets), total_debt=format_large_number(debt))
                    if assets is not None and debt is not None:
                        if debt == 0:
                            row['assets_to_debt'] = 'N/A'
                        else:
                            ratio = assets / debt
                            if math.isfinite(ratio):
                                row['assets_to_debt'] = round(ratio, 2)
                    annual.append(row)
    except (AttributeError, TypeError, ValueError, KeyError, OverflowError):
        annual = []
    while len(annual) < limit:
        annual.append(_empty(currency))
    latest = annual[0] if annual else _empty(currency)
    debt, cash = latest['total_debt_raw'], latest['cash_and_equivalents_raw']
    amount = debt - cash if debt is not None and cash is not None else None
    if amount is not None and not math.isfinite(amount):
        amount = None
    return {
        'annual': annual,
        'net_debt': {
            'amount': amount, 'display_amount': format_large_number(amount),
            'period_end': latest['period_end'], 'currency': currency,
            'total_debt': debt, 'cash_and_equivalents': cash,
            'is_net_cash': amount is not None and amount < 0,
            'period_label': 'Annual', 'source_provider': 'Yahoo Finance',
        },
    }


def _valid(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _sec_row(snapshot, currency='N/A'):
    row = _empty(currency)
    row.update(source_provider='SEC', source_url='', debt_components=[], debt_definition='Borrowings plus finance leases; operating leases separate.')
    if not snapshot:
        return row
    total = snapshot.get('total_debt') or {}
    assets = snapshot.get('total_assets')
    debt = total.get('amount') if total.get('reconciled') is True else None
    cash = snapshot.get('cash_and_equivalents')
    assets = assets if _valid(assets) else None
    debt = debt if _valid(debt) else None
    cash = cash if _valid(cash) and (assets is None or cash <= assets) else None
    row.update(period_end=snapshot.get('as_of', 'N/A'), currency=snapshot.get('currency', currency),
               source_url=snapshot.get('source_url', ''), accession=snapshot.get('accession'),
               total_assets_raw=assets, total_debt_raw=debt, cash_and_equivalents_raw=cash,
               total_assets=format_large_number(assets), total_debt=format_large_number(debt),
               debt_components=total.get('components', []), debt_definition=total.get('definition', row['debt_definition']))
    if assets is not None and debt:
        ratio = assets / debt
        if math.isfinite(ratio):
            row['assets_to_debt'] = round(ratio, 2)
            row['assets_to_debt_raw'] = ratio
    return row


def get_sec_balance_sheet_metrics(snapshot=None, limit=3):
    """One debt definition for annual history, latest net debt and ratios.

    Annual rows keep their own complete SEC filing context. Net debt uses the
    latest SEC balance, with no annual/Yahoo fallback or mixing of cash dates.
    """
    currency = (snapshot or {}).get('currency', 'N/A')
    annual = [_sec_row(s, currency) for s in (snapshot or {}).get('annual_balances', [])[:limit + 2]]
    add_annual_trends(
        annual, ('total_assets', 'total_debt', 'assets_to_debt'), 'period_end',
        lower_is_better=('total_debt',),
    )
    annual = annual[:limit]
    while len(annual) < limit:
        annual.append(_sec_row(None, currency))
    latest = _sec_row(snapshot, currency)
    debt, cash = latest['total_debt_raw'], latest['cash_and_equivalents_raw']
    net = debt - cash if debt is not None and cash is not None else None
    if net is not None and not math.isfinite(net):
        net = None
    return {'annual': annual, 'latest': latest,
            'net_debt': {'amount': net, 'display_amount': format_large_number(net),
                         'period_end': latest['period_end'], 'period_label': 'Balance sheet',
                         'currency': latest['currency'], 'total_debt': debt,
                         'cash_and_equivalents': cash, 'is_net_cash': net is not None and net < 0,
                         'source_provider': 'SEC', 'source_url': latest['source_url']}}
