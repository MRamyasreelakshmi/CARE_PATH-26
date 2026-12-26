# CarePath — Complete Project & Website Guide

**Project:** CarePath — Emergency Hospital Routing, Waiting-Time Prediction, Hospital Coordination & Post-Discharge Recovery Monitoring  
**Author (Project Document):** Ramya Sree Lakshmi Muddisetty (December 2026)  
**App Root:** `carepath_code_v2/carepath/`  
**Local Web URL:** `http://127.0.0.1:8000`  
**Database Default:** SQLite (`data/carepath.db` — **608 unique Bengaluru hospitals**, **4,574 beds**, **1,824 specialists**, **6 ambulances**, **8 demo users**, **18 tables**)

---

## 1. Project Overview & Closed-Loop Novelty

Emergency care frequently breaks down at transitions between stages:
1. **Before arrival (Reach):** Ambulances may head to the nearest hospital without knowing whether it has a free bed, required capability, on-duty specialist, or active unit closure.
2. **Inside the hospital (Wait):** Transfers lack atomic bed holds, hospital accept/reject confirmation, aging review, and arrival-time queue visibility.
3. **After discharge (Recover):** Warning signs go unnoticed, follow-ups are missed, and alerts lack escalation and closed-loop re-routing back to emergency care.

**CarePath** links all three stages through **one central database** with real-world coordination and accountability:
- Incoming ambulances trigger **atomic, timed bed holds** and appear in the hospital queue *before* arrival.
- **Queue prediction at arrival**, **traffic-aware ETAs**, **capacity freshness**, **capabilities**, and **service restrictions** feed directly into the next routing decision.
- Post-discharge **Safety Rules + IsolationForest** alerts support **nurse assignment, escalation (`L1 → L2 → L3`), scheduled Day 1–3 follow-ups**, and **1-click ER re-routing** with full visit history attached.
- Every operational action is recorded in both the **Visit Timeline** and the **Audit Log**, with live **Operational Analytics** and **FHIR R4** integration.

---

## 2. Closed-Loop Workflow

```mermaid
flowchart LR
    A["Stage 1: Reach\n(Routing, Timed Hold,\nAmbulance Dispatch)"] -->|"Hospital Accept / Reject\n(or Reassign)"| B["Stage 2: Wait\n(Crew GPS, Handover,\nPriority Queue & Care)"]
    B -->|"Discharge +\n3-Day Follow-up Tasks"| C["Stage 3: Recover\n(Vitals, Missed Check-ins,\nAlerts & Escalation)"]
    C -->|"High / Medium Alert\nRe-route with History"| A
    B -.->|"Live Queue-at-Arrival,\nOccupancy & Restrictions"| A
```

### Routing Score Formula
Eligible hospitals (matching free bed, on-duty specialist, required capability, and **no active restriction** covering `ALL`, the requested `bed_type`, or `speciality`) are scored transparently:
$$\text{Score} = 0.5 \cdot \frac{t_{\min} + 1}{t + 1} + 0.3 \cdot \frac{b}{b_{\max}} + 0.2 \cdot \frac{q_{\min} + 1}{q_{\text{arrival}} + 1}$$
where $t$ is traffic-adjusted ETA, $b$ is free beds of the requested type, and $q_{\text{arrival}}$ is the **estimated queue ahead at ETA** (accounting for expected completions during travel).

Choosing any hospital other than **`#1 Best Match`** requires a **manual override reason** (logged to `audit_logs`).

---

## 3. All 22 Real-World Features

