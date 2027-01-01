"""TTM-only comparison and independent revenue/profit amounts."""
from datetime import date
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import pandas as pd
from bs4 import BeautifulSoup
from margin_service import get_operating_margin, get_annual_operating_margins

DATES = pd.to_datetime(['2026-09-30', '2026-06-30', '2026-03-31', '2025-12-31'])

class GrowthTtmTests(unittest.TestCase):
    def render(self, row):
        from app import app
        from flask import render_template
        with app.test_request_context('/'):
            html = render_template('index.html', results=[dict(ticker='TEST', company_name='Test', **row)], summary='', token='test')
        soup = BeautifulSoup(html, 'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        return soup, detail.select_one('[data-panel="profit"]')

    def ticker(self, quarter_count=4):
        quarterly = pd.DataFrame([[20]*quarter_count, [100]*quarter_count, [15]*quarter_count],
                                 index=['Operating Income', 'Total Revenue', 'Net Income'], columns=DATES[:quarter_count])
        annual = pd.DataFrame([[30], [200], [25]], index=['Operating Income', 'Total Revenue', 'Net Income'], columns=DATES[:1])
        return SimpleNamespace(quarterly_income_stmt=quarterly, financials=annual)

    def test_complete_quarters_compare_all_three_amounts_and_end_date(self):
        row = get_operating_margin(self.ticker())
        main, growth = self.render(row)
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.ttm-row td')], ['400.00', '80.00', '60.00'])
        self.assertIn('Ending 2026-09-30', growth.select_one('.ttm-row th').get_text())
        self.assertIn('20.0%', main.select_one('td[data-key="operating_margin"]').get_text())
        self.assertEqual(len(growth.select('table')), 1)
        definitions = [th.get('data-tooltip') for th in growth.select('thead th')[1:]]
        self.assertEqual(definitions, ['Sales before deducting expenses.', 'Revenue minus costs of running the business, before interest and taxes.', 'Final profit after interest, taxes and other non-operating gains or losses.'])
        self.assertNotIn('TTM operating margin', growth.get_text())
        self.assertNotIn('EPS', growth.get_text())

    def test_ttm_profit_colors_compare_the_same_rolling_period_one_year_apart(self):
        dates = pd.date_range(end='2026-09-30', periods=12, freq='QE')[::-1]
        ticker = self.ticker()
        ticker.quarterly_income_stmt = pd.DataFrame(
            [[120] * 4 + [100] * 4 + [90] * 4,
             [20] * 4 + [22] * 4 + [25] * 4,
             [16] * 4 + [20] * 4 + [15] * 4],
            index=['Total Revenue', 'Operating Income', 'Net Income'], columns=dates,
        )
        _, growth = self.render(get_operating_margin(ticker))
        cells = growth.select('.ttm-row td')
        self.assertEqual([cell['class'] for cell in cells],
                         [['annual-trend-up'], ['annual-trend-continued-decline'], ['annual-trend-down']])
        self.assertIn('same TTM period a year earlier', cells[0]['data-tooltip'])
        ticker.quarterly_income_stmt = ticker.quarterly_income_stmt.drop(columns=dates[5])
        _, growth = self.render(get_operating_margin(ticker))
        cells = growth.select('.ttm-row td')
        self.assertEqual([cell.get_text(strip=True) for cell in cells], ['480.00', '80.00', '64.00'])
        self.assertTrue(all(not cell.has_attr('class') for cell in cells))

    def test_incomplete_quarters_never_substitute_annual_amounts(self):
        ticker = self.ticker(3)
        row = get_operating_margin(ticker)
        self.assertEqual(row['operating_margin'], 'N/A')
        row['operating_margin_history'] = get_annual_operating_margins(ticker)
        main, growth = self.render(row)
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.ttm-row td')], ['N/A']*3)
        self.assertIn('N/A', main.select_one('td[data-key="operating_margin"]').get_text())
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.annual-row')[0].select('td')], ['200.00', '30.00', '25.00'])

    def test_cached_annual_margin_never_appears_as_ttm_or_counts_as_good(self):
        main, growth = self.render(dict(operating_margin_period='Annual', operating_margin=99, ca_cl_ratio=2, fcf_trend='GOOD', operating_income='99.00B', total_revenue='100.00B'))
        cell = main.select_one('td[data-key="operating_margin"]')
        self.assertEqual(cell['data-sort-value'], 'N/A')
        self.assertIn('status-neutral', cell.span['class'])
        self.assertEqual(main.select_one('.ticker-indicator')['data-good-count'], '2')
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.ttm-row td')], ['N/A']*3)

    def test_missing_net_income_preserves_other_amounts_and_margin(self):
        ticker = self.ticker()
        ticker.quarterly_income_stmt.loc['Net Income', DATES[0]] = float('nan')
        row = get_operating_margin(ticker)
        self.assertEqual(row['operating_margin'], 20)
        _, growth = self.render(row)
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.ttm-row td')], ['400.00', '80.00', 'N/A'])

    def test_missing_operating_income_keeps_revenue_and_loss(self):
        ticker = self.ticker()
        ticker.quarterly_income_stmt.loc['Operating Income', DATES[0]] = float('nan')
        ticker.quarterly_income_stmt.loc['Net Income'] = [-5, 0, -10, 1]
        row = get_operating_margin(ticker)
        self.assertEqual(row['operating_margin'], 'N/A')
        self.assertEqual(row['net_income'], '-14.00')
        _, growth = self.render(row)
        self.assertEqual([td.get_text(strip=True) for td in growth.select('.ttm-row td')], ['400.00', 'N/A', '-14.00'])

    def test_latest_four_are_used_for_net_income_without_skipping_missing_quarter(self):
        ticker = self.ticker()
        ticker.quarterly_income_stmt[ pd.Timestamp('2025-09-30') ] = [999, 999, 999]
        ticker.quarterly_income_stmt = ticker.quarterly_income_stmt[ticker.quarterly_income_stmt.columns[::-1]]
        self.assertEqual(get_operating_margin(ticker)['net_income'], '60.00')
        ticker.quarterly_income_stmt.loc['Net Income', DATES[0]] = float('nan')
        self.assertEqual(get_operating_margin(ticker)['net_income'], 'N/A')

    def test_net_income_does_not_substitute_other_profit_measures(self):
        for label in ['Normalized Income', 'Pretax Income', 'EBITDA']:
            with self.subTest(label=label):
                ticker = self.ticker()
                ticker.quarterly_income_stmt.rename(index={'Net Income': label}, inplace=True)
                self.assertEqual(get_operating_margin(ticker)['net_income'], 'N/A')

    def test_annual_amounts_remain_independent_when_revenue_is_missing(self):
        ticker = self.ticker()
        ticker.financials.loc['Total Revenue', DATES[0]] = float('nan')
        row = get_annual_operating_margins(ticker)[0]
        self.assertEqual(row['total_revenue'], 'N/A')
        self.assertEqual(row['operating_income'], '30.00')
        self.assertEqual(row['net_income'], '25.00')
        self.assertEqual(row['operating_margin'], 'N/A')

    def test_analyze_stock_colors_ttm_when_only_a_completed_fiscal_year_is_available(self):
        from stock_service import analyze_stock
        ticker = self.ticker()
        ticker.info = {'currentPrice':100, 'fiftyTwoWeekHigh':110, 'financialCurrency':'USD', 'longName':'Test'}
        ticker.balance_sheet = pd.DataFrame([[200], [100]], index=['Current Assets', 'Current Liabilities'], columns=DATES[:1])
        ticker.cashflow = pd.DataFrame()
        ticker.financials = pd.DataFrame([[85, 90], [390, 380], [50, 40]],
                                         index=['Operating Income', 'Total Revenue', 'Net Income'],
                                         columns=pd.to_datetime(['2025-12-31', '2024-12-31']))
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}), patch('stock_service.get_asset_snapshot', return_value=None):
            row = analyze_stock('TEST', allow_yahoo_income_fallback=True)
        _, growth = self.render({key: value for key, value in row.items() if key not in ('ticker', 'company_name')})
        cells = growth.select('.ttm-row td')
        self.assertEqual([cell['class'] for cell in cells],
                         [['annual-trend-up'], ['annual-trend-continued-decline'], ['annual-trend-up']])
        self.assertIn('fiscal year ending 2025-12-31', cells[1]['data-tooltip'])
        self.assertIn('periods may overlap', cells[1]['data-tooltip'])
        self.assertEqual(cells[1].get_text(strip=True), '80.00')

    def test_analyze_stock_propagates_net_income_and_missing_ttm_to_overall_check(self):
        from stock_service import analyze_stock
        for count in [4, 3]:
            with self.subTest(quarters=count):
                ticker = self.ticker(count)
                ticker.info = {'currentPrice':100, 'fiftyTwoWeekHigh':110, 'financialCurrency':'USD', 'longName':'Test'}
                ticker.balance_sheet = pd.DataFrame([[200], [100]], index=['Current Assets', 'Current Liabilities'], columns=DATES[:1])
                ticker.cashflow = pd.DataFrame([[3, 2, 1]], index=['Free Cash Flow'], columns=pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30']))
                with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}), patch('stock_service.get_asset_snapshot', return_value=None):
                    row = analyze_stock('TEST', allow_yahoo_income_fallback=True)
                self.assertEqual(row['net_income'], '60.00' if count == 4 else 'N/A')
                self.assertEqual(row['overall_check'], 'GOOD' if count == 4 else 'N/A')
                self.assertEqual(row['operating_margin_history'][0]['net_income'], '25.00')

