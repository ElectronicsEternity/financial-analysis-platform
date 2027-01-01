# SEC response storage and expanding tag registry

## Where files live

Default base: data/sec under the application directory. Set FINANCIAL_DATA_DIR to override the data base folder.

```
data/sec/
  responses/<resource-name>_<url-hash>/
    latest.json
    snapshots/<UTC-retrieval-time>_<content-hash>.json
  tag_catalog/<taxonomy>/<tag>.json
  company_mappings/<10-digit-CIK>.json
config/financial_tag_registry.json
```

Each snapshot preserves the parsed SEC JSON response without filtering financial facts. This is not a byte-for-byte copy of HTTP transport/compression. The pointer records source URL, UTC retrieval time, age timestamp, snapshot filename and SHA-256 integrity hash. A refreshed response creates a new snapshot and atomically replaces the latest pointer; old snapshots remain available. No automatic retention/deletion policy is enabled.

## Retrieval and freshness

SEC service requests first check memory, then disk, then the network. The existing ticker-map lifetime is 24 hours and EPS/default-response lifetime is six hours. Disk age uses the original retrieval timestamp, so restarting the app does not grant the data another full lifetime. Snapshots with corrupt content or pointers are not reused. A failed refresh preserves saved files but raises the provider error; stale data is not silently presented as current.

To inspect a saved response without requesting SEC again:

```python
from sec_storage import SecStore
store = SecStore()
record = store.load("https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/EarningsPerShareDiluted.json")
if record:
    print(record["source_url"], record["retrieved_at"])
    data = record["data"]
```

`load(url)` intentionally permits an old saved response for explicit historical rechecking. Live calculations call `load(url, max_age=...)`. Older snapshots can be opened directly in the snapshots folder; latest.json identifies their resource/source. File names retain retrieval times. This is a per-process request lock and atomic file replacement, not a multi-process database or distributed cache.

## Tag catalogue versus usable mappings

Every fetched company-concept/company-facts response passing through sec_service._get_json adds its tag metadata to the catalogue. Ticker maps do not contain financial definitions. For each tag, store its label/description versions, first/last observation, company CIKs and source URLs. Repeated company use does not duplicate the same definition. A changed definition adds a preserved version.

Catalogue status is observed. It does not mean approved/accepted for a financial calculation. Company-facts data aggregates standard-taxonomy facts; custom issuer concepts and statement detail may require the actual filing. The catalogue grows only as relevant endpoints are fetched; the app does not crawl all SEC tags in the background.

The shared configuration distinguishes active concepts from candidate tag lists. Annual diluted EPS is active and the existing EPS lookup now reads its tag from configuration. Revenue and operating income are candidates for the next feature; no new revenue-growth calculation or automatic AI call is introduced here. Candidate order is not a blind first-match selection rule.

Company decisions are stored with concept, selected tag, status accepted/rejected, method (standard_rule, ai_with_checks or manual_review), timestamp and evidence. Existing successful EPS lookup records its standard-rule mapping. The recording helper deduplicates identical decisions. An AI-with-checks decision requires source URL, basis and a supporting statement line; callers must supply the result of their checks. This storage helper does not itself call AI or assert that checks were performed correctly. Future revenue lookup must explicitly consume accepted decisions and recheck reporting changes.

## Versioning and credentials

Calculation documentation, shared configuration, storage/service code and tests are in Git. Runtime raw responses, catalogue and per-company evidence are kept on disk and excluded from Git to avoid accumulating large data history. Back up data/sec if it must survive machine loss. Use reviewed configuration changes to promote shared mapping rules into version control.

Only public www.sec.gov/data.sec.gov HTTPS URLs without query parameters or embedded credentials are accepted by this store. API keys and request headers are never saved. This implementation covers SEC; MarketStack is not integrated into the live app and does not yet use this cache. A future MarketStack adapter must keep access keys out of stored URLs.

## Tests

`python -m unittest discover -s tests -v` covers disk reuse after memory reset, expiry refresh, snapshot preservation, integrity failure, failed refresh, tag-definition versions, mapping evidence and existing financial/UI behavior.


## S&P 500 / Nasdaq-100 discovery batch

Run `python collect_index_sec_tags.py --as-of 2026-11-04` from the application folder. The source universe is saved once per run date: the S&P 500 table from Wikipedia (a secondary list, not an official licensed S&P constituent feed) and the Nasdaq-100 quote-list endpoint from Nasdaq. SEC ticker mapping resolves identifiers; known CIKs from the S&P source can fill mapping gaps. Share classes and index overlaps are deduplicated by CIK, so security counts differ from company counts. A universe snapshot is not historical index membership reconstruction.

The collector retrieves SEC company-facts JSON, uses existing disk snapshots while fresh, and stores new raw snapshots. It does not call an LLM. Downloads are serial and use the existing request identification/rate limiting, below the SEC's ten-request-per-second ceiling. Financial data candidates are limited to annual monetary facts filed on or before the requested analysis cutoff; archived raw files can contain later observations and remain unchanged.

Per-company results live under data/sec/discovery/<run-date>/companies. checkpoint.json tracks completed companies, allowing a restart without reprocessing successes. Use `--retry-failures` to retry saved failures. Use `--limit 10` for a small initial sample. Catalogue updates are buffered and flushed every 50 downloads and at completion to reduce redundant disk writes. Raw responses remain available to rebuild catalogue records after interruption.

Reports include universe.json, summary.json, all_tag_definitions.json, candidate_tags.json, exceptions.json and failures.json. Tag presence is only discovery evidence. Broad revenue-name matching deliberately finds some components and historical/replaced tags; these must not be activated as consolidated revenue without statement verification. Six-year paired data coverage and calculation accuracy are different measurements and are not implied by the report's presence counts. Banks, insurers, IFRS reporters and corporate reorganizations can require separate treatment.

Shared candidate discoveries may be added to config/financial_tag_candidates.json and referenced by the registry. They remain observed candidates; the existing app's active EPS rule is unchanged. Unknown mappings are not automatically accepted and no paid AI calls occur during collection.
