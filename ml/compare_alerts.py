from pathlib import Path
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import precision_recall_fscore_support
from sklearn.model_selection import train_test_split
from sklearn.neighbors import LocalOutlierFactor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM

ROOT = Path(__file__).resolve().parents[1]
d = pd.read_csv(ROOT / "data" / "patient_readings_with_scenarios_updated_v6.csv").drop_duplicates().reset_index(drop=True)
cols = ["temperature", "heartbeat", "spo2"]
ABNORMAL = [2, 3, 4]  # assumption: moderate/severe/critical statuses
y = d.status.isin(ABNORMAL)

# Full deduplicated dataset, stratified 80/20 train/test split
train_idx, test_idx = train_test_split(d.index, test_size=0.20, random_state=42, stratify=d["status"])
d_train = d.loc[train_idx]
d_test = d.loc[test_idx]
y_test = y.loc[test_idx]
normal_train = d_train[d_train.status == 0][cols]

print(f"Full deduplicated dataset: {len(d)} rows | Train (80%): {len(d_train)} ({len(normal_train)} normal) | Test (20%): {len(d_test)}")

models = {
    "IsolationForest": IsolationForest(contamination=0.02, random_state=0),
    "OneClassSVM": OneClassSVM(nu=0.02),
    "LocalOutlierFactor": LocalOutlierFactor(35, novelty=True, contamination=0.02),
}

pred = {}
pred["Rules only"] = (d_test.spo2 < 90) | (d_test.temperature > 103) | (d_test.heartbeat > 120)
for name, m in models.items():
    pipe = make_pipeline(StandardScaler(), m).fit(normal_train)
    pred[name] = pd.Series(pipe.predict(d_test[cols]) == -1, index=d_test.index)

pred["Rules + IsolationForest"] = pred["Rules only"] | pred["IsolationForest"]

rows = []
for name, p in pred.items():
    pr, rc, f1, _ = precision_recall_fscore_support(y_test, p, average="binary", zero_division=0)
    print(f"{name:25s} precision={pr:.2f} recall={rc:.2f} F1={f1:.2f}")
    rows.append({"model": name, "precision": round(float(pr), 4), "recall": round(float(rc), 4), "f1": round(float(f1), 4)})

pd.DataFrame(rows).to_csv(ROOT / "ml" / "alert_results.csv", index=False)
