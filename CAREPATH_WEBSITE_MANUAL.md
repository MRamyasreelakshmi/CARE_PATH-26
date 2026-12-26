# CarePath Website Manual — Every Tab, Every Word & How to Use It (With Examples)

**Website URL:** `http://127.0.0.1:8000`  
**Who this manual is for:** Anyone opening CarePath for the first time — students, teachers, reviewers, dispatchers, hospital staff, nurses, ambulance crews, or patients. No coding background required.

---

## Quick Map of the Whole Website

When you open CarePath and sign in, the website is organized into **7 tabs** (each user role only sees the tabs relevant to their job):

1. **`1 · Reach (Routing)`** — Pick an emergency pickup point, find the best hospital, assign an ambulance, and hold a bed.
2. **`2 · Wait (Hospital Ops)`** — Accept or decline incoming transfers, manage the priority queue, beds, specialist shifts, capabilities, and temporary closures.
3. **`Ambulance Crew`** — Mobile-friendly screen for ambulance crews to send GPS updates, update trip status, and confirm handover.
4. **`3 · Recover (Alerts)`** *(called **`My Recovery`** for patients)* — Track visits, log daily vitals, view trend charts, read visit timelines, check scheduled follow-ups, respond to/escalate alerts, print discharge summaries, and re-route patients back to the ER.
5. **`Patients`** — Search all patients, see visit/alert counts, export CSV, or start a new emergency for a returning patient.
6. **`Audit & FHIR`** — View every tracked operational change and preview/validate/push **FHIR R4** medical record bundles.
7. **`Analytics & Ops`** — Live operational KPIs plus all ML model benchmarks and queue simulations.

---

## Screen 0: Login & Registration Page

When you are signed out, you see two sides:

### Left Panel (Overview Hero)
- **`608 Bengaluru Hospitals · Live Sync Ready`** — Shows how many real Bengaluru hospitals are loaded in the database. The green dot means live WebSocket sync is supported.
- **`One closed-loop command center for emergency care.`** — Tagline explaining that CarePath links routing, hospital wait queues, and post-discharge recovery together.
- **`1 · Reach`** — Summary card for Stage 1 (routing, ETA, queue-at-arrival, timed bed holds, last-bed protection).
- **`2 · Wait & Crew`** — Summary card for Stage 2 (accept/decline transfers, GPS telemetry, handover, overdue review).
- **`3 · Recover & Audit`** — Summary card for Stage 3 (safety rules + IsolationForest alerts, escalation, Day 1–3 follow-ups, FHIR export).

### Right Panel (Sign In / Register Card)
| Label / Button | Meaning | How to Use / Example |
|---|---|---|
| **`Sign In`** | Switch to login form | Default mode. |
| **`Register Patient`** | Switch to new-patient sign-up form | Use if a brand-new patient wants their own login. |
| **`Username`** | Your login name (case-insensitive) | Example: `admin` |
| **`Password`** | Secret password for the account | Example: `admin123` |
| **`Sign In`** (blue button) | Logs you in | If wrong, red box shows: `Invalid username or password.` |
| **`Quick Demo Accounts (prototype):`** | 1-click sign-in buttons for testing | Just click any card — no typing needed! |

#### All 8 Quick Demo Buttons
| Button Label | What It Does | Landing Tab |
|---|---|---|
| **`Admin`** (`All stages, audit & FHIR · admin`) | Full system access across all 608 hospitals | `1 · Reach (Routing)` |
| **`Dispatcher`** (`Stage 1 · Routing & crew · dispatch`) | Routes emergencies, assigns/cancels ambulances | `1 · Reach (Routing)` |
| **`Hospital #1 Staff`** (`Scoped to Hospital #1 · staff`) | Manages **only** Hospital #1's queue, beds, shifts & transfers | `2 · Wait (Hospital Ops)` |
| **`Hospital #2 Staff`** (`Scoped to Hospital #2 · staff2`) | Manages **only** Hospital #2 (cannot edit Hospital #1) | `2 · Wait (Hospital Ops)` |
| **`Ambulance Crew`** (`Mobile GPS & handover · crew`) | Views fleet, pings GPS, updates trip status, confirms handover | `Ambulance Crew` |
| **`Recovery Nurse`** (`Alerts & escalation · nurse`) | Reviews alerts, logs vitals, escalates & re-routes to ER | `3 · Recover (Alerts)` |
| **`Charge Nurse`** (`Level 2/3 escalation · nurse2`) | Escalation target nurse for urgent alerts | `3 · Recover (Alerts)` |
| **`Patient`** (`My Recovery only · patient`) | Demo patient **Kavitha Iyer** — sees only her own visit & vitals | `My Recovery` |

