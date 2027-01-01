# Implementation notes (development archive)

These historical notes describe development milestones, including features that require a separately reviewed SEC mapping registry. See the repository README for the current public snapshot setup and limitations. No prior Git history is included.


Local Flask application for comparing stocks using Yahoo Finance data, financial ratios, operating margins, free cash flow trends, and optional follow-up questions.

## Setup

1. Create and activate a Python virtual environment.
2. Install dependencies: `pip install -r requirements.txt openai python-dotenv`
3. Copy `.env.example` to `.env` and supply your own values.
4. For Marketstack quotes, set MARKETSTACK_API_KEY in .env or set MARKETSTACK_ENV_FILE to the path of an existing .env containing that key. The app shows the latest close when Marketstack intraday data is unavailable and uses a local-only Yahoo Finance fallback when Marketstack cannot supply a usable quote. Successful Marketstack quote data is saved per ticker under data/marketstack (or FINANCIAL_DATA_DIR/marketstack). Daily history is reused through the same UTC day and intraday data for one hour.
5. Run `python app.py` and open the local address printed by Flask.

The local launcher binds to `127.0.0.1` and enables Yahoo Finance fallback for current price and 52-week high when Marketstack cannot supply a usable quote. Nvesto still serves fresh cached Marketstack quotes first. On a cache miss, it retries Marketstack after the provider's retry time or after one hour if no retry time is supplied. Deploy with the WSGI application `app:app`, which leaves Yahoo quote fallback disabled.

The separate Streamlit explorer in `test_env` additionally needs Streamlit and pandas. The scripts in that folder are manual diagnostics that fetch live data.

## Version history

`v0.1.0` preserves the original application baseline. Make future updates on a branch, commit each meaningful change with a descriptive message, and merge reviewed changes into `main`. Tag milestones with increasing version numbers.

Credentials and generated Python files are excluded from version control. Analysis-page results are temporary and held in memory. SEC API responses and tag records are now persisted on disk. The application currently starts with Flask debug mode enabled for local development.


## P/E valuation

The compact comparison table shows company, percentage difference from the 52-week high, operating margin, current ratio and FCF trend. Select a company to open the side panel with Sales & profit, Cash & investment, Assets & liquidity, Debt & interest and Valuation tabs. Valuation contains the five-year P/E/EPS/growth table, price information on hover and current trailing and Forward P/E shown once. Use Show detailed columns to restore other sortable/filterable fields. The panel stacks below the table on narrower screens.

Historical P/E uses the latest five available annual diluted EPS periods from US SEC 10-K/10-K/A filings, using the latest revision available as of retrieval. Each ratio divides Yahoo's closing price on or immediately before the actual financial year-end by that year's split-aligned diluted EPS. The table shows financial year-end, P/E, EPS and EPS growth. Price date, price and EPS are available on hover; filing references remain in the analysis data. This is retrospective, including revisions published after the historical price date. No current price is used to calculate historical P/E.

Yahoo Close (auto_adjust=False) already reflects stock splits, but not dividend adjustments. SEC EPS is aligned for splits occurring after its selected filing. Filings within 30 days of a split are treated as ambiguous and their ratios remain N/A pending verification. Missing price/split history, non-positive EPS, unsupported currency/company records and unavailable SEC data are N/A; no Yahoo valuation-table fallback is fabricated. US GAAP USD annual EPS is currently supported; foreign/IFRS and transition-period reporting need separate handling.

Current trailing and forward P/E continue to use Yahoo quote price and EPS. Quote ratios are checked against price / EPS; a discrepancy above 2% uses the same-response calculation with a note retained in the analysis data. Non-positive or missing EPS produces N/A. The exact forward-EPS forecast horizon is not independently verified. Existing Overall Check thresholds are unchanged. AI summaries receive fiscal dates, split-aligned EPS, filing provenance and the retrospective valuation policy; low P/E does not automatically mean undervalued.

