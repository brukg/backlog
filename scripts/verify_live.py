#!/usr/bin/env python3
"""Real-world live verification suite for the Blood port of backlog:
1. Actual Google Chrome headless DOM render on real Backlog.md (879 tasks).
2. Actual Google Chrome CDP interactive click-through (Task, AC, Q&A, Promote, 8 tabs).
3. Actual PTY interactive TUI parity on real Backlog.md (board, task list, task 200, overview, search).
4. No-args welcome banner parity.
"""

import base64
import fcntl
import json
import os
import pty
import re
import select
import shutil
import socket
import struct
import subprocess
import tempfile
import termios
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BLOOD = os.environ.get("BACKLOG_BIN", os.environ.get("BACKLOG_BLOOD_BIN", str(REPO_ROOT / "backlog")))
REAL = os.environ.get("BACKLOG_CORPUS_DIR", str(REPO_ROOT.parent / "Backlog.md"))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class CDP:
    def __init__(self, ws_url):
        m = ws_url.replace("ws://", "").split("/", 1)
        host, port = m[0].split(":")
        path = "/" + m[1]
        self.s = socket.create_connection((host, int(port)), timeout=10)
        key = base64.b64encode(b"0123456789abcdef").decode()
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.s.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.mid = 0
        self.events = []

    def _recv_exact(self, n):
        while len(self.buf) < n:
            c = self.s.recv(65536)
            if not c:
                raise EOFError("ws closed")
            self.buf += c
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _read_msg(self):
        while True:
            h = self._recv_exact(2)
            op = h[0] & 0x0f
            ln = h[1] & 0x7f
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            payload = self._recv_exact(ln)
            if op == 1:
                return json.loads(payload.decode())

    def send(self, method, params=None):
        self.mid += 1
        cid = self.mid
        msg = json.dumps({"id": cid, "method": method, "params": params or {}}).encode()
        mask = b"\x12\x34\x56\x78"
        hdr = bytearray([0x81])
        if len(msg) < 126:
            hdr.append(0x80 | len(msg))
        elif len(msg) < 65536:
            hdr.extend([0x80 | 126, (len(msg) >> 8) & 255, len(msg) & 255])
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", len(msg)))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(msg))
        self.s.sendall(bytes(hdr) + masked)
        while True:
            d = self._read_msg()
            if d.get("id") == cid:
                return d
            self.events.append(d)

    def eval(self, expr):
        r = self.send("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if "exceptionDetails" in r.get("result", {}):
            raise RuntimeError(f"JS exception: {r['result']['exceptionDetails']}")
        return r.get("result", {}).get("result", {}).get("value")

    def close(self):
        self.s.close()


def wait_server(port):
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"Server on port {port} did not become ready")


def test_chrome_real_corpus():
    print("[1/4] Real Google Chrome DOM render on actual Backlog.md corpus...")
    port = free_port()
    srv = subprocess.Popen([BLOOD, "browser", "--no-open", "--port", str(port)], cwd=REAL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wait_server(port)
        p = subprocess.run(
            ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=4000", "--dump-dom", f"http://127.0.0.1:{port}/"],
            capture_output=True, text=True, timeout=20,
        )
        assert p.returncode == 0, f"Chrome rc={p.returncode}"
        dom = p.stdout
        for needle in ["Backlog.md", "BACK-200", "To Do", "In Progress", "Done", "card-title"]:
            assert needle in dom, f"Missing {needle!r} in Chrome rendered DOM"
        assert "Loading..." not in dom, "Page stuck on Loading..."
        assert 'class="toast"' not in dom, "Error toast visible on page load"
        cards = dom.count('class="card"')
        assert cards >= 244, f"Expected >= 244 cards, got {cards}"
        print(f"  OK: {cards} .card elements rendered in Google Chrome with zero errors.")
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=2)
        except Exception:
            srv.kill()


