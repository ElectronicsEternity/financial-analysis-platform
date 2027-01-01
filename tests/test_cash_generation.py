"""Matched cash-flow periods, signed spending, missing inputs and UI context."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import pandas as pd
from bs4 import BeautifulSoup

from cash_generation_service import get_cash_generation

QUARTERS = pd.to_datetime(['2026-09-30', '2026-06-30', '2026-03-31', '2025-12-31'])
YEARS = pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30'])


def frame(operating=(100, 200, 100, 100), capex=(-10, -20, -30, -40), dates=QUARTERS):
    return pd.DataFrame([operating, capex], index=['Operating Cash Flow', 'Capital Expenditure'], columns=dates)


class CashGenerationTests(unittest.TestCase):
    def test_ttm_uses_sums_and_positive_spending_not_average_ratios(self):
        row = get_cash_generation(None, frame())['ttm']
        self.assertEqual(row['operating_cash_flow_raw'], 500)
        self.assertEqual(row['cash_capital_expenditure_raw'], 100)
        self.assertEqual(row['free_cash_flow_remaining_raw'], 400)
        self.assertEqual(row['capex_to_operating_cash_flow'], 20)
        self.assertEqual(row['statement_dates'], [date.date().isoformat() for date in QUARTERS])
        self.assertEqual(row['period_end'], '2026-09-30')

    def test_positive_capex_convention_and_zero_spending(self):
        for capex, total, ratio in [((10, 20, 30, 40), 100, 20), ((0, 0, 0, 0), 0, 0)]:
            with self.subTest(capex=capex):
                row = get_cash_generation(None, frame(capex=capex))['ttm']
                self.assertEqual(row['cash_capital_expenditure_raw'], total)
                self.assertEqual(row['capex_to_operating_cash_flow'], ratio)

    def test_zero_and_negative_cash_flow_retain_amounts_and_explain_ratio(self):
        for operating, label, fcf in [((0, 0, 0, 0), 'Not meaningful (zero operating cash flow)', -100), ((-10, -20, -30, -40), 'Operating cash outflow', -200)]:
            with self.subTest(operating=operating):
                row = get_cash_generation(None, frame(operating=operating))['ttm']
                self.assertEqual(row['capex_to_operating_cash_flow'], label)
                self.assertEqual(row['free_cash_flow_remaining_raw'], fcf)
                self.assertNotEqual(row['operating_cash_flow'], 'N/A')

    def test_capex_can_exceed_positive_operating_cash_flow(self):
        row = get_cash_generation(None, frame(operating=(10, 10, 10, 10)))['ttm']
        self.assertEqual(row['capex_to_operating_cash_flow'], 250)
        self.assertEqual(row['free_cash_flow_remaining_raw'], -60)

    def test_incomplete_or_nonconsecutive_quarters_never_use_annual_fallback(self):
        annual = frame((100,), (-20,), YEARS[:1])
        for quarterly in [frame().iloc[:, :3], frame(dates=pd.to_datetime(['2026-09-30', '2026-03-31', '2025-12-31', '2025-09-30']))]:
            with self.subTest(columns=str(quarterly.columns)):
                result = get_cash_generation(annual, quarterly)
                self.assertEqual(result['ttm']['operating_cash_flow'], 'N/A')
                self.assertEqual(result['ttm']['period_end'], 'N/A')
                self.assertEqual(result['annual'][0]['free_cash_flow_remaining_raw'], 80)

    def test_unsorted_columns_select_latest_four_and_do_not_skip_missing_latest(self):
        quarterly = frame()
        quarterly[pd.Timestamp('2025-09-30')] = [999, -999]
        quarterly = quarterly[quarterly.columns[::-1]]
        self.assertEqual(get_cash_generation(None, quarterly)['ttm']['free_cash_flow_remaining_raw'], 400)
        quarterly.loc['Operating Cash Flow', QUARTERS[0]] = float('nan')
        row = get_cash_generation(None, quarterly)['ttm']
        self.assertEqual(row['operating_cash_flow'], 'N/A')
        self.assertEqual(row['cash_capital_expenditure_raw'], 100)
        self.assertEqual(row['free_cash_flow_remaining'], 'N/A')
        self.assertEqual(row['capex_to_operating_cash_flow'], 'N/A')

    def test_missing_or_nonfinite_capex_does_not_hide_operating_cash_flow(self):
        for value in [None, float('nan'), float('inf'), float('-inf'), 'bad']:
            with self.subTest(value=value):
                quarterly = frame().astype(object)
                quarterly.loc['Capital Expenditure', QUARTERS[0]] = value
                row = get_cash_generation(None, quarterly)['ttm']
                self.assertEqual(row['operating_cash_flow_raw'], 500)
                self.assertEqual(row['cash_capital_expenditure'], 'N/A')
                self.assertEqual(row['free_cash_flow_remaining'], 'N/A')

    def test_mixed_capex_signs_are_not_blindly_made_positive(self):
        row = get_cash_generation(None, frame(capex=(-10, 20, -30, -40)))['ttm']
        self.assertEqual(row['operating_cash_flow_raw'], 500)
        self.assertEqual(row['cash_capital_expenditure'], 'N/A')
        self.assertEqual(row['capex_to_operating_cash_flow'], 'N/A')

    def test_no_substitutions_from_investing_cash_flow_or_reported_fcf(self):
        quarterly = frame().rename(index={'Capital Expenditure': 'Investing Cash Flow'})
        quarterly.loc['Free Cash Flow'] = [999]*4
        row = get_cash_generation(None, quarterly)['ttm']
        self.assertEqual(row['cash_capital_expenditure'], 'N/A')
        self.assertEqual(row['free_cash_flow_remaining'], 'N/A')

    def test_duplicate_or_invalid_dates_and_duplicate_labels_rejected(self):
        duplicate_dates = frame(); duplicate_dates.columns = [QUARTERS[0]]*4
        invalid_dates = frame(); invalid_dates.columns = ['bad', *QUARTERS[1:]]
        duplicate_labels = pd.concat([frame(), frame().iloc[:1]])
        for quarterly in [duplicate_dates, invalid_dates, duplicate_labels]:
            with self.subTest(frame=str(quarterly)):
                self.assertEqual(get_cash_generation(None, quarterly)['ttm']['period_end'], 'N/A')

    def test_annual_rows_use_own_periods_latest_three_and_preserve_missing_input(self):
        annual = frame((60, 100, None, 999), (-10, -40, -20, -999), pd.to_datetime(['2024-09-30', '2026-09-30', '2025-09-30', '2023-09-30']))
        rows = get_cash_generation(annual, None)['annual']
        self.assertEqual([row['period_end'] for row in rows], ['2026-09-30', '2025-09-30', '2024-09-30'])
        self.assertEqual([row['free_cash_flow_remaining_raw'] for row in rows], [60, None, 50])
        self.assertEqual(rows[1]['cash_capital_expenditure_raw'], 20)
        self.assertEqual(rows[1]['capex_to_operating_cash_flow'], 'N/A')

    def test_annual_ratio_trends_use_unrounded_ratios_and_skip_unavailable_values(self):
        dates = pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30', '2023-09-30'])
        annual = frame((1000, 1000, 0, 1000), (-10.002, -10.003, -10, -10), dates)
        newest, prior, no_ratio = get_cash_generation(annual, None)['annual']
        for row in [newest, prior]:
            self.assertEqual(row['capex_to_operating_cash_flow'], 1.0)
        self.assertEqual(newest['annual_trends']['capex_to_operating_cash_flow'], 'favorable-decline')
        self.assertNotIn('capex_to_operating_cash_flow', prior['annual_trends'])
        self.assertNotIn('capex_to_operating_cash_flow', no_ratio['annual_trends'])

    def test_one_annual_period_does_not_invent_years_and_failure_is_independent(self):
        annual = frame((100,), (-40,), YEARS[:1])
        result = get_cash_generation(annual, None)
        self.assertEqual([row['period_end'] for row in result['annual']], ['2026-09-30', 'N/A', 'N/A'])
        result = get_cash_generation(None, frame())
        self.assertEqual(result['ttm']['free_cash_flow_remaining_raw'], 400)
        self.assertTrue(all(row['period_end'] == 'N/A' for row in result['annual']))

    def test_calculations_use_unrounded_inputs(self):
        row = get_cash_generation(frame((1.004,), (-0.501,), YEARS[:1]), None)['annual'][0]
        self.assertAlmostEqual(row['free_cash_flow_remaining_raw'], 0.503)
        self.assertEqual(row['capex_to_operating_cash_flow'], 49.9)


class CashGenerationIntegrationTests(unittest.TestCase):
    def ticker(self):
        annual = frame((100, 80, 60), (-40, -20, -10), YEARS)
        annual.loc['Free Cash Flow'] = [3, 2, 1]
        return SimpleNamespace(info={'longName':'Test', 'currentPrice':100, 'fiftyTwoWeekHigh':110, 'financialCurrency':'USD'},
                               balance_sheet=pd.DataFrame(), quarterly_income_stmt=pd.DataFrame(), financials=pd.DataFrame(),
                               cashflow=annual, quarterly_cashflow=frame())

    def analyze(self, ticker):
        from stock_service import analyze_stock
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}), patch('stock_service.get_asset_snapshot', return_value=None):
            return analyze_stock('TEST')

    def render(self, row):
        from app import app
        from flask import render_template
        with app.test_request_context('/'):
            html = render_template('index.html', results=[row], summary='', token='test')
        soup = BeautifulSoup(html, 'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        return detail.select_one('[data-panel="cash"]')

    def test_stock_preserves_reported_fcf_and_adds_calculated_comparison(self):
        row = self.analyze(self.ticker())
        self.assertEqual(row['fcf_trend'], 'GOOD')
        self.assertEqual(row['fcf_2025'], '3.00')
        self.assertEqual(row['cash_generation']['annual'][0]['free_cash_flow_remaining_raw'], 60)
        cash = self.render(row)
        table = cash.select_one('.cash-generation-table')
        self.assertEqual(len(table.select('tbody tr')), 4)
        self.assertEqual([th.get_text(' ', strip=True) for th in table.select('thead th')], ['Period', 'Operating cash flow', 'Cash CapEx', 'FCF Remaining', 'CapEx / OCF'])
        self.assertEqual([td.get_text(strip=True) for td in table.select('.ttm-row td')], ['500.00', '100.00', '400.00', '20.0%'])
        self.assertEqual([td.get_text(strip=True) for td in table.select('.annual-row')[0].select('td')], ['100.00', '40.00', '60.00', '40.0%'])
        self.assertIn('Financial statement amounts: USD', cash.get_text())
        self.assertTrue(all(th.get('data-tooltip') for th in table.select('thead th')[1:]))
        headings = [h.get_text() for h in cash.select('h3')]
        self.assertLess(headings.index('Cash generation & investment'), headings.index('Annual free cash flow'))
        from ai_service import build_stock_data_text
        prompt = build_stock_data_text([row])
        self.assertIn('calculated FCF remaining 60.00', prompt)
        self.assertIn('CapEx/operating cash flow 40.0%', prompt)

    def test_annual_cash_generation_colors_all_four_metrics_and_ttm_uses_a_fiscal_comparison(self):
        ticker = self.ticker()
        dates = pd.to_datetime(['2026-08-31', '2025-08-31', '2024-08-31', '2023-08-31'])
        ticker.cashflow = frame((31980, 20820, 18670, 14000), (-55660, -21210, -6870, -6000), dates)
        ticker.cashflow.loc['Free Cash Flow'] = [40, 30, 20, 10]
        cash = self.render(self.analyze(ticker))
        table = cash.select_one('.cash-generation-table')
        ttm = table.select('.ttm-row td')
        self.assertEqual([cell['class'] for cell in ttm], [
            ['annual-trend-down'], ['annual-trend-favorable-decline'],
            ['annual-trend-up'], ['annual-trend-favorable-decline'],
        ])
        self.assertIn('fiscal year ending 2026-08-31', ttm[1]['data-tooltip'])
        classes = [[cell.get('class', []) for cell in row.select('td')]
                   for row in table.select('.annual-row')]
        self.assertEqual(classes, [
            [['annual-trend-up'], ['annual-trend-continued-increase'], ['annual-trend-continued-decline'], ['annual-trend-continued-increase']],
            [['annual-trend-up'], ['annual-trend-continued-increase'], ['annual-trend-down'], ['annual-trend-unfavorable-increase']],
            [['annual-trend-up'], ['annual-trend-unfavorable-increase'], ['annual-trend-up'], ['annual-trend-favorable-decline']],
        ])
        self.assertIn('Declined for at least two consecutive fiscal years',
                      table.select_one('.annual-trend-continued-decline')['data-tooltip'])
        self.assertIn('Increased for at least two consecutive fiscal years',
                      table.select_one('.annual-trend-continued-increase')['data-tooltip'])

    def test_equal_yoy_ttm_keeps_its_color_neutral_even_with_a_different_fiscal_amount(self):
        dates = pd.date_range(end='2026-09-30', periods=8, freq='QE')[::-1]
        quarterly = frame((100,) * 8, (-40,) * 8, dates)
        annual = frame((300,), (-100,), pd.to_datetime(['2025-12-31']))
        row = get_cash_generation(annual, quarterly)['ttm']
        self.assertEqual(row['ttm_comparisons']['operating_cash_flow'], '2025-09-30')
        self.assertEqual(row['ttm_trends'], {})
        self.assertEqual(row['ttm_fiscal_comparisons'], {})

    def test_ttm_cash_colors_use_the_spending_direction_and_keep_outflow_neutral(self):
        ticker = self.ticker()
        dates = pd.date_range(end='2026-09-30', periods=12, freq='QE')[::-1]
        ticker.quarterly_cashflow = frame(
            (100,) * 4 + (80,) * 4 + (70,) * 4, (-70,) * 4 + (-50,) * 4 + (-40,) * 4, dates,
        )
        table = self.render(self.analyze(ticker)).select_one('.cash-generation-table')
        cells = table.select('.ttm-row td')
        self.assertEqual([cell.get('class', []) for cell in cells], [
            ['annual-trend-up'], ['annual-trend-continued-increase'], [], ['annual-trend-continued-increase'],
        ])
        ticker.quarterly_cashflow.loc['Operating Cash Flow', dates[:4]] = -100
        ratio = self.render(self.analyze(ticker)).select('.cash-generation-table .ttm-row td')[-1]
        self.assertEqual(ratio.get_text(strip=True), 'Outflow')
        self.assertFalse(ratio.has_attr('class'))

    def test_quarterly_provider_error_keeps_annual_comparison_and_existing_fcf(self):
        data = self.ticker()
        class Partial:
            info=data.info
            balance_sheet=data.balance_sheet
            quarterly_income_stmt=data.quarterly_income_stmt
            financials=data.financials
            cashflow=data.cashflow
            @property
            def quarterly_cashflow(self):
                raise RuntimeError('Quarterly provider unavailable')
        row = self.analyze(Partial())
        self.assertEqual(row['fcf_trend'], 'GOOD')
        cash = self.render(row)
        self.assertEqual([td.get_text(strip=True) for td in cash.select('.cash-generation-table .ttm-row td')], ['N/A']*4)
        self.assertIn('60.00', cash.select_one('.cash-generation-table .annual-row').get_text())

    def test_old_cached_results_have_clear_placeholders_without_invented_years(self):
        cash = self.render({'ticker':'TEST', 'company_name':'Test'})
        table = cash.select_one('.cash-generation-table')
        self.assertEqual([td.get_text(strip=True) for td in table.select('.ttm-row td')], ['N/A']*4)
        self.assertEqual(len(table.select('.annual-row')), 3)
        self.assertTrue(all(cell.get_text(strip=True) == 'N/A' for cell in table.select('.annual-row th, .annual-row td')))

    def test_zero_and_negative_ratio_labels_have_no_percent_suffix(self):
        for operating, expected in [((0, 0, 0, 0), 'Not meaningful (zero operating cash flow)'), ((-1, -1, -1, -1), 'Outflow')]:
            with self.subTest(operating=operating):
                ticker = self.ticker()
                ticker.quarterly_cashflow = frame(operating=operating)
                table = self.render(self.analyze(ticker)).select_one('.cash-generation-table')
                self.assertEqual(table.select('.ttm-row td')[-1].get_text(strip=True), expected)


if __name__ == '__main__':
    unittest.main()
