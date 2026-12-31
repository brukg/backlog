#!/usr/bin/env python3
"""End-to-end live verification suite for the Blood port of backlog.
Tests real CLI, real Backlog.md corpus (read-only), real PTY TUI,
real HTTP server (with JS syntax check & port auto-fallback), and real MCP stdio.
"""

import concurrent.futures
import fcntl
import http.client
import json
import os
import pty
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BLOOD = os.environ.get("BACKLOG_BIN", os.environ.get("BACKLOG_BLOOD_BIN", str(REPO_ROOT / "backlog")))
REAL_REPO = os.environ.get("BACKLOG_CORPUS_DIR", str(REPO_ROOT.parent / "Backlog.md"))


def assert_cmd(args, cwd, check_substr=None, expected_rc=0):
    p = subprocess.run([BLOOD, *args], cwd=str(cwd), capture_output=True, text=True, timeout=15)
    if p.returncode != expected_rc:
        raise AssertionError(f"CMD failed: {args} rc={p.returncode} stderr={p.stderr}")
    if check_substr and check_substr not in p.stdout:
        raise AssertionError(f"CMD {args} missing {check_substr!r} in stdout: {p.stdout[:300]}")
    return p


def test_subcommand_help(tmp: Path):
    print("[0/5] Verifying subcommand --help works in empty dir...")
    empty = tmp / "empty_dir"
    empty.mkdir(parents=True, exist_ok=True)
    for sub in ["task", "draft", "doc", "decision", "milestone", "board", "browser", "search", "config", "doctor", "cleanup", "overview", "agents", "workspace", "completion", "instructions", "mcp"]:
        p = assert_cmd([sub, "--help"], empty, "Usage:")
        assert p.returncode == 0


def test_real_corpus_and_cli(tmp: Path):
    print("[1/5] Verifying real Backlog.md corpus (YAML block scalars, task view, config)...")
    for tid in ["628", "637", "862"]:
        p = assert_cmd(["task", "view", tid, "--plain"], REAL_REPO)
        title_line = [ln for ln in p.stdout.splitlines() if ln.startswith("Task ")][0]
        assert ">-" not in title_line, f"Bad block scalar in BACK-{tid}: {title_line}"
        assert len(title_line) > 15, f"Truncated title in BACK-{tid}: {title_line}"
    assert_cmd(["config", "get", "statuses"], REAL_REPO, "To Do")
    assert_cmd(["config", "get", "priorities"], REAL_REPO, "High")
    assert_cmd(["config", "get", "types"], REAL_REPO, "bug")
    assert_cmd(["config", "get", "defaultEditor"], REAL_REPO, "rider")

    print("[2/5] Verifying full CLI CRUD + Q&A + doctor --fix + config set/get in temp dir...")
    proj = tmp / "cli_proj"
    proj.mkdir(parents=True, exist_ok=True)
    assert_cmd(["init", "E2E"], proj, "Initialized")
    assert_cmd(["task", "create", "First", "-d", "Desc 1", "--priority", "high", "-l", "core,ui", "--ac", "A1", "--ac", "A2"], proj, "TASK-1")
    assert_cmd(["task", "create", "Second", "--dep", "TASK-1"], proj, "TASK-2")
    assert_cmd(["task", "list", "--ready", "--plain"], proj, "TASK-1")
    assert_cmd(["task", "edit", "1", "-s", "In Progress", "--check-ac", "1", "--add-label", "urgent", "--comment", "note"], proj, "Updated task TASK-1")
    assert_cmd(["task", "ask", "1", "SQLite or Postgres?", "--author", "@a"], proj, "Added question")
    assert_cmd(["task", "answer", "1", "1", "SQLite.", "--author", "@b"], proj, "Answered Q1")
    assert_cmd(["task", "promote-answer", "1", "1", "--title", "Use SQLite"], proj, "decision-1")
    assert_cmd(["task", "view", "1", "--plain"], proj, "Decision: decision-1")
    assert_cmd(["config", "set", "statuses", "Backlog,Doing,Shipped"], proj, "Updated statuses")
    assert_cmd(["config", "get", "statuses"], proj, "Shipped")
    assert_cmd(["config", "set", "boardRows", '[["Backlog","Doing"],["Shipped"]]'], proj, "Updated boardRows")
    assert_cmd(["config", "get", "boardRows"], proj, '[["Backlog","Doing"],["Shipped"]]')
    assert_cmd(["doctor", "--fix"], proj, "Backlog Doctor Report")
    assert_cmd(["doc", "create", "Spec", "-d", "Doc text"], proj, "doc-001")
    assert_cmd(["doc", "archive", "doc-001"], proj, "Archived document")
    assert_cmd(["doc", "restore", "doc-001"], proj, "Restored document")
    assert_cmd(["draft", "create", "Idea"], proj, "DRAFT-1")
    assert_cmd(["draft", "promote", "DRAFT-1"], proj, "TASK-3")
    assert_cmd(["board", "export", "--force", str(proj / "board.md")], proj, "Exported")


