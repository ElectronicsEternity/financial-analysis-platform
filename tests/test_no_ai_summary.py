"""Analysis makes no summary request and stale summary text cannot reappear."""
import os
os.environ.setdefault('OPENAI_API_KEY', 'test-placeholder')
import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup
import app


class NoAiSummaryTests(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.row = dict(ticker='TEST', company_name='Test Company', operating_margin='N/A')

    def test_analyze_has_no_automatic_ai_request_and_stores_no_summary(self):
        with patch.object(app, 'analyze_stock', return_value=self.row), patch.object(app.disclosure_service, 'cached', return_value=None), patch('ai_service.client.chat.completions.create') as completion, patch.object(app, 'ask_custom_question') as ask:
            response = self.client.post('/', data={'tickers':'TEST'}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        completion.assert_not_called()
        ask.assert_not_called()
        soup = BeautifulSoup(response.data, 'html.parser')
        self.assertEqual(len(soup.select('#stockTable tbody tr')), 1)
        self.assertIsNone(soup.find('h2', string='AI summary'))
        self.assertIsNotNone(soup.select_one('.question-form'))
        token = soup.select_one('main')['data-analysis-token']
        self.addCleanup(app.result_store.pop, token, None)
        self.assertEqual(app.result_store[token][1], '')

    def test_reopening_cached_summary_does_not_render_it_or_call_ai(self):
        app.result_store['no-summary-test'] = ([self.row], '<p>LEGACY AUTOMATIC SUMMARY</p>', '')
        self.addCleanup(app.result_store.pop, 'no-summary-test', None)
        with patch.object(app.disclosure_service, 'cached', return_value=None), patch('ai_service.client.chat.completions.create') as completion:
            response = self.client.get('/?token=no-summary-test')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'LEGACY AUTOMATIC SUMMARY', response.data)
        self.assertNotIn(b'<h2>AI summary</h2>', response.data)
        completion.assert_not_called()

    def test_followup_still_requires_an_explicit_submission(self):
        app.result_store['followup-only-test'] = ([self.row], '', '')
        self.addCleanup(app.result_store.pop, 'followup-only-test', None)
        with patch.object(app, 'ask_custom_question', return_value='<p>Explicit answer</p>') as ask, patch.object(app.disclosure_service, 'cached', return_value=None):
            response = self.client.post('/ask', data={'token':'followup-only-test', 'question':'Explain the cash figures'}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        ask.assert_called_once_with([self.row], 'Explain the cash figures')
        self.assertIn(b'Explicit answer', response.data)
        self.assertNotIn(b'<h2>AI summary</h2>', response.data)


if __name__ == '__main__':
    unittest.main()
