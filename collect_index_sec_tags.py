"""Resumable S&P 500 + Nasdaq-100 SEC fact/tag discovery. No AI calls."""
import argparse
from collections import Counter
from datetime import datetime,timezone,date
import json,time
from hashlib import sha256
import sec_service
from sec_storage import SecStore, _safe_name
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from bs4 import BeautifulSoup
from sec_service import _get_json,_STORE,_CACHE
from sec_storage import _write_json

ROOT=Path(__file__).resolve().parent
SP_URL="https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NDX_URL="https://api.nasdaq.com/api/quote/list-type/nasdaq100"


class DiscoveryStore(SecStore):
    """Aggregate catalogue updates to avoid rewriting each tag per company."""
    def __init__(self):
        super().__init__(); self.records={}; self.dirty=set()

    def observe_tags(self,url,data,observed_at=None):
        if not isinstance(data,dict) or not isinstance(data.get("facts"),dict):return super().observe_tags(url,data,observed_at)
        observed_at=observed_at or datetime.now(timezone.utc).isoformat()
        cik=str(data.get("cik","unknown")).zfill(10)
        for namespace,tags in data["facts"].items():
            for tag,meta in tags.items():
                key=(namespace,tag)
                path=self.root/"tag_catalog"/_safe_name(namespace)/(_safe_name(tag)+".json")
                if key not in self.records:
                    self.records[key]=json.loads(path.read_text(encoding="utf-8")) if path.exists() else dict(namespace=namespace,tag=tag,status="observed",first_seen=observed_at,companies=[],sources=[],definitions=[])
                record=self.records[key]
                label,description=meta.get("label",tag),meta.get("description","")
                fingerprint=sha256(json.dumps([label,description],ensure_ascii=False).encode()).hexdigest()
                if not any(d["fingerprint"]==fingerprint for d in record["definitions"]):record["definitions"].append(dict(label=label,description=description,fingerprint=fingerprint,first_seen=observed_at))
                record.update(last_seen=observed_at,companies=sorted(set(record["companies"]+[cik])),sources=sorted(set(record["sources"]+[url])))
                self.dirty.add(key)

    def flush(self):
        for namespace,tag in sorted(self.dirty):
            _write_json(self.root/"tag_catalog"/namespace/(tag+".json"),self.records[(namespace,tag)])
        self.dirty.clear()


def normal(symbol):return symbol.upper().replace("-", ".")


def external(url):
    with urlopen(Request(url,headers={"User-Agent":"Mozilla/5.0 FinancialAnalysisLocal research"}),timeout=30) as r:
        return r.read().decode("utf-8")


def universe(folder):
    target=folder/"universe.json"
    if target.exists():return json.loads(target.read_text(encoding="utf-8"))
    html=external(SP_URL)
    (folder/"sp500_source.html").write_text(html,encoding="utf-8")
    table=BeautifulSoup(html,"html.parser").find("table",id="constituents")
    if table is None:raise ValueError("S&P constituent table absent")
    headers=[c.get_text(" ",strip=True) for c in table.find("tr").find_all(["th","td"])]
    symbol_col=headers.index("Symbol"); name_col=headers.index("Security"); cik_col=headers.index("CIK")
    entries=[]
    for row in table.find_all("tr")[1:]:
        cells=row.find_all("td")
        if len(cells)<=max(symbol_col,name_col,cik_col):continue
        entries.append(dict(symbol=cells[symbol_col].get_text(strip=True),name=cells[name_col].get_text(strip=True),index="sp500",listed_cik=cells[cik_col].get_text(strip=True)))
    if not 450<=len(entries)<=550:raise ValueError("Unexpected S&P universe size")
    nasdaq=json.loads(external(NDX_URL))
    _write_json(folder/"nasdaq100_source.json",nasdaq)
    nrows=nasdaq["data"]["data"]["rows"]
    if not 90<=len(nrows)<=115:raise ValueError("Unexpected Nasdaq-100 universe size")
    for row in nrows:entries.append(dict(symbol=row["symbol"],name=row["companyName"],index="nasdaq100"))
    tickers=_get_json("https://www.sec.gov/files/company_tickers.json",ttl=86400)
    lookup={normal(r["ticker"]):str(r["cik_str"]).zfill(10) for r in tickers.values()}
    issuers={}; unmatched=[]
    for entry in entries:
        cik=lookup.get(normal(entry["symbol"]))
        if not cik and str(entry.get("listed_cik","")).isdigit():cik=str(int(entry["listed_cik"])).zfill(10)
        if not cik:
            unmatched.append(entry);continue
        item=issuers.setdefault(cik,dict(cik=cik,symbols=[],indices=[],name=entry["name"]))
        item["symbols"]=sorted(set(item["symbols"]+[entry["symbol"]]))
        item["indices"]=sorted(set(item["indices"]+[entry["index"]]))
    result=dict(retrieved_at=datetime.now(timezone.utc).isoformat(),sources={"sp500":SP_URL,"nasdaq100":NDX_URL},nasdaq_source_date=nasdaq["data"].get("date"),symbol_counts=dict(Counter(e["index"] for e in entries)),companies=sorted(issuers.values(),key=lambda r:r["cik"]),unmatched_symbols=unmatched)
    _write_json(target,result)
    return result


