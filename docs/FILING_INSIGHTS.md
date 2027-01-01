# SEC filing interpretations and local reuse

## Placement and execution
Source-linked disclosure cards appear beneath existing figures in the company panel's Valuation, Growth and Cash & debt tabs. One finding may belong to multiple tabs. No financial table columns or calculations are changed. Opening rows, rendering the comparison and reading the guide perform local cache reads only. The button explicitly checks SEC and, only when needed, calls GPT-6.1 Terra with Medium reasoning. Existing metric summary/follow-up generation remains intact and receives cached disclosure summaries.

## Filing discovery and periods
SEC submissions metadata identifies CIK, accession, filing date, primary document and report period end. Supported primary forms are 10-K, 10-Q, 20-F, 40-F and their /A amendments. 8-K/6-K attachments and incorporated exhibits are not discovered or interpreted automatically. A 40-F primary document may consist mainly of references and then require external documents; insufficient narrative returns unavailable. Choose the most recent reporting-period end, then latest filed version for that period; an amendment to an older year does not replace a newer quarter. Submission metadata is cached for 15 minutes; ticker mapping for 24 hours. Historical submission files are consulted when no supported recent report exists.

Period end is not a financial interval start. The service does not invent a reporting start date; each finding preserves the period explicitly stated in the narrative. A quarter can contain both quarterly and cumulative YTD statements. The prompt prohibits subtracting mismatched periods. An amendment is processed as a separate, potentially partial document, not silently merged as a complete replacement filing.

## Storage
Under FINANCIAL_DATA_DIR (default data/):

- disclosures/companies/CIK/ACCESSION/document.json: downloaded HTML with checksum, exact SEC URL and retrieval time.
- sections-narrative-1.json: headings, prose, stable keys, normalized content hashes, source anchors and excluded-table inventory.
- interpretations/CONFIG_HASH.json: categorized findings, dependencies, explicit periods, provenance, reused/new counts and usage.
- runs/RUN_HASH/: exact prompt/schema/input, raw result/usage and failures. No API key is stored.
- disclosures/tickers/HASH.json: latest successful interpretation pointer; usable after app restarts.
- .interpretation.lock: per-company process lock prevents concurrent duplicate generation.

All files are written atomically; original filings and different accessions/configurations remain archived. data/ is excluded from GitHub. Existing SEC JSON snapshots and tag registries remain unchanged. A changed model, reasoning effort, prompt, output schema or extractor creates a different configuration fingerprint and requires a fresh baseline rather than silently reusing incompatible output. Failure does not replace the latest successful result. SDK retries are disabled; a manual subsequent button click can retry a failed update. A process interrupted after sending a paid request but before saving its result may require manual reconciliation before retrying.

## Incremental updates
First report: send all structurally extracted narrative, including business, risks, MD&A and notes; no keyword-based topic selection. Numeric statements/schedules, hidden XBRL, indexes and external exhibits are excluded. Narrative extraction is heuristic, not a completeness guarantee. The request has an 800,000-character cap; oversized reports are saved and reported unavailable rather than silently truncated or automatically split into multiple paid calls.

Same accession/configuration: return saved interpretation, no download and no OpenAI call. New accession of the same form family: compare normalized heading/prose/group hashes independently of section numbering and source anchors. Entirely unchanged narrative requires no model call. Unchanged findings are reused only while their declared current dependencies match and their structural group is untouched. Preserve their original interpretation-period provenance and remap citations to current source locations.

Changed/new sections: send them with previous matching versions and connected unchanged context. The same structural item/note and declared finding dependencies define connections, not a keyword inventory. Retire findings whose dependencies disappeared or whose source group changed, and re-evaluate their remaining current context. Unrelated unchanged sections/findings are not sent. Removed paragraphs are not evidence that obligations or risks ended. Annual and quarterly baselines are separate, so a first report in a new family can require a full narrative review. Across very different filings many sections can change and costs can approach a full review. Dependency/context selection cannot guarantee detection of all semantic connections.

## Evidence, interpretation and cost
The prompt requires at most 25 material nonduplicate findings, exact excerpts, category assignment, actual versus hypothetical distinction, explicit period and inference labeling. Basic schema, source IDs, quotation text and numerical strings are validated before publishing. These checks establish source presence, not correctness of meaning, units, materiality or completeness; a model can miss a disclosure. No adjusted EPS is computed or metric overwritten. Source gaps and limitations are shown with the cards.

Requests, responses and reported token usage are saved for billing reconciliation. Prices/output lengths can change; there is no hardcoded claim of an actual platform charge. Local reuse, rather than provider prompt caching, is what eliminates repeat inference calls. Supported links: [SEC submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

## Verification
Offline unit tests cover persistent reuse, new-accession identical content, changed-versus-context selection, removed dependencies, renumbered citations, invalid evidence, percentages, annual/quarterly isolation, locks, extraction and routes. Browser checks cover category cards, escaping, source links, tab persistence, click-only requests and mobile layout. No paid model request is needed to run tests.

## Existing experiment migration

The reviewed Apple Terra test was explicitly migrated locally with `import_filing_test.py`. This is an accepted data migration, not a claim that the test used the new prompt/schema. Its exact original request/response and source HTML are archived, its source excerpts and numerical facts are revalidated against newly extracted sections, and its generation configuration is retained separately from the accepted pipeline configuration. Since the old schema did not declare dependencies, whole cited structural groups are conservatively assigned locally. Apple can reuse those already-paid findings without another API call. Future prompt/extractor/configuration changes still invalidate this accepted pipeline fingerprint. The migration helper requires an explicit input directory, source HTML, ticker and CIK and is never triggered by a web request.

## Plain-language explanations

The interpretation prompt now addresses readers with no accounting background. Each card explains what happened, why it matters and what remains unclear. Unavoidable financial terms are explained briefly, amounts/periods and uncertainty are preserved, and source quotations are unchanged. A new prompt fingerprint produces a separate interpretation; older saved cards remain available until a newly requested interpretation replaces the ticker's latest pointer. This wording update does not automatically reprocess every cached company.

## Market-data names and certificate trust

Yahoo requests use a curl session whose CA bundle combines Mozilla's roots with this Windows computer's certificates trusted for server authentication. Certificate verification stays enabled. The bundle is generated locally under data/network and is excluded from GitHub. Provider failures now retain a cached SEC issuer name (or the ticker when unknown) and show Data unavailable, rather than replacing the company name with ERROR. Financial values are not invented when a provider is unavailable.

## Processing switch (currently disabled)

`config/features.json` sets `filing_insights_enabled` to false. The optional environment override `FILING_INSIGHTS_ENABLED` accepts true/false (also 1/0, yes/no, on/off). Missing/invalid settings fail closed. To re-enable later, set the JSON value to true and remove or change any false environment override, then restart the app if an environment value changed. No caches are deleted and the switch is not part of the interpretation fingerprint, so re-enabling can reuse the same saved results.

Disabled means all filing-insight cards/buttons are absent, the POST endpoint rejects requests before SEC access, and direct service check/process/interpret calls are blocked before downloads, extraction or OpenAI requests. Cached disclosure text is excluded from newly generated metric summaries and custom-question prompts. Existing SEC-based financial EPS/P/E calculations and other financial/AI features remain available. This switch applies to the filing narrative feature, not all SEC financial-data access.