class SecIncomeMigrationTests(unittest.TestCase):
    AS_OF = date(2026, 5, 30)

    def facts(self, *, missing_q2=False):
        fields = ("Revenues", "OperatingIncomeLoss", "NetIncomeLoss")
        facts = {tag: {"units": {"USD": []}} for tag in fields}
        reports = [
            ("2025-01-01", "2025-03-31", "2025-05-01", "10-Q", (100, 20, 7)),
            ("2025-04-01", "2025-06-30", "2025-08-01", "10-Q", (110, 22, 9)),
            ("2025-07-01", "2025-09-30", "2025-11-01", "10-Q", (120, 24, 11)),
            ("2025-01-01", "2025-09-30", "2025-11-01", "10-Q", (330, 66, 27)),
            ("2025-01-01", "2025-12-31", "2026-02-01", "10-K", (460, 92, 38)),
            ("2026-01-01", "2026-03-31", "2026-05-01", "10-Q", (140, 42, 12)),
        ]
        for index, (start, end, filed, form, amounts) in enumerate(reports, 1):
            if missing_q2 and end == "2025-06-30":
                continue
            for tag, value in zip(fields, amounts):
                facts[tag]["units"]["USD"].append(dict(
                    start=start, end=end, filed=filed, form=form, val=value, accn=f"0000000001-26-{index:06d}",
                ))
        return {"cik": 1, "facts": {"us-gaap": facts}}

    def test_ttm_uses_four_quarters_and_derives_q4_from_matching_annual_and_ytd(self):
        from sec_income_service import select_sec_income

        result = select_sec_income(self.facts(), self.AS_OF)
        ttm = result["ttm"]
        self.assertEqual(ttm["financial_period_end"], "2026-03-31")
        self.assertEqual((ttm["total_revenue_raw"], ttm["operating_income_raw"], ttm["net_income_raw"]), (500, 114, 43))
        self.assertEqual(ttm["operating_margin"], 22.8)
        annual = result["annual"][0]
        self.assertEqual(annual["total_revenue_raw"], 460)
        self.assertEqual(annual["net_income_raw"], 38)
        self.assertTrue(annual["financial_year_end_confirmed"])

    def test_a_later_partial_revision_preserves_other_metrics_from_the_same_period(self):
        from sec_income_service import select_sec_income

        data = self.facts()
        net_income = data["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"]
        net_income.append(dict(net_income[1], filed="2026-04-12", accn="0000000001-26-000008", val=10))
        ttm = select_sec_income(data, self.AS_OF)["ttm"]
        self.assertEqual((ttm["total_revenue_raw"], ttm["operating_income_raw"], ttm["net_income_raw"]), (500, 114, 44))

    def test_missing_quarter_preserves_annual_values_without_older_ttm(self):
        from sec_income_service import select_sec_income

        result = select_sec_income(self.facts(missing_q2=True), self.AS_OF)
        self.assertEqual(result["ttm"]["total_revenue"], "N/A")
        self.assertEqual(result["ttm"]["operating_margin"], "N/A")
        self.assertEqual(result["annual"][0]["total_revenue_raw"], 460)

    def yahoo_statements(self):
        ttm_dates = pd.to_datetime(["2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30"])
        annual_dates = pd.to_datetime(["2025-12-31"])
        labels = ["Total Revenue", "Operating Income", "Net Income"]
        return SimpleNamespace(
            quarterly_income_stmt=pd.DataFrame([[200] * 4, [50] * 4, [12] * 4], index=labels, columns=ttm_dates),
            financials=pd.DataFrame([[700], [140], [40]], index=labels, columns=annual_dates),
        )

    def test_local_yahoo_fills_missing_net_income_without_replacing_sec_values(self):
        from margin_service import add_local_yahoo_income
        from sec_income_service import select_sec_income

        data = self.facts()
        del data["facts"]["us-gaap"]["NetIncomeLoss"]
        sec = select_sec_income(data, self.AS_OF)
        result = add_local_yahoo_income(self.yahoo_statements(), sec, "USD")
        self.assertEqual(result["ttm"]["net_income_raw"], 48)
        self.assertEqual(result["ttm"]["net_income_provider"], "Yahoo Finance")
        self.assertEqual(result["ttm"]["total_revenue_raw"], 500)
        self.assertEqual(result["ttm"]["operating_income_raw"], 114)
        self.assertEqual(result["ttm"]["operating_margin"], 22.8)
        self.assertEqual(result["annual"][0]["net_income_raw"], 40)
        self.assertEqual(result["annual"][0]["total_revenue_raw"], 460)
        self.assertEqual(result["annual"][0]["net_income_provider"], "Yahoo Finance")

    def test_local_annual_trends_use_consecutive_years_from_the_same_source(self):
        from margin_service import add_local_yahoo_income
        from sec_income_service import select_sec_income

        sec = select_sec_income(self.facts(), self.AS_OF)
        yahoo = self.yahoo_statements()
        yahoo.financials = pd.DataFrame(
            [[141, 115, 147], [-63, -74, -16], [-248, -170, -436]],
            index=["Total Revenue", "Operating Income", "Net Income"],
            columns=pd.to_datetime(["2025-12-31", "2023-12-31", "2022-12-31"]),
        )
        years = add_local_yahoo_income(yahoo, sec, "USD")["annual"]
        self.assertEqual([row["financial_period_end"][:4] for row in years], ["2025", "2023", "2022"])
        self.assertEqual(years[0]["annual_trends"], {})
        self.assertEqual(years[1]["annual_trends"], {
            "total_revenue": "down", "operating_income": "down", "net_income": "up",
        })

    def test_local_margin_uses_whole_yahoo_pair_and_rejects_mismatched_context(self):
        from margin_service import add_local_yahoo_income
        from sec_income_service import select_sec_income

        data = self.facts()
        del data["facts"]["us-gaap"]["OperatingIncomeLoss"]
        sec = select_sec_income(data, self.AS_OF)
        yahoo = self.yahoo_statements()
        self.assertIs(add_local_yahoo_income(yahoo, sec, "EUR"), sec)
        result = add_local_yahoo_income(yahoo, sec, "USD")
        self.assertEqual(result["ttm"]["operating_margin"], 25)
        self.assertEqual(result["ttm"]["operating_margin_provider"], "Yahoo Finance")
        self.assertEqual(result["ttm"]["total_revenue_raw"], 500)
        self.assertEqual(result["ttm"]["operating_income_raw"], 200)
        yahoo.quarterly_income_stmt.columns = pd.to_datetime(["2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31"])
        older = add_local_yahoo_income(yahoo, sec, "USD")
        self.assertEqual(older["ttm"]["operating_margin"], "N/A")
        self.assertEqual(older["ttm"]["operating_income"], "N/A")

    def test_stock_analysis_uses_sec_income_without_requiring_a_balance_sheet(self):
        from stock_service import analyze_stock

        ticker = SimpleNamespace(info={"longName": "Example", "financialCurrency": "EUR"},
                                 balance_sheet=pd.DataFrame(), cashflow=pd.DataFrame(), quarterly_cashflow=pd.DataFrame())
        with patch("stock_service.yf.Ticker", return_value=ticker), patch("stock_service.yahoo_session"), \
             patch("stock_service.get_market_quote", return_value=None), patch("stock_service.get_pe_metrics", return_value={}), \
             patch("sec_service._company_cik", return_value="0000000001"), patch("sec_service._get_json", return_value=self.facts()) as fetch, \
             patch("stock_service.date") as today, patch("stock_service.get_operating_margin", wraps=get_operating_margin) as margin:
            today.today.return_value = self.AS_OF
            result = analyze_stock("EX", allow_yahoo_income_fallback=True)
        fetch.assert_called_once()
        margin.assert_not_called()
        self.assertEqual(result["income_statement_source"], "SEC")
        self.assertEqual(result["income_statement_currency"], "USD")
        self.assertEqual(result["operating_margin"], 22.8)
        self.assertEqual(result["net_income"], "43.00")
        self.assertEqual(result["operating_margin_history"][0]["financial_period_end"], "2025-12-31")

if __name__ == '__main__':
    unittest.main()
