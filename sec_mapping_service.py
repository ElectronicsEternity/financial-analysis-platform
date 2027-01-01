"""Repository-driven SEC standard-field debt calculations; archived recipe compatibility.

This module performs no network access. Context selection stays in sec_service;
the amount callback must restrict every field to that one balance-sheet context.
"""
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import threading

_LOCK = threading.RLock()
_CACHED = None


class MappingRepositoryError(ValueError):
    pass


def _amount_ok(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


class MappingRepository:
    def __init__(self, document, version):
        if not isinstance(document, dict) or document.get('schema_version') != 1:
            raise MappingRepositoryError('Unsupported SEC mapping repository version')
        self.fields = document.get('recognised_fields')
        self.discovered = document.get('discovered_fields')
        if not isinstance(self.fields, dict) or not self.fields or not isinstance(self.discovered, dict):
            raise MappingRepositoryError('Incomplete SEC mapping repository')
        try:
            self.pattern = re.compile(document['discovery_pattern'], re.I)
        except (re.error, TypeError, KeyError) as error:
            raise MappingRepositoryError('Invalid SEC field discovery pattern') from error
        if any(not isinstance(q, str) or ':' not in q or not isinstance(rule, dict) for q, rule in self.fields.items()):
            raise MappingRepositoryError('Invalid recognised SEC field definitions')
        self.version = version
        self.standard_engine = None
        if document.get("calculation_engine") not in (None, "standard_keywords_v1"):
            raise MappingRepositoryError("Unsupported SEC debt calculation engine")
        if document.get("calculation_engine") == "standard_keywords_v1":
            from sec_debt_rules import StandardDebtEngine
            self.standard_engine = StandardDebtEngine(document, version)
        self.recipes = {}
        if self.standard_engine is not None:
            return
        for row in document.get('approved_recipes', []):
            if row.get('concept') != 'borrowings':
                continue
            components = row.get('components', [])
            taxonomy = row.get('taxonomy')
            if not components or len(set(components)) != len(components):
                raise MappingRepositoryError('Empty or duplicated borrowing recipe components')
            if any(not q.startswith(taxonomy + ':') or self.fields.get(q, {}).get('category') != 'borrowings' for q in components):
                raise MappingRepositoryError('Borrowing recipe contains an unrecognised or incompatible field')
            if not row.get('source_url', '').startswith('https://www.sec.gov/Archives/edgar/data/') or not row.get('review_basis'):
                raise MappingRepositoryError('Borrowing recipe requires SEC filing evidence')
            key = (str(row['cik']).lstrip('0'), taxonomy, row['accession'], row['period_end'], row['currency'])
            if key in self.recipes:
                raise MappingRepositoryError('Conflicting duplicate borrowing recipe')
            for check in row.get('checks', []):
                if check.get('against') != 'result':
                    raise MappingRepositoryError('Unsupported borrowing cross-check')
                if any(q not in self.fields or not q.startswith(taxonomy + ':') for q in check.get('sum', []) + check.get('subtract', [])):
                    raise MappingRepositoryError('Unrecognised borrowing cross-check field')
            self.recipes[key] = row

    @property
    def taxonomies(self):
        return sorted({name.split(':', 1)[0] for name, rule in self.fields.items() if rule.get('category') == 'total_assets'})

    def primary_field(self, taxonomy, category):
        tags = [name.split(':', 1)[1] for name, rule in self.fields.items()
                if name.startswith(taxonomy + ':') and rule.get('category') == category]
        if len(tags) != 1:
            raise MappingRepositoryError('Missing or ambiguous primary SEC balance mapping')
        return tags[0]

    def _lease_balance(self, amount, taxonomy, category, rounding_unit=0):
        """Choose one lease total OR its two parts, never both representations."""
        groups = {'all': [], 'current': [], 'noncurrent': []}
        for qname, rule in self.fields.items():
            if qname.startswith(taxonomy + ':') and rule.get('category') == category:
                scope = rule.get('maturity_scope')
                value = amount(qname.split(':', 1)[1])
                if scope in groups and _amount_ok(value):
                    groups[scope].append({'field': qname, 'amount': value})
        chosen = {}
        for scope, rows in groups.items():
            if len({r['amount'] for r in rows}) > 1:
                return {'amount': None, 'fields': [], 'issue': 'Conflicting lease balances.'}
            if rows:
                chosen[scope] = rows[0]
        if 'all' in chosen:
            total = chosen['all']['amount']
            if any(chosen[p]['amount'] > total for p in ('current', 'noncurrent') if p in chosen):
                return {'amount': None, 'fields': [], 'issue': 'Lease component exceeds its reported total.'}
            # A total and its two displayed components can differ by rounding.
            # Precision comes from the reviewed filing, never from magnitude.
            tolerance = max(.01, rounding_unit * 1.5)
            if 'current' in chosen and 'noncurrent' in chosen and not math.isclose(
                    chosen['current']['amount'] + chosen['noncurrent']['amount'], total, rel_tol=0, abs_tol=tolerance):
                return {'amount': None, 'fields': [], 'issue': 'Lease total and components do not reconcile.'}
            return {'amount': total, 'fields': [chosen['all']], 'issue': None}
        if 'current' in chosen and 'noncurrent' in chosen:
            return {'amount': chosen['current']['amount'] + chosen['noncurrent']['amount'],
                    'fields': [chosen['current'], chosen['noncurrent']], 'issue': None}
        return {'amount': None, 'fields': [], 'issue': 'Complete lease balance unavailable.'}

    def _total_debt(self, amount, taxonomy, borrowings, recipe):
        rounding_unit = (recipe or {}).get('monetary_rounding_unit', 0)
        if not _amount_ok(rounding_unit):
            rounding_unit = 0
        finance = self._lease_balance(amount, taxonomy, 'finance_leases', rounding_unit)
        operating = self._lease_balance(amount, taxonomy, 'operating_leases', rounding_unit)
        # IFRS 16 liabilities cover the leases together; do not add a finance
        # lease subtotal to that combined amount a second time.
        ifrs = self._lease_balance(amount, taxonomy, 'ifrs_lease_liabilities', rounding_unit)
        issues = []
        verified = bool(borrowings and borrowings.get('reconciled'))
        if not verified:
            issues.append('Complete borrowing balance has not been reconciled.')
        if not recipe or not recipe.get('excludes_lease_liabilities', False):
            issues.append('Borrowing recipe does not establish separate lease coverage.')
        if taxonomy == 'ifrs-full':
            selected_leases = [('lease_liabilities', ifrs)]
        else:
            selected_leases = [('finance_leases', finance), ('operating_leases', operating)]
        for category, record in selected_leases:
            if record['amount'] is None:
                # Absence is zero only where an exact-filing review explicitly
                # establishes that the obligation does not exist.
                if recipe and category in recipe.get('verified_absent_lease_categories', []):
                    record.update(amount=0, fields=[], issue=None, verified_absence=True)
                else:
                    issues.append(category + ': ' + record['issue'])
        components = []
        if verified:
            components.append({'category': 'borrowings', 'amount': borrowings['amount'],
                               'fields': list(recipe['components'])})
        for category, record in selected_leases:
            if record['amount'] is not None:
                components.append({'category': category, 'amount': record['amount'],
                                   'fields': [f['field'] for f in record['fields']]})
        total = sum(c['amount'] for c in components) if not issues else None
        if total is not None and not _amount_ok(total):
            total = None
            issues.append('Invalid total debt amount.')
        return ({'amount': total, 'reconciled': total is not None,
                 'definition': 'Current and noncurrent borrowings plus finance and operating lease liabilities, counted once.',
                 'components': components, 'issues': issues},
                {'finance': finance, 'operating': operating, 'ifrs_combined': ifrs})

    def resolve(self, amount, taxonomy, filing, currency, available_tags=()):
        if self.standard_engine is not None:
            return self.standard_engine.resolve(amount, taxonomy, filing, currency, available_tags)
        cik, accession, end = filing
        candidates = []
        lease_fields = []
        for qname, rule in self.fields.items():
            if not qname.startswith(taxonomy + ':'):
                continue
            category = rule.get('category')
            if category not in ('borrowings', 'finance_leases', 'operating_leases', 'ifrs_lease_liabilities', 'debt_including_leases'):
                continue
            value = amount(qname.split(':', 1)[1])
            if not _amount_ok(value):
                continue
            field = {'field': qname, 'amount': value, 'category': category,
                     'label': rule.get('label') or rule.get('meaning') or qname,
                     'maturity_scope': rule.get('maturity_scope'), 'lease_scope': rule.get('lease_scope')}
            (candidates if category == 'borrowings' else lease_fields).append(field)

        key = (str(cik).lstrip('0'), taxonomy, accession, end, currency)
        recipe = self.recipes.get(key)
        borrowings = None
        recipe_issue = None
        if recipe:
            values = [amount(q.split(':', 1)[1]) for q in recipe['components']]
            if all(_amount_ok(v) for v in values):
                total = sum(values)
                valid = math.isfinite(total)
                for check in recipe.get('checks', []):
                    plus = [amount(q.split(':', 1)[1]) for q in check.get('sum', [])]
                    minus = [amount(q.split(':', 1)[1]) for q in check.get('subtract', [])]
                    if not all(_amount_ok(v) for v in plus + minus):
                        if check.get('required'):
                            valid = False
                            recipe_issue = 'Required debt-note cross-check is unavailable.'
                        continue
                    if not math.isclose(sum(plus) - sum(minus), total, rel_tol=0, abs_tol=0.01):
                        valid = False
                        recipe_issue = 'Debt-note cross-check does not reconcile.'
                if valid:
                    borrowings = {'amount': total, 'reconciled': True, 'basis': recipe['basis']}
            else:
                recipe_issue = 'A required borrowing component is missing or ambiguous.'
        if borrowings is None:
            # One partial line preserves existing identified-borrowing behaviour.
            # The maximum is never presented as a verified total or summed with
            # overlapping lines, and explicit zero components do not imply zero debt.
            positive = [r for r in candidates if r['amount'] > 0]
            if positive:
                chosen = max(positive, key=lambda r: r['amount'])
                borrowings = {'amount': chosen['amount'], 'reconciled': False, 'basis': chosen['label'].lower()}

        review_fields = []
        for tag in sorted(available_tags):
            qname = taxonomy + ':' + tag
            if qname in self.fields:
                continue
            entry = self.discovered.get(qname) or self.discovered.get(str(cik).zfill(10) + '|' + qname)
            if entry and entry.get('status') != 'candidate_needs_review':
                continue
            if not entry and not self.pattern.search(tag):
                continue
            review_fields.append({'field': qname, 'amount': amount(tag),
                'category': entry.get('category') if entry else 'new_field',
                'reason': 'Field needs original-filing review before use in a total.'})
        total_debt, leases = self._total_debt(amount, taxonomy, borrowings, recipe)
        return {
            'borrowings': borrowings,
            'total_debt': total_debt,
            'lease_balances': leases,
            'diagnostics': {
                'registry_version': self.version,
                'status': 'verified' if borrowings and borrowings['reconciled'] else 'partial' if borrowings else 'unavailable',
                'recognised_borrowing_fields': candidates,
                'separate_lease_and_combined_debt_fields': lease_fields,
                'review_fields': review_fields,
                'recipe_issue': recipe_issue,
                'recipe_source_url': recipe.get('source_url') if recipe else None,
                'total_debt_status': 'verified' if total_debt['reconciled'] else 'unavailable',
                'total_debt_issues': total_debt['issues'],
            },
        }


def repository_file():
    directory = os.getenv('SEC_FIELD_REPOSITORY')
    if directory:
        return Path(directory).expanduser().resolve() / 'runtime_registry.json'
    config = Path(__file__).resolve().parent / 'config/sec_field_repository.json'
    try:
        pointer = json.loads(config.read_text(encoding='utf-8'))
        directory = Path(pointer['repository_directory'])
        if not directory.is_absolute():
            directory = config.parent / directory
        return directory.resolve() / 'runtime_registry.json'
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise MappingRepositoryError('SEC mapping repository is not configured') from error


def load_repository():
    global _CACHED
    path = repository_file()
    try:
        with _LOCK:
            info = path.stat()
            key = (str(path), info.st_mtime_ns, info.st_size)
            if _CACHED is not None and _CACHED[0] == key:
                return _CACHED[1]
            raw = path.read_bytes()
            registry = MappingRepository(json.loads(raw), sha256(raw).hexdigest())
            _CACHED = (key, registry)
            return registry
    except (OSError, ValueError, TypeError, KeyError) as error:
        if isinstance(error, MappingRepositoryError):
            raise
        raise MappingRepositoryError('SEC mapping repository could not be loaded') from error
