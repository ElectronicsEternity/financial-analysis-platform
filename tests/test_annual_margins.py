"""Year-specific profit/revenue pairing, missing data and stock-service wiring."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import pandas as pd
from margin_service import get_annual_operating_margins, get_operating_margin, align_annual_margin_dates

DATES=pd.to_datetime(['2026-09-26','2025-09-27','2024-09-28','2023-09-30'])


def annual(income=(30,20,-5,999),revenue=(200,100,100,1),income_label='Operating Income'):
    return pd.DataFrame([income,revenue],index=[income_label,'Total Revenue'],columns=DATES)


class AnnualMarginTests(unittest.TestCase):
    def test_latest_three_years_sorted_with_each_years_own_inputs(self):
        data=annual()
        result=get_annual_operating_margins(SimpleNamespace(financials=data[data.columns[::-1]]))
        self.assertEqual([r['operating_margin_period_end'] for r in result],['2026-09-26','2025-09-27','2024-09-28'])
        self.assertEqual([r['operating_margin'] for r in result],[15,20,-5])
        self.assertTrue(all(r['operating_margin_period']=='Annual' for r in result))

    def test_missing_latest_values_do_not_borrow_older_inputs(self):
        result=get_annual_operating_margins(SimpleNamespace(financials=annual(income=(None,20,-5,999))))
        self.assertEqual(result[0]['operating_margin'],'N/A')
        self.assertEqual(result[0]['operating_margin_period_end'],'2026-09-26')
        self.assertEqual(result[1]['operating_margin'],20)

    def test_invalid_revenue_or_nonoperating_profit_does_not_create_margin(self):
        for bad in [0,-100,float('nan'),float('inf')]:
            with self.subTest(revenue=bad):
                result=get_annual_operating_margins(SimpleNamespace(financials=annual(revenue=(bad,100,100,1))))
                self.assertEqual(result[0]['operating_margin'],'N/A')
        result=get_annual_operating_margins(SimpleNamespace(financials=annual(income_label='Net Income')))
        self.assertTrue(all(r['operating_margin']=='N/A' for r in result))

    def test_one_available_year_does_not_fabricate_missing_dates(self):
        result=get_annual_operating_margins(SimpleNamespace(financials=annual().iloc[:,:1]))
        self.assertEqual(len(result),3)
        self.assertEqual(result[0]['operating_margin'],15)
        self.assertEqual([r['operating_margin_period_end'] for r in result[1:]],['N/A','N/A'])

    def test_duplicate_dates_and_provider_errors_remain_safe(self):
        df=annual();df.columns=[DATES[0],DATES[0],DATES[2],DATES[3]]
        result=get_annual_operating_margins(SimpleNamespace(financials=df))
        self.assertTrue(all(r['operating_margin']=='N/A' for r in result))
        class Unavailable:
            @property
            def financials(self):raise RuntimeError('Provider unavailable')
        self.assertEqual(len(get_annual_operating_margins(Unavailable())),3)

    def test_current_ttm_and_annual_history_keep_separate_periods(self):
        quarters=pd.DataFrame([[10,10,10,10],[100,100,100,100]],index=['Operating Income','Total Revenue'],
                              columns=pd.to_datetime(['2026-09-26','2026-06-27','2026-03-28','2025-12-27']))
        ticker=SimpleNamespace(financials=annual(),quarterly_income_stmt=quarters)
        self.assertEqual(get_operating_margin(ticker)['operating_margin'],10)
        self.assertEqual(get_annual_operating_margins(ticker)[0]['operating_margin'],15)

    def test_stock_analysis_returns_history_without_changing_screening_rule(self):
        from stock_service import analyze_stock
        quarters=pd.DataFrame([[20]*4,[100]*4],index=['Operating Income','Total Revenue'],
                              columns=pd.to_datetime(['2026-09-26','2026-06-27','2026-03-28','2025-12-27']))
        ticker=SimpleNamespace(info={'currentPrice':100,'fiftyTwoWeekHigh':110,'longName':'Test Company'},
            balance_sheet=pd.DataFrame([[600],[200]],index=['Current Assets','Current Liabilities'],columns=DATES[:1]),
            financials=annual(),quarterly_income_stmt=quarters,
            cashflow=pd.DataFrame([[3,2,1]],index=['Free Cash Flow'],columns=DATES[:3]))
        with patch('stock_service.yf.Ticker',return_value=ticker),patch('stock_service.yahoo_session'),patch('stock_service.get_pe_metrics',return_value={}),patch('stock_service.get_asset_snapshot',return_value=None):
            result=analyze_stock('TEST', allow_yahoo_income_fallback=True)
        self.assertEqual(result['operating_margin'],20)
        self.assertEqual([r['operating_margin'] for r in result['operating_margin_history']],[15,20,-5])
        self.assertEqual(result['overall_check'],'GOOD')


class AnnualDateTests(unittest.TestCase):
    def test_month_end_dates_align_to_already_collected_sec_periods(self):
        history=[dict(operating_margin_period_end='2026-09-30')]
        align_annual_margin_dates(history,[dict(eps_date='2026-09-26')])
        self.assertEqual(history[0]['annual_statement_date'],'2026-09-30')
        self.assertEqual(history[0]['operating_margin_period_end'],'2026-09-26')
        self.assertTrue(history[0]['financial_year_end_confirmed'])

    def test_no_matching_or_ambiguous_period_does_not_claim_confirmed_date(self):
        for eps in [[],[dict(eps_date='2026-08-31')],[dict(eps_date='2026-09-26'),dict(eps_date='2026-09-27')]]:
            history=[dict(operating_margin_period_end='2026-09-30')]
            align_annual_margin_dates(history,eps)
            self.assertEqual(history[0]['operating_margin_period_end'],'2026-09-30')
            self.assertFalse(history[0]['financial_year_end_confirmed'])
