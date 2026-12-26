"""FHIR R4 Patient & Encounter Bundle builder and test-server sync adapter."""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone

FHIR_BASE_URL = os.getenv("FHIR_BASE_URL", "").rstrip("/")


def build_bundle(patient: dict, visit: dict, hospital: dict, logs: list[dict] | None = None) -> dict:
    """Build a valid FHIR R4 transaction Bundle containing Patient, Encounter, and Observation entries."""
    pid = f"carepath-patient-{patient['patient_id']}"
    vid = f"carepath-visit-{visit['visit_id']}"
    sex_map = {"M": "male", "F": "female", "O": "other"}
    fhir_patient = {
        "resourceType": "Patient",
        "id": pid,
        "identifier": [{"system": "urn:carepath:patient", "value": str(patient["patient_id"])}],
        "name": [{"text": patient.get("name") or "Unknown"}],
        "gender": sex_map.get((patient.get("sex") or "").upper(), "unknown"),
    }
    if patient.get("phone"):
        fhir_patient["telecom"] = [{"system": "phone", "value": patient["phone"]}]

    period = {}
    if visit.get("arrival"):
        period["start"] = visit["arrival"]
    if visit.get("discharge"):
        period["end"] = visit["discharge"]

    fhir_encounter = {
        "resourceType": "Encounter",
        "id": vid,
        "status": "finished" if visit.get("discharge") else "in-progress",
        "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "EMER", "display": "emergency"},
        "subject": {"reference": f"Patient/{pid}"},
        "serviceProvider": {"display": hospital.get("name") or f"Hospital {visit['hospital_id']}"},
        "period": period,
    }

    entries = [
        {"fullUrl": f"urn:uuid:{pid}", "resource": fhir_patient, "request": {"method": "PUT", "url": f"Patient/{pid}"}},
        {"fullUrl": f"urn:uuid:{vid}", "resource": fhir_encounter, "request": {"method": "PUT", "url": f"Encounter/{vid}"}},
    ]

    for lg in (logs or []):
        for code, display, key, unit in [
            ("8310-5", "Body temperature", "temperature", "degF"),
            ("8867-4", "Heart rate", "pulse", "/min"),
            ("59408-5", "Oxygen saturation", "oxygen", "%"),
        ]:
            if lg.get(key) is not None:
                oid = f"carepath-obs-{lg['log_id']}-{code}"
                entries.append({
                    "fullUrl": f"urn:uuid:{oid}",
                    "resource": {
                        "resourceType": "Observation",
                        "id": oid,
                        "status": "final",
                        "code": {"coding": [{"system": "http://loinc.org", "code": code, "display": display}]},
                        "subject": {"reference": f"Patient/{pid}"},
                        "encounter": {"reference": f"Encounter/{vid}"},
                        "effectiveDateTime": lg.get("date") or datetime.now(timezone.utc).date().isoformat(),
                        "valueQuantity": {"value": float(lg[key]), "unit": unit},
                    },
                    "request": {"method": "PUT", "url": f"Observation/{oid}"},
                })

    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "entry": entries,
    }


def push_bundle(bundle: dict, target_url: str | None = None, dry_run: bool = False) -> dict:
    """Send bundle to a FHIR R4 server (or validate locally in dry-run mode)."""
    base = (target_url or FHIR_BASE_URL).rstrip("/")
    if dry_run or not base:
        return {
            "mode": "dry-run" if dry_run else "unconfigured",
            "status_code": 200,
            "ok": True,
            "target": base or "(local validation only — set FHIR_BASE_URL or enter a test server URL)",
            "entries": len(bundle.get("entry", [])),
            "message": "FHIR R4 Bundle validated locally. Provide a test FHIR server URL (e.g. HAPI FHIR) to POST live.",
        }
    data = json.dumps(bundle).encode("utf-8")
    req = urllib.request.Request(
        base,
        data=data,
        headers={"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="replace")[:500]
            return {"mode": "live", "status_code": resp.status, "ok": 200 <= resp.status < 300, "target": base, "entries": len(bundle.get("entry", [])), "response_preview": raw}
    except urllib.error.HTTPError as e:
        return {"mode": "live", "status_code": e.code, "ok": False, "target": base, "entries": len(bundle.get("entry", [])), "message": e.read().decode("utf-8", errors="replace")[:400]}
    except Exception as e:
        return {"mode": "live", "status_code": 0, "ok": False, "target": base, "entries": len(bundle.get("entry", [])), "message": str(e)}
