# Financial Analysis Platform

A Python/Flask application for comparative equity research. The project combines reported financial statements, market data and deterministic calculations in a browser-based interface, with optional AI-assisted questions and filing insights.

This is a standalone public portfolio snapshot of an actively developed local project. It is a work in progress, not a hosted service or production investment tool.

## What it demonstrates

- **Python engineering:** modular services for data ingestion, normalization, calculations, caching and presentation.
- **SEC financial data:** Company Facts and filing retrieval, reporting-period alignment, annual and trailing-twelve-month calculations, and source provenance.
- **Financial analysis:** operating margins, revenue and EPS growth, free cash flow trends, liquidity ratios and historical P/E using split-aligned EPS; missing or inconsistent inputs remain unavailable rather than being silently estimated.
- **Market data:** Marketstack quote integration, local Yahoo Finance fallback, quota-aware retries and persistent caching.
- **AI integration:** explicit follow-up questions grounded in analysis data and optional, disabled-by-default filing interpretation using structured prompts and a JSON schema.
- **Frontend and quality:** Flask/Jinja templates, JavaScript sorting/filtering and company detail tabs, plus unit and integration tests with mocked providers and public SEC fixtures.

## Getting started

Requires Python 3, pip and internet access to the selected data providers.

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env  # Windows: copy .env.example .env
python app.py
```

Open http://127.0.0.1:5000 and enter public-company tickers (for example AAPL, MSFT, NVDA).

Set `SEC_USER_AGENT` in your local .env to your application name and contact email. OpenAI and Marketstack keys are optional; supply your own to enable those features. The local launcher enables Yahoo quote/income fallback. Never commit real keys or .env files.

### Important snapshot limitations

The original project uses a separately maintained, reviewed SEC field registry to classify asset and debt concepts. That local registry is **not included** in this snapshot. To enable the complete SEC balance/debt calculations, supply your own compatible `runtime_registry.json` in the directory indicated by `SEC_FIELD_REPOSITORY` (or the portable default `data/sec_field_repository/`). Without it, the app continues with available income, valuation, market and cash-flow data; registry-dependent balance/debt values may be unavailable. No private registry or issuer-specific review data has been invented or copied. Filing insights are disabled by default. Some provider data requires live access and may be missing or delayed.

## Architecture

| Area | Modules |
| --- | --- |
| Web application | `app.py`, `templates/`, `static/` |
| Data access and caching | `sec_service.py`, `sec_storage.py`, `marketstack_service.py`, `yahoo_transport.py` |
| Financial analysis | `stock_service.py`, `margin_service.py`, `cash_generation_service.py`, `pe_service.py`, `balance_history_service.py`, `interest_service.py` |
| SEC mappings | `sec_mapping_service.py`, `sec_debt_rules.py`, `config/` |
| Optional AI | `ai_service.py`, `disclosure_service.py`, `disclosure_store.py` |
| Verification | `tests/`, public SEC test fixture, manual diagnostics in `test_env/` |

## Tests and documentation

```bash
python -m unittest discover -s tests -v
```

Browser UI checks additionally use Playwright and Node.js. The full original mapping-dependent test suite is retained for transparency; it requires the compatible external registry and reviewed evidence files. Tests exercising those dependencies are not expected to pass in a bare checkout. Manual diagnostics may fetch live data.

**Snapshot verification (January 2027):** Python/JavaScript syntax and JSON validation passed. The Flask home and guide routes returned HTTP 200 with no API key. A self-contained selection of 151 offline tests passed (annual margins/revenue, balance-history presentation, cash flow, disclosures, feature switch, financial tabs, TTM growth, guide, index discovery, margin, Marketstack, AI opt-in, partial-stock handling and Yahoo transport). The complete 226-test run was not green: it reported 3 failures and 42 errors, principally missing registry/evidence, a browser executable unavailable on the test host, and two P/E assertions. These are retained as known development limitations; live provider accuracy and browser automation have not been end-to-end verified in this snapshot.

- [Financial attributes and calculations](docs/FINANCIAL_ATTRIBUTES.md)
- [SEC data storage and caching](docs/SEC_STORAGE.md)
- [Filing insights](docs/FILING_INSIGHTS.md)
- [Development implementation notes](docs/IMPLEMENTATION_NOTES.md)

## Scope and safety

Local development only. Credentials are provided via environment variables; generated runtime caches and outputs are ignored. Public SEC data and synthetic test inputs are included only as needed for the implementation. AI outputs may be inaccurate; check original filings. This project is not financial advice. No open-source license is granted in this snapshot.
