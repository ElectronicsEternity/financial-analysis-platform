"""Reported annual sales and profit and continuous quarterly SEC observations."""

from datetime import date, timedelta
from types import SimpleNamespace
import math
import re

import pandas as pd

from margin_service import get_annual_operating_margins, get_operating_margin


_FIELDS = {
    "us-gaap": {
        "total_revenue": (
            "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
        ),
        "operating_income": ("OperatingIncomeLoss",),
        "net_income": ("NetIncomeLoss", "ProfitLoss"),
    },
    "ifrs-full": {
        "total_revenue": ("Revenue",),
        "operating_income": ("ProfitLossFromOperatingActivities",),
        "net_income": ("ProfitLossAttributableToOwnersOfParent", "ProfitLoss"),
    },
}
_ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
_INTERIM_FORMS = _ANNUAL_FORMS | {"10-Q", "10-Q/A", "6-K", "6-K/A"}
_DAY = timedelta(days=1)


def _period_size(start, end):
    days = (end - start).days + 1
    for index, (shortest, longest) in enumerate(((70, 110), (160, 220), (245, 310), (350, 380)), 1):
        if shortest <= days <= longest:
            return index
    return 0


def _collect(company_facts, as_of):
    series = {}
    oldest = as_of - timedelta(days=6 * 366)
    for taxonomy, fields in _FIELDS.items():
        tag_data = company_facts.get("facts", {}).get(taxonomy, {})
        for names in fields.values():
            for tag in names:
                for currency, facts in tag_data.get(tag, {}).get("units", {}).items():
                    if not re.fullmatch(r"[A-Z]{3}", currency):
                        continue
                    for fact in facts:
                        try:
                            start, end, filed = (date.fromisoformat(fact[key]) for key in ("start", "end", "filed"))
                            size = _period_size(start, end)
                            allowed = _ANNUAL_FORMS if size == 4 else _INTERIM_FORMS
                            accession = fact["accn"]
                            if (not size or fact.get("form") not in allowed
                                    or not oldest <= end <= filed <= as_of
                                    or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession)):
                                continue
                        except (KeyError, TypeError, ValueError):
                            continue
                        spans = series.setdefault((taxonomy, currency), {})
                        reports = spans.setdefault((start, end), {})
                        reports.setdefault((filed, accession), {}).setdefault(tag, []).append(fact.get("val"))
    return series


def _amounts(report):
    amounts = {}
    for tag, values in report.items():
        if all(type(value) in (int, float) and math.isfinite(value) for value in values) and len(set(values)) == 1:
            amounts[tag] = values[0]
    return amounts


def _latest_amounts(reports):
    # A subsequent filing may revise only one line for the same period.
    # Prefer its reported tag without erasing other independently filed lines.
    tags = {}
    for filing in sorted(reports):
        tags.update(reports[filing])
    return _amounts(tags)


def _columns(spans):
    annual = {}
    quarters = {}
    for (start, end), reports in spans.items():
        size = _period_size(start, end)
        if size == 4:
            annual.setdefault(end, {})[start] = _latest_amounts(reports)
        elif size == 1:
            quarters.setdefault(end, {})[start] = _latest_amounts(reports)
    # SEC often reports Q4 only through the full-year amount. Derive a missing
    # quarter using two same-tag cumulative observations with the same start.
    for (start, end), reports in spans.items():
        size = _period_size(start, end)
        if size < 2 or end in quarters:
            continue
        timely = (key for key in reports if (key[0] - end).days <= 180)
        closing_filing = max(timely, default=None)
        if closing_filing is None:
            continue
        candidates = []
        for (prior_start, prior_end), prior_reports in spans.items():
            if (prior_start != start or not 70 <= (end - prior_end).days <= 110
                    or _period_size(start, prior_end) != size - 1):
                continue
            eligible = [key for key in prior_reports if key[0] <= closing_filing[0]]
            if eligible:
                candidates.append((prior_end, _amounts(prior_reports[max(eligible)])))
        if len(candidates) != 1:
            continue
        prior_end, previous = candidates[0]
        current = _amounts(reports[closing_filing])
        quarters[end] = {prior_end + _DAY: {tag: current[tag] - previous[tag] for tag in current.keys() & previous}}
    return annual, quarters


def _frame(periods, *, exact_quarters=False):
    columns = {}
    for end, starts in sorted(periods.items(), reverse=True):
        if len(starts) != 1:
            columns[end] = {}
            continue
        start, amounts = next(iter(starts.items()))
        if exact_quarters:
            prior_end = start - _DAY
            # Leave a missing period visible. The shared TTM calculator then
            # cannot skip it to splice a window from unrelated quarters.
            if any(70 <= (end - other).days <= 110 and other != prior_end for other in periods):
                amounts = {}
        columns[end] = amounts
    return pd.DataFrame(columns)


def select_sec_income(company_facts, as_of):
    """Select one reporting taxonomy and currency and calculate Sales & profit."""
    series = _collect(company_facts, as_of)
    if not series:
        return None
    latest_end = max(end for spans in series.values() for _, end in spans)
    bases = [basis for basis, spans in series.items() if any(end == latest_end for _, end in spans)]
    if len(bases) != 1 or (as_of - latest_end).days > 550:
        return None

    taxonomy, currency = bases[0]
    annual, quarters = _columns(series[bases[0]])
    # A newer filed YTD period without four reconstructable quarters must not
    # silently make the previous period appear to be the latest TTM.
    if (as_of - latest_end).days <= 190:
        quarters.setdefault(latest_end, {})
    else:
        quarters = {}
    statements = SimpleNamespace(financials=_frame(annual), quarterly_income_stmt=_frame(quarters, exact_quarters=True))
    fields = _FIELDS[taxonomy]
    ttm = get_operating_margin(statements, fields=fields, currency=currency)
    annual_rows = get_annual_operating_margins(statements, fields=fields, currency=currency)
    for row in annual_rows:
        period_end = row["operating_margin_period_end"]
        if period_end != "N/A":
            row["financial_year_end_confirmed"] = True
    return {"ttm": ttm, "annual": annual_rows, "currency": currency}
