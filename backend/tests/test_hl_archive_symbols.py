"""HL coin -> Binance / OKX / Bybit symbol rules, k-prefixed units, native coins, weights."""

import pytest

from research.datakit.hyperliquid_archive import fetch, symbols


@pytest.mark.parametrize(
    "coin,binance",
    [
        ("BTC", ["BTCUSDT"]),
        ("kPEPE", ["1000PEPEUSDT"]),
        ("kBONK", ["1000BONKUSDT"]),
        ("kSHIB", ["1000SHIBUSDT"]),
        ("kFLOKI", ["1000FLOKIUSDT"]),
        ("kLUNC", ["1000LUNCUSDT"]),
        ("MATIC", ["MATICUSDT", "POLUSDT"]),
        ("FTM", ["FTMUSDT", "SUSDT"]),
        ("HYPE", ["HYPEUSDT"]),
    ],
)
def test_binance_candidates(coin, binance):
    assert symbols.binance_candidates(coin) == binance


def test_k_prefix_detection_does_not_catch_ordinary_tickers():
    assert symbols.is_k_coin("kPEPE") and symbols.is_k_coin("kNEIRO")
    assert not symbols.is_k_coin("KAS") and not symbols.is_k_coin("kaito") and not symbols.is_k_coin("BTC")


def test_okx_quotes_per_unit_so_k_coins_are_scaled_by_1000_and_bybit_follows_binance():
    assert symbols.okx_inst("kPEPE") == ("PEPE-USDT-SWAP", 1000.0)
    assert symbols.okx_inst("SOL") == ("SOL-USDT-SWAP", 1.0)
    assert symbols.bybit_symbol("kPEPE") == ("1000PEPEUSDT", 1.0)
    assert symbols.bybit_symbol("kSHIB") == ("SHIB1000USDT", 1.0)
    assert symbols.bybit_symbol("ETH") == ("ETHUSDT", 1.0)


def test_symbol_map_is_deterministic_and_complete():
    m = symbols.build_symbol_map(["kBONK", "BTC", "BTC"])
    assert list(m) == ["BTC", "kBONK"] and m["kBONK"]["k_prefixed"] and m["kBONK"]["okx_scale"] == 1000.0
    assert symbols.build_symbol_map(["BTC", "kBONK"]) == m


def test_c3_weights_and_renormalisation():
    assert symbols.C3_WEIGHTS == {"binance": 3, "okx": 2, "bybit": 2, "gate": 1, "mexc": 1}
    w = symbols.renormalised_weights(["binance", "okx", "bybit"])
    assert w == pytest.approx({"binance": 3 / 7, "okx": 2 / 7, "bybit": 2 / 7}) and sum(w.values()) == pytest.approx(1)
    assert symbols.renormalised_weights(["binance"]) == {"binance": 1.0}
    assert symbols.renormalised_weights(["okx", "bybit"]) == pytest.approx({"okx": 0.5, "bybit": 0.5})
    assert symbols.renormalised_weights([]) == {}


def test_h5_days_list_is_the_registered_one():
    h5 = fetch.load_h5_days()
    assert (
        len(h5) == 2724
        and h5["coin"].nunique() == 147
        and h5["day"].min() == "2023-03-15"
        and h5["day"].max() == "2025-12-31"
    )
    w = h5[h5["day"].isin(fetch.CRASH_GRID_DAYS)]
    assert len(w) == 78 and w["coin"].nunique() == 37
    cc = fetch.crash_coins(h5)
    assert set(fetch.MAJORS) <= set(cc) and set(w["coin"]) <= set(cc)
    # native coins without a CEX perp are part of the window set (their HL columns are still produced)
    assert "LAUNCHCOIN" in cc and "MNT" in cc
