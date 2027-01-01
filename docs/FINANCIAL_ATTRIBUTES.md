# Financial attribute interpretations and calculations

This document is the maintained reference for the app. Update it in the same commit as any formula, source, period-selection or mapping change. Report missing/ambiguous data as N/A; do not invent financial values. A ratio is evidence, not a buy/sell instruction.

## Implemented attributes

| Attribute | Interpretation and calculation | Inputs / current source | Period / important behavior |
|---|---|---|---|
| Current price | Latest returned price, rounded to 2 decimals | Marketstack intraday when available, otherwise its latest close. The local app can use Yahoo Finance when the Marketstack quote is unavailable. | The quote date and source appear on hover. Missing prices show N/A. |
| 52-week high | Highest session price in the last 52 weeks, adjusted for splits | Marketstack daily highs and available newer intraday highs. The local app can use the Yahoo Finance high when the Marketstack quote is unavailable. | Marketstack uses raw trading highs on a common share basis and excludes dividend adjustments. |
| Difference from high | (current price - high) / high x 100 | Calculated locally from the selected provider's price and high | A negative number means the price is below its high. Missing or invalid inputs show N/A. |
| Current assets / liabilities | Latest reported balance-sheet totals | Yahoo annual balance sheet | Preserve the same statement date. Inventory and receivables are not immediately available cash. |
| Current ratio | Current assets / current liabilities | Yahoo balance sheet | Basic short-term liquidity, not long-term debt capacity. Existing zero-liability fallback returns zero; missing inputs return N/A. |
| Operating income | Operating profit amount before financing/tax under the selected source definition | SEC income statements with local Yahoo Finance fallback | Only Operating Income and Operating Income As Reported are accepted. No EBIT, pretax, net-income or normalized-income substitution. Actual selected label is retained. |
| Total revenue | Latest-period revenue denominator | SEC income statements with local Yahoo Finance fallback | Accept total/revenue/operating/net-revenue labels; Net Interest Income alone is excluded. No historical revenue-growth series is currently integrated. |
| Operating margin | Operating income / revenue × 100 | Above two inputs | Require four latest distinct, consecutive quarter ends (70–110 days apart), finite income and positive revenue for each matching quarter; sort dates explicitly. Otherwise the main comparison shows N/A; no annual fallback is used. No partial-period mixing or skipping missing observations. Zero/negative revenue and unavailable inputs => N/A. Preserve negative operating profit. Hover shows labels, TTM/Annual and period end. Badges: >15% green, 7–15% inclusive yellow, <7% red; N/A neutral. Overall Check retains its existing >=15% threshold, independently of badge color. |
| Free cash flow (FCF) | Cash after capital expenditure; current service reads provider Free Cash Flow directly | Yahoo annual cash-flow statement | Latest three annual observations. Legacy result keys remain fcf_2025/2024/2023 for compatibility; the side panel receives actual FCF year labels, and extra comparison columns use Latest/Prior/Earlier FCF rather than fixed years. |
| FCF trend | Existing rule: latest FCF > prior FCF OR prior FCF > oldest FCF => GOOD | Three annual Yahoo FCF values | This does NOT require improvement in both intervals, positive FCF, or sustainable cash generation. Any change to this screening rule must be explicit. |
| Overall Check | GOOD when current ratio >= 1 AND operating margin >= 15% AND FCF trend == GOOD | Existing screening fields | This is an app screening rule, not a validated investment recommendation. P/E and EPS growth do not affect this rule. |
| Current trailing P/E | Current price divided by actual trailing-12-month diluted EPS | Displayed price and Yahoo trailingEps | Require a positive price and EPS in the same currency. |
| Current forward P/E | Current price divided by forecast EPS | Displayed price and Yahoo forwardEps | Uses the same checks as trailing P/E. The exact forecast horizon is not independently verified. |
| Annual diluted EPS | Reported annual earnings per diluted share | SEC us-gaap:EarningsPerShareDiluted in USD/shares | Full annual 10-K/10-K/A periods lasting 350–380 days; latest filing revision available at analysis cutoff. No quarter/YTD substitution. |
| Historical annual P/E | Financial year-end price / that year's split-aligned annual diluted EPS | SEC EPS + Yahoo Close | Latest five available full financial years. Use last available positive Close on/before actual year-end, at most seven days earlier. Different companies have different year-ends. These are retrospective valuations using latest revisions, not what was knowable on the historical trading date. |
| Stock-split alignment | Match historical price and EPS share bases | Yahoo Stock Splits + SEC EPS filing date | Yahoo Close with auto_adjust=False already reflects splits; Adj Close can include dividend adjustments and is not used. Divide EPS only by split factors occurring after its selected filing. Filings within 30 days of a split are treated as ambiguous => N/A. This heuristic needs issuer-note review for unusual cases. |
| EPS growth | (current annual EPS / prior annual EPS - 1) × 100 | Same split-aligned SEC annual EPS | Retrieve six periods to show growth for five displayed years. Compare successive year-end dates 350–380 days apart. Non-positive/missing prior EPS => N/A; negative current EPS against positive prior EPS can produce declines below -100%. Compute from unrounded values, display two decimals. |

