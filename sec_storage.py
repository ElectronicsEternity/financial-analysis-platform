"""Persistent SEC responses, observed field definitions and company mappings."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import os
import tempfile
import threading
from urllib.parse import urlsplit

_LOCK = threading.RLock()


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    fd, temporary = tempfile.mkstemp(prefix=".writing-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _safe_name(value):
    # Registry components must not escape their storage directory.
    value = str(value)
    if not value or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in value):
        raise ValueError("Invalid storage identifier")
    return value


class SecStore:
    def __init__(self, root=None):
        default = Path(__file__).resolve().parent / "data"
        self.root = Path(root or os.getenv("FINANCIAL_DATA_DIR") or default).resolve() / "sec"

    def resource_directory(self, url):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in ("www.sec.gov", "data.sec.gov") or parsed.query or parsed.fragment or parsed.username or parsed.password:
            raise ValueError("Only public SEC HTTPS URLs without credentials or query parameters can be cached")
        name = parsed.path.rsplit("/", 1)[-1].replace(".", "_")
        name = "".join(c if c.isalnum() or c in "_-" else "_" for c in name)[:80] or "response"
        return self.root / "responses" / (name + "_" + sha256(url.encode()).hexdigest()[:16])

    def save(self, url, data):
        with _LOCK:
            directory = self.resource_directory(url)
            raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
            digest = sha256(raw).hexdigest()
            now = datetime.now(timezone.utc)
            filename = now.strftime("%Y%m%dT%H%M%S%fZ") + "_" + digest[:16] + ".json"
            snapshot = directory / "snapshots" / filename
            _write_json(snapshot, data)
            # Hash the actual saved representation, so integrity can be checked.
            manifest = dict(schema_version=1, source_url=url, retrieved_at=now.isoformat(),
                            retrieved_epoch=now.timestamp(), snapshot=filename,
                            sha256=sha256(snapshot.read_bytes()).hexdigest())
            _write_json(directory / "latest.json", manifest)
            self.observe_tags(url, data, now.isoformat())
            return manifest

    def load(self, url, max_age=None):
        with _LOCK:
            directory = self.resource_directory(url)
            try:
                manifest = json.loads((directory / "latest.json").read_text(encoding="utf-8"))
                if manifest["source_url"] != url:
                    return None
                age = datetime.now(timezone.utc).timestamp() - float(manifest["retrieved_epoch"])
                if age < 0 or (max_age is not None and age >= max_age):
                    return None
                name = manifest["snapshot"]
                if Path(name).name != name or "/" in name or "\\" in name:
                    return None
                raw = (directory / "snapshots" / name).read_bytes()
                if sha256(raw).hexdigest() != manifest["sha256"]:
                    return None
                return dict(manifest, data=json.loads(raw))
            except (OSError, ValueError, KeyError, TypeError):
                return None

    def observe_tags(self, url, data, observed_at=None):
        """Collect definitions without automatically making them usable mappings."""
        if not isinstance(data, dict):
            return
        observed_at = observed_at or datetime.now(timezone.utc).isoformat()
        cik = str(data.get("cik", "unknown")).zfill(10) if data.get("cik") is not None else "unknown"
        definitions = []
        if isinstance(data.get("facts"), dict):
            for namespace, tags in data["facts"].items():
                for tag, metadata in tags.items():
                    definitions.append((namespace, tag, metadata))
        elif data.get("taxonomy") and data.get("tag"):
            definitions.append((data["taxonomy"], data["tag"], data))
        with _LOCK:
            for namespace, tag, metadata in definitions:
                if not isinstance(metadata, dict):
                    continue
                path = self.root / "tag_catalog" / _safe_name(namespace) / (_safe_name(tag) + ".json")
                record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else dict(namespace=namespace, tag=tag, status="observed", first_seen=observed_at, companies=[], sources=[], definitions=[])
                label, description = metadata.get("label", tag), metadata.get("description", "")
                fingerprint = sha256(json.dumps([label, description], ensure_ascii=False).encode()).hexdigest()
                if not any(d["fingerprint"] == fingerprint for d in record["definitions"]):
                    record["definitions"].append(dict(label=label, description=description, fingerprint=fingerprint, first_seen=observed_at))
                record.update(last_seen=observed_at, companies=sorted(set(record["companies"] + [cik])), sources=sorted(set(record["sources"] + [url])))
                _write_json(path, record)

    def record_mapping(self, cik, concept, tag, method, evidence, checks_passed):
        """Persist accepted/rejected decisions with evidence. Does not call AI."""
        if method not in ("standard_rule", "ai_with_checks", "manual_review"):
            raise ValueError("Unknown mapping method")
        if not isinstance(evidence, dict) or not evidence.get("source_url") or not evidence.get("basis"):
            raise ValueError("Mapping evidence requires source_url and basis")
        self.resource_directory(evidence["source_url"])
        if type(checks_passed) is not bool:
            raise ValueError("checks_passed must be boolean")
        if method == "ai_with_checks" and not evidence.get("statement_line"):
            raise ValueError("AI mapping requires supporting statement line")
        path = self.root / "company_mappings" / (_safe_name(str(cik).zfill(10)) + ".json")
        decision = dict(concept=concept, tag=tag, method=method,
                        status="accepted" if checks_passed else "rejected", evidence=evidence)
        with _LOCK:
            record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else dict(schema_version=1, cik=str(cik).zfill(10), decisions=[])
            # Repeated stock analysis does not duplicate the same decision.
            if not any(all(d.get(k) == v for k, v in decision.items()) for d in record["decisions"]):
                record["decisions"].append(dict(decision, recorded_at=datetime.now(timezone.utc).isoformat()))
                _write_json(path, record)


    def record_balance_mapping_review(self, cik, snapshot, source_url):
        """Keep unknown fields/partial reconciliations for review, never approve them."""
        self.resource_directory(source_url)
        diagnostics = snapshot.get("debt_mapping") or {}
        path = self.root / "mapping_reviews" / (_safe_name(str(cik).zfill(10)) + ".json")
        case = {
            "accession": snapshot["accession"], "period_end": snapshot["as_of"],
            "filed": snapshot.get("filed"), "currency": snapshot["currency"],
            "taxonomy": snapshot.get("taxonomy"), "source_url": source_url,
            "status": diagnostics.get("status", "unavailable"),
            "registry_version": diagnostics.get("registry_version"),
            "recognised_borrowing_fields": diagnostics.get("recognised_borrowing_fields", []),
            "separate_lease_and_combined_debt_fields": diagnostics.get("separate_lease_and_combined_debt_fields", []),
            "review_fields": diagnostics.get("review_fields", []),
            "recipe_issue": diagnostics.get("recipe_issue"),
            "total_debt": snapshot.get("total_debt"),
            "total_debt_status": diagnostics.get("total_debt_status"),
        }
        identity = ("accession", "period_end", "currency", "taxonomy", "registry_version")
        with _LOCK:
            record = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
                "schema_version": 1, "cik": str(cik).zfill(10), "cases": []}
            if not isinstance(record, dict) or not isinstance(record.get("cases"), list) or not all(isinstance(item, dict) for item in record["cases"]):
                raise ValueError("Invalid SEC mapping review log")
            existing = next((i for i, item in enumerate(record["cases"])
                             if all(item.get(key) == case.get(key) for key in identity)), None)
            if existing is not None and record["cases"][existing] == case:
                return
            if existing is None:
                record["cases"].append(case)
            else:
                record["cases"][existing] = case
            _write_json(path, record)



def load_standard_tag(concept):
    path = Path(__file__).resolve().parent / "config" / "financial_tag_registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    definition = registry["concepts"][concept]
    if definition["status"] != "active":
        raise ValueError("Concept is not active")
    return definition["tag"]
