"""Strategy & experiment registry and the Librarian's ledger (spec §5, §20).

- Family -> versions (frozen rules) -> experiments (one data/config run).
- Every action is an append-only ledger event. Nothing is ever deleted;
  rejected and retired strategies stay visible forever (WINNERS / LOSERS).
- Status changes follow a fixed state machine and role permissions:
  Inventor proposes, Backtester evaluates, Skeptic rejects/passes,
  Refiner revises (never touches the holdout), Owner approves.
- Integrity rules enforced in code:
  * a version whose rules match an already-rejected rule hash is refused
    (renamed failures are not new discoveries);
  * nothing evaluated only on SYNTHETIC data can leave development;
  * modeled-estimate evidence cannot reach approval: real paper probation is required;
  * the protected holdout can be opened once per family, only with owner authorization;
  * only the OWNER role can approve.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Integer, String, Table, insert, select, update

from ..audit import audit
from ..store import Store, metadata
from .strategies import StrategySpec

STATUSES = ("proposed", "development", "rejected", "validation", "final_pending", "probation",
            "awaiting_approval", "approved", "observation", "suspended", "retired")

# allowed transitions: from -> {to: roles allowed}
TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "proposed": {"development": {"backtester", "cio"}, "rejected": {"skeptic"}},
    "development": {"validation": {"skeptic"}, "rejected": {"skeptic"}},
    "validation": {"final_pending": {"skeptic"}, "rejected": {"skeptic"}},
    "final_pending": {"probation": {"skeptic"}, "rejected": {"skeptic"}},
    "probation": {"awaiting_approval": {"cio"}, "rejected": {"skeptic"}, "suspended": {"risk_manager", "health_monitor"}},
    "awaiting_approval": {"approved": {"owner"}, "rejected": {"owner", "skeptic"}},
    "approved": {"observation": {"health_monitor"}, "suspended": {"risk_manager", "health_monitor", "owner"},
                 "retired": {"owner"}},
    "observation": {"approved": {"owner"}, "suspended": {"risk_manager", "health_monitor", "owner"}},
    "suspended": {"retired": {"owner"}, "approved": {"owner"}},  # never automatic reactivation
    "rejected": {}, "retired": {},
}

versions = Table(
    "strategy_versions", metadata,
    Column("id", Integer, primary_key=True),
    Column("family", String(64), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("rule_hash", String(32), nullable=False, index=True),
    Column("spec", JSON, nullable=False),
    Column("status", String(24), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("parent_id", Integer),
)

experiments = Table(
    "experiments", metadata,
    Column("id", Integer, primary_key=True),
    Column("version_id", Integer, nullable=False, index=True),
    Column("kind", String(24), nullable=False),  # development | walk_forward | oos | stress | random_benchmark | holdout
    Column("data_label", String(64), nullable=False),
    Column("window_start", String(10)), Column("window_end", String(10)),
    Column("params", JSON), Column("metrics", JSON), Column("verdict", JSON),
    Column("code_version", String(64)), Column("seed", Integer),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

ledger = Table(
    "ledger_events", metadata,
    Column("id", Integer, primary_key=True),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("family", String(64), index=True), Column("version_id", Integer),
    Column("actor", String(24), nullable=False), Column("event", String(48), nullable=False),
    Column("detail", JSON),
)

holdout_access = Table(
    "holdout_access", metadata,
    Column("family", String(64), primary_key=True),
    Column("authorized_by", String(24), nullable=False),
    Column("used_at", DateTime(timezone=True), nullable=False),
)


class PermissionDenied(PermissionError):
    pass


class DuplicateStrategy(ValueError):
    pass


def code_version() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _now():
    return datetime.now(timezone.utc)


class Registry:
    def __init__(self, store: Store):
        self.store = store
        metadata.create_all(store.engine)

    # ---- Librarian ----------------------------------------------------
    def log(self, actor: str, event: str, family: str | None = None, version_id: int | None = None, **detail) -> None:
        with self.store.engine.begin() as c:
            c.execute(insert(ledger).values(ts=_now(), family=family, version_id=version_id, actor=actor,
                                            event=event, detail=json.loads(json.dumps(detail, default=str))))
        audit(f"lab.{event}", {"family": family, "version_id": version_id, "actor": actor})

    def ledger(self, family: str | None = None, limit: int = 500) -> list[dict]:
        q = select(ledger).order_by(ledger.c.id.desc()).limit(limit)
        if family:
            q = q.where(ledger.c.family == family)
        with self.store.engine.connect() as c:
            return [dict(r) for r in c.execute(q).mappings().all()]

    # ---- versions -----------------------------------------------------
    def register(self, spec: StrategySpec, actor: str = "inventor", parent_id: int | None = None) -> int:
        if actor not in ("inventor", "refiner"):
            raise PermissionDenied(f"{actor} cannot register strategies")
        with self.store.engine.connect() as c:
            same = c.execute(select(versions).where(versions.c.rule_hash == spec.rule_hash)).mappings().all()
        for row in same:
            if row["status"] == "rejected":
                self.log(actor, "duplicate_of_rejected_refused", spec.family, row["id"], rule_hash=spec.rule_hash)
                raise DuplicateStrategy(f"Rules identical to rejected version #{row['id']} ({row['family']} v{row['version']})")
            raise DuplicateStrategy(f"Rules identical to existing version #{row['id']} ({row['status']})")
        with self.store.engine.begin() as c:
            vid = c.execute(insert(versions).values(
                family=spec.family, version=spec.version, rule_hash=spec.rule_hash, spec=spec.to_json(),
                status="proposed", created_at=_now(), parent_id=parent_id)).inserted_primary_key[0]
        self.log(actor, "registered", spec.family, vid, rule_hash=spec.rule_hash, hypothesis=spec.hypothesis,
                 params=spec.params, param_grid=spec.param_grid)
        return vid

    def get(self, vid: int) -> dict:
        with self.store.engine.connect() as c:
            r = c.execute(select(versions).where(versions.c.id == vid)).mappings().first()
        if not r:
            raise KeyError(vid)
        return dict(r)

    def spec(self, vid: int) -> StrategySpec:
        return StrategySpec.from_json(self.get(vid)["spec"])

    def all_versions(self) -> list[dict]:
        with self.store.engine.connect() as c:
            return [dict(r) for r in c.execute(select(versions).order_by(versions.c.id)).mappings().all()]

    def family_versions(self, family: str) -> list[dict]:
        return [v for v in self.all_versions() if v["family"] == family]

    def transition(self, vid: int, to: str, actor: str, reason: str, evidence: dict | None = None) -> None:
        row = self.get(vid)
        frm = row["status"]
        allowed = TRANSITIONS.get(frm, {})
        if to not in allowed:
            raise PermissionDenied(f"Illegal transition {frm} -> {to}")
        if actor not in allowed[to]:
            raise PermissionDenied(f"Role '{actor}' cannot move a strategy from {frm} to {to}")
        labels = self.data_labels(vid)
        if to in ("validation", "final_pending", "probation") and any("SYNTHETIC" in l for l in labels):
            raise PermissionDenied("Evidence includes SYNTHETIC data; it cannot leave development")
        if to == "awaiting_approval":
            prob = (evidence or {}).get("probation") or {}
            if not prob.get("meets_minimum"):
                raise PermissionDenied("Paper probation minimum (weeks and trades on real data) not met")
        with self.store.engine.begin() as c:
            c.execute(update(versions).where(versions.c.id == vid).values(status=to))
        self.log(actor, f"status:{frm}->{to}", row["family"], vid, reason=reason, evidence=evidence or {})

    # ---- experiments --------------------------------------------------
    def record_experiment(self, vid: int, kind: str, data_label: str, window: tuple, params: dict,
                          metrics: dict, verdict: dict | None = None, seed: int | None = None,
                          actor: str = "backtester") -> int:
        if kind == "holdout" and actor != "skeptic":
            raise PermissionDenied("Only the Skeptic runs the protected holdout")
        with self.store.engine.begin() as c:
            eid = c.execute(insert(experiments).values(
                version_id=vid, kind=kind, data_label=data_label, window_start=str(window[0]), window_end=str(window[1]),
                params=params, metrics=json.loads(json.dumps(metrics, default=str)),
                verdict=json.loads(json.dumps(verdict, default=str)) if verdict else None,
                code_version=code_version(), seed=seed, created_at=_now())).inserted_primary_key[0]
        row = self.get(vid)
        self.log(actor, f"experiment:{kind}", row["family"], vid, experiment_id=eid, data_label=data_label,
                 window=[str(w) for w in window], headline={k: metrics.get(k) for k in
                 ("trades", "expectancy_ror", "win_rate", "profit_factor", "max_drawdown") if k in metrics})
        return eid

    def experiments_for(self, vid: int) -> list[dict]:
        with self.store.engine.connect() as c:
            q = select(experiments).where(experiments.c.version_id == vid).order_by(experiments.c.id)
            return [dict(r) for r in c.execute(q).mappings().all()]

    def data_labels(self, vid: int) -> set[str]:
        return {e["data_label"] for e in self.experiments_for(vid)}

    def count_trials(self, family: str) -> int:
        """All variants ever evaluated in development for a family (multiple testing)."""
        ids = [v["id"] for v in self.family_versions(family)]
        with self.store.engine.connect() as c:
            rows = c.execute(select(experiments.c.version_id, experiments.c.params)
                             .where(experiments.c.version_id.in_(ids))
                             .where(experiments.c.kind == "development")).all()
        # each (version, parameter point) is a distinct trial: refinements count too
        return max(len({(r[0], json.dumps(r[1], sort_keys=True)) for r in rows}), 1)

    # ---- protected holdout ---------------------------------------------
    def open_holdout(self, family: str, authorized_by: str) -> None:
        if authorized_by != "owner":
            raise PermissionDenied("Only the owner can authorize opening the protected holdout")
        with self.store.engine.begin() as c:
            if c.execute(select(holdout_access).where(holdout_access.c.family == family)).first():
                raise PermissionDenied(f"Holdout for {family} was already consumed; revisions need new or prospective data")
            c.execute(insert(holdout_access).values(family=family, authorized_by=authorized_by, used_at=_now()))
        self.log("owner", "holdout_opened", family)

    def holdout_used(self, family: str) -> bool:
        with self.store.engine.connect() as c:
            return c.execute(select(holdout_access).where(holdout_access.c.family == family)).first() is not None

    # ---- views --------------------------------------------------------
    def winners_losers(self) -> dict:
        out = {"winners": [], "in_progress": [], "losers": []}
        for v in self.all_versions():
            exps = self.experiments_for(v["id"])
            last_verdict = next((e["verdict"] for e in reversed(exps) if e["verdict"]), None)
            item = {"id": v["id"], "family": v["family"], "version": v["version"], "name": v["spec"]["name"],
                    "status": v["status"], "rule_hash": v["rule_hash"], "hypothesis": v["spec"]["hypothesis"],
                    "structure": v["spec"]["structure"], "params": v["spec"]["params"],
                    "data_labels": sorted({e["data_label"] for e in exps}),
                    "experiments": [{"id": e["id"], "kind": e["kind"], "window": [e["window_start"], e["window_end"]],
                                     "params": e["params"], "data_label": e["data_label"],
                                     "metrics": {k: e["metrics"].get(k) for k in ("trades", "expectancy_ror", "win_rate",
                                                 "profit_factor", "max_drawdown", "sharpe_annualized")} if e["metrics"] else {},
                                     "code_version": e["code_version"]} for e in exps],
                    "verdict": last_verdict}
            if v["status"] in ("approved", "observation"):
                out["winners"].append(item)
            elif v["status"] in ("rejected", "retired", "suspended"):
                out["losers"].append(item)
            else:
                out["in_progress"].append(item)
        return out
