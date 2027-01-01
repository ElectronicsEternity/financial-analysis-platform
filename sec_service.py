"""Cached, identified, rate-limited SEC public API access (no API key)."""
from datetime import date
import json
import math
import re
import os
import threading
import time
from sec_storage import SecStore, load_standard_tag
from sec_mapping_service import load_repository
from sec_income_service import select_sec_income
from interest_service import select_annual_combined_interest, select_ttm_interest
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

_STORE = SecStore()
_CACHE = {}
_LOCK = threading.Lock()
_LAST_REQUEST = 0.0


def get_filing_html(url):
    """Share the SEC request budget with JSON calls; only primary archive URLs."""
    global _LAST_REQUEST
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname != 'www.sec.gov' or not parsed.path.startswith('/Archives/edgar/data/') or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError('Invalid SEC filing URL')
    with _LOCK:
        delay = 0.2 - (time.monotonic() - _LAST_REQUEST)
        if delay > 0:
            time.sleep(delay)
        _LAST_REQUEST = time.monotonic()
        agent = os.getenv('SEC_USER_AGENT', 'FinancialAnalysisLocal/1.0 (contact@example.com)')
        with urlopen(Request(url, headers={'User-Agent': agent, 'Accept': 'text/html'}), timeout=45) as response:
            raw = response.read(40_000_001)
            if len(raw) > 40_000_000:
                raise ValueError('SEC primary document exceeds the download limit')
            return raw.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')


def _get_json(url, ttl=21600):
    global _LAST_REQUEST
    with _LOCK:
        cached = _CACHE.get(url)
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        stored = _STORE.load(url, max_age=ttl)
        if stored is not None:
            _CACHE[url] = (stored["retrieved_epoch"], stored["data"])
            return stored["data"]
        delay = 0.2 - (time.monotonic() - _LAST_REQUEST)
        if delay > 0:
            time.sleep(delay)
        agent = os.getenv("SEC_USER_AGENT", "FinancialAnalysisLocal/1.0 (contact@example.com)")
        _LAST_REQUEST = time.monotonic()
        with urlopen(Request(url, headers={"User-Agent": agent, "Accept": "application/json"}), timeout=20) as response:
            data = json.load(response)
        manifest = _STORE.save(url, data)
        _CACHE[url] = (manifest["retrieved_epoch"], data)
        return data


def _company_cik(symbol):
    mapping = _get_json("https://www.sec.gov/files/company_tickers.json", ttl=86400)
    # Yahoo uses hyphens for share classes that SEC lists with periods.
    symbol = symbol.upper().replace("-", ".")
    company = next((r for r in mapping.values() if r["ticker"].upper().replace("-", ".") == symbol), None)
    if company is None:
        raise ValueError("No matching US SEC company record")
    return str(company["cik_str"]).zfill(10)


def get_annual_eps(symbol, as_of, limit=5):
    cik = _company_cik(symbol)
    taxonomy, tag = load_standard_tag("annual_diluted_eps").split(":", 1)
    url = f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/{taxonomy}/{tag}.json"
    data = _get_json(url)
    candidates = []
    for unit, facts in data.get("units", {}).items():
        if unit != "USD/shares":
            continue
        for fact in facts:
            try:
                start, end = date.fromisoformat(fact["start"]), date.fromisoformat(fact["end"])
                filed = date.fromisoformat(fact["filed"])
                if fact.get("form") not in ("10-K", "10-K/A") or filed > as_of or end > as_of:
                    continue
                if not 350 <= (end - start).days + 1 <= 380:
                    continue  # Exclude transition periods, quarters, and YTD EPS.
                candidates.append(dict(fact, source=url, currency="USD"))
            except (KeyError, TypeError, ValueError):
                continue
    latest = {}
    for fact in sorted(candidates, key=lambda f: (f["filed"], f.get("accn", "")), reverse=True):
        latest.setdefault(fact["end"], fact)
    selected = []
    for fact in sorted(latest.values(), key=lambda f: f["end"], reverse=True):
        if selected and fact["end"] >= selected[-1]["start"]:
            continue  # Do not double-count overlapping annual period variants.
        selected.append(fact)
        if len(selected) == limit:
            break
    if selected:
        _STORE.record_mapping(cik, "annual_diluted_eps", taxonomy + ":" + tag, "standard_rule",
                              {"source_url": url, "basis": "Existing annual diluted EPS rule: USD/shares, annual 10-K/10-K/A, complete periods and as-of filing cutoff"}, True)
    return selected


