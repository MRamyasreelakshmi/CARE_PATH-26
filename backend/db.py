import os, random, re, sqlite3
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("DATABASE_URL", "")
USE_SQLITE = not URL.startswith(("postgresql://", "postgres://"))
SQLITE_PATH = ROOT / "data" / "carepath.db"

if not USE_SQLITE:
    import psycopg
    from psycopg.rows import dict_row

ALL_CAPABILITIES = ["ICU", "Trauma", "Stroke", "Cardiac Cath Lab", "Ventilator", "CT/MRI", "Pediatrics", "24x7 ER"]

SCHEMA = """
CREATE TABLE patients(patient_id SERIAL PRIMARY KEY, name TEXT, age INT, sex TEXT, phone TEXT);
CREATE TABLE hospitals(hospital_id SERIAL PRIMARY KEY, name TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION,
  capacity_verified_at TEXT, capacity_verified_by TEXT,
  geog geography(Point,4326) GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint(lon,lat),4326)::geography) STORED);
CREATE INDEX hospitals_geog ON hospitals USING GIST(geog);
CREATE TABLE hospital_capabilities(hospital_id INT REFERENCES hospitals, capability TEXT, active INT DEFAULT 1,
  PRIMARY KEY(hospital_id, capability));
CREATE TABLE service_restrictions(restriction_id SERIAL PRIMARY KEY, hospital_id INT REFERENCES hospitals,
  unit TEXT, status TEXT, reason TEXT, until_at TEXT, active INT DEFAULT 1, created_by TEXT, created_at TEXT);
CREATE TABLE beds(bed_id SERIAL PRIMARY KEY, hospital_id INT REFERENCES hospitals, type TEXT, status TEXT,
  hold_expires_at TEXT, updated_at TEXT);
CREATE TABLE specialists(specialist_id SERIAL PRIMARY KEY, hospital_id INT REFERENCES hospitals,
  speciality TEXT, duty_start INT, duty_end INT);
CREATE TABLE emergency_requests(request_id SERIAL PRIMARY KEY, patient_id INT REFERENCES patients,
  lat REAL, lon REAL, urgency INT, bed_type TEXT, speciality TEXT, hospital_id INT, bed_id INT, status TEXT,
  recommended_hospital_id INT, override_reason TEXT, decline_reason TEXT,
  accepted_at TEXT, rejected_at TEXT, hold_expires_at TEXT, created_at TEXT);
CREATE TABLE ambulances(ambulance_id SERIAL PRIMARY KEY, callsign TEXT UNIQUE, crew_name TEXT, status TEXT,
  lat DOUBLE PRECISION, lon DOUBLE PRECISION, updated_at TEXT, assigned_entry_id INT);
CREATE TABLE queue_entries(entry_id SERIAL PRIMARY KEY, patient_id INT, hospital_id INT, bed_id INT,
  request_id INT, ambulance_id INT, urgency INT, arrival TEXT, status TEXT,
  transfer_status TEXT DEFAULT 'pending_acceptance', hold_expires_at TEXT,
  enqueued_at TEXT, accepted_at TEXT, rejected_at TEXT, decline_reason TEXT,
  reassigned_from_hid INT, reassignment_reason TEXT,
  handover_at TEXT, handover_by TEXT, handover_note TEXT,
  urgency_review_note TEXT, reassessed_at TEXT);
CREATE TABLE visits(visit_id SERIAL PRIMARY KEY, patient_id INT, hospital_id INT, entry_id INT, arrival TEXT,
  consultation_start TEXT, discharge TEXT);
CREATE TABLE followup_plans(plan_id SERIAL PRIMARY KEY, visit_id INT, instructions TEXT);
CREATE TABLE followup_tasks(task_id SERIAL PRIMARY KEY, visit_id INT, patient_id INT, day_number INT,
  due_at TEXT, status TEXT DEFAULT 'pending', completed_log_id INT);
CREATE TABLE recovery_logs(log_id SERIAL PRIMARY KEY, visit_id INT, date TEXT, temperature REAL,
  pulse REAL, oxygen REAL, pain INT, mobility TEXT);
CREATE TABLE alerts(alert_id SERIAL PRIMARY KEY, log_id INT, level TEXT, reason TEXT,
  created_at TEXT, nurse_response TEXT, assigned_to TEXT, escalation_level INT DEFAULT 1,
  sla_due_at TEXT, escalated_at TEXT);
CREATE TABLE visit_events(event_id SERIAL PRIMARY KEY, visit_id INT, patient_id INT, entry_id INT,
  event_type TEXT, actor TEXT, detail TEXT, created_at TEXT);
CREATE TABLE audit_logs(audit_id SERIAL PRIMARY KEY, actor TEXT, role TEXT, action TEXT,
  entity_type TEXT, entity_id INT, hospital_id INT, detail TEXT, created_at TEXT);
CREATE TABLE fhir_sync_logs(sync_id SERIAL PRIMARY KEY, visit_id INT, mode TEXT, target TEXT,
  status_code INT, ok INT, detail TEXT, created_at TEXT);
CREATE TABLE users(user_id SERIAL PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  full_name TEXT, role TEXT NOT NULL, patient_id INT REFERENCES patients, hospital_id INT REFERENCES hospitals);
"""