#### Register Patient Form (when you click `Register Patient`)
- **`Full Name`** *(required)* — e.g. `Ravi Kumar`
- **`Username`** *(required, 3–40 chars)* — e.g. `ravi_k`
- **`Password`** *(required, 4–100 chars)* — e.g. `mypass123`
- **`Age`** *(optional, 0–120)* — e.g. `42`
- **`Sex`** — `F` (Female), `M` (Male), `O` (Other)
- **`Phone`** *(optional)* — e.g. `98450-99999`
- **`Create Patient Account`** — Creates both a patient record and a login account, then opens **`My Recovery`**. *(If username exists, shows `Username already exists.`)*

---

## Shared Header Bar & KPI Strip (Visible on Every Tab)

### Header Bar (Top Dark Strip)
| Element | Exact Meaning | Example |
|---|---|---|
| **`C+ CarePath`** | Brand logo & subtitle (`Hospital Coordination · Ambulance Ops · Smart Routing · Recovery & Audit`) | Always visible |
| **Green / Amber Dot Pill** | Shows live WebSocket sync, who you are, role, assigned hospital (for staff), and database type. **Green pulsing dot** = connected live. **Amber dot** = reconnecting. | `System Administrator · admin · SQLite` or `Hospital Desk Staff · staff (H#274) · SQLite` |
| **`Auto-Sim: ON` / `OFF`** *(Admin, Dispatcher, Crew)* | Controls the **10-second background engine** that automatically moves dispatched ambulances along their routes, expires timed bed holds, and marks missed follow-ups. | Click to pause simulation during a presentation so markers stay still. |
| **`Alerts: ON` / `OFF`** *(Admin, Nurse)* | Plays a gentle chime + browser popup notification whenever a **new High alert** arrives. | Keep `ON` during nurse monitoring. |
| **`Load Demo`** *(Admin only)* | Resets database to all 608 hospitals and loads the 3-patient demo (**Arjun Rao**, **Meera Nair**, **Kavitha Iyer**). | Click anytime to start a fresh demo. |
| **`Reset DB`** *(Admin only)* | Wipes all patients/visits/alerts and restores a blank 608-hospital database. | Use to test completely from zero. |
| **`Sign Out`** | Logs you out and returns to the Login screen. | Use to switch roles. |

### KPI Summary Cards (Row Below Header)
| Card Label | What the Number Means | Subtext Example |
|---|---|---|
| **`FREE BEDS`** *(green top border)* | Beds currently empty and ready across all 608 hospitals | `of 4574 (608 hospitals)` |
| **`PENDING TRANSFERS`** *(amber border)* | Incoming requests waiting for a hospital to click **Accept** or **Decline** | `1 active queue` |
| **`OPEN VISITS`** *(blue border)* | Patients currently in consultation / admitted (not yet discharged) | `1 follow-up plans` |
| **`MISSED CHECK-INS`** *(amber when > 0)* | Scheduled Day 1–3 home recovery readings that passed their due time without being logged | `Scheduled follow-ups` |
| **`OPEN ALERTS`** *(red when > 0)* | Recovery alerts not yet answered by a nurse | `1 high severity` |

*(Note: Toast notifications pop up in the **bottom-right corner** for 4.5 seconds — **Teal** = success, **Red** = error/High alert, **Amber** = warning/restriction, **Dark Slate** = info.)*

---

## Tab 1: `1 · Reach (Routing)`

**Who can use it:** `admin`, `dispatcher`, `nurse`