## Planned attributes (not integrated)

- Revenue growth and operating-profit growth are priority 1: annual consolidated company totals, same financial periods/currency, six periods for five growth comparisons. Revenue candidates are not a universal first-match fallback order. Never substitute segment revenue, pretax income or net income for consolidated operating income.
- Cash conversion is priority 2: operating cash flow / net income for matching periods. Non-positive net income requires different presentation, not a normal positive-quality ratio.
- Debt resilience is priority 3: net debt / EBITDA plus interest coverage and repayment context. Define all debt/cash/EBITDA components before implementation. Non-positive EBITDA makes a normal leverage multiple unsuitable.
- Free cash flow yield is deferred: matching TTM FCF / current market capitalization × 100.
- ROIC remains experimental. Current experiment uses NOPAT estimate = operating income × (1 - tax expense / pretax income); invested capital = equity + interest-bearing debt - cash; ROIC = NOPAT / average beginning/end invested capital × 100. Operating leases/investments are excluded under the experiment's documented policy; finance leases are included. It is not an SEC-prescribed or company-reported formula. Financial intermediaries are unsuitable.
- Commercial paper policy: include separately reported commercial paper as debt; do not invent a missing amount, and do not double-count an aggregate that explicitly includes it. Apple's balance sheet confirmed its commercial paper is separate from term debt. General taxonomy descriptions alone did not resolve this issuer-specific question.

## Shared interpretation and mapping rules

1. Retain currency/unit, start/end dates, filing date, accession and source. A tag name alone is not proof of the right value.
2. Annual totals, quarterly values, year-to-date amounts and TTM calculations are different. Use actual dates rather than assuming December year-ends.
3. Latest revisions are preferred for the historical EPS/P/E work, as requested. Historical reports can therefore change after a later filing.
4. Distinguish consolidated totals from segments and geographic/product breakdowns. Do not add a total and its components.
5. For unfamiliar fields, AI may make a yes/no classification using the tag, definition, company context and statement excerpt, with a supporting line. Python checks units, period and numeric match. Preserve the decision and evidence for reuse. No certified analyst or model guarantees perfect accuracy.
6. An observed tag is not automatically a usable mapping. Similar labels do not establish equivalence. Conflicting candidates remain unresolved until supported by the statement.
7. Missing facts do not imply zero. Current legacy zero fallbacks above are recorded explicitly rather than represented as desirable behavior.
8. Compare business peers with consistent definitions. Low P/E alone does not establish value; high ROIC alone does not justify a stock purchase.

## Documentation and registry maintenance

- Shared definitions/rules live in config/financial_tag_registry.json and are version-controlled.
- Observed tags, source snapshots and company mapping decisions live under data/sec and persist locally; see SEC_STORAGE.md.
- Each new metric should document formula, meaning, tags, period/unit rules, restatement/split handling, missing-value behavior, evidence and tests.
- The selected company side panel now contains Valuation & earnings, Growth and Cash & debt views. Current Forward P/E appears once in Valuation; the duplicate main-table column and Five-year P/E history column are removed. Growth history remains unimplemented; its tab shows existing latest-period figures only.


## Displayed valuation inputs

The side panel shows historical financial year-end, matching Yahoo Close, P/E, SEC annual diluted EPS and EPS growth. The actual price date is available on hover. A separate current table shows the quote price retained from the same response used by the P/E service, actual TTM EPS or forecast EPS, and the corresponding P/E. Input EPS is retained at provider precision and displayed with up to six significant digits; calculation rules remain unchanged. Invalid/negative EPS may be displayed as an input while P/E remains N/A. Historical closing prices and annual EPS are split-aligned, not dividend-adjusted.


## User-facing explanation page

`/how-it-works` presents these implemented calculations, inputs, sources, examples and known limitations in the application. Its text must remain aligned with this reference and the services. The page explicitly documents the current FCF OR rule, the 15% badge/Overall Check boundary, legacy zero handling, and the difference between historical SEC EPS and current Yahoo data. ROIC, leverage, interest coverage, cash conversion, revenue-growth history and FCF yield remain marked planned/experimental.


