"""Real SEC regressions for standard-data financing debt and separate operating leases."""
from copy import deepcopy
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
from flask import render_template
from jinja2 import ChoiceLoader, FileSystemLoader

from sec_mapping_service import MappingRepository, load_repository, repository_file
from sec_service import _select_asset_snapshot, _select_annual_asset_snapshots
from sec_storage import SecStore
from balance_history_service import get_sec_balance_sheet_metrics

AS_OF = date(2026,11,26)
FIXTURE = json.loads((Path(__file__).parent / 'fixtures/real_sec_debt_20261126.json').read_text(encoding='utf-8'))['companies']
EXPECTED = {'AAPL':81567000000, 'MSFT':106454000000, 'GOOGL':129823000000, 'AMZN':None, 'ORCL':134522000000}


class LeaseSelectionTests(unittest.TestCase):
    def setUp(self):
        self.registry = load_repository()

    def total(self, values, *, rounding_unit=0):
        values = dict(values, LongTermDebt=100, LongTermDebtCurrent=20, LongTermDebtNoncurrent=80)
        return self.registry.resolve(values.get, 'us-gaap', ('999','new-accession','2026-09-30'), 'USD', values)['total_debt']

    def test_reported_lease_totals_are_not_added_to_their_components(self):
        result = self.total({'FinanceLeaseLiability':5, 'FinanceLeaseLiabilityCurrent':2,
            'FinanceLeaseLiabilityNoncurrent':3, 'OperatingLeaseLiability':7,
            'OperatingLeaseLiabilityCurrent':3,'OperatingLeaseLiabilityNoncurrent':4})
        self.assertEqual(result['amount'],105)
        self.assertEqual(len(result['components']),2)

    def test_two_lease_components_can_replace_a_missing_aggregate(self):
        result = self.total({'FinanceLeaseLiabilityCurrent':2,'FinanceLeaseLiabilityNoncurrent':3,
                             'OperatingLeaseLiabilityCurrent':3,'OperatingLeaseLiabilityNoncurrent':4})
        self.assertEqual(result['amount'],105)

    def test_missing_component_is_not_zero_and_does_not_produce_a_total(self):
        result = self.total({'FinanceLeaseLiabilityCurrent':2, 'OperatingLeaseLiability':7})
        self.assertIsNone(result['amount'])
        self.assertTrue(result['issues'])

    def test_explicit_zero_lease_balances_are_valid(self):
        self.assertEqual(self.total({'FinanceLeaseLiability':0,'OperatingLeaseLiability':0})['amount'],100)

    def test_conflicting_lease_breakdown_is_not_summed(self):
        result = self.total({'FinanceLeaseLiability':5, 'FinanceLeaseLiabilityCurrent':3,
            'FinanceLeaseLiabilityNoncurrent':4, 'OperatingLeaseLiability':7})
        self.assertIsNone(result['amount'])

    def test_standard_data_does_not_inherit_filing_specific_rounding_tolerance(self):
        amounts = {'FinanceLeaseLiability':15954000000,
                   'FinanceLeaseLiabilityCurrent':3209000000,'FinanceLeaseLiabilityNoncurrent':12744000000}
        self.assertIsNone(self.total(amounts)['amount'])
        self.assertIsNone(self.total(amounts,rounding_unit=1000000)['amount'])

    def test_ifrs_unspecified_lease_scope_does_not_produce_finance_only_debt(self):
        values = {'Borrowings':100,'LeaseLiabilities':30,'FinanceLeaseLiabilities':10}
        result = self.registry.resolve(values.get,'ifrs-full',('999','new-accession','2026-09-30'),'USD',values)
        self.assertIsNone(result['total_debt']['amount'])
        self.assertEqual(result['lease_balances']['ifrs_combined']['amount'],30)

    def test_unverified_borrowings_never_generate_complete_debt(self):
        amounts = {'LongTermDebt':100,'FinanceLeaseLiability':5,'OperatingLeaseLiability':7}
        result = self.registry.resolve(amounts.get,'us-gaap',('9999999999','0000000001-26-000001','2026-09-30'),'USD',amounts)
        self.assertFalse(result['borrowings']['reconciled'])
        self.assertIsNone(result['total_debt']['amount'])


