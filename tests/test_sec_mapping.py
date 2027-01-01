"""Repository selection, overlap protection and offline application integration."""
from datetime import date
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
import pandas as pd
from bs4 import BeautifulSoup

import sec_mapping_service as mapping
import sec_service
from sec_storage import SecStore


AS_OF = date(2026, 11, 25)
CIK = '0001831651'
ACC = '0001831651-26-000123'
END = '2026-09-30'


def fact(value, end=END, accession=ACC, filed='2026-11-01'):
    return {'val': value, 'end': end, 'filed': filed, 'accn': accession, 'form': '10-Q'}


def company(tags=None):
    values = {'Assets': 978696000, 'CashAndCashEquivalentsAtCarryingValue': 7674000,
              'AssetsCurrent': 341134000, 'LongTermLineOfCredit': 163750000,
              'OperatingLeaseLiabilityNoncurrent': 36391000}
    if tags:
        values.update(tags)
    return {'cik': int(CIK), 'facts': {'us-gaap': {
        name: {'units': {'USD': [fact(value)]}} for name, value in values.items()}}}


class SelectionTests(unittest.TestCase):
    def test_verified_credit_line_is_recognised_and_operating_lease_not_added_twice(self):
        result = sec_service._select_asset_snapshot(company(), AS_OF)
        self.assertEqual(result['borrowings']['amount'], 163750000)
        self.assertFalse(result['borrowings']['reconciled'])
        self.assertEqual(result['debt_mapping']['status'], 'partial')
        self.assertEqual(result['debt_mapping']['separate_lease_and_combined_debt_fields'][0]['amount'], 36391000)

    def test_new_filing_or_different_currency_is_not_approved_by_an_old_recipe(self):
        for change in ('accession', 'currency'):
            data = company()
            for metadata in data['facts']['us-gaap'].values():
                if change == 'accession':
                    metadata['units']['USD'][0]['accn'] = '0001831651-26-999999'
                else:
                    metadata['units']['EUR'] = metadata['units'].pop('USD')
            result = sec_service._select_asset_snapshot(data, AS_OF)
            self.assertEqual(result['borrowings']['amount'], 163750000)
            self.assertFalse(result['borrowings']['reconciled'])

    def test_unapproved_current_noncurrent_and_aggregate_are_not_summed(self):
        data = company({'LongTermDebt': 200000000, 'LongTermDebtCurrent': 20000000,
                        'LongTermDebtNoncurrent': 180000000})
        data['cik'] = 999999
        result = sec_service._select_asset_snapshot(data, AS_OF)
        self.assertEqual(result['borrowings']['amount'], 200000000)
        self.assertTrue(result['borrowings']['reconciled'])
        self.assertEqual(len(result['debt_mapping']['recognised_borrowing_fields']), 4)

    def test_lease_inclusive_current_debt_is_not_mislabelled_as_borrowings(self):
        data = company({'DebtCurrent': 9000000})
        del data['facts']['us-gaap']['LongTermLineOfCredit']
        result = sec_service._select_asset_snapshot(data, AS_OF)
        self.assertIsNone(result['borrowings'])
        self.assertTrue(any(r['field'] == 'us-gaap:DebtCurrent' for r in result['debt_mapping']['separate_lease_and_combined_debt_fields']))

    def test_wrong_period_currency_duration_or_conflicting_amount_is_unavailable(self):
        for change in ('old', 'currency', 'duration', 'conflict'):
            data = company()
            meta = data['facts']['us-gaap']['LongTermLineOfCredit']
            if change == 'old':
                meta['units']['USD'][0]['end'] = '2025-12-31'
            elif change == 'currency':
                meta['units']['EUR'] = meta['units'].pop('USD')
            elif change == 'duration':
                meta['units']['USD'][0]['start'] = '2026-01-01'
            else:
                meta['units']['USD'].append(fact(164000000))
            result = sec_service._select_asset_snapshot(data, AS_OF)
            self.assertIsNone(result['borrowings'], change)
            self.assertEqual(result['debt_mapping']['status'], 'unavailable')

    def test_unknown_debt_field_is_queued_and_not_used_in_total(self):
        data = company({'NovelDebtObligation': 999000000})
        result = sec_service._select_asset_snapshot(data, AS_OF)
        self.assertEqual(result['borrowings']['amount'], 163750000)
        self.assertEqual(result['debt_mapping']['review_fields'][0]['field'], 'us-gaap:NovelDebtObligation')
        self.assertEqual(result['debt_mapping']['review_fields'][0]['amount'], 999000000)

    def test_all_four_real_pilot_contexts_reconcile_using_evidence_not_constants_in_recipes(self):
        document = json.loads(mapping.repository_file().read_text(encoding='utf-8'))
        document.pop('calculation_engine', None)
        registry = mapping.MappingRepository(document, 'archived-evidence')
        path = mapping.repository_file().parent / 'reviewed_company_mappings.json'
        evidence = json.loads(path.read_text(encoding='utf-8'))
        for row in evidence['reconciliations']:
            amounts = {k: f['value_usd'] for k, f in row['sec_evidence'].items() if '|' not in k}
            config = evidence['mappings'][row['symbol']]
            resolved = registry.resolve(lambda name: amounts.get('us-gaap:' + name), 'us-gaap',
                (config['cik'], row['sec_accession'], row['sec_date']), row['currency'],
                [q.split(':', 1)[1] for q in amounts])
            self.assertTrue(resolved['borrowings']['reconciled'], row['symbol'])
            self.assertEqual(resolved['borrowings']['amount'], row['sec_borrowings_carrying_value'])

    def test_archived_filing_recipe_still_checks_its_required_evidence(self):
        document = json.loads(mapping.repository_file().read_text(encoding='utf-8'))
        document.pop('calculation_engine', None)
        registry = mapping.MappingRepository(document, 'archived-recipe')
        amounts = {'LongTermDebtCurrent': 143362000, 'LongTermDebtNoncurrent': 349368000,
                   'DebtInstrumentCarryingAmount': 503000000, 'DeferredFinanceCostsNet': 10270000}
        for value in (None, 1):
            amounts['DeferredFinanceCostsNet'] = value
            resolved = registry.resolve(amounts.get, 'us-gaap', ('0000088941', '0000088941-26-000034', '2026-07-26'), 'USD')
            self.assertFalse(resolved['borrowings']['reconciled'])
            self.assertEqual(resolved['borrowings']['amount'], 349368000)
            self.assertTrue(resolved['diagnostics']['recipe_issue'])


