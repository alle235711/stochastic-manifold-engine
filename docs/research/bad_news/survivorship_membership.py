#!/usr/bin/env python
"""Survivorship check of the exploratory price panel against S&P 500 membership 2006-2015.

Run from the repo root:  python docs/research/bad_news/survivorship_membership.py

stdlib + pandas only. NO price or return data is read: only index membership lists.

Sources (free, no key):
  S1  github fja05680/sp500, "S&P 500 Historical Components & Changes.csv"
      (snapshots of the member tickers on each change date, 1996-01-02..2019-01-11; MIT licence).
      Tickers of companies that left the index carry a suffix "-YYYYMM" (month of exit).
  S2  Wikipedia "Historical components of the S&P 500" (changes table with the REASON
      for each removal; CC BY-SA 4.0) and "List of S&P 500 companies" (current members with
      "Date added", used only to flag ticker reuse).

Approximations (declared):
  * trading days = weekdays (Mon-Fri) 2006-01-03..2015-12-31 (holidays not removed: 2610 days);
  * a snapshot of S1 dated d is valid from d until the next snapshot date;
  * a missing ticker whose S1 name has the "-YYYYMM" suffix is never equal to a panel ticker
    (exact match after '.'->'-'); a company that merely changed ticker is therefore counted as
    missing (see 'unknown' class and the caveat in the JSON).

HARD RULE: rows dated >= 2026-08-01 are dropped at parse time and only counted.
"""
import hashlib
import json
import re
import ssl
import sys
import urllib.request
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[3]
DATA = Path("/home/user/bnr_data/membership")
PANEL = REPO / "docs/research/bad_news/sources/panel_tickers_qc_d1.txt"
OUT = REPO / "docs/research/bad_news/results"
CUTOFF = date(2026, 8, 1)
W0, W1 = pd.Timestamp("2006-01-03"), pd.Timestamp("2015-12-31")

URLS = {
    "fja_hist.csv": "https://raw.githubusercontent.com/fja05680/sp500/master/S%26P%20500%20Historical%20Components%20%26%20Changes.csv",
    "fja_LICENSE.txt": "https://raw.githubusercontent.com/fja05680/sp500/master/LICENSE",
    "wiki_hist_raw.txt": "https://en.wikipedia.org/w/index.php?title=Historical_components_of_the_S%26P_500&action=raw",
    "wiki_raw.txt": "https://en.wikipedia.org/w/index.php?title=List_of_S%26P_500_companies&action=raw",
}


def fetch(name, url):
    p = DATA / name
    if not p.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        ctx = None
        ca = Path("/root/.ccr/ca-bundle.crt")
        if ca.exists():
            ctx = ssl.create_default_context(cafile=str(ca))
        req = urllib.request.Request(url, headers={"User-Agent": "research-script/1.0"})
        with urllib.request.urlopen(req, timeout=120, context=ctx) as r:
            p.write_bytes(r.read())
    return p, hashlib.sha256(p.read_bytes()).hexdigest()


def norm(t):
    return t.strip().upper().replace(".", "-")


# ---------------------------------------------------------------- S1
def load_fja(path):
    d = pd.read_csv(path)
    d["date"] = pd.to_datetime(d["date"])
    dropped = int((d["date"].dt.date >= CUTOFF).sum())
    d = d[d["date"].dt.date < CUTOFF].sort_values("date").reset_index(drop=True)
    snaps = [(r.date, frozenset(norm(x) for x in r.tickers.split(","))) for r in d.itertuples()]
    return snaps, dropped


def daily_membership(snaps):
    days = pd.bdate_range(W0, W1)
    dates = [s[0] for s in snaps]
    import bisect
    out = {}
    for day in days:
        i = bisect.bisect_right(dates, day) - 1
        out[day] = snaps[i][1] if i >= 0 else frozenset()
    return days, out


