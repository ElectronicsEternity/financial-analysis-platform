"""Deterministic debt selection from classified SEC standard concepts.

No network, model calls, description interpretation or issuer-specific recipes.
The caller supplies amounts from ONE issuer/date/currency/filing version.
Reconciliation covers available standard data, not undisclosed obligations.
"""
from itertools import combinations
import math
import re

ENGINE_VERSION = "standard_keywords_v1"
DEFINITION = "Current and noncurrent borrowings plus finance lease liabilities, counted once. Operating leases are separate."
DISCLOSURE = "Figures use available SEC standard data. Identified amounts may not reflect all financing obligations."
ELIGIBLE = {"borrowings", "finance_leases", "operating_leases", "combined_or_unspecified_leases",
            "combined_debt_and_leases", "financial_sector_funding"}


def valid(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def normalise(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def close(a, b, tolerance=.01):
    # Company Facts does not supply original display precision. Do not infer
    # a rounding allowance from value magnitude or an old reviewed filing.
    return math.isclose(a, b, rel_tol=0, abs_tol=tolerance)


def excluded_name(tag):
    name = normalise(tag)
    if name == "debtinstrumentcarryingamount":
        return True  # Gross note disclosure, not automatically net carrying debt.
    return any(word in name for word in (
        "fairvalue", "faceamount", "principalamount", "unamortized", "issuancecost", "discountpremium",
        "interestrate", "interestexpense", "interestcost", "interestpaid", "interestpayable",
        "percent", "weightedaverage", "covenant", "numberof", "discountrate", "remainingterm",
        "proceeds", "repayment", "payment", "increase", "decrease", "noncash", "expense",
        "amortization", "gainloss", "extinguishment", "reclassification", "undiscounted",
        "amountavailable", "undrawn", "unused", "capacity", "commitment", "maximum",
        "dueyear", "yearone", "yeartwo", "yearthree", "yearfour", "yearfive", "thereafter",
        "textblock", "extensible", "enumeration", "statementoffinancialposition", "table",
        "recognizedasofacquisition", "recognisedasofacquisition", "businesscombination",
        "receivable", "rightofuseasset", "guarantee", "collateral", "securedby", "conversion", "gross",
    )) or name.endswith(("axis", "domain", "member"))


def descriptor(qname, group, title=""):
    """Keyword matching on names/titles with fixed standard-family aliases."""
    tag = qname.split(":", 1)[1]
    name, label = normalise(tag), normalise(title)
    if excluded_name(tag) or group not in ELIGIBLE:
        return None
    if group == "financial_sector_funding":
        if not any(w in name for w in ("repurchase", "federalfundspurchased", "securitiesloaned", "securityloaned")):
            return None  # Deposits and investment assets are not automatically borrowing.
        if any(w in name for w in ("resell", "reverse", "fundssold", "purchasedunder")):
            return None
        if "asset" in name:
            return None  # A repo-related asset disclosure is not the borrowing balance.
        family = "secured_funding"
    elif group in {"finance_leases", "operating_leases", "combined_or_unspecified_leases"}:
        family = {"finance_leases": "finance", "operating_leases": "operating",
                  "combined_or_unspecified_leases": "unseparated_leases"}[group]
    elif group == "combined_debt_and_leases":
        # Only explicitly finance/capital-labelled aggregates can be used under
        # the financing-debt definition. Unspecified lease totals remain separate.
        family = "financing" if any(w in name for w in ("capitallease", "financelease")) or name == "debtcurrent" else "unseparated_debt_leases"
        if family == "financing" and (name.startswith("longterm") or name == "debtandcapitalleaseobligationsincludingcurrentmaturities"):
            family = "long_financing"
    elif name in {"borrowings", "debtlongtermandshorttermcombinedamount"}:
        family = "all_borrowings"
    elif "commercialpaper" in name:
        family = "paper"
    elif "otherlongtermdebt" in name:
        family = "other_long"
    elif "othershortterm" in name:
        family = "other_short"
    elif "shorttermbank" in name:
        family = "bank_short"
    elif "shorttermnonbank" in name:
        family = "nonbank_short"
    elif "shortterm" in name or name == "currentborrowingsandcurrentportionofnoncurrentborrowings":
        family = "short"
    elif "lineofcredit" in name or "creditfacility" in name:
        family = "credit"
    elif "note" in name or "bond" in name or "debenture" in name:
        family = "notes"
    elif "longtermdebt" in name or "longtermborrow" in name or "noncurrentborrow" in name or name == "currentportionoflongtermborrowings":
        family = "long"
    else:
        family = "unresolved"

    role = "potential_total"
    text = name + " " + label
    if "currentandnoncurrent" in name or "includingcurrentmaturities" in name:
        role = "total"
    elif "noncurrent" in text:
        role = "noncurrent"
    elif "current" in text:
        role = "current"
    if family in {"finance", "operating", "unseparated_leases"} and role == "potential_total":
        role = "total"
    if family in {"all_borrowings", "paper", "short", "secured_funding"}:
        # A broad current-borrowing total is still a total of its own short-term
        # family; it must not be added to commercial paper already within it.
        role = "total" if role not in {"noncurrent"} else role
    if name in {"longtermnotesandloans", "longtermnotespayable", "notespayablenoncurrent", "longtermlineofcredit", "longtermborrowings", "noncurrentborrowings"}:
        role = "noncurrent"
    if name in {"notespayable", "notesandloanspayable", "lineofcredit", "convertiblenotespayable"}:
        role = "total"
    if family in {"financing", "long_financing"}:
        if name in {"debtandcapitalleaseobligations", "debtandfinanceleaseobligations"}:
            role = "total"
        elif name == "longtermdebtandcapitalleaseobligations":
            role = "noncurrent"
    return {"field": qname, "category": group, "label": title or tag,
            "family": family, "maturity_scope": role, "keyword_name": name,
            "finance_coverage": "included" if family == "financing" else "separate"}


def family_balance(rows):
    """Select a total OR complementary current/noncurrent values in one family."""
    result = {"amount": None, "complete": False, "fields": [], "issues": [], "checks": []}
    if not rows:
        result["issues"].append("Required balance unavailable; missing is not zero.")
        return result
    by_role = {}
    for role in ("total", "potential_total", "current", "noncurrent"):
        candidates = [r for r in rows if r["maturity_scope"] == role]
        if not candidates:
            continue
        values = {r["amount"] for r in candidates}
        if len(values) > 1:
            result["issues"].append("Different amounts share the same keyword category: " + ", ".join(r["field"] for r in candidates))
            continue
        # Equal aliases count once, not once per repeated tag.
        by_role[role] = sorted(candidates, key=lambda r: (len(r["field"]), r["field"]))[0]
    parts = [by_role[r] for r in ("current", "noncurrent") if r in by_role]
    total = by_role.get("total") or by_role.get("potential_total")
    if "total" in by_role and "potential_total" in by_role and not close(by_role["total"]["amount"], by_role["potential_total"]["amount"]):
        result["issues"].append("Reported total candidates disagree.")
    if total:
        result.update(amount=total["amount"], fields=[total], complete=total["maturity_scope"] == "total")
        if len(parts) == 2:
            matched = close(sum(p["amount"] for p in parts), total["amount"])
            result["checks"].append({"type": "current_plus_noncurrent", "total": total["field"],
                "components": [p["field"] for p in parts], "matches": matched})
            if matched:
                result["complete"] = True
            elif (total["maturity_scope"] == "potential_total"
                  and close(total["amount"], by_role["noncurrent"]["amount"])):
                # A plain long-term name can denote the noncurrent balance in
                # a company's JSON. An exact same-family amount match identifies
                # that alternative representation; retain the explicit two parts.
                result.update(amount=sum(p["amount"] for p in parts), fields=parts, complete=True)
                result["checks"].append({"type": "potential_total_matches_noncurrent_alias",
                    "fields": [total["field"], by_role["noncurrent"]["field"]], "matches": True})
            else:
                result.update(amount=sum(p["amount"] for p in parts), fields=parts, complete=False)
                result["issues"].append("Potential total does not match current plus noncurrent balances.")
        elif any(p["amount"] > total["amount"] + .01 for p in parts):
            result["complete"] = False
            result["issues"].append("A component exceeds its potential total.")
    elif len(parts) == 2:
        result.update(amount=sum(p["amount"] for p in parts), fields=parts, complete=True)
        result["checks"].append({"type": "complementary_current_noncurrent", "components": [p["field"] for p in parts], "matches": None})
    elif parts:
        result.update(amount=parts[0]["amount"], fields=parts)
        result["issues"].append("Only one current/noncurrent component is available.")
    if result["issues"]:
        result["complete"] = False
    if not valid(result["amount"]):
        result.update(amount=None, complete=False, fields=[])
    return result


def overlap_signals(rows):
    """OR detects candidates only; it never authorises a sum or discards data."""
    signals = []
    bounded = sorted(rows, key=lambda r: r["field"])[:40]
    for a, b in combinations(bounded, 2):
        same_family = a["family"] == b["family"] and a["family"] != "unresolved"
        if same_family:
            signals.append({"reason": "keyword_family", "fields": [a["field"], b["field"]],
                            "complementary": {a["maturity_scope"], b["maturity_scope"]} == {"current", "noncurrent"}})
    for total in bounded:
        if total["amount"] == 0:
            continue
        others = [r for r in bounded if r["field"] != total["field"] and 0 < r["amount"] < total["amount"]]
        for a, b in combinations(others, 2):
            if close(a["amount"] + b["amount"], total["amount"]):
                signals.append({"reason": "amount_reconciliation", "total": total["field"],
                                "fields": [a["field"], b["field"]], "authorises_sum": False})
                if len(signals) >= 200:
                    return signals
    return signals


class StandardDebtEngine:
    def __init__(self, document, version):
        self.fields = document.get("standard_groupings")
        if not isinstance(self.fields, dict) or not self.fields:
            raise ValueError("Classified SEC standard fields are required for debt calculations")
        for qname, meta in self.fields.items():
            if not isinstance(qname, str) or ":" not in qname or not isinstance(meta, dict) or not isinstance(meta.get("group"), str):
                raise ValueError("Invalid SEC standard category mapping")
        self.version = version

    def resolve(self, amount, taxonomy, filing, currency, available_tags):
        candidates, unknown, excluded = [], [], []
        for tag in sorted(available_tags):
            qname = taxonomy + ":" + tag
            meta = self.fields.get(qname)
            value = amount(tag)
            if not valid(value):
                continue
            if meta is None:
                if re.search(r"debt|borrow|lease|credit|notes?pay|repurchase", tag, re.I):
                    unknown.append({"field": qname, "amount": value, "category": "new_field", "reason": "No saved standard category mapping."})
                continue
            row = descriptor(qname, meta["group"], meta.get("label", ""))
            if row is not None:
                candidates.append(dict(row, amount=value))
            elif meta["group"] in ELIGIBLE:
                excluded.append({"field": qname, "reason": "Not an eligible outstanding financing balance."})
            elif meta["group"] in {"supplier_finance", "trade_payables", "payroll_and_employee_obligations",
                    "tax_obligations", "interest_payable", "dividends_payable", "contract_liabilities",
                    "provisions_and_contingencies", "insurance_obligations", "derivatives", "other_liabilities", "government_assistance"}:
                excluded.append({"field": qname, "amount": value, "category": meta["group"],
                                 "reason": "Kept outside the financing-debt definition."})
        grouped = {}
        for row in candidates:
            grouped.setdefault(row["family"], []).append(row)
        # A reported all-current debt balance already includes current finance
        # leases. Its complementary noncurrent amount can be built from the
        # explicitly noncurrent borrowing and finance-lease tags, once each.
        current_financing = [r for r in grouped.get("financing", []) if r["maturity_scope"] == "current"]
        long_noncurrent = [r for r in grouped.get("long", []) if r["maturity_scope"] == "noncurrent"]
        finance_noncurrent = [r for r in grouped.get("finance", []) if r["maturity_scope"] == "noncurrent"]
        if (current_financing and long_noncurrent and finance_noncurrent
                and len({r["amount"] for r in long_noncurrent}) == 1
                and len({r["amount"] for r in finance_noncurrent}) == 1
                and not any(r["maturity_scope"] == "noncurrent" for r in grouped["financing"])):
            a, b = long_noncurrent[0], finance_noncurrent[0]
            grouped["financing"].append({"field": "calculated:NoncurrentFinancingDebt", "category": "combined_debt_and_leases",
                "family": "financing", "maturity_scope": "noncurrent", "amount": a["amount"] + b["amount"],
                "source_fields": [a["field"], b["field"]]})
        balances = {family: family_balance(rows) for family, rows in grouped.items()}
        empty = lambda: {"amount": None, "complete": False, "fields": [], "issues": ["Balance unavailable."], "checks": []}
        finance, operating = balances.get("finance", empty()), balances.get("operating", empty())
        ifrs = balances.get("unseparated_leases", empty())

        issues, selected = [], []
        whole = balances.get("all_borrowings")
        long = balances.get("long")
        short = balances.get("short")
        paper = balances.get("paper")
        # Broad borrowing totals cover instrument subtotals. Otherwise, select
        # one long-term family and one distinct short-term family.
        if whole and whole["complete"]:
            selected = [whole]
            for row in candidates:
                if row["family"] not in {"finance", "operating", "unseparated_leases", "financing", "long_financing", "unseparated_debt_leases"} and row["amount"] > whole["amount"] + .01:
                    issues.append("A borrowing component exceeds the reported borrowing total.")
        else:
            long_alternatives = [(f, balances[f]) for f in ("long", "notes", "credit", "secured_funding", "other_long") if f in balances]
            if long_alternatives:
                # Prefer the broad long-term family, otherwise a complementary
                # current/noncurrent family. The maximum is never proof of total.
                long_alternatives.sort(key=lambda p: (p[0] != "long", not p[1]["complete"], p[0]))
                chosen_family, chosen = long_alternatives[0]
                selected.append(chosen)
                for family, block in long_alternatives[1:]:
                    covered = chosen_family == "long" and family in {"notes", "credit", "other_long"} and valid(chosen["amount"]) and valid(block["amount"]) and block["amount"] <= chosen["amount"] + .01
                    if not covered:
                        issues.append("Borrowing families may overlap; they were not added: " + chosen_family + ", " + family)
            if (short or paper) and long_alternatives and long_alternatives[0][0] != "long":
                issues.append("Short-term balances may already be within the selected note/credit/funding family; they were not added.")
            elif short:
                selected.append(short)
                if paper and valid(paper["amount"]) and valid(short["amount"]) and paper["amount"] > short["amount"] + .01:
                    issues.append("Commercial paper exceeds the short-term borrowing total.")
            elif paper:
                selected.append(paper)
            short_subsets = [balances[f] for f in ("other_short", "bank_short", "nonbank_short") if f in balances]
            if short_subsets:
                if short and valid(short["amount"]):
                    if any(valid(b["amount"]) and b["amount"] > short["amount"] + .01 for b in short_subsets):
                        issues.append("A short-term borrowing component exceeds its reported total.")
                else:
                    issues.append("Short-term borrowing components have no complete non-overlapping subtotal.")
            if whole and not whole["complete"]:
                issues.extend(whole["issues"])
        unresolved = grouped.get("unresolved", [])
        if selected and any(r["family"] == "other_long" for b in selected for r in b["fields"]):
            issues.append("An other-debt subtotal alone does not establish total borrowings.")
        if not whole and selected and all(
                r["family"] in {"short", "paper"} for b in selected for r in b["fields"]):
            issues.append("A short-term component alone does not establish total borrowings.")
        if unresolved or unknown:
            issues.append("Some available debt balances have no unambiguous standard keyword relationship.")
        for block in selected:
            if not block["complete"]:
                issues.extend(block["issues"] or ["A potential borrowing total has no matching complete breakdown."])
        # No aggregate selection can manufacture a zero company balance.
        valid_selected = [b for b in selected if valid(b["amount"])]
        borrowing_complete = bool(valid_selected) and len(valid_selected) == len(selected) and not issues
        borrowing_amount = sum(b["amount"] for b in valid_selected) if valid_selected else None
        if not valid(borrowing_amount):
            borrowing_amount = None
            borrowing_complete = False
        if borrowing_amount == 0 and not borrowing_complete:
            # A reported zero component is not evidence that the company has
            # no debt. Only a complete selected representation may report zero.
            borrowing_amount = None
        if borrowing_amount is None:
            individual = [r for r in candidates if r["category"] == "borrowings" and r["amount"] > 0]
            if individual:
                # A deterministic single identified line, explicitly partial.
                chosen = sorted(individual, key=lambda r: (r["family"] == "unresolved", r["field"]))[0]
                borrowing_amount, valid_selected = chosen["amount"], [{"fields": [chosen]}]
        borrowings = ({"amount": borrowing_amount, "reconciled": borrowing_complete,
            "basis": "available SEC standard balances selected by keyword and amount checks",
            "fields": [r["field"] for b in valid_selected for r in b["fields"]],
            "coverage": "available_standard_data"} if borrowing_amount is not None else None)

        components, total_issues = [], list(issues)
        combined = balances.get("financing")
        long_combined = balances.get("long_financing")
        chosen_combined = combined if combined and combined["complete"] else long_combined if long_combined and long_combined["complete"] else None
        if chosen_combined:
            is_long = chosen_combined is long_combined
            # Already includes finance leases: do not add the separate finance
            # amount again. Check independent representations where complete.
            reference = long["amount"] if is_long and long and long["complete"] else borrowing_amount if not is_long and borrowing_complete else None
            if reference is not None and finance["complete"] and not close(chosen_combined["amount"], reference + finance["amount"]):
                total_issues.append("Combined financing debt does not reconcile to borrowings plus finance leases.")
            components = [{"category": "combined_long_term_financing_debt" if is_long else "combined_financing_debt", "amount": chosen_combined["amount"],
                           "fields": [f for r in chosen_combined["fields"] for f in r.get("source_fields", [r["field"]])]}]
            if is_long:
                extra_short = short or paper
                if extra_short:
                    if extra_short["complete"]:
                        components.append({"category": "short_term_borrowings", "amount": extra_short["amount"],
                                           "fields": [r["field"] for r in extra_short["fields"]]})
                    else:
                        total_issues.append("Short-term borrowing balance is incomplete or conflicting.")
            # No separate borrowing breakdown is required by a valid combined
            # total, but unresolved additional debt still prevents completion.
            optional_breakdown = ("A potential borrowing total has no matching complete breakdown.",
                "Only one current/noncurrent component is available.",
                "A short-term component alone does not establish total borrowings.",
                "Short-term balances may already be within the selected note/credit/funding family; they were not added.")
            total_issues = [i for i in total_issues if i not in optional_breakdown]
            for row in candidates:
                if row["category"] == "borrowings" and (not is_long or row["family"] not in {"short", "paper"}) and row["amount"] > chosen_combined["amount"] + .01:
                    total_issues.append("A borrowing component exceeds the combined financing total.")
        else:
            if not borrowing_complete:
                total_issues.append("Borrowing balances are incomplete or conflicting.")
            else:
                components.append({"category": "borrowings", "amount": borrowing_amount,
                                   "fields": borrowings["fields"]})
            if not finance["complete"]:
                total_issues.append("Finance lease balance unavailable or conflicting; missing is not zero.")
            else:
                components.append({"category": "finance_leases", "amount": finance["amount"],
                                   "fields": [r["field"] for r in finance["fields"]]})
        if "unseparated_debt_leases" in balances or (taxonomy == "ifrs-full" and not finance["complete"] and valid(ifrs["amount"])):
            total_issues.append("Combined lease coverage cannot be separated into finance and operating leases.")
        if taxonomy == "ifrs-full" and finance["complete"] and not chosen_combined:
            total_issues.append("The standard IFRS borrowing fields do not establish separate finance-lease coverage.")
        total_issues = list(dict.fromkeys(total_issues))
        total = sum(c["amount"] for c in components) if components and not total_issues else None
        if not valid(total):
            total = None
        for block in (finance, operating, ifrs):
            block["issue"] = "; ".join(block["issues"]) if not block["complete"] else None
            if not block["complete"]:
                block["identified_amount"] = block["amount"]
                block["amount"] = None
        return {"borrowings": borrowings,
            "total_debt": {"amount": total, "reconciled": total is not None, "definition": DEFINITION,
                           "components": components, "issues": total_issues,
                           "coverage": "available_standard_data", "disclosure": DISCLOSURE},
            "lease_balances": {"finance": finance, "operating": operating, "ifrs_combined": ifrs},
            "diagnostics": {"registry_version": self.version, "calculation_engine": ENGINE_VERSION,
                "status": "verified" if borrowing_complete else "partial" if borrowings else "unavailable",
                "recognised_borrowing_fields": [r for r in candidates if r["category"] == "borrowings"],
                "separate_lease_and_combined_debt_fields": [r for r in candidates if r["category"] != "borrowings"],
                "review_fields": unknown + [{"field": r["field"], "amount": r["amount"], "category": r["category"], "reason": "No complete keyword relationship."} for r in unresolved],
                "excluded_fields": excluded, "overlap_signals": overlap_signals(candidates),
                "selection_checks": [c for b in balances.values() for c in b["checks"]],
                "recipe_issue": None, "recipe_source_url": None, "issuer_specific_recipes_used": False,
                "total_debt_status": "verified" if total is not None else "unavailable",
                "total_debt_issues": total_issues, "coverage": "available_standard_data"}}
