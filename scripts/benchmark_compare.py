#!/usr/bin/env python3
"""Head-to-head parity checks and performance benchmarks:
Original Backlog.md (TypeScript/Bun v1.57.4) vs native Blood port (`backlog` v0.1.0).
Read-only on the Backlog.md corpus directory; all write tests use temp dirs.
"""

import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ORIG = os.environ.get("BACKLOG_ORIG_BIN", shutil.which("backlog") or "backlog")
BLOOD = os.environ.get("BACKLOG_BIN", os.environ.get("BACKLOG_BLOOD_BIN", str(REPO_ROOT / "backlog")))
REAL_REPO = os.environ.get("BACKLOG_CORPUS_DIR", str(REPO_ROOT.parent / "Backlog.md"))


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run_timed(cmd, cwd, runs=5, warmup=1, timeout_s=30):
    for _ in range(warmup):
        try:
            subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout_s, check=False)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"warmup timeout after {timeout_s}s"}
    times_ms = []
    for _ in range(runs):
        t0 = time.perf_counter()
        try:
            p = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_s, check=False)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"run timeout after {timeout_s}s"}
        dt = (time.perf_counter() - t0) * 1000.0
        if p.returncode != 0:
            return {"ok": False, "rc": p.returncode, "err": p.stderr.decode(errors="replace")[:200]}
        times_ms.append(dt)
    times_ms.sort()
    p95_idx = min(len(times_ms) - 1, int(round(0.95 * (len(times_ms) - 1))))
    return {
        "ok": True,
        "runs": runs,
        "min_ms": round(times_ms[0], 2),
        "median_ms": round(statistics.median(times_ms), 2),
        "p95_ms": round(times_ms[p95_idx], 2),
        "max_ms": round(times_ms[-1], 2),
    }


def measure_rss_kb(cmd, cwd):
    t = "/usr/bin/time"
    if not os.path.exists(t):
        return None
    p = subprocess.run([t, "-v"] + cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=False)
    txt = p.stderr.decode(errors="replace")
    m = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", txt)
    return int(m.group(1)) if m else None