SEC requests require no API key. A company/ticker map is cached for 24 hours and EPS responses for six hours, with persistent disk snapshots reusable across app restarts. Requests are identified and serialized with at least 0.2 seconds between request starts. Optionally set SEC_USER_AGENT to your application name and contact email in .env. SEC failures preserve existing stock metrics and current P/E.

Run offline tests with `python -m unittest discover -s tests -v`. Tests require the application dependencies, pandas, beautifulsoup4 and Node.js (for JavaScript sorting/filtering checks); SEC and AI calls are mocked. Live verification on Apple, Microsoft and Nvidia returned all five financial-year observations, including Nvidia's 2024 split adjustment.


### EPS growth in historical details

The side panel's Valuation table displays Financial year-end, P/E, EPS (USD) and EPS growth. EPS is the same split-aligned annual diluted EPS used in the historical P/E denominator. Growth is `(current EPS / prior EPS - 1) * 100`, rounded to two decimals and calculated from unrounded inputs. Six annual periods are retrieved to supply growth for all five displayed years where available. Only consecutive financial-year ends (350–380 days apart) are compared. A missing or non-positive prior EPS gives N/A; zero or negative current EPS against a positive prior EPS produces the corresponding decline. Existing P/E hover information is unchanged. AI summaries and follow-up answers receive the annual growth rates.


## Maintained financial rules and SEC storage

- [Financial attribute interpretations and calculations](docs/FINANCIAL_ATTRIBUTES.md): implemented formulas, sources, period selection, known limitations and deferred metrics.
- [SEC storage and mapping lifecycle](docs/SEC_STORAGE.md): persistent snapshots, freshness, retrieval examples, observed tags and evidence-backed company decisions.
- [Shared financial tag registry](config/financial_tag_registry.json): active definitions and candidate mappings, maintained in Git.

SEC API responses are saved automatically under data/sec. Repeated requests reuse fresh files; refreshes preserve previous snapshots. Observed field definitions accumulate as company-concept/company-facts responses are processed. Only the existing EPS calculation currently consumes an active registry rule; unfamiliar revenue mapping/AI automation remains future work.


### Index-wide tag discovery

`python collect_index_sec_tags.py --as-of 2026-11-04` collects S&P 500 plus Nasdaq-100 SEC company facts, deduplicated by company, and resumes from saved checkpoints. No LLM calls are made. See [storage/discovery documentation](docs/SEC_STORAGE.md) for source limitations, reports and candidate-versus-accepted mapping rules.


## Company detail interface

The Company side panel design uses local CSS/JavaScript with no external UI dependencies. Selecting a company preserves the chosen detail tab. Keyboard users can activate company buttons, navigate tabs with arrow/Home/End keys, and close the panel/filter with Escape. Filtering out the selected company selects another visible company; an empty filter result closes the panel. Dark mode is remembered locally. Expanded numeric columns support K/M/B/T magnitudes when sorting/filtering.

Sales & profit uses SEC filings for revenue, operating income and net income in a single table: TTM plus the latest three annual periods, with definitions on the column headings. Each amount is validated independently for the same period; missing values do not hide other available metrics. N/A is displayed when a metric lacks four complete consecutive quarters. Annual values stay in their own labelled rows. EPS remains in Valuation. FCF calculation and screening rules are unchanged.

For real-browser UI checks, install Playwright and provide Microsoft Edge on Windows. The local test tooling used here is under output/ui-test-tools (not an application dependency). Without Playwright, the browser test class is skipped and the other offline tests still run. Browser tests mock AI calls and use fixture data. They check desktop and 1024/390/320px layouts, selection, keyboard tabs, sort/filter behavior, detailed columns, theme persistence, empty states and follow-up submissions. Test screenshots remain local in output/company-panel.


### Operating margin validation

