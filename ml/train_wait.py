from pathlib import Path
import joblib, numpy as np, pandas as pd
from catboost import CatBoostRegressor
from lightgbm import LGBMRegressor
from sklearn.compose import make_column_transformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import ExtraTreesRegressor, GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit, cross_val_score
from sklearn.neighbors import KNeighborsRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.svm import SVR
from sklearn.tree import DecisionTreeRegressor
from xgboost import XGBRegressor

ROOT = Path(__file__).resolve().parents[1]
d = pd.read_csv(ROOT / "data" / "Hospital Wait  TIme Data.csv")
for c in ("TriageCompleteTime", "ProviderStartTime"):
    d[c] = pd.to_datetime(d[c], format="%d-%m-%Y %H:%M")
d = d.sort_values("TriageCompleteTime").reset_index(drop=True)
level = d.TriageCategory.map({"Immediate": 1, "Emergency": 2, "Urgent": 3, "Semi-urgent": 4, "Non-urgent": 5})

# Patients of same or higher urgency still waiting in that department
d["ahead"] = 0
for _, g in d.groupby("Department"):
    t, s, u = g.TriageCompleteTime.values, g.ProviderStartTime.values, level[g.index].values
    d.loc[g.index, "ahead"] = [int(((s[:i] > t[i]) & (u[:i] <= u[i])).sum()) for i in range(len(g))]

d["hour"] = d.TriageCompleteTime.dt.hour
d["weekday"] = d.TriageCompleteTime.dt.weekday
cat = ["Department", "TriageCategory"]
X = d[cat + ["hour", "weekday", "ahead", "FacilityOccupancyRate", "ProvidersOnShift", "NursesOnShift"]]
y = d.TriageToProviderStartTime

# Full dataset 80/20 time-ordered split (zero leakage)
split = int(len(d) * 0.80)
X_train, X_test = X.iloc[:split], X.iloc[split:]
y_train, y_test = y.iloc[:split], y.iloc[split:]
print(f"Full dataset: {len(d)} rows | Train (80%): {len(X_train)} | Test (20%): {len(X_test)}")

models = {
    "Mean baseline": DummyRegressor(),
    "Linear": LinearRegression(),
    "Ridge": Ridge(),
    "DecisionTree": DecisionTreeRegressor(max_depth=6, random_state=0),
    "KNN": KNeighborsRegressor(25),
    "SVR": SVR(C=30),
    "RandomForest": RandomForestRegressor(300, min_samples_leaf=5, random_state=0),
    "ExtraTrees": ExtraTreesRegressor(300, min_samples_leaf=5, random_state=0),
    "GradientBoost": GradientBoostingRegressor(random_state=0),
    "XGBoost": XGBRegressor(n_estimators=200, max_depth=3, learning_rate=0.05),
    "LightGBM": LGBMRegressor(n_estimators=200, num_leaves=15, learning_rate=0.03, verbose=-1),
    "CatBoost": CatBoostRegressor(iterations=300, depth=4, learning_rate=0.05, verbose=0),
    "MLP": MLPRegressor(hidden_layer_sizes=(64, 32), max_iter=800, early_stopping=True, random_state=0),
}

tscv = TimeSeriesSplit(n_splits=5)
rows, fitted = [], {}
for name, m in models.items():
    pre = make_column_transformer((OneHotEncoder(handle_unknown="ignore"), cat),
                                  remainder=StandardScaler(), sparse_threshold=0)
    pipe = make_pipeline(pre, m)
    # Select best model using 5-fold TimeSeriesSplit CV inside the 80% training set only
    cv_mae = -cross_val_score(pipe, X_train, y_train, cv=tscv, scoring="neg_mean_absolute_error").mean()
    pipe.fit(X_train, y_train)
    fitted[name] = pipe
    p = pipe.predict(X_test)
    rows.append({
        "model": name,
        "val_MAE": cv_mae,
        "test_MAE": mean_absolute_error(y_test, p),
        "test_RMSE": np.sqrt(mean_squared_error(y_test, p)),
        "test_R2": r2_score(y_test, p),
    })

table = pd.DataFrame(rows).sort_values("val_MAE")
print(table.round(3).to_string(index=False))
table.to_csv(ROOT / "ml" / "wait_results.csv", index=False)
best_name = table.iloc[0].model
joblib.dump(fitted[best_name], ROOT / "ml" / "wait_model.pkl")
print(f"\nSaved best model (by 5-fold CV MAE on 80% train): {best_name}")
