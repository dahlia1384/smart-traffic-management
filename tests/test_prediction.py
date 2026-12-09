from smart_traffic.prediction.features import FEATURE_COLUMNS, build_features
from smart_traffic.prediction.model import CongestionPredictor


def test_features_shape(network, matrix):
    feats = build_features(network, matrix, horizon_steps=3)
    assert len(feats) == matrix.shape[0] * matrix.shape[1]
    assert set(FEATURE_COLUMNS) <= set(feats.columns)
    # target is the congestion 3 steps later
    e = matrix.columns[0]
    row = feats[(feats["edge_id"] == e)].iloc[10]
    assert row["target"] == matrix[e].iloc[13]


def test_model_beats_persistence(service):
    m = service.predictor.metrics
    assert m["mae"] < 0.1
    assert m["mae"] < m["persistence_mae"]
    assert m["peak_mae"] < m["peak_persistence_mae"]


def test_predict_at_and_save_load(service, tmp_path):
    ts = service.timestamps[200]
    out = service.predictor.predict_at(service.network, service.matrix, ts)
    assert len(out) == len(service.network)
    assert out["predicted_congestion"].between(0, 1).all()
    path = tmp_path / "model.joblib"
    service.predictor.save(path)
    loaded = CongestionPredictor.load(path)
    assert loaded.horizon_minutes == 15
