"""Real-browser regression checks; optional local Playwright installation."""
import os
os.environ.setdefault("OPENAI_API_KEY","test-placeholder")
import sys
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
TOOLS=ROOT/"output"/"ui-test-tools"
if TOOLS.exists():sys.path.insert(0,str(TOOLS))
try:
    from playwright.sync_api import sync_playwright
    BROWSER_AVAILABLE=True
except ImportError:
    BROWSER_AVAILABLE=False

@unittest.skipUnless(BROWSER_AVAILABLE,"Install Playwright for browser UI checks")
class CompanyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app
        from werkzeug.serving import make_server
        from pe_service import empty_pe_data
        from cash_generation_service import get_cash_generation
        from balance_history_service import get_balance_sheet_metrics
        from interest_service import present_interest_costs
        import pandas as pd
        cls.module=app
        cls.rows=[]
        for ticker,name,pe,growth in [("AAPL","Apple",30,20),("NVDA","Nvidia",10,40),("BAD","ERROR","N/A","N/A")]:
            row=dict(ticker=ticker,company_name=name,company_description="Test company",current_price=100,high_52week=110,difference_percent=(-30 if ticker=="NVDA" else "N/A" if ticker=="BAD" else -9.09),current_assets="5.00B",current_liabilities="3.00B",ca_cl_ratio=1.67,operating_income="2.00B",total_revenue="10.00B",operating_margin=20,operating_income_source="Operating Income",total_revenue_source="Total Revenue",fcf_2025="3.00B",fcf_2024="2.00B",fcf_2023="1.00B",fcf_trend="GOOD",overall_check="GOOD",fcf_periods=[dict(year=2026,value="3.00B"),dict(year=2025,value="2.00B"),dict(year=2024,value="1.00B")])
            cash_annual = pd.DataFrame([[100000000, 80000000, 60000000], [-40000000, -20000000, -10000000]], index=['Operating Cash Flow', 'Capital Expenditure'], columns=pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30']))
            cash_quarters = pd.DataFrame([[25000000]*4, [-10000000]*4], index=['Operating Cash Flow', 'Capital Expenditure'], columns=pd.to_datetime(['2026-09-30', '2026-06-30', '2026-03-31', '2025-12-31']))
            row['cash_generation'] = get_cash_generation(cash_annual, cash_quarters)
            balance = pd.DataFrame([[12000000000, 10000000000, 8000000000], [4000000000, 5000000000, 2000000000], [1000000000, 2000000000, 3000000000]], index=['Total Assets', 'Total Debt', 'Cash And Cash Equivalents'], columns=pd.to_datetime(['2026-09-30', '2025-09-30', '2024-09-30']))
            balance_metrics = get_balance_sheet_metrics(balance, 'USD')
            row['balance_history'] = balance_metrics['annual']
            row['net_debt'] = dict(balance_metrics['net_debt'],period_label='Balance sheet',source_provider='SEC')
            annual_interest=[dict(currency='USD',start=f'{year-1}-10-01',end=f'{year}-09-30',expense=106000000,capitalized=383000000,amount=489000000,source_url='https://example.com/filing') for year in [2026,2025,2024]]
            ttm_interest=[dict(currency='USD',end='2026-09-30',expense=106000000,capitalized=None,amount=None,expense_source=dict(start='2025-10-01',end='2026-09-30'),capitalized_source=None)]
            row['interest_costs']=present_interest_costs(annual_interest,ttm_interest,'USD')
            row.update(operating_margin_period='TTM', operating_margin_period_end='2026-09-30', financial_period='TTM', financial_period_end='2026-09-30', net_income='1.50B')
            row.update(empty_pe_data());row.update(trailing_pe=pe,forward_pe=15,pe_price=100,trailing_eps=(100/pe if isinstance(pe,(int,float)) else "N/A"),forward_eps=100/15)
            for i,item in enumerate(row["pe_history"]):item.update(eps_date=f"{2026-i}-09-26",date=f"{2026-i}-09-25",pe=pe,eps=5,eps_growth=growth,price=100)
            row['operating_margin_history']=[dict(operating_margin_period_end=end,operating_margin=margin,operating_margin_period='Annual',financial_year_end_confirmed=True,operating_income_source='Operating Income',total_revenue_source='Total Revenue') for end,margin in [('2026-09-26',20),('2025-09-27',10),('2024-09-28',5)]]
            if ticker == "NVDA":
                row['sec_assets'] = {
                    'as_of': '2026-08-01', 'currency': 'USD',
                    'source_url': 'https://www.sec.gov/Archives/edgar/data/1045810/example',
                    'borrowings': {'display_amount': '3.00B', 'display_ratio': '25.00%',
                                   'reconciled': False, 'basis': 'long-term debt'},
                    'display': {'total_assets': '12.00B', 'current_assets': '8.00B',
                                'noncurrent_assets': '4.00B', 'cash_and_equivalents': '2.00B'},
                }
            cls.rows.append(row)
        cls.server=make_server("127.0.0.1",0,app.app,threaded=True)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base=f"http://127.0.0.1:{cls.server.server_port}"
        cls.playwright=sync_playwright().start()
        executable=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        cls.browser=cls.playwright.chromium.launch(executable_path=executable,headless=True)
        cls.output=ROOT/"output"/"company-panel";cls.output.mkdir(parents=True,exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close();cls.playwright.stop();cls.server.shutdown();cls.thread.join(timeout=5)
        cls.module.result_store.pop("ui-test",None)

    def setUp(self):
        switch=patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'true'})
        switch.start();self.addCleanup(switch.stop)
        self.module.result_store["ui-test"]=(deepcopy(self.rows),"<p>Test summary</p>","")
        self.context=self.browser.new_context(viewport={"width":1440,"height":1000},color_scheme="light")
        # Fulfill same-origin requests through Flask directly. This still runs
        # the real browser and JavaScript without flaky Windows loopback proxies.
        client=self.module.app.test_client()
        def serve_local(route):
            req=route.request;url=urlsplit(req.url)
            target=url.path+('?' + url.query if url.query else '')
            headers={k:v for k,v in req.headers.items() if k.lower() not in ('host','content-length','if-none-match','if-modified-since')}
            response=client.open(target,method=req.method,data=req.post_data,headers=headers,base_url=self.base)
            try:
                route.fulfill(status=response.status_code,headers=dict(response.headers),body=response.data)
            finally:
                response.close()
        self.context.route(self.base+'/**',serve_local)
        self.page=self.context.new_page();self.errors=[]
        self.page.on("pageerror",lambda error:self.errors.append(str(error)))
        self.page.goto(self.base+"/?token=ui-test",wait_until="domcontentloaded")
        self.page.locator('#companyPanel h2').wait_for()
        self.page.locator('#companyPanel [data-tab="valuation"]').click()

    def tearDown(self):
        self.assertEqual(self.errors,[])
        self.context.close()

    def test_selection_tabs_keyboard_and_close(self):
        page=self.page
        page.locator('.company-select[data-company-index="1"]').click()
        self.assertEqual(page.locator('#companyPanel h2').inner_text(),'Nvidia')
        page.locator('#companyPanel [data-tab="profit"]').click()
        self.assertTrue(page.locator('#companyPanel [data-panel="profit"]').is_visible())
        page.locator('#companyPanel [data-tab="profit"]').press('ArrowRight')
        self.assertTrue(page.locator('#companyPanel [data-panel="cash"]').is_visible())
        self.assertEqual(page.locator('#companyPanel [data-panel="cash"] h3').all_text_contents()[:2],['Cash generation & investment','Annual free cash flow'])
        page.locator('#companyPanel [data-tab="liquidity"]').click()
        liquidity=page.locator('#companyPanel [data-panel="liquidity"]')
        self.assertEqual(liquidity.locator('dl').first.locator('dt').all_text_contents(),['Current assets','Current liabilities','Current ratio'])
        self.assertEqual(liquidity.locator('.asset-snapshot dd').all_text_contents(),['12.00B','8.00B','4.00B','2.00B'])
        page.locator('#companyPanel [data-tab="debt"]').click()
        debt=page.locator('#companyPanel .debt-snapshot')
        self.assertIn('2026-08-01',debt.inner_text())
        self.assertEqual(debt.locator('dt').all_text_contents(),['Identified borrowings','Borrowings / total assets','Total debt','Operating lease liabilities','Net debt'])
        self.assertIn('Identified borrowings may not reflect total debt.',debt.inner_text())
        page.keyboard.press('Escape')
        self.assertFalse(page.locator('#companyPanel').is_visible())
        page.locator('.company-select[data-company-index="0"]').click()
        self.assertTrue(page.locator('#companyPanel [data-panel="debt"]').is_visible())

    def test_sort_filter_and_selected_company_reconciliation(self):
        page=self.page
        page.locator('th[data-key="difference_percent"] .sort-button').click()
        self.assertEqual(page.locator('#stockTable tbody tr').first.get_attribute('data-company-index'),"1")
        self.assertEqual(page.locator('#stockTable tbody tr').last.get_attribute('data-company-index'),"2")
        page.locator('th[data-key="difference_percent"] .filter-icon').click()
        page.locator('.filter-operator').select_option('<')
        page.locator('.filter-value').fill('-20')
        page.locator('#filterPopup').get_by_role('button',name='Apply',exact=True).click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),1)
        self.assertEqual(page.locator('#companyPanel h2').inner_text(),"Nvidia")
        page.locator('#analysisForm').get_by_role('button',name='Clear filters',exact=True).click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),3)
        page.locator('th[data-key="fcf_trend"] .filter-icon').click()
        page.locator('#filterPopup .filter-option').filter(has_text='GOOD').click()
        page.keyboard.press('Escape')
        page.locator('#analysisForm').get_by_role('button',name='Clear filters',exact=True).click()
        page.locator('th[data-key="difference_percent"] .filter-icon').click()
        page.locator('.filter-value').fill('100')
        page.locator('#filterPopup').get_by_role('button',name='Apply',exact=True).click()
        self.assertTrue(page.locator('#noResults').is_visible())
        self.assertFalse(page.locator('#companyPanel').is_visible())

    def test_responsive_theme_and_detailed_columns(self):
        page=self.page
        self.assertEqual(page.locator('#stockTable thead th:visible').count(),5)
        self.assertTrue(page.locator('th[data-key="difference_percent"]').is_visible())
        self.assertFalse(page.locator('th[data-key="trailing_pe"]').is_visible())
        self.assertIn('Current trailing P/E (TTM)',page.locator('#companyPanel [data-panel="valuation"]').inner_text())
        page.get_by_role('button',name='Show detailed columns',exact=True).click()
        self.assertEqual(page.locator('#stockTable thead th:visible').count(),16)
        page.get_by_role('button',name='Hide detailed columns',exact=True).click()
        page.get_by_role('button',name='Dark mode',exact=True).click()
        page.reload();page.locator('#companyPanel h2').wait_for()
        self.assertTrue(page.locator('body').evaluate('(e)=>e.classList.contains("dark-mode")'))
        page.get_by_role('button',name='Light mode',exact=True).click()
        page.screenshot(path=str(self.output/'desktop.png'),full_page=True)
        for width in [1024,390,320]:
            page.set_viewport_size({"width":width,"height":900})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            page.locator('#companyPanel [data-tab="valuation"]').click()
        page.screenshot(path=str(self.output/'mobile.png'),full_page=True)

    def test_empty_page_and_followup(self):
        page=self.page
        with patch.object(self.module,'ask_custom_question',return_value='<p>Local test answer</p>') as ask:
            page.get_by_label('Question for AI').fill('Compare these companies')
            page.get_by_role('button',name='Ask AI',exact=True).click()
            page.wait_for_url('**/?token=ui-test')
            self.assertIn('Local test answer',page.locator('.ai-content').last.inner_text())
            self.assertTrue(ask.called)
        page.goto(self.base)
        self.assertTrue(page.get_by_text('Start with the companies you follow').is_visible())
        page.locator('#analysisForm').get_by_role('button',name='Clear filters',exact=True).click()
        page.keyboard.press('Escape')

    def test_margin_badges_and_numeric_controls(self):
        cases=[(15.01,'status-good'),(15,'status-warning'),(7,'status-warning'),(6.99,'status-danger'),(-10,'status-danger'),('N/A','status-neutral')]
        rows=[]
        for index,(value,_) in enumerate(cases):
            row=deepcopy(self.rows[0]);row.update(ticker=f'M{index}',operating_margin=value)
            rows.append(row)
        self.module.result_store['ui-test']=(rows,'','')
        page=self.page;page.reload()
        for index,(_,expected) in enumerate(cases):
            badge=page.locator(f'#stockTable tbody tr[data-company-index="{index}"] td[data-key="operating_margin"] .status-label')
            self.assertIn(expected,badge.get_attribute('class'))
            self.assertGreater(float(badge.evaluate('(e)=>getComputedStyle(e).borderRadius').replace('px','')),0)
        page.locator('th[data-key="operating_margin"] .sort-button').click()
        self.assertEqual(page.locator('#stockTable tbody tr').first.get_attribute('data-company-index'),'4')
        self.assertEqual(page.locator('#stockTable tbody tr').last.get_attribute('data-company-index'),'5')
        page.locator('th[data-key="operating_margin"] .filter-icon').click()
        page.locator('.filter-operator').select_option('>')
        page.locator('.filter-value').fill('15')
        page.locator('#filterPopup').get_by_role('button',name='Apply',exact=True).click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),1)
        page.locator('#analysisForm').get_by_role('button',name='Clear filters',exact=True).click()
        page.locator('#companyPanel [data-tab="profit"]').click()
        self.assertEqual(page.locator('#companyPanel .growth-history-table .ttm-row td').all_text_contents(), ['10.00B', '2.00B', '1.50B'])
        page.screenshot(path=str(self.output/'margin-badges.png'),full_page=True)
        page.get_by_role('button',name='Dark mode',exact=True).click()
        self.assertEqual(page.locator('#stockTable .status-warning').first.evaluate('(e)=>getComputedStyle(e).color'),'rgb(240, 208, 120)')

    def test_compact_valuation_tooltips(self):
        page=self.page
        pe=page.locator('#companyPanel .pe-history-table th').nth(2)
        eps=page.locator('#companyPanel .pe-history-table th').nth(3)
        tooltip=page.locator('#metricTooltip')
        self.assertIsNone(pe.get_attribute('title'))
        pe.hover();tooltip.wait_for(state='visible')
        self.assertIn('each $1 of annual earnings',tooltip.inner_text())
        box=tooltip.bounding_box()
        self.assertLessEqual(box['width'],280)
        self.assertGreater(box['height'],70)
        self.assertEqual(tooltip.evaluate('(e)=>getComputedStyle(e).whiteSpace'),'normal')
        page.screenshot(path=str(self.output/'compact-pe-tooltip.png'))
        page.keyboard.press('Escape')
        self.assertFalse(tooltip.is_visible())
        self.assertTrue(page.locator('#companyPanel').is_visible())
        eps.focus();tooltip.wait_for(state='visible')
        self.assertEqual(tooltip.inner_text(),"The company’s business profit divided by its average number of shares. It reflects profit from the business, not money raised by selling shares")
        self.assertEqual(eps.get_attribute('aria-describedby'),'metricTooltip')
        page.keyboard.press('Escape')
        page.get_by_role('button',name='Dark mode',exact=True).click()
        for width in [390,320]:
            page.set_viewport_size({'width':width,'height':900})
            eps.scroll_into_view_if_needed();eps.hover();tooltip.wait_for(state='visible')
            box=tooltip.bounding_box()
            self.assertGreaterEqual(box['x'],0)
            self.assertLessEqual(box['x']+box['width'],width)
            self.assertGreaterEqual(box['y'],0)
            self.assertLessEqual(box['y']+box['height'],900)
            page.keyboard.press('Escape')
        page.locator('.company-select[data-company-index="1"]').click()
        page.locator('#companyPanel .pe-history-table th').nth(2).hover()
        tooltip.wait_for(state='visible')
        self.assertIn('The share price divided by earnings per share',tooltip.inner_text())

    def test_visible_historical_and_current_valuation_inputs(self):
        page=self.page
        history=page.locator('#companyPanel .pe-history-table')
        self.assertEqual(history.locator('thead th').all_text_contents(),['Financial year-end','Price (USD)','P/E','EPS (USD)','EPS growth'])
        first=history.locator('tbody tr').first
        self.assertEqual(first.locator('td').nth(1).inner_text(),'100.00')
        first.locator('td').nth(1).hover()
        self.assertIn('2026-09-25',page.locator('#metricTooltip').inner_text())
        page.keyboard.press('Escape')
        current=page.locator('#companyPanel .pe-current-table')
        self.assertEqual(current.locator('tbody tr').count(),2)
        for row in current.locator('tbody tr').all():
            self.assertEqual(row.locator('td').nth(0).inner_text(),'100.00')
        self.assertAlmostEqual(float(current.locator('tbody tr').first.locator('td').nth(1).inner_text()),100/30,places=5)
        current.locator('tbody tr').nth(1).locator('td').nth(1).hover()
        self.assertIn('Forecast earnings per share',page.locator('#metricTooltip').inner_text())
        page.keyboard.press('Escape')
        for width in [1440,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
        page.set_viewport_size({'width':1440,'height':1100})
        page.screenshot(path=str(self.output/'valuation-inputs.png'))
        page.locator('.company-select[data-company-index="2"]').click()
        self.assertEqual(page.locator('#companyPanel .pe-current-table tbody tr').first.locator('td').nth(1).inner_text(),'N/A')

    def test_how_it_works_navigation_and_layout(self):
        page=self.page
        with patch.object(self.module,'analyze_stock') as analyze, patch('ai_service.client.chat.completions.create') as summary:
            page.get_by_role('link',name='How it works',exact=True).click()
            page.wait_for_url('**/how-it-works?token=ui-test')
            self.assertEqual(page.get_by_role('heading',level=1).inner_text(),'Understand the numbers')
            self.assertEqual(page.locator('nav[aria-label="Main navigation"] [aria-current="page"]').inner_text(),'How it works')
            page.get_by_role('link',name='Operating margin',exact=True).click()
            page.wait_for_url('**/how-it-works?token=ui-test#operating-margin-walkthrough')
            self.assertIn('14.93%',page.locator('#worked-example').inner_text())
            self.assertIn('not money raised by selling shares',page.locator('#eps').inner_text())
            self.assertIn('OR previous FCF',page.locator('#fcf-trend').inner_text())
            page.locator('.guide-planned summary').click()
            self.assertIn('net debt/EBITDA',page.locator('.guide-planned').inner_text())
            page.evaluate('window.scrollTo(0,0)')
            for width in [1440,390,320]:
                page.set_viewport_size({'width':width,'height':1000})
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            page.screenshot(path=str(self.output/'how-it-works-mobile.png'))
            page.set_viewport_size({'width':1440,'height':1000})
            page.screenshot(path=str(self.output/'how-it-works-desktop.png'))
            page.get_by_role('button',name='Dark mode',exact=True).click()
            page.reload()
            self.assertTrue(page.locator('body').evaluate('(e)=>e.classList.contains("dark-mode")'))
            page.get_by_role('link',name='Back to comparison',exact=True).click()
            page.wait_for_url('**/?token=ui-test')
            self.assertEqual(page.locator('#stockTable tbody tr').count(),3)
            self.assertEqual(page.get_by_role('heading',name='AI summary',exact=True).count(),0)
            self.assertEqual(page.get_by_label('Question for AI').count(),1)
            analyze.assert_not_called();summary.assert_not_called()


    def test_filing_insights_click_sources_tabs_and_mobile(self):
        filing=dict(ticker="AAPL",company="Apple",cik="0000320193",accession="0000320193-26-000026",form="10-K",report_date="2026-09-26",filed="2026-11-03",source_url="https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm")
        record=dict(filing=filing,model="gpt-6.1-terra",created_at="2026-11-06",source_gaps=[],limitations=["Narrative only."],reused_findings=0,generated_findings=1,changes={},sections=[dict(section_id="S1",heading="Capital return",location=dict(anchor="buybacks"))],findings=[dict(id="F1",title="Buybacks used cash",period="Fiscal 2026",disclosure_type="reported_event",interpretation_basis="inference",summary="The company repurchased shares. <script>alert(1)</script>",why_it_matters="Repurchases use cash and can affect EPS.",categories=["valuation_earnings","growth_profitability","cash_debt"],evidence=[dict(section_id="S1",excerpt="The company repurchased shares.")],limitations=["Net dilution is not quantified."])])
        page=self.page
        with patch.object(self.module.disclosure_service,'cached',return_value=None), patch.object(self.module.disclosure_service,'check',return_value=record) as check:
            page.reload();page.locator('#companyPanel h2').wait_for()
            check.assert_not_called()
            page.locator('#companyPanel [data-tab="valuation"]').click()
            page.locator('#companyPanel [data-panel="valuation"] .filing-refresh').click()
            card=page.locator('#companyPanel [data-panel="valuation"] .disclosure-card')
            card.wait_for()
            check.assert_called_once_with('AAPL')
            card.locator('summary').first.click()
            self.assertIn('<script>alert(1)</script>',card.inner_text())
            self.assertEqual(card.locator('script').count(),0)
            card.locator('.disclosure-evidence summary').click()
            self.assertTrue(card.get_by_role('link',name='Capital return').get_attribute('href').endswith('#buybacks'))
            for tab in ['profit','cash','liquidity','debt','valuation']:
                page.locator(f'#companyPanel [data-tab="{tab}"]').click()
                self.assertEqual(page.locator(f'#companyPanel [data-panel="{tab}"] .disclosure-card').count(),1)
            page.locator('.company-select[data-company-index="1"]').click()
            page.locator('.company-select[data-company-index="0"]').click()
            self.assertEqual(page.locator('#companyPanel [data-panel="valuation"] .disclosure-card').count(),1)
            for width in [1440,390,320]:
                page.set_viewport_size({'width':width,'height':1000})
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            page.locator('#companyPanel [data-panel="valuation"] .disclosure-card > summary').click()
            page.locator('#companyPanel [data-panel="valuation"] .filing-insights').scroll_into_view_if_needed()
            page.screenshot(path=str(self.output/'filing-insights-mobile.png'))
            page.set_viewport_size({'width':1440,'height':1000})
            page.screenshot(path=str(self.output/'filing-insights-desktop.png'))
            check.assert_called_once()


    def test_select_all_then_deselect_individual_companies(self):
        page=self.page
        page.locator('th[data-key="ticker"] .filter-icon').click()
        popup=page.locator('#filterPopup')
        popup.get_by_role('button',name='Select all',exact=True).click()
        self.assertEqual(popup.locator('.filter-option[aria-pressed="true"]').count(),3)
        popup.locator('.filter-option').filter(has_text='AAPL').click()
        self.assertTrue(popup.is_visible())
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),2)
        popup.locator('.filter-option').filter(has_text='BAD').click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),1)
        self.assertEqual(page.locator('#companyPanel h2').inner_text(),'Nvidia')
        popup.get_by_label('Search filter values').fill('AAPL')
        self.assertEqual(popup.locator('.filter-option').get_attribute('aria-pressed'),'false')
        popup.locator('.filter-option').click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),2)
        popup.get_by_role('button',name='Done',exact=True).click()
        page.locator('th[data-key="ticker"] .filter-icon').click()
        self.assertEqual(popup.locator('.filter-option[aria-pressed="true"]').count(),2)
        popup.get_by_role('button',name='Select none',exact=True).click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),0)
        self.assertTrue(page.locator('#noResults').is_visible())
        popup.locator('.filter-option').filter(has_text='NVDA').click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),1)
        popup.get_by_role('button',name='Select all',exact=True).click()
        self.assertEqual(page.locator('#stockTable tbody tr:visible').count(),3)

    def test_recent_searches_only_fill_input_when_chosen(self):
        page=self.page
        with patch.object(self.module,'analyze_stock',side_effect=lambda symbol, **kwargs:deepcopy(next(row for row in self.rows if row['ticker']==symbol))) as analyze, patch('ai_service.client.chat.completions.create') as summary:
            page.goto(self.base,wait_until='domcontentloaded')
            page.get_by_label('Stock tickers separated by commas').fill(' nvda, aapl, NVDA ')
            page.get_by_role('button',name='Analyze',exact=True).click()
            page.locator('#stockTable tbody tr').first.wait_for()
            self.assertEqual(analyze.call_count,2)
            self.assertEqual(page.locator('#tickers').input_value(),'')
            menu=page.get_by_label('Recent ticker searches')
            self.assertTrue(menu.is_hidden())
            page.locator('#tickers').focus()
            menu.get_by_role('option',name='NVDA, AAPL',exact=True).wait_for()
            self.assertEqual(menu.get_by_role('option',name='NVDA, AAPL',exact=True).count(),1)
            page.goto(self.base,wait_until='domcontentloaded')
            self.assertEqual(page.locator('#tickers').input_value(),'')
            page.locator('#tickers').fill('MSFT, NVDA')
            page.evaluate("localStorage.setItem('financialAnalysis.tickerDraft','OLD, DRAFT')")
            page.reload(wait_until='domcontentloaded')
            self.assertEqual(page.locator('#tickers').input_value(),'')
            self.assertTrue(menu.is_hidden())
            page.locator('#tickers').focus()
            menu.get_by_role('option',name='NVDA, AAPL',exact=True).click()
            self.assertEqual(page.locator('#tickers').input_value(),'NVDA, AAPL')
            self.assertEqual(analyze.call_count,2);summary.assert_not_called()
            # Older groups remain available, bounded to ten unique searches.
            page.evaluate("localStorage.setItem('financialAnalysis.recentTickerSearches', JSON.stringify(Array.from({length:12},(_,i)=>'T'+i)))")
            page.reload(wait_until='domcontentloaded')
            page.locator('#tickers').focus()
            self.assertEqual(menu.get_by_role('option').count(),10)
            self.assertNotIn('T11',menu.get_by_role('option').all_text_contents())
            page.locator('#tickers').fill('T9')
            self.assertEqual(menu.get_by_role('option').all_text_contents(),['T9'])
            page.locator('#tickers').press('ArrowDown')
            page.locator('#tickers').press('Enter')
            self.assertEqual(page.locator('#tickers').input_value(),'T9')
            self.assertTrue(menu.is_hidden())
            self.assertEqual(analyze.call_count,2)

    def test_growth_compares_three_amounts_and_valuation_keeps_eps_growth(self):
        page=self.page
        self.assertEqual(page.locator('#stockTable th[data-key="latest_eps_growth"]').count(),0)
        self.assertEqual(page.locator('#companyPanel .pe-history-table thead th').last.inner_text(),'EPS growth')
        page.locator('#companyPanel [data-tab="profit"]').click()
        table=page.locator('#companyPanel .growth-history-table')
        self.assertEqual(table.locator('tbody tr').count(),4)
        self.assertEqual(table.locator('thead th').all_text_contents(),['Period','Revenue','Operating income','Net income'])
        self.assertEqual(table.locator('tbody tr.annual-row th').all_text_contents(),['FY 2026-09-26','FY 2025-09-27','FY 2024-09-28'])
        self.assertEqual(table.locator('.ttm-row td').all_text_contents(),['10.00B','2.00B','1.50B'])
        net_header=table.locator('thead th').last
        net_header.hover()
        self.assertEqual(page.locator('.metric-tooltip').inner_text(),'Final profit after interest, taxes and other non-operating gains or losses.')
        page.keyboard.press('Escape')
        for width in [1440,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
        page.screenshot(path=str(self.output/'growth-comparison-mobile.png'))
        page.set_viewport_size({'width':1440,'height':1000})
        page.screenshot(path=str(self.output/'growth-comparison-desktop.png'))

    def test_cash_generation_comparison_definitions_and_mobile_layout(self):
        page=self.page
        page.locator('#companyPanel [data-tab="cash"]').click()
        table=page.locator('#companyPanel .cash-generation-table')
        self.assertEqual(table.locator('thead th').all_text_contents(), ['Period', 'Operating cash flow', 'Cash CapEx', 'FCF Remaining', 'CapEx / OCF'])
        self.assertEqual(table.locator('tbody tr').count(),4)
        self.assertEqual(table.locator('.ttm-row td').all_text_contents(),['100.00M','40.00M','60.00M','40.0%'])
        self.assertEqual(table.locator('.annual-row th').all_text_contents(),['FY 2026','FY 2025','FY 2024'])
        self.assertEqual(table.locator('.annual-row').nth(1).locator('td').all_text_contents(),['80.00M','20.00M','60.00M','25.0%'])
        table.locator('thead th').nth(1).hover()
        self.assertEqual(page.locator('.metric-tooltip').inner_text(),'Cash generated by running the business.')
        page.keyboard.press('Escape')
        for width in [1440,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            self.assertTrue(table.is_visible())
        page.screenshot(path=str(self.output/'cash-generation-mobile.png'))
        page.set_viewport_size({'width':1440,'height':1000})
        page.screenshot(path=str(self.output/'cash-generation-desktop.png'))
        rows=deepcopy(self.rows)
        rows[0]['cash_generation']['ttm']['capex_to_operating_cash_flow']='Operating cash outflow'
        self.module.result_store['ui-test']=(rows,'','')
        page.reload()
        page.locator('#companyPanel [data-tab="cash"]').click()
        self.assertEqual(page.locator('#companyPanel .cash-generation-table .ttm-row td').last.inner_text(),'Outflow')

    def test_assets_debt_history_net_debt_order_and_hover(self):
        page=self.page
        page.locator('.company-select[data-company-index="1"]').click()
        page.locator('#companyPanel [data-tab="debt"]').click()
        debt=page.locator('#companyPanel [data-panel="debt"]')
        table=debt.locator('.balance-history-table')
        self.assertEqual(table.locator('thead th').all_text_contents(),['Financial year','Total assets','Total debt','Assets / Debt'])
        self.assertEqual(table.locator('tbody tr').first.locator('td').all_text_contents(),['12.00B','4.00B','3.00×'])
        self.assertEqual(debt.locator('.debt-snapshot dt').all_text_contents(),['Identified borrowings','Borrowings / total assets','Total debt','Operating lease liabilities','Net debt'])
        self.assertEqual(debt.locator('.interest-costs-table thead th').all_text_contents(),['Period','Expensed interest','Capitalized interest','Combined interest'])
        self.assertEqual(debt.locator('.interest-costs-table .ttm-row td').all_text_contents(),['106.00M','N/A','N/A'])
        self.assertEqual(debt.locator('.interest-costs-table .annual-row').first.locator('td').all_text_contents(),['106.00M','383.00M','489.00M'])
        self.assertEqual(debt.locator('.net-debt-row dd').inner_text(),'3.00B')
        debt.locator('.net-debt-row dt').hover()
        self.assertEqual(page.locator('.metric-tooltip').inner_text(),'Total debt minus cash and cash equivalents.')
        page.mouse.move(0,0)
        page.locator('.metric-tooltip').wait_for(state='hidden')
        for width in [1440,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
            self.assertTrue(debt.is_visible())
        page.screenshot(path=str(self.output/'assets-debt-mobile.png'),full_page=True)
        page.set_viewport_size({'width':1440,'height':1000})
        page.locator('#companyPanel').evaluate('(element)=>{element.scrollTop=0;}')
        page.screenshot(path=str(self.output/'assets-debt-desktop.png'),full_page=True)

    def test_five_tab_story_default_keyboard_and_mobile(self):
        page=self.page
        page.reload()
        self.assertEqual(page.locator('#companyPanel .detail-tab').all_text_contents(),['Sales & profit','Cash & investment','Assets & liquidity','Debt & interest','Valuation'])
        self.assertTrue(page.locator('#companyPanel [data-panel="profit"]').is_visible())
        page.locator('#companyPanel [data-tab="profit"]').press('End')
        self.assertTrue(page.locator('#companyPanel [data-panel="valuation"]').is_visible())
        page.locator('#companyPanel [data-tab="valuation"]').press('ArrowRight')
        self.assertTrue(page.locator('#companyPanel [data-panel="profit"]').is_visible())
        for width in [1440,1280,1024,390,320]:
            page.set_viewport_size({'width':width,'height':1000})
            tabs=page.locator('#companyPanel .detail-tabs')
            self.assertTrue(tabs.evaluate('(element)=>element.scrollWidth<=element.clientWidth+1'))
            self.assertNotIn('TTM and three financial years',page.locator('#companyPanel').inner_text())
            self.assertNotIn('Three financial years',page.locator('#companyPanel').inner_text())
            if width>1150:
                panel_width=page.locator('#companyPanel').bounding_box()['width']
                main_width=page.locator('.comparison-card').bounding_box()['width']
                self.assertLess(panel_width,main_width)
                for scroll in page.locator('#companyPanel .detail-table-scroll:visible').all():
                    self.assertTrue(scroll.evaluate('(element)=>element.scrollWidth<=element.clientWidth+1'))
            for key in ['profit','cash','liquidity','debt','valuation']:
                page.locator(f'#companyPanel [data-tab="{key}"]').click()
                self.assertTrue(page.locator(f'#companyPanel [data-panel="{key}"]').is_visible())
                self.assertEqual(page.locator('#companyPanel .detail-section:visible').count(),1)
                self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
        page.locator('#companyPanel [data-tab="debt"]').click()
        page.screenshot(path=str(self.output/'five-tabs-mobile.png'),full_page=True)
        page.set_viewport_size({'width':1440,'height':1000})
        page.locator('#companyPanel').evaluate('(element)=>{element.scrollTop=0;}')
        page.screenshot(path=str(self.output/'five-tabs-desktop.png'),full_page=True)

    def test_header_price_and_main_table_high_tooltip(self):
        page=self.page
        for tab in ['profit','cash','liquidity','debt','valuation']:
            page.locator('#companyPanel [data-tab="'+tab+'"]').click()
            self.assertEqual(page.locator('#companyPanel .detail-price strong').inner_text(),'100.00')
        self.assertEqual(page.locator('#companyPanel .detail-footer').count(),0)
        cell=page.locator('#stockTable td[data-key="difference_percent"]').first
        cell.hover()
        self.assertEqual(page.locator('#metricTooltip').inner_text(),'52-week high: 110.00 USD')
        self.assertGreaterEqual(float(cell.evaluate('(el)=>getComputedStyle(el).fontSize').replace('px','')),14)
        for width in [1440,390,320]:
            page.set_viewport_size({'width':width,'height':900})
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        page.evaluate("localStorage.setItem('financialAnalysis.recentTickerSearches',JSON.stringify(['AAPL, NVDA']))")
        page.reload(wait_until='domcontentloaded')
        page.locator('#tickers').focus()
        self.assertTrue(page.locator('#tickerHistoryList').is_visible())
        page.locator('#tickers').press('Escape')
        self.assertTrue(page.locator('#companyPanel').is_visible())

    def test_ticker_colors_count_three_indicators_without_coloring_name(self):
        cases=[(20,1.5,'GOOD',3,'good'),(15,1.5,'GOOD',2,'warning'),
               (20,.8,'GOOD',2,'warning'),(20,1.5,'NOT IDEAL',2,'warning'),
               (5,.8,'GOOD',1,'danger'),('N/A',.8,'N/A',0,'danger'),
               (20,'N/A','GOOD',2,'warning'),(20,1.5,'N/A',2,'warning')]
        rows=[]
        for index,(margin,ratio,trend,count,color) in enumerate(cases):
            row=deepcopy(self.rows[0]);row.update(ticker='T'+str(index),operating_margin=margin,ca_cl_ratio=ratio,fcf_trend=trend)
            rows.append(row)
        self.module.result_store['ui-test']=(rows,'','')
        self.page.reload(wait_until='domcontentloaded')
        self.assertEqual(self.page.locator('th[data-key="overall_check"]').count(),0)
        for index,(_,_,_,count,color) in enumerate(cases):
            row=self.page.locator('#stockTable tbody tr').nth(index)
            ticker=row.locator('.ticker')
            self.assertEqual(ticker.get_attribute('data-good-count'),str(count))
            self.assertIn('status-'+color,ticker.get_attribute('class'))
            self.assertEqual(row.locator('.company-name').get_attribute('class'),'company-name')
            self.assertEqual(row.get_attribute('class') or '', 'selected' if index==0 else '')
        self.page.locator('.ticker').first.hover()
        self.assertTrue(self.page.locator('#metricTooltip').is_hidden())
        ticker=self.page.locator('.ticker').first
        self.assertIsNone(ticker.get_attribute('data-tooltip'))
        self.assertEqual(ticker.evaluate('(el)=>getComputedStyle(el).padding'), '1px 10px')
