# CarePath — Closed-Loop Emergency Routing, Wait Prediction & Recovery Platform

CarePath connects three stages of emergency care through one central database:
1. **Reach** — Filters hospitals with a free bed + on-duty specialist, scores transparently (travel time, free beds, queue load), plots the OSRM driving route, and tracks live ambulances en route.
2. **Wait** — Adds incoming ambulances to the urgency-ordered queue before arrival, predicts wait times with an MLP model using live bed occupancy, and supports live bed & specialist shift management.
3. **Recover** — Logs daily post-discharge vitals, checks them with **Safety Rules + IsolationForest**, notifies nurses with trend charts & printable discharge summaries, and lets nurses re-route patients directly back into Stage 1 with visit history attached.

## Quick Start (Windows, No Docker Needed — SQLite)
Double-click **`run.bat`**, or run in a terminal:
```bash
pip install -r requirements.txt
python backend/db.py
python -m uvicorn main:app --app-dir backend --reload
```
Open **http://127.0.0.1:8000**.

## Running with PostgreSQL / PostGIS (Docker)
Once WSL 2 / Virtual Machine Platform is enabled on Windows:
```cmd
docker compose up -d
set DATABASE_URL=postgresql://carepath:carepath@127.0.0.1:5432/carepath
python backend\db.py
python -m uvicorn main:app --app-dir backend --reload
```
CarePath automatically uses PostgreSQL/PostGIS whenever `DATABASE_URL` starts with `postgresql://`, and falls back to SQLite (`data/carepath.db`) otherwise.

## Demo Login Accounts (Prototype Only)
| Role | Username | Password | Access |
|---|---|---|---|
| Admin | `admin` | `admin123` | All stages, demo reset, analytics |
| Dispatcher | `dispatch` | `dispatch123` | Stage 1 Reach, ambulance tracker, patients |
| Hospital Staff | `staff` | `staff123` | Stage 2 Queue, beds, specialist shifts, discharge |
| Care Nurse | `nurse` | `nurse123` | Stage 3 Alerts, vitals, re-route to ER |
| Patient | `patient` | `patient123` | Own visits, follow-up plan & daily vitals |

*(Do not use default passwords or enter real patient data — this is a prototype built on simulated beds, specialists, and recovery records.)*

## ML & Benchmark Scripts
```cmd
python ml\train_wait.py        # Trains 13 wait-time models -> ml\wait_results.csv, ml\wait_model.pkl
python ml\compare_alerts.py    # Leave-one-patient-out alert benchmark -> ml\alert_results.csv
python ml\benchmark_queue.py   # FCFS vs urgency-priority replay -> ml\queue_results.csv, ml\mimic_summary.json
python simulator\simulate.py   # Queue-feedback routing simulation (780.7 min -> 19.6 min)
```

### Key Evaluation Results (Full Datasets, 80/20 Split)
- **Hospital directory:** **608 unique Bengaluru hospitals** (4,574 beds, 1,824 specialists, 6 ambulances, 8 demo accounts — zero sampling; 7 exact duplicate entries dropped).
- **Queue-feedback routing simulation:** `780.7 min` (without feedback) → **`19.6 min`** (with feedback), **97.5% faster**.
- **FCFS vs Urgency-Priority queue** (ALL **40,973** `hospital_opd` visits across 6 counters, weighted with full MIMIC-IV-ED Demo acuity):
  - Immediate (Acuity 1, 3,500 visits): `3.03 min` → **`0.61 min`** (**−79.9%**)
  - Emergency (Acuity 2, 19,254 visits): `3.04 min` → **`1.04 min`** (**−65.8%**)
  - All patients (40,973 visits): `2.97 min` → **`2.95 min`** (−0.4%)
- **Wait-time prediction** (full 5,000 rows, **80/20 time-ordered split**, 5-fold CV on train): Best CV model is **SVR** (`cv_MAE=27.841`, `test_MAE=29.760`, `test_RMSE=44.330`, `test_R2=0.166`). Runner-up **Ridge** achieved `cv_MAE=27.895`, `test_MAE=29.607`, `test_RMSE=41.949`, `test_R2=0.253`.
- **Recovery alerts** (full 23,231 deduplicated readings, **stratified 80/20 split** — 18,584 train / 4,647 test): **Rules + IsolationForest** raises recall from `0.57` (Rules only) to **`0.79`** (`precision=0.66`, `F1=0.72`).

## Running Automated Tests
With the server running at `http://127.0.0.1:8000`:
```bash
python tests/test_carepath.py
```

## Datasets
- Hospital locations: Government of India National Hospital Directory (all 608 unique Bengaluru hospitals with valid coordinates)
- Wait times: `Hospital Wait  TIme Data.csv` (synthetic)
- Queue benchmark: `smart_queue_dataset.csv` (`hospital_opd`, synthetic) + `mimic-iv-ed-demo-2.2` (222 real de-identified ED stays)
- Recovery vitals: `patient_readings_with_scenarios_updated_v6.csv` (simulated ICU scenarios)
- Roads & ETA: OpenStreetMap + public OSRM demo server (with straight-line fallback)

*(Check each dataset's license/terms before making a public repository. For demo video recording, install Playwright separately: `pip install playwright && playwright install chromium`, then run `python scripts/record_demo.py`.)*