### Left Card 1: `Emergency Dispatch Request`
| Field / Control | Meaning | Example |
|---|---|---|
| **`Patient Name`** | Name of the patient needing care *(if blank, saves as `Unnamed Emergency Patient`)* | `Priya Sharma` |
| **`Returning Patient ID (blank if new)`** | Enter a number **only** if this patient already visited CarePath. Leave blank for a brand-new patient. *(Unknown ID gives a friendly `404` error.)* | Leave blank for new, or `3` for Kavitha Iyer |
| **`Age`** | Patient age in years *(optional, 0–120)* | `54` |
| **`Urgency`** | Clinical priority from `1` (most critical) to `5` (least urgent):<br>• `1 · Immediate` — life-threatening right now (e.g. cardiac arrest)<br>• `2 · Emergency` — very urgent (e.g. chest pain, stroke)<br>• `3 · Urgent` — serious but stable<br>• `4 · Semi-urgent` — can safely wait longer<br>• `5 · Non-urgent` — minor issue | `2 · Emergency` |
| **`Bed Type`** | Kind of bed required: `ICU` (Intensive Care Unit), `General`, or `Emergency` | `ICU` |
| **`Speciality`** | Required doctor on duty *right now*: `Cardiology`, `Neurology`, `Orthopedics`, `General` | `Cardiology` |
| **`Required Capability`** | Extra facility requirement: `Any capability`, `ICU`, `Trauma`, `Stroke`, `Cardiac Cath Lab`, `Ventilator`, `CT/MRI`, `Pediatrics`, `24x7 ER` | `Cardiac Cath Lab` (or leave `Any capability`) |
| **`Timed Bed Hold`** | How long the bed stays locked (`held`) while waiting for the hospital to accept: `5`, `10`, `15`, or `30 minutes` | `10 minutes` |
| **`Assign Available Ambulance`** | Optional vehicle from the CarePath fleet (`AMB-101`–`AMB-106`) currently on standby | `AMB-102 — Team Beta (Deepak / Sneha)` |
| **`Find Best Hospitals`** | Filters out hospitals lacking the bed, specialist, capability, or having an active closure, then scores and ranks the best matches | Click after filling the form! |
| **`Use My Location`** | Asks your browser for GPS to move the red pickup pin automatically | Use on a phone or laptop with location allowed |
| **`Expire Timed Holds`** | Immediately checks for and releases any bed holds whose timer reached `0` | Handy during a live demo |

### Left Card 2: `Eligible Hospitals for <Name> (ID #<id>)` *(appears after clicking `Find Best Hospitals`)*
- **`Visit history (n): ...`** — Appears automatically for returning patients so dispatchers know where they were treated before.
- **Score Box (e.g. `0.91`)** — Transparent score out of `1.00`:
  - **50%** shorter traffic-adjusted travel time
  - **30%** more free beds of the requested type
  - **20%** shorter predicted queue **when the ambulance arrives**
- **`Best Match` badge** — Shown on `#1`.
- **`Cap: fresh` / `Cap: aging` / `Cap: stale`** — **Capacity freshness**:
  - `fresh` (green) = confirmed within the last 15 minutes
  - `aging` (amber) = confirmed 15–60 minutes ago
  - `stale` (red) = older than 60 minutes (staff should click **Confirm Capacity Now**!)
- **`ETA ~18m + Wait ~22m = ~40m · Queue now 2 → ~1 at arrival`** — Shows driving time, ML wait time, total time to treatment, current queue, and estimated queue remaining by the time the ambulance arrives.
- **Reason pills (teal)** — Explains *why* this hospital matched (free beds, specialist on duty, distance, route source like `osrm+sim-traffic(moderate)`, occupancy %, freshness).
- **`Manual override reason (required if not #1)…`** — Appears on `#2`–`#5` cards. If you pick a lower-ranked hospital, you **must** type why (e.g. `Patient's cardiologist is here`). Blank = blocked with HTTP `400`.
- **`Hold Bed (10m) & Dispatch`** — Atomically locks one matching bed (two dispatchers racing for the exact last bed cannot both succeed!), assigns the ambulance, adds the patient to the queue, and starts the hold countdown.
- **`Preview Route` / `Route Shown`** — Draws that hospital's driving route line on the map.

### Left Card 3: `Active Transfers & Dispatches (n)` *(appears when ambulances are en route or declined)*
- **`🚑 AMB-101 · Arjun Rao`** — Assigned vehicle callsign & patient name.
- **`→ Abhishek Nethradhama · ICU #1`** — Destination hospital & held/reserved bed.
- **`Last GPS update: 8s ago`** — Seconds since the most recent location update.
- **Status Badge:**
  - `pending acceptance` (purple) — waiting for hospital staff to Accept or Decline
  - `accepted` (green) — hospital confirmed the bed
  - `rejected` (red) — hospital declined (card turns light red and shows `Declined: <reason>`)
