import json
from datetime import date

import httpx
import pytest

from options_analyst.data import positioning as P
from options_analyst.intel.briefing import render_positioning
from options_analyst.safety import BlockedRequest, check_url

TODAY = date(2026, 12, 18)  # Friday


def finra_text(ratio):
    total = 1000
    return ("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"
            f"20261218|AAPL|{ratio * total}|0|{total}|B,Q,N\n20261218|ZZZ|1|0|2|Q\n")


def finra_transport(calls, latest=0.70, base=0.50):
    def h(req):
        calls.append(req.url.path)
        ymd = req.url.path.rsplit("shvol", 1)[1][:8]
        if ymd == "20261218":
            return httpx.Response(200, text=finra_text(latest))
        if ymd == "20261217":
            return httpx.Response(403, text="<Error/>")  # missing day
        return httpx.Response(200, text=finra_text(base))
    return httpx.MockTransport(h)


def test_finra_flags_jump_and_caches(tmp_path):
    calls = []
    out = P.finra_short_volume(["AAPL"], today=TODAY, transport=finra_transport(calls), root=tmp_path)
    r = out["rows"][0]
    assert out["as_of"] == "2026-12-18" and out["days_in_average"] == 10
    assert r["short_ratio"] == 0.7 and r["avg_10d"] == 0.5 and r["flag"] == "UNUSUAL_HIGH"
    n = len(calls)
    P.finra_short_volume(["AAPL"], today=TODAY, transport=finra_transport(calls), root=tmp_path)
    assert len(calls) == n  # published days cached forever, missing day remembered


def test_finra_unavailable(tmp_path):
    t = httpx.MockTransport(lambda r: httpx.Response(500))
    assert P.finra_short_volume(["AAPL"], today=TODAY, transport=t, root=tmp_path)["available"] is False


def cftc_rows(nets):
    return [{"report_date_as_yyyy_mm_dd": f"2026-12-{16 - i:02d}T00:00:00.000", "lev_money_positions_long": str(100 + n),
             "lev_money_positions_short": "100", "asset_mgr_positions_long": "50", "asset_mgr_positions_short": "10",
             "open_interest_all": "1000"} for i, n in enumerate(nets)]


def test_cftc_summary_percentile_and_reading():
    s = P.summarize_cftc(cftc_rows([90, 10, 0, 50]))
    assert s["lev_funds_net"] == 90 and s["lev_funds_net_change_1w"] == 80
    assert s["lev_funds_percentile_1y"] == 1.0 and "more long" in s["reading"]
    assert "more short" in P.summarize_cftc(cftc_rows([0, 90, 50]))["reading"]


def test_cftc_fetch_cache_and_fallback(tmp_path):
    calls = []

    def h(req):
        calls.append(req.url.params["cftc_contract_market_code"])
        return httpx.Response(200, json=cftc_rows([5, 1, 9]))
    out = P.cftc_positioning(transport=httpx.MockTransport(h), root=tmp_path)
    assert out["available"] and sorted(calls) == sorted(c for c, _ in P.CFTC_CONTRACTS.values())
    P.cftc_positioning(transport=httpx.MockTransport(h), root=tmp_path)
    assert len(calls) == 4


def test_render_positioning_lines(tmp_path):
    pos = {"cftc": {"available": True, "rows": [{"contract": "E-mini S&P 500", "report_date": "2026-12-16",
                                                  "lev_funds_net": -5, "lev_funds_net_change_1w": 2,
                                                  "asset_mgr_net": 9, "reading": "x"}]},
           "finra": {"available": True, "as_of": "2026-12-18", "rows": [
               {"symbol": "AAPL", "short_ratio": 0.7, "avg_10d": 0.5, "change_vs_avg": 0.2, "flag": "UNUSUAL_HIGH"}]}}
    md = "\n".join(render_positioning(pos))
    assert "hedge funds net -5" in md and "AAPL 70%" in md and "above its 10-day" in md
    assert render_positioning({}) == []


def test_allowlist():
    check_url("GET", "https://cdn.finra.org/equity/regsho/daily/CNMSshvol20261218.txt")
    check_url("GET", "https://publicreporting.cftc.gov/resource/gpe5-46if.json")
    with pytest.raises(BlockedRequest):
        check_url("GET", "https://publicreporting.cftc.gov/resource/other.json")


def test_finra_cache_merges_symbol_sets(tmp_path):
    calls = []
    P.finra_short_volume(["AAPL"], today=TODAY, transport=finra_transport(calls), root=tmp_path)
    P.finra_short_volume(["ZZZ"], today=TODAY, transport=finra_transport(calls), root=tmp_path)
    n = len(calls)
    P.finra_short_volume(["AAPL"], today=TODAY, transport=finra_transport(calls), root=tmp_path)
    assert len(calls) == n  # AAPL rows were kept when ZZZ was added


def test_finra_one_bad_day_does_not_drop_others(tmp_path):
    def h(req):
        if "20261216" in req.url.path:
            raise httpx.ConnectError("boom")
        return httpx.Response(200, text=finra_text(0.5))
    out = P.finra_short_volume(["AAPL"], today=TODAY, transport=httpx.MockTransport(h), root=tmp_path)
    assert out["available"] and out["days_in_average"] == 10


def test_cftc_bad_shape_is_unavailable_not_crash(tmp_path):
    t = httpx.MockTransport(lambda r: httpx.Response(200, json={"error": "throttled"}))
    assert P.cftc_positioning(transport=t, root=tmp_path)["available"] is False


def test_safe_positioning_isolates_failures(monkeypatch):
    monkeypatch.setattr(P, "finra_short_volume", lambda u: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(P, "cftc_positioning", lambda: {"available": True, "rows": []})
    out = P.safe_positioning(["AAPL"])
    assert out["finra"]["available"] is False and out["cftc"]["available"] is True
