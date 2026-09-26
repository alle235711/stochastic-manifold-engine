"""
Regression test for moving _align_closes from services.dislocation_hunter to
utils.align. The re-export must be the same object, and the coverage rule
(drop columns below min_coverage × the longest column, then dropna) must be
unchanged.
"""

import numpy as np
import pandas as pd

import services.dislocation_hunter as dh
from utils.align import align_closes


def test_reexport_is_the_same_object():
    assert dh._align_closes is align_closes


def test_drops_sparse_columns_then_aligns():
    idx = pd.date_range("2023-01-01", periods=100, freq="B")
    full = pd.Series(np.arange(100.0), index=idx)
    # a sparse column with only 20 valid rows (< 90% of 100) must be dropped
    sparse = pd.Series(np.nan, index=idx)
    sparse.iloc[-20:] = 1.0
    # a column with a single interior gap survives, and the gap row is dropped
    gappy = full.copy()
    gappy.iloc[50] = np.nan
    df = pd.DataFrame({"A": full, "B": full * 2, "C": sparse, "D": gappy})

    out = align_closes(df, min_coverage=0.90)
    assert list(out.columns) == ["A", "B", "D"]      # C dropped
    assert len(out) == 99                             # the one gap row removed
    assert not out.isna().any().any()


def test_empty_and_all_nan():
    assert align_closes(pd.DataFrame()).empty
    idx = pd.date_range("2023-01-01", periods=40, freq="B")
    allnan = pd.DataFrame({"A": pd.Series(np.nan, index=idx)})
    assert align_closes(allnan).empty
