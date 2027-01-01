"""Short-history companies, confirmed aliases and independent metric failures."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import pandas as pd
from cashflow_service import get_free_cashflow_trend
from symbols import normalize_symbol


def cashflow(values,dates=None):
    dates=dates or ['2025-12-31','2024-12-31','2023-12-31'][:len(values)]
    return pd.DataFrame([values],index=['Free Cash Flow'],columns=pd.to_datetime(dates))


def ticker_data():
    dates=pd.to_datetime(['2025-12-31','2024-12-31','2023-12-31'])
    return SimpleNamespace(ticker='FRVO',info={'longName':'Fervo Energy Company','currentPrice':8,'fiftyTwoWeekHigh':40,'currency':'USD','longBusinessSummary':None},
        balance_sheet=pd.DataFrame([[100],[50]],index=['Current Assets','Current Liabilities'],columns=dates[:1]),
        quarterly_income_stmt=pd.DataFrame(),
        financials=pd.DataFrame([[-20,-10,-5],[10,8,6]],index=['Operating Income','Total Revenue'],columns=dates),
        cashflow=cashflow([-30,-20]))


class CashflowAvailabilityTests(unittest.TestCase):
    def test_two_years_keep_amounts_and_leave_three_year_trend_unknown(self):
        result=get_free_cashflow_trend(cashflow([-30,-20]))
        self.assertEqual(result['fcf_year_1'],'-30.00')
        self.assertEqual(result['fcf_year_2'],'-20.00')
        self.assertEqual(result['fcf_year_3'],'N/A')
        self.assertEqual(result['fcf_year_label_3'],'N/A')
        self.assertEqual(result['fcf_trend'],'N/A')

    def test_complete_history_preserves_existing_or_rule(self):
        for values,expected in [([3,2,1],'GOOD'),([-25,-20,-30],'GOOD'),([1,2,3],'NOT IDEAL')]:
            with self.subTest(values=values):self.assertEqual(get_free_cashflow_trend(cashflow(values))['fcf_trend'],expected)

    def test_empty_nonfinite_and_nonconsecutive_periods_do_not_fail(self):
        for data in [None,pd.DataFrame(),cashflow([float('nan'),2,1]),cashflow([3,2,1],['2025-12-31','2023-12-31','2022-12-31'])]:
            with self.subTest(data=str(data)):
                result=get_free_cashflow_trend(data)
                self.assertEqual(result['fcf_trend'],'N/A')
        self.assertEqual(get_free_cashflow_trend(cashflow([float('inf'),2,1]))['fcf_year_1'],'N/A')

    def test_provider_columns_sorted_before_selecting_latest(self):
        frame=cashflow([3,2,1]);frame=frame[frame.columns[::-1]]
        self.assertEqual(get_free_cashflow_trend(frame)['fcf_year_1_raw'],3)


class PartialStockTests(unittest.TestCase):
    def analyze(self,ticker,symbol='FRVO',has_quote=True):
        from stock_service import analyze_stock
        quote = dict(current_price=8, high_52week=40, currency='USD', source='Marketstack end-of-day',
                     date='2026-06-12', is_eod=True)
        with patch('stock_service.get_market_quote', return_value=quote if has_quote else None), patch('stock_service.yf.Ticker',return_value=ticker) as constructor,patch('stock_service.yahoo_session'),patch('stock_service.get_pe_metrics',return_value={}),patch('stock_service.get_asset_snapshot',return_value=None):
            result=analyze_stock(symbol)
        return result,constructor

    def test_fervo_two_year_history_does_not_erase_quotes_or_other_metrics(self):
        result,_=self.analyze(ticker_data())
        self.assertEqual(result['company_name'],'Fervo Energy Company')
        self.assertEqual(result['current_price'],8)
        self.assertEqual(result['ca_cl_ratio'],2)
        self.assertEqual(result['operating_margin'],'N/A')
        self.assertEqual(result['fcf_2025'],'-30.00')
        self.assertEqual(result['fcf_2024'],'-20.00')
        self.assertEqual(result['fcf_trend'],'N/A')
        self.assertEqual(result['overall_check'],'N/A')
        self.assertNotIn('data_error',result)
        self.assertTrue(result['data_notes'])

    def test_canonical_aliases_and_unknown_symbols(self):
        for entered,resolved in [('FVRO','FRVO'),('tsmc','TSM'),('ASMI','ASMIY'),('ASML','ASML'),('ASM.AS','ASM.AS'),('UNKNOWN','UNKNOWN')]:
            with self.subTest(entered=entered):
                self.assertEqual(normalize_symbol(entered),resolved)
                result,constructor=self.analyze(ticker_data(),entered)
                self.assertEqual(result['ticker'],resolved)
                self.assertEqual(constructor.call_args.args[0],resolved)

    def test_cashflow_or_balance_fetch_failure_keeps_available_metrics(self):
        data=ticker_data()
        class Partial:
            info=data.info
            financials=data.financials
            quarterly_income_stmt=data.quarterly_income_stmt
            @property
            def balance_sheet(self):raise RuntimeError('Provider failure')
            @property
            def cashflow(self):raise RuntimeError('Provider failure')
        result,_=self.analyze(Partial())
        self.assertEqual(result['current_price'],8)
        self.assertEqual(result['operating_margin'],'N/A')
        self.assertEqual(result['ca_cl_ratio'],'N/A')
        self.assertEqual(result['fcf_trend'],'N/A')
        self.assertNotIn('data_error',result)

    def test_info_failure_does_not_hide_financial_statements_or_fake_zero_quote(self):
        data=ticker_data()
        class Partial:
            balance_sheet=data.balance_sheet
            cashflow=data.cashflow
            financials=data.financials
            quarterly_income_stmt=data.quarterly_income_stmt
            @property
            def info(self):raise RuntimeError('Provider failure')
        result,_=self.analyze(Partial(), has_quote=False)
        self.assertEqual(result['current_price'],'N/A')
        self.assertEqual(result['difference_percent'],'N/A')
        self.assertEqual(result['ca_cl_ratio'],2)
        self.assertEqual(result['operating_margin'],'N/A')
        self.assertNotIn('data_error',result)

    def test_alias_query_is_resolved_before_stock_analysis(self):
        import app
        from bs4 import BeautifulSoup
        def available(symbol, *, allow_yahoo_quote_fallback, allow_yahoo_income_fallback):
            return dict(ticker=symbol,company_name=symbol,current_price=10,pe_history=[],data_notes=['Only two annual cash-flow observations are available.'])
        with patch.object(app,'analyze_stock',side_effect=available) as analyze:
            response=app.app.test_client().post('/',data={'tickers':'FVRO,TSMC,ASMI,ASML'},follow_redirects=True)
        self.assertEqual([call.args[0] for call in analyze.call_args_list],['FRVO','TSM','ASMIY','ASML'])
        soup=BeautifulSoup(response.data,'html.parser')
        self.assertIsNone(soup.select_one('.company-data-note'))
        self.assertEqual(len(soup.select('#stockTable tbody tr')),4)


if __name__=='__main__':unittest.main()
