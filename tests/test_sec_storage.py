from datetime import date
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sec_service
from sec_storage import SecStore, load_standard_tag

URL="https://data.sec.gov/api/xbrl/companyconcept/CIK0000320193/us-gaap/EarningsPerShareDiluted.json"
PAYLOAD={"cik":320193,"taxonomy":"us-gaap","tag":"EarningsPerShareDiluted","label":"Diluted EPS","description":"Earnings per diluted share","units":{"USD/shares":[]}}

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=SecStore(self.temp.name)

    def test_restart_reuses_disk_without_network(self):
        with patch.object(sec_service,"_STORE",self.store),patch.object(sec_service,"_CACHE",{}),patch.object(sec_service,"urlopen",return_value=io.BytesIO(json.dumps(PAYLOAD).encode())) as request:
            first=sec_service._get_json(URL)
            self.assertEqual(request.call_count,1)
            sec_service._CACHE.clear()  # Simulate a restarted process.
            second=sec_service._get_json(URL)
            self.assertEqual(request.call_count,1)
            self.assertEqual(first,second)
            self.assertEqual(sec_service._CACHE[URL][0],self.store.load(URL)["retrieved_epoch"])

    def test_expired_data_refreshes_and_preserves_snapshots(self):
        self.store.save(URL,PAYLOAD)
        directory=self.store.resource_directory(URL)
        manifest=json.loads((directory/"latest.json").read_text())
        manifest["retrieved_epoch"]-=1000
        (directory/"latest.json").write_text(json.dumps(manifest))
        self.assertIsNone(self.store.load(URL,max_age=10))
        self.assertIsNotNone(self.store.load(URL))  # Available for explicit historical rechecking.
        updated=dict(PAYLOAD,label="Updated EPS")
        with patch.object(sec_service,"_STORE",self.store),patch.object(sec_service,"_CACHE",{}),patch.object(sec_service,"urlopen",return_value=io.BytesIO(json.dumps(updated).encode())):
            self.assertEqual(sec_service._get_json(URL,ttl=10),updated)
        self.assertEqual(len(list((directory/"snapshots").glob("*.json"))),2)

    def test_corrupt_snapshot_is_not_reused(self):
        manifest=self.store.save(URL,PAYLOAD)
        (self.store.resource_directory(URL)/"snapshots"/manifest["snapshot"]).write_text("{}")
        self.assertIsNone(self.store.load(URL))

    def test_failed_refresh_does_not_replace_archived_response(self):
        self.store.save(URL,PAYLOAD)
        with patch.object(sec_service,"_STORE",self.store),patch.object(sec_service,"_CACHE",{}),patch.object(sec_service,"urlopen",side_effect=OSError("offline")):
            with self.assertRaises(OSError): sec_service._get_json(URL,ttl=0)
        self.assertEqual(self.store.load(URL)["data"],PAYLOAD)

    def test_tag_catalog_merges_companies_and_preserves_definition_versions(self):
        self.store.save(URL,PAYLOAD)
        revised=dict(PAYLOAD,cik=789019,description="A revised definition")
        self.store.observe_tags("https://data.sec.gov/api/xbrl/companyfacts/CIK0000789019.json",revised)
        path=self.store.root/"tag_catalog"/"us-gaap"/"EarningsPerShareDiluted.json"
        record=json.loads(path.read_text())
        self.assertEqual(record["status"],"observed")
        self.assertEqual(record["companies"],["0000320193","0000789019"])
        self.assertEqual(len(record["definitions"]),2)

    def test_mapping_decisions_require_evidence_and_are_not_duplicated(self):
        evidence={"source_url":URL,"basis":"Known annual EPS rule"}
        for _ in range(2): self.store.record_mapping(320193,"annual_eps","us-gaap:EarningsPerShareDiluted","standard_rule",evidence,True)
        path=self.store.root/"company_mappings"/"0000320193.json"
        self.assertEqual(len(json.loads(path.read_text())["decisions"]),1)
        with self.assertRaises(ValueError): self.store.record_mapping(320193,"revenue","unknown","ai_with_checks",evidence,True)
        evidence=dict(evidence,statement_line="Consolidated revenue")
        self.store.record_mapping(320193,"revenue","unknown","ai_with_checks",evidence,False)
        self.assertEqual(json.loads(path.read_text())["decisions"][-1]["status"],"rejected")

    def test_unknown_candidates_not_promoted_and_urls_cannot_store_credentials(self):
        self.assertEqual(load_standard_tag("annual_diluted_eps"),"us-gaap:EarningsPerShareDiluted")
        with self.assertRaises(ValueError): load_standard_tag("annual_revenue")
        for url in ["https://api.marketstack.com/v2/eod?access_key=secret","https://data.sec.gov/test?key=secret","https://user:password@data.sec.gov/test"]:
            with self.assertRaises(ValueError): self.store.save(url,{})