## Revenue and profit comparison

Growth shows one comparison table with columns for period, revenue, operating income and net income. Header tooltips retain their plain-language definitions. The first row is TTM, followed by the latest three available annual income statement dates. Operating margin remains in the main comparison and EPS remains in Valuation.

TTM uses quarterly values from SEC filings and requires four distinct consecutive quarter ends (70-110 days apart). Each metric requires all four finite values; missing net income does not suppress valid revenue or operating income. Revenue must be nonnegative, and operating margin additionally requires strictly positive revenue in every quarter. Negative/zero operating income and net income remain valid. Only the reported Net Income label is accepted for net income; normalized, pretax, EBITDA and operating-income values are never substituted. Each metric uses the exact same selected four columns. Missing quarterly observations are never filled from annual or older quarterly data. Quarterly failures do not trigger an annual fallback. The main comparison also guards against displaying cached annual margin as TTM and excludes it from ticker indicators. Overall Check is N/A when TTM margin is unavailable.

Annual history reads the latest three annual SEC periods and independently preserves each valid amount for its own date. Missing amounts remain N/A and missing years are not invented. Annual date alignment reuses already collected SEC annual EPS dates; no extra API calls are introduced. Filing insights remain disabled.

For local Yahoo Finance fallback, the provider may normalize statement dates to calendar month-end for companies on 52/53-week calendars. The app reuses the already collected SEC annual EPS dates to align a date only when one unique annual period falls within seven days; this makes no extra SEC request. Without that unambiguous match, the UI shows the statement year and explains the provider date on hover rather than claiming an exact financial-year-end day. Fallback amounts remain Yahoo annual figures. SEC amounts use their filing period dates directly.


## Cash generation and investment

Cash & debt compares operating cash flow, cash capital expenditure, free cash flow remaining and capital expenditure / operating cash flow in one table, above the existing reported annual FCF history. The statement currency applies to all amounts. Plain-language definitions appear on the column headings.

Sources are Yahoo Finance annual and quarterly cash-flow statements. Annual data reuses the statement already loaded for the existing FCF trend; quarterly cash-flow retrieval is isolated so failure does not hide annual history. TTM requires the latest four distinct consecutive quarter ends, 70-110 days apart, with finite input values in every selected column. It never skips a missing latest value, fills from annual amounts or substitutes reported FCF. Annual rows select the latest three available annual statement columns and preserve each date even when an input is missing. Missing years are not fabricated. Annual labels show the provider statement year; the actual provider date is available on hover and is not presented as an independently confirmed fiscal day.

Operating cash flow accepts Operating Cash Flow and legacy Total Cash From Operating Activities. Cash CapEx accepts Capital Expenditure only; total investing cash flow, acquisitions and noncash additions are not substitutes. Consistently negative provider CapEx values are negated into positive spending; consistently positive values are accepted as positive spending. An ambiguous mixed-sign TTM series remains unavailable rather than taking absolute values of inflows. Zero CapEx is valid. Missing/invalid CapEx does not hide valid operating cash flow, and missing/invalid operating cash flow does not hide valid CapEx. Calculations require both inputs from the exact same selected statement columns and use unrounded numbers.

Calculated FCF remaining = operating cash flow - positive cash CapEx. Negative results remain visible. CapEx/OCF = positive cash CapEx / operating cash flow * 100, rounded to two decimals for display when OCF is positive. At zero OCF the ratio says Not meaningful (zero operating cash flow), and below zero it says Outflow. Missing inputs give N/A or N/A as appropriate. The new calculated FCF does not overwrite the existing provider-reported Free Cash Flow series or its screening rules. Explicit follow-up question context includes the separately labelled new amounts and periods.


## Automatic summary disabled and removed

The stock-analysis POST handler does not invoke an automatic summary generator. The summary generator and summary panel have been removed. Legacy cached summary text is ignored by the comparison page. Result-store tuples retain an empty summary slot for compatibility. Optional follow-up questions remain user-initiated; neither opening a page nor analyzing stocks sends a summary-model request. Filing narrative processing retains its existing separate switch.


## Annual assets and total debt

The Assets & debt section below Cash flow & liquidity compares the latest three available annual Yahoo balance-sheet dates. Total assets means everything owned or controlled; total debt is the provider's reported Total Debt amount covering current/noncurrent interest-bearing financing obligations, different from total liabilities. Only Total Assets and Total Debt rows are accepted. Partial borrowing lines, total liabilities and overlapping current/noncurrent subtotals are not substituted or added together. Provider classification of financing obligations is retained.

