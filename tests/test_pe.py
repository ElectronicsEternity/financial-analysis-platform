import os
os.environ.setdefault("OPENAI_API_KEY", "test-placeholder")
import unittest
import subprocess
import json
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import pandas as pd
from bs4 import BeautifulSoup
from pe_service import get_pe_metrics, empty_pe_data, pe_prompt_text, add_eps_growth

NOW = datetime(2026, 11, 4, tzinfo=timezone.utc)
INFO = dict(currentPrice=100, trailingEps=5, forwardEps=10, trailingPE=20,
            forwardPE=10, regularMarketTime=1793723536)

ANNUAL = [dict(start="2024-09-29",end="2025-09-27",val=4.0,filed="2026-11-03",currency="USD",source="SEC"),
          dict(start="2023-10-01",end="2024-09-28",val=40.0,filed="2025-11-01",currency="USD",source="SEC"),
          dict(start="2022-09-25",end="2023-09-30",val=-1.0,filed="2024-11-01",currency="USD",source="SEC")]
INFO["currency"]="USD"
QUOTE = dict(current_price=100, currency="USD", source="Marketstack end-of-day", date="2026-11-03")

class Ticker:
    ticker="TEST"
    def history(self, **kwargs):
        return pd.DataFrame({"Close":[60,80,100,110],"Stock Splits":[0,0,0,10]},
                            index=pd.to_datetime(["2023-09-29","2024-09-27","2025-09-26","2026-06-10"]))

class PeTests(unittest.TestCase):
    def setUp(self):
        self.patch=patch("pe_service.get_annual_eps",return_value=ANNUAL)
        self.patch.start(); self.addCleanup(self.patch.stop)

    def test_current_and_fiscal_history(self):
        result=get_pe_metrics(Ticker(),INFO,NOW,market_quote=QUOTE)
        self.assertEqual((result["trailing_pe"],result["forward_pe"]),(20,10))
        row=result["pe_history"][0]
        self.assertEqual(row["eps_date"],"2025-09-27")
        self.assertEqual(row["date"],"2025-09-26")
        self.assertEqual(row["pe"],25)
        self.assertEqual(row["filing"],"2026-11-03")
        self.assertEqual(len(result["pe_history"]),5)
        self.assertEqual(result["pe_history"][4]["pe"],"N/A")

    def test_split_alignment_and_no_double_adjustment(self):
        rows=get_pe_metrics(Ticker(),INFO,NOW)["pe_history"]
        self.assertEqual(rows[0]["eps"],4)
        self.assertEqual(rows[0]["split_factor"],1)
        self.assertEqual(rows[1]["eps"],4)
        self.assertEqual(rows[1]["split_factor"],10)
        self.assertEqual(rows[1]["pe"],20)
        self.assertEqual(rows[2]["pe"],"N/A")

    def test_split_close_to_filing_is_ambiguous(self):
        with patch("pe_service.get_annual_eps",return_value=[dict(ANNUAL[0],filed="2026-06-15")]):
            row=get_pe_metrics(Ticker(),INFO,NOW)["pe_history"][0]
        self.assertEqual(row["pe"],"N/A")
        self.assertIn("Split close",row["reason"])

    def test_zero_negative_missing_nonfinite_eps(self):
        for eps in [0,-1,None,float("nan"),float("inf"),"bad"]:
            with self.subTest(eps=eps):
                result=get_pe_metrics(Ticker(),dict(INFO,trailingEps=eps,forwardEps=eps),NOW,market_quote=QUOTE)
                self.assertEqual(result["trailing_pe"],"N/A")
                self.assertEqual(result["forward_pe"],"N/A")

    def test_current_pe_ignores_yahoo_quote_and_ratio_fields(self):
        result=get_pe_metrics(Ticker(),dict(INFO,currentPrice=8,forwardPE=35.9),NOW,market_quote=QUOTE)
        self.assertEqual(result["forward_pe"],10)
        self.assertEqual(result["pe_quote_date"],"2026-11-03")

    def test_provider_failure_preserves_current(self):
        with patch("pe_service.get_annual_eps",side_effect=ValueError("unsupported")):
            result=get_pe_metrics(Ticker(),INFO,NOW,market_quote=QUOTE)
        self.assertEqual(result["trailing_pe"],20)
        self.assertTrue(all(r["pe"]=="N/A" for r in result["pe_history"]))

    def test_currency_mismatch_suppresses_history(self):
        result=get_pe_metrics(Ticker(),dict(INFO,currency="GBP"),NOW)
        self.assertTrue(all(r["pe"]=="N/A" for r in result["pe_history"]))

    def test_missing_price_or_splits_suppresses_history(self):
        with patch.object(Ticker,"history",return_value=pd.DataFrame()):
            result=get_pe_metrics(Ticker(),INFO,NOW)
        self.assertTrue(all(r["pe"]=="N/A" for r in result["pe_history"]))

    def test_growth_uses_split_aligned_earnings(self):
        result=get_pe_metrics(Ticker(),INFO,NOW)
        self.assertEqual(result["pe_history"][0]["eps_growth"],0)
        self.assertEqual(result["pe_history"][1]["eps_growth"],"N/A")

    def test_growth_handles_decline_loss_zero_missing_and_gaps(self):
        for current,prior,expected in [(6,4,50),(2,4,-50),(0,4,-100),(-2,4,-150),(4,0,"N/A"),(4,-2,"N/A"),(None,4,"N/A")]:
            rows=[dict(eps=current,eps_date="2025-09-27"),dict(eps=prior,eps_date="2024-09-28")]
            add_eps_growth(rows)
            self.assertEqual(rows[0]["eps_growth"],expected)
        rows=[dict(eps=6,eps_date="2025-09-27"),dict(eps=4,eps_date="2023-09-30")]
        add_eps_growth(rows)
        self.assertEqual(rows[0]["eps_growth"],"N/A")

    def test_earlier_years_supply_oldest_displayed_growth(self):
        annual=[dict(start=f"{y-1}-10-01",end=f"{y}-09-30",val=y-2019,filed="2026-11-03",currency="USD",source="SEC") for y in range(2025,2019,-1)]
        prices=pd.DataFrame({"Close":[100]*6,"Stock Splits":[0]*6},index=pd.to_datetime([f"{y}-09-30" for y in range(2020,2026)]))
        with patch("pe_service.get_annual_eps",return_value=annual) as get_eps, patch.object(Ticker,"history",return_value=prices):
            result=get_pe_metrics(Ticker(),INFO,NOW)
        self.assertEqual(len(result["pe_history"]),5)
        self.assertEqual(result["pe_history"][-1]["eps_growth"],100)
        self.assertEqual(get_eps.call_args.kwargs["limit"],8)

    def test_ai_context_includes_fiscal_dates_and_sources(self):
        text=pe_prompt_text(get_pe_metrics(Ticker(),INFO,NOW))
        self.assertIn("2025-09-27",text)
        self.assertIn("split-aligned annual diluted EPS 4.0",text)
        self.assertIn("2026-11-03",text)
        self.assertIn("retrospective",text)

