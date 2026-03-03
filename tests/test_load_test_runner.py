from scripts.testing.load_test import LoadSummary, evaluate_summary, percentile, summarize


def test_percentile_handles_empty_values():
    assert percentile([], 0.95) == 0.0


def test_summarize_computes_error_rate_and_latency():
    summary = summarize('/health', [(True, 10.0), (False, 30.0), (True, 20.0)])

    assert summary.endpoint == '/health'
    assert summary.executed == 3
    assert summary.failures == 1
    assert round(summary.error_rate, 4) == 0.3333
    assert summary.avg_ms == 20.0


def test_evaluate_summary_thresholds():
    ok_summary = LoadSummary('/health', executed=100, failures=0, error_rate=0.0, avg_ms=20.0, p95_ms=100.0)
    bad_summary = LoadSummary('/health', executed=100, failures=2, error_rate=0.02, avg_ms=20.0, p95_ms=600.0)

    passed, _ = evaluate_summary(ok_summary, max_error_rate=0.01, p95_ms=500)
    assert passed

    failed, message = evaluate_summary(bad_summary, max_error_rate=0.01, p95_ms=500)
    assert not failed
    assert 'error_rate' in message
