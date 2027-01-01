"""Regression checks for real operating profit, matched periods and missing data."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
import unittest
from types import SimpleNamespace
import pandas as pd
from margin_service import get_operating_margin, get_annual_operating_margins

DATES = pd.to_datetime(['2026-09-30','2026-06-30','2026-03-31','2025-12-31'])

def statement(income=(20,20,20,20), revenue=(100,100,100,100), dates=DATES,
              income_label='Operating Income', revenue_label='Total Revenue'):
    return pd.DataFrame({income_label:income,revenue_label:revenue},index=dates).T

class MarginTests(unittest.TestCase):
    def calculate(self, quarterly=None, annual=None):
        return get_operating_margin(SimpleNamespace(
            quarterly_income_stmt=quarterly if quarterly is not None else pd.DataFrame(),
            financials=annual if annual is not None else pd.DataFrame()))

    def test_valid_ttm_is_ratio_of_sums_not_average_margins(self):
        r=self.calculate(statement((10,20,30,40),(100,200,100,100)))
        self.assertEqual(r['operating_margin'],20)
        self.assertEqual(r['operating_income'],'100.00')
        self.assertEqual(r['operating_margin_period'],'TTM')
        self.assertEqual(r['operating_margin_period_end'],'2026-09-30')

    def test_reject_nonoperating_profit_substitutions(self):
        for label in ['EBIT','Pretax Income','Pre-Tax Income','Income Before Tax','Net Income','Normalized Income']:
            with self.subTest(label=label):
                self.assertEqual(self.calculate(statement(income_label=label))['operating_margin'],'N/A')

    def test_reject_net_interest_income_as_total_revenue(self):
        self.assertEqual(self.calculate(statement(revenue_label='Net Interest Income'))['operating_margin'],'N/A')

    def test_incomplete_quarters_never_fall_back_to_annual(self):
        annual=statement((30,),(200,),DATES[:1])
        r=self.calculate(statement((20,20),(100,100),DATES[:2]),annual)
        self.assertEqual(r['operating_margin'],'N/A')
        self.assertEqual(r['operating_margin_period'],'N/A')
        self.assertEqual(r['total_revenue'],'N/A')

    def test_missing_nonfinite_or_bad_values_are_not_silently_summed(self):
        for value in [None,float('nan'),float('inf'),float('-inf'),'bad']:
            for field in ['income','revenue']:
                with self.subTest(value=value,field=field):
                    self.assertEqual(self.calculate(statement(**{field:[value,20,20,20]}))['operating_margin'],'N/A')

    def test_zero_and_negative_revenue_are_unavailable(self):
        for revenue in [(0,0,0,0),(-1,100,100,100),(0,100,100,100)]:
            self.assertEqual(self.calculate(statement(revenue=revenue))['operating_margin'],'N/A')

    def test_negative_and_zero_operating_income_remain_valid(self):
        self.assertEqual(self.calculate(statement(income=(-10,-10,-10,-10)))['operating_margin'],-10)
        self.assertEqual(self.calculate(statement(income=(0,0,0,0)))['operating_margin'],0)

    def test_dates_sorted_before_selecting_latest_four(self):
        df=statement();df[pd.Timestamp('2025-09-30')]=[999,1]
        self.assertEqual(self.calculate(df[df.columns[::-1]])['operating_margin'],20)

    def test_missing_duplicate_and_invalid_dates_rejected(self):
        for dates in [pd.to_datetime(['2026-09-30','2026-06-30','2025-12-31','2025-09-30']),
                      pd.to_datetime(['2026-09-30','2026-06-30','2026-06-30','2025-12-31']),
                      ['bad','2026-06-30','2026-03-31','2025-12-31']]:
            self.assertEqual(self.calculate(statement(dates=dates))['operating_margin'],'N/A')

    def test_annual_does_not_use_older_column_or_mix_partial_inputs(self):
        annual=statement((None,40),(100,200),DATES[:2])
        self.assertEqual(self.calculate(annual=annual)['operating_margin'],'N/A')
        self.assertEqual(self.calculate(statement(income_label='Net Income'),annual)['operating_margin'],'N/A')

    def test_provider_error_does_not_use_annual(self):
        class Ticker:
            @property
            def quarterly_income_stmt(self):raise RuntimeError('provider failure')
            financials=statement((40,),(200,),DATES[:1])
        self.assertEqual(get_operating_margin(Ticker())['operating_margin'],'N/A')

    def test_operating_income_as_reported_supported(self):
        self.assertEqual(self.calculate(statement(income_label='Operating Income As Reported'))['operating_margin'],20)

    def test_badge_boundaries_in_main_table(self):
        from app import app
        from bs4 import BeautifulSoup
        rows=[dict(ticker='TEST',company_name='Test',operating_margin=value, operating_margin_period='TTM', operating_margin_period_end='2026-09-30')
              for value in [15.01,15,7,6.99,-5,'N/A']]
        with app.test_request_context('/'):
            from flask import render_template
            html=render_template('index.html',results=rows,summary='',token='test')
        soup=BeautifulSoup(html,'html.parser')
        for row,expected in zip(soup.select('#stockTable tbody tr'),
                                ['status-good','status-warning','status-warning','status-danger','status-danger','status-neutral']):
            self.assertIn(expected,row.select_one('td[data-key="operating_margin"]').span['class'])