class ConfigurationTests(unittest.TestCase):
    def test_new_reviewed_field_is_recognised_without_editing_service_code(self):
        document = json.loads(mapping.repository_file().read_text(encoding='utf-8'))
        document['recognised_fields']['us-gaap:NovelBorrowing'] = {
            'category': 'borrowings', 'label': 'Novel borrowing', 'status': 'recognised_standard_field'}
        document['standard_groupings']['us-gaap:NovelBorrowing'] = {'group': 'borrowings', 'label': 'Novel borrowing'}
        registry = mapping.MappingRepository(document, 'new-fields')
        result = registry.resolve(lambda tag: 123 if tag == 'NovelBorrowing' else None,
                                  'us-gaap', ('9999999999', ACC, END), 'USD', ['NovelBorrowing'])
        self.assertEqual(result['borrowings']['amount'], 123)
        self.assertFalse(result['borrowings']['reconciled'])

    def test_duplicate_recipe_components_and_wrong_field_category_are_rejected(self):
        document = json.loads(mapping.repository_file().read_text(encoding='utf-8'))
        document.pop('calculation_engine', None)
        for components in (["us-gaap:LongTermDebt", "us-gaap:LongTermDebt"], ["us-gaap:OperatingLeaseLiability"]):
            copied = json.loads(json.dumps(document))
            copied['approved_recipes'][0]['components'] = components
            with self.assertRaises(mapping.MappingRepositoryError):
                mapping.MappingRepository(copied, 'test')

    def test_repository_reload_and_invalid_update_never_silently_use_old_rules(self):
        raw = mapping.repository_file().read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'runtime_registry.json'
            target.write_bytes(raw)
            with patch.dict(os.environ, {'SEC_FIELD_REPOSITORY': folder}):
                first = mapping.load_repository()
                target.write_bytes(raw + b'\n')
                second = mapping.load_repository()
                self.assertNotEqual(first.version, second.version)
                target.write_text('{invalid', encoding='utf-8')
                with self.assertRaises(mapping.MappingRepositoryError):
                    mapping.load_repository()


