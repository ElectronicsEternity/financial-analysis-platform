"""Financial-story grouping, explicit periods and independent interest inputs."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
from datetime import date
import unittest
from bs4 import BeautifulSoup
from interest_service import select_annual_combined_interest, select_ttm_interest, present_interest_costs

AS_OF=date(2026,11,23)
QUARTERS=[('2026-07-01','2026-09-30'),('2026-04-01','2026-06-30'),('2026-01-01','2026-03-31'),('2025-10-01','2025-12-31')]

def facts(quarterly_capitalized=True):
    tags={}
    for tag,value in [('InterestExpenseNonoperating',10),('InterestCostsCapitalized',2)]:
        observations=[dict(start='2025-10-01',end='2026-09-30',val=value*4,filed='2026-10-20',form='10-K',accn='0000000001-26-000010')]
        if tag != 'InterestCostsCapitalized' or quarterly_capitalized:
            for index,(start,end) in enumerate(QUARTERS):
                observations.append(dict(start=start,end=end,val=value,filed='2026-10-20',form='10-Q',accn=f'0000000001-26-00000{index+1}'))
        tags[tag]={'units':{'USD':observations}}
    return {'cik':1,'facts':{'us-gaap':tags}}

class InterestPeriodTests(unittest.TestCase):
    def test_ttm_components_use_same_four_contiguous_quarters(self):
        data=facts()
        ttm=select_ttm_interest(data,AS_OF)[0]
        self.assertEqual((ttm['expense'],ttm['capitalized'],ttm['amount']),(40,8,48))
        self.assertEqual(ttm['start'],'2025-10-01')
        display=present_interest_costs(select_annual_combined_interest(data,AS_OF),[ttm],'USD')
        self.assertEqual([display['ttm'][field] for field in ['expense','capitalized','combined']],['40.00','8.00','48.00'])

    def test_annual_capitalized_does_not_substitute_for_missing_ttm(self):
        data=facts(False)
        display=present_interest_costs(select_annual_combined_interest(data,AS_OF),select_ttm_interest(data,AS_OF),'USD')
        self.assertEqual(display['ttm']['expense'],'40.00')
        self.assertEqual(display['ttm']['capitalized'],'N/A')
        self.assertEqual(display['ttm']['combined'],'N/A')
        self.assertEqual(display['annual'][0]['capitalized'],'8.00')

    def test_missing_latest_quarter_never_skips_to_older_quarter(self):
        data=facts()
        data['facts']['us-gaap']['InterestCostsCapitalized']['units']['USD'][1]['val']=None
        ttm=select_ttm_interest(data,AS_OF)[0]
        self.assertEqual(ttm['expense'],40)
        self.assertIsNone(ttm['capitalized'])
        self.assertIsNone(ttm['amount'])

    def test_gaps_and_ytd_values_are_not_summed_as_quarters(self):
        for missing in [1,2]:
            data=facts()
            observations=data['facts']['us-gaap']['InterestCostsCapitalized']['units']['USD']
            del observations[missing]
            self.assertIsNone(select_ttm_interest(data,AS_OF)[0]['capitalized'])
        data=facts()
        data['facts']['us-gaap']['InterestCostsCapitalized']['units']['USD'][1]['start']='2026-01-01'
        self.assertIsNone(select_ttm_interest(data,AS_OF)[0]['capitalized'])

    def test_different_ttm_start_dates_prevent_combination(self):
        data=facts()
        data['facts']['us-gaap']['InterestCostsCapitalized']['units']['USD'][-1]['start']='2025-10-02'
        ttm=select_ttm_interest(data,AS_OF)[0]
        self.assertEqual(ttm['expense'],40)
        self.assertEqual(ttm['capitalized'],8)
        self.assertIsNone(ttm['amount'])

    def test_missing_annual_component_keeps_other_component_visible(self):
        data=facts()
        del data['facts']['us-gaap']['InterestCostsCapitalized']
        display=present_interest_costs(select_annual_combined_interest(data,AS_OF),[],'USD')
        self.assertEqual(display['annual'][0]['expense'],'40.00')
        self.assertEqual(display['annual'][0]['capitalized'],'N/A')
        self.assertEqual(display['annual'][0]['combined'],'N/A')

    def test_wrong_currency_and_empty_data_remain_unavailable(self):
        data=facts()
        display=present_interest_costs(select_annual_combined_interest(data,AS_OF),select_ttm_interest(data,AS_OF),'EUR')
        self.assertEqual(display['ttm']['combined'],'N/A')
        self.assertTrue(all(row['expense']=='N/A' for row in display['annual']))
        self.assertEqual(len(display['annual']),3)

class FinancialTabGroupingTests(unittest.TestCase):
    def render(self, **metrics):
        from app import app
        from flask import render_template
        data=facts(False)
        row=dict(ticker='TEST',company_name='Test',financial_currency='USD',interest_costs=present_interest_costs(select_annual_combined_interest(data,AS_OF),select_ttm_interest(data,AS_OF),'USD'))
        row.update(metrics)
        with app.test_request_context('/'):
            html=render_template('index.html',results=[row],token='test')
        soup=BeautifulSoup(html,'html.parser')
        return BeautifulSoup(soup.find('template').decode_contents(),'html.parser')

    def test_five_tabs_are_ordered_with_profit_selected(self):
        detail=self.render()
        buttons=detail.select('.detail-tab')
        self.assertEqual([button.get_text(strip=True) for button in buttons],['Sales & profit','Cash & investment','Assets & liquidity','Debt & interest','Valuation'])
        self.assertEqual([button['data-tab'] for button in buttons],['profit','cash','liquidity','debt','valuation'])
        self.assertEqual([button['aria-selected'] for button in buttons],['true','false','false','false','false'])
        for button in buttons:
            self.assertIsNotNone(detail.find(id=button['aria-controls']))

    def test_each_metric_group_has_one_dedicated_home(self):
        detail=self.render()
        for panel,selector in [('profit','.growth-history-table'),('cash','.cash-generation-table'),('liquidity','.asset-snapshot'),('debt','.debt-snapshot'),('valuation','.pe-history-table')]:
            self.assertIsNotNone(detail.select_one(f'[data-panel="{panel}"] {selector}'))
            self.assertEqual(len(detail.select(selector)),1)
        self.assertIsNotNone(detail.select_one('[data-panel="debt"] .balance-history-table'))
        self.assertIsNone(detail.select_one('[data-panel="cash"] .asset-snapshot'))
        self.assertEqual(len(detail.select('.net-debt-row')),1)
        self.assertNotIn('Annual trends', detail.get_text())
        self.assertNotIn('Consecutive declines', detail.get_text())

    def test_debt_and_interest_trends_color_only_comparable_values(self):
        from balance_history_service import get_sec_balance_sheet_metrics

        balances = [
            dict(as_of=f'{year}-09-30', currency='USD', total_assets=assets,
                 total_debt={'amount': debt, 'reconciled': True})
            for year, assets, debt in [(2026, 90, 0), (2025, 100, 55), (2024, 110, 50),
                                       (2023, 105, 70), (2022, 95, 40)]
        ]
        history = get_sec_balance_sheet_metrics(dict(balances[0], annual_balances=balances))['annual']
        records = [
            dict(currency='USD', end=f'{year}-09-30', expense=expense, capitalized=capitalized,
                 amount=None if capitalized is None else expense + capitalized)
            for year, expense, capitalized in [(2026, 23, 8), (2025, 22, None), (2024, 20, 5),
                                                (2023, 20, 4), (2022, 20, 3)]
        ]
        costs = present_interest_costs(records, records[:1], 'USD')
        detail = self.render(balance_history=history, interest_costs=costs)
        debt, interest = detail.select_one('.balance-history-table'), detail.select_one('.interest-costs-table')
        self.assertEqual(len(debt.select('tbody tr')), 3)
        self.assertEqual(debt.select_one('[data-metric="total_assets"]')['class'], ['annual-trend-continued-decline'])
        debts = debt.select('[data-metric="total_debt"]')
        self.assertEqual(debts[0]['class'], ['annual-trend-favorable-decline'])
        self.assertEqual(debts[1]['class'], ['annual-trend-unfavorable-increase'])
        self.assertEqual(debt.select_one('[data-metric="assets_to_debt"]').get_text(strip=True), 'N/A')
        self.assertIsNone(debt.select_one('[data-metric="assets_to_debt"]').get('class'))
        prior_ratio = debt.select('[data-metric="assets_to_debt"]')[1]
        self.assertEqual(prior_ratio.get_text(strip=True), '1.82×')
        self.assertEqual(prior_ratio['class'], ['annual-trend-down'])
        self.assertEqual(len(interest.select('.annual-row')), 3)
        ttm = interest.select('.ttm-row td')
        self.assertEqual(ttm[0]['class'], ['annual-trend-continued-increase'])
        self.assertTrue(all(not cell.has_attr('class') for cell in ttm[1:]))
        latest, prior, oldest = interest.select('.annual-row')
        self.assertEqual(latest.select_one('[data-metric="expense_interest"]')['class'], ['annual-trend-continued-increase'])
        self.assertIsNone(latest.select_one('[data-metric="combined_interest"]').get('class'))
        self.assertEqual(prior.select_one('[data-metric="capitalized_interest"]').get_text(strip=True), 'N/A')
        for field in ('capitalized_interest', 'combined_interest'):
            cell = oldest.select_one(f'[data-metric="{field}"]')
            self.assertEqual(cell['class'], ['annual-trend-continued-increase'])
            self.assertIn('SEC Annual period:', cell['data-tooltip'])
        self.assertIsNone(detail.select_one('.debt-snapshot [class^="annual-trend-"]'))

    def test_oldest_balance_preserves_green_starting_values(self):
        history = [
            dict(period_end='2025-09-30', total_debt='95.50B', assets_to_debt=1.76),
            dict(period_end='2024-09-30', total_debt='86.87B', assets_to_debt=1.62),
            dict(period_end='N/A'),
        ]
        table = self.render(balance_history=history).select_one('.balance-history-table')
        newest, oldest, placeholder = table.select('tbody tr')
        self.assertIsNone(newest.select_one('[data-metric="total_debt"]').get('class'))
        self.assertEqual(oldest.select_one('[data-metric="total_debt"]')['class'], ['annual-trend-starting'])
        self.assertEqual(oldest.select_one('[data-metric="assets_to_debt"]')['class'], ['annual-trend-starting'])
        self.assertIsNone(placeholder.select_one('[class^="annual-trend-"]'))

    def test_ttm_interest_colors_match_year_earlier_windows(self):
        tags = {}
        for tag, amounts in [('InterestExpenseNonoperating', (7, 8, 9)), ('InterestCostsCapitalized', (4, 3, 2))]:
            observations = [
                dict(start=f'{year}-{start}', end=f'{year}-{end}', filed=f'{year}-{end}',
                     val=amount, form='10-Q', accn=f'0000000001-{year % 100:02d}-00000{quarter}')
                for year, amount in zip((2023, 2024, 2025), amounts)
                for quarter, (start, end) in enumerate(
                    [('01-01', '03-31'), ('04-01', '06-30'), ('07-01', '09-30'), ('10-01', '12-31')], 1
                )
            ]
            tags[tag] = {'units': {'USD': observations}}
        records = select_ttm_interest({'facts': {'us-gaap': tags}}, AS_OF)
        costs = present_interest_costs([], records, 'USD')
        detail = self.render(interest_costs=costs)
        cells = detail.select('.interest-costs-table .ttm-row td')
        self.assertEqual([cell.get('class', []) for cell in cells],
                         [['annual-trend-continued-increase'], ['annual-trend-favorable-decline'], []])
        self.assertIn('two consecutive year-over-year TTM comparisons', cells[0]['data-tooltip'])

    def test_ttm_interest_uses_fiscal_comparison_for_independently_available_metrics(self):
        ttm = select_ttm_interest(facts(), AS_OF)
        annual = [dict(end='2025-12-31', currency='USD', expense=30, capitalized=None, amount=None)]
        costs = present_interest_costs(annual, ttm, 'USD')
        cells = self.render(interest_costs=costs).select('.interest-costs-table .ttm-row td')
        self.assertEqual(cells[0]['class'], ['annual-trend-unfavorable-increase'])
        self.assertEqual(cells[0].get_text(strip=True), '40.00')
        self.assertIn('fiscal year ending 2025-12-31', cells[0]['data-tooltip'])
        self.assertFalse(cells[1].has_attr('class'))
        self.assertFalse(cells[2].has_attr('class'))

    def test_valuation_history_colors_price_pe_eps_and_growth_only_in_history(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from unittest.mock import patch
        import pandas as pd
        from pe_service import get_pe_metrics

        years = list(range(2026, 2018, -1))
        earnings = [7, 9, 10, 8, 6, 4, 2, 0.5]
        annual = [dict(end=f'{year}-09-30', val=eps, filed=f'{year}-11-05', currency='USD', source='SEC')
                  for year, eps in zip(years, earnings)]
        prices = pd.DataFrame({'Close': [210, 180, 100, 120, 90, 100, 70, 20], 'Stock Splits': 0},
                              index=pd.to_datetime([item['end'] for item in annual]))
        ticker = SimpleNamespace(ticker='TEST', history=lambda **kwargs: prices)
        with patch('pe_service.get_annual_eps', return_value=annual):
            metrics = get_pe_metrics(ticker, {'currency': 'USD'}, datetime(2026, 12, 1, tzinfo=timezone.utc))
        panel = self.render(**metrics).select_one('[data-panel="valuation"]')
        rows = panel.select('.pe-history-table tbody tr')
        self.assertEqual(len(rows), 5)
        self.assertEqual([cell['class'] for cell in rows[0].select('[data-metric]')], [
            ['annual-trend-up'], ['annual-trend-up'], ['annual-trend-continued-decline'], ['annual-trend-continued-decline'],
        ])
        self.assertEqual(rows[-1].select_one('[data-metric="eps_growth"]')['class'], ['annual-trend-continued-decline'])
        self.assertIn('Diluted EPS (USD):', rows[0].select_one('[data-metric="pe"]')['data-tooltip'])
        self.assertIsNone(panel.select_one('.pe-current-table [class^="annual-trend-"]'))

    def test_interest_components_have_independent_values_and_period_tooltips(self):
        detail=self.render()
        debt=detail.select_one('[data-panel="debt"]')
        table=debt.select_one('.interest-costs-table')
        self.assertEqual([th.get_text(strip=True) for th in table.select('thead th')],['Period','Expensed interest','Capitalized interest','Combined interest'])
        self.assertEqual([td.get_text(strip=True) for td in table.select('.ttm-row td')],['40.00','N/A','N/A'])
        self.assertEqual([td.get_text(strip=True) for td in table.select('.annual-row')[0].select('td')],['40.00','8.00','48.00'])
        self.assertIn('2025-10-01 to 2026-09-30',table.select_one('[data-metric="expense_interest"]')['data-tooltip'])
        self.assertNotIn('Combined interest',debt.select_one('.balance-history-table').get_text())

if __name__=='__main__':
    unittest.main()