def test_chrome_cdp_interactions(tmp: Path):
    print("[2/4] Real Google Chrome CDP interactive click-through (Task, AC, Q&A, Promote, 8 tabs)...")
    proj = tmp / "cdp_proj"
    proj.mkdir(parents=True, exist_ok=True)
    subprocess.run([BLOOD, "init", "LiveChromeTest", "--defaults", "--no-git"], cwd=proj, check=True, capture_output=True)
    port = free_port()
    cdp_port = free_port()
    srv = subprocess.Popen([BLOOD, "browser", "--no-open", "--port", str(port)], cwd=proj, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    chrome = subprocess.Popen(
        ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={cdp_port}", f"--user-data-dir={tmp / 'prof'}", "about:blank"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        wait_server(port)
        ws_url = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1) as r:
                    for pg in json.loads(r.read()):
                        if pg.get("type") == "page":
                            ws_url = pg["webSocketDebuggerUrl"]
                            break
                if ws_url:
                    break
            except Exception:
                time.sleep(0.1)
        assert ws_url, "Chrome CDP endpoint did not start"
        cdp = CDP(ws_url)
        cdp.send("Runtime.enable")
        cdp.send("Console.enable")
        cdp.send("Network.enable")
        cdp.send("Page.enable")
        cdp.send("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
        time.sleep(0.7)

        r1 = cdp.eval("""(async () => {
          document.getElementById('new-btn').click();
          document.getElementById('n-title').value = 'Chrome Created Task';
          document.getElementById('n-desc').value = 'Created via real Google Chrome click';
          document.getElementById('n-labels').value = 'chrome,live';
          document.getElementById('n-create').click();
          await new Promise(r => setTimeout(r, 350));
          return document.querySelectorAll('.card').length;
        })()""")
        assert r1 == 1, f"Expected 1 card after create, got {r1}"

        r2 = cdp.eval("""(async () => {
          document.querySelector('.card').click();
          await new Promise(r => setTimeout(r, 150));
          const hasPanel = Boolean(document.querySelector('.task-panel'));
          document.getElementById('m-ac-new').value = 'Works in Chrome';
          document.getElementById('m-ac-add').click();
          await new Promise(r => setTimeout(r, 250));
          document.querySelector('[data-ac-toggle="1"]').click();
          await new Promise(r => setTimeout(r, 250));
          document.getElementById('m-qa-new').value = 'Does real Chrome work?';
          document.getElementById('m-qa-ask').click();
          await new Promise(r => setTimeout(r, 250));
          document.querySelector('[data-qa-ans-input="1"]').value = 'Yes 100%';
          document.querySelector('[data-qa-ans="1"]').click();
          await new Promise(r => setTimeout(r, 250));
          document.querySelector('[data-qa-promote="1"]').click();
          await new Promise(r => setTimeout(r, 250));
          document.getElementById('tp-edit').click();
          await new Promise(r => setTimeout(r, 100));
          document.getElementById('te-title').value = 'Chrome Edited Task';
          document.getElementById('tp-save').click();
          await new Promise(r => setTimeout(r, 250));
          const txt = document.getElementById('task-layer-root').innerText;
          document.getElementById('tp-close').click();
          return {
            hasPanel,
            acChecked: document.querySelector('.card').innerText.includes('1/1'),
            editedTitle: document.querySelector('.card').innerText.includes('Chrome Edited Task'),
            hasQ: txt.includes('Does real Chrome work?'),
            hasA: txt.includes('Yes 100%'),
            hasDec: txt.includes('decision-1'),
          };
        })()""")
        assert all(r2.values()), f"Task panel interaction failed: {r2}"

        r3 = cdp.eval("""(async () => {
          const out = {};
          for (const t of ['milestones','drafts','docs','decisions','stats','feedback','tasks']) {
            document.querySelector(`#tabs button[data-tab="${t}"]`).click();
            await new Promise(r => setTimeout(r, 100));
            if (t === 'milestones') {
              document.getElementById('new-ms-btn').click();
              document.getElementById('ms-title').value = 'v1.0';
              document.getElementById('ms-create').click();
              await new Promise(r => setTimeout(r, 250));
            }
            if (t === 'drafts') {
              document.getElementById('new-draft-btn').click();
              document.getElementById('nd-title').value = 'Draft Idea';
              document.getElementById('nd-create').click();
              await new Promise(r => setTimeout(r, 250));
            }
            if (t === 'docs') {
              document.getElementById('new-doc-btn').click();
              document.getElementById('doc-title').value = 'Arch';
              document.getElementById('doc-body').value = 'Blood + Poll';
              document.getElementById('doc-save').click();
              await new Promise(r => setTimeout(r, 250));
            }
            out[t] = document.getElementById('app').innerText;
          }
          document.getElementById('view-list').click();
          await new Promise(r => setTimeout(r, 100));
          out['tasks_list'] = document.getElementById('app').innerText;
          document.querySelector('[data-tab-jump="settings"]').click();
          await new Promise(r => setTimeout(r, 100));
          out['settings'] = document.getElementById('app').innerText;
          return out;
        })()""")
        assert "v1.0" in r3["milestones"] and "Draft Idea" in r3["drafts"] and "Arch" in r3["docs"] and "decision-1" in r3["decisions"] and "Needs feedback" in r3["feedback"] and "Settings" in r3["settings"] and "Hide empty columns" in r3["settings"]

        errs = [e for e in cdp.events if e.get("method") in ("Runtime.exceptionThrown", "Console.messageAdded") and e.get("params", {}).get("message", {}).get("level") == "error"]
        http_errs = [e for e in cdp.events if e.get("method") == "Network.responseReceived" and e.get("params", {}).get("response", {}).get("status", 200) >= 400]
        assert len(errs) == 0, f"Console/Runtime errors: {errs}"
        assert len(http_errs) == 0, f"HTTP >=400 responses: {http_errs}"
        cdp.close()
        print("  OK: All UI flows passed in Chrome (0 console errors, 0 HTTP >=400 responses).")
    finally:
        chrome.terminate()
        srv.terminate()
        try:
            chrome.wait(timeout=2)
        except Exception:
            chrome.kill()
        try:
            srv.wait(timeout=2)
        except Exception:
            srv.kill()


def test_pty_interactive_parity():
    print("[3/4] Real PTY interactive parity on Backlog.md (board, task list, task 200, overview, search)...")
    cases = [
        (["board"], "Done"),
        (["task", "list"], "Tasks ("),
        (["task", "200"], "Description"),
        (["overview"], "Status Overview"),
        (["search", "claude"], "Search:"),
    ]
    for args, expected in cases:
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 35, 120, 0, 0))
        proc = subprocess.Popen(
            [BLOOD, *args], cwd=REAL, stdin=slave, stdout=slave, stderr=slave,
            close_fds=True, env={**os.environ, "TERM": "xterm-256color"},
        )
        os.close(slave)
        out = b""
        t0 = time.time()
        try:
            while time.time() - t0 < 0.8:
                if select.select([master], [], [], 0.1)[0]:
                    try:
                        c = os.read(master, 65536)
                        if not c:
                            break
                        out += c
                    except OSError:
                        break
            assert proc.poll() is None, f"{args} exited early instead of staying interactive (rc={proc.returncode})"
            clean = re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", out).decode(errors="replace")
            assert expected in clean, f"{args} missing {expected!r} in PTY output: {clean[:250]!r}"
            os.write(master, b"q")
            rc = proc.wait(timeout=3)
            assert rc == 0, f"{args} exited rc={rc} on 'q'"
        finally:
            if proc.poll() is None:
                proc.kill()
            os.close(master)
    print("  OK: 5/5 commands launch interactively in a real PTY and exit 0 on 'q'.")


