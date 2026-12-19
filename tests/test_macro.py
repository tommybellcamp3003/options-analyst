import os
from datetime import date

import httpx
import pytest

from options_analyst.config import Settings
from options_analyst.data import macro
from options_analyst.safety import BlockedRequest, check_url

TREASURY = 'Date,"1 Mo","3 Mo","6 Mo"\n12/18/2026,4.31,4.42,4.61\n12/17/2026,4.31,4.40,4.60\n'


def cboe(v9, v, v3):
    return {"VIX9D": v9, "VIX": v, "VIX3M": v3}


def transport(vals=cboe(14.29, 17.39, 20.29), fail=False):
    def h(req: httpx.Request):
        if fail:
            return httpx.Response(503)
        if req.url.host == "home.treasury.gov":
            return httpx.Response(200, text=TREASURY)
        idx = req.url.path.rsplit("/", 1)[-1].replace("_History.csv", "")
        return httpx.Response(200, text=f"DATE,OPEN,HIGH,LOW,CLOSE\n12/18/2026,1,1,1,{vals[idx]}\n")
    return httpx.MockTransport(h)


def test_treasury_rate_latest_3m(tmp_path):
    t = macro.treasury_3m(today=date(2026, 12, 19), transport=transport(), root=tmp_path)
    assert t["rate"] == pytest.approx(0.0442) and t["as_of"] == date(2026, 12, 18)


def test_apply_live_rate_and_override(tmp_path, monkeypatch):
    monkeypatch.delenv("OA_RISK_FREE_RATE", raising=False)
    s = Settings(data_provider="tradier", tradier_token="x")
    macro.apply_live_rate(s, transport=transport(), root=tmp_path)
    assert s.risk_free_rate == pytest.approx(0.0442) and "Treasury" in s.rate_source
    monkeypatch.setenv("OA_RISK_FREE_RATE", "0.05")
    s2 = Settings(risk_free_rate=0.05, data_provider="tradier", tradier_token="x")
    macro.apply_live_rate(s2, transport=transport(), root=tmp_path)
    assert s2.risk_free_rate == 0.05 and "OA_RISK_FREE_RATE" in s2.rate_source


def test_rate_falls_back_to_default_when_unavailable(tmp_path, monkeypatch):
    monkeypatch.delenv("OA_RISK_FREE_RATE", raising=False)
    s = Settings(data_provider="tradier", tradier_token="x")
    macro.apply_live_rate(s, transport=transport(fail=True), root=tmp_path)
    assert s.risk_free_rate == 0.04 and "unavailable" in s.rate_source


def test_stale_copy_used_when_download_fails(tmp_path):
    macro.treasury_3m(today=date(2026, 12, 19), transport=transport(), root=tmp_path)
    for f in tmp_path.rglob("*.csv"):
        os.utime(f, (0, 0))  # make it old
    t = macro.treasury_3m(today=date(2026, 12, 19), transport=transport(fail=True), root=tmp_path)
    assert t["rate"] == pytest.approx(0.0442)


@pytest.mark.parametrize("vals,shape", [
    (cboe(14, 17, 20), "CONTANGO"), (cboe(19, 17, 20), "SHORT_TERM_SPIKE"), (cboe(30, 28, 24), "BACKWARDATION")])
def test_vix_term_shapes(tmp_path, vals, shape):
    vt = macro.vix_term_structure(transport=transport(vals), root=tmp_path)
    assert vt["available"] and vt["shape"] == shape and vt["vix"] == vals["VIX"]


def test_vix_term_unavailable(tmp_path):
    assert macro.vix_term_structure(transport=transport(fail=True), root=tmp_path)["available"] is False


def test_allowlist_paths():
    check_url("GET", "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")
    check_url("GET", "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all")
    with pytest.raises(BlockedRequest):
        check_url("GET", "https://home.treasury.gov/admin")


def test_treasury_skips_non_numeric_rows():
    text = 'Date,"3 Mo"\n12/19/2026,N/A\n12/18/2026,4.42\n'
    assert macro.parse_treasury(text) == (date(2026, 12, 18), pytest.approx(0.0442))


def test_failure_backoff_skips_repeat_downloads(tmp_path):
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503)
    t = httpx.MockTransport(h)
    macro.cboe_series("VIX", transport=t, root=tmp_path)
    macro.cboe_series("VIX", transport=t, root=tmp_path)
    assert len(calls) == 1