- **`Hold: 9m 14s`** — Live countdown until an unaccepted bed hold auto-releases.
- **`Simulate GPS Step`** — Moves the ambulance 25% closer along its road route and updates ETA immediately.
- **`Cancel & Free Bed`** — Cancels the dispatch, releases the held/reserved bed back to `free`, and frees the ambulance.
- **`Reassign to hospital…` + `Reassign reason…` + `Reassign`** — Moves a declined or diverted transfer to a new hospital with a fresh bed hold (e.g. pick another hospital, type `Original hospital declined`, click **`Reassign`**).

### Right Card: `Live Bengaluru Hospital Map`
- **`All specialities` filter dropdown** — Show only hospitals with a specific specialist on duty right now (e.g. `Neurology on duty`).
- **`Free only` checkbox** — Hide full hospitals.
- **Marker Colors:**
  - **Blue (big)** = `#1 Best Match` recommended hospital
  - **Teal (medium)** = other recommended matches (`#2`–`#5`)
  - **Green** = beds free
  - **Amber** = occupancy `≥ 70%`
  - **Purple** = hospital has an active temporary restriction
  - **Gray** = full (`0` free beds)
  - **Red pin** = emergency pickup point (**click anywhere on the map to move it!**)
  - **`🚑`** = active ambulance moving along its route
- Hover over any dot to see a tooltip with hospital name, free beds, queue count, freshness, and restriction status.

> **Example — Dispatching a new cardiac emergency:**
> 1. Enter `Patient Name`: `Vikram Joshi`, `Age`: `61`, `Urgency`: `2 · Emergency`, `Bed Type`: `ICU`, `Speciality`: `Cardiology`, `Timed Bed Hold`: `10 minutes`.
> 2. Pick `AMB-102` in **`Assign Available Ambulance`**.
> 3. Click **`Find Best Hospitals`**.
> 4. Click **`Hold Bed (10m) & Dispatch`** on **`#1 Best Match`**.
> 5. Watch `AMB-102` appear under **`Active Transfers & Dispatches`** and automatically move toward the hospital every 10 seconds!

---

## Tab 2: `2 · Wait (Hospital Ops)`

**Who can use it:** `admin` (all 608 hospitals) and `staff` / `staff2` (**only their assigned hospital**).

### Top Card: `Hospital Coordination, Queue & Capacity`
- **Hospital dropdown** — Admin can pick any of the 608 hospitals; `staff` accounts are locked to their own hospital (e.g. `Your staff login is scoped to Hospital #274.`).
- **`Confirm Capacity Now`** — Stamps the current time as the last verified bed/specialist check, turning the freshness pill green (`Capacity fresh (0m ago)`).
- **`Export CSV`** — Downloads `carepath_queue.csv`.
- **Summary badges:** `Free: X/Y`, `Occupancy: Z%`, `Capacity fresh/aging/stale (Nm ago)`.

### Card 2: `Incoming Transfers & Priority Queue`
| Column | Meaning |
|---|---|
| **`Patient / Amb`** | Patient name, bed type (`ICU`/`General`/`Emergency`), and assigned ambulance callsign |
| **`Urgency & Aging`** | Urgency badge (`1–5`), how many minutes waited so far, and red **`OVERDUE REVIEW`** flag when wait crosses the threshold (`U1 ≥ 5m`, `U2 ≥ 15m`, `U3 ≥ 45m`, `U4 ≥ 90m`, `U5 ≥ 120m`) |
| **`Transfer / Hold`** | `pending acceptance` / `accepted` / `rejected` badge + remaining hold timer |
| **`Status`** | `incoming` (en route), `waiting` (arrived), `consulting` (with doctor) + `Handover ✓` once confirmed |
| **`Wait`** | Predicted wait time from the trained ML model (`SVR`) using live occupancy & on-duty staff (shows `In care` during consultation) |
| **`Actions`** | Buttons described below |

