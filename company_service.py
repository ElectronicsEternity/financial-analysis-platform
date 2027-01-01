def get_cached_company_name(symbol):
    """Keep an issuer name on failed market-data rows, without another API call."""
    from sec_service import _STORE
    from symbols import normalize_symbol, KNOWN_NAMES
    symbol = normalize_symbol(symbol)
    try:
        cached = _STORE.load('https://www.sec.gov/files/company_tickers.json')
        target = symbol.upper().replace('-', '.')
        for company in (cached or {}).get('data', {}).values():
            if company['ticker'].upper().replace('-', '.') == target:
                return company.get('title') or symbol
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return KNOWN_NAMES.get(symbol, symbol)


def get_company_name(ticker):

    try:

        company_name = (
            ticker.info.get(
                "longName"
            )
        )

        if not company_name:

            company_name = (
                ticker.info.get(
                    "shortName"
                )
            )

        if not company_name:

            company_name = (
                ticker.ticker
            )

        return company_name

    except Exception:

        return ticker.ticker