def exit_dates(snaps):
    """last snapshot date (end of each ticker's contiguous spell) -> exit = first snapshot without it."""
    spells = defaultdict(list)
    open_ = {}
    prev = frozenset()
    for dt, s in snaps:
        for t in s - prev:
            open_[t] = dt
        for t in prev - s:
            spells[t].append((open_.pop(t), dt))  # [start, exit)
        prev = s
    for t, st in open_.items():
        spells[t].append((st, None))
    return spells


# ---------------------------------------------------------------- S2
def parse_wiki_changes(path):
    txt = Path(path).read_text(encoding="utf-8")
    i = txt.index('{| class="wikitable sortable" id="changes"')
    j = txt.index("\n|}", i)
    rows, dropped, bad = [], 0, 0
    for blk in txt[i:j].split("\n|-")[1:]:
        cells = []
        for ln in blk.strip().splitlines():
            if ln.startswith("!") or not ln.startswith("|"):
                if cells and ln.strip() and not ln.startswith("!"):
                    cells[-1] += " " + ln.strip()
                continue
            cells.append(re.sub(r"^\|\|?\s*", "", ln).strip())
        if len(cells) < 6:
            continue
        refs_i = next((k for k in range(len(cells) - 1, 4, -1) if cells[k].startswith("<ref")), len(cells))
        try:
            dt = datetime.strptime(re.sub(r"<!--.*?-->", "", cells[0]).strip(), "%B %d, %Y").date()
        except ValueError:
            bad += 1
            continue
        if dt >= CUTOFF:
            dropped += 1
            continue
        clean = lambda s: re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", re.sub(r"<ref.*", "", s)).strip()
        rows.append(dict(date=dt, add=norm(cells[1]), add_name=clean(cells[2]), rem=re.sub(r"[^A-Z0-9-]", "", norm(cells[3])),
                         rem_name=clean(cells[4]), reason=clean(" ".join(cells[5:refs_i]))))
    return pd.DataFrame(rows), dropped, bad


def parse_wiki_current(path):
    txt = Path(path).read_text(encoding="utf-8")
    i = txt.index('id="constituents"')
    j = txt.index("\n|}", i)
    out, dropped = {}, 0
    for blk in txt[i:j].split("\n|-")[1:]:
        cells = [re.sub(r"^\|\|?\s*", "", ln).strip() for ln in blk.strip().splitlines() if ln.startswith("|")]
        if len(cells) < 6:
            continue
        m = re.search(r"\{\{\w+Symbol\|([^}|]+)", cells[0])
        if not m:
            continue
        try:
            added = datetime.strptime(cells[5][:10], "%Y-%m-%d").date()
        except ValueError:
            added = None
        if added and added >= CUTOFF:
            dropped += 1
            continue
        name = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", cells[1])
        out[norm(m.group(1))] = (name, added)
    return out, dropped


CLASSES = ["bankruptcy_distress", "acquired_merged", "market_cap_demotion", "spinoff_other", "unknown"]


def classify(reason):
    r = (reason or "").lower()
    if not r:
        return "unknown"
    if re.search(r"bankrupt|chapter 11|insolven|financial distress|distress|receivership|conservatorship|seized|fdic|failed|collapse|delist|liquidat|nationali", r):
        return "bankruptcy_distress"
    if re.search(r"acqui|merge|bought|takeover|buyout|taken private|purchase|combin|buy-out|privat|absorb|tender", r):
        return "acquired_merged"
    if re.search(r"market cap|capitalization|demot|size|moved to|transferred|replaced by|eligib", r):
        return "market_cap_demotion"
    if re.search(r"spin|split|reorgan|restructur|distribut|dividend|exchange offer|reclass|ticker|name change|renam", r):
        return "spinoff_other"
    return "unknown"


