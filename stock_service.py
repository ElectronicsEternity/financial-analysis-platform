# =========================================================
# FILE: stock_service.py
#
# PURPOSE:
# Retrieve and calculate:
# - Current Price
# - 52 Week High
# - % From High
# - CA to CL Ratio
# - Operating Margin
# - FCF Trend
# =========================================================

# ---------------------------------------------------------
# Import yfinance
# ---------------------------------------------------------
from datetime import date, datetime, timezone
import re
from formatter_service import format_large_number
from sec_service import get_asset_snapshot
from cash_generation_service import get_cash_generation
from annual_trends import add_ttm_fiscal_comparison
from balance_history_service import get_sec_balance_sheet_metrics
from interest_service import attach_combined_interest, present_interest_costs
from pe_service import get_pe_metrics, number, positive
from marketstack_service import get_market_quote, MarketstackDataError, MarketstackQuotaError
import yfinance as yf
from yahoo_transport import yahoo_session
from symbols import normalize_symbol
from company_service import get_cached_company_name

# ---------------------------------------------------------
# Import services
# ---------------------------------------------------------
from ratio_service import (
    get_ca_cl_ratio
)

from margin_service import (
    STATEMENT_FIELDS, get_operating_margin, get_annual_operating_margins,
    align_annual_margin_dates, add_local_yahoo_income,
)

from cashflow_service import (
    get_free_cashflow_trend
)

def _yahoo_quote(info):
    price = positive(info.get("currentPrice")) or positive(info.get("regularMarketPrice"))
    high = positive(info.get("fiftyTwoWeekHigh"))
    if price is None or high is None:
        return None
    try:
        as_of = datetime.fromtimestamp(float(info["regularMarketTime"]), timezone.utc).isoformat(timespec="seconds")
    except (KeyError, OSError, OverflowError, TypeError, ValueError):
        as_of = None
    return dict(current_price=price, high_52week=high, currency=info.get("currency"),
                date=as_of, source="Yahoo Finance", is_eod=False)


