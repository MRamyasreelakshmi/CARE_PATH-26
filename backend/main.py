import asyncio
import csv
import io
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Literal
import pandas as pd
from fastapi import FastAPI, HTTPException, Depends, Request, Response as FastAPIResponse, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
import auth
import fhir
import logic
from db import ALL_CAPABILITIES, ROOT, USE_SQLITE, connect, iso_now, log_audit, log_event, seed, seed_sample_data

sys.path.insert(0, str(ROOT / "simulator"))
import simulate as sim_mod

clients: set[WebSocket] = set()
realtime_state = {
    "auto_gps": True,
    "interval_seconds": 10,
    "ticks": 0,
    "last_tick_at": None,
    "last_expired_holds": 0,
    "last_missed_followups": 0,
    "last_moved_ambulances": 0,
}


async def _broadcast_refresh():
    for ws in list(clients):
        try:
            await ws.send_text("refresh")
        except Exception:
            clients.discard(ws)


def _run_realtime_tick() -> dict:
    """Runs one synchronous background maintenance + simulated GPS tick."""
    moved = 0
    expired = 0
    missed = 0
    con = connect()
    try:
        expired = logic.expire_holds(con)
        missed = logic.mark_missed_followups(con)
        if realtime_state["auto_gps"]:
            active = con.execute(
                """SELECT a.ambulance_id, a.callsign, a.lat, a.lon, a.assigned_entry_id,
                   q.patient_id, q.status AS queue_status, h.lat AS dest_lat, h.lon AS dest_lon, h.name AS dest_name
                   FROM ambulances a
                   JOIN queue_entries q ON q.entry_id=a.assigned_entry_id
                   JOIN hospitals h ON h.hospital_id=q.hospital_id
                   WHERE a.status IN ('dispatched','en_route') AND q.status='incoming'"""
            ).fetchall()
            ts = iso_now()
            for a in active:
                if a["lat"] is None or a["lon"] is None:
                    continue
                dist_left = logic.haversine_km(a["lat"], a["lon"], a["dest_lat"], a["dest_lon"])
                if dist_left <= 0.2:
                    con.execute("UPDATE ambulances SET lat=?, lon=?, status='arrived', updated_at=? WHERE ambulance_id=?",
                                (a["dest_lat"], a["dest_lon"], ts, a["ambulance_id"]))
                    con.execute("UPDATE queue_entries SET status='waiting', arrival=? WHERE entry_id=?",
                                (ts, a["assigned_entry_id"]))
                    log_event(con, "ambulance_arrived", "realtime-engine", f"{a['callsign']} auto-arrived at {a['dest_name']}",
                              patient_id=a["patient_id"], entry_id=a["assigned_entry_id"])
                    moved += 1
                    continue
                _, _, coords, _ = logic.route_info(a["lat"], a["lon"], a["dest_lat"], a["dest_lon"])
                if len(coords) >= 2:
                    idx = max(1, min(len(coords) - 1, int(len(coords) * 0.12)))
                    nlat, nlon = coords[idx]
                else:
                    nlat = a["lat"] + (a["dest_lat"] - a["lat"]) * 0.15
                    nlon = a["lon"] + (a["dest_lon"] - a["lon"]) * 0.15
                mins = logic.travel_minutes(nlat, nlon, a["dest_lat"], a["dest_lon"])
                con.execute("UPDATE ambulances SET lat=?, lon=?, status='en_route', updated_at=? WHERE ambulance_id=?",
                            (nlat, nlon, ts, a["ambulance_id"]))
                con.execute("UPDATE queue_entries SET arrival=? WHERE entry_id=?",
                            ((datetime.now() + timedelta(minutes=mins)).isoformat(timespec="seconds"), a["assigned_entry_id"]))
                moved += 1
        con.commit()
    except Exception:
        con.rollback()
    finally:
        con.close()
    return {"expired": expired, "missed": missed, "moved": moved}


async def _realtime_loop():
    while True:
        await asyncio.sleep(realtime_state["interval_seconds"])
        try:
            res = await asyncio.to_thread(_run_realtime_tick)
            realtime_state["ticks"] += 1
            realtime_state["last_tick_at"] = iso_now()
            realtime_state["last_expired_holds"] = res["expired"]
            realtime_state["last_missed_followups"] = res["missed"]
            realtime_state["last_moved_ambulances"] = res["moved"]
            if res["expired"] or res["missed"] or res["moved"]:
                await _broadcast_refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_realtime_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="CarePath", lifespan=lifespan)


@app.websocket("/ws")
async def live(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)


@app.middleware("http")
async def notify(request, call_next):
    response = await call_next(request)
    if request.method in ("POST", "PATCH", "DELETE") and response.status_code < 400 and not request.url.path.startswith("/auth"):
        await _broadcast_refresh()
    return response


def db():
    con = connect()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def now():
    return datetime.now()


def _extract_token(request: Request) -> str | None:
    hdr = request.headers.get("Authorization", "")
    if hdr.startswith("Bearer "):
        return hdr[7:].strip()
    return request.cookies.get(auth.SESSION_COOKIE)


def current_user(request: Request, con=Depends(db, scope="function")) -> dict:
    payload = auth.parse_token(_extract_token(request))
    if not payload:
        raise HTTPException(401, "Please sign in first.")
    u = con.execute(
        "SELECT user_id, username, full_name, role, patient_id, hospital_id FROM users WHERE user_id=?",
        (payload["uid"],),
    ).fetchone()
    if not u:
        raise HTTPException(401, "Session expired. Please sign in again.")
    return dict(u)


def optional_user(request: Request, con=Depends(db, scope="function")) -> dict | None:
    payload = auth.parse_token(_extract_token(request))
    if not payload:
        return None
    u = con.execute(
        "SELECT user_id, username, full_name, role, patient_id, hospital_id FROM users WHERE user_id=?",
        (payload["uid"],),
    ).fetchone()
    return dict(u) if u else None


def require_roles(user: dict, *roles: str):
    if user["role"] not in roles:
        raise HTTPException(403, f"Role '{user['role']}' cannot perform this action. Allowed: {', '.join(roles)}.")


def require_hospital_access(user: dict, hid: int):
    """Hospital-specific staff can only manage their assigned hospital; admin can manage all."""
    if user["role"] == "staff" and user.get("hospital_id") is not None and int(user["hospital_id"]) != int(hid):
        raise HTTPException(403, f"Staff account '{user['username']}' is assigned to hospital #{user['hospital_id']} and cannot modify hospital #{hid}.")


# --- Request Models ---

class LoginBody(BaseModel):
    username: str
    password: str


class RegisterBody(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=4, max_length=100)
    full_name: str = Field(min_length=1, max_length=100)
    age: int | None = Field(default=None, ge=0, le=120)
    sex: str | None = None
    phone: str | None = None


class Emergency(BaseModel):
    name: str = ""
    age: int | None = Field(default=None, ge=0, le=120)
    sex: str | None = None
    phone: str | None = None
    patient_id: int | None = None
    lat: float
    lon: float
    urgency: int = Field(ge=1, le=5)
    bed_type: str
    speciality: str
    required_capability: str | None = None


class Reserve(BaseModel):
    hospital_id: int
    ambulance_id: int | None = None
    hold_minutes: int = Field(default=10, ge=1, le=60)
    override_reason: str = ""


class RejectBody(BaseModel):
    reason: str = Field(min_length=2, max_length=300)


class ReassignBody(BaseModel):
    new_hospital_id: int
    reason: str = Field(min_length=2, max_length=300)
    hold_minutes: int = Field(default=10, ge=1, le=60)


class HandoverBody(BaseModel):
    note: str = ""


class ReassessBody(BaseModel):
    urgency: int = Field(ge=1, le=5)
    note: str = Field(min_length=2, max_length=300)


class Status(BaseModel):
    status: Literal["waiting", "consulting", "discharged"]


class BedUpdate(BaseModel):
    status: Literal["free", "held", "reserved", "occupied", "maintenance"]


class BedCreate(BaseModel):
    type: Literal["ICU", "General", "Emergency"]
    status: Literal["free", "maintenance"] = "free"


class CapabilityBody(BaseModel):
    capability: str
    active: bool = True


class RestrictionCreate(BaseModel):
    unit: str = Field(min_length=1, max_length=60)
    status: Literal["restricted", "full", "closed"] = "closed"
    reason: str = Field(min_length=2, max_length=300)
    hours: int | None = Field(default=4, ge=1, le=168)


class SpecialistCreate(BaseModel):
    speciality: Literal["Cardiology", "Neurology", "Orthopedics", "General"]
    duty_start: int = Field(ge=0, le=23)
    duty_end: int = Field(ge=1, le=24)


class SpecialistUpdate(BaseModel):
    duty_start: int = Field(ge=0, le=23)
    duty_end: int = Field(ge=1, le=24)


class GpsBody(BaseModel):
    lat: float
    lon: float


class AmbulanceStatusBody(BaseModel):
    status: Literal["available", "dispatched", "at_pickup", "en_route", "arrived", "maintenance"]


class Log(BaseModel):
    visit_id: int
    temperature: float = Field(ge=90, le=110)
    pulse: float = Field(ge=20, le=250)
    oxygen: float = Field(ge=50, le=100)
    pain: int = Field(ge=0, le=10)
    mobility: str = "normal"


class ResponseBody(BaseModel):
    nurse_response: str


