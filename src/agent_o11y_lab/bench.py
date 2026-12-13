"""Serving benchmark: TTFT, prefill and decode throughput, cold vs warm prefix cache."""

import json
import random
import statistics
import time
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass

MODES = ("cold", "warm")
METRICS = ("ttft_s", "prefill_tok_s", "decode_tok_s", "prompt_tokens", "cached_tokens")
_TIMEOUT_S = 900
_HITS = "vllm:prefix_cache_hits_total"


@dataclass(frozen=True)
class Sample:
    """One measured request."""

    ttft_s: float
    prefill_tok_s: float  # prompt_tokens / TTFT
    decode_tok_s: float  # output tokens after the first / time after the first
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int = 0  # prefix-cache hit delta from /metrics


def parse_stream(lines: Iterable[bytes], start: float, clock: Callable[[], float]) -> Sample:
    """Turn a chat-completions SSE stream (with usage) into a Sample."""
    first = last = None
    usage = None
    for raw in lines:
        line = raw.decode().strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        chunk = json.loads(data)
        if "error" in chunk:
            raise RuntimeError(f"server error: {chunk['error']}")
        usage = chunk.get("usage") or usage
        delta = (chunk.get("choices") or [{}])[0].get("delta", {})
        if any(delta.get(k) for k in ("content", "reasoning", "reasoning_content")):
            last = clock()
            first = first or last
    if first is None or usage is None:
        raise RuntimeError("stream ended without output tokens or usage")
    ttft = first - start
    out = usage["completion_tokens"]
    return Sample(
        ttft_s=ttft,
        prefill_tok_s=usage["prompt_tokens"] / ttft,
        decode_tok_s=(out - 1) / (last - first) if last > first else 0.0,
        prompt_tokens=usage["prompt_tokens"],
        completion_tokens=out,
    )


def summarize(samples: list[Sample]) -> dict[str, dict[str, float]]:
    """Median, min and max of each metric."""
    result = {}
    for name in METRICS:
        values = [getattr(s, name) for s in samples]
        result[name] = {
            "median": statistics.median(values),
            "min": min(values),
            "max": max(values),
        }
    return result


def metric_sum(text: str, name: str) -> float:
    """Sum a Prometheus counter over all label sets."""
    return sum(
        float(line.rsplit(" ", 1)[1])
        for line in text.splitlines()
        if line.startswith((name + "{", name + " "))
    )


def filler(rng: random.Random, words: int) -> str:
    """Random pseudo-text; different seeds share no token blocks."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    return " ".join("".join(rng.choices(letters, k=rng.randint(3, 8))) for _ in range(words))


def _open(url: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"content-type": "application/json"})
    return urllib.request.urlopen(request, timeout=_TIMEOUT_S)


def _get_json(url: str, body: dict | None = None) -> dict:
    with _open(url, body) as response:
        return json.load(response)


def _hits(base_url: str) -> float:
    with _open(f"{base_url}/metrics") as response:
        return metric_sum(response.read().decode(), _HITS)


def _words_for(base_url: str, model: str, target_tokens: int) -> int:
    """Calibrate how many filler words give about `target_tokens` tokens."""
    probe = 2000
    body = {"model": model, "prompt": filler(random.Random(0), probe)}
    return round(probe * target_tokens / _get_json(f"{base_url}/tokenize", body)["count"])


def _measure(base_url: str, model: str, prompt: str, max_tokens: int) -> Sample:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "ignore_eos": True,  # fixed output length
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    before = _hits(base_url)
    start = time.perf_counter()
    with _open(f"{base_url}/v1/chat/completions", body) as response:
        sample = parse_stream(response, start, time.perf_counter)
    return Sample(**{**asdict(sample), "cached_tokens": int(_hits(base_url) - before)})


def run_bench(
    base_url: str,
    model: str | None = None,
    runs: int = 5,
    prompt_tokens: int = 24000,
    max_tokens: int = 256,
    log: Callable[[str], None] = lambda _: None,
) -> dict:
    """Run cold then warm requests and return settings, samples and summaries."""
    model = model or _get_json(f"{base_url}/v1/models")["data"][0]["id"]
    words = _words_for(base_url, model, prompt_tokens)
    seeds = random.SystemRandom()  # fresh per invocation, so earlier runs cannot hit

    def prompt(prefix_seed: int, question: int) -> str:
        text = filler(random.Random(prefix_seed), words)
        return f"{text}\n\nQuestion {question}: write a long story about the sea."

    _measure(base_url, model, filler(random.Random(seeds.random()), 50), 16)  # warm-up
    samples: dict[str, list[Sample]] = {}
    for mode in MODES:
        shared = seeds.getrandbits(63)
        if mode == "warm":  # fill the cache, unmeasured
            _measure(base_url, model, prompt(shared, 0), max_tokens)
        samples[mode] = []
        for i in range(1, runs + 1):
            seed = shared if mode == "warm" else seeds.getrandbits(63)
            sample = _measure(base_url, model, prompt(seed, i), max_tokens)
            samples[mode].append(sample)
            log(
                f"{mode} {i}/{runs}: ttft {sample.ttft_s:.2f}s, "
                f"decode {sample.decode_tok_s:.1f} tok/s, cached {sample.cached_tokens}"
            )
    return {
        "model": model,
        "runs": runs,
        "max_tokens": max_tokens,
        "modes": {
            mode: {"summary": summarize(s), "samples": [asdict(x) for x in s]}
            for mode, s in samples.items()
        },
    }


def format_table(result: dict) -> str:
    """Markdown table: median (min-max) per mode."""
    rows = [
        f"model: {result['model']}, n={result['runs']}, max_tokens={result['max_tokens']}",
        "",
        "| metric | " + " | ".join(MODES) + " |",
        "|---|" + "---|" * len(MODES),
    ]
    for name in METRICS:
        digits = 0 if name.endswith("tokens") else 2 if name == "ttft_s" else 1
        cells = []
        for mode in MODES:
            s = result["modes"][mode]["summary"][name]
            cells.append(f"{s['median']:.{digits}f} ({s['min']:.{digits}f}-{s['max']:.{digits}f})")
        rows.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(rows)