NAMED = {
    "Lehman": r"lehman", "Washington Mutual": r"washington mutual", "General Motors": r"general motors",
    "CIT": r"\bcit\b", "Ambac": r"ambac", "MBIA": r"mbia", "Eastman Kodak": r"kodak",
    "Fannie Mae": r"fannie", "Freddie Mac": r"freddie",
}
# from memory, NOT VERIFIED unless found in the source
MEMORY = ["Circuit City", "Delphi", "Dana", "Tribune", "Countrywide", "Wachovia", "Bear Stearns", "Sears",
          "Rite Aid", "Dynegy", "Hovnanian", "Sun-Times", "Idearc", "Visteon", "Reliant", "Washington Group",
          "Fremont General", "Federal-Mogul", "Solutia", "Owens Corning", "Winn-Dixie", "Thornburg", "Capmark",
          "Station Casinos", "Smurfit", "Lyondell", "Charter Communications", "Energy Future", "Peabody",
          "Walter Energy", "Alpha Natural", "Arch Coal", "Patriot Coal", "Eastman Kodak", "E*TRADE"]


def main():
    shas, paths = {}, {}
    for n, u in URLS.items():
        paths[n], shas[n] = fetch(n, u)
    panel = {norm(x) for x in PANEL.read_text().split() if x.strip()}
    snaps, fja_dropped = load_fja(paths["fja_hist.csv"])
    chg, chg_dropped, chg_bad = parse_wiki_changes(paths["wiki_hist_raw.txt"])
    cur, cur_dropped = parse_wiki_current(paths["wiki_raw.txt"])
    days, mem = daily_membership(snaps)
    spells = exit_dates(snaps)

    # ---- per-year coverage of member-days
    rows = []
    tick_days = defaultdict(int)
    for day in days:
        s = mem[day]
        n_in = sum(1 for t in s if t in panel)
        rows.append((day.year, len(s), n_in))
        for t in s:
            tick_days[t] += 1
    df = pd.DataFrame(rows, columns=["year", "members", "in_panel"]).groupby("year").sum()
    df["share"] = df["in_panel"] / df["members"]
    per_year = {int(y): round(float(r.share), 4) for y, r in df.iterrows()}
    total_share = float(df.in_panel.sum() / df.members.sum())

    # ---- missing tickers: spells, reasons
    missing = sorted(t for t in tick_days if t not in panel)
    rem_by_t = defaultdict(list)
    for r in chg.itertuples():
        rem_by_t[r.rem].append(r)
    out = []
    for t in missing:
        base = t.split("-")[0] if re.search(r"-\d{6}$", t) else t
        m = re.search(r"-(\d{6})$", t)
        base = t[: -7] if m else t
        sp = spells[t]
        first = min(s[0] for s in sp)
        last_sp = max(sp, key=lambda x: x[0])  # latest spell of this ticker string
        last_exit = last_sp[1]
        ex = pd.Timestamp(last_exit) if last_exit is not None else None
        best, mtype = None, ""
        in_cur = base in cur and t == base
        if ex is not None:
            cand = [r for r in chg.itertuples() if abs((pd.Timestamp(r.date) - ex).days) <= 62]
            exact = [r for r in cand if r.rem == base]
            # fja renames tickers after a bankruptcy (LEHMQ, CITGQ, ABKFQ, EKDKQ, FNMA...): prefix match
            pref = [r for r in cand if r.rem and (base.startswith(r.rem) or r.rem.startswith(base))
                    and abs((pd.Timestamp(r.date) - ex).days) <= 10]
            if exact:
                best, mtype = min(exact, key=lambda r: abs((pd.Timestamp(r.date) - ex).days)), "ticker"
            elif pref:
                best, mtype = min(pref, key=lambda r: abs((pd.Timestamp(r.date) - ex).days)), "ticker_prefix"
        else:
            later = [r for r in rem_by_t.get(base, []) if r.date >= date(2019, 1, 1)]
            if later and not in_cur:
                best, mtype = min(later, key=lambda r: r.date), "ticker_after_2019"
        if ex is None:
            period = "current_member" if in_cur else "left_after_2019_01"
        elif ex <= W1:
            period = "exit_in_window"
        else:
            period = "exit_2016_2019"
        cl = "current_member_not_in_panel" if period == "current_member" else (
            classify(best.reason) if best is not None else "unknown")
        # S1 uses the OTC bankruptcy ticker (trailing Q: LEHMQ, WAMUQ, CITGQ, MTLQQ, CCTYQ...) for companies
        # that filed for Chapter 11 while still in its history: independent of S2 (convention, checked by eye)
        # NOTE: the Q marks a later Chapter 11, not the reason of the index exit (SUNEQ left in 2011 for size)
        q_flag = bool(m and base.endswith("Q") and len(base) >= 5)
        out.append(dict(
            ticker=t, base_ticker=base, member_days=tick_days[t], exit_period=period,
            first_snapshot=str(first.date()), exit_date=str(ex.date()) if ex is not None else "",
            exit_suffix_yyyymm=m.group(1) if m else "",
            match_type=mtype, wiki_removal_date=str(best.date) if best is not None else "",
            wiki_name=best.rem_name if best is not None else "",
            wiki_reason=best.reason if best is not None else "", reason_class=cl,
            eventual_bankruptcy_s1_q=q_flag))
    miss = pd.DataFrame(out)
    cls = {}
    for per in ["exit_in_window", "exit_2016_2019", "left_after_2019_01", "current_member"]:
        sub = miss[miss.exit_period == per]
        cls[per] = {c: dict(member_days=int(sub[sub.reason_class == c].member_days.sum()),
                            tickers=int((sub.reason_class == c).sum()))
                    for c in CLASSES + ["current_member_not_in_panel"] if (sub.reason_class == c).any()}
        cls[per]["_total"] = dict(member_days=int(sub.member_days.sum()), tickers=len(sub))
    miss_days = int(miss.member_days.sum())

    # ---- ticker reuse: panel ticker members whose current holder was added after the spell ended
    reuse = []
    for t in sorted(tick_days):
        if t not in panel or t not in cur:
            continue
        name, added = cur[t]
        if added is None:
            continue
        last_day = max(d for d in days if t in mem[d])
        if added > last_day.date() and last_day < W1:
            wr = [r for r in rem_by_t.get(t, []) if abs((pd.Timestamp(r.date) - last_day).days) < 400]
            reuse.append(dict(ticker=t, current_company=name, current_added=str(added),
                              last_member_day_in_window=str(last_day.date()), member_days=tick_days[t],
                              source_name_then=wr[0].rem_name if wr else ""))
    reuse_df = pd.DataFrame(reuse)

    # ---- distress / bankruptcy exits from the Wikipedia table, 2006-2015
    win = chg[(chg.date >= W0.date()) & (chg.date <= W1.date())]
    fja_all = set(tick_days) | {t.rsplit("-", 1)[0] for t in tick_days if re.search(r"-\d{6}$", t)}
    dist = win[win.reason.map(classify) == "bankruptcy_distress"]
    distress = [dict(date=str(r.date), ticker=r.rem, name=r.rem_name, reason=r.reason,
                     in_fja=r.rem in fja_all) for r in dist.itertuples()]
    named = {}
    for k, pat in NAMED.items():
        h = chg[chg.rem_name.str.lower().str.contains(pat, regex=True)]
        named[k] = [dict(date=str(r.date), ticker=r.rem, name=r.rem_name, reason=r.reason,
                         class_by_source_text=classify(r.reason)) for r in h.itertuples()]
    memory = {}
    for k in MEMORY:
        h = chg[chg.rem_name.str.lower().str.contains(re.escape(k.lower()))]
        memory[k] = ([dict(date=str(r.date), ticker=r.rem, reason=r.reason, status="presente in fonte (S2)")
                      for r in h.itertuples()] or "da memoria, NON VERIFICATO: assente dalla tabella S2")
    s1_bankr = miss[miss.eventual_bankruptcy_s1_q | (miss.reason_class == "bankruptcy_distress")]
    s1_bankr = [dict(ticker=r.ticker, index_exit_date=r.exit_date, exit_period=r.exit_period,
                     s1_last_trading_month=r.exit_suffix_yyyymm, s1_q_ticker=bool(r.eventual_bankruptcy_s1_q),
                     s2_reason=r.wiki_reason, s2_name=r.wiki_name) for r in s1_bankr.itertuples()]
    wiki_not_in_fja = [dict(date=str(r.date), ticker=r.rem, name=r.rem_name, reason=r.reason)
                       for r in win.itertuples() if r.rem and r.rem not in fja_all]

    # ---- window removals by class from Wikipedia (independent view)
    win_cls = win.assign(c=win.reason.map(classify)).groupby("c").size().to_dict()

    OUT.mkdir(parents=True, exist_ok=True)
    miss.sort_values("member_days", ascending=False).to_csv(OUT / "survivorship_membership.csv", index=False)
    reuse_df.to_csv(OUT / "survivorship_ticker_reuse.csv", index=False)
    res = dict(
        window="2006-01-03..2015-12-31 (weekdays; approximation of NYSE days)", n_days=len(days),
        panel_n=len(panel), cutoff_dropped=dict(fja_rows=fja_dropped, wiki_changes_rows=chg_dropped,
                                                wiki_current_rows=cur_dropped, wiki_changes_unparseable_date=chg_bad),
        sha256=shas, source_licences=dict(
            S1="MIT (c) 2019-2020 F. J. Aultman: redistribution allowed with the copyright notice",
            S2="Wikipedia text CC BY-SA 4.0: redistribution allowed with attribution and share-alike"),
        coverage=dict(share_member_days_in_panel_total=round(total_share, 4), per_year=per_year,
                      mean_members_per_day=round(float(df.members.sum() / len(days)), 1),
                      member_days_total=int(df.members.sum()), member_days_missing=miss_days),
        distinct_tickers_in_window=len(tick_days), distinct_tickers_missing=len(miss),
        missing_by_exit_period_and_reason_class=cls,
        window_removals_wiki_by_class_all_rows=win_cls,
        distress_exits_from_source=distress, bankruptcy_related_s1_q_or_s2_text=s1_bankr, named_checks=named, from_memory_checks=memory,
        wiki_removals_not_in_fja=wiki_not_in_fja,
        ticker_reuse=dict(n_flagged=len(reuse), member_days=int(reuse_df.member_days.sum()) if len(reuse) else 0,
                          csv="survivorship_ticker_reuse.csv"),
        caveats=[
            "Match is by ticker string; a company with a changed ticker appears as a missing '-YYYYMM' ticker (class unknown unless S2 has the removal).",
            "S2 lists 'selected' changes; S1 author notes the Wikipedia table is not complete.",
            "S1 has 487 symbols on the first day and fewer than 500 until 2001: the first years may be incomplete.",
            "S1 suffix -YYYYMM is the month of last trading, not of index exit (e.g. LEHMQ-201203); exit dates come from the snapshots. S1 renames tickers after a bankruptcy (LEHMQ, CITGQ, ABKFQ, EKDKQ), matched to S2 by prefix within 10 days.",
            "Old General Motors (2006-2009) is not found in S1 (only the 2013 re-entry 'GM') and S2 has no removal row for it; Washington Mutual is in S1 as WAMUQ-201203 (exit 2008-09-30) but S2 has no row for it: S2 is incomplete.",
            "Reason classes come from keyword rules on the S2 reason text; 'Market capitalization changes' is taken as stated (e.g. Fannie/Freddie 2008).",
        ])
    (OUT / "survivorship_membership.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(json.dumps({k: res[k] for k in ("coverage", "distinct_tickers_missing", "missing_by_exit_period_and_reason_class",
                                          "cutoff_dropped", "ticker_reuse")}, indent=2))
    print("distress:", len(distress), "wiki_not_in_fja:", len(wiki_not_in_fja))


if __name__ == "__main__":
    sys.exit(main())