class CurrentInputTests(unittest.TestCase):
    @patch('pe_service.get_annual_eps',return_value=[])
    def test_exact_price_and_eps_are_retained(self,annual):
        info=dict(INFO,trailingEps=0.0056789,forwardEps=2.3456789)
        result=get_pe_metrics(Ticker(),info,NOW,market_quote=dict(QUOTE,current_price=123.4567))
        self.assertEqual(result['pe_price'],123.4567)
        self.assertEqual(result['trailing_eps'],0.0056789)
        self.assertEqual(result['forward_eps'],2.3456789)
        self.assertAlmostEqual(result['trailing_pe'],round(123.4567/0.0056789,2))

    @patch('pe_service.get_annual_eps',return_value=[])
    def test_missing_marketstack_price_stays_unavailable_with_yahoo_quote_present(self,annual):
        result=get_pe_metrics(Ticker(),dict(INFO,regularMarketPrice=125,trailingEps=-2),NOW)
        self.assertEqual(result['pe_price'],'N/A')
        self.assertEqual(result['trailing_eps'],-2)
        self.assertEqual(result['trailing_pe'],'N/A')
        self.assertEqual(get_pe_metrics(Ticker(),dict(INFO,currentPrice=None),NOW)['pe_price'],'N/A')


class SecTests(unittest.TestCase):
    def test_latest_revision_and_actual_annual_periods(self):
        import sec_service
        from datetime import date
        mapping={"0":{"ticker":"TEST","cik_str":1}}
        annual=dict(start="2024-10-01",end="2025-09-30",val=4,filed="2025-11-01",form="10-K")
        revised=dict(annual,val=5,filed="2026-11-01",form="10-K/A")
        quarter=dict(annual,start="2025-07-01",val=1)
        future=dict(annual,val=999,filed="2027-01-01")
        facts={"units":{"USD/shares":[annual,revised,quarter,future]}}
        with patch.object(sec_service,"_get_json",side_effect=[mapping,facts]), patch.object(sec_service._STORE,"record_mapping"):
            result=sec_service.get_annual_eps("TEST",date(2026,11,4))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["val"],5)
        self.assertEqual(result[0]["end"],"2025-09-30")

