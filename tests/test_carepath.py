"""Comprehensive end-to-end tests covering all 22 real-world CarePath features."""
import concurrent.futures
import json
import os
import unittest
import urllib.error
import urllib.request

BASE = os.getenv("CAREPATH_URL", "http://127.0.0.1:8000")


def req(path, method="GET", body=None, token=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, (json.loads(raw) if "json" in ctype else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"detail": raw}
        return e.code, payload


def login(username, password):
    st, data = req("/auth/login", "POST", {"username": username, "password": password})
    assert st == 200, f"Login failed for {username}: {st} {data}"
    return data["token"], data["user"]


class CarePathRealWorldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_tok, _ = login("admin", "admin123")
        st, _ = req("/demo/seed-sample", "POST", token=cls.admin_tok)
        assert st == 200

    @classmethod
    def tearDownClass(cls):
        req("/demo/seed-sample", "POST", token=cls.admin_tok)

    def test_01_public_summary_and_analytics(self):
        st, _ = req("/")
        self.assertEqual(st, 200)
        st, s = req("/summary")
        self.assertEqual(st, 200)
        self.assertGreater(s["hospitals"], 500)
        self.assertGreaterEqual(s["missed_followups"], 1)
        st, a = req("/analytics")
        self.assertEqual(st, 200)
        self.assertEqual(len(a["wait_models"]), 13)
        self.assertEqual(len(a["alert_models"]), 5)
        st, ops = req("/ops-analytics")
        self.assertEqual(st, 200)
        self.assertIn("avg_acceptance_min", ops)
        self.assertIn("declined_transfers", ops)
        self.assertIn("audit_events", ops)

    def test_02_hospital_scoped_staff_rbac(self):
        s1_tok, s1 = login("staff", "staff123")
        s2_tok, s2 = login("staff2", "staff123")
        self.assertNotEqual(s1["hospital_id"], s2["hospital_id"])
        # Staff 1 can confirm own hospital capacity
        st, _ = req(f"/hospitals/{s1['hospital_id']}/confirm-capacity", "POST", token=s1_tok)
        self.assertEqual(st, 200)
        # Staff 1 blocked from modifying Staff 2's hospital
        st, _ = req(f"/hospitals/{s2['hospital_id']}/confirm-capacity", "POST", token=s1_tok)
        self.assertEqual(st, 403)
        st, _ = req(f"/hospitals/{s2['hospital_id']}/beds", "POST", {"type": "ICU"}, token=s1_tok)
        self.assertEqual(st, 403)

    def test_03_capabilities_and_restrictions_divert_routing(self):
        s1_tok, s1 = login("staff", "staff123")
        hid = s1["hospital_id"]
        st, _ = req(f"/hospitals/{hid}/capabilities", "POST", {"capability": "Stroke", "active": True}, token=s1_tok)
        self.assertEqual(st, 200)
        st, r = req(f"/hospitals/{hid}/restrictions", "POST", {"unit": "ALL", "status": "closed", "reason": "Power maintenance", "hours": 2}, token=s1_tok)
        self.assertEqual(st, 200)
        d_tok, _ = login("dispatch", "dispatch123")
        st, em = req("/emergency", "POST", {"name": "Divert Check", "lat": 12.97, "lon": 77.59, "urgency": 2, "bed_type": "ICU", "speciality": "Cardiology"}, token=d_tok)
        self.assertEqual(st, 200)
        self.assertNotIn(hid, [o["hospital_id"] for o in em["options"]])
        st, _ = req(f"/restrictions/{r['restriction_id']}", "DELETE", token=s1_tok)
        self.assertEqual(st, 200)

    def test_04_accept_reject_reassign_override_gps_handover(self):
        d_tok, _ = login("dispatch", "dispatch123")
        c_tok, _ = login("crew", "crew123")
        st, em = req("/emergency", "POST", {"name": "Full Ops Patient", "age": 55, "sex": "M", "lat": 12.97, "lon": 77.59, "urgency": 2, "bed_type": "ICU", "speciality": "Cardiology"}, token=d_tok)
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(em["options"]), 2)
        h1, h2 = em["options"][0]["hospital_id"], em["options"][1]["hospital_id"]
        self.assertIn("queue_at_arrival", em["options"][0])
        self.assertIn("freshness", em["options"][0])

        # Manual override without reason -> 400
        st, _ = req(f"/emergency/{em['request_id']}/reserve", "POST", {"hospital_id": h2}, token=d_tok)
        self.assertEqual(st, 400)

        # Pick an available ambulance
        st, ambs = req("/ambulances")
        avail = [a for a in ambs if a["status"] == "available"][0]
        # Reserve #1 with timed hold & ambulance
        st, res = req(f"/emergency/{em['request_id']}/reserve", "POST", {"hospital_id": h1, "ambulance_id": avail["ambulance_id"], "hold_minutes": 10}, token=d_tok)
        self.assertEqual(st, 200)
        eid = res["entry_id"]

        # Simulate GPS step & crew status
        st, gps = req(f"/ambulances/{avail['ambulance_id']}/simulate-step", "POST", token=c_tok)
        self.assertEqual(st, 200)
        self.assertIn("eta_minutes", gps)

        # Hospital rejects -> frees bed; dispatcher reassigns to h2
        st, _ = req(f"/queue/{eid}/reject", "POST", {"reason": "Cath lab busy"}, token=self.admin_tok)
        self.assertEqual(st, 200)
        st, _ = req(f"/queue/{eid}/reassign", "POST", {"new_hospital_id": h2, "reason": "Original hospital declined"}, token=d_tok)
        self.assertEqual(st, 200)

        # Hospital accepts, reassesses urgency, confirms handover, starts consult, discharges
        st, _ = req(f"/queue/{eid}/accept", "POST", token=self.admin_tok)
        self.assertEqual(st, 200)
        st, _ = req(f"/queue/{eid}/reassess", "POST", {"urgency": 1, "note": "BP dropping"}, token=self.admin_tok)
        self.assertEqual(st, 200)
        st, _ = req(f"/queue/{eid}/handover", "POST", {"note": "Stable handover"}, token=c_tok)
        self.assertEqual(st, 200)
        st, c = req(f"/queue/{eid}", "PATCH", {"status": "consulting"}, token=self.admin_tok)
        self.assertEqual(st, 200)
        vid = c["visit_id"]
        st, _ = req(f"/visits/{vid}/discharge", "POST", token=self.admin_tok)
        self.assertEqual(st, 200)

        # Follow-up tasks, vitals, alert assignment & escalation, visit timeline, FHIR bundle & dry-run sync
        st, vl = req(f"/visits/{vid}/logs", token=self.admin_tok)
        self.assertEqual(len(vl["tasks"]), 3)
        self.assertGreaterEqual(len(vl["timeline"]), 6)

        n_tok, _ = login("nurse", "nurse123")
        st, lg = req("/recovery-logs", "POST", {"visit_id": vid, "temperature": 103.9, "pulse": 130, "oxygen": 86, "pain": 9, "mobility": "bedbound"}, token=n_tok)
        self.assertEqual(lg["alert"]["level"], "High")
        st, als = req("/alerts", token=n_tok)
        aid = [a for a in als if a["visit_id"] == vid][0]["alert_id"]
        st, _ = req(f"/alerts/{aid}/assign", "POST", {"assigned_to": "nurse2"}, token=n_tok)
        self.assertEqual(st, 200)
        st, esc = req(f"/alerts/{aid}/escalate", "POST", token=n_tok)
        self.assertEqual(esc["escalation_level"], 2)

        # FHIR R4 bundle & dry-run push
        st, bundle = req(f"/fhir/visit/{vid}/bundle", token=self.admin_tok)
        self.assertEqual(bundle["resourceType"], "Bundle")
        self.assertGreaterEqual(len(bundle["entry"]), 5)  # Patient + Encounter + 3 Observations
        st, sync = req(f"/fhir/visit/{vid}/sync", "POST", {"dry_run": True}, token=self.admin_tok)
        self.assertTrue(sync["ok"])

        # Audit log & CSV export
        st, logs = req("/audit-logs", token=self.admin_tok)
        self.assertGreaterEqual(len(logs), 8)
        st, csv_text = req("/export/audit", token=self.admin_tok)
        self.assertEqual(st, 200)
        self.assertIn("transfer_reassigned", csv_text)

    def test_05_last_bed_race_protection(self):
        """Two dispatchers racing for the exact last free bed: exactly one wins (200), one gets 409."""
        d_tok, _ = login("dispatch", "dispatch123")
        st, hs = req("/hospitals")
        hid = hs[0]["hospital_id"]
        # Create a test bed type scenario: mark all Emergency beds maintenance except 1 free
        st, det = req(f"/hospitals/{hid}/details")
        em_beds = [b for b in det["beds"] if b["type"] == "Emergency"]
        for b in em_beds:
            if b["status"] == "free":
                req(f"/beds/{b['bed_id']}", "PATCH", {"status": "maintenance"}, token=self.admin_tok)
        st, nb = req(f"/hospitals/{hid}/beds", "POST", {"type": "Emergency", "status": "free"}, token=self.admin_tok)
        self.assertEqual(st, 200)

        _, em1 = req("/emergency", "POST", {"name": "Race A", "lat": 12.97, "lon": 77.59, "urgency": 1, "bed_type": "Emergency", "speciality": "General"}, token=d_tok)
        _, em2 = req("/emergency", "POST", {"name": "Race B", "lat": 12.97, "lon": 77.59, "urgency": 1, "bed_type": "Emergency", "speciality": "General"}, token=d_tok)

        def try_res(rid):
            return req(f"/emergency/{rid}/reserve", "POST", {"hospital_id": hid, "override_reason": "race test"}, token=d_tok)[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            results = sorted(ex.map(try_res, [em1["request_id"], em2["request_id"]]))
        self.assertEqual(results, [200, 409])


if __name__ == "__main__":
    unittest.main(verbosity=2)

