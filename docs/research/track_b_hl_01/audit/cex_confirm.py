"""audit/cex_confirm.py — D3: Binance confirmation of the H5 fills (see registry D3)."""
from __future__ import annotations

import io
import json
import math
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E  # noqa: E402
from dsr_audit import nw_lag, nw_lrv  # noqa: E402

URL = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/1d/{s}-1d-{y}-{m:02d}.zip"


def sym(c):
    return ("1000" + c[1:] + "USDT") if (c[0] == "k" and c[1:].isupper()) else c + "USDT"


def get(a):
    s, y, m = a
    assert (y, m) < (2026, 1)
    for k in range(3):
        try:
            r = requests.get(URL.format(s=s, y=y, m=m), timeout=40)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            z = zipfile.ZipFile(io.BytesIO(r.content))
            raw = z.read(z.namelist()[0]).decode()
            df = pd.read_csv(io.StringIO(raw), header=0 if raw[:4].lower() == "open" else None).iloc[:, :6]
            df.columns = ["t", "o", "h", "l", "c", "v"]
            df = df.apply(pd.to_numeric, errors="coerce")
            df["sym"] = s
            return df
        except requests.RequestException:
            pass
    return None


def hac_t(x):
    return float(x.mean() / math.sqrt(nw_lrv(x, nw_lag(x.size)) / x.size))


def main(SP: Path, out: Path) -> dict:
    p = E.load_inputs(SP / "raw22")
    f = E.features(p)
    fund = pd.read_parquet(SP / "raw/funding_trades.parquet")
    res = {}
    for cell, spec in (("C1", dict(k=2.5, tiers=[2], h=0)), ("C3", dict(k=2.5, tiers=[1, 2], h=0))):
        tr, daily, _ = E.run_cell(p, f, **spec, fund=fund)
        tr["day"] = tr.fill_open_ms // E.DAY_MS
        tr["ym"] = pd.to_datetime(tr.day * 86400, unit="s").dt.strftime("%Y-%m")
        jobs = sorted({(sym(c), int(ym[:4]), int(ym[5:])) for c, ym in zip(tr.coin, tr.ym)})
        with ThreadPoolExecutor(12) as ex:
            dfs = [d for d in ex.map(get, jobs) if d is not None]
        k = pd.concat(dfs, ignore_index=True)
        if k.t.max() > 10**14:
            k["t"] = k.t // 1000
        k["day"] = k.t // E.DAY_MS
        k = k.drop_duplicates(["sym", "day"]).set_index(["sym", "day"])
        tr["sym"] = tr.coin.map(sym)
        low = [k.l.get((s, d), np.nan) for s, d in zip(tr.sym, tr.day)]
        tr["LB"] = low
        tr["status"] = np.where(tr.LB.isna(), "unconfirmable", np.where(tr.LB <= tr.entry * 1.005, "confirmed", "unconfirmed"))
        g = tr.groupby("status")
        summ = {s: dict(n=int(len(d)), share=float(len(d) / len(tr)), gross_mean=float(d.gross.mean()), net_mean=float(d.net.mean()), net_sum_share=float(d.net.sum() / tr.net.sum()),
                        median_net=float(d.net.median())) for s, d in g}
        keep = tr[tr.status != "unconfirmed"]
        d = pd.DataFrame(dict(day=range(19430, 20454)))
        w = 1 / 20
        net_all = tr.assign(w=w).groupby("day").apply(lambda x: (x.net * x.w).sum()).reindex(range(19430, 20454), fill_value=0.0).to_numpy()
        net_keep = keep.assign(w=w).groupby("day").apply(lambda x: (x.net * x.w).sum()).reindex(range(19430, 20454), fill_value=0.0).to_numpy()
        res[cell] = dict(trades=int(len(tr)), by_status=summ, book_all=dict(mean_pb=float(net_all.mean() * 1e4), t=hac_t(net_all)),
                         book_without_unconfirmed=dict(mean_pb=float(net_keep.mean() * 1e4), t=hac_t(net_keep)),
                         coins_unconfirmable=sorted(set(tr[tr.status == "unconfirmable"].coin)))
        print(cell, json.dumps(res[cell], indent=1, default=float)[:2500])
    out.write_text(json.dumps(res, indent=1, default=float))
    return res


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