#### Every Row Button Explained
- **`Accept`** *(pending transfers)* — Hospital confirms it can receive the patient; bed switches from `held` → `reserved`.
- **`Decline reason` box + `Decline`** *(pending transfers)* — Hospital declines (e.g. `Cath lab busy`); bed is freed back to `free` so the dispatcher can reassign.
- **`Handover`** — Records that ER staff formally took responsibility from the ambulance crew, and frees the ambulance back to `available`.
- **`Reassess`** — Opens two quick prompts to change urgency (`1–5`) and record the clinical reason (e.g. `BP dropping`). Logged to timeline and audit history.
- **`Arrived`** — Marks an `incoming` patient as physically present (`waiting`).
- **`Start Consult`** — Marks bed `occupied`, creates a **`Visit #<id>`** record, and switches status to `consulting`.
- **`Discharge #<id>`** — Frees the bed, completes the visit, and creates **3 scheduled daily follow-up tasks** (Day 1, Day 2, Day 3).

### Bottom Left Card: `Beds & Capabilities`
- **`+ Add Bed`** — Choose `ICU`, `General`, or `Emergency` and click to add a new free bed.
- **`Hospital Capability Profile`** — Click pills (`ICU`, `Trauma`, `Stroke`, `Cardiac Cath Lab`, `Ventilator`, `CT/MRI`, `Pediatrics`, `24x7 ER`) to toggle them on (`✓` teal) or off.
- **Bed Tiles Grid** — Color-coded: **Green** `free`, **Purple** `held`, **Amber** `reserved`, **Red** `occupied`, **Gray** `maintenance`. Change any tile's status dropdown, or click **`×`** to delete an empty/maintenance bed *(blocked for held, reserved, or occupied beds)*.

### Bottom Right Card: `Temporary Service Restrictions` & `Specialist Duty Shifts`
- **`Temporary Service Restrictions`:** Choose **`Unit`** (`ALL`, `ICU`, `General`, `Emergency`, `Cardiology`, `Neurology`, `Orthopedics`), **`Status`** (`closed`, `full`, `restricted`), **`Duration (hours)`**, and **`Reason`** (e.g. `Ventilator maintenance`), then click **`Activate Restriction`**. Routing immediately stops sending matching emergencies to this hospital! Click **`Lift`** when reopened.
- **`Specialist Duty Shifts`:** Shows each speciality with `On` (teal) or `Off` (gray) based on the current hour. Edit start (`0–23`) and end (`1–24`) hours (overnight shifts like `20–8` work!) and click **`Save`**, or add a new shift with **`+ Shift`**.

> **Example — Declining a transfer when a unit is down:**
> 1. Sign in as **`Hospital #1 Staff`**.
> 2. Under **Incoming Transfers**, type `ICU ventilator full` in `Decline reason` and click **`Decline`** on Arjun Rao.
> 3. Under **Temporary Service Restrictions**, pick `ICU` + `full` + `4` hours + `All ventilators occupied` and click **`Activate Restriction`**.
> 4. Routing now automatically skips Hospital #1 for ICU emergencies until you click **`Lift`**.

---

## Tab 3: `Ambulance Crew`

**Who can use it:** `crew` (only tab they see!), `admin`, `dispatcher`

Each card represents one fleet ambulance (`AMB-101`–`AMB-106`):
- **Header:** Callsign (`🚑 AMB-101`), crew names (`Team Alpha (Ramesh / Kiran)`), status badge (`available`, `dispatched`, `at pickup`, `en route`, `arrived`).
- **GPS line:** Current latitude/longitude and **`Last update: Xs ago`**.
- When **standby:** Shows `Standby — ready for dispatch.`
- When **assigned to a patient:**
  - **`Patient: <name> → <hospital_name>`**
  - **`Transfer: <status> · ETA ~<m> min (<km> km, <source>)`**
  - **`Ping Simulated GPS (+25%)`** — Jumps the ambulance 25% closer along the real road route and updates ETA.
  - **`At Pickup` / `En Route` / `Arrived`** — Updates trip milestone status (`Arrived` also moves the patient to `waiting` in the hospital queue).
  - **`Confirm Handover`** — Confirms crew handed the patient to ER staff and sets the ambulance back to **`available`**.

> **Example:** Sign in as **`Ambulance Crew`**, click **`Ping Simulated GPS (+25%)`** twice on `AMB-101`, watch the ETA shrink, then click **`Arrived`** and **`Confirm Handover`**.

---

## Tab 4: `3 · Recover (Alerts)` *(and `My Recovery` for Patients)*

**Who can use it:** `admin`, `nurse`, `nurse2`, and `patient` (sees only their own visits, trend, follow-ups, alerts, and printable summary — cannot discharge, assign/escalate alerts, export CSVs, or re-route).