### Pillar 1 — Hospital Coordination
1. **Hospital acceptance or rejection:** Incoming transfers start as `pending_acceptance`. Receiving staff click **Accept** (confirms bed `reserved`) or **Decline** with a mandatory reason (releases bed to `free`).
2. **Timed bed holds:** Reserving places a bed into `held` status for `5 / 10 / 15 / 30` minutes. Expired holds release automatically via `logic.expire_holds()` (and manually via **Expire Timed Holds** / `POST /holds/expire`).
3. **Last-bed reservation protection:** Atomic `BEGIN IMMEDIATE` + conditional `UPDATE beds ... WHERE status='free'` on SQLite (`FOR UPDATE SKIP LOCKED` on PostgreSQL). Verified with concurrent threads (`[200, 409]`).
4. **Hospital-specific staff access:** `users.hospital_id` scopes hospital desk accounts (`staff` → Hospital #1, `staff2` → Hospital #2). Cross-hospital modifications return HTTP `403`.
5. **Hospital capability profiles:** Toggle `ICU`, `Trauma`, `Stroke`, `Cardiac Cath Lab`, `Ventilator`, `CT/MRI`, `Pediatrics`, and `24x7 ER` per hospital and filter by required capability in routing.
6. **Temporary service restrictions:** Mark `ALL` or any specific unit (`ICU`, `General`, `Emergency`, `Cardiology`, etc.) as `closed`, `full`, or `restricted` with reason & duration (hours). Routing automatically diverts away until lifted.

### Pillar 2 — Ambulance Operations
7. **Ambulance assignment:** 6 Bengaluru fleet units (`AMB-101`–`AMB-106`) assignable at dispatch.
8. **Mobile crew dashboard:** Dedicated **`crew`** role and **`Ambulance Crew`** tab with pickup details, destination, trip status (`At Pickup`, `En Route`, `Arrived`), GPS ping, and handover.
9. **GPS tracking & updated ETA:** `POST /ambulances/{aid}/gps` and **Ping Simulated GPS (+25%)** (`POST /ambulances/{aid}/simulate-step`) update coordinates, show `"Last GPS update: Xs ago"`, and recalculate ETA. *(Uses simulated GPS telemetry.)*
10. **Patient handover confirmation:** `POST /queue/{eid}/handover` records timestamp, actor, and note, moves incoming entries to `waiting`, and returns the ambulance to `available`.
11. **Destination reassignment:** `POST /queue/{eid}/reassign` releases the old bed hold, atomically holds a bed at a new hospital, logs the reason, and updates the transfer.

### Pillar 3 — Smarter Routing & Queues
12. **Queue prediction at arrival:** Estimates `queue_at_arrival` from current queue ahead and expected throughput during ambulance travel time.
13. **Traffic-aware travel time:** Uses **TomTom live traffic API** automatically when `TOMTOM_API_KEY` is configured; otherwise uses OSRM road duration × Bengaluru time-of-day congestion factor (`osrm+sim-traffic(peak-hour/moderate/light)`).
14. **Capacity freshness indicator:** Displays `fresh (<15m)` / `aging (15–60m)` / `stale (>60m)` pills plus **Confirm Capacity Now** (`POST /hospitals/{hid}/confirm-capacity`).
15. **Queue aging & urgency review:** Flags waits exceeding urgency thresholds (`U1 ≥ 5m`, `U2 ≥ 15m`, `U3 ≥ 45m`, `U4 ≥ 90m`, `U5 ≥ 120m`) with **`OVERDUE REVIEW`** badges and **Reassess** urgency action (`POST /queue/{eid}/reassess`).
16. **Manual override with reason:** Selecting a hospital other than `#1 Best Match` requires an `override_reason` (HTTP `400` if omitted; audited).

### Pillar 4 — Recovery & Accountability
17. **Scheduled follow-ups & missed check-ins:** Discharge automatically generates Day 1, Day 2, and Day 3 `followup_tasks`. Overdue uncompleted tasks auto-flag as **`missed`**.
18. **Nurse alert assignment & escalation:** Assign alerts to `nurse`, `nurse2`, or `admin` and escalate (`L1 → L2 Charge Nurse → L3 Physician Escalation`) with SLA due times.
19. **Discharge summary & visit timeline:** Chronological `visit_events` from dispatch → hold → accept/reject → reassign → GPS arrival → handover → consult → discharge → vitals → alert → escalation → response, shown on-screen and inside the printable Discharge Summary.
20. **Audit history:** `audit_logs` captures every bed, hold, restriction, capability, capacity confirmation, accept/reject, reassignment, override, reassessment, escalation, handover, and FHIR sync (`Audit & FHIR` tab + `Export Audit CSV`).
21. **Operational analytics:** Live `/ops-analytics` metrics: avg acceptance time, avg handover time, declined transfers (+ reasons), reassignments, bed-hold expiries, overrides, escalated alerts, missed follow-ups, active restrictions, and audit events.
22. **Hospital system integration (FHIR R4):** `backend/fhir.py` builds FHIR R4 transaction Bundles (`Patient`, `Encounter`, LOINC `Observation` vitals) with **Preview Bundle**, **Validate (Dry Run)**, and **Push Live** to any test FHIR server (e.g., `https://hapi.fhir.org/baseR4`) + `fhir_sync_logs`.

---

## 4. Folder Structure

```text
carepath_code_v2/carepath/
├── backend/
│   ├── auth.py              # scrypt password hashing & HMAC-SHA256 session tokens
│   ├── db.py                # 18-table SQLite / PostgreSQL+PostGIS schema, seeding & demo scenario
│   ├── fhir.py              # FHIR R4 Bundle builder & dry-run/live server sync adapter
│   ├── logic.py             # Traffic-aware routing, queue-at-arrival, hold expiry, freshness, ML wait & alerts
│   └── main.py              # FastAPI REST API, hospital-scoped RBAC, WebSockets, CSV & ops analytics
├── data/
│   ├── carepath.db          # Auto-created SQLite DB (WAL mode)
│   ├── .session_secret      # Auto-generated HMAC signing key
│   ├── Hospital Wait  TIme Data.csv
│   ├── hospital_directory.csv
│   └── patient_readings_with_scenarios_updated_v6.csv
├── ml/
│   ├── train_wait.py        # Full 5,000 rows, 80/20 split, 5-fold CV inside train
│   ├── wait_model.pkl       # Saved best CV model (SVR)
│   ├── wait_results.csv     # All 13 wait-time models (cv_MAE, test_MAE, test_RMSE, test_R2)
│   ├── compare_alerts.py    # Full 23,231 rows, stratified 80/20 split
│   ├── alert_results.csv    # Precision, recall, F1 for 5 alert methods
│   ├── benchmark_queue.py   # ALL 40,973 hospital_opd visits + MIMIC-IV-ED acuity
│   ├── queue_results.csv    # FCFS vs priority queue waits
│   └── mimic_summary.json   # Real MIMIC-IV-ED Demo acuity & LOS profile
├── simulator/
│   └── simulate.py          # Queue-feedback routing simulation (30 seeds × 300 cases)
├── static/
│   └── index.html           # Complete React 18 + Leaflet SPA (Login + 7 role-scoped tabs + Print modal)
├── tests/
│   └── test_carepath.py     # End-to-end tests incl. multi-threaded last-bed race test
├── docker-compose.yml       # Optional PostGIS 16-3.4 container config
├── requirements.txt
├── run.bat                  # One-click Windows launcher
├── README.md
├── CAREPATH_GUIDE.md        # This technical & project guide
├── CAREPATH_WEBSITE_MANUAL.md # Word-by-word beginner manual with examples
└── CAREPATH_PROJECT_HANDOFF.md
```

---

## 5. Database Schema (18 Tables)

| Table | Purpose |
|---|---|
| `patients` | Master patient records (`patient_id`, `name`, `age`, `sex`, `phone`) |
| `hospitals` | 608 unique Bengaluru hospitals + `capacity_verified_at` / `capacity_verified_by` (+ `geog` on PostGIS) |
| `hospital_capabilities` | Per-hospital active services (`ICU`, `Trauma`, `Stroke`, etc.) |
| `service_restrictions` | Temporary `closed` / `full` / `restricted` notices with reason & expiry |
| `beds` | Individual beds (`free`, `held`, `reserved`, `occupied`, `maintenance`) + `hold_expires_at` |
| `specialists` | Speciality duty shifts (`duty_start`, `duty_end`, supports overnight shifts) |
| `ambulances` | Fleet units (`callsign`, `crew_name`, `status`, `lat`, `lon`, `updated_at`, `assigned_entry_id`) |
| `emergency_requests` | Dispatch requests incl. `recommended_hospital_id`, `override_reason`, `decline_reason`, `hold_expires_at` |
| `queue_entries` | Priority queue + `transfer_status`, `hold_expires_at`, `reassigned_from_hid`, `handover_*`, `urgency_review_note` |
| `visits` | Consultations linking `entry_id` to discharge & recovery |
| `followup_plans` | Auto-created post-discharge instructions |
| `followup_tasks` | Scheduled Day 1–3 check-ins (`pending`, `completed`, `missed`) |
| `recovery_logs` | Daily home recovery vitals (`temperature`, `pulse`, `oxygen`, `pain`, `mobility`) |
| `alerts` | Triggered alerts + `assigned_to`, `escalation_level` (1–3), `sla_due_at`, `escalated_at`, `nurse_response` |
| `visit_events` | Complete chronological timeline from dispatch to recovery |
| `audit_logs` | Immutable operational accountability log |
| `fhir_sync_logs` | History of FHIR R4 dry-run validations & live server pushes |
| `users` | Auth accounts with `role`, optional `patient_id`, and optional hospital-scoped `hospital_id` |

---

## 6. Demo Accounts & Role-Based Access

| Role | Username | Password | Scope | Tabs Visible |
|---|---|---|---|---|
| **Admin** | `admin` | `admin123` | All hospitals & controls | All 7 tabs |
| **Dispatcher** | `dispatch` | `dispatch123` | Global dispatch & crew | `Reach`, `Ambulance Crew`, `Patients`, `Audit & FHIR`, `Analytics & Ops` |
| **Hospital #1 Staff** | `staff` | `staff123` | **Hospital #1 only** | `Wait`, `Patients`, `Audit & FHIR`, `Analytics & Ops` |
| **Hospital #2 Staff** | `staff2` | `staff123` | **Hospital #2 only** | `Wait`, `Patients`, `Audit & FHIR`, `Analytics & Ops` |
| **Ambulance Crew** | `crew` | `crew123` | Fleet mobile view | `Ambulance Crew` |
| **Recovery Nurse** | `nurse` | `nurse123` | Alerts, vitals & re-route | `Recover`, `Reach`, `Patients`, `Audit & FHIR`, `Analytics & Ops` |
| **Charge Nurse** | `nurse2` | `nurse123` | Escalation target (L2/L3) | `Recover`, `Reach`, `Patients`, `Audit & FHIR`, `Analytics & Ops` |
| **Patient** | `patient` | `patient123` | Own records only (Kavitha Iyer) | `My Recovery` |

*(Patients can also self-register from the **Register Patient** tab on the login screen. Do not use default passwords or enter real patient data.)*

---

## 7. Real-Time Engine, Visual Design & Website Tabs

### Background Real-Time Engine (`backend/main.py` lifespan)
Runs automatically every **10 seconds** in the background (zero clicks needed):
- **Auto-expires** timed bed holds past `hold_expires_at` and frees held beds.
- **Auto-flags** overdue post-discharge follow-up tasks as `missed`.
- **Auto-advances** `dispatched` / `en_route` ambulances along their OSRM driving route (~12% of remaining route per tick, updating GPS, `"Last GPS update: Xs ago"`, and ETA) and automatically marks them `arrived` / `waiting` when within `0.2 km`.
- **Broadcasts WebSocket `"refresh"`** whenever any tick changes state, updating all open browser tabs instantly.
- Controlled via the header **`Auto-Sim: ON/OFF`** button (`GET /realtime/status`, `POST /realtime/toggle`).
- *Verified live:* `AMB-101` moved automatically from `(12.978, 77.592)` (`dispatched`) to `(12.97449, 77.58667)` (`en_route`) after `11s`.

### Visual Redesign (`static/index.html`)
- **Typography:** Plus Jakarta Sans + Inter with tabular numerals (`font-variant-numeric: tabular-nums`) on KPIs, ETAs, timers, and scores.
- **Login Page:** Split dark-navy hero layout (high-contrast frosted stage cards with `#7dd3fc` headings beside the glass Sign In / Register card) after fixing washed-out top-left glow contrast.
- **Dashboard Shell:** Deep gradient header with pulsing live dot & frosted action pills, soft ambient gradient canvas, accent-striped KPI cards with hover lift, gradient active tab pills, `430px` map, blurred modal backdrop, and smooth fade/slide animations.

*(For a beginner-friendly, word-by-word explanation of every button, badge, and field with examples, see [CAREPATH_WEBSITE_MANUAL.md](CAREPATH_WEBSITE_MANUAL.md).)*

### Website Tabs Overview

1. **`1 · Reach (Routing)`:** Patient intake, required capability filter, timed bed-hold duration, ambulance selector, interactive 608-hospital Leaflet map (`preferCanvas: true`), traffic-aware ETA polylines, queue-now vs queue-at-arrival cards, capacity freshness badge, manual override reason input, active/rejected transfers panel with **Simulate GPS Step**, **Cancel & Free Bed**, **Reassign**, and **Expire Timed Holds**.
2. **`2 · Wait (Hospital Ops)`:** Hospital-scoped queue & incoming transfer inbox, **Confirm Capacity Now**, **Accept / Decline** (with reason), **Handover**, **Reassess** urgency (`OVERDUE REVIEW` highlight), **Arrived / Start Consult / Discharge**, **Hospital Capability Profile** toggles, **Beds** CRUD (`held` status supported), **Temporary Service Restrictions**, **Specialist Duty Shifts**, and **Export CSV**.
3. **`Ambulance Crew`:** Mobile-friendly fleet cards showing pickup/destination, transfer status, ETA, `"Last GPS update: Xs ago"`, **Ping Simulated GPS (+25%)**, **At Pickup / En Route / Arrived**, and **Confirm Handover**.
4. **`3 · Recover (Alerts)` / `My Recovery`:** Visits list with missed-check-in badges, daily vitals form with presets (`Normal`, `Fever`, `Critical`), inline SVG trend chart, full **Visit Timeline**, **Scheduled Follow-Ups & Missed Check-ins**, **Print Discharge Summary** modal, and **Nurse Alert Center** with nurse assignment, **`Escalate`** (`L1 → L2 → L3`), response notes, resolved toggle, and **Re-route to ER**.
5. **`Patients`:** Searchable directory with visit/alert counts, **Export CSV**, and **New Emergency** pre-fill.
6. **`Audit & FHIR`:** Full **Audit History** table (+ `Export Audit CSV`) and **FHIR R4 Integration** (`Preview Bundle`, `Validate (Dry Run)`, `Push Live` to test FHIR server, sync log history).
7. **`Analytics & Ops`:** Live **Operational Analytics** KPIs (`Avg Accept Time`, `Avg Handover Time`, `Declined / Reassigned`, `Hold Expiries`, `Overrides / Escalations`, `Missed Follow-ups`, `Audit Events`), routing simulation, **FCFS vs Priority** (40,973 visits), **Alert Models** (3 decimals), and **Wait-Time Models** (all 13 models with `CV MAE`, `Test MAE`, `Test RMSE`, and `Test R²`).

---

## 8. Key Backend API Reference

| Area | Endpoints |
|---|---|
| **Auth** | `POST /auth/login`, `POST /auth/register`, `POST /auth/logout`, `GET /auth/me`, `GET /nurses` |
| **Hospitals & Capacity** | `GET /summary`, `GET /hospitals`, `GET /hospitals/{hid}/details`, `POST /hospitals/{hid}/confirm-capacity`, `POST /hospitals/{hid}/capabilities`, `POST /hospitals/{hid}/restrictions`, `DELETE /restrictions/{rid}`, `POST /holds/expire` |
| **Beds & Shifts** | `POST /hospitals/{hid}/beds`, `PATCH /beds/{bid}`, `DELETE /beds/{bid}`, `POST /hospitals/{hid}/specialists`, `PATCH /specialists/{sid}` |
| **Routing & Transfers** | `GET /route`, `POST /emergency`, `POST /emergency/{rid}/reserve`, `GET /active-dispatches`, `POST /queue/{eid}/accept`, `POST /queue/{eid}/reject`, `POST /queue/{eid}/reassign`, `POST /queue/{eid}/handover`, `POST /queue/{eid}/reassess`, `PATCH /queue/{eid}`, `POST /queue/{eid}/cancel`, `GET /hospitals/{hid}/queue` |
| **Ambulances & Crew** | `GET /ambulances`, `POST /ambulances/{aid}/gps`, `POST /ambulances/{aid}/simulate-step`, `POST /ambulances/{aid}/status` |
| **Recovery & Alerts** | `GET /visits`, `GET /visits/{vid}/logs`, `POST /visits/{vid}/discharge`, `GET /followup-tasks`, `POST /recovery-logs`, `GET /alerts`, `POST /alerts/{aid}/assign`, `POST /alerts/{aid}/escalate`, `PATCH /alerts/{aid}` |
| **Audit, Ops & FHIR** | `GET /audit-logs`, `GET /ops-analytics`, `GET /fhir/visit/{vid}/bundle`, `POST /fhir/visit/{vid}/sync`, `GET /fhir/logs`, `GET /export/{patients\|visits\|alerts\|queue\|audit}` |
| **Real-Time & Demo** | `GET /realtime/status`, `POST /realtime/toggle`, `GET /analytics`, `POST /demo/seed-sample`, `POST /demo/reset`, `WS /ws` |

---

## 9. Full-Dataset ML & Benchmark Results (No Sampling, 80/20 Split)

### A. Closed-Loop Routing Simulation (`simulator/simulate.py`)
- **Without queue feedback (nearest only):** `780.7 min`
- **With CarePath queue feedback:** **`19.6 min`** (**`97.5%` faster**)

### B. FCFS vs Urgency-Priority Queue (`ml/benchmark_queue.py`)
All **40,973 `hospital_opd` visits** across 6 counters (1.35× load factor), weighted with full **MIMIC-IV-ED Demo** acuity (`207` valid of `222` stays):

| Urgency | Visits | FCFS (min) | Priority (min) | Change |
|---|---:|---:|---:|---:|
| **1 - Immediate** | 3,500 | 3.03 | **0.61** | **−79.9%** |
| **2 - Emergency** | 19,254 | 3.04 | **1.04** | **−65.8%** |
| 3 - Urgent | 17,811 | 2.87 | 5.27 | +83.6% |
| 4 - Semi-urgent | 408 | 2.84 | 12.53 | +341.2% |
| **All patients** | 40,973 | 2.97 | **2.95** | −0.4% |

### C. Wait-Time Prediction (`ml/train_wait.py` — 5,000 rows, 80/20 time-ordered split, 5-fold CV on train)

| Model | CV MAE (Train) | Test MAE | Test RMSE | Test R² |
|---|---:|---:|---:|---:|
| **SVR** *(saved)* | **27.841** | 29.760 | 44.330 | 0.166 |
| Ridge | 27.895 | **29.607** | 41.949 | **0.253** |
| Linear | 27.917 | 29.610 | **41.946** | **0.253** |
| XGBoost | 27.947 | 29.608 | 42.139 | 0.246 |
| CatBoost | 27.967 | 29.752 | 42.277 | 0.241 |
| GradientBoost | 28.151 | 29.615 | 42.109 | 0.247 |
| RandomForest | 28.282 | 30.224 | 42.763 | 0.224 |
| ExtraTrees | 28.365 | 30.200 | 42.896 | 0.219 |
| LightGBM | 28.402 | 29.797 | 42.286 | 0.241 |
| MLP | 28.594 | 29.735 | 41.957 | **0.253** |
| DecisionTree | 29.523 | 30.040 | 43.628 | 0.192 |
| KNN | 30.362 | 31.837 | 44.400 | 0.163 |
| Mean baseline | 34.019 | 35.253 | 48.578 | −0.002 |

### D. Recovery Alert Detection (`ml/compare_alerts.py` — 23,231 deduplicated rows, stratified 80/20 split)

| Method | Precision | Recall | F1 |
|---|---:|---:|---:|
| Rules only | 0.9958 | 0.5721 | 0.7267 |
| IsolationForest | 0.6619 | 0.7816 | 0.7168 |
| OneClassSVM | 0.5176 | 0.9431 | 0.6684 |
| LocalOutlierFactor | 0.5233 | 0.9408 | 0.6725 |
| **Rules + IsolationForest** *(live)* | **0.6635** | **0.7893** | **0.7210** |

---

## 10. How to Run & Test

### One-Click Start (SQLite, No Docker)
Double-click **`carepath_code_v2\carepath\run.bat`**, or run in Command Prompt:
```cmd
cd /d "d:\RAMYA SREE LAKSHMI\PROJECTS\PERSONAL PROJECTS\CARE PATH\carepath_code_v2\carepath"
C:\Users\ramya\anaconda3\python.exe backend\db.py
C:\Users\ramya\anaconda3\python.exe -m uvicorn main:app --app-dir backend --reload
```

### Optional Environment Variables
- `DATABASE_URL=postgresql://carepath:carepath@127.0.0.1:5432/carepath` — switch to PostgreSQL + PostGIS (requires WSL 2 / Docker Desktop on Windows Home).
- `TOMTOM_API_KEY=...` — enable live traffic routing instead of OSRM + time-of-day heuristic.
- `FHIR_BASE_URL=https://hapi.fhir.org/baseR4` — default target server for live FHIR R4 bundle pushes.

### Automated Tests & ML Scripts
```cmd
C:\Users\ramya\anaconda3\python.exe tests\test_carepath.py
C:\Users\ramya\anaconda3\python.exe simulator\simulate.py
C:\Users\ramya\anaconda3\python.exe ml\compare_alerts.py
C:\Users\ramya\anaconda3\python.exe ml\benchmark_queue.py
C:\Users\ramya\anaconda3\python.exe ml\train_wait.py
```

**Latest automated test result:** **`Ran 5 tests in 20.717s — OK`**, covering:
1. Public summary, ML analytics, operational analytics & missed follow-ups
2. Hospital-scoped staff RBAC (`staff` blocked `403` from `staff2`'s hospital)
3. Capabilities toggle & service restriction diversion
4. Full flow: manual override validation (`400`), ambulance assignment, simulated GPS, hospital reject → reassign, accept, urgency reassessment, handover, consult, discharge, Day 1–3 follow-up tasks, visit timeline, High alert → assign `nurse2` → escalate `L2`, FHIR R4 bundle & dry-run sync, audit log & CSV export
5. **Multi-threaded last-bed race condition protection (`[200, 409]`)**

---

## 11. Prototype Limitations & Safety Notes
- Beds, capabilities, restrictions, specialist shifts, home recovery logs, and ambulance GPS telemetry are **simulated** for demonstration.
- When `TOMTOM_API_KEY` is unset, travel times use OSRM road duration multiplied by a Bengaluru time-of-day heuristic (explicitly labeled).
- Urgency thresholds, aging timers, and alert limits are proposed defaults only and must be reviewed by a licensed clinician. CarePath supports staff decisions and does not diagnose or replace doctors.
- Default demo passwords are for local prototype testing only — do not enter real patient data.