SQLITE_SCHEMA = """
CREATE TABLE patients(patient_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, age INT, sex TEXT, phone TEXT);
CREATE TABLE hospitals(hospital_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, lat REAL, lon REAL,
  capacity_verified_at TEXT, capacity_verified_by TEXT);
CREATE TABLE hospital_capabilities(hospital_id INT REFERENCES hospitals(hospital_id), capability TEXT, active INT DEFAULT 1,
  PRIMARY KEY(hospital_id, capability));
CREATE TABLE service_restrictions(restriction_id INTEGER PRIMARY KEY AUTOINCREMENT, hospital_id INT REFERENCES hospitals(hospital_id),
  unit TEXT, status TEXT, reason TEXT, until_at TEXT, active INT DEFAULT 1, created_by TEXT, created_at TEXT);
CREATE TABLE beds(bed_id INTEGER PRIMARY KEY AUTOINCREMENT, hospital_id INT REFERENCES hospitals(hospital_id), type TEXT, status TEXT,
  hold_expires_at TEXT, updated_at TEXT);
CREATE TABLE specialists(specialist_id INTEGER PRIMARY KEY AUTOINCREMENT, hospital_id INT REFERENCES hospitals(hospital_id),
  speciality TEXT, duty_start INT, duty_end INT);
CREATE TABLE emergency_requests(request_id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INT REFERENCES patients(patient_id),
  lat REAL, lon REAL, urgency INT, bed_type TEXT, speciality TEXT, hospital_id INT, bed_id INT, status TEXT,
  recommended_hospital_id INT, override_reason TEXT, decline_reason TEXT,
  accepted_at TEXT, rejected_at TEXT, hold_expires_at TEXT, created_at TEXT);
CREATE TABLE ambulances(ambulance_id INTEGER PRIMARY KEY AUTOINCREMENT, callsign TEXT UNIQUE, crew_name TEXT, status TEXT,
  lat REAL, lon REAL, updated_at TEXT, assigned_entry_id INT);
CREATE TABLE queue_entries(entry_id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INT, hospital_id INT, bed_id INT,
  request_id INT, ambulance_id INT, urgency INT, arrival TEXT, status TEXT,
  transfer_status TEXT DEFAULT 'pending_acceptance', hold_expires_at TEXT,
  enqueued_at TEXT, accepted_at TEXT, rejected_at TEXT, decline_reason TEXT,
  reassigned_from_hid INT, reassignment_reason TEXT,
  handover_at TEXT, handover_by TEXT, handover_note TEXT,
  urgency_review_note TEXT, reassessed_at TEXT);
CREATE TABLE visits(visit_id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INT, hospital_id INT, entry_id INT, arrival TEXT,
  consultation_start TEXT, discharge TEXT);
CREATE TABLE followup_plans(plan_id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INT, instructions TEXT);
CREATE TABLE followup_tasks(task_id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INT, patient_id INT, day_number INT,
  due_at TEXT, status TEXT DEFAULT 'pending', completed_log_id INT);
CREATE TABLE recovery_logs(log_id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INT, date TEXT, temperature REAL,
  pulse REAL, oxygen REAL, pain INT, mobility TEXT);
CREATE TABLE alerts(alert_id INTEGER PRIMARY KEY AUTOINCREMENT, log_id INT, level TEXT, reason TEXT,
  created_at TEXT, nurse_response TEXT, assigned_to TEXT, escalation_level INT DEFAULT 1,
  sla_due_at TEXT, escalated_at TEXT);
CREATE TABLE visit_events(event_id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INT, patient_id INT, entry_id INT,
  event_type TEXT, actor TEXT, detail TEXT, created_at TEXT);
CREATE TABLE audit_logs(audit_id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT, role TEXT, action TEXT,
  entity_type TEXT, entity_id INT, hospital_id INT, detail TEXT, created_at TEXT);
CREATE TABLE fhir_sync_logs(sync_id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INT, mode TEXT, target TEXT,
  status_code INT, ok INT, detail TEXT, created_at TEXT);
CREATE TABLE users(user_id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  full_name TEXT, role TEXT NOT NULL, patient_id INT REFERENCES patients(patient_id), hospital_id INT REFERENCES hospitals(hospital_id));
"""