class AssignAlertBody(BaseModel):
    assigned_to: str = Field(min_length=1, max_length=80)


class FhirSyncBody(BaseModel):
    target_url: str | None = None
    dry_run: bool = True


# --- Static & Auth ---

@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.post("/auth/login")
def login(body: LoginBody, response: FastAPIResponse, con=Depends(db, scope="function")):
    u = con.execute("SELECT * FROM users WHERE username=?", (body.username.strip().lower(),)).fetchone()
    if not u or not auth.verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "Invalid username or password.")
    token = auth.create_token(u["user_id"], u["username"], u["role"])
    response.set_cookie(key=auth.SESSION_COOKIE, value=token, httponly=True, samesite="lax", max_age=auth.SESSION_TTL)
    return {
        "token": token,
        "user": {
            "user_id": u["user_id"], "username": u["username"], "full_name": u["full_name"],
            "role": u["role"], "patient_id": u["patient_id"], "hospital_id": u["hospital_id"],
        },
    }


@app.post("/auth/register")
def register(body: RegisterBody, response: FastAPIResponse, con=Depends(db, scope="function")):
    uname = body.username.strip().lower()
    if con.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
        raise HTTPException(409, "Username already exists.")
    pid = con.execute(
        "INSERT INTO patients(name,age,sex,phone) VALUES(?,?,?,?) RETURNING patient_id",
        (body.full_name.strip(), body.age, body.sex, body.phone),
    ).fetchone()["patient_id"]
    uid = con.execute(
        "INSERT INTO users(username,password_hash,full_name,role,patient_id) VALUES(?,?,?,'patient',?) RETURNING user_id",
        (uname, auth.hash_password(body.password), body.full_name.strip(), pid),
    ).fetchone()["user_id"]
    token = auth.create_token(uid, uname, "patient")
    response.set_cookie(key=auth.SESSION_COOKIE, value=token, httponly=True, samesite="lax", max_age=auth.SESSION_TTL)
    return {
        "token": token,
        "user": {"user_id": uid, "username": uname, "full_name": body.full_name.strip(), "role": "patient", "patient_id": pid, "hospital_id": None},
    }


@app.post("/auth/logout")
def logout(response: FastAPIResponse):
    response.delete_cookie(auth.SESSION_COOKIE)
    return {"message": "Signed out."}


@app.get("/auth/me")
def me(user=Depends(optional_user, scope="function")):
    return {"user": user}


@app.get("/nurses")
def list_nurses(con=Depends(db, scope="function")):
    return [dict(r) for r in con.execute("SELECT username, full_name FROM users WHERE role IN ('nurse','admin') ORDER BY username")]


# --- Summary & Hospitals ---

@app.get("/summary")
def summary(con=Depends(db, scope="function")):
    logic.expire_holds(con)
    logic.mark_missed_followups(con)
    beds = con.execute("""SELECT COUNT(*) AS total,
        SUM(CASE WHEN status='free' THEN 1 ELSE 0 END) AS free,
        SUM(CASE WHEN status IN ('reserved','held') THEN 1 ELSE 0 END) AS reserved,
        SUM(CASE WHEN status='occupied' THEN 1 ELSE 0 END) AS occupied
        FROM beds""").fetchone()
    return {
        "db_mode": "SQLite" if USE_SQLITE else "PostgreSQL/PostGIS",
        "hospitals": con.execute("SELECT COUNT(*) AS n FROM hospitals").fetchone()["n"],
        "patients": con.execute("SELECT COUNT(*) AS n FROM patients").fetchone()["n"],
        "total_beds": int(beds["total"] or 0),
        "free_beds": int(beds["free"] or 0),
        "reserved_beds": int(beds["reserved"] or 0),
        "occupied_beds": int(beds["occupied"] or 0),
        "active_queue": con.execute("SELECT COUNT(*) AS n FROM queue_entries WHERE status IN ('incoming','waiting')").fetchone()["n"],
        "pending_transfers": con.execute("SELECT COUNT(*) AS n FROM queue_entries WHERE transfer_status='pending_acceptance' AND status IN ('incoming','waiting')").fetchone()["n"],
        "open_visits": con.execute("SELECT COUNT(*) AS n FROM visits WHERE discharge IS NULL").fetchone()["n"],
        "open_alerts": con.execute("SELECT COUNT(*) AS n FROM alerts WHERE nurse_response IS NULL").fetchone()["n"],
        "high_alerts": con.execute("SELECT COUNT(*) AS n FROM alerts WHERE nurse_response IS NULL AND level='High'").fetchone()["n"],
        "missed_followups": con.execute("SELECT COUNT(*) AS n FROM followup_tasks WHERE status='missed'").fetchone()["n"],
        "followups": con.execute("SELECT COUNT(*) AS n FROM followup_plans").fetchone()["n"],
        "wait_model_loaded": logic.wait_model is not None,
        "anomaly_model_loaded": logic.forest is not None,
        "capabilities_catalog": ALL_CAPABILITIES,
    }


@app.get("/hospitals")
def list_hospitals(con=Depends(db, scope="function")):
    logic.expire_holds(con)
    hour = now().hour
    ts = iso_now()
    hs = [dict(r) for r in con.execute("SELECT hospital_id,name,lat,lon,capacity_verified_at,capacity_verified_by FROM hospitals ORDER BY name")]
    beds = con.execute("""SELECT hospital_id, type,
        COUNT(*) AS total, SUM(CASE WHEN status='free' THEN 1 ELSE 0 END) AS free,
        SUM(CASE WHEN status IN ('reserved','held') THEN 1 ELSE 0 END) AS reserved,
        SUM(CASE WHEN status='occupied' THEN 1 ELSE 0 END) AS occupied
        FROM beds GROUP BY hospital_id, type""").fetchall()
    specs = con.execute("SELECT specialist_id, hospital_id, speciality, duty_start, duty_end FROM specialists").fetchall()
    queues = con.execute("SELECT hospital_id, COUNT(*) AS n FROM queue_entries WHERE status IN ('incoming','waiting') GROUP BY hospital_id").fetchall()
    caps = con.execute("SELECT hospital_id, capability FROM hospital_capabilities WHERE active=1").fetchall()
    restr = con.execute("SELECT hospital_id, unit, status, reason FROM service_restrictions WHERE active=1 AND (until_at IS NULL OR until_at='' OR until_at>?)", (ts,)).fetchall()

    q_map = {r["hospital_id"]: r["n"] for r in queues}
    b_map, s_map, c_map, r_map = {}, {}, {}, {}
    for r in beds:
        b_map.setdefault(r["hospital_id"], {})[r["type"]] = {
            "total": int(r["total"]), "free": int(r["free"] or 0),
            "reserved": int(r["reserved"] or 0), "occupied": int(r["occupied"] or 0),
        }
    for r in specs:
        ds, de = r["duty_start"], r["duty_end"]
        on_duty = (ds < de and ds <= hour < de) or (ds > de and (hour >= ds or hour < de))
        s_map.setdefault(r["hospital_id"], []).append({
            "specialist_id": r["specialist_id"], "speciality": r["speciality"],
            "duty_start": ds, "duty_end": de, "on_duty": on_duty,
        })
    for r in caps:
        c_map.setdefault(r["hospital_id"], []).append(r["capability"])
    for r in restr:
        r_map.setdefault(r["hospital_id"], []).append(dict(r))

    for h in hs:
        hid = h["hospital_id"]
        bt = b_map.get(hid, {})
        h["beds_by_type"] = bt
        h["total_beds"] = sum(v["total"] for v in bt.values())
        h["free_beds"] = sum(v["free"] for v in bt.values())
        h["busy_beds"] = sum(v["reserved"] + v["occupied"] for v in bt.values())
        h["occupancy"] = round(h["busy_beds"] / h["total_beds"] * 100) if h["total_beds"] else 0
        h["queue_count"] = q_map.get(hid, 0)
        h["specialists"] = s_map.get(hid, [])
        h["capabilities"] = sorted(c_map.get(hid, []))
        h["restrictions"] = r_map.get(hid, [])
        h["freshness"], h["freshness_mins"] = logic.freshness_info(h["capacity_verified_at"])
    return hs


@app.get("/hospitals/{hid}/details")
def hospital_details(hid: int, con=Depends(db, scope="function")):
    logic.expire_holds(con)
    h = con.execute("SELECT hospital_id,name,lat,lon,capacity_verified_at,capacity_verified_by FROM hospitals WHERE hospital_id=?", (hid,)).fetchone()
    if not h:
        raise HTTPException(404, "Hospital not found")
    hd = dict(h)
    hd["freshness"], hd["freshness_mins"] = logic.freshness_info(hd["capacity_verified_at"])
    hour = now().hour
    beds = [dict(r) for r in con.execute("SELECT * FROM beds WHERE hospital_id=? ORDER BY type, bed_id", (hid,))]
    specs = []
    for r in con.execute("SELECT * FROM specialists WHERE hospital_id=? ORDER BY speciality, specialist_id", (hid,)):
        d = dict(r)
        ds, de = d["duty_start"], d["duty_end"]
        d["on_duty"] = (ds < de and ds <= hour < de) or (ds > de and (hour >= ds or hour < de))
        specs.append(d)
    caps = [dict(r) for r in con.execute("SELECT capability, active FROM hospital_capabilities WHERE hospital_id=? ORDER BY capability", (hid,))]
    restr = [dict(r) for r in con.execute("SELECT * FROM service_restrictions WHERE hospital_id=? AND active=1 ORDER BY restriction_id DESC", (hid,))]
    return {"hospital": hd, "beds": beds, "specialists": specs, "capabilities": caps, "restrictions": restr}


