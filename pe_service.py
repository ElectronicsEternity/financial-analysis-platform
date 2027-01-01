"""Historical P/E and current P/E using the selected quote and Yahoo EPS."""
from datetime import datetime, timezone
from datetime import timedelta
from annual_trends import add_annual_trends, consecutive_fiscal_years
from sec_service import get_annual_eps
import math

SOURCE = "Yahoo Finance via yfinance"
HISTORY_YEARS = 5
# Two earlier growth rates identify a decline streak in the oldest displayed
# year, and the earlier of those rates requires its own prior EPS.
HISTORY_INPUT_YEARS = HISTORY_YEARS + 3


def number(value):
    try:
        value = float(str(value).replace(",", ""))
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def positive(value):
    value = number(value)
    return value if value is not None and value > 0 else None


def display(value):
    return round(value, 2) if value is not None else "N/A"


def empty_pe_data(now=None):
    now = now or datetime.now(timezone.utc)
    return {
        "trailing_pe": "N/A", "forward_pe": "N/A",
        "trailing_eps": "N/A", "forward_eps": "N/A", "pe_price": "N/A",
        "pe_quote_date": "N/A", "pe_retrieved_at": now.isoformat(timespec="seconds"),
        "pe_source": SOURCE,
        "pe_history": [dict(year="N/A", date="N/A", pe="N/A", eps="N/A", eps_date="N/A", price="N/A", filing="N/A", source="US SEC + Yahoo Finance", split_factor="N/A", raw_eps="N/A", eps_growth="N/A")
                       for _ in range(HISTORY_YEARS)],
        "pe_notes": [],
    }


def get_pe_metrics(ticker, info, now=None, *, market_quote=None):
    """Current quote P/E plus SEC financial-year-end historical valuations."""
    result = empty_pe_data(now)
    notes = result["pe_notes"]
    quote = market_quote or {}
    price = positive(quote.get("current_price"))
    comparable_currency = bool(quote.get("currency") and info.get("currency") == quote["currency"])
    source = quote.get("source", "Marketstack")
    result["pe_source"] = source if source == "Yahoo Finance" else source + " + Yahoo Finance EPS"
    result["pe_quote_date"] = quote.get("date") or "N/A"
    result["pe_price"] = price if price is not None else "N/A"
    for kind in ("trailing", "forward"):
        raw_eps = number(info.get(kind + "Eps"))
        result[kind + "_eps"] = raw_eps if raw_eps is not None else "N/A"
        if price is None or raw_eps is None or raw_eps <= 0:
            notes.append(f"{kind.title()} P/E N/A: positive price and EPS are required.")
        elif not comparable_currency:
            notes.append(f"{kind.title()} P/E N/A: the quote and Yahoo EPS currencies could not be matched.")
        else:
            calculated = price / raw_eps
            if math.isfinite(calculated):
                result[kind + "_pe"] = display(calculated)
    notes.append("Forward EPS is Yahoo's forecast; its exact forecast horizon is not independently verified.")
    notes.append("History: latest five SEC-reported financial years, using the latest annual diluted EPS revisions. These are retrospective year-end valuations, not information available to investors on those dates.")
    try:
        as_of = (now or datetime.now(timezone.utc)).date()
        annual = get_annual_eps(ticker.ticker, as_of, limit=HISTORY_INPUT_YEARS)
        if not annual:
            raise ValueError("No usable USD annual diluted EPS in SEC filings")
        # Yahoo Close is split-adjusted, but not dividend-adjusted. Include
        # subsequent splits through today to match the EPS share basis.
        import pandas as pd
        start = pd.Timestamp(min(f["end"] for f in annual)) - pd.Timedelta(days=10)
        prices = ticker.history(start=start.date().isoformat(), end=(as_of + timedelta(days=1)).isoformat(), auto_adjust=False, actions=True)
        if prices.empty or "Stock Splits" not in prices or "Close" not in prices:
            raise ValueError("Price or split history unavailable")
        prices = prices.copy()
        prices.index = pd.to_datetime(prices.index)
        if prices.index.tz is not None:
            prices.index = prices.index.tz_localize(None)
        prices = prices.sort_index()
        splits = prices.loc[prices["Stock Splits"].notna() & (prices["Stock Splits"] != 0), "Stock Splits"]
        if any(positive(v) is None for v in splits):
            raise ValueError("Unusable split factor")
        history = result["pe_history"]
        rows = history + [dict(history[0]) for _ in range(HISTORY_INPUT_YEARS - HISTORY_YEARS)]
        for index, fact in enumerate(annual[:HISTORY_INPUT_YEARS]):
            row = rows[index]
            end = pd.Timestamp(fact["end"])
            row.update(year=end.year, eps_date=fact["end"], filing=fact["filed"], source=fact["source"], raw_eps=display(number(fact["val"])))
            # The requested stock must be quoted in the EPS currency.
            if info.get("currency") != fact["currency"]:
                row["reason"] = "Price and EPS currency unavailable or different"
                continue
            # Latest comparative EPS normally reflects splits before its filing.
            # If a filing is close to a split, adjustment timing is ambiguous:
            # suppress rather than risk applying an adjustment twice.
            filed = pd.Timestamp(fact["filed"])
            if any(abs((d - filed).days) <= 30 for d in splits.index):
                row["reason"] = "Split close to filing date; EPS adjustment basis needs verification"
                continue
            factor = float(splits.loc[splits.index > filed].prod())
            eps = number(fact["val"])
            adjusted_eps = eps / factor if eps is not None else None
            row.update(eps=round(adjusted_eps, 6) if adjusted_eps is not None else "N/A", split_factor=factor,
                       eps_raw=adjusted_eps)
            observations = prices.loc[(prices.index <= end) & (prices.index >= end - pd.Timedelta(days=7))]
            observations = observations.loc[observations["Close"].map(positive).notna()]
            if observations.empty:
                row["reason"] = "No closing price within seven days before financial year-end"
                continue
            observation = observations.iloc[-1]
            price = float(observation["Close"])
            row.update(date=observations.index[-1].date().isoformat(), price=round(price, 4), price_raw=price)
            if adjusted_eps is not None and adjusted_eps > 0:
                ratio = price / adjusted_eps
                if math.isfinite(ratio):
                    row.update(pe=display(ratio), pe_raw=ratio)
            else:
                row["reason"] = "Non-positive or unavailable diluted EPS"
        add_eps_growth(rows)
        add_annual_trends(rows, ("price", "pe", "eps", "eps_growth"), "eps_date")
    except Exception as error:
        notes.append("Financial-year history unavailable (" + type(error).__name__ + "); missing values remain N/A.")
    notes.append("Historical source: US SEC annual diluted EPS + Yahoo split-adjusted Close (not dividend-adjusted Adj Close). EPS is adjusted only for splits after its selected filing; ambiguous split timing is N/A. Unsupported companies/currencies remain N/A.")
    return result