class RealFilingTests(unittest.TestCase):
    def snapshot(self,symbol):
        data = FIXTURE[symbol]
        latest = _select_asset_snapshot(data,AS_OF)
        latest['annual_balances'] = _select_annual_asset_snapshots(data,AS_OF)
        return latest

    def test_five_current_contexts_and_three_annual_contexts_follow_standard_rules(self):
        for symbol, expected in EXPECTED.items():
            with self.subTest(symbol=symbol):
                snapshot = self.snapshot(symbol)
                self.assertEqual(snapshot['total_debt']['amount'],expected)
                if expected is not None:
                    self.assertEqual(sum(c['amount'] for c in snapshot['total_debt']['components']),expected)
                self.assertEqual(len(snapshot['annual_balances']),3)
                for period in [snapshot] + snapshot['annual_balances']:
                    self.assertFalse(period['debt_mapping']['issuer_specific_recipes_used'])
                    self.assertEqual(period['debt_mapping']['calculation_engine'],'standard_keywords_v1')
                    self.assertNotIn('operating_leases',[c['category'] for c in period['total_debt']['components']])
                self.assertTrue(FIXTURE[symbol]['_provenance']['source_sha256'])

    def test_amazon_retains_identified_components_but_conflicting_potential_total_is_na(self):
        result = self.snapshot('AMZN')
        self.assertEqual(result['borrowings']['amount'],180332000000)
        self.assertFalse(result['borrowings']['reconciled'])
        self.assertIsNone(result['total_debt']['amount'])
        self.assertTrue(any('does not match' in issue for issue in result['total_debt']['issues']))

    def test_annual_history_uses_a_complete_balance_not_a_later_assets_only_summary(self):
        result = self.snapshot('AMZN')
        third = result['annual_balances'][2]
        self.assertEqual(third['as_of'],'2023-12-31')
        self.assertEqual(third['accession'],'0001018724-25-000004')
        self.assertIsNone(third['total_debt']['amount'])

    def test_net_debt_and_ratio_share_financing_definition_and_cash_date(self):
        for symbol, expected in EXPECTED.items():
            snapshot = self.snapshot(symbol)
            metrics = get_sec_balance_sheet_metrics(snapshot)
            self.assertEqual(metrics['net_debt']['period_end'],snapshot['as_of'])
            self.assertEqual(metrics['net_debt']['source_provider'],'SEC')
            if expected is None:
                self.assertIsNone(metrics['net_debt']['amount'])
                self.assertEqual(metrics['latest']['assets_to_debt'],'N/A')
            else:
                self.assertEqual(metrics['net_debt']['amount'],expected-snapshot['cash_and_equivalents'])
                self.assertEqual(metrics['latest']['assets_to_debt'],round(snapshot['total_assets']/expected,2))

    def test_missing_latest_debt_does_not_use_an_older_annual_total(self):
        snapshot = self.snapshot('MSFT')
        snapshot['total_debt']['amount'] = None
        snapshot['total_debt']['reconciled'] = False
        metrics = get_sec_balance_sheet_metrics(snapshot)
        self.assertEqual(len(metrics['annual']),3)
        self.assertIsNone(metrics['net_debt']['amount'])
        self.assertIsNone(metrics['latest']['total_debt_raw'])

    def test_explicit_zero_total_keeps_net_cash_and_zero_denominator_unavailable(self):
        snapshot = self.snapshot('AAPL')
        snapshot['total_debt'] = {'amount':0,'reconciled':True,'components':[]}
        metrics = get_sec_balance_sheet_metrics(snapshot)
        self.assertEqual(metrics['net_debt']['amount'],-snapshot['cash_and_equivalents'])
        self.assertTrue(metrics['net_debt']['is_net_cash'])
        self.assertEqual(metrics['latest']['assets_to_debt'],'N/A')

    def test_sec_interest_never_matches_a_different_balance_date(self):
        from interest_service import attach_combined_interest
        history=[{'period_end':'2026-09-26','currency':'USD','source_provider':'SEC'}]
        attach_combined_interest(history,[{'end':'2026-09-30','currency':'USD','amount':100}])
        self.assertIsNone(history[0]['combined_interest_raw'])

    def test_lease_fields_from_another_currency_or_date_are_not_used(self):
        data = deepcopy(FIXTURE['AAPL'])
        current = self.snapshot('AAPL')
        for name,meta in data['facts']['us-gaap'].items():
            if name.startswith('FinanceLeaseLiability') or name.startswith('CapitalLeaseObligations'):
                meta['units']['USD'] = [f for f in meta['units'].get('USD',[]) if not
                    (f.get('end')==current['as_of'] and f.get('accn')==current['accession'])]
        result = _select_asset_snapshot(data,AS_OF)
        self.assertTrue(result['borrowings']['reconciled'])
        self.assertIsNone(result['total_debt']['amount'])


