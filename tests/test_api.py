"""End-to-end tests of the API using SYNTHETIC fixture data."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("api")
    mp = pytest.MonkeyPatch()
    mp.setenv("OA_DATABASE_URL", f"sqlite:///{d}/t.db")
    mp.setenv("OA_AUDIT_LOG", str(d / "audit.jsonl"))
    mp.delenv("TRADIER_SANDBOX_TOKEN", raising=False)
    mp.setenv("OA_DATA_PROVIDER", "fixture")
    from options_analyst import api
    api.ctx.cache_clear()
    yield TestClient(api.app)
    api.ctx.cache_clear()
    mp.undo()


def test_status_reports_synthetic_and_no_execution(client):
    s = client.get("/api/status").json()
    assert s["data_mode"] == "SYNTHETIC_FIXTURE"
    assert "DISABLED" in s["real_money_execution"]
    assert s["approved_strategies"] == 0
    assert client.get("/api/scan").json()["ideas"] == "NO QUALIFYING SETUPS"


def test_calculator_bull_call(client):
    body = {"ticker": "SPY", "underlying_price": 100, "valuation_date": "2026-12-04",
            "legs": [{"kind": "call", "quantity": 1, "strike": 100, "expiry": "2027-01-15", "premium": 5, "iv": 0.2},
                     {"kind": "call", "quantity": -1, "strike": 110, "expiry": "2027-01-15", "premium": 2, "iv": 0.2}]}
    r = client.post("/api/calculator", json=body).json()
    assert r["max_loss"] == 300 and r["max_profit"] == 700 and r["breakevens"] == [103.0]
    assert r["risk"]["decision"] == "APPROVED"
    assert [s["weeks"] for s in r["scenarios"]] == [2, 4]  # 8 weeks is past expiry, so omitted


def test_calculator_refuses_expired_leg(client):
    body = {"underlying_price": 100, "valuation_date": "2026-12-04",
            "legs": [{"kind": "call", "quantity": 1, "strike": 100, "expiry": "2026-11-20", "premium": 5}]}
    assert client.post("/api/calculator", json=body).status_code == 422


def test_calculator_rejects_risk_above_cap(client):
    body = {"underlying_price": 100, "risk_fraction": 0.05,
            "legs": [{"kind": "call", "quantity": 1, "strike": 100, "expiry": "2027-01-15", "premium": 5}]}
    assert client.post("/api/calculator", json=body).status_code == 422


def test_paper_flow_and_veto(client):
    client.post("/api/portfolios/LABORATORY/deposit", json={"amount": 100000})
    ch = client.get("/api/chain/SPY").json()
    calls = [c for c in ch["contracts"] if c["kind"] == "call"]
    legs = [{"occ_symbol": calls[10]["occ_symbol"], "quantity": 1}, {"occ_symbol": calls[12]["occ_symbol"], "quantity": -1}]
    r = client.post("/api/portfolios/LABORATORY/open", json={"symbol": "SPY", "expiry": ch["expiry"], "legs": legs})
    assert r.status_code == 200, r.text
    naked = client.post("/api/portfolios/LABORATORY/open",
                        json={"symbol": "SPY", "expiry": ch["expiry"], "legs": [legs[1]]})
    assert naked.status_code == 409 and naked.json()["detail"]["decision"] == "VETOED"
    pf = client.get("/api/portfolios").json()
    assert len(pf[0]["open_positions"]) == 1 and pf[1]["cash"] == 0


def test_market_views(client):
    assert len(client.get("/api/watchlist").json()["rows"]) == 12
    assert client.get("/api/regime").json()["labels"]
    assert client.get("/api/events?days=400").json()
    assert client.get("/").status_code == 200
    events = [a["event"] for a in client.get("/api/audit").json()]
    assert "paper.open" in events and "paper.vetoed" in events


def test_regime_survives_data_outage(client, monkeypatch):
    from options_analyst import api

    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(api.ctx()["provider"], "history", boom)
    r = client.get("/api/regime")
    assert r.status_code == 200 and r.json()["labels"] == ["UNCERTAIN"] and "DATA UNAVAILABLE" in r.json()["notes"][0]


def test_intel_endpoints_offline(client, monkeypatch, tmp_path):
    import httpx

    from options_analyst import api
    from options_analyst.intel.desk import IntelDesk
    from options_analyst.safety import SafeClient

    c = api.ctx()
    fake = SafeClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    desk = IntelDesk(c["settings"], c["store"], c["provider"], c["calendar"], client=fake,
                     scan_fn=lambda: {"ideas": "NO QUALIFYING SETUPS", "experimental": []})
    desk.editor.out_dir = tmp_path / "b"
    desk.flow.rec_root = tmp_path
    monkeypatch.setattr(api, "intel", lambda: desk)
    rep = client.post("/api/intel/news/collect").json()
    assert rep["new_items"] == 0 and all(s["error"] for s in rep["sources"])
    assert client.get("/api/intel/news").json() == []
    assert client.get("/api/intel/sentiment/SPY").json()["band"] == "INSUFFICIENT DATA"
    assert "intent_note" in client.get("/api/intel/flow/SPY").json()
    b = client.post("/api/intel/briefing?include_flow=false").json()
    assert "Morning briefing" in b["markdown"] and "Top stories" in b["markdown"]
    w = client.post("/api/intel/briefing?include_flow=false&include_sentiment=false&scope=week").json()
    assert w["markdown"].startswith("# Weekly briefing")
    assert client.post("/api/intel/briefing?scope=month").status_code == 422
    assert client.get(f"/api/intel/briefings/{b['id']}").json()["markdown"] == b["markdown"]
    assert client.get("/api/intel/briefings").json()[0]["id"] == w["id"]
    feats = client.get("/api/intel/features").json()["results"]
    assert {f["verdict"] for f in feats} == {"INSUFFICIENT DATA"}
    assert client.get("/api/intel/why/SPY").json()["caveat"]
    assert client.get("/api/status").json()["phase"] == 3