def revenue_related(tag):
    lower=tag.split(":")[-1].lower()
    return ("revenue" in lower or lower in ("sales","netsales")) and not any(word in lower for word in ("costof","costs","liability","proforma","discontinued","deferred","remainingperformance","reconciliation","policy","adjustment"))


def operating_related(tag):
    lower=tag.split(":")[-1].lower()
    return "operatingincomeloss" in lower and "nonoperating" not in lower


def analyze(data,asof):
    tags=[]; revenue=[]; operating=[]
    for ns,group in data.get("facts",{}).items():
        for tag,meta in group.items():
            qualified=ns+":"+tag
            item=dict(tag=qualified,label=meta.get("label",tag),description=meta.get("description", ""))
            tags.append(item)
            lower=tag.lower()
            if not (revenue_related(tag) or operating_related(tag)):continue
            periods=set(); currencies=set()
            for unit,facts in meta.get("units",{}).items():
                # Annual monetary totals only; no ratios, per-share values or shares.
                if "/" in unit or unit in ["shares","pure"]:continue
                for fact in facts:
                    try:
                        if fact.get("form") not in ["10-K","10-K/A","20-F","20-F/A","40-F","40-F/A"] or fact.get("filed", "")>asof or not fact.get("start"):continue
                        days=(date.fromisoformat(fact["end"])-date.fromisoformat(fact["start"])).days+1
                        if 350<=days<=380:
                            periods.add((fact["start"],fact["end"]))
                            currencies.add(unit)
                    except (KeyError,TypeError,ValueError):continue
            if not periods:continue
            item=dict(item,annual_periods=len(periods),latest_period_end=max(p[1] for p in periods),currencies=sorted(currencies))
            # This broad discovery list intentionally includes components;
            # presence must never be treated as a verified consolidated total.
            if revenue_related(tag):revenue.append(item)
            if operating_related(tag):operating.append(item)
    return dict(company=data.get("entityName"),tag_count=len(tags),tags=tags,revenue_candidates=revenue,operating_income_candidates=operating)


def report(folder,universe_data,checkpoint,asof):
    expanded=[json.loads((folder/r["detail_file"]).read_text(encoding="utf-8")) if r.get("detail_file") else r for r in checkpoint.values()]
    successful=[r for r in expanded if r["status"]=="ok"]
    alltags={}; candidates={"annual_revenue":{},"annual_operating_income":{}}
    for row in successful:
        for item in row["analysis"]["tags"]:
            record=alltags.setdefault(item["tag"],dict(item,companies=[]))
            record["companies"].append(row["cik"])
        for concept,field in [("annual_revenue","revenue_candidates"),("annual_operating_income","operating_income_candidates")]:
            for item in row["analysis"][field]:
                record=candidates[concept].setdefault(item["tag"],dict(tag=item["tag"],label=item["label"],description=item["description"],companies=[],example_ciks=[],currencies=[]))
                record["companies"].append(row["cik"])
                record["example_ciks"]=record["companies"][:5]
                record["currencies"]=sorted(set(record["currencies"]+item["currencies"]))
    _write_json(folder/"all_tag_definitions.json",alltags)
    compact={}
    for concept,values in candidates.items():
        compact[concept]=[]
        for item in values.values():
            record={k:v for k,v in item.items() if k!="companies"}
            record.update(company_count=len(item["companies"]),status="observed_candidate",statement_verified=False)
            compact[concept].append(record)
        compact[concept].sort(key=lambda r:(-r["company_count"],r["tag"]))
    _write_json(folder/"candidate_tags.json",compact)
    registry=json.loads((ROOT/"config"/"financial_tag_registry.json").read_text(encoding="utf-8"))
    rev_known=set(registry["concepts"]["annual_revenue"]["candidate_tags"])
    op_known=set(registry["concepts"]["annual_operating_income"]["candidate_tags"])
    counts=dict(known_revenue_tag_present=0,known_operating_income_tag_present=0,both_known_tags_present=0)
    exceptions=[]
    for row in successful:
        rev=any(t["tag"] in rev_known for t in row["analysis"]["revenue_candidates"])
        op=any(t["tag"] in op_known for t in row["analysis"]["operating_income_candidates"])
        counts["known_revenue_tag_present"]+=int(rev);counts["known_operating_income_tag_present"]+=int(op);counts["both_known_tags_present"]+=int(rev and op)
        if not (rev and op):exceptions.append(dict(cik=row["cik"],symbols=row["symbols"],known_revenue=rev,known_operating_income=op,revenue_candidates=[r["tag"] for r in row["analysis"]["revenue_candidates"]],operating_candidates=[r["tag"] for r in row["analysis"]["operating_income_candidates"]]))
    failed=[r for r in expanded if r["status"]!="ok"]
    summary=dict(as_of=asof,symbol_counts=universe_data["symbol_counts"],unique_companies=len(universe_data["companies"]),processed=len(checkpoint),successful=len(successful),failed=len(failed),unmatched_symbols=universe_data["unmatched_symbols"],unique_tags=len(alltags),revenue_candidate_tags=len(compact["annual_revenue"]),operating_income_candidate_tags=len(compact["annual_operating_income"]),presence_counts=counts,important_limit="Tag presence in annual facts is not verified consolidated-revenue selection, six-year coverage, or calculation accuracy. Banks/insurers/IFRS can need separate concepts.")
    _write_json(folder/"summary.json",summary);_write_json(folder/"exceptions.json",exceptions);_write_json(folder/"failures.json",failed)
    return summary,compact