# Field meanings and exact-filing reconciliation recipes live in the repository.
_BALANCE_SHEET_FORMS = {
    "10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A",
    "40-F", "40-F/A", "6-K", "6-K/A",
}


def _select_asset_snapshot(company_facts, as_of, _context=None):
    """Select one balance sheet, keeping the reporting date, filing and currency together."""
    registry = load_repository()
    taxonomies = company_facts.get("facts", {})
    anchors = []
    for taxonomy in registry.taxonomies:
        tags = taxonomies.get(taxonomy, {})
        for currency, observations in tags.get(registry.primary_field(taxonomy, "total_assets"), {}).get("units", {}).items():
            if not re.fullmatch(r"[A-Z]{3}", currency):
                continue
            for fact in observations:
                try:
                    end = date.fromisoformat(fact["end"])
                    filed = date.fromisoformat(fact["filed"])
                    accession = fact["accn"]
                    if ("start" not in fact and end <= filed <= as_of
                            and fact.get("form") in _BALANCE_SHEET_FORMS
                            and re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession)):
                        anchors.append((end, filed, accession, taxonomy, currency))
                except (KeyError, TypeError, ValueError):
                    continue
    if not anchors:
        return None

    if _context is not None:
        if _context not in anchors:
            return None
        latest = _context[:3]
        contexts = {_context[3:]}
    else:
        latest = max(anchor[:3] for anchor in anchors)
        contexts = {anchor[3:] for anchor in anchors if anchor[:3] == latest}
    if len(contexts) != 1:
        return None

    end, filed, accession = latest
    taxonomy, currency = contexts.pop()
    tags = taxonomies[taxonomy]

    def amount(tag):
        matching = tags.get(tag, {}).get("units", {}).get(currency, [])
        values = set()
        for fact in matching:
            if (fact.get("end") == end.isoformat() and fact.get("filed") == filed.isoformat()
                    and fact.get("accn") == accession and "start" not in fact):
                value = fact.get("val")
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    return None
                values.add(value)
        return values.pop() if len(values) == 1 else None

    total = amount(registry.primary_field(taxonomy, "total_assets"))
    if total is None or total == 0:
        return None

    current_tag = registry.primary_field(taxonomy, "current_assets")
    cash_tag = registry.primary_field(taxonomy, "cash_and_equivalents")
    current, cash = amount(current_tag), amount(cash_tag)
    if current is not None and current > total:
        current = None
    if cash is not None and cash > total:
        cash = None

    # Discovery sees only fields actually present in this selected context.
    present = {
        tag for tag, metadata in tags.items()
        if any(fact.get("end") == end.isoformat() and fact.get("filed") == filed.isoformat()
               and fact.get("accn") == accession and "start" not in fact
               for fact in metadata.get("units", {}).get(currency, []))
    }
    debt = registry.resolve(amount, taxonomy,
        (str(company_facts.get("cik", "")).lstrip("0"), accession, end.isoformat()),
        currency, present)
    return {
        "as_of": end.isoformat(),
        "filed": filed.isoformat(),
        "cik": str(company_facts.get("cik", "")).zfill(10),
        "taxonomy": taxonomy,
        "debt_mapping": debt["diagnostics"],
        "total_debt": debt["total_debt"],
        "lease_balances": debt["lease_balances"],
        "currency": currency,
        "accession": accession,
        "total_assets": total,
        "current_assets": current,
        "noncurrent_assets": total - current if current is not None else None,
        "cash_and_equivalents": cash,
        "borrowings": debt["borrowings"],
        "source_url": f"https://www.sec.gov/Archives/edgar/data/{int(company_facts.get('cik') or 0)}/{accession.replace('-', '')}/{accession}-index.htm",
    }