### Top Left Card: `Visits & Follow-Up Plans` *(called `My Visits & Follow-Up` for patients)*
- **`Export CSV`** *(hidden for patients)* — Downloads `carepath_visits.csv`.
- Click any row to highlight it and load its **Recovery Trend** chart and **Visit Timeline**.
- Badges: `Discharged` (green), `Open` (teal), `<n> missed` (amber = missed follow-up check-in).
- **`Discharge`** *(Admin/Staff only, on open visits)* — Discharges and starts the 3-day follow-up plan.
- **`Print Discharge Summary`** — Opens the printable summary modal (see below).

### Top Right Card: `Log Daily Recovery Reading`
- **`Visit ID`** — Auto-filled when you click a visit on the left. *(Must be a discharged visit with a follow-up plan.)*
- **`Temp (°F)`** — Valid `90–110` (High alert if **`> 103`**).
- **`Pulse (bpm)`** — Valid `20–250` (High alert if **`> 120`**).
- **`SpO2 (%)`** — Oxygen saturation, valid `50–100` (High alert if **`< 90`**).
- **`Mobility`** — `normal`, `limited`, or `bedbound`.
- **`Pain Score: X/10`** — Slider `0` (no pain) to `10` (worst pain; Medium alert if **`≥ 8`**).
- **Quick Presets** (fill the boxes so you can test fast — still click **`Save Reading & Check`** to submit!):
  - **`Normal`** → `98.4°F`, `76 bpm`, `98% SpO2`, pain `1`, `normal`
  - **`Fever`** → `101.5°F`, `108 bpm`, `94% SpO2`, pain `8`, `limited` (triggers **Medium alert**)
  - **`Critical`** → `103.8°F`, `128 bpm`, `87% SpO2`, pain `9`, `bedbound` (triggers **High alert**)
- **`Save Reading & Check`** — Saves the log, marks the next pending/missed follow-up task as `completed`, runs **Safety Rules + IsolationForest**, and raises an alert if abnormal.

### Middle Row (shown when a visit is selected)
- **`Recovery Trend — <Patient>` (SVG Chart):** Plots **Temp (°F)** (red), **SpO2 (%)** (blue), and **Pulse (bpm)** (teal) across all logged days. A **red ring** marks any reading that triggered an alert. Hover over a dot to inspect exact values.
- **`Visit Timeline (Dispatch → Recovery)`:** Chronological history of every step (`dispatched`, `accepted`/`rejected`, `reassigned`, `handover`, `consultation started`, `discharged`, `vitals logged`, `alert high/medium`, `alert assigned`, `alert escalated`, `alert responded`) with who did it and when.

### Card 4: `Scheduled Follow-Ups & Missed Check-ins`
- Shows colored pills for each scheduled check-in:
  - **Green (`COMPLETED`)** — Reading logged.
  - **Blue (`PENDING`)** — Upcoming check-in.
  - **Red (`MISSED`)** — Past due time with no reading logged (in the demo, **Kavitha Iyer · Day 2** starts as `MISSED`).

### Bottom Card: `Nurse Alert Center (Assignment & Escalation)` *(called `My Alerts` for patients)*
- **`Export CSV`** *(staff)* — Downloads `carepath_alerts.csv`.
- **`Show resolved`** checkbox — Toggle to view previously answered alerts too.
- **Alert Badges:**
  - `High Alert` (red) / `Medium Alert` (amber)
  - **`L1`** (gray, initial nurse) / **`L2 Charge Nurse`** (purple) / **`L3 Physician`** (purple)
- Shows trigger reason, **`Assigned: <username>`**, and **`SLA: <due time>`** (`+15 min` for High, `+60 min` for Medium).
- **Nurse/Admin Controls on Open Alerts:**
  - **`Assign nurse…`** dropdown — Assign ownership to `Recovery Nurse Priya`, `Charge Nurse Rohan`, or `System Administrator`.
  - **`Escalate`** — Bumps alert up one level (`L1 → L2 → L3`) and records timestamp + audit log.
  - **`Nurse note…` + `Save Note`** — Records action taken and marks alert resolved.
  - **`Re-route to ER`** — Jumps straight to **`1 · Reach (Routing)`** with the patient's `ID` and `Name` pre-filled so they return with their full visit history attached!

