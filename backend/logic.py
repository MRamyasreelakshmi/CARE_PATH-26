import json, math, os, urllib.request
from datetime import datetime
from functools import lru_cache
import joblib, pandas as pd
from sklearn.ensemble import IsolationForest
from db import ROOT, USE_SQLITE, iso_now, log_audit, log_event

LEVELS = {1: "Immediate", 2: "Emergency", 3: "Urgent", 4: "Semi-urgent", 5: "Non-urgent"}
AGING_LIMITS_MIN = {1: 5, 2: 15, 3: 45, 4: 90, 5: 120}
AVG_SERVICE_MIN = 20.0
DEFAULT_HOLD_MINUTES = 10

MODEL = ROOT / "ml" / "wait_model.pkl"
wait_model = joblib.load(MODEL) if MODEL.exists() else None


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def traffic_multiplier(hour: int | None = None) -> tuple[float, str]:
    """Time-of-day Bengaluru traffic factor (simulated when no paid traffic API key is set)."""
    hr = datetime.now().hour if hour is None else hour
    if 8 <= hr <= 11 or 17 <= hr <= 21:
        return 1.35, "peak-hour"
    if 12 <= hr <= 16:
        return 1.15, "moderate"
    return 1.0, "light"


@lru_cache(maxsize=256)
def _base_route(lat1, lon1, lat2, lon2):
    tomtom_key = os.getenv("TOMTOM_API_KEY", "").strip()
    if tomtom_key:
        url = (
            f"https://api.tomtom.com/routing/1/calculateRoute/"
            f"{lat1},{lon1}:{lat2},{lon2}/json?traffic=true&key={tomtom_key}"
        )
        try:
            with urllib.request.urlopen(url, timeout=3.0) as r:
                rt = json.load(r)["routes"][0]
                s = rt["summary"]
                coords = [[p["latitude"], p["longitude"]] for p in rt["legs"][0]["points"]]
                return round(s["travelTimeInSeconds"] / 60, 1), round(s["lengthInMeters"] / 1000, 2), coords, "tomtom-live-traffic"
        except Exception:
            pass

    url = (
        f"https://router.project-osrm.org/route/v1/driving/"
        f"{lon1},{lat1};{lon2},{lat2}?overview=full&geometries=geojson"
    )
    try:
        with urllib.request.urlopen(url, timeout=2.5) as r:
            data = json.load(r)["routes"][0]
            coords = [[p[1], p[0]] for p in data["geometry"]["coordinates"]]
            return round(data["duration"] / 60, 1), round(data["distance"] / 1000, 2), coords, "osrm"
    except Exception:
        dist = round(haversine_km(lat1, lon1, lat2, lon2), 2)
        mins = round(dist / 25 * 60, 1)
        return mins, dist, [[lat1, lon1], [lat2, lon2]], "straight-line"


def route_info(lat1, lon1, lat2, lon2):
    base_min, km, coords, src = _base_route(round(lat1, 4), round(lon1, 4), round(lat2, 4), round(lon2, 4))
    if src == "tomtom-live-traffic":
        return base_min, km, coords, src
    mult, band = traffic_multiplier()
    adj_min = round(base_min * mult, 1)
    return adj_min, km, coords, f"{src}+sim-traffic({band})"


def travel_minutes(lat1, lon1, lat2, lon2):
    return route_info(lat1, lon1, lat2, lon2)[0]