class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app
        cls.module=app
        cls.client=app.app.test_client()

    def setUp(self):
        self.module.result_store.clear()
        patcher=patch("pe_service.get_annual_eps",return_value=ANNUAL)
        patcher.start(); self.addCleanup(patcher.stop)

    def test_home_and_error_row_and_followup(self):
        self.assertEqual(self.client.get("/").status_code,200)
        with patch.object(self.module,"analyze_stock",side_effect=RuntimeError("No data")):
            response=self.client.post("/",data={"tickers":"BAD"},follow_redirects=True)
        self.assertEqual(response.status_code,200)
        soup=BeautifulSoup(response.data,"html.parser")
        table=soup.find("table",id="stockTable")
        self.assertEqual(len(table.thead.find_all("th",recursive=True)),16)
        self.assertEqual(len(table.thead.select("th.financial-detail")),11)
        rows=table.tbody.find_all("tr",recursive=False)
        self.assertEqual(len(rows),1)
        self.assertEqual(len(rows[0].find_all("td",recursive=False)),16)
        self.assertIn(b"Show detailed columns",response.data)
        self.assertIsNotNone(soup.find("aside",id="companyPanel"))
        template=soup.find("template",id="company-details-0")
        self.assertIsNotNone(template)
        history=BeautifulSoup(template.decode_contents(),"html.parser").select_one('[data-panel="valuation"]')
        self.assertEqual([th.get_text() for th in history.select(".pe-history-table thead th")],["Financial year-end","Price (USD)","P/E","EPS (USD)","EPS growth"])
        self.assertEqual(len(history.select(".pe-history-table tbody tr")),5)
        for row in history.find("table").tbody.find_all("tr",recursive=False):
            values=row.find_all("td",recursive=False)
            self.assertEqual(len(values),5)
            self.assertIn("Price date:",values[2]["title"])
            self.assertEqual(len(values[2]["title"].splitlines()),3)
        self.assertIn("Current Forward P/E",history.get_text())
        self.assertNotIn("Forward P/E",table.thead.get_text())
        self.assertIsNotNone(template.select_one('[data-panel="growth"]'))
        self.assertIsNotNone(template.select_one('[data-panel="cash"]'))
        token=next(iter(self.module.result_store))
        with patch.object(self.module,"ask_custom_question",return_value="answer") as ask:
            response=self.client.post("/ask",data={"token":token,"question":"P/E?"},follow_redirects=True)
        self.assertEqual(response.status_code,200)
        self.assertIn(b"answer",response.data)
        self.assertIn("pe_history",ask.call_args.args[0][0])


    def test_javascript_numeric_sorting_uses_full_magnitudes(self):
        source=Path("static/analysis.js").read_text(encoding="utf-8")
        harness = r"""
const vm=require('vm'),assert=require('assert');const script=JSON.parse(process.argv[1]);
const context={};vm.createContext(context);vm.runInContext(script,context);
for(const [text,expected] of [['1.5B',1500000000],['900M',900000000],['-2.5%',-2.5],['$1,234.50',1234.5],['0',0]]){
 assert.strictEqual(vm.runInContext('parseCellNumber('+JSON.stringify(text)+')',context),expected);
}
assert(Number.isNaN(vm.runInContext('parseCellNumber("N/A")',context)));
assert(Number.isNaN(vm.runInContext('parseCellNumber("invalid")',context)));
"""
        subprocess.run(["node","-e",harness,json.dumps(source)],check=True,capture_output=True,text=True)

    def test_followup_uses_pe_data_and_assessment(self):
        import ai_service
        row=dict(ticker="TEST",company_name="Test",current_price=100,high_52week=110,
                 difference_percent=-9,current_assets=5,current_liabilities=3,ca_cl_ratio=1.67,
                 operating_income=2,total_revenue=10,operating_margin=20,fcf_trend="GOOD")
        row.update(get_pe_metrics(Ticker(),INFO,NOW))
        with patch.object(ai_service.client.chat.completions,"create",return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])) as create:
            ai_service.ask_custom_question([row],"Why?")
        for call in create.call_args_list:
            prompt=call.kwargs["messages"][0]["content"]
            self.assertIn("Current trailing P/E: 20.0",prompt)
            self.assertIn("Never infer undervaluation",prompt)
            self.assertIn("2025-09-27",prompt)

if __name__ == "__main__":
    unittest.main()