class Con:
    """Lets the rest of the code use ? placeholders on both PostgreSQL and SQLite."""
    def __init__(self):
        if USE_SQLITE:
            SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
            self.raw = sqlite3.connect(SQLITE_PATH, timeout=15, check_same_thread=False)
            self.raw.row_factory = sqlite3.Row
            self.raw.execute("PRAGMA foreign_keys = ON")
            self.raw.execute("PRAGMA journal_mode = WAL")
        else:
            self.raw = psycopg.connect(URL, row_factory=dict_row)

    def execute(self, sql, params=()):
        if USE_SQLITE:
            sql = re.sub(r"\s+FOR UPDATE(?:\s+SKIP LOCKED)?", "", sql)
            return self.raw.execute(sql, params)
        return self.raw.execute(sql.replace("?", "%s"), params)

    def begin_immediate(self):
        if USE_SQLITE:
            if self.raw.in_transaction:
                self.raw.commit()
            self.raw.execute("BEGIN IMMEDIATE")

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()


def connect():
    return Con()


def iso_now():
    return datetime.now().isoformat(timespec="seconds")


def log_audit(con, actor, role, action, entity_type, entity_id=None, hospital_id=None, detail=""):
    con.execute(
        """INSERT INTO audit_logs(actor,role,action,entity_type,entity_id,hospital_id,detail,created_at)
        VALUES(?,?,?,?,?,?,?,?)""",
        (actor, role, action, entity_type, entity_id, hospital_id, detail, iso_now()),
    )


def log_event(con, event_type, actor, detail="", visit_id=None, patient_id=None, entry_id=None):
    con.execute(
        """INSERT INTO visit_events(visit_id,patient_id,entry_id,event_type,actor,detail,created_at)
        VALUES(?,?,?,?,?,?,?)""",
        (visit_id, patient_id, entry_id, event_type, actor, detail, iso_now()),
    )


def hospitals():
    f = ROOT / "data" / "hospital_directory.csv"
    if not f.exists():
        return [("Demo North", 13.03, 77.59), ("Demo Central", 12.97, 77.59), ("Demo South", 12.91, 77.60)]
    d = pd.read_csv(f, low_memory=False)
    d = d[d.District.astype(str).str.contains("Bangalore|Bengaluru")]
    c = d.Location_Coordinates.astype(str).str.split(",", expand=True)
    d = d.assign(lat=pd.to_numeric(c[0], errors="coerce"), lon=pd.to_numeric(c[1], errors="coerce"))
    d = d[d.lat.between(12.7, 13.3) & d.lon.between(77.3, 77.9)]
    d = d.drop_duplicates(subset=["Hospital_Name", "lat", "lon"])
    return list(d[["Hospital_Name", "lat", "lon"]].itertuples(index=False, name=None))