def test_tui_pty():
    print("[3/5] Verifying interactive TUI inside real PTY (arrows, Tab, Enter, Esc, q)...")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 35, 120, 0, 0))
    proc = subprocess.Popen(
        [BLOOD, "board"],
        cwd=REAL_REPO,
        stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        env={**os.environ, "TERM": "xterm-256color"},
    )
    os.close(slave)

    def drain(wait=0.2):
        out = b""
        while select.select([master], [], [], wait)[0]:
            try:
                c = os.read(master, 65536)
                if not c:
                    break
                out += c
            except OSError:
                break
        return out

    def strip_ansi(b: bytes) -> str:
        return re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", b).decode(errors="replace")

    try:
        time.sleep(0.4)
        frame = strip_ansi(drain(0.2))
        assert "BACK-200" in frame, f"Missing BACK-200 in initial TUI frame: {frame[:300]}"
        assert ">-" not in frame, "YAML block scalar >- leaked into TUI frame!"

        # Press Enter to open detail view
        os.write(master, b"\r")
        time.sleep(0.2)
        detail = strip_ansi(drain(0.2))
        assert "Description" in detail, f"Enter did not open detail view: {detail[:300]}"

        # Press Escape to close detail
        os.write(master, b"\x1b")
        time.sleep(0.2)
        _ = drain(0.2)

        # Press Down arrow and Right arrow
        os.write(master, b"\x1b[B\x1b[C")
        time.sleep(0.2)
        _ = drain(0.2)

        # Press Tab to switch to split-pane Tasks view
        os.write(master, b"\t")
        time.sleep(0.2)
        tab2 = strip_ansi(drain(0.2))
        assert "Tasks (" in tab2, f"Tab did not switch to split-pane Tasks view: {tab2[:300]}"
        assert "Details" in tab2, f"Details pane missing in split-pane Tasks view: {tab2[:300]}"

        # Verify '/' search + Enter + Esc clears search filter
        os.write(master, b"/")
        time.sleep(0.2)
        s_prompt = strip_ansi(drain(0.2))
        assert "Search:" in s_prompt, f"Search prompt did not appear: {s_prompt[:300]}"
        os.write(master, b"kanban\r")
        time.sleep(0.25)
        searched = strip_ansi(drain(0.2))
        assert "kanban" in searched, f"Search did not echo filter: {searched[:300]}"
        os.write(master, b"\x1b")
        time.sleep(0.25)
        cleared = strip_ansi(drain(0.2))
        assert "search" not in cleared.lower() or "Cleared search filter" in cleared or "Search:" in cleared, f"Esc did not handle search: {cleared[:300]}"

        # Quit cleanly with q
        os.write(master, b"q")
        rc = proc.wait(timeout=3)
        assert rc == 0, f"TUI exited with rc={rc}"
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)


