import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import collect_index_sec_tags as discovery

class DiscoveryTests(unittest.TestCase):
    def test_only_annual_monetary_candidate_facts_are_counted(self):
        annual={"start":"2024-01-01","end":"2024-12-31","filed":"2025-02-01","form":"10-K","val":100}
        quarter=dict(annual,start="2024-10-01")
        future=dict(annual,filed="2027-01-01")
        data={"entityName":"Example","facts":{"us-gaap":{
            "Revenues":{"label":"Revenue","description":"Total","units":{"USD":[annual,quarter,future],"USD/shares":[annual]}},
            "OperatingIncomeLoss":{"units":{"USD":[annual]}},
            "RevenuePerShare":{"units":{"USD/shares":[annual]}},
            "Assets":{"units":{"USD":[annual]}}
        }}}
        result=discovery.analyze(data,"2026-11-04")
        self.assertEqual(result["tag_count"],4)
        self.assertEqual([r["tag"] for r in result["revenue_candidates"]],["us-gaap:Revenues"])
        self.assertEqual(result["revenue_candidates"][0]["annual_periods"],1)
        self.assertEqual(len(result["operating_income_candidates"]),1)

    def test_publishing_preserves_active_mapping_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/"config").mkdir();folder=root/"run";folder.mkdir()
            registry={"concepts":{"annual_diluted_eps":{"status":"active","tag":"us-gaap:EarningsPerShareDiluted"},"annual_revenue":{"status":"candidate","candidate_tags":["us-gaap:Revenues"]}}}
            (root/"config"/"financial_tag_registry.json").write_text(json.dumps(registry))
            (folder/"candidate_tags.json").write_text(json.dumps({"annual_revenue":[{"tag":"us-gaap:SalesRevenueNet","status":"observed_candidate"}]}))
            summary={"processed":1,"unique_companies":1,"as_of":"2026-11-04","successful":1,"failed":0}
            with patch.object(discovery,"ROOT",root):discovery.publish_candidates(folder,summary)
            updated=json.loads((root/"config"/"financial_tag_registry.json").read_text())
            self.assertEqual(updated["concepts"],registry["concepts"])
            self.assertTrue((root/"config"/"financial_tag_candidates.json").exists())

    def test_related_name_filter_does_not_confuse_sales_or_nonoperating_income(self):
        self.assertFalse(discovery.revenue_related("us-gaap:ProceedsFromSaleOfAvailableForSaleSecurities"))
        self.assertFalse(discovery.revenue_related("us-gaap:CostOfRevenue"))
        self.assertFalse(discovery.operating_related("us-gaap:NonoperatingIncomeExpense"))
        self.assertTrue(discovery.revenue_related("us-gaap:Revenues"))
        self.assertTrue(discovery.operating_related("us-gaap:OperatingIncomeLoss"))

    def test_share_class_normalisation(self):
        self.assertEqual(discovery.normal("BRK-B"),discovery.normal("BRK.B"))

    def test_buffered_catalogue_preserves_versions_and_observed_status(self):
        with tempfile.TemporaryDirectory() as directory,patch.dict("os.environ",{"FINANCIAL_DATA_DIR":directory}):
            store=discovery.DiscoveryStore()
            url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000000001.json"
            data={"cik":1,"facts":{"us-gaap":{"Revenues":{"label":"Revenue","description":"Company total"}}}}
            store.observe_tags(url,data)
            store.observe_tags(url,dict(data,cik=2))
            path=store.root/"tag_catalog"/"us-gaap"/"Revenues.json"
            self.assertFalse(path.exists())
            store.flush()
            record=json.loads(path.read_text())
            self.assertEqual(record["companies"],["0000000001","0000000002"])
            self.assertEqual(record["status"],"observed")
            self.assertEqual(len(record["definitions"]),1)

if __name__=="__main__":unittest.main()