def seed_users(con):
    """Create default prototype demo accounts (do not use default passwords in production)."""
    from auth import hash_password
    hs = con.execute("SELECT hospital_id FROM hospitals ORDER BY name LIMIT 3").fetchall()
    h1 = hs[0]["hospital_id"] if len(hs) > 0 else None
    h2 = hs[1]["hospital_id"] if len(hs) > 1 else h1
    defaults = [
        ("admin", "admin123", "System Administrator", "admin", None, None),
        ("dispatch", "dispatch123", "Ambulance Control", "dispatcher", None, None),
        ("staff", "staff123", "Hospital Desk Staff", "staff", None, h1),
        ("staff2", "staff123", "Partner Hospital Staff", "staff", None, h2),
        ("crew", "crew123", "AMB-101 Crew", "crew", None, None),
        ("nurse", "nurse123", "Recovery Nurse Priya", "nurse", None, None),
        ("nurse2", "nurse123", "Charge Nurse Rohan", "nurse", None, None),
        ("patient", "patient123", "Patient Demo", "patient", None, None),
    ]
    for username, pwd, fname, role, pid, hid in defaults:
        if not con.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            con.execute(
                "INSERT INTO users(username,password_hash,full_name,role,patient_id,hospital_id) VALUES(?,?,?,?,?,?)",
                (username, hash_password(pwd), fname, role, pid, hid),
            )


def seed_ambulances(con):
    ts = iso_now()
    fleet = [
        ("AMB-101", "Team Alpha (Ramesh / Kiran)", 12.9716, 77.5946),
        ("AMB-102", "Team Beta (Deepak / Sneha)", 12.9352, 77.6245),
        ("AMB-103", "Team Gamma (Manoj / Anu)", 13.0358, 77.5970),
        ("AMB-104", "Team Delta (Vikram / Pooja)", 12.9698, 77.7499),
        ("AMB-105", "Team Echo (Suresh / Divya)", 12.9141, 77.5200),
        ("AMB-106", "Team Foxtrot (Ajay / Rekha)", 13.0068, 77.5692),
    ]
    for cs, crew, lat, lon in fleet:
        if not con.execute("SELECT 1 FROM ambulances WHERE callsign=?", (cs,)).fetchone():
            con.execute(
                "INSERT INTO ambulances(callsign,crew_name,status,lat,lon,updated_at) VALUES(?,?,'available',?,?,?)",
                (cs, crew, lat, lon, ts),
            )


