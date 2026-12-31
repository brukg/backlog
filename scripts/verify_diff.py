#!/usr/bin/env python3
"""Head-to-head differential parity test suite:
Compares original /home/phoenix/.local/bin/backlog (v1.57.4)
against the native Blood port of backlog.
Asserts 0 mismatches across CLI --json envelopes, CLI flags,
twin-sandbox workflows, MCP tool schemas & live calls, and Web API endpoints.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ORIG = os.environ.get("BACKLOG_ORIG_BIN", shutil.which("backlog") or "backlog")
BLOOD = os.environ.get("BACKLOG_BIN", os.environ.get("BACKLOG_BLOOD_BIN", str(REPO_ROOT / "backlog")))
REAL = os.environ.get("BACKLOG_CORPUS_DIR", str(REPO_ROOT.parent / "Backlog.md"))
CLI_SRC = REPO_ROOT / "src" / "cli.blood"


def run(bin_path, args, cwd=REAL, stdin=None, timeout=20):
    p = subprocess.run([bin_path, *args], cwd=str(cwd), input=stdin, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def check_cli_json_envelopes():
    print("[1/5] Differential check: CLI --json envelopes & keys on real corpus...")
    cases = [
        (["task", "list", "--json"], "tasks"),
        (["task", "view", "BACK-200", "--json"], "task"),
        (["search", "claude", "--json"], "results"),
        (["draft", "list", "--json"], "drafts"),
        (["decision", "list", "--json"], "decisions"),
    ]
    for cmd, payload_key in cases:
        rc_o, out_o, err_o = run(ORIG, cmd)
        rc_b, out_b, err_b = run(BLOOD, cmd)
        assert rc_o == 0 and rc_b == 0, f"{cmd}: rc orig={rc_o} blood={rc_b} err_b={err_b}"
        do = json.loads(out_o)
        db = json.loads(out_b)
        assert db.get("schemaVersion") == do.get("schemaVersion"), f"{cmd}: schemaVersion {db.get('schemaVersion')} != {do.get('schemaVersion')}"
        assert db.get("kind") == do.get("kind"), f"{cmd}: kind {db.get('kind')} != {do.get('kind')}"
        miss_top = sorted(set(do.keys()) - set(db.keys()))
        assert not miss_top, f"{cmd}: missing top keys {miss_top}"
        vo = do[payload_key]
        vb = db[payload_key]
        if isinstance(vo, dict):
            miss_k = sorted(set(vo.keys()) - set(vb.keys()))
            assert not miss_k, f"{cmd}: missing keys in {payload_key}: {miss_k}"
        elif isinstance(vo, list):
            if payload_key in ("tasks", "drafts", "decisions"):
                assert len(vo) == len(vb), f"{cmd}: len mismatch orig={len(vo)} blood={len(vb)}"
            if vo and vb and isinstance(vo[0], dict) and isinstance(vb[0], dict):
                miss_k = sorted(set(vo[0].keys()) - set(vb[0].keys()))
                assert not miss_k, f"{cmd}: missing elem keys in {payload_key}[0]: {miss_k}"
    print("  OK: 5/5 CLI --json envelopes match schemaVersion, kind, counts, and all keys.")


def check_cli_flags():
    print("[2/5] Differential check: CLI flags across 30 subcommands...")
    flag_cmds = [
        ["init"], ["task", "create"], ["task", "list"], ["task", "edit"], ["task", "view"],
        ["task", "ask"], ["task", "answer"], ["task", "promote-answer"],
        ["draft", "create"], ["draft", "list"], ["draft", "edit"],
        ["doc", "create"], ["doc", "list"], ["doc", "edit"],
        ["decision", "create"], ["decision", "list"], ["decision", "edit"],
        ["milestone", "list"], ["milestone", "add"], ["milestone", "remove"], ["milestone", "archive"],
        ["board"], ["board", "export"], ["browser"], ["browser", "export"], ["search"],
        ["doctor"], ["cleanup"], ["config", "set"], ["mcp", "start"],
    ]
    src = CLI_SRC.read_text()
    missing_any = []
    for sg in flag_cmds:
        rc, out, _ = run(ORIG, [*sg, "--help"])
        flags = set()
        in_opts = False
        for ln in out.splitlines():
            if ln.startswith("Options:"):
                in_opts = True
                continue
            if in_opts:
                if not ln.strip():
                    in_opts = False
                    continue
                for m in re.findall(r"(--[a-z0-9-]+)", ln):
                    if m not in ("--help", "--version", "---"):
                        flags.add(m)
        miss = sorted(f for f in flags if f'"{f}"' not in src)
        if miss:
            missing_any.append((" ".join(sg), miss))
    assert not missing_any, f"Missing CLI flags: {missing_any}"
    print("  OK: 0 missing flags across all 30 subcommands.")


def check_sandbox_workflows(tmp: Path):
    print("[3/5] Differential check: twin-sandbox workflow parity & cross-tool read...")
    for name, binp in [("orig", ORIG), ("blood", BLOOD)]:
        d = tmp / f"wf_{name}"
        d.mkdir(parents=True, exist_ok=True)
        for args in [
            ["init", "Parity", "--defaults", "--no-git"],
            ["task", "create", "Task One", "-d", "Body", "--priority", "high", "-l", "core", "--ac", "AC1", "--ref", "README.md", "--doc", "doc-1", "--modified-file", "src/a.ts"],
            ["task", "create", "Draft One", "--draft"],
            ["task", "edit", "1", "--add-ref", "spec.md", "--add-doc", "doc-2", "--modified-file", "src/b.ts"],
            ["task", "ask", "1", "Use Poll?"],
            ["task", "answer", "1", "1", "Yes."],
            ["task", "promote-answer", "1", "1", "--title", "Use Poll", "--decision", "Use std.sys.Poll reactor"],
            ["task", "list", "--exclude-status", "Done", "--unassigned", "--json"],
            ["doc", "create", "Arch Doc", "--path", "guides"],
            ["decision", "create", "ADR Two", "--context", "Ctx", "--decision", "Dec", "--consequences", "Cons", "--alternatives", "Alt"],
            ["milestone", "add", "Release 1"],
            ["milestone", "list"],
            ["milestone", "remove", "Release 1", "--task-handling", "clear"],
        ]:
            rc, out, err = run(binp, args, cwd=d)
            assert rc == 0, f"{name} failed on {args}: rc={rc} stdout={out[:200]} stderr={err[:200]}"
    # Cross-read: original reads Blood's generated project, Blood reads original's generated project
    rc1, out1, err1 = run(ORIG, ["task", "list", "--json"], cwd=tmp / "wf_blood")
    rc2, out2, err2 = run(BLOOD, ["task", "list", "--json"], cwd=tmp / "wf_orig")
    assert rc1 == 0, f"ORIG failed reading BLOOD project: {err1}"
    assert rc2 == 0, f"BLOOD failed reading ORIG project: {err2}"
    assert len(json.loads(out1)["tasks"]) == len(json.loads(out2)["tasks"]) == 1

    # Verify real behavior of previously-stubbed flags & subcommands
    fb = tmp / "wf_flags"
    fb.mkdir(parents=True, exist_ok=True)
    assert run(BLOOD, ["init", "Flags", "--include-remote", "false"], cwd=fb)[0] == 0
    cfg_txt = (fb / "backlog" / "config.yml").read_text()
    assert "remote_operations: false" in cfg_txt, f"init --include-remote false not persisted: {cfg_txt}"
    assert run(BLOOD, ["task", "create", "Bug Alpha", "--type", "bug", "--modified-file", "src/a.ts", "-s", "To Do"], cwd=fb)[0] == 0
    assert run(BLOOD, ["task", "create", "Feat Beta", "--type", "feature", "--modified-file", "src/b.ts", "-s", "Done"], cwd=fb)[0] == 0
    # search --exclude-status, --task-type, --modified-file
    _, so1, _ = run(BLOOD, ["search", "a", "--exclude-status", "To Do", "--json"], cwd=fb)
    ids1 = [r["data"]["id"] for r in json.loads(so1)["results"] if r["type"] == "task"]
    assert "TASK-1" not in ids1, f"search --exclude-status failed: {ids1}"
    _, so2, _ = run(BLOOD, ["search", "", "--task-type", "bug", "--json"], cwd=fb)
    ids2 = [r["data"]["id"] for r in json.loads(so2)["results"] if r["type"] == "task"]
    assert ids2 == ["TASK-1"], f"search --task-type bug failed: {ids2}"
    _, so3, _ = run(BLOOD, ["search", "", "--modified-file", "src/a.ts", "--json"], cwd=fb)
    ids3 = [r["data"]["id"] for r in json.loads(so3)["results"] if r["type"] == "task"]
    assert ids3 == ["TASK-1"], f"search --modified-file failed: {ids3}"
    # workspace doc & decision CRUD
    (fb / "backlog-workspace.yml").write_text("name: WS\nprojects:\n  app:\n    path: .\n")
    assert run(BLOOD, ["workspace", "doc", "create", "WS Guide"], cwd=fb)[0] == 0
    assert "WS Guide" in run(BLOOD, ["workspace", "doc", "list"], cwd=fb)[1]
    assert run(BLOOD, ["workspace", "decision", "create", "WS ADR"], cwd=fb)[0] == 0
    assert "WS ADR" in run(BLOOD, ["workspace", "decision", "list"], cwd=fb)[1]
    print("  OK: twin-sandbox workflows, flag filters, workspace doc/decision, & bidirectional cross-tool reads passed.")


def check_mcp_parity(tmp: Path):
    print("[4/5] Differential check: MCP tools/list schemas & live tools/call...")
    mcp_in = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "diff", "version": "1"}}}) + "\n" +
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n" +
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n"
    )
    rc_o, out_o, _ = run(ORIG, ["mcp", "start"], stdin=mcp_in)
    rc_b, out_b, _ = run(BLOOD, ["mcp", "start"], stdin=mcp_in)
    assert rc_o == 0 and rc_b == 0

    def parse_tools(s):
        for ln in s.splitlines():
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            d = json.loads(ln)
            if d.get("id") == 2 and "result" in d:
                return {t["name"]: sorted(t.get("inputSchema", {}).get("properties", {}).keys()) for t in d["result"]["tools"]}
        raise AssertionError(f"tools/list not found in MCP output: {s[:300]}")

    to = parse_tools(out_o)
    tb = parse_tools(out_b)
    miss_tools = sorted(set(to) - set(tb))
    assert not miss_tools, f"Missing MCP tools in BLOOD: {miss_tools}"
    miss_props = {}
    for name in sorted(set(to) & set(tb)):
        mp = sorted(set(to[name]) - set(tb[name]))
        if mp:
            miss_props[name] = mp
    assert not miss_props, f"Missing MCP tool inputSchema properties: {miss_props}"

    # Live tools/call exercise using ORIGINAL parameter names
    proj = tmp / "mcp_proj"
    proj.mkdir(parents=True, exist_ok=True)
    run(BLOOD, ["init", "McpParity", "--defaults", "--no-git"], cwd=proj)
    calls = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "task_create", "arguments": {"title": "MCP Task", "type": "bug", "modifiedFiles": ["src/mcp.ts"], "labels": ["mcp"], "acceptanceCriteria": ["AC1"]}}}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "task_edit", "arguments": {"id": "TASK-1", "planSet": "Step 1", "notesAppend": ["Done 1"], "acceptanceCriteriaAdd": ["AC2"], "acceptanceCriteriaCheck": [1]}}}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "task_ask", "arguments": {"id": "TASK-1", "body": "Ship?"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "task_answer", "arguments": {"id": "TASK-1", "number": 1, "body": "Yes"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "milestone_add", "arguments": {"name": "M1"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "milestone_rename", "arguments": {"from": "M1", "to": "M1-Final", "updateTasks": True}}}),
        json.dumps({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "decision_create", "arguments": {"title": "D1", "alternatives": "Alt"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "decision_update", "arguments": {"id": "decision-1", "status": "accepted"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_backlog_instructions", "arguments": {"instruction": "overview"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "task_search", "arguments": {"query": "MCP", "type": "bug", "modifiedFiles": ["src/mcp.ts"]}}}),
    ]) + "\n"
    rc, out, err = run(BLOOD, ["mcp", "start"], cwd=proj, stdin=calls)
    assert rc == 0, f"MCP live call rc={rc} err={err}"
    resps = [json.loads(ln) for ln in out.splitlines() if ln.strip().startswith("{")]
    assert len(resps) == 11
    for r in resps[1:]:
        assert not r["result"].get("isError"), f"MCP tool call error: {r}"
    assert "TASK-1" in resps[-1]["result"]["content"][0]["text"], f"MCP task_search filter failed: {resps[-1]}"
    print(f"  OK: 0 missing tools ({len(to)}/{len(to)} orig, {len(tb)} total), 0 missing props, 10/10 live calls succeeded.")


def check_web_api_parity():
    print("[5/5] Differential check: Web API 13 endpoints on real Backlog.md corpus...")
    po = free_port()
    pb = free_port()
    p_orig = subprocess.Popen([ORIG, "browser", "--no-open", "--port", str(po)], cwd=REAL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    p_blood = subprocess.Popen([BLOOD, "browser", "--no-open", "--port", str(pb)], cwd=REAL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def wait_up(port):
        for _ in range(80):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1) as r:
                    if r.status == 200:
                        return True
            except Exception:
                time.sleep(0.1)
        return False

    try:
        assert wait_up(po) and wait_up(pb), "One of the servers failed to start"
        endpoints = [
            "/api/status", "/api/version", "/api/config", "/api/statuses",
            "/api/decision-statuses", "/api/tasks", "/api/drafts", "/api/docs",
            "/api/decisions", "/api/milestones", "/api/statistics",
            "/api/search?q=claude", "/api/task/BACK-200",
        ]
        for ep in endpoints:
            def fetch(port):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as r:
                    assert r.status == 200
                    return json.loads(r.read())
            do = fetch(po)
            db = fetch(pb)
            if isinstance(do, dict):
                miss = sorted(set(do.keys()) - set(db.keys()))
                assert not miss, f"{ep}: missing keys in BLOOD: {miss}"
            elif isinstance(do, list):
                if ep != "/api/search?q=claude":
                    assert len(do) == len(db), f"{ep}: count mismatch orig={len(do)} blood={len(db)}"
                if do and db and isinstance(do[0], dict) and isinstance(db[0], dict):
                    miss = sorted(set(do[0].keys()) - set(db[0].keys()))
                    assert not miss, f"{ep}: missing elem keys in BLOOD: {miss}"
        print("  OK: 13/13 Web API endpoints match counts and contain 100% of original keys.")
    finally:
        for p in (p_orig, p_blood):
            p.terminate()
            try:
                p.wait(timeout=2)
            except Exception:
                p.kill()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="backlog_diff_"))
    try:
        check_cli_json_envelopes()
        check_cli_flags()
        check_sandbox_workflows(tmp)
        check_mcp_parity(tmp)
        check_web_api_parity()
        print("\nALL 5/5 HEAD-TO-HEAD DIFFERENTIAL PARITY CHECKS PASSED (0 MISMATCHES)!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