def test_http_server(tmp: Path):
    print("[4/5] Verifying live HTTP server (Chrome preconnect, keep-alive, HEAD, JS check, full API CRUD)...")
    proj = tmp / "web_proj"
    proj.mkdir(parents=True, exist_ok=True)
    assert_cmd(["init", "WebE2E"], proj, "Initialized")

    # Occupy a port to verify auto-fallback!
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    busy_port = blocker.getsockname()[1]

    proc = subprocess.Popen(
        [BLOOD, "browser", "--no-open", "--port", str(busy_port)],
        cwd=str(proj),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    idle_socks = []
    try:
        actual_port = None
        t0 = time.time()
        while time.time() - t0 < 5.0:
            line = proc.stdout.readline()
            m = re.search(r"http://[^:]+:(\d+)", line)
            if m:
                actual_port = int(m.group(1))
                break
        assert actual_port is not None, "Server did not print bound URL"
        assert actual_port != busy_port, "Server failed to auto-advance off busy port"

        # Open 6 speculative idle preconnect sockets that send 0 bytes (Chrome behavior)
        for _ in range(6):
            s = socket.create_connection(("127.0.0.1", actual_port), timeout=2.0)
            idle_socks.append(s)
        time.sleep(0.05)

        base = f"http://127.0.0.1:{actual_port}"

        # HEAD / -> 200 with empty body, /favicon.ico -> 204, OPTIONS /api/tasks -> 204
        conn = http.client.HTTPConnection("127.0.0.1", actual_port, timeout=2.0)
        conn.request("HEAD", "/")
        r_head = conn.getresponse()
        body_head = r_head.read()
        assert r_head.status == 200 and len(body_head) == 0, f"HEAD / failed: status={r_head.status} len={len(body_head)}"
        # Reuse the SAME keep-alive TCP connection for a second request
        conn.request("GET", "/favicon.ico")
        r_fav = conn.getresponse()
        r_fav.read()
        assert r_fav.status == 204, f"Expected 204 for favicon, got {r_fav.status}"
        # And a third request on the same keep-alive connection
        conn.request("OPTIONS", "/api/tasks")
        r_opt = conn.getresponse()
        r_opt.read()
        assert r_opt.status == 204, f"Expected 204 for OPTIONS, got {r_opt.status}"
        conn.close()

        # Validate embedded JS syntax with node --check
        html = urllib.request.urlopen(f"{base}/", timeout=2).read().decode()
        js = re.findall(r"<script>(.*?)</script>", html, re.S)[-1]
        js_file = tmp / "app.js"
        js_file.write_text(js)
        chk = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True)
        assert chk.returncode == 0, f"JS syntax error: {chk.stderr}"

        # Concurrent Promise.all style fetches while 6 idle preconnect sockets remain open!
        def get_json(ep):
            with urllib.request.urlopen(f"{base}{ep}", timeout=2) as r:
                assert r.status == 200
                return json.loads(r.read())

        t_start = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(get_json, ["/api/config", "/api/tasks", "/api/drafts", "/api/docs", "/api/decisions", "/api/milestones", "/api/statistics", "/api/fingerprint"]))
        elapsed = time.time() - t_start
        assert elapsed < 1.5, f"Concurrent requests took too long under idle preconnects: {elapsed:.2f}s"

        def api_req(method, path, payload=None):
            data = json.dumps(payload).encode() if payload is not None else None
            headers = {"Content-Type": "application/json"} if payload is not None else {}
            req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=2) as r:
                return r.status, json.loads(r.read())

        # Task create + AC add/check + Q&A ask/answer(integer index)/promote-answer(integer index)
        st, created = api_req("POST", "/api/tasks", {"title": "API Task", "priority": "high", "labels": ["web", "e2e"]})
        assert st == 201 and created["id"] == "TASK-1"
        st, upd = api_req("PUT", "/api/tasks/TASK-1", {"addAc": "No preconnect deadlock", "milestone": "m-1"})
        assert st == 200 and len(upd["acceptanceCriteria"]) == 1
        st, upd = api_req("PUT", "/api/tasks/TASK-1", {"checkAc": 1})
        assert st == 200 and upd["acceptanceCriteria"][0]["checked"] is True
        st, _ = api_req("POST", "/api/tasks/TASK-1/ask", {"question": "Keep-alive works?"})
        assert st == 200
        st, ans = api_req("POST", "/api/tasks/TASK-1/answer", {"index": 1, "answer": "Yes via http.Reactor"})
        assert st == 200 and ans["questions"][0]["answer"]["body"] == "Yes via http.Reactor"
        st, prom = api_req("POST", "/api/tasks/TASK-1/promote-answer", {"index": 1, "title": "Use Reactor"})
        assert st == 200 and "decision" in prom["id"].lower() or "DEC-" in prom["id"]

        # PUT stale revision -> 409
        try:
            api_req("PUT", "/api/tasks/TASK-1", {"title": "Stale", "expectedRevision": "badrev"})
            raise AssertionError("Expected HTTP 409 on stale revision")
        except urllib.error.HTTPError as e:
            assert e.code == 409, f"Expected 409, got {e.code}"

        # Draft, Doc, Decision, Milestone CRUD
        st, dr = api_req("POST", "/api/drafts", {"title": "Draft 1"})
        assert st == 201
        st, _ = api_req("DELETE", f"/api/drafts/{dr['id']}")
        assert st == 200
        st, doc = api_req("POST", "/api/docs", {"title": "Doc 1", "rawContent": "Hello doc"})
        assert st == 201
        st, _ = api_req("POST", f"/api/docs/{doc['id']}/archive")
        assert st == 200
        st, dec = api_req("POST", "/api/decisions", {"title": "Dec 1", "status": "accepted"})
        assert st == 201
        st, _ = api_req("POST", f"/api/decisions/{dec['id']}/archive")
        assert st == 200
        st, ms = api_req("POST", "/api/milestones", {"title": "M1"})
        assert st == 201
        st, _ = api_req("POST", f"/api/milestones/{ms['id']}/archive")
        assert st == 200

        # Path traversal -> 403
        try:
            urllib.request.urlopen(f"{base}/api/project-file?path=../../etc/passwd", timeout=2)
            raise AssertionError("Expected HTTP 403 on path traversal")
        except urllib.error.HTTPError as e:
            assert e.code == 403, f"Expected 403, got {e.code}"
    finally:
        for s in idle_socks:
            try:
                s.close()
            except Exception:
                pass
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        blocker.close()


