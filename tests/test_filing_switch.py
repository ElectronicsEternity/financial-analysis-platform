"""Disabling filing insights blocks work, stale buttons and summary context."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest
import features
import disclosure_service as ds
from disclosure_store import DisclosureStore


class FilingSwitchTests(unittest.TestCase):
    def test_disabled_blocks_all_service_entry_points_before_work(self):
        with TemporaryDirectory() as root, patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'false'}):
            store=DisclosureStore(root);call=Mock();service=ds.DisclosureService(store,call)
            with patch.object(ds,'latest_filing') as sec,patch.object(ds,'get_filing_html') as download,patch.object(ds,'extract_narrative') as extract,patch.object(store,'latest_for_ticker') as cache:
                self.assertIsNone(service.cached('NVDA'))
                for operation in [lambda:service.check('NVDA'),lambda:service.process({}),lambda:ds.interpret({})]:
                    with self.assertRaisesRegex(ValueError,'disabled'):operation()
                sec.assert_not_called();download.assert_not_called();extract.assert_not_called();cache.assert_not_called();call.assert_not_called()
            self.assertFalse(store.root.exists())

    def test_disabled_route_rejects_stale_button_and_hides_cached_cards(self):
        import app
        row=dict(ticker='NVDA',company_name='NVIDIA',pe_history=[],operating_margin=20, operating_margin_period='TTM', operating_margin_period_end='2026-09-30',
                 filing_insights={'summary':'STALE DISCLOSURE TEXT'})
        app.result_store['disabled-test']=([row],'','')
        self.addCleanup(app.result_store.pop,'disabled-test',None)
        with patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'false'}),patch.object(app.disclosure_service,'check') as check:
            client=app.app.test_client()
            response=client.post('/filing-insights',json={'token':'disabled-test','ticker':'NVDA'})
            self.assertEqual(response.status_code,403);check.assert_not_called()
            html=client.get('/?token=disabled-test')
            self.assertEqual(html.status_code,200)
            self.assertNotIn(b'class="filing-insights"',html.data)
            self.assertNotIn(b'filing-refresh',html.data)
            self.assertIn(b'20%',html.data)
            self.assertIsNone(row['filing_insights'])

    def test_disabled_excludes_previously_cached_disclosures_from_ai_prompt(self):
        import ai_service
        row=dict(ticker='NVDA',company_name='NVIDIA',current_price=100,high_52week=110,difference_percent=-9,
                 current_assets='10B',current_liabilities='5B',ca_cl_ratio=2,operating_income='2B',total_revenue='10B',
                 operating_margin=20,fcf_trend='GOOD',filing_insights={'categories':'must not be accessed'})
        with patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'false'}):
            text=ai_service.build_stock_data_text([row])
        self.assertIn('NVIDIA',text)
        self.assertNotIn('SEC filing context',text)

    def test_switch_keeps_saved_data_and_reenabling_restores_cache(self):
        with TemporaryDirectory() as root:
            store=DisclosureStore(root)
            f=dict(cik='0001045810',accession='0001045810-26-000075',ticker='NVDA')
            record=dict(filing=f,config='test-config',findings=[{'id':'saved'}])
            store.save_result(record)
            saved=store.record_path(f,'test-config');before=saved.read_bytes()
            service=ds.DisclosureService(store,Mock())
            with patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'false'}):self.assertIsNone(service.cached('NVDA'))
            self.assertEqual(saved.read_bytes(),before)
            with patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'true'}):self.assertEqual(service.cached('NVDA')['findings'],record['findings'])

    def test_default_config_is_disabled_and_unknown_override_fails_closed(self):
        with patch.dict(os.environ,{},clear=True):self.assertFalse(features.filing_insights_enabled())
        with patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'maybe'}):self.assertFalse(features.filing_insights_enabled())


if __name__=='__main__':unittest.main()
