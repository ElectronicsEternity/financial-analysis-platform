"""Guide availability, internal navigation and documentation regression checks."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
import unittest
from unittest.mock import patch
from bs4 import BeautifulSoup
import app

class GuideTests(unittest.TestCase):
    def test_guide_loads_without_analysis_or_external_calls(self):
        with patch.object(app,'analyze_stock') as analyze, patch('ai_service.client.chat.completions.create') as summary, patch.object(app,'ask_custom_question') as ask:
            response=app.app.test_client().get('/how-it-works')
        self.assertEqual(response.status_code,200)
        analyze.assert_not_called();summary.assert_not_called();ask.assert_not_called()
        soup=BeautifulSoup(response.data,'html.parser')
        self.assertEqual(soup.h1.get_text(),'Understand the numbers')
        for link in soup.select('.guide-navigation a'):
            self.assertIsNotNone(soup.find(id=link['href'][1:]))
        self.assertIn('Yahoo Finance',soup.select_one('#sources').get_text())
        self.assertIn('U.S. SEC',soup.select_one('#sources').get_text())
        self.assertIn('Marketstack price',soup.select_one('#current-pe').get_text())
        self.assertIn('at least one',soup.select_one('#fcf-trend').get_text())
        self.assertIn('Cash conversion' .lower(),soup.select_one('.guide-planned').get_text().lower())

    def test_return_link_preserves_comparison_token(self):
        client=app.app.test_client()
        response=client.get('/how-it-works?token=guide-test')
        soup=BeautifulSoup(response.data,'html.parser')
        self.assertEqual(soup.select_one('.guide-back')['href'],'/?token=guide-test')
        home=BeautifulSoup(client.get('/').data,'html.parser')
        self.assertEqual(home.find('a',string='How it works')['href'],'/how-it-works')

    def test_merged_guide_preserves_context_without_running_analysis(self):
        client = app.app.test_client()
        home = BeautifulSoup(client.get('/?token=guide-test').data, 'html.parser')
        link = home.find('a', string='How it works')
        self.assertEqual(link['href'], '/how-it-works?token=guide-test')
        with patch.object(app, 'analyze_stock') as analyze:
            response = client.get(link['href'])
        analyze.assert_not_called()
        self.assertEqual(response.status_code, 200)
        page = BeautifulSoup(response.data, 'html.parser')
        self.assertEqual(page.h1.get_text(strip=True), 'Understand the numbers')
        sections = ('operating-margin-walkthrough', 'valuation', 'profitability', 'liquidity', 'screening', 'sources')
        for section in sections:
            with self.subTest(section=section):
                self.assertIsNotNone(page.find(id=section))
        self.assertIn('Recent searches and filters', page.get_text())
        self.assertIn('TTM operating income', page.select_one('#formula').get_text())
        self.assertIn('OperatingIncomeLoss', page.select_one('#inputs').get_text())
        self.assertIn('N/A', page.select_one('#missing-quarters').get_text())
        self.assertIn('14.93%', page.select_one('#worked-example').get_text())
        self.assertEqual(page.find('a', string='Back to comparison')['href'], '/?token=guide-test')
        self.assertIsNone(page.find('a', string='All metric definitions'))
        previous_url = client.get('/how-to?token=guide-test')
        self.assertEqual(previous_url.data, response.data)
