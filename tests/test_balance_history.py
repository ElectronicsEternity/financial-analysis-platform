"""Annual assets/debt coverage and latest matched-date net debt."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import pandas as pd
from bs4 import BeautifulSoup

from balance_history_service import get_balance_sheet_metrics

DATES = pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30'])


def balance(assets=(120, 100, 80), debt=(40, 50, 20), cash=(10, 20, 30), dates=DATES):
    return pd.DataFrame([assets, debt, cash], index=['Total Assets', 'Total Debt', 'Cash And Cash Equivalents'], columns=dates)


class BalanceHistoryTests(unittest.TestCase):
    def test_latest_three_dates_sorted_and_each_ratio_uses_own_column(self):
        frame = balance()
        frame[pd.Timestamp('2023-09-30')] = [999, 1, 0]
        data = get_balance_sheet_metrics(frame[frame.columns[::-1]], 'EUR')
        self.assertEqual([row['period_end'] for row in data['annual']], ['2026-09-30', '2025-09-30', '2024-09-30'])
        self.assertEqual([row['assets_to_debt'] for row in data['annual']], [3, 2, 4])
        self.assertEqual(data['net_debt']['amount'], 30)
        self.assertEqual(data['net_debt']['period_end'], '2026-09-30')
        self.assertEqual(data['net_debt']['currency'], 'EUR')

    def test_missing_latest_debt_never_uses_liabilities_or_partial_borrowings(self):
        frame = balance(debt=(None, 50, 20))
        frame.loc['Total Liabilities Net Minority Interest'] = [90, 80, 60]
        frame.loc['Current Debt'] = [5, 5, 5]
        frame.loc['Long Term Debt'] = [10, 10, 10]
        data = get_balance_sheet_metrics(frame)
        self.assertEqual(data['annual'][0]['total_assets'], '120.00')
        self.assertEqual(data['annual'][0]['total_debt'], 'N/A')
        self.assertEqual(data['annual'][0]['assets_to_debt'], 'N/A')
        self.assertIsNone(data['net_debt']['amount'])

    def test_missing_latest_cash_never_borrows_from_prior_year(self):
        data = get_balance_sheet_metrics(balance(cash=(None, 20, 30)))
        self.assertEqual(data['annual'][0]['assets_to_debt'], 3)
        self.assertIsNone(data['net_debt']['amount'])
        self.assertEqual(data['net_debt']['period_end'], '2026-09-30')

    def test_explicit_zero_debt_and_negative_net_debt_are_preserved(self):
        data = get_balance_sheet_metrics(balance(debt=(0, 50, 20)))
        self.assertEqual(data['annual'][0]['total_debt'], '0.00')
        self.assertEqual(data['annual'][0]['assets_to_debt'], 'N/A')
        self.assertEqual(data['net_debt']['amount'], -10)
        self.assertTrue(data['net_debt']['is_net_cash'])

    def test_invalid_values_remain_missing_independently(self):
        for field in ['Total Assets', 'Total Debt']:
            for value in [None, float('nan'), float('inf'), float('-inf'), -1, 'invalid']:
                with self.subTest(field=field, value=value):
                    frame = balance().astype(object)
                    frame.loc[field, DATES[0]] = value
                    row = get_balance_sheet_metrics(frame)['annual'][0]
                    self.assertEqual(row['assets_to_debt'], 'N/A')
                    other = 'total_assets' if field == 'Total Debt' else 'total_debt'
                    self.assertNotEqual(row[other], 'N/A')

    def test_cash_greater_than_assets_does_not_produce_net_debt(self):
        data = get_balance_sheet_metrics(balance(cash=(130, 20, 30)))
        self.assertIsNone(data['net_debt']['amount'])
        self.assertEqual(data['annual'][0]['assets_to_debt'], 3)

    def test_debt_greater_than_assets_and_zero_assets_remain_valid(self):
        row = get_balance_sheet_metrics(balance(assets=(0, 100, 80), cash=(0, 20, 30)))['annual'][0]
        self.assertEqual(row['assets_to_debt'], 0)
        row = get_balance_sheet_metrics(balance(debt=(240, 50, 20)))['annual'][0]
        self.assertEqual(row['assets_to_debt'], 0.5)

    def test_missing_periods_not_fabricated_and_no_ttm_aggregation(self):
        data = get_balance_sheet_metrics(balance().iloc[:, :1])
        self.assertEqual([row['period_end'] for row in data['annual']], ['2026-09-30', 'N/A', 'N/A'])
        self.assertEqual(data['net_debt']['amount'], 30)
        self.assertEqual(len(data['annual']), 3)

    def test_ambiguous_dates_and_labels_do_not_select_arbitrary_values(self):
        duplicate = balance(); duplicate.columns = [DATES[0]]*3
        invalid = balance(); invalid.columns = ['bad', *DATES[1:]]
        duplicate_labels = pd.concat([balance(), balance().iloc[:1]])
        for frame in [duplicate, invalid, duplicate_labels]:
            with self.subTest(frame=str(frame)):
                data = get_balance_sheet_metrics(frame)
                self.assertTrue(all(row['total_assets'] == 'N/A' for row in data['annual']))
                self.assertIsNone(data['net_debt']['amount'])

    def test_net_debt_calculates_from_unrounded_amounts(self):
        data = get_balance_sheet_metrics(balance(debt=(40.004, 50, 20), cash=(10.001, 20, 30)))
        self.assertAlmostEqual(data['net_debt']['amount'], 30.003)


class BalanceIntegrationTests(unittest.TestCase):
    def analyze(self, statement):
        from stock_service import analyze_stock
        ticker = SimpleNamespace(info={'longName':'Test', 'currentPrice':10, 'fiftyTwoWeekHigh':12, 'financialCurrency':'EUR'},
                                 balance_sheet=statement, quarterly_income_stmt=pd.DataFrame(), financials=pd.DataFrame(),
                                 cashflow=pd.DataFrame(), quarterly_cashflow=pd.DataFrame())
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}), patch('stock_service.get_asset_snapshot', return_value=self.sec_fixture(statement)):
            return analyze_stock('TEST')

    def sec_fixture(self, statement):
        rows=[]
        for end in sorted(statement.columns, reverse=True):
            assets=float(statement.loc['Total Assets',end])
            debt=float(statement.loc['Total Debt',end])
            cash=float(statement.loc['Cash And Cash Equivalents',end])
            rows.append(dict(as_of=end.date().isoformat(),currency='EUR',accession='0000000001-26-000001',
                source_url='https://www.sec.gov/Archives/edgar/data/1/example.htm',
                total_assets=assets,current_assets=assets/2,noncurrent_assets=assets/2,cash_and_equivalents=cash,
                borrowings=dict(amount=debt,reconciled=True,basis='fixture carrying borrowings'),
                total_debt=dict(amount=debt,reconciled=True,components=[],definition='Includes finance and operating leases.')))
        return dict(rows[0],annual_balances=rows)

    def render(self, result):
        from app import app
        from flask import render_template
        with app.test_request_context('/'):
            html = render_template('index.html', results=[result], summary='', token='test')
        soup = BeautifulSoup(html, 'html.parser')
        return BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')

    def test_analysis_template_order_definitions_and_existing_cash_display(self):
        result = self.analyze(balance())
        self.assertEqual(result['net_debt']['amount'], 30)
        cash = self.render(result)
        table = cash.select_one('.balance-history-table')
        self.assertEqual(len(table.select('tbody tr')), 3)
        self.assertEqual([td.get_text(strip=True) for td in table.select('tbody tr')[0].select('td')], ['120.00', '40.00', '3.00×'])
        self.assertTrue(all(th.get('data-tooltip') for th in table.select('thead th')[1:]))
        headings = [heading.get_text(strip=True) for heading in cash.select('h3')]
        self.assertIn('Assets & debt history', headings)
        self.assertIsNotNone(cash.select_one('[data-panel="liquidity"] .asset-snapshot'))
        debt = cash.select_one('.debt-snapshot dl.borrowing-balances-grid')
        self.assertEqual([dt.get_text(strip=True) for dt in debt.select('dt')], ['Total borrowings', 'Borrowings / total assets', 'Total debt', 'Operating lease liabilities', 'Net debt'])
        net = debt.select_one('.net-debt-row')
        self.assertEqual(net.dd.get_text(strip=True), '30.00')
        snapshot = cash.select_one('.debt-snapshot')
        self.assertEqual(snapshot.get_text().count('2026-09-30'), 1)
        self.assertIsNotNone(snapshot.select_one('a[href]'))
        self.assertEqual(net.dt['data-tooltip'], 'Total debt minus cash and cash equivalents.')
        old_cash = next(dt for dt in cash.select('dt') if dt.get_text() == 'Cash and cash equivalents')
        self.assertEqual(old_cash.find_next_sibling('dd').get_text(), '10.00')
        from ai_service import build_stock_data_text
        prompt = build_stock_data_text([result])
        self.assertIn('Net debt (total debt minus matched cash/equivalents): 30.00 EUR', prompt)

    def test_missing_cached_fields_render_placeholders_without_crashing(self):
        cash = self.render({'ticker':'TEST', 'company_name':'Test'})
        rows = cash.select('.balance-history-table tbody tr')
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(cell.get_text(strip=True) == 'N/A' for row in rows for cell in row.select('th, td')))
        self.assertEqual(cash.select_one('.net-debt-row dd').get_text(strip=True), 'N/A')

    def test_missing_borrowing_explanation_is_on_the_value(self):
        cash = self.render({'ticker': 'TEST', 'company_name': 'Test'})
        section = cash.select_one('.debt-snapshot')
        value = section.select_one('.borrowing-balances-grid > div:first-child dd')
        self.assertEqual(value.get_text(strip=True), 'N/A')
        self.assertEqual(value['data-tooltip'], 'No borrowing amount is available for this reporting date.')
        self.assertEqual(value['tabindex'], '0')
        self.assertIsNone(section.select_one('.availability-note'))

    def test_negative_net_debt_is_labelled_net_cash(self):
        result = self.analyze(balance(debt=(1, 50, 20)))
        cash = self.render(result)
        self.assertIn('-9.00 (net cash)', cash.select_one('.net-debt-row dd').get_text())


if __name__ == '__main__':
    unittest.main()