def add_eps_growth(rows):
    """Newest-first annual growth, using unrounded split-adjusted EPS when available."""
    for row in rows:
        row["eps_growth"] = "N/A"
        row["eps_growth_raw"] = None
    for newer, older in zip(rows, rows[1:]):
        current = number(newer.get("eps_raw", newer.get("eps")))
        previous = positive(older.get("eps_raw", older.get("eps")))
        if current is not None and previous is not None and consecutive_fiscal_years(newer.get("eps_date"), older.get("eps_date")):
            growth = (current / previous - 1) * 100
            if math.isfinite(growth):
                newer.update(eps_growth=round(growth, 2), eps_growth_raw=growth)


def pe_prompt_text(result):
    history = "; ".join(
        f"FY ending {r['eps_date']}: P/E {r['pe']}; price {r.get('price', 'N/A')} at {r['date']}; split-aligned annual diluted EPS {r['eps']}; annual EPS growth {r.get('eps_growth', 'N/A')} percent; filing {r.get('filing', 'N/A')}; source {r.get('source', 'N/A')}; status {r.get('reason', 'available')}"
        for r in result.get("pe_history", [])
    )
    return (f"Current trailing P/E: {result.get('trailing_pe', 'N/A')}; forward P/E: {result.get('forward_pe', 'N/A')}; "
            f"Quote price used: {result.get('pe_price', 'N/A')}; TTM EPS: {result.get('trailing_eps', 'N/A')}; forecast EPS: {result.get('forward_eps', 'N/A')}. "
            f"Quote date: {result.get('pe_quote_date', 'N/A')}; retrieved: {result.get('pe_retrieved_at', 'N/A')}; "
            f"source: {result.get('pe_source', SOURCE)}. History: {history}. "
            + " ".join(result.get("pe_notes", [])))


PE_ASSESSMENT = """Explain financial-year-end P/E alongside split-aligned annual EPS changes.
Historical EPS is the annual denominator of the displayed year-end P/E and uses
latest revisions (a retrospective valuation). Current P/E uses Yahoo TTM EPS.
Only compare EPS across verified consistent share bases; identify currency or
split ambiguities and N/A observations. Different firms have different year-ends. EPS growth is year-over-year for consecutive financial years; N/A is not zero. Discuss consistency or acceleration only when successive growth rates are available.
Never infer undervaluation from low P/E alone. Do not treat forward P/E as trailing P/E."""
