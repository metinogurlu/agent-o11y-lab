#!/usr/bin/env python3
"""Run every panel query and variable query of the provisioned dashboards through Grafana.

Usage: scripts/check-dashboards.py [--range 6h] [--session <id>]
Needs `make up` (Grafana on 127.0.0.1:3000, admin credentials from deploy/compose/.env).
For each dashboard JSON in deploy/compose/grafana/dashboards/ it checks that Grafana lists it
(/api/search), substitutes template variables (All = '__all__', or --session), posts each target
to /api/ds/query and prints the row count. Exit 1 on any query error or missing dashboard.
Empty results are reported, not failed: some panels (API errors, preemptions) are empty by design.
"""

import argparse
import base64
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:3000"


def env() -> dict[str, str]:
    out = {}
    for ln in (ROOT / "deploy/compose/.env").read_text().splitlines():
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split("=", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def call(path: str, auth: str, body: dict | None = None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def subst(sql: str, values: dict[str, str]) -> str:
    for k, v in values.items():
        sql = sql.replace("${" + k + "}", v)
        sql = re.sub(r"\$" + k + r"\b", v, sql)
    return sql


def run(auth: str, sql: str, rng: tuple[int, int], table: bool = True) -> tuple[int, str | None]:
    q = {
        "refId": "A",
        "datasource": {"type": "grafana-clickhouse-datasource", "uid": "clickhouse"},
        "editorType": "sql",
        "queryType": "table" if table else "timeseries",
        "format": 1 if table else 0,
        "rawSql": sql,
        "intervalMs": 60000,
        "maxDataPoints": 500,
    }
    body = {"queries": [q], "from": str(rng[0]), "to": str(rng[1])}
    try:
        res = call("/api/ds/query", auth, body)
    except urllib.error.HTTPError as e:
        return 0, f"HTTP {e.code}: {e.read().decode()[:300]}"
    r = res["results"]["A"]
    if r.get("error"):
        return 0, r["error"][:300]
    rows = sum(
        len(f["data"]["values"][0]) if f["data"]["values"] else 0 for f in r.get("frames", [])
    )
    return rows, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--range", default="6h", help="look-back window, e.g. 30m, 6h, 2d")
    ap.add_argument("--session", default="__all__")
    a = ap.parse_args()
    unit = {"m": 60, "h": 3600, "d": 86400}[a.range[-1]]
    now = int(time.time())
    rng = ((now - int(a.range[:-1]) * unit) * 1000, now * 1000)

    e = env()
    auth = base64.b64encode(
        f"{e['GRAFANA_ADMIN_USER']}:{e['GRAFANA_ADMIN_PASSWORD']}".encode()
    ).decode()
    listed = {d["uid"] for d in call("/api/search?type=dash-db", auth)}
    failed = False
    for path in sorted((ROOT / "deploy/compose/grafana/dashboards").glob("*.json")):
        d = json.loads(path.read_text())
        ok = d["uid"] in listed
        print(f"\n{d['title']} ({d['uid']}): provisioned={'yes' if ok else 'NO'}")
        failed |= not ok
        values = {v["name"]: "__all__" for v in d["templating"]["list"]}
        if "session" in values:
            values["session"] = a.session
        for v in d["templating"]["list"]:
            rows, err = run(auth, subst(v["query"], values), rng)
            print(f"  var   {v['name']:<12} rows={rows} {err or ''}")
            failed |= err is not None
        for p in d["panels"]:
            for t in p["targets"]:
                sql = subst(t["rawSql"], values)
                rows, err = run(auth, sql, rng, table=t["queryType"] == "table")
                note = "EMPTY" if rows == 0 and not err else ""
                print(f"  panel {p['title'][:52]:<52} {t['refId']} rows={rows} {note}{err or ''}")
                failed |= err is not None
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