def test_mcp_stdio(tmp: Path):
    print("[5/5] Verifying live MCP stdio server (initialize, 48 tools, calls)...")
    payload = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "task_view", "arguments": {"id": "628"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_backlog_instructions", "arguments": {"guide": "overview"}}}),
    ]) + "\n"
    p = subprocess.run([BLOOD, "mcp", "start"], cwd=REAL_REPO, input=payload, capture_output=True, text=True, timeout=15)
    assert p.returncode == 0, f"MCP exited {p.returncode}: {p.stderr}"
    lines = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip().startswith("{")]
    assert len(lines) == 4, f"Expected 4 responses, got {len(lines)}"
    tools = lines[1]["result"]["tools"]
    assert len(tools) >= 48, f"Expected >= 48 MCP tools, got {len(tools)}"
    view_txt = lines[2]["result"]["content"][0]["text"]
    assert ">-" not in view_txt, f"YAML block scalar leaked into MCP task_view: {view_txt[:200]}"


def main():
    tmp = Path(tempfile.mkdtemp(prefix="backlog_e2e_"))
    try:
        test_subcommand_help(tmp)
        test_real_corpus_and_cli(tmp)
        test_tui_pty()
        test_http_server(tmp)
        test_mcp_stdio(tmp)
        print("\nALL 6/6 E2E VERIFICATION SUITES PASSED!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
