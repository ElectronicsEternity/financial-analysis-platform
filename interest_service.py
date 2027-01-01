"""Annual expensed plus capitalized interest, selected from matching SEC facts."""
from datetime import date, timedelta
import math
import re

from annual_trends import add_annual_trends, add_ttm_fiscal_comparison, consecutive_fiscal_years
from formatter_service import format_large_number


EXPENSE_TAGS = ('InterestExpenseNonoperating', 'InterestExpense')
CAPITALIZED_TAG = 'InterestCostsCapitalized'
ANNUAL_FORMS = {'10-K', '10-K/A', '20-F', '20-F/A', '40-F', '40-F/A'}
INTEREST_FIELDS = {'expense': 'expense', 'capitalized': 'capitalized', 'combined': 'amount'}


def _single(values):
    if not values or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in values):
        return None
    unique = set(values)
    return unique.pop() if len(unique) == 1 else None


def select_annual_combined_interest(company_facts, as_of):
    """Require a full annual period, same filing, dates, currency and both inputs.

    Do not substitute net interest, cash interest paid or broad debt expenses.
    Explicit zero is accepted; a missing capitalized-interest tag is not zero.
    """
    groups = {}
    tags = company_facts.get('facts', {}).get('us-gaap', {})
    for field, names in (('expense', EXPENSE_TAGS), ('capitalized', (CAPITALIZED_TAG,))):
        for name in names:
            for currency, facts in tags.get(name, {}).get('units', {}).items():
                if not re.fullmatch(r'[A-Z]{3}', currency):
                    continue
                for fact in facts:
                    try:
                        start, end, filed = (date.fromisoformat(fact[key]) for key in ('start', 'end', 'filed'))
                        accession = fact['accn']
                        if (fact.get('form') not in ANNUAL_FORMS or not start <= end <= filed <= as_of
                                or not 350 <= (end-start).days + 1 <= 380
                                or not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession)):
                            continue
                        key = (currency, start.isoformat(), end.isoformat(), filed.isoformat(), accession)
                        groups.setdefault(key, {'expense': [], 'capitalized': []})[field].append(fact.get('val'))
                    except (KeyError, TypeError, ValueError):
                        continue
    periods = {}
    for key, values in groups.items():
        periods.setdefault((key[0], key[2]), []).append((key, values))
    records = []
    for (currency, end), contexts in periods.items():
        latest = max(key[3:] for key, _ in contexts)
        selected = [(key, values) for key, values in contexts if key[3:] == latest]
        key, values = selected[0]
        expense = _single(values['expense']) if len(selected) == 1 else None
        capitalized = _single(values['capitalized']) if len(selected) == 1 else None
        total = expense + capitalized if expense is not None and capitalized is not None else None
        if total is not None and not math.isfinite(total):
            total = None
        cik = str(company_facts.get('cik', ''))
        source = (f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{key[4].replace("-", "")}/{key[4]}-index.htm'
                  if cik.isdigit() else '')
        records.append(dict(currency=currency, start=key[1], end=end, filed=key[3], accession=key[4],
                            expense=expense, capitalized=capitalized, amount=total, source_url=source))
    return sorted(records, key=lambda row: (row['end'], row['filed']), reverse=True)


def attach_combined_interest(history, records):
    """Match one SEC annual end within seven days of the provider balance date.

    The tolerance accommodates normalized 52/53-week calendar dates, as in the
    existing annual EPS date alignment. Never match by year alone or mix units.
    """
    for row in history:
        row.update(combined_interest='N/A', combined_interest_raw=None, combined_interest_source=None)
        try:
            end = date.fromisoformat(row.get('period_end', ''))
        except (TypeError, ValueError):
            continue
        matches = []
        for record in records:
            try:
                if record.get('currency') == row.get('currency') and abs((date.fromisoformat(record['end'])-end).days) <= (0 if row.get('source_provider') == 'SEC' else 7):
                    matches.append(record)
            except (KeyError, TypeError, ValueError):
                continue
        if len(matches) != 1:
            continue
        record = matches[0]
        row['combined_interest_source'] = record
        amount = record.get('amount')
        if type(amount) in (int, float) and math.isfinite(amount) and amount >= 0:
            row['combined_interest_raw'] = amount
            row['combined_interest'] = format_large_number(amount)
    return history


