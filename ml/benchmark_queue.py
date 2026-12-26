"""Compare FCFS vs CarePath urgency-priority queue on FULL hospital_opd dataset (all 40,973 visits)."""
import heapq
import json
import random
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]

SMART_QUEUE_PATH = ROOT / "data" / "smart_queue_dataset.csv"
if not SMART_QUEUE_PATH.exists():
    SMART_QUEUE_PATH = WORKSPACE / "archive (2)" / "smart_queue_dataset.csv"

MIMIC_ED = WORKSPACE / "mimic-iv-ed-demo-2.2" / "mimic-iv-ed-demo-2.2" / "ed"


def simulate_queue(df: pd.DataFrame, n_counters: int, priority_mode: bool) -> pd.DataFrame:
    """Discrete-event simulation using actual arrival timestamps and service durations."""
    events = df.sort_values("arr_s").reset_index(drop=True)
    arr = events["arr_s"].tolist()
    dur = events["dur_s"].tolist()
    urg = events["urgency"].tolist()
    n = len(events)

    free_counters = [0.0] * n_counters
    waiting = []  # heap of (priority_key, idx)
    waits = [0.0] * n
    i = 0
    while i < n or waiting:
        if not waiting and i < n and free_counters[0] < arr[i]:
            heapq.heappop(free_counters)
            heapq.heappush(free_counters, arr[i])
        now = free_counters[0]
        while i < n and arr[i] <= now:
            key = (urg[i], arr[i], i) if priority_mode else (arr[i], i)
            heapq.heappush(waiting, (key, i))
            i += 1
        if waiting:
            _, idx = heapq.heappop(waiting)
            c_t = heapq.heappop(free_counters)
            start = max(c_t, arr[idx])
            waits[idx] = (start - arr[idx]) / 60.0
            heapq.heappush(free_counters, start + dur[idx])
        elif i < n:
            heapq.heappop(free_counters)
            heapq.heappush(free_counters, arr[i])
    out = events.copy()
    out["wait_min"] = waits
    return out


def main():
    # 1. Load FULL MIMIC-IV-ED Demo triage acuity distribution (real de-identified data)
    mimic_summary = {}
    ed_path = MIMIC_ED / "edstays.csv.gz"
    tr_path = MIMIC_ED / "triage.csv.gz"
    acuity_choices = [1, 2, 3, 4]
    acuity_weights = [0.09, 0.47, 0.43, 0.01]
    if ed_path.exists() and tr_path.exists():
        ed = pd.read_csv(ed_path)
        tr = pd.read_csv(tr_path)
        merged = ed.merge(tr[["stay_id", "acuity", "temperature", "heartrate", "o2sat", "pain"]], on="stay_id", how="left")
        merged["intime"] = pd.to_datetime(merged["intime"])
        merged["outtime"] = pd.to_datetime(merged["outtime"])
        merged["los_min"] = (merged["outtime"] - merged["intime"]).dt.total_seconds() / 60.0
        counts = merged["acuity"].dropna().astype(int).value_counts().sort_index()
        total_valid = int(counts.sum())
        acuity_choices = counts.index.tolist()
        acuity_weights = [int(c) / total_valid for c in counts.values]
        mimic_summary = {
            "total_stays": int(len(merged)),
            "valid_acuity_stays": total_valid,
            "acuity_counts": {str(int(k)): int(v) for k, v in counts.items()},
            "avg_los_hours_by_acuity": {
                str(int(k)): round(float(g["los_min"].mean() / 60.0), 2)
                for k, g in merged.dropna(subset=["acuity"]).groupby("acuity")
            },
            "dispositions": {str(k): int(v) for k, v in merged["disposition"].value_counts().head(5).items()},
        }
        (ROOT / "ml" / "mimic_summary.json").write_text(json.dumps(mimic_summary, indent=2), encoding="utf-8")

    # 2. Load FULL hospital_opd dataset (ALL 40,973 visits, NO sampling)
    sq = pd.read_csv(SMART_QUEUE_PATH)
    opd = sq[sq["queue_id"] == "hospital_opd"].copy()
    opd["arrival_time"] = pd.to_datetime(opd["arrival_time"])
    opd["service_start"] = pd.to_datetime(opd["service_start"])
    opd["service_end"] = pd.to_datetime(opd["service_end"])
    opd["dur_s"] = (opd["service_end"] - opd["service_start"]).dt.total_seconds().clip(lower=60)
    opd = opd.sort_values("arrival_time").reset_index(drop=True)
    t0 = opd["arrival_time"].iloc[0]
    opd["arr_s"] = (opd["arrival_time"] - t0).dt.total_seconds()
    n_counters = int(opd["counter_id"].nunique())

    # Assign urgency using full MIMIC-IV-ED acuity distribution (seeded for reproducibility)
    rng = random.Random(42)
    opd["urgency"] = rng.choices(acuity_choices, weights=acuity_weights, k=len(opd))

    # Replay under slight high-load factor (1.35x service duration) so queues form clearly
    congested = opd.copy()
    congested["dur_s"] = congested["dur_s"] * 1.35

    fcfs = simulate_queue(congested, n_counters=n_counters, priority_mode=False)
    prio = simulate_queue(congested, n_counters=n_counters, priority_mode=True)

    rows = []
    for u, label in [(1, "1 - Immediate"), (2, "2 - Emergency"), (3, "3 - Urgent"), (4, "4 - Semi-urgent")]:
        f_u = fcfs[fcfs["urgency"] == u]["wait_min"]
        p_u = prio[prio["urgency"] == u]["wait_min"]
        if len(f_u) == 0:
            continue
        f_mean = round(float(f_u.mean()), 2)
        p_mean = round(float(p_u.mean()), 2)
        rows.append({
            "urgency": label,
            "count": int(len(f_u)),
            "fcfs_avg_min": f_mean,
            "priority_avg_min": p_mean,
            "change_pct": round((p_mean - f_mean) / f_mean * 100, 1) if f_mean > 0 else 0.0,
        })
    rows.append({
        "urgency": "All patients",
        "count": int(len(fcfs)),
        "fcfs_avg_min": round(float(fcfs["wait_min"].mean()), 2),
        "priority_avg_min": round(float(prio["wait_min"].mean()), 2),
        "change_pct": round((float(prio["wait_min"].mean()) - float(fcfs["wait_min"].mean())) / max(0.01, float(fcfs["wait_min"].mean())) * 100, 1),
    })
    out_df = pd.DataFrame(rows)
    out_df.to_csv(ROOT / "ml" / "queue_results.csv", index=False)
    print(f"FULL hospital_opd dataset: {len(opd)} visits across {n_counters} counters (MIMIC acuity weights)")
    print(out_df.to_string(index=False))


if __name__ == "__main__":
    main()
