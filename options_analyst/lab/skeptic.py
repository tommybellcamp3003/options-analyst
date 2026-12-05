"""Skeptic (Agent 03): independent statistical tests that try to REJECT a
strategy. Pure functions; deterministic for a given seed.

- Deflated Sharpe Ratio (Bailey & Lopez de Prado 2014): probability the true
  Sharpe is > 0 after accounting for the number of variants tried, skew and
  fat tails.
- Probability of Backtest Overfitting via CSCV (Bailey, Borwein, Lopez de
  Prado & Zhu 2015).
- Moving-block bootstrap of mean return on risk (keeps serial dependence).
- Random-entry benchmark: same structure and exits, random entry days.
"""
from __future__ import annotations

import itertools
import math
import random
import statistics as st
from collections.abc import Sequence
from statistics import NormalDist

EULER_GAMMA = 0.5772156649
N = NormalDist()


def moments(r: Sequence[float]) -> tuple[float, float, float, float]:
    """mean, stdev, skewness, (non-excess) kurtosis."""
    n = len(r)
    m = st.fmean(r)
    sd = st.pstdev(r)
    if sd == 0:
        return m, 0.0, 0.0, 3.0
    skew = sum(((x - m) / sd) ** 3 for x in r) / n
    kurt = sum(((x - m) / sd) ** 4 for x in r) / n
    return m, st.stdev(r) if n > 1 else 0.0, skew, kurt


def expected_max_sharpe(n_trials: int, var_sr: float) -> float:
    """Expected maximum Sharpe among n_trials unskilled variants."""
    if n_trials <= 1:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER_GAMMA) * N.inv_cdf(1 - 1 / n_trials)
                                + EULER_GAMMA * N.inv_cdf(1 - 1 / (n_trials * math.e)))


def deflated_sharpe(r: Sequence[float], n_trials: int, var_sr: float | None = None) -> dict:
    """``r``: per-trade returns. ``var_sr``: variance of per-trade Sharpe across
    the variants tried (if unknown, uses the null approximation 1/len(r))."""
    n = len(r)
    if n < 3:
        return {"dsr": None, "reason": "fewer than 3 trades"}
    m, sd, skew, kurt = moments(r)
    if sd == 0:
        return {"dsr": None, "reason": "zero variance"}
    sr = m / sd
    v = var_sr if var_sr and var_sr > 0 else 1.0 / n
    sr0 = expected_max_sharpe(n_trials, v)
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if denom <= 0:
        return {"dsr": None, "reason": "non-positive variance term"}
    z = (sr - sr0) * math.sqrt(n - 1) / math.sqrt(denom)
    return {"dsr": round(N.cdf(z), 4), "sharpe_per_trade": round(sr, 4), "sr_benchmark": round(sr0, 4),
            "n_trials": n_trials, "skew": round(skew, 3), "kurtosis": round(kurt, 3)}


def block_bootstrap_mean(r: Sequence[float], block: int = 5, iters: int = 2000, seed: int = 7) -> dict:
    n = len(r)
    if n < 5:
        return {"ci90": None, "p_mean_le_0": None, "reason": "fewer than 5 trades"}
    rng = random.Random(seed)
    block = max(1, min(block, n))
    starts = n - block + 1
    means = []
    for _ in range(iters):
        sample: list[float] = []
        while len(sample) < n:
            s = rng.randrange(starts)
            sample.extend(r[s:s + block])
        means.append(st.fmean(sample[:n]))
    means.sort()
    lo, hi = means[int(0.05 * iters)], means[int(0.95 * iters) - 1]
    p = sum(1 for x in means if x <= 0) / iters
    return {"ci90": [round(lo, 4), round(hi, 4)], "p_mean_le_0": round(p, 4), "iters": iters, "block": block, "seed": seed}