### Printable Modal: `CarePath Discharge & Recovery Summary`
Opens when you click **`Print Discharge Summary`**:
- Shows hospital, Visit ID, patient info, arrival/consultation/discharge times, phone, **Follow-Up Instructions**, **Vitals Trend** SVG chart, **Full Visit Timeline**, full readings table, and prototype disclaimer.
- Click **`Print / Save PDF`** to open your browser's print dialog (headers, buttons, and background tabs automatically hide when printing!).

> **Example — Testing an alert escalation & re-route:**
> 1. Sign in as **`Recovery Nurse`**.
> 2. On **Kavitha Iyer's High Alert**, change `Assign nurse…` to **`Charge Nurse Rohan`**.
> 3. Click **`Escalate`** — badge updates to **`L2 Charge Nurse`**.
> 4. Click **`Re-route to ER`** → lands on `Reach` with Patient `#3 Kavitha Iyer` pre-filled → click **`Find Best Hospitals`** to see her previous visit history attached!

---

## Tab 5: `Patients`

**Who can use it:** `admin`, `dispatcher`, `staff`, `nurse` *(hidden for `patient`)*

- **`Search name, ID, phone…`** — Filters the table instantly as you type. *(Example: type `Kavitha` or `99002`.)*
- **`Export CSV`** — Downloads `carepath_patients.csv`.
- **Columns:** `ID`, `Name`, `Age/Sex`, `Phone`, `Visits` (`1 (0 open)` = 1 total, 0 currently admitted), `Alerts` (`1 open` red or `None` green), `Action`.
- **`New Emergency`** *(Admin, Dispatcher, Nurse)* — Sends the returning patient directly to **`1 · Reach (Routing)`** with their ID and name pre-filled.

---

## Tab 6: `Audit & FHIR`

**Who can use it:** `admin`, `dispatcher`, `staff`, `nurse`

### Top Card: `FHIR R4 Hospital System Integration` *(Admin, Staff, Nurse)*
**FHIR R4** is the global standard format hospitals use to exchange electronic health records.
- **Visit dropdown** — Pick any visit (e.g. `Visit #2 — Kavitha Iyer`).
- **`Optional FHIR server URL (blank = dry run)`** — Leave blank for safe local testing, or paste a public test server like `https://hapi.fhir.org/baseR4`.
- **`Preview Bundle`** — Shows the generated JSON transaction Bundle containing `Patient`, `Encounter`, and LOINC `Observation` records (`8310-5` Body temp, `8867-4` Heart rate, `59408-5` SpO2).
- **`Validate (Dry Run)`** — Safely validates the bundle locally and logs it in the sync history table without leaving your computer.
- **`Push Live`** *(enabled when URL is entered)* — Actually POSTs the bundle to the entered FHIR test server and logs the HTTP status code.

### Bottom Card: `Audit History (n)`
An accountability trail of every sensitive action (`bed_hold_created`, `bed_status_changed`, `transfer_accepted`, `transfer_rejected`, `transfer_reassigned`, `routing_override`, `handover_confirmed`, `urgency_reassessed`, `alert_assigned`, `alert_escalated`, `alert_responded`, `restriction_added`, `capacity_confirmed`, `bed_hold_expired`, `fhir_sync`).
- **`Export Audit CSV`** — Downloads `carepath_audit.csv`.
- *(Note: Hospital `staff` only see audit events for their own hospital plus global entries; `admin` sees everything.)*

> **Example:** Click **`Preview Bundle`** on `Visit #2 — Kavitha Iyer`, then click **`Validate (Dry Run)`** — verify the JSON shows `resourceType: "Bundle"` and a new row appears in both the FHIR sync table and `Audit History`!

---

## Tab 7: `Analytics & Ops`

**Who can use it:** `admin`, `dispatcher`, `staff`, `nurse`

### Card 1: `Operational Analytics (Live DB)`
Real-time metrics computed directly from your database:
- **`AVG ACCEPT TIME`** — Average minutes from dispatch to hospital `Accept`.
- **`AVG HANDOVER TIME`** — Average minutes from dispatch to confirmed `Handover`.
- **`DECLINED / REASSIGNED`** — Count of rejected transfers vs reassigned transfers (plus `hold expiries` below).
- **`OVERRIDES / ESCALATIONS`** — Manual dispatcher overrides vs alerts escalated to L2/L3 (plus `active restrictions`).
- **`MISSED FOLLOW-UPS`** — Overdue daily recovery check-ins (plus total `audit events`).