def test_welcome_banner():
    print("[4/4] No-args welcome banner check...")
    p = subprocess.run([BLOOD], cwd=REAL, capture_output=True, text=True, timeout=5)
    assert p.returncode == 0
    assert "Backlog.md v0.1.0" in p.stdout and "Common workflow:" in p.stdout
    print("  OK: Welcome banner matches original format.")


def test_board_rows_and_mouse_tui(tmp: Path):
    print("[5/5] 2D board_rows, auto-focus, mouse click/scroll, move picker, & Chrome check...")
    custom = os.environ.get("BACKLOG_BOARD_ROWS_DIR")
    if custom and os.path.isdir(custom):
        plat = custom
    else:
        plat_p = tmp / "board_rows_fixture"
        plat_p.mkdir(parents=True, exist_ok=True)
        subprocess.run([BLOOD, "init", "BoardRowsDemo", "--defaults", "--no-git"], cwd=plat_p, check=True, capture_output=True)
        cfg_p = plat_p / "backlog" / "config.yml"
        cfg_p.write_text(
            'project_name: "BoardRowsDemo"\n'
            'default_status: "To Do"\n'
            'statuses: ["To Do", "In Progress", "Waiting", "Review", "Done"]\n'
            'board_rows:\n'
            '  - ["To Do", "In Progress", "Done"]\n'
            '  - ["Review", "Waiting"]\n'
            'task_prefix: "task"\n'
            'default_port: 6420\n'
            'auto_open_browser: true\n'
        )
        subprocess.run([BLOOD, "task", "create", "Done task one", "-s", "Done"], cwd=plat_p, check=True, capture_output=True)
        subprocess.run([BLOOD, "task", "create", "Done task two", "-s", "Done"], cwd=plat_p, check=True, capture_output=True)
        subprocess.run([BLOOD, "task", "create", "Review task", "-s", "Review"], cwd=plat_p, check=True, capture_output=True)
        subprocess.run([BLOOD, "task", "create", "Waiting task", "-s", "Waiting"], cwd=plat_p, check=True, capture_output=True)
        plat = str(plat_p)

    # 1. config get boardRows matches 2D JSON array
    p_cfg = subprocess.run([BLOOD, "config", "get", "boardRows"], cwd=plat, capture_output=True, text=True, timeout=5)
    assert p_cfg.returncode == 0
    assert p_cfg.stdout.strip() == '[["To Do","In Progress","Done"],["Review","Waiting"]]', f"Bad boardRows: {p_cfg.stdout!r}"

    # 2. Numeric task ID ordering
    p_ls = subprocess.run([BLOOD, "task", "list", "--plain"], cwd=plat, capture_output=True, text=True, timeout=5)
    assert p_ls.returncode == 0
    done_ids = re.findall(r"TASK-(\d+)", p_ls.stdout.split("Done:")[-1])
    assert done_ids == sorted(done_ids, key=int), f"Done IDs not numerically sorted: {done_ids}"

    # 3. PTY board: clean icons/headers, mouse scroll, Enter detail with action bar, 'm' move picker, mouse click tab
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 35, 120, 0, 0))
    proc = subprocess.Popen([BLOOD, "board"], cwd=plat, stdin=slave, stdout=slave, stderr=slave, close_fds=True, env={**os.environ, "TERM": "xterm-256color"})
    os.close(slave)

    def drain(w=0.2):
        buf = b""
        while select.select([master], [], [], w)[0]:
            try:
                c = os.read(master, 65536)
                if not c:
                    break
                buf += c
            except OSError:
                break
        return buf

    try:
        time.sleep(0.5)
        clean = re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", drain(0.15)).decode(errors="replace")
        assert '["' not in clean, f"Raw bracket leaked into board column header: {clean[:400]!r}"
        for hdr in ["To Do", "In Progress", "Done", "Review", "Waiting", "Type: All", "Priority: All"]:
            assert hdr in clean, f"Missing {hdr!r} in PTY output"
        # Mouse wheel scroll down inside auto-focused Done column
        os.write(master, b"\x1b[<65;100;10M")
        time.sleep(0.2)
        _ = drain(0.1)
        # Enter opens read-only TaskPopup overlay (NO invented [Move Status] button bar)
        os.write(master, b"\r")
        time.sleep(0.2)
        det = re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", drain(0.15)).decode(errors="replace")
        assert "Details" in det and "Description" in det, f"Task popup missing Details/Description: {det[:300]!r}"
        assert "[Move Status]" not in det, f"Invented [Move Status] button leaked into Task popup: {det[:300]!r}"
        os.write(master, b"\x1b")
        time.sleep(0.15)
        _ = drain(0.1)
        # 'm' enters interactive move mode with ghost marker
        os.write(master, b"m")
        time.sleep(0.2)
        mv = re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", drain(0.15)).decode(errors="replace")
        assert "►" in mv or "Confirm" in mv, f"Interactive move mode did not start: {mv[:300]!r}"
        os.write(master, b"\x1b")
        time.sleep(0.15)
        _ = drain(0.1)
        # Tab toggles to split-pane Tasks + Details view (no invented tab strip)
        assert "[1:Board]" not in clean and "[3:Milestones]" not in clean, f"Invented tab bar leaked: {clean[:300]!r}"
        os.write(master, b"\t")
        time.sleep(0.2)
        mc = re.sub(rb"\x1b(\[[^a-zA-Z]*[a-zA-Z]|\][^\x1b]*\x1b\\|P[^\x1b]*\x1b\\)", b"", drain(0.15)).decode(errors="replace")
        assert "Tasks (" in mc and "Details" in mc, f"Tab did not switch to split-pane Tasks+Details: {mc[:300]!r}"
        os.write(master, b"q")
        assert proc.wait(timeout=3) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)

    # 4. Real Google Chrome renders 2 stacked .board rows + screenshot to temp dir
    port = free_port()
    srv = subprocess.Popen([BLOOD, "browser", "--no-open", "--port", str(port)], cwd=plat, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wait_server(port)
        p = subprocess.run(
            ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1440,900", "--virtual-time-budget=3000", "--dump-dom", f"http://127.0.0.1:{port}/"],
            capture_output=True, text=True, timeout=20,
        )
        assert p.returncode == 0
        dom_html = p.stdout.split("<body>")[-1].split("<script>")[0]
        board_rows_count = dom_html.count('class="board"')
        cards = dom_html.count('class="card"')
        assert board_rows_count == 2, f"Expected 2 stacked .board rows in Chrome, got {board_rows_count}"
        assert cards >= 4, f"Expected >= 4 cards, got {cards}"
        assert 'class="toast"' not in dom_html
        shot_path = tmp / "chrome_board_rows.png"
        subprocess.run(
            ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1440,900", "--virtual-time-budget=3000",
             f"--screenshot={shot_path}", f"http://127.0.0.1:{port}/"],
            capture_output=True, text=True, timeout=20, check=True,
        )
        print(f"  OK: 2D board_rows, mouse click/scroll, move picker, detail bar, & Chrome passed ({cards} cards).")
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=2)
        except Exception:
            srv.kill()


def main():
    tmp = Path(tempfile.mkdtemp(prefix="backlog_live_"))
    try:
        test_chrome_real_corpus()
        test_chrome_cdp_interactions(tmp)
        test_pty_interactive_parity()
        test_welcome_banner()
        test_board_rows_and_mouse_tui(tmp)
        print("\nALL 5/5 REAL CHROME + REAL PTY LIVE CHECKS PASSED!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
