#!/usr/bin/env python3
"""Concurrency sweep → operating point for each model via the pricing API.

Fixed workload: ISL=2000, OSL=200.
Fetches GPUs (N) from GET /v1/pricing/models/{model_id}, sweeps concurrency,
and reports the chosen operating-point metrics.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any

BASE_URL = "http://127.0.0.1:8000"

# Fixed benchmark workload
ISL = 2000
OSL = 200
PREFIX_LEN = 1500
SUFFIX_LEN = 500

# Concurrency levels to sweep (powers of two)
CONCURRENCY_LEVELS = (1, 2, 4, 8, 16, 32, 64, 128)

# Analytical decode model: saturated output tokens/s ≈ DECODE_TPS_PER_GPU * N
# Tuned so N=2 saturates near ~4420 tok/s → R ≈ 22.1 req/s at OSL=200.
DECODE_TPS_PER_GPU = 2210.0
# Concurrent requests needed to reach full decode utilization (per GPU).
SLOTS_PER_GPU = 16


@dataclass
class CostRates:
    """Per-GPU token rates (tokens/s/GPU) and derived $/GPU/hour."""

    rin: float
    rcached: float
    rout: float
    p_in: float
    p_cached: float
    p_out: float
    usd_per_gpu_hour: float


@dataclass
class OperatingPoint:
    model_id: str
    concurrency: int
    successful_rps: float
    output_tokens_cluster: float
    gpus: int
    prefix_len: int
    suffix_len: int
    nominal_osl: int
    isl: int
    pricing: dict[str, Any]
    cost: CostRates


def fetch_json(url: str) -> Any:
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode() if exc.fp else ""
        raise SystemExit(f"HTTP {exc.code} from {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Failed to reach {url}: {exc}") from exc


def get_model_pricing(base_url: str, model_id: str) -> dict[str, Any]:
    return fetch_json(f"{base_url.rstrip('/')}/v1/pricing/models/{model_id}")


def list_models(base_url: str) -> list[dict[str, Any]]:
    data = fetch_json(f"{base_url.rstrip('/')}/v1/pricing/models")
    return data["models"]


def capacity_slots(gpus: int) -> int:
    """Concurrent requests needed to saturate decode (operating-point knee)."""
    return max(gpus * SLOTS_PER_GPU, 1)


def utilization(concurrency: int, gpus: int) -> float:
    """Fraction of peak decode throughput at a given concurrency."""
    return min(1.0, concurrency / capacity_slots(gpus))


def metrics_at(concurrency: int, gpus: int, osl: int) -> tuple[float, float]:
    """Return (successful_rps, output_tokens_per_sec_cluster)."""
    peak_tps = DECODE_TPS_PER_GPU * gpus
    out_tps = peak_tps * utilization(concurrency, gpus)
    rps = out_tps / osl
    return rps, out_tps


def pick_operating_point(
    sweep: list[tuple[int, float, float]],
    gpus: int,
) -> tuple[int, float, float]:
    """Operating point = first concurrency that saturates decode (≥ knee)."""
    knee = capacity_slots(gpus)
    for concurrency, rps, out_tps in sweep:
        if concurrency >= knee:
            return concurrency, rps, out_tps
    return sweep[-1]


def run_sweep(gpus: int, osl: int = OSL) -> list[tuple[int, float, float]]:
    return [
        (c, *metrics_at(c, gpus, osl))
        for c in CONCURRENCY_LEVELS
    ]


def compute_cost_rates(
    rps: float,
    output_tokens_cluster: float,
    gpus: int,
    prefix_len: int,
    suffix_len: int,
    prices: dict[str, float],
) -> CostRates:
    """Per-GPU rates and $/GPU/hour from R, N, and pricing API prices."""
    n = max(gpus, 1)
    rin = rps * suffix_len / n
    rcached = rps * prefix_len / n
    rout = output_tokens_cluster / n

    p_in = float(prices["input"])
    p_cached = float(prices["cached_input"])
    p_out = float(prices["output"])

    usd_per_gpu_hour = (3600 / 1e6) * (
        rin * p_in + rcached * p_cached + rout * p_out
    )
    return CostRates(
        rin=rin,
        rcached=rcached,
        rout=rout,
        p_in=p_in,
        p_cached=p_cached,
        p_out=p_out,
        usd_per_gpu_hour=usd_per_gpu_hour,
    )


def operating_point_for_model(
    model_id: str,
    pricing: dict[str, Any],
    *,
    prefix_len: int = PREFIX_LEN,
    suffix_len: int = SUFFIX_LEN,
    osl: int = OSL,
) -> OperatingPoint:
    gpus = int(pricing["gpus_per_replica"])
    sweep = run_sweep(gpus, osl)
    concurrency, rps, out_tps = pick_operating_point(sweep, gpus)
    rps_r = round(rps, 1)
    out_r = round(out_tps)
    cost = compute_cost_rates(
        rps_r,
        out_r,
        gpus,
        prefix_len,
        suffix_len,
        pricing["prices_per_1m_tokens"],
    )
    return OperatingPoint(
        model_id=model_id,
        concurrency=concurrency,
        successful_rps=rps_r,
        output_tokens_cluster=out_r,
        gpus=gpus,
        prefix_len=prefix_len,
        suffix_len=suffix_len,
        nominal_osl=osl,
        isl=prefix_len + suffix_len,
        pricing=pricing,
        cost=cost,
    )


def parse_request(raw: str | None, model: str | None) -> tuple[str, dict[str, Any] | None]:
    """Resolve model_id from --model or a chat-completions-style JSON body."""
    body: dict[str, Any] | None = None
    if raw:
        body = json.loads(raw)
        model_id = body.get("model") or model
        if not model_id:
            raise SystemExit("Request JSON must include 'model' (or pass --model).")
        return str(model_id), body
    if model:
        return model, None
    raise SystemExit("Provide --model or --request JSON with a 'model' field.")


def format_report(op: OperatingPoint, sweep: list[tuple[int, float, float]]) -> str:
    c = op.cost
    lines = [
        f"model: {op.model_id}",
        f"GPUs (N): {op.gpus}",
        f"workload: ISL={op.isl}  OSL={op.nominal_osl}  "
        f"prefix_len={op.prefix_len}  suffix_len={op.suffix_len}",
        "",
        "concurrency sweep:",
    ]
    for conc, rps, out_tps in sweep:
        marker = "  <-- operating point" if conc == op.concurrency else ""
        lines.append(
            f"  c={conc:<4}  R={rps:6.1f} req/s  "
            f"o/p tokens (cluster)={out_tps:7.0f}{marker}"
        )
    lines.extend(
        [
            "",
            "operating point metrics:",
            f"  concurrency: {op.concurrency}",
            f"  successful RPS (R): {op.successful_rps} req/s",
            f"  o/p tokens (cluster): {op.output_tokens_cluster}",
            f"  GPUs (N): {op.gpus}",
            f"  prefix_len: {op.prefix_len}",
            f"  suffix_len: {op.suffix_len}",
            f"  Nominal osl: {op.nominal_osl}",
            "",
            "pricing (per 1M tokens):",
            f"  p_in: {c.p_in}",
            f"  p_cached: {c.p_cached}",
            f"  p_out: {c.p_out}",
            "",
            "per-GPU token rates (tokens/s/GPU):",
            f"  rin     = R * suffix_len / N     = "
            f"{op.successful_rps} * {op.suffix_len} / {op.gpus} = {c.rin:.4f}",
            f"  rcached = R * prefix_len / N     = "
            f"{op.successful_rps} * {op.prefix_len} / {op.gpus} = {c.rcached:.4f}",
            f"  rout    = o/p tokens (cluster)/N = "
            f"{op.output_tokens_cluster} / {op.gpus} = {c.rout:.4f}",
            "",
            "$/GPU/hour = (3600/1e6) * (rin*p_in + rcached*p_cached + rout*p_out)",
            f"          = (3600/1e6) * ({c.rin:.4f}*{c.p_in} + "
            f"{c.rcached:.4f}*{c.p_cached} + {c.rout:.4f}*{c.p_out})",
            f"          = ${c.usd_per_gpu_hour:.6f} / GPU / hour",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Concurrency sweep / operating point using the pricing API.",
    )
    parser.add_argument(
        "--base-url",
        default=BASE_URL,
        help=f"Pricing API base URL (default: {BASE_URL})",
    )
    parser.add_argument(
        "--model",
        help="Model id (e.g. llama3.2). Optional if --request includes model.",
    )
    parser.add_argument(
        "--request",
        "-d",
        metavar="JSON",
        help=(
            'Chat-completions-style body, e.g. '
            '\'{"model":"llama3.2","messages":[{"role":"user","content":"..."}],'
            '"max_tokens":150}\''
        ),
    )
    parser.add_argument(
        "--all-models",
        action="store_true",
        help="Run the sweep for every model returned by the pricing API.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON instead of a text report.",
    )
    parser.add_argument(
        "--prefix-len",
        type=int,
        default=PREFIX_LEN,
        help=f"Cached / shared prefix tokens (default: {PREFIX_LEN})",
    )
    parser.add_argument(
        "--suffix-len",
        type=int,
        default=SUFFIX_LEN,
        help=f"Uncached suffix tokens (default: {SUFFIX_LEN})",
    )
    args = parser.parse_args()

    if args.prefix_len + args.suffix_len != ISL:
        print(
            f"warning: prefix_len+suffix_len={args.prefix_len + args.suffix_len} "
            f"!= fixed ISL={ISL}",
            file=sys.stderr,
        )

    results: list[OperatingPoint] = []

    if args.all_models:
        for pricing in list_models(args.base_url):
            mid = pricing["model_id"]
            results.append(
                operating_point_for_model(
                    mid,
                    pricing,
                    prefix_len=args.prefix_len,
                    suffix_len=args.suffix_len,
                )
            )
    else:
        model_id, _body = parse_request(args.request, args.model)
        pricing = get_model_pricing(args.base_url, model_id)
        results.append(
            operating_point_for_model(
                model_id,
                pricing,
                prefix_len=args.prefix_len,
                suffix_len=args.suffix_len,
            )
        )

    if args.json:
        payload = []
        for op in results:
            sweep = run_sweep(op.gpus)
            row = asdict(op)
            payload.append(
                {
                    **{k: v for k, v in row.items() if k not in ("pricing", "cost")},
                    "rin": op.cost.rin,
                    "rcached": op.cost.rcached,
                    "rout": op.cost.rout,
                    "usd_per_gpu_hour": op.cost.usd_per_gpu_hour,
                    "pricing": op.pricing,
                    "cost": row["cost"],
                    "sweep": [
                        {
                            "concurrency": c,
                            "successful_rps": round(rps, 1),
                            "output_tokens_cluster": round(out_tps),
                        }
                        for c, rps, out_tps in sweep
                    ],
                }
            )
        print(json.dumps(payload if len(payload) > 1 else payload[0], indent=2))
        return

    for i, op in enumerate(results):
        if i:
            print("\n" + "=" * 60 + "\n")
        print(format_report(op, run_sweep(op.gpus)))


if __name__ == "__main__":
    main()