@app.post("/hospitals/{hid}/confirm-capacity")
def confirm_capacity(hid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    require_hospital_access(user, hid)
    ts = iso_now()
    con.execute("UPDATE hospitals SET capacity_verified_at=?, capacity_verified_by=? WHERE hospital_id=?", (ts, user["username"], hid))
    log_audit(con, user["username"], user["role"], "capacity_confirmed", "hospital", hid, hid, "Confirmed live bed & specialist availability")
    return {"message": "Capacity freshness updated to just now.", "verified_at": ts}


@app.post("/hospitals/{hid}/capabilities")
def set_capability(hid: int, body: CapabilityBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    require_hospital_access(user, hid)
    existing = con.execute("SELECT 1 FROM hospital_capabilities WHERE hospital_id=? AND capability=?", (hid, body.capability)).fetchone()
    if existing:
        con.execute("UPDATE hospital_capabilities SET active=? WHERE hospital_id=? AND capability=?", (1 if body.active else 0, hid, body.capability))
    else:
        con.execute("INSERT INTO hospital_capabilities(hospital_id,capability,active) VALUES(?,?,?)", (hid, body.capability, 1 if body.active else 0))
    log_audit(con, user["username"], user["role"], "capability_updated", "hospital", hid, hid, f"{body.capability}={'on' if body.active else 'off'}")
    return {"message": f"Updated {body.capability} to {'available' if body.active else 'unavailable'}."}


@app.post("/hospitals/{hid}/restrictions")
def add_restriction(hid: int, body: RestrictionCreate, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    require_hospital_access(user, hid)
    ts = iso_now()
    until_at = (now() + timedelta(hours=body.hours)).isoformat(timespec="seconds") if body.hours else None
    rid = con.execute(
        """INSERT INTO service_restrictions(hospital_id,unit,status,reason,until_at,active,created_by,created_at)
        VALUES(?,?,?,?,?,1,?,?) RETURNING restriction_id""",
        (hid, body.unit, body.status, body.reason, until_at, user["username"], ts),
    ).fetchone()["restriction_id"]
    log_audit(con, user["username"], user["role"], "restriction_added", "restriction", rid, hid, f"{body.unit} marked {body.status}: {body.reason}")
    return {"restriction_id": rid, "message": f"{body.unit} marked {body.status} until {until_at or 'further notice'}."}


@app.delete("/restrictions/{rid}")
def lift_restriction(rid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    r = con.execute("SELECT * FROM service_restrictions WHERE restriction_id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "Restriction not found")
    require_hospital_access(user, r["hospital_id"])
    con.execute("UPDATE service_restrictions SET active=0 WHERE restriction_id=?", (rid,))
    log_audit(con, user["username"], user["role"], "restriction_lifted", "restriction", rid, r["hospital_id"], f"Lifted restriction on {r['unit']}")
    return {"message": f"Lifted restriction on {r['unit']}."}


@app.post("/hospitals/{hid}/beds")
def add_bed(hid: int, body: BedCreate, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    require_hospital_access(user, hid)
    bid = con.execute("INSERT INTO beds(hospital_id,type,status,updated_at) VALUES(?,?,?,?) RETURNING bed_id", (hid, body.type, body.status, iso_now())).fetchone()["bed_id"]
    log_audit(con, user["username"], user["role"], "bed_added", "bed", bid, hid, f"Added {body.type} ({body.status})")
    return {"bed_id": bid, "message": f"Added {body.type} bed #{bid} ({body.status})."}


@app.patch("/beds/{bid}")
def update_bed(bid: int, body: BedUpdate, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    b = con.execute("SELECT * FROM beds WHERE bed_id=?", (bid,)).fetchone()
    if not b:
        raise HTTPException(404, "Bed not found")
    require_hospital_access(user, b["hospital_id"])
    con.execute("UPDATE beds SET status=?, hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (body.status, iso_now(), bid))
    log_audit(con, user["username"], user["role"], "bed_status_changed", "bed", bid, b["hospital_id"], f"{b['status']} → {body.status}")
    return {"message": f"Bed #{bid} set to {body.status}"}


@app.delete("/beds/{bid}")
def delete_bed(bid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    b = con.execute("SELECT * FROM beds WHERE bed_id=?", (bid,)).fetchone()
    if not b:
        raise HTTPException(404, "Bed not found")
    require_hospital_access(user, b["hospital_id"])
    if b["status"] in ("occupied", "reserved", "held"):
        raise HTTPException(409, "Cannot remove a held, reserved, or occupied bed.")
    con.execute("DELETE FROM beds WHERE bed_id=?", (bid,))
    log_audit(con, user["username"], user["role"], "bed_deleted", "bed", bid, b["hospital_id"], f"Removed {b['type']} bed")
    return {"message": f"Removed bed #{bid}."}


@app.post("/hospitals/{hid}/specialists")
def add_specialist(hid: int, body: SpecialistCreate, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    require_hospital_access(user, hid)
    sid = con.execute("INSERT INTO specialists(hospital_id,speciality,duty_start,duty_end) VALUES(?,?,?,?) RETURNING specialist_id",
                      (hid, body.speciality, body.duty_start, body.duty_end)).fetchone()["specialist_id"]
    log_audit(con, user["username"], user["role"], "specialist_added", "specialist", sid, hid, f"{body.speciality} {body.duty_start}:00–{body.duty_end}:00")
    return {"specialist_id": sid, "message": f"Added {body.speciality} shift ({body.duty_start}:00–{body.duty_end}:00)."}


@app.patch("/specialists/{sid}")
def update_specialist(sid: int, body: SpecialistUpdate, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    s = con.execute("SELECT * FROM specialists WHERE specialist_id=?", (sid,)).fetchone()
    if not s:
        raise HTTPException(404, "Specialist not found")
    require_hospital_access(user, s["hospital_id"])
    con.execute("UPDATE specialists SET duty_start=?, duty_end=? WHERE specialist_id=?", (body.duty_start, body.duty_end, sid))
    log_audit(con, user["username"], user["role"], "specialist_shift_updated", "specialist", sid, s["hospital_id"], f"{s['speciality']} {body.duty_start}:00–{body.duty_end}:00")
    return {"message": f"Updated shift to {body.duty_start}:00–{body.duty_end}:00."}


@app.get("/realtime/status")
def get_realtime_status():
    return {**realtime_state, "connected_clients": len(clients)}


@app.post("/realtime/toggle")
def toggle_realtime(user=Depends(current_user, scope="function")):
    require_roles(user, "admin", "dispatcher", "crew")
    realtime_state["auto_gps"] = not realtime_state["auto_gps"]
    return {
        "auto_gps": realtime_state["auto_gps"],
        "message": f"Auto-simulated GPS movement {'enabled' if realtime_state['auto_gps'] else 'paused'}.",
    }


@app.post("/holds/expire")
def trigger_expire_holds(con=Depends(db, scope="function")):
    count = logic.expire_holds(con)
    return {"expired_count": count, "message": f"Released {count} expired bed hold(s)."}


@app.get("/route")
def get_route(lat1: float, lon1: float, lat2: float, lon2: float):
    mins, km, coords, src = logic.route_info(lat1, lon1, lat2, lon2)
    return {"minutes": mins, "distance_km": km, "coords": coords, "source": src}


# --- Ambulances & Mobile Crew ---

@app.get("/ambulances")
def list_ambulances(con=Depends(db, scope="function")):
    rows = con.execute("""SELECT a.*, q.hospital_id, q.patient_id, q.urgency, q.arrival, q.transfer_status,
        q.status AS queue_status, q.handover_at, p.name AS patient_name, h.name AS hospital_name,
        h.lat AS dest_lat, h.lon AS dest_lon, er.lat AS pickup_lat, er.lon AS pickup_lon, er.bed_type
        FROM ambulances a
        LEFT JOIN queue_entries q ON q.entry_id=a.assigned_entry_id
        LEFT JOIN patients p ON p.patient_id=q.patient_id
        LEFT JOIN hospitals h ON h.hospital_id=q.hospital_id
        LEFT JOIN emergency_requests er ON er.request_id=q.request_id
        ORDER BY a.callsign""").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if d["updated_at"]:
            try:
                d["seconds_since_gps"] = max(0, int((datetime.now() - datetime.fromisoformat(d["updated_at"])).total_seconds()))
            except Exception:
                d["seconds_since_gps"] = None
        if d["dest_lat"] is not None and d["lat"] is not None:
            mins, km, coords, src = logic.route_info(d["lat"], d["lon"], d["dest_lat"], d["dest_lon"])
            d["eta_minutes"] = mins
            d["distance_km"] = km
            d["route_source"] = src
            d["coords"] = coords
        else:
            d["coords"] = []
        out.append(d)
    return out


@app.post("/ambulances/{aid}/gps")
def update_gps(aid: int, body: GpsBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "crew", "dispatcher")
    a = con.execute("SELECT * FROM ambulances WHERE ambulance_id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Ambulance not found")
    ts = iso_now()
    con.execute("UPDATE ambulances SET lat=?, lon=?, updated_at=? WHERE ambulance_id=?", (body.lat, body.lon, ts, aid))
    eta_min = None
    if a["assigned_entry_id"]:
        q = con.execute("SELECT q.hospital_id, h.lat, h.lon FROM queue_entries q JOIN hospitals h USING(hospital_id) WHERE q.entry_id=?", (a["assigned_entry_id"],)).fetchone()
        if q:
            eta_min = logic.travel_minutes(body.lat, body.lon, q["lat"], q["lon"])
            new_eta = (now() + timedelta(minutes=eta_min)).isoformat(timespec="seconds")
            con.execute("UPDATE queue_entries SET arrival=? WHERE entry_id=?", (new_eta, a["assigned_entry_id"]))
    return {"message": "GPS updated.", "updated_at": ts, "eta_minutes": eta_min}


@app.post("/ambulances/{aid}/simulate-step")
def simulate_gps_step(aid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    """Advance an assigned ambulance 25% closer to its destination along the route (simulated GPS)."""
    require_roles(user, "admin", "crew", "dispatcher")
    a = con.execute("SELECT * FROM ambulances WHERE ambulance_id=?", (aid,)).fetchone()
    if not a or not a["assigned_entry_id"]:
        raise HTTPException(409, "Ambulance has no active dispatch.")
    q = con.execute("SELECT q.entry_id, q.patient_id, h.lat, h.lon, h.name FROM queue_entries q JOIN hospitals h USING(hospital_id) WHERE q.entry_id=?", (a["assigned_entry_id"],)).fetchone()
    if not q:
        raise HTTPException(404, "Assigned dispatch not found.")
    _, _, coords, _ = logic.route_info(a["lat"], a["lon"], q["lat"], q["lon"])
    if len(coords) >= 2:
        idx = max(1, min(len(coords) - 1, int(len(coords) * 0.25)))
        nlat, nlon = coords[idx]
    else:
        nlat, nlon = a["lat"] + (q["lat"] - a["lat"]) * 0.35, a["lon"] + (q["lon"] - a["lon"]) * 0.35
    ts = iso_now()
    mins = logic.travel_minutes(nlat, nlon, q["lat"], q["lon"])
    con.execute("UPDATE ambulances SET lat=?, lon=?, updated_at=?, status='en_route' WHERE ambulance_id=?", (nlat, nlon, ts, aid))
    con.execute("UPDATE queue_entries SET arrival=? WHERE entry_id=?", ((now() + timedelta(minutes=mins)).isoformat(timespec="seconds"), q["entry_id"]))
    return {"message": f"{a['callsign']} simulated GPS moved closer to {q['name']} (ETA ~{round(mins)} min).", "lat": nlat, "lon": nlon, "eta_minutes": mins}


@app.post("/ambulances/{aid}/status")
def set_ambulance_status(aid: int, body: AmbulanceStatusBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "crew", "dispatcher")
    a = con.execute("SELECT * FROM ambulances WHERE ambulance_id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Ambulance not found")
    con.execute("UPDATE ambulances SET status=?, updated_at=? WHERE ambulance_id=?", (body.status, iso_now(), aid))
    if body.status == "arrived" and a["assigned_entry_id"]:
        con.execute("UPDATE queue_entries SET status='waiting' WHERE entry_id=? AND status='incoming'", (a["assigned_entry_id"],))
        q = con.execute("SELECT patient_id FROM queue_entries WHERE entry_id=?", (a["assigned_entry_id"],)).fetchone()
        if q:
            log_event(con, "ambulance_arrived", user["username"], f"{a['callsign']} marked arrived", patient_id=q["patient_id"], entry_id=a["assigned_entry_id"])
    return {"message": f"{a['callsign']} status set to {body.status}."}


# --- Patients ---

@app.get("/patients")
def list_patients(user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    if user["role"] == "patient":
        if not user["patient_id"]:
            return []
        where, params = "WHERE p.patient_id=?", (user["patient_id"],)
    else:
        where, params = "", ()
    rows = con.execute(f"""SELECT p.*,
        (SELECT COUNT(*) FROM visits v WHERE v.patient_id=p.patient_id) AS visit_count,
        (SELECT COUNT(*) FROM visits v WHERE v.patient_id=p.patient_id AND v.discharge IS NULL) AS open_visits,
        (SELECT COUNT(*) FROM alerts a JOIN recovery_logs l USING(log_id) JOIN visits v USING(visit_id)
          WHERE v.patient_id=p.patient_id AND a.nurse_response IS NULL) AS open_alerts
        FROM patients p {where} ORDER BY p.patient_id DESC""", params).fetchall()
    return [dict(r) for r in rows]


# --- Stage 1: Reach, Atomic Timed Holds & Override ---

@app.post("/emergency")
def emergency(e: Emergency, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "dispatcher", "nurse")
    if e.patient_id is not None:
        pat = con.execute("SELECT * FROM patients WHERE patient_id=?", (e.patient_id,)).fetchone()
        if not pat:
            raise HTTPException(404, f"Patient ID {e.patient_id} not found. Leave Patient ID blank for a new patient.")
        pid = e.patient_id
    else:
        pname = (e.name or "").strip() or "Unnamed Emergency Patient"
        pid = con.execute("INSERT INTO patients(name,age,sex,phone) VALUES(?,?,?,?) RETURNING patient_id",
                          (pname, e.age, e.sex, e.phone)).fetchone()["patient_id"]
        pat = con.execute("SELECT * FROM patients WHERE patient_id=?", (pid,)).fetchone()
    options = logic.rank(con, e.lat, e.lon, e.urgency, e.bed_type, e.speciality, e.required_capability or None)
    top_hid = options[0]["hospital_id"] if options else None
    rid = con.execute(
        """INSERT INTO emergency_requests(patient_id,lat,lon,urgency,bed_type,speciality,recommended_hospital_id,status,created_at)
        VALUES(?,?,?,?,?,?,?,'open',?) RETURNING request_id""",
        (pid, e.lat, e.lon, e.urgency, e.bed_type, e.speciality, top_hid, iso_now()),
    ).fetchone()["request_id"]
    history = [dict(r) for r in con.execute(
        "SELECT v.*, h.name AS hospital_name FROM visits v JOIN hospitals h USING(hospital_id) WHERE v.patient_id=? ORDER BY v.visit_id DESC",
        (pid,),
    )]
    return {"request_id": rid, "patient_id": pid, "patient": dict(pat), "history": history, "options": options}


@app.post("/emergency/{rid}/reserve")
def reserve(rid: int, body: Reserve, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "dispatcher", "nurse")
    logic.expire_holds(con)
    # Atomic last-bed reservation protection
    con.begin_immediate()
    r = con.execute("SELECT * FROM emergency_requests WHERE request_id=? AND status='open' FOR UPDATE", (rid,)).fetchone()
    if not r:
        raise HTTPException(409, "Request not open")

    # Manual override reason required if choosing a non-#1 recommended hospital
    if r["recommended_hospital_id"] and int(body.hospital_id) != int(r["recommended_hospital_id"]):
        if not (body.override_reason or "").strip():
            raise HTTPException(400, "Override reason is required when selecting a hospital other than #1 Best Match.")

    # Atomic single-bed claim: check rowcount == 1
    claimed_bed_id = None
    candidates = con.execute(
        "SELECT bed_id FROM beds WHERE hospital_id=? AND type=? AND status='free' LIMIT 5 FOR UPDATE SKIP LOCKED",
        (body.hospital_id, r["bed_type"]),
    ).fetchall()
    hold_exp = (now() + timedelta(minutes=body.hold_minutes)).isoformat(timespec="seconds")
    ts = iso_now()
    for c in candidates:
        cur = con.execute(
            "UPDATE beds SET status='held', hold_expires_at=?, updated_at=? WHERE bed_id=? AND status='free'",
            (hold_exp, ts, c["bed_id"]),
        )
        if cur.rowcount == 1:
            claimed_bed_id = c["bed_id"]
            break
    if claimed_bed_id is None:
        raise HTTPException(409, "No free bed available (it may have just been claimed by another dispatcher). Choose another hospital.")

    # Optional ambulance assignment
    assigned_amb = None
    if body.ambulance_id:
        cur = con.execute("UPDATE ambulances SET status='dispatched', lat=?, lon=?, updated_at=? WHERE ambulance_id=? AND status='available'",
                          (r["lat"], r["lon"], ts, body.ambulance_id))
        if cur.rowcount == 1:
            assigned_amb = body.ambulance_id

    h = con.execute("SELECT * FROM hospitals WHERE hospital_id=?", (body.hospital_id,)).fetchone()
    travel_min = logic.travel_minutes(r["lat"], r["lon"], h["lat"], h["lon"])
    eta = now() + timedelta(minutes=travel_min)
    _, q_eta = logic.queue_at_arrival(con, body.hospital_id, r["urgency"], travel_min)
    occ, prov, nurses = logic.hospital_workload(con, body.hospital_id)
    est_wait = logic.predict_wait(r["urgency"], q_eta, eta, occ, prov, nurses)

    con.execute(
        """UPDATE emergency_requests SET hospital_id=?, bed_id=?, status='pending_acceptance',
           override_reason=?, hold_expires_at=? WHERE request_id=?""",
        (body.hospital_id, claimed_bed_id, body.override_reason.strip() or None, hold_exp, rid),
    )
    entry_id = con.execute(
        """INSERT INTO queue_entries(patient_id,hospital_id,bed_id,request_id,ambulance_id,urgency,arrival,status,
           transfer_status,hold_expires_at,enqueued_at)
           VALUES(?,?,?,?,?,?,?,'incoming','pending_acceptance',?,?) RETURNING entry_id""",
        (r["patient_id"], body.hospital_id, claimed_bed_id, rid, assigned_amb,
         r["urgency"], eta.isoformat(timespec="seconds"), hold_exp, ts),
    ).fetchone()["entry_id"]
    if assigned_amb:
        con.execute("UPDATE ambulances SET assigned_entry_id=? WHERE ambulance_id=?", (entry_id, assigned_amb))

    detail = f"Held {r['bed_type']} bed #{claimed_bed_id} at {h['name']} ({body.hold_minutes}m hold)"
    if body.override_reason.strip():
        detail += f" · Override: {body.override_reason.strip()}"
        log_audit(con, user["username"], user["role"], "routing_override", "emergency_request", rid, body.hospital_id, body.override_reason.strip())
    log_event(con, "dispatched", user["username"], detail, patient_id=r["patient_id"], entry_id=entry_id)
    log_audit(con, user["username"], user["role"], "bed_hold_created", "bed", claimed_bed_id, body.hospital_id, detail)
    return {
        "message": f"Bed #{claimed_bed_id} held for {body.hold_minutes} min (awaiting hospital acceptance).",
        "entry_id": entry_id,
        "bed_id": claimed_bed_id,
        "hospital_name": h["name"],
        "hold_expires_at": hold_exp,
        "eta": eta.strftime("%H:%M"),
        "eta_iso": eta.isoformat(timespec="seconds"),
        "predicted_wait": est_wait,
        "ambulance_id": assigned_amb,
    }


@app.get("/active-dispatches")
def active_dispatches(con=Depends(db, scope="function")):
    logic.expire_holds(con)
    rows = con.execute("""SELECT q.entry_id, q.patient_id, q.hospital_id, q.bed_id, q.urgency, q.arrival, q.status,
        q.transfer_status, q.hold_expires_at, q.ambulance_id, q.decline_reason, q.reassignment_reason,
        p.name AS patient_name, h.name AS hospital_name, h.lat AS dest_lat, h.lon AS dest_lon,
        er.lat AS origin_lat, er.lon AS origin_lon, er.bed_type, er.speciality, er.created_at, er.override_reason,
        a.callsign, a.crew_name, a.lat AS amb_lat, a.lon AS amb_lon, a.updated_at AS gps_at, a.status AS amb_status
        FROM queue_entries q
        JOIN patients p USING(patient_id)
        JOIN hospitals h USING(hospital_id)
        LEFT JOIN emergency_requests er ON er.request_id=q.request_id
        LEFT JOIN ambulances a ON a.ambulance_id=q.ambulance_id
        WHERE q.status='incoming' OR q.transfer_status='rejected'
        ORDER BY CASE q.transfer_status WHEN 'rejected' THEN 0 ELSE 1 END, q.urgency, q.arrival""").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        slat = d["amb_lat"] if d["amb_lat"] is not None else d["origin_lat"]
        slon = d["amb_lon"] if d["amb_lon"] is not None else d["origin_lon"]
        if slat is not None and slon is not None:
            mins, km, coords, src = logic.route_info(slat, slon, d["dest_lat"], d["dest_lon"])
            d["minutes"] = mins
            d["distance_km"] = km
            d["coords"] = coords
            d["route_source"] = src
        else:
            d["coords"] = []
        if d["gps_at"]:
            try:
                d["seconds_since_gps"] = max(0, int((datetime.now() - datetime.fromisoformat(d["gps_at"])).total_seconds()))
            except Exception:
                d["seconds_since_gps"] = None
        out.append(d)
    return out


# --- Stage 2: Hospital Accept/Reject, Reassign, Queue Aging, Handover ---

@app.get("/hospitals/{hid}/queue")
def queue(hid: int, con=Depends(db, scope="function")):
    logic.expire_holds(con)
    occ, prov, nurses = logic.hospital_workload(con, hid)
    rows = con.execute(
        """SELECT q.*, p.name, p.age, p.sex, b.type AS bed_type, a.callsign
        FROM queue_entries q
        JOIN patients p USING(patient_id)
        LEFT JOIN beds b ON b.bed_id=q.bed_id
        LEFT JOIN ambulances a ON a.ambulance_id=q.ambulance_id
        WHERE q.hospital_id=? AND q.status IN ('incoming','waiting','consulting')
        ORDER BY CASE q.status WHEN 'consulting' THEN 1 ELSE 0 END, q.urgency, q.arrival""",
        (hid,),
    ).fetchall()
    out = []
    ahead = 0
    for r in rows:
        d = dict(r)
        if d["enqueued_at"]:
            try:
                d["waiting_minutes"] = max(0, int((datetime.now() - datetime.fromisoformat(d["enqueued_at"])).total_seconds() // 60))
            except Exception:
                d["waiting_minutes"] = 0
        else:
            d["waiting_minutes"] = 0
        limit = logic.AGING_LIMITS_MIN.get(d["urgency"], 60)
        d["overdue_review"] = d["status"] in ("incoming", "waiting") and d["waiting_minutes"] >= limit
        d["aging_limit_min"] = limit
        if d["status"] == "consulting":
            d["wait"] = 0
            v = con.execute("SELECT visit_id FROM visits WHERE entry_id=? AND discharge IS NULL", (d["entry_id"],)).fetchone()
            d["visit_id"] = v["visit_id"] if v else None
        else:
            d["wait"] = logic.predict_wait(d["urgency"], ahead, now(), occ, prov, nurses)
            d["ahead"] = ahead
            ahead += 1
        d["occupancy"] = round(occ * 100)
        out.append(d)
    return out


@app.post("/queue/{eid}/accept")
def accept_transfer(eid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    require_hospital_access(user, q["hospital_id"])
    ts = iso_now()
    con.execute("UPDATE queue_entries SET transfer_status='accepted', accepted_at=?, hold_expires_at=NULL WHERE entry_id=?", (ts, eid))
    if q["bed_id"]:
        con.execute("UPDATE beds SET status='reserved', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (ts, q["bed_id"]))
    if q["request_id"]:
        con.execute("UPDATE emergency_requests SET status='accepted', accepted_at=?, hold_expires_at=NULL WHERE request_id=?", (ts, q["request_id"]))
    log_event(con, "accepted", user["username"], f"Hospital accepted incoming transfer (bed #{q['bed_id']} reserved)", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "transfer_accepted", "queue_entry", eid, q["hospital_id"], f"Confirmed bed #{q['bed_id']}")
    return {"message": f"Transfer #{eid} accepted — bed #{q['bed_id']} confirmed reserved."}


@app.post("/queue/{eid}/reject")
def reject_transfer(eid: int, body: RejectBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    require_hospital_access(user, q["hospital_id"])
    ts = iso_now()
    con.execute("UPDATE queue_entries SET transfer_status='rejected', rejected_at=?, decline_reason=?, hold_expires_at=NULL WHERE entry_id=?", (ts, body.reason.strip(), eid))
    if q["bed_id"]:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (ts, q["bed_id"]))
    if q["request_id"]:
        con.execute("UPDATE emergency_requests SET status='rejected', rejected_at=?, decline_reason=?, hold_expires_at=NULL WHERE request_id=?", (ts, body.reason.strip(), q["request_id"]))
    log_event(con, "rejected", user["username"], f"Transfer declined: {body.reason.strip()}", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "transfer_rejected", "queue_entry", eid, q["hospital_id"], body.reason.strip())
    return {"message": f"Transfer #{eid} declined and bed released. Dispatcher can now reassign."}


@app.post("/queue/{eid}/reassign")
def reassign_transfer(eid: int, body: ReassignBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "dispatcher", "nurse")
    con.begin_immediate()
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    old_hid = q["hospital_id"]
    if q["bed_id"]:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (iso_now(), q["bed_id"]))
    bed_type = "ICU"
    if q["request_id"]:
        er = con.execute("SELECT bed_type FROM emergency_requests WHERE request_id=?", (q["request_id"],)).fetchone()
        if er:
            bed_type = er["bed_type"]
    new_bed = con.execute("SELECT bed_id FROM beds WHERE hospital_id=? AND type=? AND status='free' LIMIT 1", (body.new_hospital_id, bed_type)).fetchone()
    if not new_bed:
        raise HTTPException(409, f"No free {bed_type} bed at destination hospital #{body.new_hospital_id}.")
    ts = iso_now()
    hold_exp = (now() + timedelta(minutes=body.hold_minutes)).isoformat(timespec="seconds")
    cur = con.execute("UPDATE beds SET status='held', hold_expires_at=?, updated_at=? WHERE bed_id=? AND status='free'", (hold_exp, ts, new_bed["bed_id"]))
    if cur.rowcount != 1:
        raise HTTPException(409, "Destination bed was just claimed by another dispatcher.")
    nh = con.execute("SELECT name FROM hospitals WHERE hospital_id=?", (body.new_hospital_id,)).fetchone()
    con.execute(
        """UPDATE queue_entries SET hospital_id=?, bed_id=?, status='incoming', transfer_status='pending_acceptance',
           hold_expires_at=?, reassigned_from_hid=?, reassignment_reason=?, decline_reason=NULL WHERE entry_id=?""",
        (body.new_hospital_id, new_bed["bed_id"], hold_exp, old_hid, body.reason.strip(), eid),
    )
    if q["request_id"]:
        con.execute("UPDATE emergency_requests SET hospital_id=?, bed_id=?, status='pending_acceptance', hold_expires_at=? WHERE request_id=?",
                    (body.new_hospital_id, new_bed["bed_id"], hold_exp, q["request_id"]))
    log_event(con, "reassigned", user["username"], f"Reassigned from H#{old_hid} to {nh['name']} (bed #{new_bed['bed_id']}): {body.reason.strip()}", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "transfer_reassigned", "queue_entry", eid, body.new_hospital_id, f"From H#{old_hid}: {body.reason.strip()}")
    return {"message": f"Reassigned to {nh['name']} (Bed #{new_bed['bed_id']} held {body.hold_minutes}m).", "bed_id": new_bed["bed_id"]}


@app.post("/queue/{eid}/handover")
def confirm_handover(eid: int, body: HandoverBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "crew")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    if user["role"] == "staff":
        require_hospital_access(user, q["hospital_id"])
    ts = iso_now()
    con.execute("UPDATE queue_entries SET handover_at=?, handover_by=?, handover_note=?, status=CASE WHEN status='incoming' THEN 'waiting' ELSE status END WHERE entry_id=?",
                (ts, user["username"], body.note.strip() or None, eid))
    if q["ambulance_id"]:
        con.execute("UPDATE ambulances SET status='available', assigned_entry_id=NULL, updated_at=? WHERE ambulance_id=?", (ts, q["ambulance_id"]))
    log_event(con, "handover", user["username"], f"Patient handover confirmed{': ' + body.note.strip() if body.note.strip() else ''}", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "handover_confirmed", "queue_entry", eid, q["hospital_id"], body.note.strip() or "Crew → ER")
    return {"message": "Handover confirmed and ambulance returned to available pool.", "handover_at": ts}


@app.post("/queue/{eid}/reassess")
def reassess_urgency(eid: int, body: ReassessBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "nurse")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    if user["role"] == "staff":
        require_hospital_access(user, q["hospital_id"])
    ts = iso_now()
    old_u = q["urgency"]
    con.execute("UPDATE queue_entries SET urgency=?, urgency_review_note=?, reassessed_at=? WHERE entry_id=?", (body.urgency, body.note.strip(), ts, eid))
    log_event(con, "urgency_reassessed", user["username"], f"Urgency {old_u} → {body.urgency}: {body.note.strip()}", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "urgency_reassessed", "queue_entry", eid, q["hospital_id"], f"{old_u} → {body.urgency}: {body.note.strip()}")
    return {"message": f"Urgency updated from {old_u} to {body.urgency}."}


@app.patch("/queue/{eid}")
def update_queue(eid: int, body: Status, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "dispatcher", "crew")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    if user["role"] == "staff":
        require_hospital_access(user, q["hospital_id"])
    ts = iso_now()
    con.execute("UPDATE queue_entries SET status=? WHERE entry_id=?", (body.status, eid))
    visit_id = None
    if body.status == "consulting":
        if q["bed_id"]:
            con.execute("UPDATE beds SET status='occupied', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (ts, q["bed_id"]))
        visit_id = con.execute(
            "INSERT INTO visits(patient_id,hospital_id,entry_id,arrival,consultation_start) VALUES(?,?,?,?,?) RETURNING visit_id",
            (q["patient_id"], q["hospital_id"], eid, q["arrival"], ts),
        ).fetchone()["visit_id"]
        con.execute("UPDATE visit_events SET visit_id=? WHERE entry_id=? AND visit_id IS NULL", (visit_id, eid))
        log_event(con, "consultation_started", user["username"], f"Consultation started (Visit #{visit_id})", visit_id=visit_id, patient_id=q["patient_id"], entry_id=eid)
    elif body.status == "waiting":
        log_event(con, "arrived", user["username"], "Patient arrived at hospital", patient_id=q["patient_id"], entry_id=eid)
    elif body.status == "discharged" and q["bed_id"]:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (ts, q["bed_id"]))
    return {"visit_id": visit_id}


@app.post("/queue/{eid}/cancel")
def cancel_queue(eid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "dispatcher", "staff", "nurse")
    q = con.execute("SELECT * FROM queue_entries WHERE entry_id=?", (eid,)).fetchone()
    if not q:
        raise HTTPException(404, "Queue entry not found")
    if q["status"] not in ("incoming", "waiting"):
        raise HTTPException(409, "Only incoming or waiting entries can be cancelled.")
    ts = iso_now()
    con.execute("UPDATE queue_entries SET status='cancelled', transfer_status='cancelled', hold_expires_at=NULL WHERE entry_id=?", (eid,))
    if q["bed_id"]:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id=?", (ts, q["bed_id"]))
    if q["request_id"]:
        con.execute("UPDATE emergency_requests SET status='cancelled', hold_expires_at=NULL WHERE request_id=?", (q["request_id"],))
    if q["ambulance_id"]:
        con.execute("UPDATE ambulances SET status='available', assigned_entry_id=NULL, updated_at=? WHERE ambulance_id=?", (ts, q["ambulance_id"]))
    log_event(con, "cancelled", user["username"], "Dispatch cancelled and bed freed", patient_id=q["patient_id"], entry_id=eid)
    log_audit(con, user["username"], user["role"], "dispatch_cancelled", "queue_entry", eid, q["hospital_id"], f"Released bed #{q['bed_id']}")
    return {"message": f"Cancelled dispatch #{eid} and freed the reserved bed.", "patient_id": q["patient_id"]}


# --- Stage 3: Visits, Follow-Up Tasks, Timeline, Alerts & Escalation ---

@app.get("/visits")
def list_visits(status: str = "all", user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    logic.mark_missed_followups(con)
    clauses, params = [], []
    if status == "open":
        clauses.append("v.discharge IS NULL")
    elif status == "discharged":
        clauses.append("v.discharge IS NOT NULL")
    if user["role"] == "patient":
        if not user["patient_id"]:
            return []
        clauses.append("v.patient_id=?")
        params.append(user["patient_id"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = con.execute(f"""SELECT v.*, p.name AS patient_name, p.age, p.sex, p.phone, h.name AS hospital_name,
        fp.instructions,
        (SELECT COUNT(*) FROM recovery_logs l WHERE l.visit_id=v.visit_id) AS log_count,
        (SELECT COUNT(*) FROM alerts a JOIN recovery_logs l USING(log_id) WHERE l.visit_id=v.visit_id AND a.nurse_response IS NULL) AS open_alerts,
        (SELECT COUNT(*) FROM followup_tasks ft WHERE ft.visit_id=v.visit_id AND ft.status='missed') AS missed_tasks
        FROM visits v
        JOIN patients p USING(patient_id)
        JOIN hospitals h USING(hospital_id)
        LEFT JOIN followup_plans fp USING(visit_id)
        {where} ORDER BY v.visit_id DESC""", tuple(params)).fetchall()
    return [dict(r) for r in rows]


@app.get("/visits/{vid}/logs")
def visit_logs(vid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    logic.mark_missed_followups(con)
    v = con.execute(
        """SELECT v.*, p.name AS patient_name, p.age, p.sex, p.phone, h.name AS hospital_name, fp.instructions
        FROM visits v JOIN patients p USING(patient_id) JOIN hospitals h USING(hospital_id)
        LEFT JOIN followup_plans fp USING(visit_id) WHERE v.visit_id=?""",
        (vid,),
    ).fetchone()
    if not v:
        raise HTTPException(404, "Visit not found")
    if user["role"] == "patient" and user["patient_id"] != v["patient_id"]:
        raise HTTPException(403, "You can only view your own visits.")
    logs = [dict(r) for r in con.execute(
        """SELECT l.*, a.alert_id, a.level AS alert_level, a.reason AS alert_reason, a.nurse_response,
        a.assigned_to, a.escalation_level
        FROM recovery_logs l LEFT JOIN alerts a USING(log_id) WHERE l.visit_id=? ORDER BY l.log_id ASC""",
        (vid,),
    )]
    tasks = [dict(r) for r in con.execute("SELECT * FROM followup_tasks WHERE visit_id=? ORDER BY day_number", (vid,))]
    timeline = [dict(r) for r in con.execute(
        "SELECT * FROM visit_events WHERE visit_id=? OR (entry_id IS NOT NULL AND entry_id=?) ORDER BY event_id ASC",
        (vid, v["entry_id"]),
    )]
    return {"visit": dict(v), "logs": logs, "tasks": tasks, "timeline": timeline}


@app.post("/visits/{vid}/discharge")
def discharge(vid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    v = con.execute("SELECT * FROM visits WHERE visit_id=? AND discharge IS NULL", (vid,)).fetchone()
    if not v:
        raise HTTPException(404, "No open visit")
    require_hospital_access(user, v["hospital_id"])
    ts = iso_now()
    con.execute("UPDATE visits SET discharge=? WHERE visit_id=?", (ts, vid))
    if v["entry_id"]:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id IN (SELECT bed_id FROM queue_entries WHERE entry_id=?)", (ts, v["entry_id"]))
        con.execute("UPDATE queue_entries SET status='discharged' WHERE entry_id=?", (v["entry_id"],))
    else:
        con.execute("UPDATE beds SET status='free', hold_expires_at=NULL, updated_at=? WHERE bed_id IN (SELECT bed_id FROM queue_entries WHERE patient_id=? AND hospital_id=? AND status='consulting')",
                    (ts, v["patient_id"], v["hospital_id"]))
        con.execute("UPDATE queue_entries SET status='discharged' WHERE patient_id=? AND hospital_id=? AND status='consulting'", (v["patient_id"], v["hospital_id"]))
    con.execute("INSERT INTO followup_plans(visit_id,instructions) VALUES(?,'Log temperature, pulse, SpO2, pain and mobility daily for 3 days. Seek ER care if SpO2 < 92%.')", (vid,))
    for day in (1, 2, 3):
        due = (now() + timedelta(days=day)).isoformat(timespec="seconds")
        con.execute("INSERT INTO followup_tasks(visit_id,patient_id,day_number,due_at,status) VALUES(?,?,?,?,'pending')", (vid, v["patient_id"], day, due))
    log_event(con, "discharged", user["username"], "Discharged with 3-day scheduled follow-up tasks", visit_id=vid, patient_id=v["patient_id"], entry_id=v["entry_id"])
    log_audit(con, user["username"], user["role"], "visit_discharged", "visit", vid, v["hospital_id"], "Freed bed and created 3 follow-up tasks")
    return {"message": f"Discharged. 3-day follow-up schedule created for Visit #{vid}.", "visit_id": vid}


@app.get("/followup-tasks")
def list_followup_tasks(user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    logic.mark_missed_followups(con)
    where, params = ("WHERE ft.patient_id=?", (user["patient_id"],)) if user["role"] == "patient" else ("", ())
    return [dict(r) for r in con.execute(
        f"""SELECT ft.*, p.name AS patient_name, h.name AS hospital_name
        FROM followup_tasks ft JOIN patients p USING(patient_id)
        JOIN visits v USING(visit_id) JOIN hospitals h USING(hospital_id)
        {where} ORDER BY CASE ft.status WHEN 'missed' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, ft.due_at ASC""",
        params,
    )]


@app.post("/recovery-logs")
def add_log(x: Log, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "nurse", "patient")
    v = con.execute("SELECT patient_id, entry_id FROM visits WHERE visit_id=?", (x.visit_id,)).fetchone()
    if not v:
        raise HTTPException(404, "Visit not found.")
    if user["role"] == "patient" and user["patient_id"] != v["patient_id"]:
        raise HTTPException(403, "You can only log readings for your own visit.")
    if not con.execute("SELECT 1 FROM followup_plans WHERE visit_id=?", (x.visit_id,)).fetchone():
        raise HTTPException(404, "No follow-up plan for this visit. Discharge the visit first.")
    prev = [r["temperature"] for r in con.execute(
        "SELECT temperature FROM recovery_logs WHERE visit_id=? ORDER BY log_id DESC LIMIT 2", (x.visit_id,)
    )][::-1]
    lid = con.execute(
        "INSERT INTO recovery_logs(visit_id,date,temperature,pulse,oxygen,pain,mobility) VALUES(?,?,?,?,?,?,?) RETURNING log_id",
        (x.visit_id, now().date().isoformat(), x.temperature, x.pulse, x.oxygen, x.pain, x.mobility),
    ).fetchone()["log_id"]
    # Mark earliest pending/missed follow-up task completed
    t = con.execute("SELECT task_id FROM followup_tasks WHERE visit_id=? AND status IN ('pending','missed') ORDER BY day_number LIMIT 1", (x.visit_id,)).fetchone()
    if t:
        con.execute("UPDATE followup_tasks SET status='completed', completed_log_id=? WHERE task_id=?", (lid, t["task_id"]))
    result = logic.check(x.temperature, x.pulse, x.oxygen, x.pain, prev)
    log_event(con, "vitals_logged", user["username"], f"T={x.temperature}°F P={x.pulse} SpO2={x.oxygen}% Pain={x.pain} ({x.mobility})",
              visit_id=x.visit_id, patient_id=v["patient_id"], entry_id=v["entry_id"])
    if result:
        ts = iso_now()
        sla = (now() + timedelta(minutes=15 if result[0] == "High" else 60)).isoformat(timespec="seconds")
        con.execute(
            "INSERT INTO alerts(log_id,level,reason,created_at,assigned_to,escalation_level,sla_due_at) VALUES(?,?,?,?,'nurse',1,?)",
            (lid, result[0], result[1], ts, sla),
        )
        log_event(con, f"alert_{result[0].lower()}", "system", f"{result[0]} alert: {result[1]}",
                  visit_id=x.visit_id, patient_id=v["patient_id"], entry_id=v["entry_id"])
    return {
        "log_id": lid,
        "alert": {"level": result[0], "reason": result[1]} if result else None,
        "message": f"{result[0]} alert: {result[1]}" if result else "Reading saved — vitals look normal.",
    }


@app.get("/alerts")
def alerts(all: int = 0, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    clauses, params = [], []
    if not all:
        clauses.append("a.nurse_response IS NULL")
    if user["role"] == "patient":
        if not user["patient_id"]:
            return []
        clauses.append("v.patient_id=?")
        params.append(user["patient_id"])
    cond = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return [dict(r) for r in con.execute(
        f"""SELECT a.*, l.visit_id, l.temperature, l.pulse, l.oxygen, l.pain, l.mobility, l.date,
        v.patient_id, p.name, p.age, p.sex, h.name AS hospital_name
        FROM alerts a
        JOIN recovery_logs l USING(log_id)
        JOIN visits v USING(visit_id)
        JOIN patients p USING(patient_id)
        JOIN hospitals h USING(hospital_id)
        {cond}
        ORDER BY CASE WHEN a.nurse_response IS NULL THEN 0 ELSE 1 END,
                 a.escalation_level DESC, CASE a.level WHEN 'High' THEN 0 ELSE 1 END, a.alert_id DESC""",
        tuple(params),
    )]


@app.post("/alerts/{aid}/assign")
def assign_alert(aid: int, body: AssignAlertBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "nurse")
    a = con.execute("SELECT a.*, l.visit_id, v.patient_id, v.hospital_id FROM alerts a JOIN recovery_logs l USING(log_id) JOIN visits v USING(visit_id) WHERE a.alert_id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Alert not found")
    con.execute("UPDATE alerts SET assigned_to=? WHERE alert_id=?", (body.assigned_to, aid))
    log_event(con, "alert_assigned", user["username"], f"Alert #{aid} assigned to {body.assigned_to}", visit_id=a["visit_id"], patient_id=a["patient_id"])
    log_audit(con, user["username"], user["role"], "alert_assigned", "alert", aid, a["hospital_id"], f"Assigned to {body.assigned_to}")
    return {"message": f"Alert #{aid} assigned to {body.assigned_to}."}


@app.post("/alerts/{aid}/escalate")
def escalate_alert(aid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "nurse")
    a = con.execute("SELECT a.*, l.visit_id, v.patient_id, v.hospital_id FROM alerts a JOIN recovery_logs l USING(log_id) JOIN visits v USING(visit_id) WHERE a.alert_id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Alert not found")
    lvl = min(3, int(a["escalation_level"] or 1) + 1)
    label = {2: "Charge Nurse", 3: "Physician Escalation"}.get(lvl, "Nurse")
    con.execute("UPDATE alerts SET escalation_level=?, escalated_at=? WHERE alert_id=?", (lvl, iso_now(), aid))
    log_event(con, "alert_escalated", user["username"], f"Alert #{aid} escalated to Level {lvl} ({label})", visit_id=a["visit_id"], patient_id=a["patient_id"])
    log_audit(con, user["username"], user["role"], "alert_escalated", "alert", aid, a["hospital_id"], f"Escalated to Level {lvl} ({label})")
    return {"message": f"Alert #{aid} escalated to Level {lvl} ({label}).", "escalation_level": lvl}


@app.patch("/alerts/{aid}")
def respond(aid: int, body: ResponseBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "nurse")
    a = con.execute("SELECT a.*, l.visit_id, v.patient_id, v.hospital_id FROM alerts a JOIN recovery_logs l USING(log_id) JOIN visits v USING(visit_id) WHERE a.alert_id=?", (aid,)).fetchone()
    if not a:
        raise HTTPException(404, "Alert not found")
    con.execute("UPDATE alerts SET nurse_response=? WHERE alert_id=?", (body.nurse_response, aid))
    log_event(con, "alert_responded", user["username"], f"Nurse response: {body.nurse_response}", visit_id=a["visit_id"], patient_id=a["patient_id"])
    log_audit(con, user["username"], user["role"], "alert_responded", "alert", aid, a["hospital_id"], body.nurse_response)
    return {"message": "Saved"}


# --- Audit Logs, Operational Analytics & FHIR Integration ---

@app.get("/audit-logs")
def get_audit_logs(limit: int = 100, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "nurse", "dispatcher")
    if user["role"] == "staff" and user.get("hospital_id") is not None:
        rows = con.execute("SELECT * FROM audit_logs WHERE hospital_id=? OR hospital_id IS NULL ORDER BY audit_id DESC LIMIT ?", (user["hospital_id"], limit)).fetchall()
    else:
        rows = con.execute("SELECT * FROM audit_logs ORDER BY audit_id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


@app.get("/ops-analytics")
def ops_analytics(con=Depends(db, scope="function")):
    logic.expire_holds(con)
    logic.mark_missed_followups(con)
    # Avg acceptance time (minutes)
    acc_rows = con.execute("SELECT enqueued_at, accepted_at FROM queue_entries WHERE enqueued_at IS NOT NULL AND accepted_at IS NOT NULL").fetchall()
    acc_mins = []
    for r in acc_rows:
        try:
            acc_mins.append(max(0, (datetime.fromisoformat(r["accepted_at"]) - datetime.fromisoformat(r["enqueued_at"])).total_seconds() / 60))
        except Exception:
            pass
    # Avg time to handover (minutes)
    ho_rows = con.execute("SELECT enqueued_at, handover_at FROM queue_entries WHERE enqueued_at IS NOT NULL AND handover_at IS NOT NULL").fetchall()
    ho_mins = []
    for r in ho_rows:
        try:
            ho_mins.append(max(0, (datetime.fromisoformat(r["handover_at"]) - datetime.fromisoformat(r["enqueued_at"])).total_seconds() / 60))
        except Exception:
            pass
    decline_reasons = [dict(r) for r in con.execute(
        "SELECT decline_reason AS reason, COUNT(*) AS count FROM queue_entries WHERE transfer_status='rejected' AND decline_reason IS NOT NULL GROUP BY decline_reason ORDER BY count DESC"
    )]
    return {
        "avg_acceptance_min": round(sum(acc_mins) / len(acc_mins), 1) if acc_mins else 0.0,
        "accepted_count": len(acc_mins),
        "declined_transfers": con.execute("SELECT COUNT(*) AS n FROM queue_entries WHERE transfer_status='rejected'").fetchone()["n"],
        "decline_reasons": decline_reasons,
        "reassignments": con.execute("SELECT COUNT(*) AS n FROM queue_entries WHERE reassigned_from_hid IS NOT NULL").fetchone()["n"],
        "hold_expiries": con.execute("SELECT COUNT(*) AS n FROM queue_entries WHERE transfer_status='expired'").fetchone()["n"],
        "avg_handover_min": round(sum(ho_mins) / len(ho_mins), 1) if ho_mins else 0.0,
        "handover_count": len(ho_mins),
        "overrides": con.execute("SELECT COUNT(*) AS n FROM emergency_requests WHERE override_reason IS NOT NULL").fetchone()["n"],
        "escalated_alerts": con.execute("SELECT COUNT(*) AS n FROM alerts WHERE escalation_level > 1").fetchone()["n"],
        "missed_followups": con.execute("SELECT COUNT(*) AS n FROM followup_tasks WHERE status='missed'").fetchone()["n"],
        "active_restrictions": con.execute("SELECT COUNT(*) AS n FROM service_restrictions WHERE active=1").fetchone()["n"],
        "audit_events": con.execute("SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"],
    }


@app.get("/fhir/visit/{vid}/bundle")
def get_fhir_bundle(vid: int, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "nurse")
    v = con.execute("SELECT * FROM visits WHERE visit_id=?", (vid,)).fetchone()
    if not v:
        raise HTTPException(404, "Visit not found")
    p = con.execute("SELECT * FROM patients WHERE patient_id=?", (v["patient_id"],)).fetchone()
    h = con.execute("SELECT * FROM hospitals WHERE hospital_id=?", (v["hospital_id"],)).fetchone()
    logs = [dict(r) for r in con.execute("SELECT * FROM recovery_logs WHERE visit_id=? ORDER BY log_id", (vid,))]
    return fhir.build_bundle(dict(p), dict(v), dict(h), logs)


@app.post("/fhir/visit/{vid}/sync")
def sync_fhir_visit(vid: int, body: FhirSyncBody, user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff")
    bundle = get_fhir_bundle(vid, user, con)
    res = fhir.push_bundle(bundle, body.target_url, dry_run=body.dry_run)
    con.execute(
        "INSERT INTO fhir_sync_logs(visit_id,mode,target,status_code,ok,detail,created_at) VALUES(?,?,?,?,?,?,?)",
        (vid, res["mode"], res["target"], res["status_code"], 1 if res["ok"] else 0, res.get("message") or res.get("response_preview", ""), iso_now()),
    )
    log_audit(con, user["username"], user["role"], "fhir_sync", "visit", vid, None, f"{res['mode']} → HTTP {res['status_code']}")
    return res


@app.get("/fhir/logs")
def get_fhir_logs(user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "staff", "nurse")
    return [dict(r) for r in con.execute("SELECT * FROM fhir_sync_logs ORDER BY sync_id DESC LIMIT 30")]


# --- CSV Exports ---

@app.get("/export/{resource}")
def export_csv(resource: Literal["patients", "visits", "alerts", "queue", "audit"], user=Depends(current_user, scope="function"), con=Depends(db, scope="function")):
    require_roles(user, "admin", "dispatcher", "staff", "nurse")
    queries = {
        "patients": "SELECT patient_id, name, age, sex, phone FROM patients ORDER BY patient_id",
        "visits": """SELECT v.visit_id, p.name AS patient, h.name AS hospital, v.arrival, v.consultation_start, v.discharge
                     FROM visits v JOIN patients p USING(patient_id) JOIN hospitals h USING(hospital_id) ORDER BY v.visit_id""",
        "alerts": """SELECT a.alert_id, a.level, a.escalation_level, a.assigned_to, a.reason, p.name AS patient, l.visit_id, l.temperature, l.pulse, l.oxygen, l.pain, l.mobility, a.nurse_response, a.created_at
                     FROM alerts a JOIN recovery_logs l USING(log_id) JOIN visits v USING(visit_id) JOIN patients p USING(patient_id) ORDER BY a.alert_id DESC""",
        "queue": """SELECT q.entry_id, p.name AS patient, h.name AS hospital, q.urgency, q.status, q.transfer_status, q.arrival, q.bed_id, q.decline_reason, q.reassignment_reason, q.handover_at
                    FROM queue_entries q JOIN patients p USING(patient_id) JOIN hospitals h USING(hospital_id) ORDER BY q.entry_id DESC""",
        "audit": "SELECT audit_id, created_at, actor, role, action, entity_type, entity_id, hospital_id, detail FROM audit_logs ORDER BY audit_id DESC",
    }
    rows = [dict(r) for r in con.execute(queries[resource]).fetchall()]
    buf = io.StringIO()
    if rows:
        writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    else:
        buf.write("No records\n")
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="carepath_{resource}.csv"'},
    )


# --- ML Analytics & Demo Controls ---

@lru_cache(maxsize=1)
def _cached_simulation():
    no_fb = [sim_mod.run(False, s) for s in range(30)]
    with_fb = [sim_mod.run(True, s) for s in range(30)]
    return {
        "runs": 30, "patients_per_run": 300,
        "no_feedback_avg_min": round(sum(no_fb) / len(no_fb), 1),
        "with_feedback_avg_min": round(sum(with_fb) / len(with_fb), 1),
        "reduction_pct": round((1 - (sum(with_fb) / sum(no_fb))) * 100, 1),
    }


@app.get("/analytics")
def analytics():
    wait_path = ROOT / "ml" / "wait_results.csv"
    alert_path = ROOT / "ml" / "alert_results.csv"
    queue_path = ROOT / "ml" / "queue_results.csv"
    mimic_path = ROOT / "ml" / "mimic_summary.json"
    return {
        "wait_models": pd.read_csv(wait_path).round(3).to_dict(orient="records") if wait_path.exists() else [],
        "alert_models": pd.read_csv(alert_path).round(3).to_dict(orient="records") if alert_path.exists() else [],
        "queue_benchmark": pd.read_csv(queue_path).to_dict(orient="records") if queue_path.exists() else [],
        "mimic_summary": json.loads(mimic_path.read_text(encoding="utf-8")) if mimic_path.exists() else {},
        "simulation": _cached_simulation(),
        "dataset_notes": [
            "Hospital locations: ALL 608 unique Bengaluru hospitals with valid coordinates from Government of India National Hospital Directory.",
            "Beds, capabilities, restrictions, specialist shifts & GPS telemetry are simulated locally for prototype demonstration.",
            "Traffic-aware ETA: uses TomTom live traffic API when TOMTOM_API_KEY is set; otherwise uses OSRM road duration × Bengaluru time-of-day heuristic (explicitly labeled).",
            "Queue benchmark: ALL 40,973 hospital_opd arrivals across 6 counters, weighted with FULL MIMIC-IV-ED Demo acuity (207 valid triage stays of 222).",
            "Wait-time models: FULL 5,000-row dataset, 80/20 time-ordered split; best model chosen via 5-fold CV inside train set (SVR; Ridge/Linear/MLP at test R²=0.253).",
            "Alert comparison: FULL 23,231 deduplicated readings, stratified 80/20 split (Rules + IsolationForest: recall 0.79 vs 0.57 rules only).",
        ],
    }


@app.post("/demo/seed-sample")
def demo_seed_sample(user=Depends(current_user, scope="function")):
    require_roles(user, "admin")
    seed()
    con = connect()
    seed_sample_data(con)
    con.commit()
    con.close()
    return {"message": "Sample 3-stage CarePath scenario loaded (with bed hold, AMB-101, missed follow-up & High alert)."}


@app.post("/demo/reset")
def demo_reset(user=Depends(current_user, scope="function")):
    require_roles(user, "admin")
    seed()
    con = connect()
    n = con.execute("SELECT COUNT(*) AS n FROM hospitals").fetchone()["n"]
    con.close()
    return {"message": f"Database reset to clean seeded state ({n} hospitals, 0 patients)."}