def seed():
    random.seed(1)
    con = connect()
    ts = iso_now()
    if USE_SQLITE:
        con.execute("PRAGMA foreign_keys = OFF")
    else:
        con.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    for t in (
        "users fhir_sync_logs audit_logs visit_events alerts recovery_logs followup_tasks followup_plans "
        "visits queue_entries ambulances emergency_requests specialists beds service_restrictions "
        "hospital_capabilities hospitals patients"
    ).split():
        con.execute(f"DROP TABLE IF EXISTS {t}" + ("" if USE_SQLITE else " CASCADE"))
    schema = SQLITE_SCHEMA if USE_SQLITE else SCHEMA
    for statement in schema.split(";"):
        if statement.strip():
            con.execute(statement)
    for idx, h in enumerate(hospitals()):
        # Vary initial capacity freshness slightly for realism
        verified_at = (datetime.now() - timedelta(minutes=(idx % 4) * 20)).isoformat(timespec="seconds")
        hid = con.execute(
            "INSERT INTO hospitals(name,lat,lon,capacity_verified_at,capacity_verified_by) VALUES(?,?,?,?,?) RETURNING hospital_id",
            (str(h[0]), float(h[1]), float(h[2]), verified_at, "system-seed"),
        ).fetchone()["hospital_id"]
        for kind in ("ICU", "General", "Emergency"):
            for _ in range(random.randint(0, 5)):
                con.execute(
                    "INSERT INTO beds(hospital_id,type,status,updated_at) VALUES(?,?,'free',?)",
                    (hid, kind, ts),
                )
        for s in random.sample(["Cardiology", "Neurology", "Orthopedics", "General"], 3):
            start, end = random.choice([(0, 24), (0, 24), (8, 20), (20, 8)])
            con.execute(
                "INSERT INTO specialists(hospital_id,speciality,duty_start,duty_end) VALUES(?,?,?,?)",
                (hid, s, start, end),
            )
        # Capability profile (every hospital gets 24x7 ER + subset of specialized capabilities)
        caps = ["24x7 ER"] + random.sample(ALL_CAPABILITIES[:-1], random.randint(2, 5))
        for cap in sorted(set(caps)):
            con.execute("INSERT INTO hospital_capabilities(hospital_id,capability,active) VALUES(?,?,1)", (hid, cap))
    seed_ambulances(con)
    seed_users(con)
    if USE_SQLITE:
        con.execute("PRAGMA foreign_keys = ON")
    con.commit()
    con.close()
    backend = f"SQLite ({SQLITE_PATH})" if USE_SQLITE else "PostgreSQL/PostGIS"
    print(f"Database ready: {backend}")