def publish_candidates(folder,summary):
    """Publish discovery evidence without changing active metric rules."""
    if summary["processed"] != summary["unique_companies"]:
        raise ValueError("Cannot publish an incomplete discovery run")
    candidates=json.loads((folder/"candidate_tags.json").read_text(encoding="utf-8"))
    _write_json(ROOT/"config"/"financial_tag_candidates.json",dict(schema_version=1,as_of=summary["as_of"],universe="S&P 500 plus Nasdaq-100, deduplicated by CIK",successful_companies=summary["successful"],status="observed_candidates_only",policy="Presence is not consolidated-total verification. Candidate records are not automatic fallback rules or active mappings.",concepts=candidates))
    registry_path=ROOT/"config"/"financial_tag_registry.json"
    registry=json.loads(registry_path.read_text(encoding="utf-8"))
    registry["discovery_catalog"]="config/financial_tag_candidates.json"
    registry["last_discovery_run"]=dict(as_of=summary["as_of"],companies=summary["unique_companies"],successful=summary["successful"],failed=summary["failed"],source_report="data/sec/discovery/"+summary["as_of"]+"/summary.json")
    _write_json(registry_path,registry)


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--as-of",default="2026-11-04");parser.add_argument("--limit",type=int,default=0);parser.add_argument("--retry-failures",action="store_true")
    args=parser.parse_args();date.fromisoformat(args.as_of)
    global _STORE
    _STORE=DiscoveryStore();sec_service._STORE=_STORE
    folder=_STORE.root/"discovery"/args.as_of;folder.mkdir(parents=True,exist_ok=True)
    u=universe(folder)
    checkpoint_path=folder/"checkpoint.json";checkpoint=json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    # Migrate the initial sample into per-company files; the resume index stays small.
    for cik,row in list(checkpoint.items()):
        if "analysis" in row:
            detail="companies/"+cik+".json";_write_json(folder/detail,row)
            checkpoint[cik]={k:v for k,v in row.items() if k!="analysis"};checkpoint[cik]["detail_file"]=detail
    _write_json(checkpoint_path,checkpoint)
    companies=u["companies"][:args.limit] if args.limit else u["companies"]
    print("Universe:",u["symbol_counts"],"unique companies",len(u["companies"]),"unmatched",len(u["unmatched_symbols"]),flush=True)
    started=time.monotonic();network=0
    for item in companies:
        cik=item["cik"]
        if cik in checkpoint and (checkpoint[cik]["status"]=="ok" or not args.retry_failures):continue
        url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        outcome=None
        for attempt in range(3):
            try:
                data=_get_json(url,ttl=86400)
                if str(data.get("cik","")).zfill(10)!=cik:raise ValueError("CIK mismatch")
                _STORE.observe_tags(url,data)
                outcome=dict(item,status="ok",source=url,analysis=analyze(data,args.as_of));break
            except HTTPError as error:
                if error.code in [429,500,502,503,504] and attempt<2:
                    time.sleep(2**(attempt+1));continue
                outcome=dict(item,status="error",error_type=type(error).__name__,http_status=error.code);break
            except Exception as error:
                outcome=dict(item,status="error",error_type=type(error).__name__,message=str(error)[:180]);break
        detail="companies/"+cik+".json";_write_json(folder/detail,outcome)
        checkpoint[cik]={k:v for k,v in outcome.items() if k!="analysis"};checkpoint[cik]["detail_file"]=detail
        _CACHE.pop(url,None)
        if (network+1)%50==0:_STORE.flush()
        _write_json(checkpoint_path,checkpoint)
        network+=1
        if network%10==0 or outcome["status"]!="ok":
            print("Processed",len(checkpoint),"/",len(companies),"latest",item["symbols"],outcome["status"],"elapsed",round(time.monotonic()-started,1),"s",flush=True)
    _STORE.flush()
    summary,_=report(folder,u,checkpoint,args.as_of)
    if not args.limit:publish_candidates(folder,summary)
    print(json.dumps(summary,indent=2),flush=True)
    print("Report directory:",folder,flush=True)

if __name__=="__main__":main()
