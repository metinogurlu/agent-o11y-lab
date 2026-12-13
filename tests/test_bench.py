"""Benchmark parsing and aggregation (no server needed)."""

import json
import random

import pytest

from agent_o11y_lab.bench import Sample, filler, format_table, metric_sum, parse_stream, summarize


def _sse(**chunk) -> bytes:
    return f"data: {json.dumps(chunk)}\n".encode()


def _delta(**delta) -> bytes:
    return _sse(choices=[{"delta": delta}])


def test_parse_stream_timing():
    lines = [
        _delta(role="assistant", content=""),
        _delta(reasoning="hm"),
        b"\n",
        _delta(content="a"),
        _delta(content="b"),
        _sse(choices=[], usage={"prompt_tokens": 1000, "completion_tokens": 11}),
        b"data: [DONE]\n",
    ]
    ticks = iter([12.0, 12.5, 14.0])
    sample = parse_stream(lines, 10.0, lambda: next(ticks))
    assert sample.ttft_s == 2.0
    assert sample.prefill_tok_s == 500.0
    assert sample.decode_tok_s == 5.0  # 10 tokens in 2 s


def test_parse_stream_without_output_fails():
    with pytest.raises(RuntimeError):
        parse_stream([b"data: [DONE]\n"], 0.0, lambda: 0.0)


def _sample(ttft: float) -> Sample:
    return Sample(ttft, 100 / ttft, 10.0, 100, 5)


def test_summarize_median_min_max():
    summary = summarize([_sample(t) for t in (4.0, 1.0, 2.0)])
    assert summary["ttft_s"] == {"median": 2.0, "min": 1.0, "max": 4.0}
    assert summary["prefill_tok_s"]["median"] == 50.0


def test_format_table_has_both_modes():
    modes = {m: {"summary": summarize([_sample(2.0)])} for m in ("cold", "warm")}
    table = format_table({"model": "m", "runs": 1, "max_tokens": 5, "modes": modes})
    assert "| metric | cold | warm |" in table
    assert "| ttft_s | 2.00 (2.00-2.00) | 2.00 (2.00-2.00) |" in table


def test_metric_sum_over_labels():
    text = '# HELP x_total x\nx_total{a="1"} 2.0\nx_total{a="2"} 3.0\nx_total_created 9\n'
    assert metric_sum(text, "x_total") == 5.0


def test_filler_is_seeded():
    assert filler(random.Random(1), 5) == filler(random.Random(1), 5)
    assert filler(random.Random(1), 5) != filler(random.Random(2), 5)
