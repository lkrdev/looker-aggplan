import time

import pandas as pd
import pytest
from conftest import FIX, low_config

from aggplan import pipeline
from aggplan.core.normalize import _normalize_rowwise, normalize, normalize_parallel
from aggplan.looker.fake import FakeLookerCli


def _history(n: int) -> pd.DataFrame:
    src = pd.read_csv(FIX / "gaming_sessions_history.csv", dtype=str, keep_default_na=False)
    df = pd.concat([src] * (n // len(src) + 1), ignore_index=True).head(n).copy()
    # Mix of repeated ids (merge across rows) and missing ids (hash fallback).
    df["Query ID"] = [str(i % (n // 3 + 1)) if i % 10 else "" for i in range(n)]
    return df


def _sorted(df):
    return df.sort_values("query_id").reset_index(drop=True)


@pytest.mark.parametrize("fixture", ["thelook_order_items", "gaming_sessions"])
def test_vectorized_matches_rowwise_fixtures(fixture):
    raw = pd.read_csv(FIX / f"{fixture}_history.csv", dtype=str, keep_default_na=False)
    pd.testing.assert_frame_equal(
        _sorted(normalize(raw, ["query"])),
        _sorted(_normalize_rowwise(raw, ["query"])),
        check_dtype=False,
    )


def test_vectorized_matches_rowwise_synthetic():
    raw = _history(5_000)
    pd.testing.assert_frame_equal(
        _sorted(normalize(raw, ["query"])),
        _sorted(_normalize_rowwise(raw, ["query"])),
        check_dtype=False,
    )


def test_process_pool_matches_sequential():
    raw = _history(20_000)
    seq = normalize(raw, ["query"])
    par = normalize_parallel(raw, ["query"], threshold_rows=4_000, max_workers=4)
    pd.testing.assert_frame_equal(_sorted(seq), _sorted(par), check_dtype=False)


def test_parallel_fetch_matches_sequential(tmp_path):
    hist = (FIX / "thelook_order_items_history.csv").read_text()
    outs = []
    for conc in (1, 4):
        cfg = low_config(tmp_path / f"c{conc}")
        cfg.ingest.days, cfg.ingest.chunk_days, cfg.ingest.concurrency = 28, 7, conc
        info = pipeline.ingest(cfg, FakeLookerCli(history_csv=hist), None)
        assert info["chunks"] == 4 and info["fetch_concurrency"] == min(conc, 4)
        outs.append(pd.read_parquet(cfg.work_dir() / "queries.parquet"))
    pd.testing.assert_frame_equal(outs[0], outs[1])


def test_vectorized_is_faster():
    raw = _history(30_000)
    t0 = time.perf_counter()
    _normalize_rowwise(raw, ["query"])
    t_row = time.perf_counter() - t0
    t0 = time.perf_counter()
    normalize(raw, ["query"])
    t_vec = time.perf_counter() - t0
    assert t_vec < t_row