# =========================================================
# ANALYZE STOCK
# =========================================================
def analyze_stock(ticker_symbol, *, allow_yahoo_quote_fallback=False, allow_yahoo_income_fallback=False):

    ticker_symbol = normalize_symbol(ticker_symbol)
    data_notes = []

    market_quote = None
    marketstack_issue = "Current price and 52-week high are unavailable from Marketstack."
    try:
        market_quote = get_market_quote(ticker_symbol)
    except MarketstackQuotaError:
        marketstack_issue = "Marketstack usage quota is exhausted."
    except MarketstackDataError as error:
        marketstack_issue = str(error) or marketstack_issue

    # -----------------------------------------------------
    # Create ticker object
    # -----------------------------------------------------
    ticker = yf.Ticker(
        ticker_symbol, session=yahoo_session()
    )

    # -----------------------------------------------------
    # Retrieve ticker info
    # -----------------------------------------------------
    try:
        info = ticker.info
        if not isinstance(info, dict):info = {}
    except Exception:
        info = {}
        data_notes.append('The company profile or quote could not be retrieved.')

    # =====================================================
    # CURRENT PRICE
    # =====================================================
    quote_currency = info.get("currency")
    if market_quote and quote_currency and market_quote["currency"] != quote_currency:
        market_quote = None
        marketstack_issue = "The Marketstack quote currency differs from the company quote currency."
    if market_quote is None and allow_yahoo_quote_fallback:
        market_quote = _yahoo_quote(info)
        if market_quote:
            data_notes.append(marketstack_issue + " The price and 52-week high are from Yahoo Finance.")
    if market_quote:
        current_price = market_quote["current_price"]
        high_52week = market_quote["high_52week"]
        quote_currency = market_quote["currency"]
    else:
        current_price = high_52week = None
        data_notes.append(marketstack_issue)
    difference_percent = (current_price - high_52week) / high_52week * 100 if current_price is not None and high_52week is not None else None

    # =====================================================
    # COMPANY NAME
    # =====================================================
    company_name = (
        info.get(
            "longName"
        )
        or
        info.get(
            "shortName"
        )
        or
        get_cached_company_name(ticker_symbol)
    )

    # =====================================================
    # COMPANY DESCRIPTION
    # =====================================================
    raw_description = info.get(
        "longBusinessSummary",
        "No description available."
    )

    normalized_description = " ".join(
        (raw_description if isinstance(raw_description, str) else "No description available.").split()
    )

    sentence_fragments = re.split(
        r"(?<=[.!?])\s+",
        normalized_description
    )

    if len(sentence_fragments) > 2:
        company_description = (
            " ".join(sentence_fragments[:2]).strip()
        )
    else:
        company_description = normalized_description

    # =====================================================
    # BALANCE SHEET
    # =====================================================
    try:
        balance_sheet = ticker.balance_sheet
    except Exception:
        balance_sheet = None
    # =====================================================
    # CA TO CL RATIO
    # =====================================================
    ratio_data = (
        get_ca_cl_ratio(
            balance_sheet
        )
    )

    # =====================================================
    # OPERATING MARGIN
    # =====================================================
    try:
        assets = get_asset_snapshot(ticker_symbol, date.today(), include_income=True)
    except (OSError, ValueError):
        assets = None
    income = assets.get("income_statements") if assets else None
    if allow_yahoo_income_fallback:
        income = add_local_yahoo_income(ticker, income, info.get("financialCurrency"))
    margin_data = income["ttm"] if income else get_operating_margin(None)
    annual_income = income["annual"] if income else get_annual_operating_margins(None)
    income_source = income.get("source", "SEC") if income else "SEC"
    income_currency = (income.get("currency") or "N/A") if income else "N/A"

    # =====================================================
    # FREE CASH FLOW TREND
    # =====================================================
    try:
        cashflow = ticker.cashflow
    except Exception:
        cashflow = None
    fcf_data = get_free_cashflow_trend(cashflow)
    try:
        quarterly_cashflow = ticker.quarterly_cashflow
    except Exception:
        quarterly_cashflow = None
    cash_generation = get_cash_generation(cashflow, quarterly_cashflow)
    if fcf_data.get('fcf_note'):
        data_notes.append(fcf_data['fcf_note'])
    if number(ratio_data['ca_cl_ratio']) is None:
        data_notes.append('Current assets and liabilities are unavailable for the current ratio.')
    if number(margin_data['operating_margin']) is None:
        data_notes.append('TTM operating margin is unavailable: four complete consecutive quarters of matching operating income and revenue are required.')

    # =====================================================
    # OVERALL CHECK
    # =====================================================
    ratio = number(ratio_data['ca_cl_ratio'])
    margin = number(margin_data['operating_margin'])
    if ratio is None or margin is None or fcf_data['fcf_trend'] not in ('GOOD','NOT IDEAL'):
        overall_check = 'N/A'
    else:
        overall_check = 'GOOD' if ratio >= 1 and margin >= 15 and fcf_data['fcf_trend'] == 'GOOD' else 'NOT GOOD'

    # =====================================================
    # FINAL RESULT
    # =====================================================
    result = {

        # -------------------------------------------------
        # Basic Info
        # -------------------------------------------------
        "ticker":
        ticker_symbol,

        "company_name":
        company_name,

        "company_description":
        company_description,

        # -------------------------------------------------
        # Price Data
        # -------------------------------------------------
        "current_price":
        round(current_price, 2) if current_price is not None else "N/A",

        "high_52week":
        round(high_52week, 2) if high_52week is not None else "N/A",

        "difference_percent":
        round(difference_percent, 2) if difference_percent is not None else "N/A",

        # -------------------------------------------------
        # CA TO CL Ratio
        # -------------------------------------------------
        "current_assets":
        ratio_data[
            "current_assets"
        ],

        "current_liabilities":
        ratio_data[
            "current_liabilities"
        ],

        "ca_cl_ratio":
        ratio_data[
            "ca_cl_ratio"
        ],

        # -------------------------------------------------
        # Operating Margin
        # -------------------------------------------------
        "operating_income":
        margin_data[
            "operating_income"
        ],

        "total_revenue":
        margin_data[
            "total_revenue"
        ],

        "operating_margin":
        margin_data[
            "operating_margin"
        ],

        "operating_income_source":
        margin_data[
            "operating_income_source"
        ],

        "total_revenue_source":
        margin_data[
            "total_revenue_source"
        ],

        # -------------------------------------------------
        # FCF Data
        # -------------------------------------------------
        "fcf_2025":
        fcf_data[
            "fcf_year_1"
        ],

        "fcf_2024":
        fcf_data[
            "fcf_year_2"
        ],

        "fcf_2023":
        fcf_data[
            "fcf_year_3"
        ],

        "fcf_trend":
        fcf_data[
            "fcf_trend"
        ],

        "overall_check":
        overall_check
    }

    # =====================================================
    # RETURN RESULT
    # =====================================================
    result["quote_currency"] = quote_currency or "N/A"
    result["price_source"] = market_quote["source"] if market_quote else "Marketstack"
    result["price_as_of"] = market_quote["date"] if market_quote else None
    result["price_is_eod"] = bool(market_quote and market_quote["is_eod"])
    result["financial_currency"] = info.get("financialCurrency") or "N/A"
    result["data_notes"] = data_notes
    if current_price is None and ratio is None and margin is None and all(fcf_data[f"fcf_year_{i}_raw"] is None for i in range(1,4)):
        result["data_error"] = "Market data could not be retrieved. Please try again later."
    balance_metrics = get_sec_balance_sheet_metrics()
    result["balance_history"] = balance_metrics["annual"]
    result["interest_costs"] = present_interest_costs([], [], result["financial_currency"])
    result["net_debt"] = balance_metrics["net_debt"]
    result["cash_generation"] = cash_generation
    result["fcf_periods"] = [{"year": fcf_data[f"fcf_year_label_{i}"], "value": fcf_data[f"fcf_year_{i}"]} for i in range(1, 4)]
    for field in ("net_income", "net_income_source", "financial_period", "financial_period_end"):
        result[field] = margin_data.get(field, "N/A")
    result["operating_margin_period"] = margin_data["operating_margin_period"]
    result["operating_margin_period_end"] = margin_data["operating_margin_period_end"]
    result["operating_margin_history"] = annual_income
    result["income_statement_source"] = income_source
    result["income_statement_currency"] = income_currency
    result["operating_margin_provider"] = margin_data.get("operating_margin_provider", income_source)
    for field in STATEMENT_FIELDS:
        key = field + "_provider"
        if key in margin_data:
            result[key] = margin_data[key]
    result["income_statement_has_local_gaps"] = income_source == "SEC" and any(
        row.get(field + "_provider") == "Yahoo Finance"
        for row in [margin_data, *annual_income]
        for field in (*STATEMENT_FIELDS, "operating_margin")
    )
    add_ttm_fiscal_comparison(
        margin_data, annual_income, STATEMENT_FIELDS, "financial_period_end", match_sources=income_source == "SEC",
    )
    result["ttm_trends"] = margin_data.get("ttm_trends", {})
    result["ttm_fiscal_comparisons"] = margin_data.get("ttm_fiscal_comparisons", {})
    result.update(get_pe_metrics(ticker, info, market_quote=market_quote))
    if income_source == "Yahoo Finance":
        align_annual_margin_dates(result['operating_margin_history'], result.get('pe_history', []))
    if assets and "total_assets" in assets:
        balance_metrics = get_sec_balance_sheet_metrics(assets)
        result['balance_history'] = balance_metrics['annual']
        result['net_debt'] = balance_metrics['net_debt']
        result['balance_currency'] = assets['currency']
        attach_combined_interest(result['balance_history'], assets.get('annual_combined_interest', []))
        interest_currency = assets.get('currency', 'N/A')
        result['interest_costs'] = present_interest_costs(assets.get('annual_combined_interest', []), assets.get('ttm_interest', []), interest_currency)
        borrowings = assets.get('borrowings')
        if borrowings is not None:
            borrowings = {
                **borrowings,
                'display_amount': format_large_number(borrowings['amount']),
                'display_ratio': f"{borrowings['amount'] / assets['total_assets']:.2%}",
            }
        result['sec_assets'] = {
            **assets,
            'borrowings': borrowings,
            'lease_balances': {
                key: {**value, 'display_amount': format_large_number(value.get('amount'))}
                for key, value in assets.get('lease_balances', {}).items()
            },
            'total_debt': {
                **(assets.get('total_debt') or {}),
                'display_amount': balance_metrics['latest']['total_debt'],
                'display_assets_to_debt': balance_metrics['latest']['assets_to_debt'],
            },
            'display': {
                field: format_large_number(assets[field])
                for field in ('total_assets', 'current_assets', 'noncurrent_assets', 'cash_and_equivalents')
            },
        }
    return result
