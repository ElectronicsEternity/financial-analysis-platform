"""Offline evidence, delta reuse, persistence, request isolation and UI-route checks."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest
from filelock import FileLock
from bs4 import BeautifulSoup
import disclosure_service as ds
from disclosure_store import DisclosureStore
from filing_service import extract_narrative, latest_filing, content_hash, EXTRACTOR_VERSION


def filing(n=1, form='10-Q', date=None):
    return dict(cik='0000320193', ticker='AAPL', company='Apple', accession=f'0000320193-26-{n:06}',
                form=form, report_date=date or ('2026-03-31' if n == 1 else '2026-06-30'),
                filed='2026-07-30', source_url=f'https://www.sec.gov/Archives/edgar/data/320193/{n}/report.htm')


def section(sid='S0001', heading='Revenue', text='Revenue increased to $8 billion.', group='Note 2 – Revenue'):
    s=dict(section_id=sid, heading=heading, description=text, group=group, key=group+'/'+heading+'/1', location=dict(anchor=sid, first_block=1, last_block=2))
    s['sha256']=content_hash(s)
    return s


def output(sections):
    findings=[]
    for s in sections:
        if s['role']=='previous_version':
            continue
        findings.append(dict(id='F'+str(len(findings)+1),title=s['heading'], categories=['growth_profitability'],
            disclosure_type='reported_event', period='As stated in source',summary=s['description'],
            why_it_matters='Reported business performance.',affected_metrics=['Revenue'], interpretation_basis='reported_fact',
            numerical_facts=[],evidence=[dict(section_id=s['section_id'],excerpt=s['description'])],
            dependency_section_ids=[s['section_id']],limitations=[]))
    return dict(company='Apple', financial_year_end='N/A', reviewed_section_ids=[s['section_id'] for s in sections],
                findings=findings, eps_topic_checks=[],source_gaps=[],limitations=[])


class DisclosureTests(unittest.TestCase):
    def setUp(self):
        switch=patch.dict(os.environ,{'FILING_INSIGHTS_ENABLED':'true'})
        switch.start();self.addCleanup(switch.stop)
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=DisclosureStore(self.temp.name)
        self.call=Mock(side_effect=lambda p:(output(p['sections']),dict(model=ds.MODEL,usage={'input_tokens':10})))
        self.service=ds.DisclosureService(self.store,self.call)

    def prepare(self, f, sections):
        self.store.save_narrative(dict(filing=f,extractor_version=EXTRACTOR_VERSION,sections=sections,scope='Narrative only'))

    def test_disk_cache_survives_restart_and_uses_no_ai_or_download(self):
        f=filing();self.prepare(f,[section()]);first=self.service.process(f)
        with patch.object(ds,'get_filing_html') as fetch:
            again=ds.DisclosureService(DisclosureStore(self.temp.name),self.call).process(f)
        self.assertTrue(again['cache_hit']);self.assertEqual(first['findings'],again['findings'])
        self.assertEqual(self.call.call_count,1);fetch.assert_not_called()
        self.assertEqual(self.store.latest_for_ticker('aapl')['filing'],f)

    def test_new_accession_identical_text_no_ai_and_preserves_original_period(self):
        self.prepare(filing(),[section()]);self.service.process(filing())
        newer=filing(2);self.prepare(newer,[section()]);result=self.service.process(newer)
        self.assertEqual(self.call.call_count,1)
        self.assertEqual(result['reused_findings'],1)
        self.assertEqual(result['findings'][0]['interpretation_filing']['report_date'],'2026-03-31')
        self.assertTrue(self.store.cached(filing(),ds.CONFIG))

    def test_changed_sections_have_old_version_and_related_context_only(self):
        old=[section(),section('S0002','Profit','Operating profit was $2 billion.'),section('S0003','Debt','Debt was $1 billion.','Note 9 – Debt')]
        self.prepare(filing(),old);self.service.process(filing())
        new=deepcopy(old);new[0]=section(text='Revenue increased to $9 billion.')
        self.prepare(filing(2),new);result=self.service.process(filing(2))
        sent=self.call.call_args.args[0]['sections']
        self.assertIn('Revenue increased to $8 billion.',[s['description'] for s in sent if s['role']=='previous_version'])
        self.assertIn('Revenue increased to $9 billion.',[s['description'] for s in sent if s['role']=='current_new'])
        self.assertIn('Operating profit was $2 billion.',[s['description'] for s in sent if s['role']=='current_context'])
        self.assertFalse(any(s['heading']=='Debt' for s in sent))
        self.assertEqual(result['reused_findings'],1)
        self.assertEqual(len(result['findings']),3)

    def test_removed_evidence_retires_findings_without_claiming_risk_has_ended(self):
        old=[section(),section('S0002','Debt','Debt was $1 billion.','Note 9 – Debt')]
        self.prepare(filing(),old);self.service.process(filing())
        self.prepare(filing(2),[old[1]]);result=self.service.process(filing(2))
        self.assertEqual(self.call.call_count,1)
        self.assertEqual(result['changes']['removed_count'],1)
        self.assertEqual(len(result['findings']),1)

    def test_renumbering_and_source_locations_do_not_trigger_ai(self):
        s=section();self.prepare(filing(),[s]);self.service.process(filing())
        s=deepcopy(s);s['section_id']='S0099';s['location']['anchor']='new-anchor'
        self.prepare(filing(2),[s]);result=self.service.process(filing(2))
        self.assertEqual(self.call.call_count,1)
        ev=ds.present(result)['categories']['growth_profitability'][0]['evidence'][0]
        self.assertTrue(ev['source_url'].endswith('#new-anchor'))

    def test_bad_evidence_keeps_prior_saved_result_and_records_failure(self):
        self.prepare(filing(),[section()]);self.service.process(filing())
        self.prepare(filing(2),[section(text='Revenue was $9 billion.')])
        def invalid(p):
            data=output(p['sections']);data['findings'][0]['evidence'][0]['excerpt']='invented quotation'
            return data,dict(model=ds.MODEL)
        self.call.side_effect=invalid
        with self.assertRaisesRegex(ValueError,'source-verified'):
            self.service.process(filing(2))
        self.assertEqual(self.store.latest_for_ticker('AAPL')['filing']['accession'],filing()['accession'])
        self.assertTrue(list(self.store.filing_dir(filing(2)).glob('runs/*/failure.json')))
        self.assertIsNone(self.store.cached(filing(2),ds.CONFIG))

    def test_company_lock_prevents_overlapping_paid_calls(self):
        directory=self.store.company_dir(filing()['cik']);directory.mkdir(parents=True)
        with FileLock(str(directory/'.interpretation.lock')):
            with patch.object(ds,'latest_filing',return_value=filing()):
                with self.assertRaisesRegex(ValueError,'already being interpreted'):
                    self.service.check('AAPL')
        self.call.assert_not_called()

    def test_quarter_and_annual_baselines_are_separate(self):
        self.prepare(filing(),[section()]);self.service.process(filing())
        self.assertIsNone(self.store.previous(filing(2,form='10-K'),ds.CONFIG))

    def test_percentage_formatting_and_unmatched_numbers(self):
        sections=[dict(section(text='One customer represents 13 % of receivables.'),role='current_new')]
        data=output(sections);data['findings'][0]['numerical_facts']=[dict(value_text='13%',unit_text='receivables',period='2026',section_id='S0001')]
        ds._validate(data,sections)
        data['findings'][0]['numerical_facts'][0]['value_text']='99%'
        with self.assertRaisesRegex(ValueError,'numerical fact'):
            ds._validate(data,sections)

    def test_extraction_retains_prose_excludes_numeric_table_and_hidden_text(self):
        html='<html><body><h1>Note 2 – Revenue</h1><p id="note">'+('Revenue grew because customer demand increased. '*5)+'</p><ix:hidden>secret hidden text</ix:hidden><table>'+''.join('<tr><td>2026</td><td>100</td></tr>' for _ in range(5))+'</table></body></html>'
        result=extract_narrative(html,filing())
        text=' '.join(s['description'] for s in result['sections'])
        self.assertIn('customer demand',text);self.assertNotIn('secret',text);self.assertNotIn('100',text)
        self.assertEqual(len(result['excluded_tables']),1)

    def test_latest_report_period_beats_late_amendment_to_old_year(self):
        mapping={'0':dict(ticker='AAPL',cik_str=320193,title='Apple')}
        recent=dict(form=['10-K/A','10-Q','10-Q/A'],accessionNumber=['0000320193-26-000001','0000320193-26-000002','0000320193-26-000003'],
                    reportDate=['2025-09-30','2026-06-30','2026-06-30'],filingDate=['2026-09-01','2026-07-30','2026-08-01'],primaryDocument=['old.htm','q.htm','qa.htm'])
        with patch('filing_service._get_json',side_effect=[mapping,dict(name='Apple',filings=dict(recent=recent))]):
            result=latest_filing('AAPL')
        self.assertEqual(result['form'],'10-Q/A');self.assertTrue(result['source_url'].endswith('/qa.htm'))

    def test_routes_no_automatic_calls_and_escape_model_text(self):
        import app
        # Minimal row supports the same template fallback paths as an unavailable stock.
        row=dict(ticker='AAPL',company_name='Apple',pe_history=[])
        app.result_store['disclosure-test']=([row],'','')
        self.addCleanup(app.result_store.pop,'disclosure-test',None)
        self.prepare(filing(),[section(text='<script>alert(1)</script> '+ 'Business text.')])
        record=self.service.process(filing())
        client=app.app.test_client()
        with patch.object(app.disclosure_service,'cached',return_value=record), patch.object(app.disclosure_service,'check',return_value=record) as check:
            html=client.get('/?token=disclosure-test')
            check.assert_not_called();self.assertEqual(html.status_code,200)
            self.assertNotIn(b'<script>alert(1)</script>',html.data)
            self.assertEqual(client.post('/filing-insights',json={'token':'disclosure-test','ticker':'BAD'}).status_code,400)
            self.assertEqual(client.get('/filing-insights').status_code,405)
            result=client.post('/filing-insights',json={'token':'disclosure-test','ticker':'AAPL'})
            self.assertEqual(result.status_code,200);check.assert_called_once_with('AAPL')
            self.assertEqual(set(result.json['fragments']),set(ds.CATEGORIES))


if __name__=='__main__':
    unittest.main()
