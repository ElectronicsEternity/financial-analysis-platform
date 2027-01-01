"""Terra filing interpretations with persistent, dependency-aware delta reuse."""
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote
import json
import os
from filelock import FileLock, Timeout
from disclosure_store import DisclosureStore, digest, now
from filing_service import EXTRACTOR_VERSION, latest_filing, extract_narrative, normalized
from sec_service import get_filing_html
from features import filing_insights_enabled, require_filing_insights

MODEL = 'gpt-6.1-terra'
EFFORT = 'medium'
CONFIG_DIR = Path(__file__).parent / 'config'
PROMPT = (CONFIG_DIR / 'disclosure_prompt.txt').read_text(encoding='utf-8')
SCHEMA = json.loads((CONFIG_DIR / 'disclosure_schema.json').read_text(encoding='utf-8'))
CONFIG = digest(dict(model=MODEL, effort=EFFORT, prompt=PROMPT, schema=SCHEMA, extractor=EXTRACTOR_VERSION))
CATEGORIES = ('valuation_earnings', 'growth_profitability', 'cash_debt')


def build_plan(narrative, baseline=None):
    """Use hashes independent of numbering/anchors; preserve linked source context."""
    current = {s['section_id']: s for s in narrative['sections']}
    old = {s['section_id']: s for s in baseline['sections']} if baseline else {}
    by_hash = {s['sha256']: s for s in current.values()}
    remap = {sid: by_hash[s['sha256']]['section_id'] for sid, s in old.items() if s['sha256'] in by_hash}
    old_hashes = {s['sha256'] for s in old.values()}
    changed = {sid for sid, s in current.items() if s['sha256'] not in old_hashes}
    removed = set(old) - set(remap)
    changed_groups = {current[s]['group'] for s in changed}
    changed_groups.update(old[s]['group'] for s in removed)
    retained, affected = [], []
    context = {sid for sid, s in current.items() if s['group'] in changed_groups} - changed
    for original in baseline.get('findings', []) if baseline else []:
        deps = set(original['dependency_section_ids'])
        linked = any(old[d]['group'] in changed_groups for d in deps if d in old)
        if not deps or not deps.issubset(remap) or linked:
            affected.append(original)
            context.update(remap[d] for d in deps if d in remap)
            continue
        finding = deepcopy(original)
        finding['dependency_section_ids'] = [remap[d] for d in original['dependency_section_ids']]
        finding['reused'] = True
        for evidence in finding['evidence']:
            if evidence['section_id'] in remap:
                evidence['section_id'] = remap[evidence['section_id']]
        # Numerical facts can cite historical material; only remap current evidence.
        for number in finding.get('numerical_facts', []):
            if number['section_id'] in remap:
                number['section_id'] = remap[number['section_id']]
        retained.append(finding)
    old_keys = {s['key']: s for s in old.values()}
    previous_ids = {old_keys[current[s]['key']]['section_id'] for s in changed if current[s]['key'] in old_keys}
    previous_ids.update(d for f in affected for d in f['dependency_section_ids'] if d in old)
    sections = [dict(s, role='current_new' if sid in changed else 'current_context') for sid, s in current.items() if sid in changed or sid in context]
    sections += [dict(old[sid], section_id='OLD-' + sid, role='previous_version') for sid in sorted(previous_ids)]
    return dict(sections=sections, retained=retained, changed_count=len(changed), removed_count=len(removed),
                context_count=len(context - changed), retired_findings=len(affected))


def _validate(data, supplied):
    """Reject unsupported citations before saving or rendering model output."""
    import jsonschema
    jsonschema.validate(data, SCHEMA)
    sources = {s['section_id']: s for s in supplied}
    if len(data['findings']) > 25 or len({f['id'] for f in data['findings']}) != len(data['findings']):
        raise ValueError('Invalid finding count or duplicate finding IDs.')
    for finding in data['findings']:
        deps = set(finding['dependency_section_ids'])
        if not deps or not deps.issubset(sources) or any(sources[d]['role'] == 'previous_version' for d in deps):
            raise ValueError('Interpretation has invalid current-source dependencies.')
        if not finding['categories'] or not finding['evidence']:
            raise ValueError('Interpretation is missing categories or evidence.')
        current_citations = set()
        for ev in finding['evidence']:
            source = sources.get(ev['section_id'])
            if not source or not ev['excerpt'].strip() or not any(normalized(ev['excerpt']) in normalized(source[k]) for k in ('heading', 'description')):
                raise ValueError('An interpretation quotation could not be verified in its cited source.')
            if source['role'] != 'previous_version':
                current_citations.add(ev['section_id'])
        if not current_citations or not current_citations.issubset(deps):
            raise ValueError('Interpretation must depend on its cited current evidence.')
        for n in finding['numerical_facts']:
            source = sources.get(n['section_id'])
            # Values are stored as individual source strings, not a computed ratio.
            compact = lambda x: ''.join(x.split())
            if not source or not n['value_text'].strip() or compact(n['value_text']) not in compact(source['heading'] + ' ' + source['description']):
                raise ValueError('A numerical fact could not be matched to its source text.')


def interpret(payload):
    require_filing_insights()
    from openai import OpenAI
    import httpx
    import ssl
    key = os.getenv('OPENAI_API_KEY')
    if not key:
        raise ValueError('OpenAI API key is unavailable.')
    with OpenAI(api_key=key, base_url='https://api.openai.com/v1', timeout=600, max_retries=0,
                http_client=httpx.Client(verify=ssl.create_default_context())) as client:
        response = client.responses.create(model=MODEL, reasoning={'effort': EFFORT}, store=False,
            max_output_tokens=25000, instructions=PROMPT, input=json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
            text={'format': {'type': 'json_schema', 'name': 'filing_interpretation', 'strict': True, 'schema': SCHEMA}})
    raw = response.model_dump(mode='json')
    if response.status != 'completed':
        raise ValueError('The interpretation did not finish. No partial results were published.')
    return json.loads(response.output_text), dict(response_id=response.id, request_id=getattr(response, '_request_id', None),
        model=response.model, usage=raw.get('usage'), raw_response=raw)


