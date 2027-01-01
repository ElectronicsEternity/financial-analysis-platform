"""SEC primary reports and structural narrative extraction; no AI selection."""
from collections import Counter
from hashlib import sha256
from urllib.parse import quote
from bs4 import BeautifulSoup
import re
from sec_service import _get_json

EXTRACTOR_VERSION = 'narrative-1'
FORMS = {'10-K', '10-Q', '20-F', '40-F', '10-K/A', '10-Q/A', '20-F/A', '40-F/A'}


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip()


def content_hash(section):
    return sha256((normalized(section.get('group', '')) + '\n' + normalized(section['heading']) + '\n' + normalized(section['description'])).encode()).hexdigest()


def latest_filing(symbol):
    mapping = _get_json('https://www.sec.gov/files/company_tickers.json', ttl=86400)
    target = symbol.upper().replace('-', '.')
    company = next((r for r in mapping.values() if r['ticker'].upper().replace('-', '.') == target), None)
    if not company:
        raise ValueError('No matching SEC company record for this ticker.')
    cik = str(company['cik_str']).zfill(10)
    data = _get_json(f'https://data.sec.gov/submissions/CIK{cik}.json', ttl=900)
    recent = data.get('filings', {}).get('recent', {})
    candidates = []
    def collect(columns):
        for i, form in enumerate(columns.get('form', [])):
            if form not in FORMS:
                continue
            try:
                accession = columns['accessionNumber'][i]
                doc = columns['primaryDocument'][i]
                end = columns['reportDate'][i]
                filed = columns['filingDate'][i]
                if not re.fullmatch(r'\d{10}-\d{2}-\d{6}', accession) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', end):
                    continue
                if not doc or '..' in doc or any(c in doc for c in '?\\#') or doc.startswith('/'):
                    continue
                candidates.append(dict(cik=cik, company=data.get('name', company['title']), ticker=symbol,
                    accession=accession, form=form, report_date=end, filed=filed,
                    source_url=f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace("-", "")}/{quote(doc, safe="/")}'))
            except (KeyError, IndexError, TypeError):
                continue
    collect(recent)
    if not candidates:
        # Recent submissions can be dominated by ownership reports for very active filers.
        for older in data.get('filings', {}).get('files', []):
            name = older.get('name', '')
            if not re.fullmatch(r'CIK\d{10}-submissions-\d+\.json', name):
                continue
            collect(_get_json('https://data.sec.gov/submissions/' + name, ttl=86400))
            if candidates:
                break
    if not candidates:
        raise ValueError('No supported annual or quarterly primary report found. 6-K and 8-K exhibits are not interpreted automatically.')
    # An amendment to an older period must not displace a newer quarterly report.
    return max(candidates, key=lambda r: (r['report_date'], r['filed'], r['accession']))


def extract_narrative(html, filing):
    soup = BeautifulSoup(html, 'html.parser')
    for node in list(soup.find_all(['script', 'style', 'noscript', 'ix:header', 'ix:hidden'])):
        node.decompose()
    for node in list(soup.select('[hidden], [style*="display:none"], [style*="display: none"]')):
        if node.parent is not None:
            node.decompose()
    numeric = re.compile(r'^[\s$€£¥(),.%−–—+\-\d]+$')
    excluded = []
    for i, table in enumerate(list(soup.find_all('table'))):
        if table.parent is None:
            continue
        text = normalized(table.get_text(' ', strip=True))
        cells = [normalized(c.get_text(' ', strip=True)) for c in table.find_all(['td', 'th'])]
        cells = [c for c in cells if c]
        numbers = [c for c in cells if re.search(r'\d', c) and numeric.fullmatch(c)]
        index = ('Exhibit Number' in text and 'Exhibit Description' in text) or 'Index to Consolidated Financial Statements' in text or text.startswith('Page Part I Item 1.')
        if not text or index or (len(numbers) >= 5 and len(numbers) / max(len(cells), 1) >= .20):
            excluded.append(dict(table_index=i, reason='index' if index else 'numeric table or empty layout', preview=text[:180]))
            table.decompose()
    blocks = []
    for el in (soup.body or soup).find_all(['div', 'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li']):
        if el.find(['div', 'p', 'table', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']):
            continue
        text = normalized(el.get_text(' ', strip=True))
        if not text or re.fullmatch(r'\d+', text) or re.match(r'^.+?\s*[|｜].*Form (10-K|10-Q)', text):
            continue
        anchor = el.get('id')
        child = el.find(id=True)
        if not anchor and child:
            anchor = child['id']
        if not anchor:
            anchor = next((parent.get('id') for parent in el.parents if parent.get('id')), None)
        styled = [x for x in el.find_all(['span', 'b', 'strong']) if 'font-weight:700' in x.get('style', '').replace(' ', '') or 'font-weight:bold' in x.get('style', '').replace(' ', '') or x.name in ['b', 'strong']]
        bold = normalized(' '.join(x.get_text(' ', strip=True) for x in styled))
        short = len(text) <= 200
        heading = short and (el.name.startswith('h') or len(bold) >= .85 * len(text) or bool(re.match(r'^(PART\s+[IVX]+|Item\s+\d+[A-Z]?\.|Note\s+\d+\s*[—–-])', text)))
        blocks.append(dict(block=len(blocks)+1, text=text, heading=heading, anchor=anchor))
    sections = []
    current = None
    group = 'Introduction'
    for b in blocks:
        if b['heading'] or current is None:
            if current:
                sections.append(current)
            heading = b['text'] if b['heading'] else 'Introduction'
            if re.match(r'^(Item\s+\d|Note\s+\d|PART\s+)', heading):
                group = heading
            current = dict(heading=heading, description='', group=group,
                           location=dict(first_block=b['block'], last_block=b['block'], anchor=b['anchor']))
        if not b['heading']:
            current['description'] += ('\n' if current['description'] else '') + b['text']
        current['location']['last_block'] = b['block']
        if not current['location']['anchor']:
            current['location']['anchor'] = b['anchor']
    if current:
        sections.append(current)
    occurrences = Counter()
    for i, section in enumerate(sections, 1):
        identity = normalized(section['group'] + '/' + section['heading']).casefold()
        occurrences[identity] += 1
        section.update(section_id=f'S{i:04d}', key=identity + '/' + str(occurrences[identity]), sha256=content_hash(section))
    if not sections or sum(len(s['description']) for s in sections) < 100:
        raise ValueError('Insufficient readable narrative in the primary filing; incorporated exhibits may be required.')
    return dict(filing=filing, extractor_version=EXTRACTOR_VERSION, sections=sections,
                excluded_tables=excluded, scope='Primary report narrative; numeric tables, indexes, hidden XBRL and external exhibits excluded.')
