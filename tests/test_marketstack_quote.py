"""Marketstack quote migration, split handling, and local calculations."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from requests import Response

from marketstack_service import MarketstackDataError, MarketstackQuotaError, get_market_quote
from test_partial_stock_data import ticker_data


NOW = datetime(2026, 6, 12, 18, tzinfo=timezone.utc)


def daily(day, close, high, split_factor=1.0):
    return {
        'date': day + 'T00:00:00+0000', 'symbol': 'FRVO', 'exchange': 'XNAS',
        'price_currency': 'USD', 'close': close, 'high': high, 'split_factor': split_factor,
    }


class MarketstackQuoteTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {'FINANCIAL_DATA_DIR': folder}))
        self.cache_dir = Path(folder) / 'marketstack' / 'quotes-v1'

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_latest_close_and_split_only_high_use_the_same_share_basis(self, get_json, key):
        get_json.return_value = {'data': [
            daily('2026-06-12', 90, 120), daily('2025-12-15', 100, 110, 4.0),
            dict(daily('2025-12-12', 560, 600), adj_high=130), daily('2025-06-12', 800, 900),
        ]}
        result = get_market_quote('FRVO', NOW)
        self.assertEqual(result['current_price'], 90)
        self.assertEqual(result['high_52week'], 150)
        self.assertEqual(result['date'], '2026-06-12')
        self.assertTrue(result['is_eod'])
        self.assertEqual(get_json.call_count, 1)

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_newer_intraday_price_and_high_are_used_when_available(self, get_json, key):
        get_json.side_effect = [
            {'data': [daily('2026-06-11', 90, 105)]},
            {'data': [
                {'symbol': 'FRVO', 'date': '2026-06-12T15:00:00+0000', 'last': 120, 'high': 121},
                {'symbol': 'FRVO', 'date': '2026-06-12T16:00:00+0000', 'marketstack_last': 110, 'high': 115},
            ]},
        ]
        result = get_market_quote('FRVO', NOW)
        self.assertEqual((result['current_price'], result['high_52week']), (110, 121))
        self.assertFalse(result['is_eod'])

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_unavailable_intraday_uses_labeled_close(self, get_json, key):
        get_json.side_effect = [{'data': [daily('2026-06-11', 90, 105)]}, MarketstackDataError()]
        result = get_market_quote('FRVO', NOW)
        self.assertEqual(result['source'], 'Marketstack end-of-day')
        self.assertEqual(result['current_price'], 90)

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_truncated_or_ambiguous_history_is_not_used(self, get_json, key):
        row = daily('2026-06-11', 90, 105)
        for payload in (
            {'data': [row], 'pagination': {'total': 200}},
            {'data': [row, dict(row, exchange='XNYS')]},
        ):
            get_json.return_value = payload
            with self.assertRaises(MarketstackDataError):
                get_market_quote('FRVO', NOW)


    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_daily_cache_is_saved_per_ticker_and_refreshed_on_the_next_utc_day(self, get_json, key):
        get_json.side_effect = [
            {'data': [daily('2026-06-12', 90, 105)]},
            {'data': [dict(daily('2026-06-12', 50, 80), symbol='OTHER')]},
            {'data': [daily('2026-06-13', 92, 110)]},
        ]
        daily_quote = get_market_quote('FRVO', NOW)
        other_quote = get_market_quote('OTHER', NOW)
        self.assertEqual(other_quote['current_price'], 50)
        self.assertEqual(get_market_quote(' fvro ', NOW + timedelta(minutes=30)), daily_quote)
        self.assertEqual(get_json.call_count, 2)

        entries = [json.loads(path.read_text()) for path in self.cache_dir.glob('*.json')]
        self.assertEqual({entry['symbol'] for entry in entries}, {'FRVO', 'OTHER'})
        self.assertNotIn('test-key', json.dumps(entries))

        next_day = NOW + timedelta(hours=6)
        refreshed_quote = get_market_quote('FRVO', next_day)
        self.assertEqual((refreshed_quote['date'], refreshed_quote['high_52week']), ('2026-06-13', 110))
        self.assertEqual(get_json.call_count, 3)

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_intraday_refresh_does_not_refetch_daily_history(self, get_json, key):
        get_json.side_effect = [
            {'data': [daily('2026-06-11', 90, 105)]},
            {'data': [{'symbol': 'FRVO', 'date': '2026-06-12T17:50:00Z', 'last': 100, 'high': 112}]},
            {'data': [{'symbol': 'FRVO', 'date': '2026-06-12T18:50:00Z', 'last': 114, 'high': 120}]},
        ]
        first_quote = get_market_quote('FRVO', NOW)
        self.assertEqual(first_quote['high_52week'], 112)
        self.assertEqual(get_market_quote('FRVO', NOW + timedelta(minutes=59)), first_quote)
        refreshed_quote = get_market_quote('FRVO', NOW + timedelta(hours=1))
        self.assertEqual((refreshed_quote['current_price'], refreshed_quote['high_52week']), (114, 120))
        self.assertEqual([call.args[0] for call in get_json.call_args_list], ['eod', 'intraday', 'intraday'])

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_intraday_error_is_retryable_and_empty_success_is_reused(self, get_json, key):
        get_json.side_effect = [
            {'data': [daily('2026-06-11', 90, 105)]}, MarketstackDataError(), {'data': []},
        ]
        first_quote = get_market_quote('FRVO', NOW)
        self.assertTrue(first_quote['is_eod'])
        self.assertEqual(get_market_quote('FRVO', NOW + timedelta(minutes=1)), first_quote)
        self.assertEqual(get_market_quote('FRVO', NOW + timedelta(minutes=2)), first_quote)
        self.assertEqual([call.args[0] for call in get_json.call_args_list], ['eod', 'intraday', 'intraday'])

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_malformed_disk_entry_is_refreshed(self, get_json, key):
        get_json.return_value = {'data': [daily('2026-06-12', 90, 105)]}
        quote = get_market_quote('FRVO', NOW)
        entry, = self.cache_dir.glob('*.json')
        entry.write_text('incomplete')
        self.assertEqual(get_market_quote('FRVO', NOW), quote)
        self.assertEqual(get_json.call_count, 2)

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_concurrent_analyses_share_one_daily_request(self, get_json, key):
        fetch_started = Event()
        second_started = Event()

        def fetch(*args):
            fetch_started.set()
            self.assertTrue(second_started.wait(timeout=5))
            return {'data': [daily('2026-06-12', 90, 105)]}

        def analyze_again():
            second_started.set()
            return get_market_quote('FRVO', NOW)

        get_json.side_effect = fetch
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(get_market_quote, 'FRVO', NOW)
            self.assertTrue(fetch_started.wait(timeout=5))
            second = executor.submit(analyze_again)
            self.assertEqual(first.result(timeout=10), second.result(timeout=10))
        get_json.assert_called_once()


    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service.requests.get')
    def test_provider_quota_response_pauses_uncached_requests_and_keeps_fresh_quotes(self, get, key):
        def response(status, payload, retry_after=None):
            result = Response()
            result.status_code = status
            result._content = json.dumps(payload).encode()
            if retry_after:
                result.headers['Retry-After'] = retry_after
            return result

        get.side_effect = [
            response(200, {'data': [daily('2026-06-12', 90, 105)]}),
            response(429, {'error': {'code': 104, 'type': 'usage_limit_reached'}}, '1800'),
            response(200, {'data': [dict(daily('2026-06-12', 50, 80), symbol='OTHER')]}),
        ]
        cached = get_market_quote('FRVO', NOW)
        with self.assertRaises(MarketstackQuotaError):
            get_market_quote('OTHER', NOW)
        quota_file, = self.cache_dir.glob('quota-*.json')
        self.assertNotIn('test-key', quota_file.read_text())
        with self.assertRaises(MarketstackQuotaError):
            get_market_quote('DIFFERENT', NOW + timedelta(minutes=20))
        self.assertEqual(get_market_quote('FRVO', NOW + timedelta(minutes=20)), cached)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get_market_quote('OTHER', NOW + timedelta(minutes=30))['current_price'], 50)
        self.assertEqual(get.call_count, 3)

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service.requests.get')
    def test_transient_rate_limit_does_not_trigger_usage_quota_handling(self, get, key):
        response = Response()
        response.status_code = 429
        response._content = b'{"error":{"code":"rate_limit_reached"}}'
        get.return_value = response
        with self.assertRaises(MarketstackDataError) as caught:
            get_market_quote('FRVO', NOW)
        self.assertNotIsInstance(caught.exception, MarketstackQuotaError)
        self.assertFalse(list(self.cache_dir.glob('quota-*.json')))

    @patch('marketstack_service._api_key', return_value='test-key')
    @patch('marketstack_service._get_json')
    def test_intraday_quota_keeps_marketstack_close_and_pauses_other_tickers(self, get_json, key):
        get_json.side_effect = [
            {'data': [daily('2026-06-11', 90, 105)]}, MarketstackQuotaError(),
            {'data': [dict(daily('2026-06-12', 50, 80), symbol='OTHER')]},
        ]
        self.assertTrue(get_market_quote('FRVO', NOW)['is_eod'])
        self.assertTrue(get_market_quote('FRVO', NOW + timedelta(minutes=59))['is_eod'])
        with self.assertRaises(MarketstackQuotaError):
            get_market_quote('OTHER', NOW + timedelta(minutes=59))
        self.assertEqual(get_json.call_count, 2)
        self.assertEqual(get_market_quote('OTHER', NOW + timedelta(hours=1))['current_price'], 50)


class MarketstackStockIntegrationTests(unittest.TestCase):
    def test_marketstack_quote_and_local_percent_reach_the_app_and_pe(self):
        from stock_service import analyze_stock
        from flask import render_template
        from app import app
        from bs4 import BeautifulSoup

        ticker = ticker_data()
        ticker.info.update(trailingEps=5, trailingPE=9, forwardEps=8, forwardPE=9)
        quote = dict(current_price=100, high_52week=125, currency='USD', source='Marketstack end-of-day',
                     date='2026-06-12', is_eod=True)
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_market_quote', return_value=quote) as quote_request, patch('stock_service.get_asset_snapshot', return_value=None), patch('pe_service.get_annual_eps', return_value=[]):
            result = analyze_stock('FRVO')
        quote_request.assert_called_once_with('FRVO')
        self.assertEqual((result['current_price'], result['high_52week'], result['difference_percent']), (100, 125, -20))
        self.assertEqual((result['pe_price'], result['trailing_pe'], result['forward_pe']), (100, 20, 12.5))
        with app.test_request_context('/'):
            soup = BeautifulSoup(render_template('index.html', results=[result]), 'html.parser')
        detail = BeautifulSoup(soup.find('template').decode_contents(), 'html.parser')
        label = detail.select_one('.detail-price span')
        self.assertIn('Latest close', label.get_text())
        self.assertIn('Marketstack end-of-day', label['data-tooltip'])
        self.assertIn('2026-06-12', label['data-tooltip'])

    def test_marketstack_failure_uses_yahoo_only_in_local_mode(self):
        from stock_service import analyze_stock
        ticker = ticker_data()
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_market_quote', side_effect=MarketstackDataError()), patch('stock_service.get_asset_snapshot', return_value=None), patch('pe_service.get_annual_eps', return_value=[]):
            result = analyze_stock('FRVO')
            local = analyze_stock('FRVO', allow_yahoo_quote_fallback=True)
        self.assertEqual((local['current_price'], local['high_52week'], local['difference_percent']), (8, 40, -80))
        self.assertEqual(local['price_source'], 'Yahoo Finance')
        self.assertEqual((result['current_price'], result['high_52week'], result['difference_percent']), ('N/A', 'N/A', 'N/A'))
        self.assertEqual((result['pe_price'], result['trailing_pe'], result['forward_pe']), ('N/A', 'N/A', 'N/A'))
        self.assertEqual(result['price_source'], 'Marketstack')

    def test_web_analysis_falls_back_after_quota_only_in_local_mode(self):
        from app import app, result_store
        from urllib.parse import parse_qs, urlsplit

        self.assertFalse(app.config['LOCAL_YAHOO_QUOTE_FALLBACK'])
        ticker = ticker_data()
        ticker.info.update(trailingEps=2, forwardEps=4, regularMarketTime=1781287200)
        with patch('stock_service.yf.Ticker', return_value=ticker), patch('stock_service.yahoo_session'), patch('stock_service.get_market_quote', side_effect=MarketstackQuotaError()), patch('stock_service.get_asset_snapshot', return_value=None), patch('pe_service.get_annual_eps', return_value=[]):
            for local in (False, True):
                with self.subTest(local=local), patch.dict(app.config, {'LOCAL_YAHOO_QUOTE_FALLBACK': local}):
                    response = app.test_client().post('/', data={'tickers': 'FRVO'})
                    self.assertEqual(response.status_code, 302)
                    token = parse_qs(urlsplit(response.location).query)['token'][0]
                    rows, _, _ = result_store.pop(token)
                    result = rows[0]
                    if local:
                        self.assertEqual(result['price_source'], 'Yahoo Finance')
                        self.assertEqual((result['current_price'], result['high_52week'], result['difference_percent']), (8, 40, -80))
                        self.assertEqual((result['pe_price'], result['trailing_pe'], result['forward_pe']), (8, 4, 2))
                        self.assertEqual(result['price_as_of'], result['pe_quote_date'])
                        self.assertTrue(result['price_as_of'].endswith('+00:00'))
                    else:
                        self.assertEqual(result['price_source'], 'Marketstack')
                        self.assertEqual((result['current_price'], result['high_52week'], result['difference_percent']), ('N/A', 'N/A', 'N/A'))
                        self.assertEqual(result['pe_price'], 'N/A')