class DisclosureService:
    def __init__(self, store=None, model_call=None):
        self.store = store or DisclosureStore()
        self.model_call = model_call or interpret

    def cached(self, ticker):
        if not filing_insights_enabled():
            return None
        return self.store.latest_for_ticker(ticker)

    def check(self, ticker):
        require_filing_insights()
        filing = latest_filing(ticker)
        directory = self.store.company_dir(filing['cik'])
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(directory / '.interpretation.lock'), timeout=0):
                return self.process(filing)
        except Timeout:
            raise ValueError('This company’s filing is already being interpreted. Please check again when it finishes.') from None

    def process(self, filing):
        require_filing_insights()
        cached = self.store.cached(filing, CONFIG)
        if cached:
            return dict(cached, cache_hit=True)
        narrative = self.store.narrative(filing, EXTRACTOR_VERSION)
        if not narrative:
            html = self.store.document(filing)
            if html is None:
                html = get_filing_html(filing['source_url'])
                self.store.save_document(filing, html)
            narrative = extract_narrative(html, filing)
            self.store.save_narrative(narrative)
        baseline = self.store.previous(filing, CONFIG)
        plan = build_plan(narrative, baseline)
        payload = dict(company=filing['company'], form=filing['form'], report_date=filing['report_date'],
            filed=filing['filed'], accession=filing['accession'], mode='update' if baseline else 'first_filing',
            previous_filing=baseline['filing'] if baseline else None, sections=plan['sections'])
        if len(json.dumps(payload, ensure_ascii=False)) > 800000:
            raise ValueError('This filing exceeds the current narrative size limit. No AI request was made; the downloaded report is saved.')
        generated = []
        call = None
        gaps = []
        limits = [narrative['scope'], 'Interpretations are AI-generated. Matching quotations verifies evidence location, not financial accuracy or completeness.']
        if '/A' in filing['form']:
            limits.append('This is an amendment and may contain only part of the original report. The original filing remains separately archived.')
        if any(s['role'] != 'previous_version' for s in plan['sections']) and (plan['changed_count'] or plan['retired_findings']):
            # Persist request before billing; preserve every run, including failures.
            run_id = digest(dict(payload=payload, config=CONFIG, requested_at=now()))
            run_dir = self.store.filing_dir(filing) / 'runs' / run_id
            from sec_storage import _write_json
            _write_json(run_dir / 'request.json', dict(model=MODEL, effort=EFFORT, prompt=PROMPT, schema=SCHEMA, input=payload))
            try:
                result, call = self.model_call(payload)
                _write_json(run_dir / 'response.json', dict(result=result, call=call))
                _validate(result, plan['sections'])
            except Exception as error:
                # No provider error string or credential can leak into storage/UI.
                _write_json(run_dir / 'failure.json', dict(error_type=type(error).__name__, recorded_at=now()))
                raise ValueError('Unable to complete a source-verified interpretation. Saved insights were kept. No automatic AI retry was made.') from None
            for f in result['findings']:
                f = deepcopy(f)
                f.update(id=run_id[:12] + '-' + f['id'], reused=False,
                         interpreted_at=now(), interpretation_filing=filing,
                         historical_sources={s['section_id']: dict(s, filing=baseline['filing']) for s in plan['sections'] if s['role'] == 'previous_version'})
                generated.append(f)
            gaps = result['source_gaps']
            limits.extend(result['limitations'])
        # Reused gaps/limitations remain historical provenance, rather than pretending
        # the model assessed the new filing in an all-unchanged update.
        record = dict(config=CONFIG, model=MODEL, effort=EFFORT, filing=filing, sections=narrative['sections'],
            source_hash=digest(narrative['sections']), findings=plan['retained'] + generated,
            created_at=now(), call=call, previous_accession=baseline['filing']['accession'] if baseline else None,
            changes={k: plan[k] for k in ('changed_count', 'removed_count', 'context_count', 'retired_findings')},
            reused_findings=len(plan['retained']), generated_findings=len(generated), source_gaps=gaps,
            limitations=limits, previous_review_notes=dict(source_gaps=baseline.get('source_gaps', []), limitations=baseline.get('limitations', [])) if baseline else None)
        self.store.save_result(record)
        return dict(record, cache_hit=False)


def present(record):
    if not record:
        return None
    current = {s['section_id']: s for s in record['sections']}
    view = {k: deepcopy(record.get(k)) for k in ('filing', 'model', 'created_at', 'reused_findings', 'generated_findings', 'changes', 'source_gaps', 'limitations', 'cache_hit', 'imported_test')}
    view['categories'] = {key: [] for key in CATEGORIES}
    for original in record['findings']:
        f = deepcopy(original)
        for ev in f['evidence']:
            historical = f.get('historical_sources', {}).get(ev['section_id'])
            source = historical or current.get(ev['section_id'])
            filing = historical['filing'] if historical else record['filing']
            anchor = (source or {}).get('location', {}).get('anchor')
            ev.update(source_url=filing['source_url'] + ('#' + quote(anchor, safe='') if anchor else ''),
                      heading=(source or {}).get('heading', 'Filing excerpt'), filed=filing['filed'], historical=bool(historical))
        for category in f['categories']:
            view['categories'][category].append(f)
    return view


service = DisclosureService()
