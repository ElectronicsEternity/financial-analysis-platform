"""Durable filing originals, extracted sections and versioned interpretations."""
from pathlib import Path
from hashlib import sha256
from datetime import datetime, timezone
import json
import os
from sec_storage import _write_json, _safe_name


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


class DisclosureStore:
    def __init__(self, root=None):
        self.root = Path(root or os.getenv('FINANCIAL_DATA_DIR') or Path(__file__).parent / 'data').resolve() / 'disclosures'

    def company_dir(self, cik):
        return self.root / 'companies' / _safe_name(cik)

    def filing_dir(self, filing):
        return self.company_dir(filing['cik']) / _safe_name(filing['accession'])

    def read(self, path):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    def save_document(self, filing, html):
        # Atomic, immutable per accession; a manifest records the exact downloaded bytes.
        directory = self.filing_dir(filing)
        data = html.encode('utf-8')
        _write_json(directory / 'document.json', dict(filing=filing, sha256=sha256(data).hexdigest(), html=html, retrieved_at=now()))

    def document(self, filing):
        record = self.read(self.filing_dir(filing) / 'document.json')
        if record and record.get('sha256') == sha256(record.get('html', '').encode('utf-8')).hexdigest():
            return record['html']

    def save_narrative(self, narrative):
        _write_json(self.filing_dir(narrative['filing']) / ('sections-' + _safe_name(narrative['extractor_version']) + '.json'), narrative)

    def narrative(self, filing, version):
        return self.read(self.filing_dir(filing) / ('sections-' + _safe_name(version) + '.json'))

    def record_path(self, filing, config):
        return self.filing_dir(filing) / 'interpretations' / (_safe_name(config) + '.json')

    def cached(self, filing, config):
        record = self.read(self.record_path(filing, config))
        return record if record and record.get('config') == config else None

    def save_result(self, record):
        path = self.record_path(record['filing'], record['config'])
        _write_json(path, record)
        # Path assembled from validated identifiers, never a user-supplied filesystem path.
        _write_json(self.root / 'tickers' / (digest(record['filing']['ticker'].upper()) + '.json'),
                    dict(cik=record['filing']['cik'], accession=record['filing']['accession'], config=record['config']))

    def latest_for_ticker(self, ticker):
        pointer = self.read(self.root / 'tickers' / (digest(ticker.upper()) + '.json'))
        if pointer:
            return self.cached(pointer, pointer['config'])

    def previous(self, filing, config):
        results = []
        family = filing['form'].replace('/A', '')
        for path in self.company_dir(filing['cik']).glob('*/interpretations/' + _safe_name(config) + '.json'):
            record = self.read(path)
            if not record or record.get('config') != config:
                continue
            other = record['filing']
            if other['form'].replace('/A', '') != family or other['accession'] == filing['accession']:
                continue
            if (other['report_date'], other['filed'], other['accession']) < (filing['report_date'], filing['filed'], filing['accession']):
                results.append(record)
        return max(results, key=lambda r: (r['filing']['report_date'], r['filing']['filed'], r['filing']['accession'])) if results else None