class IntegrationTests(unittest.TestCase):
    def test_corrupt_review_log_does_not_hide_valid_sec_balances(self):
        for corrupted in ('not-json', '{"cases": null}'):
            with tempfile.TemporaryDirectory() as folder:
                store = SecStore(folder)
                path = store.root / 'mapping_reviews' / (CIK + '.json')
                path.parent.mkdir(parents=True)
                path.write_text(corrupted, encoding='utf-8')
                with patch.object(sec_service, '_company_cik', return_value=CIK), \
                     patch.object(sec_service, '_get_json', return_value=company()), \
                     patch.object(sec_service, '_STORE', store), \
                     patch.object(sec_service, 'select_annual_combined_interest', return_value=[]), \
                     patch.object(sec_service, 'select_ttm_interest', return_value=[]):
                    result = sec_service.get_asset_snapshot('SHLS', AS_OF)
                self.assertEqual(result['borrowings']['amount'], 163750000)
                self.assertTrue(result['debt_mapping']['review_log_unavailable'])
                self.assertEqual(path.read_text(encoding='utf-8'), corrupted)

    def test_public_sec_path_persists_review_once_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SecStore(folder)
            with patch.object(sec_service, '_company_cik', return_value=CIK), \
                 patch.object(sec_service, '_get_json', return_value=company({'NovelDebtObligation': 10})), \
                 patch.object(sec_service, '_STORE', store), \
                 patch.object(sec_service, 'select_annual_combined_interest', return_value=[]), \
                 patch.object(sec_service, 'select_ttm_interest', return_value=[]), \
                 patch.object(sec_service, 'urlopen', side_effect=AssertionError('Network forbidden')):
                for _ in range(2):
                    result = sec_service.get_asset_snapshot('SHLS', AS_OF)
            record = json.loads((store.root / 'mapping_reviews' / (CIK + '.json')).read_text(encoding='utf-8'))
            self.assertEqual(len(record['cases']), 1)
            self.assertEqual(record['cases'][0]['review_fields'][0]['field'], 'us-gaap:NovelDebtObligation')
            self.assertNotIn('accepted', record['cases'][0])
            self.assertEqual(result['borrowings']['amount'], 163750000)

    def test_full_stock_analysis_and_company_panel_use_repository_balance(self):
        from stock_service import analyze_stock
        from app import app
        from flask import render_template
        ticker = SimpleNamespace(info={'longName': 'Shoals', 'financialCurrency': 'USD'},
            balance_sheet=pd.DataFrame(), quarterly_income_stmt=pd.DataFrame(), financials=pd.DataFrame(),
            cashflow=pd.DataFrame(), quarterly_cashflow=pd.DataFrame())
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(sec_service, '_company_cik', return_value=CIK), \
             patch.object(sec_service, '_get_json', return_value=company()), \
             patch.object(sec_service, '_STORE', SecStore(folder)), \
             patch.object(sec_service, 'select_annual_combined_interest', return_value=[]), \
             patch.object(sec_service, 'select_ttm_interest', return_value=[]), \
             patch.object(sec_service, 'urlopen', side_effect=AssertionError('Network forbidden')), \
             patch('stock_service.yf.Ticker', return_value=ticker), \
             patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}):
            result = analyze_stock('SHLS')
        self.assertEqual(result['sec_assets']['borrowings']['display_amount'], '163.75M')
        self.assertEqual(result['sec_assets']['borrowings']['display_ratio'], '16.73%')
        with app.test_request_context('/'):
            html = render_template('index.html', results=[result], token='test')
        soup = BeautifulSoup(html, 'html.parser')
        contents = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        balances = contents.select_one('.debt-snapshot')
        self.assertIn('Identified borrowings', balances.get_text())
        self.assertIn('163.75M', balances.get_text())
        self.assertIn('16.73%', balances.get_text())


if __name__ == '__main__':
    unittest.main()