def freshness_info(verified_at: str | None) -> tuple[str, int | None]:
    if not verified_at:
        return "stale", None
    try:
        mins = max(0, int((datetime.now() - datetime.fromisoformat(verified_at)).total_seconds() // 60))
    except Exception:
        return "stale", None
    if mins < 15:
        return "fresh", mins
    if mins < 60:
        return "aging", mins
    return "stale", mins


def queue_ahead(con, hid, urgency):
    return con.execute(
        """SELECT COUNT(*) AS n FROM queue_entries WHERE hospital_id=?
        AND status IN ('incoming','waiting') AND transfer_status!='rejected' AND urgency<=?""",
        (hid, urgency),
    ).fetchone()["n"]


def queue_at_arrival(con, hid, urgency, travel_min):
    """Estimate queue ahead when the ambulance actually arrives after travel_min."""
    q_now = queue_ahead(con, hid, urgency)
    b = con.execute("SELECT COUNT(*) AS n FROM specialists WHERE hospital_id=?", (hid,)).fetchone()
    throughput_slots = max(1, min(3, int(b["n"] or 1)))
    est_cleared = int((travel_min * throughput_slots) // AVG_SERVICE_MIN)
    return q_now, max(0, q_now - est_cleared)


def hospital_workload(con, hid):
    b = con.execute(
        """SELECT COUNT(*) AS total,
        SUM(CASE WHEN status IN ('reserved','held','occupied') THEN 1 ELSE 0 END) AS busy
        FROM beds WHERE hospital_id=?""",
        (hid,),
    ).fetchone()
    total = int(b["total"] or 0)
    busy = int(b["busy"] or 0)
    occupancy = round(busy / total, 2) if total > 0 else 0.6
    hour = datetime.now().hour
    spec = con.execute(
        """SELECT COUNT(*) AS n FROM specialists WHERE hospital_id=?
        AND ((duty_start<duty_end AND ?>=duty_start AND ?<duty_end)
          OR (duty_start>duty_end AND (?>=duty_start OR ?<duty_end)))""",
        (hid, hour, hour, hour, hour),
    ).fetchone()["n"]
    providers = max(2, int(spec or 0) + 2)
    nurses = max(4, providers * 2)
    return occupancy, providers, nurses


def predict_wait(urgency, ahead, when, occupancy=0.6, providers=5, nurses=9):
    if urgency == 1 and ahead == 0:
        return 0
    if wait_model is None:
        return ahead * 10 + 5
    row = pd.DataFrame([{
        "Department": "Emergency",
        "TriageCategory": LEVELS[urgency],
        "hour": when.hour,
        "weekday": when.weekday(),
        "ahead": ahead,
        "FacilityOccupancyRate": occupancy,
        "ProvidersOnShift": providers,
        "NursesOnShift": nurses,
    }])
    return max(0, round(float(wait_model.predict(row)[0])))


def expire_holds(con) -> int:
    """Release timed bed holds past hold_expires_at back to free."""
    ts = iso_now()
    expired = con.execute(
        """SELECT q.entry_id, q.patient_id, q.hospital_id, q.bed_id, q.request_id, q.ambulance_id
        FROM queue_entries q
        WHERE q.status IN ('incoming','waiting') AND q.transfer_status='pending_acceptance'
          AND q.hold_expires_at IS NOT NULL AND q.hold_expires_at < ?""",
        (ts,),
    ).fetchall()
    for e in expired:
        con.execute("UPDATE queue_entries SET status='expired', transfer_status='expired' WHERE entry_id=?", (e["entry_id"],))
        if e["bed_id"]:
            con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id=? AND status='held'", (ts, e["bed_id"]))
        if e["request_id"]:
            con.execute("UPDATE emergency_requests SET status='expired' WHERE request_id=?", (e["request_id"],))
        if e["ambulance_id"]:
            con.execute("UPDATE ambulances SET status='available', assigned_entry_id=NULL WHERE ambulance_id=?", (e["ambulance_id"],))
        log_event(con, "hold_expired", "system", "Timed bed hold expired and bed released", patient_id=e["patient_id"], entry_id=e["entry_id"])
        log_audit(con, "system", "system", "bed_hold_expired", "queue_entry", e["entry_id"], e["hospital_id"], f"Released bed #{e['bed_id']}")
    # Also free orphan held beds
    con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE status='held' AND hold_expires_at IS NOT NULL AND hold_expires_at < ?", (ts, ts))
    return len(expired)


def mark_missed_followups(con) -> int:
    ts = iso_now()
    cur = con.execute(
        "UPDATE followup_tasks SET status='missed' WHERE status='pending' AND due_at < ?",
        (ts,),
    )
    return cur.rowcount or 0


def restricted_hospital_ids(con, bed_type: str, speciality: str) -> set[int]:
    ts = iso_now()
    rows = con.execute(
        """SELECT hospital_id, unit FROM service_restrictions
        WHERE active=1 AND (until_at IS NULL OR until_at='' OR until_at > ?)""",
        (ts,),
    ).fetchall()
    blocked = set()
    for r in rows:
        u = (r["unit"] or "").lower()
        if u in ("all", bed_type.lower(), speciality.lower()):
            blocked.add(r["hospital_id"])
    return blocked


def rank(con, lat, lon, urgency, bed_type, speciality, required_capability: str | None = None):
    expire_holds(con)
    hour = datetime.now().hour
    cap_clause = ""
    params = [bed_type, speciality, hour, hour, hour, hour]
    if required_capability:
        cap_clause = "AND EXISTS(SELECT 1 FROM hospital_capabilities hc WHERE hc.hospital_id=h.hospital_id AND hc.capability=? AND hc.active=1)"
        params.append(required_capability)
    if USE_SQLITE:
        rows = con.execute(
            f"""SELECT h.*, COUNT(b.bed_id) free_beds FROM hospitals h
            JOIN beds b ON b.hospital_id=h.hospital_id AND b.type=? AND b.status='free'
            WHERE EXISTS(SELECT 1 FROM specialists s WHERE s.hospital_id=h.hospital_id AND s.speciality=?
              AND ((s.duty_start<s.duty_end AND ?>=s.duty_start AND ?<s.duty_end)
                OR (s.duty_start>s.duty_end AND (?>=s.duty_start OR ?<s.duty_end))))
            {cap_clause}
            GROUP BY h.hospital_id""",
            tuple(params),
        ).fetchall()
        blocked = restricted_hospital_ids(con, bed_type, speciality)
        rows = [r for r in rows if r["hospital_id"] not in blocked]
        rows = sorted(rows, key=lambda r: haversine_km(lat, lon, r["lat"], r["lon"]))[:6]
    else:
        params.extend([lon, lat])
        rows = con.execute(
            f"""SELECT h.*, COUNT(b.bed_id) free_beds FROM hospitals h
            JOIN beds b ON b.hospital_id=h.hospital_id AND b.type=? AND b.status='free'
            WHERE EXISTS(SELECT 1 FROM specialists s WHERE s.hospital_id=h.hospital_id AND s.speciality=?
              AND ((s.duty_start<s.duty_end AND ?>=s.duty_start AND ?<s.duty_end)
                OR (s.duty_start>s.duty_end AND (?>=s.duty_start OR ?<s.duty_end))))
            {cap_clause}
            GROUP BY h.hospital_id
            ORDER BY h.geog <-> ST_SetSRID(ST_MakePoint(?,?),4326)::geography LIMIT 12""",
            tuple(params),
        ).fetchall()
        blocked = restricted_hospital_ids(con, bed_type, speciality)
        rows = [r for r in rows if r["hospital_id"] not in blocked][:6]
    if not rows:
        return []
    now = datetime.now()
    out = []
    for r in rows:
        mins, km, coords, src = route_info(lat, lon, r["lat"], r["lon"])
        q_now, q_eta = queue_at_arrival(con, r["hospital_id"], urgency, mins)
        occ, prov, nurses = hospital_workload(con, r["hospital_id"])
        wait_est = predict_wait(urgency, q_eta, now, occ, prov, nurses)
        fresh_status, fresh_mins = freshness_info(r["capacity_verified_at"])
        caps = [c["capability"] for c in con.execute(
            "SELECT capability FROM hospital_capabilities WHERE hospital_id=? AND active=1 ORDER BY capability",
            (r["hospital_id"],),
        ).fetchall()]
        out.append(dict(
            r,
            travel=mins,
            distance_km=km,
            route_source=src,
            coords=coords,
            queue=q_now,
            queue_at_arrival=q_eta,
            occupancy=round(occ * 100),
            predicted_wait=wait_est,
            freshness=fresh_status,
            freshness_mins=fresh_mins,
            capabilities=caps,
            reasons=[
                f"{r['free_beds']} free {bed_type} bed{'s' if r['free_beds'] != 1 else ''}",
                f"{speciality} on duty",
                f"{round(mins)} min ETA ({km} km, {src})",
                f"Queue now {q_now} → ~{q_eta} at arrival (wait ~{wait_est} min)",
                f"Occupancy {round(occ * 100)}% · Capacity {fresh_status}",
            ],
        ))
    t = min(o["travel"] for o in out)
    b = max(o["free_beds"] for o in out)
    q = min(o["queue_at_arrival"] for o in out)
    for o in out:
        o["score"] = round(
            0.5 * (t + 1) / (o["travel"] + 1)
            + 0.3 * o["free_beds"] / b
            + 0.2 * (q + 1) / (o["queue_at_arrival"] + 1),
            2,
        )
        o["travel"] = round(o["travel"])
        o["estimated_total"] = o["travel"] + o["predicted_wait"]
    return sorted(out, key=lambda o: -o["score"])[:5]


def load_forest():
    f = ROOT / "data" / "patient_readings_with_scenarios_updated_v6.csv"
    if not f.exists():
        return None
    d = pd.read_csv(f).drop_duplicates()
    cols = ["temperature", "heartbeat", "spo2"]
    return IsolationForest(contamination=0.02, random_state=0).fit(d[d.status == 0][cols].values)


forest = load_forest()


def check(temp, pulse, oxygen, pain, previous_temps):
    """Proposed limits only: a doctor must review them."""
    high = [m for bad, m in (
        (oxygen < 90, "low oxygen"),
        (temp > 103, "high temperature"),
        (pulse > 120, "high pulse"),
    ) if bad]
    if high:
        return "High", ", ".join(high)
    medium = []
    if pain >= 8:
        medium.append("severe pain")
    if len(previous_temps) == 2 and previous_temps[0] < previous_temps[1] < temp and temp > 99.5:
        medium.append("temperature rising")
    if forest is not None and forest.predict([[temp, pulse, oxygen]])[0] == -1:
        medium.append("unusual pattern")
    return ("Medium", ", ".join(medium)) if medium else None