### Card 2: `Closed-Loop Routing Simulation Impact`
Compares 30 simulated emergency runs (300 patients each):
- **`WITHOUT Queue Feedback`:** **`780.7 min`** average time to treatment (everyone crowds the nearest hospital).
- **`WITH CarePath Feedback`:** **`19.6 min`** (**`97.5% faster`** — ambulances spread out using queue load).

### Card 3: `FCFS vs Urgency-Priority Queue (40,973 visits)`
Replays **all 40,973** hospital outpatient visits across 6 counters (weighted with real MIMIC-IV-ED Demo acuity):
- **FCFS (First-Come, First-Served):** Patients wait strictly in arrival order — critical cases wait `~3.03 min`.
- **Priority (CarePath):** Most urgent served first — **`1 - Immediate` drops to `0.61 min` (−79.9%)**, **`2 - Emergency` drops to `1.04 min` (−65.8%)**, while overall average improves slightly (`2.97 → 2.95 min`).

### Card 4: `Recovery Alert Models (80/20 split)`
Evaluation across 23,231 deduplicated readings (`4,647` held-out test rows):
- **`Rules only`:** High precision (`0.996`) — almost zero false alarms — but misses many abnormal cases (`recall 0.572`).
- **`Rules + IsolationForest` *(used live)*:** Catches far more real deteriorations (**`recall 0.789`**, `precision 0.664`, `F1 0.721`).

### Card 5: `Wait-Time Prediction Models (13 — Full 5,000 rows, 80/20 Split + 5-Fold CV)`
| Column | Plain-English Meaning |
|---|---|
| **`CV MAE (Train)`** | Average prediction error (minutes) across 5 time-ordered folds inside the 80% training set. **Lower is better.** Used to pick **`★ SVR (saved)`** (`27.841 min`). |
| **`Test MAE`** | Average error (minutes) on the unseen final 20% (`1,000` rows). **Lower is better.** |
| **`Test RMSE`** | Error metric that penalizes very large misses more heavily. **Lower is better.** |
| **`Test R²`** | How much of wait-time variation the model explains (`0` = no better than guessing average; `1` = perfect). **Higher is better.** *(On this synthetic dataset, `Ridge`/`Linear`/`MLP` reach `0.253`, honestly noted in the bullet list below the table!)* |

---

## Plain-English Glossary

| Word / Term | Simple Meaning |
|---|---|
| **Atomic transaction / Last-bed protection** | A database lock ensuring two dispatchers clicking at the exact same millisecond cannot both take the last free bed. |
| **Timed bed hold (`held`)** | Temporary lock on a bed while the receiving hospital decides whether to accept. Auto-releases when timer expires. |
| **Handover** | Formal confirmation that ambulance crew transferred patient responsibility to ER staff. |
| **OSRM** | Open Source Routing Machine — calculates real road driving routes & distance from OpenStreetMap. |
| **Simulated traffic (`sim-traffic`)** | Time-of-day multiplier (`1.35×` peak, `1.15×` afternoon, `1.0×` night) used when no paid `TOMTOM_API_KEY` is configured. |
| **SpO2** | Blood oxygen saturation percentage (`95–100%` normal; `< 90%` triggers High alert). |
| **IsolationForest** | Unsupervised ML anomaly detector that spots unusual combinations of temperature, pulse, and SpO2 even when individual values aren't over fixed limits. |
| **SLA (Service Level Agreement)** | Target deadline for a nurse to review an alert (`15 min` High, `60 min` Medium). |
| **Escalation (L1 / L2 / L3)** | Raising an unresolved alert to a senior Charge Nurse (`L2`) or Physician (`L3`). |
| **FHIR R4** | Fast Healthcare Interoperability Resources — standard JSON format for exchanging hospital Patient/Encounter/Observation records. |
| **80/20 split** | Training ML models on 80% of the data and testing fairly on the remaining unseen 20%. |
| **Precision / Recall / F1** | Precision = of alerts raised, how many were truly abnormal. Recall = of truly abnormal cases, how many were caught. F1 = balance of both. |
| **WebSocket (`/ws`)** | Persistent live connection letting the server instantly push updates to all open browser tabs. |
| **CSV Export** | Downloads a spreadsheet-friendly file (`.csv`) you can open directly in Excel or Google Sheets. |