class AssetSnapshotTests(unittest.TestCase):
    as_of = date(2026, 11, 7)

    @staticmethod
    def fact(value, end='2026-09-30', filed='2026-11-01', accession='0000000001-26-000002', form='10-Q'):
        return dict(val=value, end=end, filed=filed, accn=accession, form=form)

    @staticmethod
    def units(*facts, currency='USD'):
        return {'units': {currency: list(facts)}}

    def test_uses_latest_matching_filing_with_no_older_cash_fallback(self):
        old = self.fact(5, '2026-06-30', '2026-08-01', '0000000001-26-000001')
        future = self.fact(200, '2026-09-30', '2026-11-08', '0000000001-26-000003')
        tags = {
            'Assets': self.units(self.fact(100), old, future),
            'AssetsCurrent': self.units(self.fact(40)),
            'CashAndCashEquivalentsAtCarryingValue': self.units(old, future),
            'CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents': self.units(self.fact(12)),
        }
        result = sec_service._select_asset_snapshot({'facts': {'us-gaap': tags}}, self.as_of)
        self.assertEqual(result['as_of'], '2026-09-30')
        self.assertEqual(result['total_assets'], 100)
        self.assertEqual(result['current_assets'], 40)
        self.assertEqual(result['noncurrent_assets'], 60)
        self.assertIsNone(result['cash_and_equivalents'])

    def test_preserves_ifrs_currency_and_explicit_zero(self):
        tags = {
            'Assets': self.units(self.fact(90, form='20-F'), currency='EUR'),
            'CurrentAssets': self.units(self.fact(30, form='20-F'), currency='EUR'),
            'CashAndCashEquivalents': self.units(self.fact(0, form='20-F'), currency='EUR'),
        }
        result = sec_service._select_asset_snapshot({'facts': {'ifrs-full': tags}}, self.as_of)
        self.assertEqual(result['currency'], 'EUR')
        self.assertEqual(result['noncurrent_assets'], 60)
        self.assertEqual(result['cash_and_equivalents'], 0)

    def test_inconsistent_or_wrong_currency_components_are_unavailable(self):
        tags = {
            'Assets': self.units(self.fact(100)),
            'AssetsCurrent': self.units(self.fact(110)),
            'CashAndCashEquivalentsAtCarryingValue': self.units(self.fact(8), currency='EUR'),
        }
        result = sec_service._select_asset_snapshot({'facts': {'us-gaap': tags}}, self.as_of)
        self.assertIsNone(result['current_assets'])
        self.assertIsNone(result['noncurrent_assets'])
        self.assertIsNone(result['cash_and_equivalents'])


    def test_reconciled_apple_borrowings_count_term_debt_and_commercial_paper_once(self):
        def apple(value):
            return self.fact(value, '2026-09-26', '2026-11-03', '0000320193-26-000026', '10-K')

        tags = {
            'Assets': self.units(apple(404548000000)),
            'LongTermDebt': self.units(apple(78114000000)),
            'LongTermDebtCurrent': self.units(apple(9906000000)),
            'LongTermDebtNoncurrent': self.units(apple(68208000000)),
            'CommercialPaper': self.units(apple(1997000000)),
        }
        facts = {'cik': 320193, 'facts': {'us-gaap': tags}}
        result = sec_service._select_asset_snapshot(facts, self.as_of)
        self.assertEqual(result['borrowings']['amount'], 80111000000)
        self.assertTrue(result['borrowings']['reconciled'])

        del tags['CommercialPaper']
        result = sec_service._select_asset_snapshot(facts, self.as_of)
        self.assertEqual(result['borrowings']['amount'], 78114000000)
        self.assertTrue(result['borrowings']['reconciled'])
        self.assertEqual(result['borrowings']['coverage'], 'available_standard_data')

    def test_unverified_borrowings_use_one_same_filing_line(self):
        tags = {
            'Assets': self.units(self.fact(100)),
            'LongTermDebt': self.units(self.fact(40)),
            'LongTermDebtCurrent': self.units(self.fact(10)),
            'LongTermDebtNoncurrent': self.units(self.fact(30)),
            'ShortTermBorrowings': self.units(self.fact(8)),
            'CommercialPaper': self.units(self.fact(8)),
        }
        result = sec_service._select_asset_snapshot({'facts': {'us-gaap': tags}}, self.as_of)
        self.assertEqual(result['borrowings']['amount'],48)
        self.assertTrue(result['borrowings']['reconciled'])
        self.assertNotIn('us-gaap:CommercialPaper',result['borrowings']['fields'])

    def test_zero_partial_and_wrong_period_debt_do_not_imply_debt_free(self):
        tags = {
            'Assets': self.units(self.fact(100)),
            'ShortTermBorrowings': self.units(self.fact(0)),
            'LongTermDebt': self.units(self.fact(30, '2026-06-30', '2026-08-01', '0000000001-26-000001')),
        }
        result = sec_service._select_asset_snapshot({'facts': {'us-gaap': tags}}, self.as_of)
        self.assertIsNone(result['borrowings'])

if __name__=="__main__":unittest.main()