def pbo_cscv(matrix: Sequence[Sequence[float]], s: int | None = None) -> dict:
    """``matrix[v][b]``: performance (e.g. mean return on risk) of variant v in
    time block b. Splits the blocks into all half/half combinations; for each,
    picks the best in-sample variant and records its out-of-sample rank.
    PBO = share of splits where that pick ranks in the bottom half OOS."""
    V = len(matrix)
    if V < 2:
        return {"pbo": None, "reason": "need at least 2 variants"}
    S = len(matrix[0]) if s is None else s
    if S < 4 or S % 2:
        return {"pbo": None, "reason": "need an even number (>=4) of blocks"}
    blocks = list(range(S))
    logits = []
    for is_set in itertools.combinations(blocks, S // 2):
        oos = [b for b in blocks if b not in is_set]
        is_perf = [st.fmean(matrix[v][b] for b in is_set) for v in range(V)]
        oos_perf = [st.fmean(matrix[v][b] for b in oos) for v in range(V)]
        best = max(range(V), key=lambda v: is_perf[v])
        rank = sum(1 for x in oos_perf if x <= oos_perf[best]) / (V + 1)
        rank = min(max(rank, 1e-6), 1 - 1e-6)
        logits.append(math.log(rank / (1 - rank)))
    pbo = sum(1 for l in logits if l <= 0) / len(logits)
    return {"pbo": round(pbo, 4), "splits": len(logits), "variants": V, "blocks": S}


def evaluate(oos: dict, dev: dict, gates: dict, extra: dict) -> dict:
    """Apply hard gates. ``oos``/``dev`` are metrics.summarize outputs; ``extra``
    holds DSR, bootstrap, PBO, stress and benchmark results. Returns a verdict
    with every failed gate listed. Gates cannot be overridden by scores."""
    fails, passes = [], []

    def gate(ok: bool | None, name: str, detail: str):
        if ok is None:
            fails.append(f"{name}: not computable ({detail})")
        elif ok:
            passes.append(f"{name}: {detail}")
        else:
            fails.append(f"{name}: {detail}")

    gate(dev.get("trades", 0) >= gates["min_dev_trades"], "dev sample size", f"{dev.get('trades', 0)} trades (min {gates['min_dev_trades']})")
    gate(oos.get("trades", 0) >= gates["min_oos_trades"], "out-of-sample size", f"{oos.get('trades', 0)} trades (min {gates['min_oos_trades']})")
    e = oos.get("expectancy_ror")
    gate(None if e is None else e > gates["min_expectancy_ror"], "OOS expectancy", f"{e} return on risk per trade (min > {gates['min_expectancy_ror']})")
    pf = oos.get("profit_factor")
    gate(None if pf is None else pf >= gates["min_profit_factor"], "OOS profit factor", f"{pf} (min {gates['min_profit_factor']})")
    dd = oos.get("max_drawdown")
    gate(None if dd is None else dd <= gates["max_drawdown"], "OOS max drawdown", f"{dd} (max {gates['max_drawdown']}) at {oos.get('risk_fraction_assumed')} risk per trade")
    wf = extra.get("walk_forward_expectancy")
    gate(None if wf is None else wf > 0, "walk-forward expectancy", f"{wf}")
    dsr = (extra.get("dsr") or {}).get("dsr")
    gate(None if dsr is None else dsr >= gates["min_dsr"], "deflated Sharpe", f"{dsr} (min {gates['min_dsr']}, trials {extra.get('dsr', {}).get('n_trials')})")
    bp = (extra.get("bootstrap") or {}).get("p_mean_le_0")
    gate(None if bp is None else bp <= gates["max_bootstrap_p"], "bootstrap", f"P(mean <= 0) = {bp} (max {gates['max_bootstrap_p']})")
    pbo = (extra.get("pbo") or {}).get("pbo")
    gate(None if pbo is None else pbo <= gates["max_pbo"], "overfitting (PBO)", f"{pbo} (max {gates['max_pbo']})")
    se = extra.get("stress_expectancy")
    gate(None if se is None else se > 0, "2x cost stress", f"OOS expectancy {se} with doubled spreads")
    nt = oos.get("expectancy_without_top5pct")
    gate(None if nt is None else nt > 0, "profit concentration", f"expectancy without top 5% of trades = {nt}")
    rb = extra.get("random_benchmark_p")
    gate(None if rb is None else rb <= gates["max_random_benchmark_p"], "beats random entries", f"share of random-entry runs with >= expectancy = {rb}")
    ps = extra.get("param_neighbor_share")
    gate(None if ps is None else ps >= gates["min_param_neighbor_share"], "parameter stability", f"{ps} of neighbouring settings profitable in dev")
    return {"verdict": "PASS" if not fails else "FAIL", "failed": fails, "passed": passes}
