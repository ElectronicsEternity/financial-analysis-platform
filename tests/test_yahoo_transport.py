"""Market-data trust and issuer-name fallback regressions; no network or AI."""
import os
os.environ.setdefault('OPENAI_API_KEY','test-placeholder')
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import yahoo_transport
import company_service


class YahooTransportTests(unittest.TestCase):
    def tearDown(self):
        yahoo_transport.ca_bundle.cache_clear()

    def test_bundle_includes_server_trust_and_keeps_mozilla_roots(self):
        with TemporaryDirectory() as root:
            base=Path(root)/'mozilla.pem';base.write_text('MOZILLA ROOTS',encoding='ascii')
            certs=[(b'server-root','x509_asn',True),(b'server-specific','x509_asn',{'1.3.6.1.5.5.7.3.1'}),
                   (b'client-only','x509_asn',{'1.3.6.1.5.5.7.3.2'}),(b'not-a-certificate','pkcs_7_asn',True)]
            yahoo_transport.ca_bundle.cache_clear()
            with patch.dict(os.environ,{'FINANCIAL_DATA_DIR':root}), patch('yahoo_transport.certifi.where',return_value=str(base)), \
                 patch('yahoo_transport.ssl.enum_certificates',return_value=certs,create=True), \
                 patch('yahoo_transport.ssl.DER_cert_to_PEM_cert',side_effect=lambda b:b.decode()):
                first=yahoo_transport.ca_bundle();again=yahoo_transport.ca_bundle()
            self.assertEqual(first,again)
            text=Path(first).read_text(encoding='ascii')
            self.assertIn('MOZILLA ROOTS',text);self.assertIn('server-root',text);self.assertIn('server-specific',text)
            self.assertNotIn('client-only',text);self.assertNotIn('not-a-certificate',text)

    def test_session_keeps_certificate_verification_enabled(self):
        with patch('yahoo_transport.ca_bundle',return_value='trusted-roots.pem'),patch('yahoo_transport.requests.Session') as session:
            yahoo_transport.yahoo_session()
        session.assert_called_once_with(impersonate='chrome',verify='trusted-roots.pem')

    def test_name_fallback_uses_cached_sec_mapping_only(self):
        cached=dict(data={'0':dict(ticker='NVDA',title='NVIDIA CORP')})
        with patch('sec_service._STORE.load',return_value=cached),patch('sec_service._get_json',side_effect=AssertionError('No network')) as api:
            self.assertEqual(company_service.get_cached_company_name('NVDA'),'NVIDIA CORP')
            self.assertEqual(company_service.get_cached_company_name('UNKNOWN'),'UNKNOWN')
        api.assert_not_called()

    def test_failed_market_data_preserves_name_and_marks_data_unavailable(self):
        import app
        from bs4 import BeautifulSoup
        with patch.object(app,'analyze_stock',side_effect=RuntimeError('Provider unavailable')), \
             patch.object(app,'get_cached_company_name',return_value='NVIDIA Corporation'), \
             patch.object(app.disclosure_service,'cached',return_value=None):
            response=app.app.test_client().post('/',data={'tickers':'NVDA'},follow_redirects=True)
        self.assertEqual(response.status_code,200)
        soup=BeautifulSoup(response.data,'html.parser')
        self.assertEqual(soup.select_one('.company-name').get_text(),'NVIDIA Corporation')
        self.assertEqual(soup.select_one('.company-data-note').get_text(),'N/A')
        self.assertNotIn('ERROR',soup.select_one('.company-select').get_text())


if __name__=='__main__':unittest.main()
