#!/usr/bin/env python3

"""Threaded load testing utility with SLO checks for production gates."""

"""Simple threaded load test for health/readiness endpoints."""


from __future__ import annotations

import argparse
import concurrent.futures

import json

import statistics
import time
import urllib.error
import urllib.request

from dataclasses import asdict, dataclass


@dataclass
class LoadSummary:
    endpoint: str
    executed: int
    failures: int
    error_rate: float
    avg_ms: float
    p95_ms: float



def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run lightweight production load checks')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--concurrency', type=int, default=25)
    parser.add_argument('--requests', type=int, default=200)

    parser.add_argument('--endpoint', action='append', dest='endpoints', default=[])
    parser.add_argument('--warmup-requests', type=int, default=20)
    parser.add_argument('--max-error-rate', type=float, default=0.01)
    parser.add_argument('--p95-ms', type=float, default=500.0)
    parser.add_argument('--json-output', action='store_true')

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


    return ok, (time.perf_counter() - start) * 1000

    duration = (time.perf_counter() - start) * 1000
    return ok, duration


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    index = int((len(sorted_vals) - 1) * q)
    return sorted_vals[index]



def execute_load(url: str, requests: int, concurrency: int) -> list[tuple[bool, float]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(run_request, [url] * requests))


def summarize(endpoint: str, results: list[tuple[bool, float]]) -> LoadSummary:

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

    return LoadSummary(
        endpoint=endpoint,
        executed=total,
        failures=failures,
        error_rate=error_rate,
        avg_ms=statistics.mean(latencies) if latencies else 0.0,
        p95_ms=percentile(latencies, 0.95),
    )


def print_summary(summary: LoadSummary) -> None:
    print(f'Endpoint={summary.endpoint} Executed={summary.executed}')
    print(f'Failures={summary.failures} error_rate={summary.error_rate:.3%}')
    print(f'Latency avg={summary.avg_ms:.2f}ms p95={summary.p95_ms:.2f}ms')


def evaluate_summary(summary: LoadSummary, max_error_rate: float, p95_ms: float) -> tuple[bool, str]:
    if summary.error_rate > max_error_rate:
        return False, f'error_rate {summary.error_rate:.3%} exceeded threshold {max_error_rate:.3%}'
    if summary.p95_ms > p95_ms:
        return False, f'p95 {summary.p95_ms:.2f}ms exceeded threshold {p95_ms:.2f}ms'
    return True, 'thresholds satisfied'


def main() -> int:
    args = parse_args()
    exit_code = 0
    summaries: list[LoadSummary] = []

    endpoints = args.endpoints or ['/health']

    for endpoint in endpoints:
        url = args.base_url.rstrip('/') + endpoint
        if args.warmup_requests > 0:
            execute_load(url, requests=args.warmup_requests, concurrency=min(args.concurrency, args.warmup_requests))

        summary = summarize(endpoint, execute_load(url, requests=args.requests, concurrency=args.concurrency))
        summaries.append(summary)
        print_summary(summary)

        passed, reason = evaluate_summary(summary, args.max_error_rate, args.p95_ms)
        if passed:
            print(f'PASSED: {endpoint} {reason}')
        else:
            print(f'FAILED: {endpoint} {reason}')
            exit_code = 1

    if args.json_output:
        print(json.dumps([asdict(s) for s in summaries], indent=2))

    return exit_code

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
