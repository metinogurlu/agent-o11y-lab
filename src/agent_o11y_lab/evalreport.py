"""`aol eval report`: comparison table with honest statistics over ingested eval results."""

from collections import defaultdict

from agent_o11y_lab.stats import paired_diff, pass_at_1, pass_at_1_ci, pass_at_k

MIN_TASKS = 30  # below this the CIs are too wide to separate variants; say so


def by_task(rows: list[dict]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["task"], r["trial"])):
        out[r["task"]].append(r["reward"])
    return dict(out)


def _pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def _ci(ci: tuple[float, float]) -> str:
    return f"[{_pct(ci[0])}, {_pct(ci[1])}]"


def _dur(seconds: float) -> str:
    return f"{seconds / 60:.1f} min"


def _num(x: float) -> str:
    return f"{x / 1000:.0f}k" if x >= 10_000 else f"{x:.0f}"


def summarize(rows: list[dict], info: dict) -> dict:
    """Statistics of one variant's trials (rows of its latest run)."""
    trials = by_task(rows)
    solved = sum(1 for r in rows if r["passed"])
    ns = {len(v) for v in trials.values()}
    k = min(ns)
    cost = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    if info["profile"] == "lab":
        cost_txt = "0 (local)"
    elif cost and solved:
        cost_txt = f"${sum(cost) / solved:.2f}"
    else:
        cost_txt = "n/a"
    out = {
        "trials": trials,
        "n_tasks": len(trials),
        "k": k,
        "k_uniform": len(ns) == 1,
        "p1": pass_at_1(trials),
        "ci": pass_at_1_ci(trials),
        "pk": pass_at_k(trials, k) if k > 1 else None,
        "solved": solved,
        "n_trials": len(rows),
        "cost": cost_txt,
        "time": None,
        "tokens": None,
    }
    if solved:  # failed trials still cost time and tokens: all spend divided by solved trials
        out["time"] = sum(r["agent_s"] + r["verifier_s"] for r in rows) / solved
        out["tokens"] = sum(r["input_tokens"] + r["output_tokens"] for r in rows) / solved
    return out


def build_report(rows: list[dict], info: dict[str, dict]) -> tuple[str, list[str]]:
    """Return (report text, warnings). `info` keys are 'dataset|variant_id' from fetch_results."""
    out: list[str] = []
    warns: list[str] = []
    for ds in sorted({i["dataset"] for i in info.values()}):
        infos = sorted((i for i in info.values() if i["dataset"] == ds), key=lambda i: i["name"])
        runs = {i["run_id"]: i for i in infos}
        stats = {
            i["run_id"]: summarize([r for r in rows if r["run_id"] == i["run_id"]], i)
            for i in infos
        }
        base = infos[0]
        head = ["variant", "tasks", "pass@1 [95% CI]", "pass@k", "solved"]
        head += [f"vs {base['name']} (paired)", "time/solved", "tokens/solved", "cost/solved"]
        table = [head]
        for i in infos:
            s = stats[i["run_id"]]
            if i is base:
                diff = "baseline"
            else:
                try:
                    d, ci, n = paired_diff(s["trials"], stats[base["run_id"]]["trials"])
                    diff = f"{100 * d:+.0f} pts {_ci((ci[0], ci[1]))} n={n}"
                except ValueError:
                    diff = "no shared tasks"
            table.append(
                [
                    i["name"],
                    str(s["n_tasks"]),
                    f"{_pct(s['p1'])} {_ci(s['ci'])}",
                    f"{_pct(s['pk'])} (k={s['k']})" if s["pk"] is not None else "- (k=1)",
                    f"{s['solved']}/{s['n_trials']}",
                    diff,
                    _dur(s["time"]) if s["time"] is not None else "-",
                    _num(s["tokens"]) if s["tokens"] is not None else "-",
                    s["cost"],
                ]
            )
        widths = [max(len(r[c]) for r in table) for c in range(len(head))]
        out.append(f"dataset {ds}")
        for n, r in enumerate(table):
            out.append("  ".join(cell.ljust(w) for cell, w in zip(r, widths, strict=True)).rstrip())
            if n == 0:
                out.append("  ".join("-" * w for w in widths))
        out.append("time = agent + verifier seconds of all trials / solved trials (setup excluded)")
        task_sets = {frozenset(s["trials"]) for s in stats.values()}
        if len(task_sets) > 1:
            warns.append(f"{ds}: variants ran different task sets; diffs use the shared tasks only")
        if len({s["k"] for s in stats.values()}) > 1 or not all(
            s["k_uniform"] for s in stats.values()
        ):
            warns.append(f"{ds}: trials per task (k) differ; pass@k is not comparable")
        judges = {tuple(i["judges"]) for i in infos}
        if len(judges) > 1:
            warns.append(
                f"{ds}: variants were scored by different judge versions: {sorted(judges)}"
            )
        for i in infos:
            if i["n_runs"] > 1:
                warns.append(
                    f"{ds}: {i['name']} has {i['n_runs']} runs, showing the latest ({i['run_id']})"
                )
        shared = frozenset.intersection(*task_sets)
        if len(shared) < MIN_TASKS:
            warns.append(
                f"{ds}: underpowered, only {len(shared)} shared tasks (want {MIN_TASKS}+): "
                "the CIs are wide, do not read a difference from these numbers"
            )
        del runs
    return "\n".join(out), warns
