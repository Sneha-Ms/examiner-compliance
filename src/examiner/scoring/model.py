"""ML part of the hybrid score: P(a reviewer confirms the exception).

Model: scikit-learn Pipeline = StandardScaler + LogisticRegression.
- Simple, fast, and explainable: each coefficient says how a feature moves the log-odds.
- The scaler puts features on one scale, so the coefficients can be compared.
Training data: ml.exception_training_set (synthetic reviewer outcomes, ADR-015).
Split: stratified train/test (75/25), fixed seed.
Metrics: ROC AUC, precision@k and recall@k (k = 20: "if a reviewer works the top 20").

No Spark and no MLflow here, so the training logic is unit-tested locally.
The notebook 05_risk_scoring does the MLflow logging and the UC registration.
"""

from __future__ import annotations

from . import FEATURE_COLUMNS


def split_xy(df, model_cfg: dict):
    """pandas DataFrame -> (X float features, y 0/1 label)."""
    X = df[FEATURE_COLUMNS].astype(float)
    y = (df[model_cfg["label_column"]] == model_cfg["positive_label"]).astype(int)
    return X, y


def build_pipeline(model_cfg: dict, seed: int):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    return Pipeline([
        ("scaler", StandardScaler()),
        ("model", LogisticRegression(C=float(model_cfg["C"]), max_iter=1000, random_state=seed)),
    ])


def precision_recall_at_k(y_true, scores, k: int) -> tuple[float, float]:
    """Precision and recall among the k highest scores."""
    ranked = sorted(zip(scores, y_true), key=lambda t: -t[0])[:k]
    hits = sum(int(y) for _, y in ranked)
    positives = int(sum(y_true))
    return hits / len(ranked), (hits / positives if positives else 0.0)


def train(df, model_cfg: dict, seed: int) -> dict:
    """Train and evaluate. Returns pipeline, metrics, coefficients and the train/test data."""
    from sklearn.metrics import roc_auc_score
    from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split

    X, y = split_xy(df, model_cfg)
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=float(model_cfg["test_size"]), stratify=y, random_state=seed)
    pipe = build_pipeline(model_cfg, seed).fit(X_train, y_train)

    # The test set is small (100 rows), so also report a 5-fold cross-validated AUC
    # on the training part: a steadier estimate of how well the model ranks.
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    cv_auc = cross_val_score(build_pipeline(model_cfg, seed), X_train, y_train, cv=folds, scoring="roc_auc")

    p_test = pipe.predict_proba(X_test)[:, 1]
    k = int(model_cfg["top_k"])
    precision_k, recall_k = precision_recall_at_k(list(y_test), list(p_test), k)
    metrics = {
        "test_auc": float(roc_auc_score(y_test, p_test)),
        "cv_auc_mean": float(cv_auc.mean()),
        "cv_auc_std": float(cv_auc.std()),
        f"precision_at_{k}": precision_k,
        f"recall_at_{k}": recall_k,
        "train_rows": float(len(X_train)),
        "test_rows": float(len(X_test)),
        "test_positive_rate": float(y_test.mean()),
    }
    coefficients = sorted(
        ({"feature": f, "coefficient": float(c)}
         for f, c in zip(FEATURE_COLUMNS, pipe.named_steps["model"].coef_[0])),
        key=lambda r: -abs(r["coefficient"]))
    return {"pipeline": pipe, "metrics": metrics, "coefficients": coefficients,
            "intercept": float(pipe.named_steps["model"].intercept_[0]),
            "X_train": X_train, "X_test": X_test, "y_test": y_test}


def predict_confirm_probability(model, features_df) -> list[float]:
    """P(CONFIRMED) for each row of a pandas DataFrame with the 9 feature columns."""
    return [float(p) for p in model.predict_proba(features_df[FEATURE_COLUMNS].astype(float))[:, 1]]