def mcp_bench(binary, cwd, runs=5):
    payload = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "bench", "version": "1.0"}}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "task_list", "arguments": {}}}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "task_search", "arguments": {"query": "claude"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "task_view", "arguments": {"id": "200"}}}),
    ]) + "\n"
    times = []
    ok_all = True
    sample_resp_count = 0
    for _ in range(runs):
        t0 = time.perf_counter()
        p = subprocess.run([binary, "mcp", "start"], cwd=cwd, input=payload.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
        dt = (time.perf_counter() - t0) * 1000.0
        lines = [ln for ln in p.stdout.decode(errors="replace").splitlines() if ln.strip().startswith("{")]
        sample_resp_count = max(sample_resp_count, len(lines))
        if p.returncode != 0 or len(lines) < 3:
            ok_all = False
        times.append(dt)
    times.sort()
    return {
        "ok": ok_all,
        "responses": sample_resp_count,
        "min_ms": round(times[0], 2),
        "median_ms": round(statistics.median(times), 2),
        "max_ms": round(times[-1], 2),
    }


def make_synthetic_repo(root: Path, count: int, prefix: str = "task"):
    bdir = root / "backlog"
    for sub in ["tasks", "completed", "drafts", "docs", "decisions", "milestones", "archive/tasks", "archive/drafts", "archive/milestones"]:
        (bdir / sub).mkdir(parents=True, exist_ok=True)
    cfg = f"""project_name: "Synth-{count}"
default_status: "To Do"
statuses: ["To Do", "In Progress", "Done"]
decision_statuses: ["proposed", "accepted", "rejected", "superseded"]
labels: ["core", "perf", "ui", "cli"]
priorities: ["High", "Medium", "Low"]
types: ["bug", "feature", "enhancement", "task"]
definition_of_done: []
date_format: yyyy-mm-dd hh:mm
max_column_width: 20
auto_open_browser: false
default_port: 6420
remote_operations: false
auto_commit: false
filesystem_only: true
bypass_git_hooks: false
check_active_branches: false
active_branch_days: 30
task_prefix: "{prefix}"
"""
    (bdir / "config.yml").write_text(cfg)
    statuses = ["To Do", "In Progress", "Done"]
    prios = ["high", "medium", "low"]
    for i in range(1, count + 1):
        st = statuses[i % 3]
        pr = prios[i % 3]
        dep = f"\n  - {prefix}-{i - 1}" if i > 1 and i % 5 == 0 else ""
        deps_block = f"dependencies:[{'' if not dep else ''}]" if not dep else f"dependencies:{dep}"
        keyword = "needle_alpha" if i % 17 == 0 else "standard_item"
        md = f"""---
id: {prefix.upper()}-{i}
title: Synthetic task {i} for {keyword} benchmark
status: {st}
assignee: []
created_date: '2026-01-{(i % 28) + 1:02d}'
labels:
  - {'perf' if i % 2 == 0 else 'core'}
{deps_block}
priority: {pr}
---

## Description

Synthetic benchmark description for task {i} containing {keyword}.

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Verify item {i}
- [x] #2 Setup item {i}
<!-- AC:END -->
"""
        (bdir / "tasks" / f"{prefix}-{i} - Synthetic-task-{i}.md").write_text(md)


def make_git_branch_repo(root: Path, local_tasks=80, archived_tasks=20, branches=6, tasks_per_branch=12):
    def g(*args):
        subprocess.run(["git"] + list(args), cwd=str(root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

    g("init", "-b", "main")
    g("config", "user.name", "Bench")
    g("config", "user.email", "bench@example.com")
    make_synthetic_repo(root, local_tasks, "task")
    # Enable active branch checks
    cfg_path = root / "backlog" / "config.yml"
    cfg_path.write_text(cfg_path.read_text().replace("check_active_branches: false", "check_active_branches: true").replace("filesystem_only: true", "filesystem_only: false"))
    # Add archived tasks
    for i in range(local_tasks + 1, local_tasks + archived_tasks + 1):
        (root / "backlog" / "completed" / f"task-{i} - Archived-{i}.md").write_text(f"""---
id: TASK-{i}
title: Archived task {i}
status: Done
assignee: []
created_date: '2025-12-01'
labels: []
dependencies: []
---

## Description

Archived task {i}.
""")
    g("add", ".")
    g("commit", "-m", "main baseline")

    next_id = local_tasks + archived_tasks + 1
    for b in range(1, branches + 1):
        g("checkout", "-b", f"feature/bench-{b}", "main")
        for _ in range(tasks_per_branch):
            (root / "backlog" / "tasks" / f"task-{next_id} - Branch-{b}-task-{next_id}.md").write_text(f"""---
id: TASK-{next_id}
title: Branch {b} task {next_id}
status: In Progress
assignee: []
created_date: '2026-12-20'
labels:
  - branch-{b}
dependencies: []
priority: medium
---

## Description

Task only on branch {b}.
""")
            next_id += 1
        g("add", ".")
        g("commit", "-m", f"branch {b} tasks")
    g("checkout", "main")


def web_bench(binary, cwd, is_blood: bool):
    port = find_free_port()
    cmd = [binary, "browser", "--no-open", "--port", str(port)]
    if not is_blood:
        cmd.append("--non-interactive")
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ready_ms = None
        url_tasks = f"http://127.0.0.1:{port}/api/tasks"
        while time.perf_counter() - t0 < 15.0:
            try:
                with urllib.request.urlopen(url_tasks, timeout=1.0) as r:
                    if r.status == 200:
                        ready_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                        break
            except Exception:
                time.sleep(0.01)
        if ready_ms is None:
            return {"ok": False, "error": "timeout waiting for HTTP server"}

        endpoints = {
            "tasks": f"http://127.0.0.1:{port}/api/tasks",
            "search": f"http://127.0.0.1:{port}/api/search?q=claude",
            "statistics": f"http://127.0.0.1:{port}/api/statistics",
        }
        ep_results = {}
        for name, url in endpoints.items():
            lat = []
            status_ok = True
            for _ in range(30):
                st0 = time.perf_counter()
                try:
                    with urllib.request.urlopen(url, timeout=5.0) as r:
                        _ = r.read()
                        if r.status != 200:
                            status_ok = False
                except Exception:
                    status_ok = False
                lat.append((time.perf_counter() - st0) * 1000.0)
            lat.sort()
            med = statistics.median(lat)
            ep_results[name] = {
                "ok": status_ok,
                "median_ms": round(med, 2),
                "min_ms": round(lat[0], 2),
                "rps": round(1000.0 / med, 1) if med > 0 else 0,
            }
        # Measure live server RSS from /proc/<pid>/status
        rss_kb = None
        try:
            st_txt = Path(f"/proc/{proc.pid}/status").read_text()
            m = re.search(r"VmHWM:\s*(\d+)\s*kB", st_txt)
            if m:
                rss_kb = int(m.group(1))
        except Exception:
            pass
        return {"ok": True, "ready_ms": ready_ms, "peak_rss_kb": rss_kb, "endpoints": ep_results}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


def parity_checks(tmp_root: Path):
    out = {}
    # 1. Real corpus read-only checks
    def count_tasks(bin_path):
        p = subprocess.run([bin_path, "task", "list", "--plain"], cwd=REAL_REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        lines = [l for l in p.stdout.decode(errors="replace").splitlines() if "BACK-" in l]
        return len(lines), p.returncode

    oc, orc = count_tasks(ORIG)
    bc, brc = count_tasks(BLOOD)
    out["real_active_task_count"] = {"orig": oc, "blood": bc, "orig_rc": orc, "blood_rc": brc, "match": oc == bc and orc == 0 and brc == 0}

    # Check task view 200
    ov = subprocess.run([ORIG, "task", "view", "200", "--plain"], cwd=REAL_REPO, stdout=subprocess.PIPE, check=False).stdout.decode(errors="replace")
    bv = subprocess.run([BLOOD, "task", "view", "200", "--plain"], cwd=REAL_REPO, stdout=subprocess.PIPE, check=False).stdout.decode(errors="replace")
    out["task_view_200_fields"] = {
        "has_title": ("Add Claude Code integration" in ov) and ("Add Claude Code integration" in bv),
        "has_status": ("To Do" in ov) and ("To Do" in bv),
        "has_priority": ("Medium" in ov) and ("Medium" in bv),
        "has_ac": ("#1" in ov) and ("#1" in bv) and ("#8" in ov) and ("#8" in bv),
    }

    # Check other list commands succeed
    for label, args in [
        ("milestone_list", ["milestone", "list", "--plain"]),
        ("doc_list", ["doc", "list", "--plain"]),
        ("decision_list", ["decision", "list", "--plain"]),
        ("draft_list", ["draft", "list", "--plain"]),
        ("config_list", ["config", "list"]),
        ("search_claude", ["search", "claude", "--plain"]),
    ]:
        po = subprocess.run([ORIG] + args, cwd=REAL_REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        pb = subprocess.run([BLOOD] + args, cwd=REAL_REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        out[label] = {
            "orig_rc": po.returncode,
            "blood_rc": pb.returncode,
            "orig_lines": len(po.stdout.decode(errors="replace").splitlines()),
            "blood_lines": len(pb.stdout.decode(errors="replace").splitlines()),
        }

    # 2. Cross-tool round-trip in temp dir
    rt_dir = tmp_root / "roundtrip"
    rt_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([BLOOD, "init", "RoundTrip"], cwd=str(rt_dir), stdout=subprocess.DEVNULL, check=False)
    subprocess.run([BLOOD, "task", "create", "Created by Blood", "-d", "Blood desc", "--priority", "high", "--ac", "Works in original"], cwd=str(rt_dir), stdout=subprocess.DEVNULL, check=False)
    orig_reads_blood = subprocess.run([ORIG, "task", "view", "1", "--plain"], cwd=str(rt_dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    subprocess.run([ORIG, "task", "create", "Created by Original", "-d", "Orig desc", "--priority", "low", "--ac", "Works in Blood"], cwd=str(rt_dir), stdout=subprocess.DEVNULL, check=False)
    blood_reads_orig = subprocess.run([BLOOD, "task", "view", "2", "--plain"], cwd=str(rt_dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    out["cross_tool_roundtrip"] = {
        "orig_reads_blood_rc": orig_reads_blood.returncode,
        "orig_reads_blood_ok": "Created by Blood" in orig_reads_blood.stdout.decode(errors="replace"),
        "blood_reads_orig_rc": blood_reads_orig.returncode,
        "blood_reads_orig_ok": "Created by Original" in blood_reads_orig.stdout.decode(errors="replace"),
    }
    return out


def main():
    tmp_root = Path(tempfile.mkdtemp(prefix="backlog_bench_"))
    report = {
        "binary_size_bytes": {
            "orig": os.path.getsize(ORIG),
            "blood": os.path.getsize(BLOOD),
        },
        "parity": {},
        "startup": {},
        "real_corpus": {},
        "rss_kb": {},
        "scaled": {},
        "git_cross_branch": {},
        "mcp": {},
        "web": {},
    }
    try:
        print("1/7 Running parity checks...", flush=True)
        report["parity"] = parity_checks(tmp_root)

        print("2/7 Running cold startup benchmarks...", flush=True)
        for name, args in [("version", ["--version"]), ("help", ["--help"])]:
            report["startup"][name] = {
                "orig": run_timed([ORIG] + args, REAL_REPO, runs=20, warmup=2),
                "blood": run_timed([BLOOD] + args, REAL_REPO, runs=20, warmup=2),
            }

        print("3/7 Running real 830-task corpus benchmarks...", flush=True)
        exp_dir = tmp_root / "exports"
        exp_dir.mkdir(parents=True, exist_ok=True)
        real_cmds = [
            ("task_list", ["task", "list", "--plain"], ["task", "list", "--plain"]),
            ("task_view_200", ["task", "view", "200", "--plain"], ["task", "view", "200", "--plain"]),
            ("search_claude", ["search", "claude", "--plain"], ["search", "claude", "--plain"]),
            ("board_export", ["board", "export", "--force", str(exp_dir / "orig_board.md")], ["board", "export", "--force", str(exp_dir / "blood_board.md")]),
            ("doctor", ["doctor"], ["doctor"]),
            ("milestone_list", ["milestone", "list", "--plain"], ["milestone", "list", "--plain"]),
            ("doc_list", ["doc", "list", "--plain"], ["doc", "list", "--plain"]),
            ("config_list", ["config", "list"], ["config", "list"]),
        ]
        for name, oargs, bargs in real_cmds:
            report["real_corpus"][name] = {
                "orig": run_timed([ORIG] + oargs, REAL_REPO, runs=7, warmup=1),
                "blood": run_timed([BLOOD] + bargs, REAL_REPO, runs=7, warmup=1),
            }

        for name, args in [("task_list", ["task", "list", "--plain"]), ("search_claude", ["search", "claude", "--plain"])]:
            report["rss_kb"][name] = {
                "orig": measure_rss_kb([ORIG] + args, REAL_REPO),
                "blood": measure_rss_kb([BLOOD] + args, REAL_REPO),
            }

        print("4/7 Running scaled synthetic corpora benchmarks (100, 1000, 5000 tasks)...", flush=True)
        for n in [100, 1000, 5000]:
            sdir = tmp_root / f"synth_{n}"
            make_synthetic_repo(sdir, n)
            runs = 5 if n <= 1000 else 3
            report["scaled"][str(n)] = {
                "task_list": {
                    "orig": run_timed([ORIG, "task", "list", "--plain"], str(sdir), runs=runs, warmup=1),
                    "blood": run_timed([BLOOD, "task", "list", "--plain"], str(sdir), runs=runs, warmup=1),
                },
                "task_view": {
                    "orig": run_timed([ORIG, "task", "view", str(n // 2), "--plain"], str(sdir), runs=runs, warmup=1),
                    "blood": run_timed([BLOOD, "task", "view", str(n // 2), "--plain"], str(sdir), runs=runs, warmup=1),
                },
                "search": {
                    "orig": run_timed([ORIG, "search", "needle_alpha", "--plain"], str(sdir), runs=runs, warmup=1),
                    "blood": run_timed([BLOOD, "search", "needle_alpha", "--plain"], str(sdir), runs=runs, warmup=1),
                },
                "doctor": {
                    "orig": run_timed([ORIG, "doctor"], str(sdir), runs=runs, warmup=1),
                    "blood": run_timed([BLOOD, "doctor"], str(sdir), runs=runs, warmup=1),
                },
            }

        print("5/7 Running cross-branch Git task loading benchmark (80 local + 20 archived + 6x12 branch tasks)...", flush=True)
        gdir = tmp_root / "git_bench"
        gdir.mkdir(parents=True, exist_ok=True)
        make_git_branch_repo(gdir, local_tasks=80, archived_tasks=20, branches=6, tasks_per_branch=12)
        report["git_cross_branch"] = {
            "orig": run_timed([ORIG, "task", "list", "--plain"], str(gdir), runs=5, warmup=1),
            "blood": run_timed([BLOOD, "task", "list", "--plain", "--check-branches"], str(gdir), runs=5, warmup=1),
        }

        print("6/7 Running MCP stdio latency benchmark...", flush=True)
        report["mcp"] = {
            "orig": mcp_bench(ORIG, REAL_REPO, runs=5),
            "blood": mcp_bench(BLOOD, REAL_REPO, runs=5),
        }

        print("7/7 Running Web server startup & HTTP throughput benchmark...", flush=True)
        report["web"] = {
            "orig": web_bench(ORIG, REAL_REPO, is_blood=False),
            "blood": web_bench(BLOOD, REAL_REPO, is_blood=True),
        }

        out_path = REPO_ROOT / "scripts" / "benchmark_results.json"
        out_path.write_text(json.dumps(report, indent=2))
        print(f"\nSaved full results to {out_path}")
        print(json.dumps(report, indent=2))
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