def _select_annual_asset_snapshots(company_facts, as_of, limit=3):
    """Whole annual balance contexts; never sum balance dates or mix filings."""
    registry = load_repository()
    annual_forms = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
    annuals = {}
    for taxonomy in registry.taxonomies:
        tags = company_facts.get("facts", {}).get(taxonomy, {})
        total_tag = registry.primary_field(taxonomy, "total_assets")
        cash_tag = registry.primary_field(taxonomy, "cash_and_equivalents")
        equity_tag = 'LiabilitiesAndStockholdersEquity' if taxonomy == 'us-gaap' else 'EquityAndLiabilities'
        ocf_tag = 'NetCashProvidedByUsedInOperatingActivities' if taxonomy == 'us-gaap' else 'CashFlowsFromUsedInOperatingActivities'
        for currency, facts in tags.get(total_tag, {}).get('units', {}).items():
            if not re.fullmatch(r'[A-Z]{3}', currency):
                continue
            year_ends = set()
            for f in tags.get(ocf_tag, {}).get('units', {}).get(currency, []):
                try:
                    a, b, filed = (date.fromisoformat(f[k]) for k in ('start', 'end', 'filed'))
                    if f.get('form') in annual_forms and a <= b <= filed <= as_of and 350 <= (b-a).days+1 <= 380:
                        year_ends.add((f['end'], f['filed'], f['accn']))
                except (KeyError, TypeError, ValueError):
                    continue
            for f in facts:
                try:
                    end, filed = (date.fromisoformat(f[k]) for k in ('end', 'filed'))
                    if ('start' in f or f.get('form') not in annual_forms or not end <= filed <= as_of
                            or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', f.get('accn', ''))):
                        continue
                    if year_ends and (f['end'], f['filed'], f['accn']) not in year_ends:
                        continue
                    context = (end, filed, f['accn'], taxonomy, currency)
                    def rows_for(tag):
                        return [r for r in tags.get(tag, {}).get('units', {}).get(currency, [])
                                if r.get('end') == f['end'] and r.get('filed') == f['filed']
                                and r.get('accn') == f['accn'] and 'start' not in r]
                    # An annual report can repeat an older asset total in a
                    # summary without a complete balance sheet. Prefer a whole
                    # annual balance context, using all its figures together.
                    full = bool(rows_for(cash_tag) and any(r.get('val') == f.get('val') for r in rows_for(equity_tag)))
                    rank = (full, filed, f['accn'])
                    key = (end, taxonomy, currency)
                    if key not in annuals or rank > annuals[key][0]:
                        annuals[key] = (rank, context)
                except (KeyError, TypeError, ValueError):
                    continue
    output = []
    for end in sorted({k[0] for k in annuals}, reverse=True):
        choices = [v[1] for k, v in annuals.items() if k[0] == end]
        if len(choices) != 1:
            continue
        snapshot = _select_asset_snapshot(company_facts, as_of, _context=choices[0])
        if snapshot is not None:
            snapshot['period_label'] = 'Annual'
            output.append(snapshot)
        if len(output) == limit:
            break
    return output


def get_asset_snapshot(symbol, as_of, *, include_income=False):
    """Read standard SEC balance-sheet data without mixing in other providers."""
    cik = _company_cik(symbol)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    try:
        data = _get_json(url, ttl=86400)
    except OSError:
        cached = _STORE.load(url)
        if cached is None:
            return None
        data = cached["data"]
    if str(data.get("cik", "")).zfill(10) != cik:
        return None
    income = select_sec_income(data, as_of) if include_income else None
    try:
        snapshot = _select_asset_snapshot(data, as_of)
    except ValueError:
        if not include_income:
            raise
        snapshot = None
    if snapshot is not None:
        # Keep two earlier reporting dates for trends in the three displayed years.
        snapshot["annual_balances"] = _select_annual_asset_snapshots(data, as_of, limit=5)
        diagnostics = snapshot.get("debt_mapping", {})
        try:
            _STORE.record_balance_mapping_review(cik, snapshot, url)
        except (OSError, ValueError):
            # An unavailable review log must not discard otherwise valid balances.
            diagnostics["review_log_unavailable"] = True
        snapshot["annual_combined_interest"] = select_annual_combined_interest(data, as_of)
        snapshot["ttm_interest"] = select_ttm_interest(data, as_of)
        accession = snapshot["accession"]
        directory = accession.replace("-", "")
        snapshot["source_url"] = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{directory}/{accession}-index.htm"
    if include_income and income is not None:
        if snapshot is None:
            snapshot = {}
        snapshot["income_statements"] = income
    return snapshot
