"""Annual revenue remains year-specific and renders in the combined revenue and profit table."""

import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from types import SimpleNamespace
import unittest

import pandas as pd
from bs4 import BeautifulSoup

from margin_service import get_annual_operating_margins, align_annual_margin_dates


class AnnualRevenueTests(unittest.TestCase):
    def test_revenue_survives_missing_profit_and_zero_sales(self):
        statement = pd.DataFrame(
            [[None, None, None], [3000000000, 0, float('nan')]],
            index=['Operating Income', 'Total Revenue'],
            columns=pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30']))
        history = get_annual_operating_margins(SimpleNamespace(financials=statement))
        self.assertEqual([row['total_revenue'] for row in history], ['3.00B', '0.00', 'N/A'])
        self.assertTrue(all(row['operating_margin'] == 'N/A' for row in history))
        self.assertEqual(history[2]['operating_margin_period_end'], '2024-09-30')

    def test_latest_three_annual_revenues_render_in_combined_table(self):
        import app
        statement = pd.DataFrame(
            [[10, 20, 30, 1], [1000000000, 2000000000, 3000000000, 999]],
            index=['Operating Income', 'Total Revenue'],
            columns=pd.to_datetime(['2024-09-30', '2025-09-30', '2026-09-30', '2023-09-30']))
        history = get_annual_operating_margins(SimpleNamespace(financials=statement))
        align_annual_margin_dates(history, [{'eps_date': f'{year}-09-26'} for year in (2026, 2025, 2024)])
        row = dict(ticker='TEST', company_name='Test', financial_currency='USD',
                   operating_margin_history=history)
        with app.app.test_request_context('/'):
            rendered = app.render_template('index.html', results=[row], summary='', custom_answer='', token='test')
        soup = BeautifulSoup(rendered, 'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        growth = detail.select_one('[data-panel="profit"]')
        revenue = growth.select_one('.growth-history-table')
        self.assertEqual([cell.get_text(strip=True) for cell in revenue.select('tbody tr.annual-row th')],
                         ['FY 2026-09-26', 'FY 2025-09-26', 'FY 2024-09-26'])
        self.assertEqual([cell.get_text(strip=True) for cell in revenue.select('tbody tr.annual-row td[data-metric=total_revenue]')],
                         ['3.00B', '2.00B', '1.00B'])
        self.assertIn('Financial statement amounts: USD.', growth.get_text())
        self.assertEqual(len(growth.select('table')), 1)
        self.assertEqual([th.get_text(strip=True) for th in revenue.select('thead th')], ['Period', 'Revenue', 'Operating income', 'Net income'])

    def test_annual_trends_render_independently_and_keep_ttm_margin_in_main_table(self):
        import app
        statement = pd.DataFrame(
            [[100, 95, 90, 85], [-40, -30, -50, -50], [None, 50, 40, 60]],
            index=['Total Revenue', 'Operating Income', 'Net Income'],
            columns=pd.to_datetime(['2023-10-28', '2024-11-02', '2025-11-01', '2026-10-31']))
        history = get_annual_operating_margins(SimpleNamespace(financials=statement))
        row = dict(ticker='TEST', company_name='Test', operating_margin_history=history,
                   financial_period='TTM', financial_period_end='2026-07-31',
                   operating_margin=14.12, operating_margin_period='TTM',
                   operating_margin_period_end='2026-07-31')
        with app.app.test_request_context('/'):
            rendered = app.render_template('index.html', results=[row], token='test')
        soup = BeautifulSoup(rendered, 'html.parser')
        self.assertEqual(soup.select_one('.status-warning').get_text(strip=True), '14.12%')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        panel = detail.select_one('[data-panel="profit"]')
        self.assertNotIn('TTM operating margin', panel.get_text())
        self.assertIsNone(panel.select_one('.ttm-row [class^="annual-trend-"]'))
        classes = [[cell.get('class', []) for cell in year.select('td')]
                   for year in panel.select('.annual-row')]
        self.assertEqual(classes, [
            [['annual-trend-continued-decline'], [], ['annual-trend-up']],
            [['annual-trend-continued-decline'], ['annual-trend-down'], ['annual-trend-down']],
            [['annual-trend-down'], ['annual-trend-up'], []],
        ])
        self.assertIn('two consecutive fiscal years',
                      panel.select_one('.annual-trend-continued-decline')['data-tooltip'])

    def test_annual_trends_use_raw_amounts_and_break_at_period_gaps(self):
        statement = pd.DataFrame(
            [[10.001, 10.002, 9, 12, 13]],
            index=['Total Revenue'],
            columns=pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30', '2022-09-30', '2021-09-30']))
        history = get_annual_operating_margins(SimpleNamespace(financials=statement))
        self.assertEqual([row['total_revenue'] for row in history[:2]], ['10.00', '10.00'])
        self.assertEqual([row.get('annual_trends', {}).get('total_revenue') for row in history],
                         ['down', 'up', None])

    def test_unavailable_history_has_three_na_rows(self):
        import app
        with app.app.test_request_context('/'):
            rendered = app.render_template('index.html', results=[dict(ticker='TEST', company_name='Test')],
                                           summary='', custom_answer='', token='test')
        soup = BeautifulSoup(rendered, 'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        rows = detail.select('.growth-history-table tbody tr.annual-row')
        self.assertEqual(len(rows), 3)
        self.assertTrue(all([cell.get_text() for cell in row.select('th, td')] == ['N/A']*4 for row in rows))


if __name__ == '__main__':
    unittest.main()