class AppIntegrationTests(unittest.TestCase):
    def ticker(self):
        # Deliberately incompatible Yahoo debt: it must never enter SEC outputs.
        return SimpleNamespace(info={'longName':'Test','financialCurrency':'USD'},
            balance_sheet=pd.DataFrame([[999000000000],[999000000000],[0]],
                index=['Total Assets','Total Debt','Cash And Cash Equivalents'],columns=pd.to_datetime(['2026-09-30'])),
            quarterly_income_stmt=pd.DataFrame(),financials=pd.DataFrame(),cashflow=pd.DataFrame(),quarterly_cashflow=pd.DataFrame())

    def test_real_five_company_analysis_and_render_use_sec_totals_without_network(self):
        import sec_service
        from stock_service import analyze_stock
        from app import app
        for symbol,expected in EXPECTED.items():
            with tempfile.TemporaryDirectory() as folder, \
                 patch.object(sec_service,'_company_cik',return_value=str(FIXTURE[symbol]['cik']).zfill(10)), \
                 patch.object(sec_service,'_get_json',return_value=FIXTURE[symbol]), \
                 patch.object(sec_service,'_STORE',SecStore(folder)), \
                 patch.object(sec_service,'urlopen',side_effect=AssertionError('Network forbidden')), \
                 patch('stock_service.yf.Ticker',return_value=self.ticker()), \
                 patch('stock_service.yahoo_session'),patch('stock_service.get_pe_metrics',return_value={}):
                result = analyze_stock(symbol)
            self.assertEqual(result['sec_assets']['total_debt']['amount'],expected)
            self.assertEqual(result['net_debt']['total_debt'],expected)
            self.assertEqual(len(result['balance_history']),3)
            self.assertTrue(all(r['source_provider']=='SEC' for r in result['balance_history']))
            stage = Path(__file__).resolve().parents[1]
            with patch.object(app,'jinja_loader',ChoiceLoader([FileSystemLoader(stage/'templates'),FileSystemLoader(Path(app.root_path)/'templates')])), app.test_request_context('/'):
                app.jinja_env.cache.clear()
                html = render_template('index.html',results=[result],token='test')
            soup = BeautifulSoup(html,'html.parser')
            panel = BeautifulSoup(soup.find('template').decode_contents(),'html.parser')
            self.assertEqual(panel.select_one('.total-debt-row dd').get_text(strip=True),result['sec_assets']['total_debt']['display_amount'])
            self.assertIn('Balance sheet',panel.select_one('.net-debt-row').get_text())
            self.assertNotIn('Yahoo',str(panel.select_one('.balance-history-table')))

    def test_unavailable_sec_data_does_not_fall_back_to_yahoo_debt(self):
        from stock_service import analyze_stock
        with patch('stock_service.yf.Ticker',return_value=self.ticker()), \
             patch('stock_service.yahoo_session'),patch('stock_service.get_pe_metrics',return_value={}), \
             patch('stock_service.get_asset_snapshot',return_value=None):
            result = analyze_stock('TEST')
        self.assertIsNone(result['net_debt']['amount'])
        self.assertTrue(all(row['total_debt_raw'] is None for row in result['balance_history']))


if __name__ == '__main__': unittest.main()