Operating margin uses SEC operating income divided by matching revenue. When a quarterly figure is unavailable, Nvesto can derive it from a full-year or year-to-date total minus the preceding year-to-date amount with the same start, currency and tag. The local launcher can fill missing SEC amounts with Yahoo Finance for a matching period and reporting currency. Yahoo can also supply a complete period when SEC lacks one. A fallback operating margin uses both inputs from the same Yahoo Finance TTM period. Production uses SEC for these metrics and shows N/A when data is unavailable. SEC trends compare figures with the same reporting currency and tag. Four complete consecutive quarters are required for TTM; otherwise N/A is shown in the main comparison, with no annual fallback. Overall Check remains unavailable when the required TTM margin is unavailable. Unavailable inputs or non-positive revenue return N/A; net income, pretax income, EBIT and net interest income are not substitutes. Margin badges match the FCF badge design: green above 15%, yellow from 7% through 15%, red below 7%, and neutral for N/A. Overall Check retains its existing >=15% margin threshold. Re-run Analyze after restarting the app to replace results calculated by earlier versions.


### Valuation hover explanations

Hover over P/E or EPS (USD) in the right-side Valuation table for their plain-language definitions. The current trailing and forward P/E labels also show the P/E explanation. Historical P/E values retain their price-date, closing-price and diluted-EPS hover details. EPS wording: “The company’s business profit divided by its average number of shares. It reflects profit from the business, not money raised by selling shares”

P/E and EPS explanations use a compact 280-pixel tooltip box with wrapped text, viewport-aware positioning, light/dark themes and keyboard focus support. Escape dismisses the explanation first. Existing yearly P/E price details retain their original hover behavior.


### Visible P/E inputs

The historical Valuation table includes the split-adjusted closing share price for each financial year-end; hover for the actual trading date (the last trading day on or before year-end). Current trailing and forward P/E appear in a separate compact table with the same quote price and their respective actual TTM or forecast EPS. Current input EPS precision is preserved instead of rounding to two decimals before display. Missing inputs are N/A. Existing P/E calculation and 2% provider-consistency rules are unchanged. Re-run Analyze to populate the newly retained quote-price field.


## In-app calculation guide

Open **How it works** from the header, or visit `/how-it-works`, for plain-language definitions, required inputs, formulas, examples, reporting-period rules, data sources and limitations. It covers the implemented valuation, earnings, profitability, liquidity, cash-flow and screening features. Planned/experimental metrics are explicitly distinguished from implemented calculations. The comparison token is carried through the guide links so returning keeps the existing analysis data. Opening this page does not fetch financial data or call the AI. Light/dark mode and narrow-screen layouts are supported. Update this page together with `docs/FINANCIAL_ATTRIBUTES.md` whenever metric behavior changes.


## Cached SEC filing insights

The company panel now includes source-linked disclosure cards in Valuation, Growth, and Cash & debt. Click **Load filing insights** or **Check latest filing** to check SEC and interpret new narrative with GPT-6.1 Terra (Medium). Successful interpretations persist locally and are reused without another AI call. No filing interpretation runs automatically when comparing stocks or opening rows.

See [Filing interpretations and caching](docs/FILING_INSIGHTS.md) for supported forms, incremental updates, evidence checks, storage layout, costs and limitations. The explicit follow-up question model remains unchanged; Terra is used for the new filing interpreter.


## Search and comparison controls

The main comparison omits EPS growth, which remains in the Valuation detail table. The Growth tab includes three annual operating margins with actual year-end dates and existing margin colors.

The browser remembers ten recent ticker searches. The ticker input starts blank after page load or refresh; saved searches appear only when focusing or typing in the field. Unsubmitted drafts are not restored. Recent searches appear when focusing or typing in the ticker input; choosing one fills the form without automatically running analysis. Storage remains local to that browser/origin; clearing browser storage removes this history. Text filters support Select all followed by individual exclusions, plus Select none for building a new selection.


## Confirmed symbols and partial availability

