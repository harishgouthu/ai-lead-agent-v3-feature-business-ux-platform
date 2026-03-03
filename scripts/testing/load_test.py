#!/usr/bin/env python3
"""Simple threaded load test for health/readiness endpoints."""

from __future__ import annotations

import argparse
import concurrent.futures
import statistics
import time
import urllib.error
import urllib.request


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run lightweight production load checks')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--concurrency', type=int, default=25)
    parser.add_argument('--requests', type=int, default=200)
    parser.add_argument('--endpoint', default='/health')
    parser.add_argument('--max-error-rate', type=float, default=0.01)
    parser.add_argument('--p95-ms', type=float, default=500.0)
    return parser.parse_args()


def run_request(url: str) -> tuple[bool, float]:
    start = time.perf_counter()
    ok = False
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            ok = response.status == 200
    except (urllib.error.URLError, TimeoutError, ValueError):
        ok = False

    duration = (time.perf_counter() - start) * 1000
    return ok, duration


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    index = int((len(sorted_vals) - 1) * q)
    return sorted_vals[index]


def main() -> int:
    args = parse_args()
    url = args.base_url.rstrip('/') + args.endpoint

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(run_request, [url] * args.requests))

    oks = [ok for ok, _ in results]
    latencies = [lat for _, lat in results]
    total = len(oks)
    failures = sum(1 for ok in oks if not ok)
    error_rate = failures / total if total else 1.0
    p95 = percentile(latencies, 0.95)
    avg = statistics.mean(latencies) if latencies else 0.0

    print(f'Executed={total} endpoint={args.endpoint}')
    print(f'Failures={failures} error_rate={error_rate:.3%}')
    print(f'Latency avg={avg:.2f}ms p95={p95:.2f}ms')

    if error_rate > args.max_error_rate:
        print(f'FAILED: error_rate {error_rate:.3%} exceeded threshold {args.max_error_rate:.3%}')
        return 1
    if p95 > args.p95_ms:
        print(f'FAILED: p95 {p95:.2f}ms exceeded threshold {args.p95_ms:.2f}ms')
        return 1

    print('PASSED: Load thresholds satisfied.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