Assets / Debt = Total Assets / Total Debt, using the same annual column and currency; displayed to two decimals as a multiple. Explicit zero debt is preserved and gives Not applicable (zero debt). Missing, negative, nonfinite or ambiguous inputs remain N/A, independently for each amount. Debt greater than assets remains valid. Columns are sorted by actual dates, duplicate/invalid dates or duplicate labels are rejected, and absent years are not fabricated. These are historical annual balance-sheet snapshots; no TTM aggregation or forecast is used. The statement already fetched for the current ratio is reused.

Net debt appears below Identified/Total borrowings, but is explicitly labelled as the latest Yahoo annual balance-sheet date and currency. It is calculated as reported Total Debt minus Cash And Cash Equivalents from the same selected latest column. Both inputs must be finite and nonnegative; cash greater than available total assets is rejected. A negative result means net cash. Missing latest cash or debt never triggers an older-period or partial-SEC-borrowings substitution. The existing SEC snapshot and Cash and cash equivalents display remain unchanged; their filing date may differ, which is why the net-debt row displays its own basis. Hover text explains the formula, classification, date, currency and source. Optional explicit follow-up questions receive the new metrics; automatic summaries remain removed.


## Annual combined interest

The Debt & interest tab has a separate Interest costs table with independent expensed, capitalized and combined interest columns; combined interest is annual expensed interest + annual capitalized interest for matching periods. This is an incurred interest amount, not a balance-sheet liability, cash interest paid or an interest-coverage ratio. It uses the existing K/M/B/T formatter and statement currency.

SEC company facts are reused from the existing assets-snapshot request. Supported tags are us-gaap:InterestExpenseNonoperating or us-gaap:InterestExpense for expense and us-gaap:InterestCostsCapitalized for capitalization. Broad interest-and-debt expense, net interest, cash interest paid and cash capitalized-interest tags are not substituted. Alternative expense tags with inconsistent same-context values are rejected. Both components must be finite, nonnegative, reported in the same currency, annual start/end, filing date and accession; explicit zero is valid, absent data is not zero. Only annual forms with 350-380-day durations are supported. Newer partial or conflicting annual filings remain unavailable instead of borrowing older components. Quarterly/YTD/future-filed values are excluded. Other unsupported reporting taxonomies remain N/A.

The selected SEC annual period must end within seven days of the corresponding Yahoo annual balance-sheet date, with one unambiguous matching currency/period. This accommodates existing 52/53-week date normalization without matching by year alone. Value tooltips retain SEC actual start/end, filing date and source URL. The row tooltip/footer distinguishes year-end balances from full-year interest. Missing SEC snapshot data or missing annual components leave N/A while the remaining financial metrics are retained. No extra interest-only API calls or automatic AI summaries are introduced.


## Five financial-story tabs (current organization)

Sales & profit opens first and contains the revenue/operating-income/net-income comparison and TTM operating margin. Cash & investment contains the cash-generation comparison and reported annual FCF history/trend. Assets & liquidity contains the current ratio, short-term assets/liabilities and SEC total/current/noncurrent assets and cash. Debt & interest contains annual assets/debt coverage and the separately dated SEC borrowing and Yahoo annual net-debt balances. Valuation contains quote/high context, historical/current P/E, EPS and EPS growth. Main-table screening is unchanged. The tab bar fits on one row in the wider desktop panel and wraps on smaller screens without horizontal tab scrolling. It preserves selection between companies and supports arrow/Home/End navigation.

The standalone Interest costs table in Debt & interest replaces the combined-only column in annual assets/debt history. It shows expensed interest, capitalized interest and combined interest independently for TTM and the latest three SEC annual periods, with explicit dates and hover definitions. N/A is used for missing amounts. Annual components retain the existing strict filing/period/currency selection. TTM is calculated independently for each component from four standalone 70-110-day quarterly observations with exact contiguous boundaries and an overall 350-380-day window. Latest filed values are selected per quarter, conflicting labels or overlapping/ambiguous quarters are rejected, and the latest source reporting end is required rather than skipping a missing latest quarter. Full annual or cumulative YTD observations are not relabelled as quarters; these unsupported TTM paths remain N/A. The combined TTM is shown only when both actual starts, ends and currencies match. No extra SEC request or automatic AI work is introduced. The existing separately switchable filing-insight categories remain intact across related sections.