This app accepts the confirmed aliases FVRO → FRVO (Fervo Energy), TSMC → TSM, and ASMI → ASMIY (ASM International's U.S. quote). An explicit exchange-qualified symbol such as ASM.AS is left unchanged. Unknown symbols are not guessed.

A company with fewer than three usable consecutive annual FCF values now displays available years and N/A for missing years. Its three-year FCF trend and overall check remain N/A rather than failing the whole stock row or treating missing history as a negative result. Individual profile, balance-sheet and cash-flow retrieval failures preserve remaining metrics. Availability notes explain missing inputs. Complete-history FCF screening retains the existing improvement-in-either-interval rule.

Downloaded SEC documents do not automatically replace Yahoo financial inputs. Historical SEC EPS/P/E remains limited by the existing annual USD/share rules; foreign-currency or unavailable annual data stays N/A. Historical ASM SEC reports from 2014/2015 are not used as current financial statements. Filing interpretation remains disabled.

Overseas companies retain their reported financial-statement currency (e.g. TWD or EUR); Growth and Cash & debt show that currency separately from the share-price quote currency. Ratios use matched inputs, and statement amounts are not silently converted to USD.


The main table replaces Overall Check with a highlight on the ticker alone: green for three good indicators, yellow for two, red for one or none. Good inputs are operating margin above 15% (matching its green badge), current ratio >=1 and FCF trend GOOD. Missing inputs do not count as good; How It Works explains the color rules. Company names and row backgrounds retain their existing styling. The legacy overall_check data field remains for existing AI context; it is no longer a table column.


### Cash generation and investment

Cash & debt includes one comparison table above annual reported FCF history: operating cash flow, cash capital expenditure, calculated free cash flow remaining and capital expenditure / operating cash flow. Header tooltips explain all four. Rows show TTM and the latest three annual cash-flow periods, using the statement currency. TTM sums the latest four consecutive quarters, with no annual fallback, skipped quarters or substitutions from reported FCF. Annual rows independently use each year's own statement column. Cash capital expenditure is shown as positive spending. FCF remaining = operating cash flow - cash capital expenditure; the ratio is displayed as a percentage only when operating cash flow is positive. Zero operating cash flow shows Not meaningful (zero operating cash flow); negative operating cash flow shows Outflow. Available raw amounts and negative calculated FCF remain visible. Missing inputs suppress only the affected metric and calculations requiring it. The existing annual provider-reported FCF history, trend rule and ticker colors are unchanged. Re-run Analyze to populate the new table.


### Automatic AI summary removed

Stock analysis no longer generates an automatic AI summary or makes a summary-model request. The summary panel has been removed, including summaries in older cached comparisons. Explicit follow-up questions remain available after analysis and make an AI request only when submitted. Filing-insight processing retains its separate, currently disabled switch.


### Annual assets, total debt and net debt

The Debt & interest tab shows the latest three available annual SEC balance
contexts. Total debt includes current/noncurrent carrying borrowings and both
finance and operating lease liabilities, counted once. Assets / Debt uses this
same debt definition. Missing or unverified totals remain N/A.

Net debt uses the latest SEC balance, subtracting matching cash and equivalents
from the lease-inclusive total. Dates and currencies remain visible. Negative
net debt is labelled net cash. No Yahoo debt/cash fallback is used. Re-run Analyze
to refresh existing in-memory results.

### Annual combined interest

Debt & interest has a separate Interest costs table showing expensed, capitalized and combined interest. The annual combined amount equals expensed interest plus interest capitalized into assets for the matching complete financial year, not cash interest paid. Values use the existing amount formatter (K/M/B/T). The column reuses the SEC company-facts response already retrieved for the assets snapshot; it adds no standalone interest endpoint requests. Supported US GAAP tags are InterestExpenseNonoperating or InterestExpense, plus InterestCostsCapitalized. Both inputs must share one annual period, filing accession and currency. Missing/conflicting components remain N/A, and missing amounts are never assumed zero. Header/value tooltips explain the formula and annual reporting dates. No interest coverage, debt-percentage or cash-interest-paid column is added.


### Five financial-story tabs

The company panel opens with Sales & profit (revenue, operating income, net income and TTM operating margin), followed by Cash & investment (operating cash flow, cash CapEx, remaining FCF, spending ratio and annual reported FCF), Assets & liquidity (current assets/liabilities, current ratio and the SEC asset/cash snapshot), Debt & interest (annual assets/debt coverage, borrowing balances, net debt and interest costs), and Valuation (share-price context, historical/current P/E, EPS and EPS growth). The narrower desktop company panel leaves more width for the main comparison table; tabs wrap as needed without a horizontal tab scrollbar. Keyboard navigation is supported.

Combined interest has moved out of the assets/debt history table into an Interest costs table with independent Expensed interest, Capitalized interest and Combined interest columns. Rows show TTM and three annual SEC periods. Missing values are N/A; explicit zero remains valid. TTM currently requires four complete consecutive standalone SEC quarterly observations per component, in the same currency and with identical combined-period boundaries. Annual-only and YTD-only figures are not substituted. Annual component values remain visible independently even when a combined amount is unavailable. All calculations reuse the existing SEC company-facts response; opening/changing tabs does not make provider or AI requests. Automatic summaries remain removed.


The company panel uses a narrower desktop column (at least 500px, 38% of the comparison layout), leaving the main comparison table wider. Heading annotations stating TTM and three financial years or Three financial years are removed; row-level TTM/FY dates remain visible. Tabs wrap on narrow screens without horizontal tab scrolling.


## SEC mapping repository integration

The SEC assets/cash/borrowing snapshot now loads field meanings and approved
filing recipes from the central field repository, rather than a hard-coded debt
field list. `config/sec_field_repository.json` points to its generated directory;
`SEC_FIELD_REPOSITORY` can override that directory. The runtime bundle is cached
and reloaded when the file changes. Rebuild the repository after collecting new
fields or editing approved recipes.

Only a recipe with the exact issuer, taxonomy, accession, balance date and
currency can label a borrowing sum as reconciled. Missing components or failed
debt-note checks leave a partial identified balance or N/A. Overlapping
unapproved fields are not added. Finance/operating lease liabilities and combined
debt-and-lease fields remain separately identified; they are not silently added
to borrowing totals. Unknown current-context fields and partial reconciliations
are saved under `data/sec/mapping_reviews`, without approving them for sums.

The repository now drives the SEC snapshot and the annual debt-history/net-debt
paths described below. Price-provider and quote behaviour is independent.
Re-run Analyze to refresh results held in memory; opening an old result does not
recalculate it. The repository is read locally, with no additional API request.


## SEC total debt including leases (26 November 2026)

The live assets/debt history, latest total debt, net debt and Assets / Debt now
use the same SEC definition: current and noncurrent carrying borrowings plus
current and noncurrent finance and operating lease liabilities. A reported
aggregate and its component rows are alternative representations, never added
together. Missing lease amounts are not treated as zero. Totals require verified
borrowing coverage, separate lease coverage and matching filing/date/currency.
For IFRS, the combined IFRS 16 lease total is selected once instead of adding a
finance subtotal to it. Partial identified borrowings remain visible but do not
produce a complete debt/net-debt figure.

Annual history selects the latest three available annual SEC balance contexts,
preferring a complete balance sheet over a repeated assets-only summary. Each
row retains its actual date, filing and currency. Net debt uses the latest SEC
balance, not an older annual column. There is no Yahoo fallback for these debt
metrics. Yahoo remains a separate comparison source for validation. Other
valuation/income/cash-flow provider paths are outside this debt change.

The five-company validation covers Apple, Microsoft, Alphabet, Amazon and Oracle.
Their reviewed current and annual recipes live in the shared field repository.
Amazon's gross principal field is excluded from the verified carrying-debt sum;
separately disclosed short-term facilities are included. Exact-filing recipes
are not automatically extended to later filings. Missing/unverified totals show
N/A. Re-run Analyze after the update; old in-memory comparisons are not rebuilt.
