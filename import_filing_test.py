"""Explicitly migrate an already reviewed Terra experiment without another AI call."""
from copy import deepcopy
from pathlib import Path
import argparse
import json
from disclosure_store import digest, now
from filing_service import extract_narrative, normalized
from disclosure_service import service, CONFIG, MODEL, EFFORT, _validate
from sec_storage import _write_json


def import_test(directory, html_path, ticker, cik):
    directory = Path(directory)
    request = json.loads((directory / 'request.json').read_text(encoding='utf-8'))
    result = json.loads((directory / 'response-text.json').read_text(encoding='utf-8'))
    usage = json.loads((directory / 'usage-and-cost.json').read_text(encoding='utf-8'))
    original = json.loads((directory / 'input-sections.json').read_text(encoding='utf-8'))
    if usage['returned_model'] != MODEL or usage['status'] != 'completed' or request['reasoning']['effort'] != EFFORT:
        raise ValueError('Only a completed Terra Medium test can be migrated.')
    filing = dict(company=original['company'], cik=str(int(cik)).zfill(10), ticker=ticker.upper(),
                  form=original['form'], accession=original['accession'], report_date=original['financial_year_end'],
                  filed=original['filed'], source_url=original['source_url'])
    expected = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{filing['accession'].replace('-', '')}/"
    if not filing['source_url'].startswith(expected):
        raise ValueError('The saved source does not match the filing identifiers.')
    existing = service.store.cached(filing, CONFIG)
    if existing:
        return existing
    html = Path(html_path).read_text(encoding='utf-8')
    narrative = extract_narrative(html, filing)
    pair = lambda s: (normalized(s['heading']), normalized(s['description']))
    current = {pair(s): s for s in narrative['sections']}
    remap = {s['section_id']: current[pair(s)]['section_id'] for s in original['sections'] if pair(s) in current}
    sources = {s['section_id']: s for s in narrative['sections']}
    imported = deepcopy(result)
    for f in imported['findings']:
        refs = {e['section_id'] for e in f['evidence']} | {n['section_id'] for n in f['numerical_facts']}
        if not refs.issubset(remap):
            raise ValueError('An imported source section could not be reconciled to the original HTML.')
        for e in f['evidence']:
            e['section_id'] = remap[e['section_id']]
        for n in f['numerical_facts']:
            n['section_id'] = remap[n['section_id']]
        groups = {sources[remap[r]]['group'] for r in refs}
        # Old tests had no declared dependencies. Conservatively include whole
        # cited structural groups during this explicit migration, never infer keywords.
        f['dependency_section_ids'] = [s['section_id'] for s in narrative['sections'] if s['group'] in groups]
    _validate(imported, [dict(s, role='current_new') for s in narrative['sections']])
    for f in imported['findings']:
        f.update(id='imported-' + f['id'], interpreted_at=usage['finished_at_utc'],
                 interpretation_filing=filing, reused=False, historical_sources={})
    provenance = dict(kind='explicit_reviewed_test_migration', generation_configuration=digest(request),
                      accepted_pipeline_configuration=CONFIG, original_usage=usage,
                      note='Generated with the archived test prompt/schema, not the current dependency-aware prompt. Dependency metadata was conservatively added locally; no new AI request.')
    record = dict(config=CONFIG, model=MODEL, effort=EFFORT, filing=filing, sections=narrative['sections'],
                  source_hash=digest(narrative['sections']), findings=imported['findings'],
                  created_at=usage['finished_at_utc'], call=usage, previous_accession=None,
                  changes=dict(changed_count=len(narrative['sections']), removed_count=0, context_count=0, retired_findings=0),
                  reused_findings=0, generated_findings=len(imported['findings']), source_gaps=result['source_gaps'],
                  limitations=[narrative['scope'], provenance['note']] + result['limitations'],
                  imported_test=True, migration=provenance)
    service.store.save_document(filing, html)
    service.store.save_narrative(narrative)
    archive = service.store.filing_dir(filing) / 'runs' / 'imported-test'
    _write_json(archive / 'request.json', request)
    _write_json(archive / 'response.json', json.loads((directory / 'response-raw.json').read_text(encoding='utf-8')))
    _write_json(archive / 'migration.json', provenance)
    service.store.save_result(record)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('html')
    parser.add_argument('--ticker', required=True)
    parser.add_argument('--cik', required=True)
    args = parser.parse_args()
    record = import_test(args.directory, args.html, args.ticker, args.cik)
    print(f"Reused {len(record['findings'])} saved Terra findings. No API request made.")
