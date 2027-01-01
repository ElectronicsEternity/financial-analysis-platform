"""Annual SEC interest components, strict period/currency matching and display."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch
import unittest

import pandas as pd
from bs4 import BeautifulSoup
from interest_service import select_annual_combined_interest, attach_combined_interest

AS_OF = date(2026, 11, 23)
ACCESSION = '0000723125-26-000023'


def fact(value, start='2025-10-01', end='2026-09-30', filed='2026-10-20', accession=ACCESSION, form='10-K'):
    return dict(val=value, start=start, end=end, filed=filed, accn=accession, form=form)


def payload(expense=106000000, capitalized=383000000, currency='USD'):
    tags = {'InterestExpenseNonoperating': {'units': {currency: [fact(expense)]}}}
    if capitalized is not None:
        tags['InterestCostsCapitalized'] = {'units': {currency: [fact(capitalized)]}}
    return {'cik':723125, 'facts':{'us-gaap':tags}}


class CombinedInterestTests(unittest.TestCase):
    def select(self, data):
        return select_annual_combined_interest(data, AS_OF)

    def test_combines_expensed_and_capitalized_interest_and_formats_units(self):
        records = self.select(payload())
        self.assertEqual(records[0]['amount'], 489000000)
        history = [{'period_end':'2026-09-30', 'currency':'USD'}]
        attach_combined_interest(history, records)
        self.assertEqual(history[0]['combined_interest'], '489.00M')
        self.assertIn('/723125/', history[0]['combined_interest_source']['source_url'])

    def test_explicit_zero_is_valid_but_missing_capitalized_is_not_zero(self):
        self.assertEqual(self.select(payload(capitalized=0))[0]['amount'], 106000000)
        self.assertIsNone(self.select(payload(capitalized=None))[0]['amount'])

    def test_different_filing_period_or_currency_never_combined(self):
        for field, value in [('accn','0000723125-26-000024'), ('start','2025-09-30'), ('end','2026-09-29')]:
            with self.subTest(field=field):
                data = payload()
                data['facts']['us-gaap']['InterestCostsCapitalized']['units']['USD'][0][field] = value
                self.assertTrue(all(row['amount'] is None for row in self.select(data)))
        data = payload()
        cap = data['facts']['us-gaap']['InterestCostsCapitalized']['units']
        cap['EUR'] = cap.pop('USD')
        self.assertTrue(all(row['amount'] is None for row in self.select(data)))

    def test_quarterly_ytd_future_and_instant_values_not_annual(self):
        for updates in [dict(form='10-Q'), dict(start='2026-01-01'), dict(filed='2026-12-01')]:
            with self.subTest(updates=updates):
                data = payload()
                for concept in data['facts']['us-gaap'].values():
                    concept['units']['USD'][0].update(updates)
                self.assertEqual(self.select(data), [])
        data = payload()
        for concept in data['facts']['us-gaap'].values():
            del concept['units']['USD'][0]['start']
        self.assertEqual(self.select(data), [])

    def test_conflicting_values_and_invalid_components_not_summed(self):
        for value in [None, -1, float('inf'), float('nan'), True]:
            with self.subTest(value=value):
                self.assertIsNone(self.select(payload(expense=value))[0]['amount'])
        data = payload()
        data['facts']['us-gaap']['InterestExpense'] = {'units':{'USD':[fact(999)]}}
        self.assertIsNone(self.select(data)[0]['amount'])

    def test_latest_partial_filing_does_not_borrow_old_component(self):
        data = payload()
        data['facts']['us-gaap']['InterestExpenseNonoperating']['units']['USD'].append(fact(200000000, filed='2026-11-01', accession='0000723125-26-000024', form='10-K/A'))
        record = self.select(data)[0]
        self.assertEqual(record['expense'], 200000000)
        self.assertIsNone(record['capitalized'])
        self.assertIsNone(record['amount'])

    def test_latest_complete_revision_is_used(self):
        data = payload()
        for tag, value in [('InterestExpenseNonoperating',200000000), ('InterestCostsCapitalized',300000000)]:
            data['facts']['us-gaap'][tag]['units']['USD'].append(fact(value, filed='2026-11-01', accession='0000723125-26-000024', form='10-K/A'))
        self.assertEqual(self.select(data)[0]['amount'], 500000000)

    def test_annual_years_are_kept_separate(self):
        data = payload()
        for tag, value in [('InterestExpenseNonoperating',477000000), ('InterestCostsCapitalized',321000000)]:
            data['facts']['us-gaap'][tag]['units']['USD'].append(fact(value, start='2024-10-01', end='2025-09-30'))
        history = [{'period_end':'2026-09-30','currency':'USD'}, {'period_end':'2025-09-30','currency':'USD'}]
        attach_combined_interest(history, self.select(data))
        self.assertEqual([row['combined_interest'] for row in history], ['489.00M','798.00M'])

    def test_normalized_dates_match_only_once_within_seven_days(self):
        records = self.select(payload())
        rows = [{'period_end':'2026-10-03','currency':'USD'}, {'period_end':'2026-10-31','currency':'USD'}, {'period_end':'2026-09-30','currency':'EUR'}]
        attach_combined_interest(rows, records)
        self.assertEqual([row['combined_interest'] for row in rows], ['489.00M','N/A','N/A'])
        duplicate = [dict(records[0]), dict(records[0], end='2026-09-29')]
        attach_combined_interest(rows, duplicate)
        self.assertEqual(rows[0]['combined_interest'], 'N/A')

    def test_standard_expense_tag_supported_but_not_cash_or_net_interest(self):
        data = payload()
        tags = data['facts']['us-gaap']
        tags['InterestExpense'] = tags.pop('InterestExpenseNonoperating')
        self.assertEqual(self.select(data)[0]['amount'], 489000000)
        for name in ['InterestPaid', 'InterestAndDebtExpense', 'InterestIncomeExpenseNet']:
            changed = payload()
            tags = changed['facts']['us-gaap']
            tags[name] = tags.pop('InterestExpenseNonoperating')
            self.assertIsNone(self.select(changed)[0]['amount'])


class CombinedInterestIntegrationTests(unittest.TestCase):
    def test_asset_snapshot_reuses_one_company_facts_request(self):
        import sec_service
        data = payload()
        data['facts']['us-gaap']['Assets'] = {'units':{'USD':[dict(val=1000000000, end='2026-09-30', filed='2026-10-20', accn=ACCESSION, form='10-K')]}}
        with patch.object(sec_service, '_company_cik', return_value='0000723125'), patch.object(sec_service, '_get_json', return_value=data) as get_json:
            result = sec_service.get_asset_snapshot('MU', AS_OF)
        get_json.assert_called_once()
        self.assertEqual(result['annual_combined_interest'][0]['amount'], 489000000)

    def test_stock_analysis_column_order_and_tooltip_keep_only_combined_amount(self):
        from stock_service import analyze_stock
        annual = pd.DataFrame([[1000000000], [100000000], [50000000]], index=['Total Assets', 'Total Debt', 'Cash And Cash Equivalents'], columns=pd.to_datetime(['2026-09-30']))
        ticker = SimpleNamespace(info={'longName':'Test','currentPrice':10,'financialCurrency':'USD'}, balance_sheet=annual,
                                 quarterly_income_stmt=pd.DataFrame(), financials=pd.DataFrame(), cashflow=pd.DataFrame(), quarterly_cashflow=pd.DataFrame())
        assets = {'as_of':'2026-09-30','currency':'USD','total_assets':1000000000,'current_assets':None,'noncurrent_assets':None,
                  'cash_and_equivalents':50000000,'borrowings':None,'source_url':'https://example.com/filing', 'annual_combined_interest':select_annual_combined_interest(payload(), AS_OF)}
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_pe_metrics', return_value={}), patch('stock_service.get_asset_snapshot', return_value=assets):
            result = analyze_stock('TEST')
        self.assertEqual(result['balance_history'][0]['combined_interest_raw'], 489000000)
        from app import app
        from flask import render_template
        with app.test_request_context('/'):
            html = render_template('index.html', results=[result], token='test')
        soup = BeautifulSoup(html,'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        table = detail.select_one('.balance-history-table')
        self.assertEqual([th.get_text(' ',strip=True) for th in table.select('thead th')], ['Financial year','Total assets','Total debt','Assets / Debt'])
        table = detail.select_one('.interest-costs-table')
        self.assertEqual(table.select('.annual-row')[0].select('td')[-1].get_text(strip=True), '489.00M')
        self.assertIn('2025-10-01 to 2026-09-30',table.select('.annual-row')[0].select_one('[data-metric="combined_interest"]')['data-tooltip'])
        self.assertIn('not cash interest paid',table.select('thead th')[-1]['data-tooltip'])
        self.assertEqual(len(table.select('thead th')),4)


if __name__ == '__main__':
    unittest.main()
