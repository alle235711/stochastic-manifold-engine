"""
bounds.py — the arithmetic behind the upper bounds of docs/research/ADVANTAGES.md (no data, no network).

Every input is a number already measured in the repository (file and section in the comment) or a declared
assumption. Run:  python docs/research/advantages/bounds.py
"""

from __future__ import annotations

import math

G_TARGET = math.log(1.01)  # +1 %/day compounded, nat/day
EUR_PER_USDT = 0.86  # ASSUMPTION (not verified): 1 USDT ~ 0.86 EUR in Nov 2026


def event_growth(m: float, c: float, s: float, nu: float, kappa: float, lev_cap: float) -> tuple[float, float]:
    """Second-order bound of the daily log growth of an event strategy: nu*kappa*max_{0<=f<=L}[f(m-c) - f^2 s^2/2]."""
    f = min(max((m - c) / s**2, 0.0), lev_cap) if m > c else 0.0
    return nu * kappa * (f * (m - c) - 0.5 * f * f * s * s), f


def hurdle_pct_per_day(eur_per_month: float, capital_usdt: float) -> float:
    return 100 * eur_per_month / 30.4 / (capital_usdt * EUR_PER_USDT)


def main() -> None:
    # Listing announcements, FL+SL 2024-2026 (docs/crypto/ANNOUNCEMENTS.md §4, §6c, §9): capture m by entry latency
    # (exit 300 s, worst price of the second), per-event sd 11.97 %, 86 events in 943 days; cost 0.10 % round trip
    # (perp taker 0.05 % per side).
    s, nu, c = 0.1197, 86 / 943, 0.0010
    print("== speed: listing announcements (Binance prices) ==")
    for label, m in [("entry 3 s (C1)", 0.0374), ("entry 10 s (C1 cell)", 0.0264),
                     ("severe 5 s worst print (G1)", 0.0121), ("entry 30 s (C1 cell)", 0.0076)]:
        for lev in (2, 10):
            for kappa in (1.0, 0.1):
                g, f = event_growth(m, c, s, nu, kappa, lev)
                print(f"  {label:28s} L={lev:2d} kappa={kappa:.1f}: f={f:.2f}  {100 * g:.3f} %/day")
    per_event = (0.0374 - c) ** 2 / (2 * s * s)
    print(f"  events/day needed for +1 %/day at Kelly with the C1 capture: {G_TARGET / per_event:.2f}"
          f" (Binance FL+SL 2024-26: {nu:.3f}; 2026 SL only: {13 / 212:.3f})")

    print("== cost: fee gap needed ==")
    for gap_bp in (0.4, 2.0):
        need = 0.01 / (gap_bp * 1e-4)
        print(f"  fee gap {gap_bp} bp per unit filled -> fills/capital per day for +1 %/day: {need:.0f}x")
    print(f"  sigma of BTC over 300 ms at 3 %/day: {3e-2 / math.sqrt(86400) * math.sqrt(0.3) * 1e4:.2f} bp")

    print("== information: KQ5 hourly cross-sectional reversal (DIRECTION_3.md §2.2), zero all-in cost ==")
    mu, sr_ann = 0.00243, 1.62  # N50, 1-hour delay
    sd = mu / (sr_ann / math.sqrt(365))
    for lev in (2, mu / sd**2):
        print(f"  leverage {lev:.2f}: {100 * (lev * mu - 0.5 * lev * lev * sd * sd):.3f} %/day")

    print("== balance sheet: funding carry (registry_advantages.jsonl line 2) ==")
    for name, m in [("BTCUSDT", 0.0393), ("ETHUSDT", 0.0477), ("equal-weight", 0.0376)]:
        print(f"  {name:12s} mean {m:.4f} %/day -> on capital at 2:1 {m * 2 / 3:.4f}, at 10:1 {m * 10 / 11:.4f} %/day")

    print("== fixed-cost hurdles (fraction of capital per day) ==")
    for cap in (1000, 10000):
        for b in (20, 100, 431):
            print(f"  capital {cap:6d} USDT, {b:4d} EUR/month: {hurdle_pct_per_day(b, cap):.4f} %/day")
        for hours in (3, 10, 20):
            print(f"  capital {cap:6d} USDT, {hours:2d} h/week valued 20 EUR/h: "
                  f"{100 * hours * 20 / 7 / (cap * EUR_PER_USDT):.3f} %/day")

    print("== Sharpe needed for +1 %/day at a daily volatility budget ==")
    for vol in (0.14, 0.04, 0.02):
        print(f"  vol {vol:.2f}/day: annual Sharpe {(G_TARGET + 0.5 * vol * vol) / vol * math.sqrt(365):.1f}")


if __name__ == "__main__":
    main()