def seed_sample_data(con):
    """Add a realistic 3-patient demo scenario exercising all 22 real-world CarePath features."""
    now = datetime.now()
    ts = now.isoformat(timespec="seconds")
    hs = con.execute("SELECT hospital_id, name FROM hospitals ORDER BY name LIMIT 3").fetchall()
    if not hs:
        return
    h1, h2, h3 = hs[0], hs[min(1, len(hs) - 1)], hs[min(2, len(hs) - 1)]

    # 1) Incoming urgent patient awaiting hospital acceptance with timed bed hold & assigned AMB-101
    p1 = con.execute(
        "INSERT INTO patients(name,age,sex,phone) VALUES(?,?,?,?) RETURNING patient_id",
        ("Arjun Rao", 58, "M", "98450-11220"),
    ).fetchone()["patient_id"]
    b1 = con.execute("SELECT bed_id, type FROM beds WHERE hospital_id=? AND status='free' ORDER BY CASE type WHEN 'ICU' THEN 0 ELSE 1 END LIMIT 1", (h1["hospital_id"],)).fetchone()
    hold_exp = (now + timedelta(minutes=10)).isoformat(timespec="seconds")
    if b1:
        con.execute("UPDATE beds SET status='held', hold_expires_at=?, updated_at=? WHERE bed_id=?", (hold_exp, ts, b1["bed_id"]))
    req1 = con.execute(
        """INSERT INTO emergency_requests(patient_id,lat,lon,urgency,bed_type,speciality,hospital_id,bed_id,status,
           recommended_hospital_id,hold_expires_at,created_at)
           VALUES(?,?,?,?,?,?,?,?,'pending_acceptance',?,?,?) RETURNING request_id""",
        (p1, 12.978, 77.592, 2, b1["type"] if b1 else "ICU", "Cardiology", h1["hospital_id"],
         b1["bed_id"] if b1 else None, h1["hospital_id"], hold_exp, ts),
    ).fetchone()["request_id"]
    amb = con.execute("SELECT ambulance_id FROM ambulances WHERE callsign='AMB-101'").fetchone()
    e1 = con.execute(
        """INSERT INTO queue_entries(patient_id,hospital_id,bed_id,request_id,ambulance_id,urgency,arrival,status,
           transfer_status,hold_expires_at,enqueued_at)
           VALUES(?,?,?,?,?,?,?,'incoming','pending_acceptance',?,?) RETURNING entry_id""",
        (p1, h1["hospital_id"], b1["bed_id"] if b1 else None, req1, amb["ambulance_id"] if amb else None,
         2, (now + timedelta(minutes=14)).isoformat(timespec="seconds"), hold_exp, ts),
    ).fetchone()["entry_id"]
    if amb:
        con.execute("UPDATE ambulances SET status='dispatched', lat=?, lon=?, updated_at=?, assigned_entry_id=? WHERE ambulance_id=?",
                    (12.978, 77.592, ts, e1, amb["ambulance_id"]))
    log_event(con, "dispatched", "dispatch", f"Dispatched AMB-101 to {h1['name']} (bed hold 10m)", patient_id=p1, entry_id=e1)
    log_audit(con, "dispatch", "dispatcher", "bed_hold_created", "bed", b1["bed_id"] if b1 else None, h1["hospital_id"], f"Timed 10m hold for Arjun Rao")

    # Also ensure staff account belongs to h1 (so hospital-specific RBAC demo works cleanly!)
    con.execute("UPDATE users SET hospital_id=? WHERE username='staff'", (h1["hospital_id"],))
    con.execute("UPDATE users SET hospital_id=? WHERE username='staff2'", (h2["hospital_id"],))

    # 2) Active inpatient currently in consultation at Hospital 2 (with aging wait demo history)
    p2 = con.execute(
        "INSERT INTO patients(name,age,sex,phone) VALUES(?,?,?,?) RETURNING patient_id",
        ("Meera Nair", 44, "F", "98801-33445"),
    ).fetchone()["patient_id"]
    b2 = con.execute("SELECT bed_id FROM beds WHERE hospital_id=? AND status='free' LIMIT 1", (h2["hospital_id"],)).fetchone()
    if b2:
        con.execute("UPDATE beds SET status='occupied', updated_at=? WHERE bed_id=?", (ts, b2["bed_id"]))
    e2 = con.execute(
        """INSERT INTO queue_entries(patient_id,hospital_id,bed_id,urgency,arrival,status,transfer_status,enqueued_at,accepted_at,handover_at,handover_by)
           VALUES(?,?,?,?,?,'consulting','accepted',?,?,?,?) RETURNING entry_id""",
        (p2, h2["hospital_id"], b2["bed_id"] if b2 else None, 3,
         (now - timedelta(minutes=55)).isoformat(timespec="seconds"),
         (now - timedelta(minutes=65)).isoformat(timespec="seconds"),
         (now - timedelta(minutes=63)).isoformat(timespec="seconds"),
         (now - timedelta(minutes=48)).isoformat(timespec="seconds"), "staff2"),
    ).fetchone()["entry_id"]
    v2 = con.execute(
        "INSERT INTO visits(patient_id,hospital_id,entry_id,arrival,consultation_start) VALUES(?,?,?,?,?) RETURNING visit_id",
        (p2, h2["hospital_id"], e2, (now - timedelta(minutes=55)).isoformat(timespec="seconds"),
         (now - timedelta(minutes=25)).isoformat(timespec="seconds")),
    ).fetchone()["visit_id"]
    log_event(con, "accepted", "staff2", f"Accepted transfer at {h2['name']}", visit_id=v2, patient_id=p2, entry_id=e2)
    log_event(con, "handover", "staff2", "Handover confirmed from ambulance crew", visit_id=v2, patient_id=p2, entry_id=e2)
    log_event(con, "consultation_started", "staff2", f"Consultation started (Visit #{v2})", visit_id=v2, patient_id=p2, entry_id=e2)

    # 3) Discharged patient with multi-day recovery logs, scheduled follow-ups (1 missed!), & High alert
    p3 = con.execute(
        "INSERT INTO patients(name,age,sex,phone) VALUES(?,?,?,?) RETURNING patient_id",
        ("Kavitha Iyer", 67, "F", "99002-77889"),
    ).fetchone()["patient_id"]
    e3 = con.execute(
        """INSERT INTO queue_entries(patient_id,hospital_id,bed_id,urgency,arrival,status,transfer_status,enqueued_at,accepted_at,handover_at,handover_by)
           VALUES(?,?,NULL,2,?,'discharged','accepted',?,?,?,?) RETURNING entry_id""",
        (p3, h3["hospital_id"],
         (now - timedelta(days=3)).isoformat(timespec="seconds"),
         (now - timedelta(days=3, minutes=12)).isoformat(timespec="seconds"),
         (now - timedelta(days=3, minutes=10)).isoformat(timespec="seconds"),
         (now - timedelta(days=3) + timedelta(minutes=3)).isoformat(timespec="seconds"), "staff"),
    ).fetchone()["entry_id"]
    v3 = con.execute(
        "INSERT INTO visits(patient_id,hospital_id,entry_id,arrival,consultation_start,discharge) VALUES(?,?,?,?,?,?) RETURNING visit_id",
        (p3, h3["hospital_id"], e3, (now - timedelta(days=3)).isoformat(timespec="seconds"),
         (now - timedelta(days=3) + timedelta(minutes=12)).isoformat(timespec="seconds"),
         (now - timedelta(days=2)).isoformat(timespec="seconds")),
    ).fetchone()["visit_id"]
    con.execute("INSERT INTO followup_plans(visit_id,instructions) VALUES(?,?)",
                (v3, "Log temperature, pulse, SpO2, pain and mobility twice daily. Call ER if SpO2 < 92%."))
    readings = [
        ((now - timedelta(days=2)).date().isoformat(), 98.4, 78, 97, 2, "normal"),
        ((now - timedelta(days=1)).date().isoformat(), 99.6, 92, 94, 5, "limited"),
        (now.date().isoformat(), 103.2, 124, 88, 8, "bedbound"),
    ]
    log_ids = []
    for d_str, temp, pulse, oxy, pain, mob in readings:
        lid = con.execute(
            "INSERT INTO recovery_logs(visit_id,date,temperature,pulse,oxygen,pain,mobility) VALUES(?,?,?,?,?,?,?) RETURNING log_id",
            (v3, d_str, temp, pulse, oxy, pain, mob),
        ).fetchone()["log_id"]
        log_ids.append(lid)
    # Scheduled follow-up tasks (Day 1 completed, Day 2 missed, Day 3 completed)
    con.execute("INSERT INTO followup_tasks(visit_id,patient_id,day_number,due_at,status,completed_log_id) VALUES(?,?,1,?,'completed',?)",
                (v3, p3, (now - timedelta(days=2)).isoformat(timespec="seconds"), log_ids[0]))
    con.execute("INSERT INTO followup_tasks(visit_id,patient_id,day_number,due_at,status) VALUES(?,?,2,?,'missed')",
                (v3, p3, (now - timedelta(hours=18)).isoformat(timespec="seconds")))
    con.execute("INSERT INTO followup_tasks(visit_id,patient_id,day_number,due_at,status,completed_log_id) VALUES(?,?,3,?,'completed',?)",
                (v3, p3, (now + timedelta(hours=6)).isoformat(timespec="seconds"), log_ids[2]))

    sla = (now + timedelta(minutes=15)).isoformat(timespec="seconds")
    con.execute(
        "INSERT INTO alerts(log_id,level,reason,created_at,assigned_to,escalation_level,sla_due_at) VALUES(?,?,?,?,'nurse',1,?)",
        (log_ids[-1], "High", "low oxygen, high temperature, high pulse", ts, sla),
    )
    log_event(con, "discharged", "staff", "Discharged with 3-day follow-up plan", visit_id=v3, patient_id=p3, entry_id=e3)
    log_event(con, "alert_high", "system", "High alert: low oxygen, high temperature, high pulse", visit_id=v3, patient_id=p3, entry_id=e3)
    con.execute("UPDATE users SET patient_id=?, full_name=? WHERE username='patient'", (p3, "Kavitha Iyer"))


if __name__ == "__main__":
    seed()