def select_ttm_interest(company_facts, as_of):
    """Independent TTM components from four complete consecutive SEC quarters.

    Annual-only and YTD-only observations are not relabelled as quarters.
    Missing components remain N/A rather than falling back to annual figures.
    """
    groups = {}
    tags = company_facts.get('facts', {}).get('us-gaap', {})
    latest_ends = {}
    for field, names in (('expense', EXPENSE_TAGS), ('capitalized', (CAPITALIZED_TAG,))):
        for name in names:
            for currency, facts in tags.get(name, {}).get('units', {}).items():
                if not re.fullmatch(r'[A-Z]{3}', currency):
                    continue
                for fact in facts:
                    try:
                        start, end, filed = (date.fromisoformat(fact[key]) for key in ('start','end','filed'))
                        accession = fact['accn']
                        if (fact.get('form') not in ANNUAL_FORMS | {'10-Q','10-Q/A'}
                                or not start <= end <= filed <= as_of
                                or not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession)):
                            continue
                        duration = (end-start).days + 1
                        if 70 <= duration <= 380:
                            latest_ends[currency] = max(end, latest_ends.get(currency, end))
                        if not 70 <= duration <= 110:
                            continue
                        key = (field,currency,start,end,filed,accession)
                        groups.setdefault(key,[]).append(fact.get('val'))
                    except (KeyError,TypeError,ValueError):
                        continue
    periods = {}
    for key, values in groups.items():
        identity = key[:4]
        if identity not in periods or key[4:] > periods[identity][0][4:]:
            periods[identity] = (key, values)
    quarters = {}
    for key, values in periods.values():
        field, currency, _, end, _, _ = key
        quarters.setdefault(currency, {}).setdefault(end, {}).setdefault(field, []).append((key, values))

    output = []
    for currency, target in latest_ends.items():
        available = quarters.get(currency, {})
        latest = _ttm_interest_at(available, currency, target)
        history = [latest]
        # Ambiguous or absent matching year-ends cannot bridge a missing year.
        for _ in range(2):
            matches = [end for end in available if consecutive_fiscal_years(target.isoformat(), end.isoformat())]
            if len(matches) != 1:
                break
            target = matches[0]
            history.append(_ttm_interest_at(available, currency, target))

        trend_rows = [
            dict(end=row['end'], currency=currency,
                 **{field + '_raw': row[key] for field, key in INTEREST_FIELDS.items()})
            for row in history
        ]
        add_annual_trends(
            trend_rows, INTEREST_FIELDS, 'end', lower_is_better=INTEREST_FIELDS,
            trend_key='ttm_trends', comparison_key='ttm_comparisons',
        )
        latest['ttm_trends'] = trend_rows[0].get('ttm_trends', {})
        latest['ttm_comparisons'] = trend_rows[0].get('ttm_comparisons', {})
        output.append(latest)
    return output


def _ttm_interest_at(quarters, currency, target):
    result = dict(currency=currency, end=target.isoformat(), expense=None, capitalized=None, amount=None,
                  expense_source=None, capitalized_source=None, start=None)
    for field in ('expense', 'capitalized'):
        selected = []
        expected_end = target
        for _ in range(4):
            matches = quarters.get(expected_end, {}).get(field, [])
            if len(matches) != 1:
                break
            key, values = matches[0]
            value = _single(values)
            if value is None:
                break
            selected.append((key, value))
            expected_end = key[2] - timedelta(days=1)
        if len(selected) != 4 or not 350 <= (target - selected[-1][0][2]).days + 1 <= 380:
            continue
        amount = sum(value for _, value in selected)
        if not math.isfinite(amount):
            continue
        result[field] = amount
        result[field + '_source'] = dict(
            start=selected[-1][0][2].isoformat(), end=target.isoformat(),
            method='Four complete consecutive quarters', accessions=[key[5] for key, _ in selected],
        )
    expense_source, capitalized_source = result['expense_source'], result['capitalized_source']
    if (expense_source and capitalized_source
            and (expense_source['start'], expense_source['end']) == (capitalized_source['start'], capitalized_source['end'])):
        total = result['expense'] + result['capitalized']
        if math.isfinite(total):
            result['amount'] = total
            result['start'] = expense_source['start']
    return result


def present_interest_costs(annual_records, ttm_records, currency, limit=3):
    """Show each component independently, combining only identical periods."""
    def display(record, period):
        row = dict(period=period, period_end=record.get('end','N/A'), currency=currency,
                   start=record.get('start'), source_url=record.get('source_url',''),
                   expense_source=record.get('expense_source'), capitalized_source=record.get('capitalized_source'))
        for field, key in INTEREST_FIELDS.items():
            amount = record.get(key)
            if type(amount) not in (int,float) or not math.isfinite(amount) or amount < 0:
                amount = None
            row[field] = format_large_number(amount)
            row[field+'_raw'] = amount
        if period == 'Annual':
            source = dict(start=record.get('start'),end=record.get('end'),source_url=record.get('source_url',''))
            row['expense_source'] = source if row['expense_raw'] is not None else None
            row['capitalized_source'] = source if row['capitalized_raw'] is not None else None
        elif row['expense_raw'] is None and row['capitalized_raw'] is None:
            row['period_end'] = 'N/A'
        return row
    annual = [display(record, 'Annual') for record in annual_records if record.get('currency') == currency][:limit + 2]
    add_annual_trends(annual, INTEREST_FIELDS, 'period_end', lower_is_better=INTEREST_FIELDS)
    matching = [record for record in ttm_records if record.get('currency') == currency]
    current = matching[0] if len(matching) == 1 else {}
    ttm = display(current, 'TTM')
    ttm['ttm_trends'] = dict(current.get('ttm_trends', {}))
    ttm['ttm_comparisons'] = current.get('ttm_comparisons', {})
    add_ttm_fiscal_comparison(ttm, annual, INTEREST_FIELDS, 'period_end', lower_is_better=INTEREST_FIELDS)
    annual = annual[:limit]
    while len(annual) < limit:
        annual.append(display({}, 'Annual'))
    return dict(currency=currency, ttm=ttm, annual=annual)
