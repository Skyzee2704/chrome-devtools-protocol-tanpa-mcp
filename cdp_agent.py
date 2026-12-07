#!/usr/bin/env python3
"""Demo lengkap Chrome DevTools Protocol (CDP) tanpa MCP — Python.

Menjalankan Chrome tidak termasuk di sini: jalankan dulu Chrome dengan
port debugging (lihat README.md), lalu jalankan script ini:

    python3 cdp_agent.py

Opsi:
    --port 9222            Port debugging Chrome (default 9222)
    --chrome PATH          Jalankan Chrome sendiri dari binary ini
                           (default: sambung ke Chrome yang sudah jalan)
    URL                    Buka URL ini, bukan halaman demo lokal
                           (contoh: python3 cdp_agent.py https://example.com)

Yang didemokan (semua lewat WebSocket CDP mentah):
    1. Discovery HTTP (/json/version, /json/list)
    2. Page.navigate + menunggu Page.loadEventFired
    3. Runtime.evaluate (baca judul, teks, dan hasil klik)
    4. Runtime.consoleAPICalled (tangkap console.log halaman)
    5. Network.requestWillBeSent / responseReceived + Network.getResponseBody
    6. DOM.getDocument / DOM.querySelector / DOM.getOuterHTML
    7. Emulation.setDeviceMetricsOverride (viewport HP) + screenshot
    8. Input.dispatchMouseEvent (klik tombol sungguhan)
    9. Target.createTarget / Target.closeTarget (tab baru)
    10. Page.captureScreenshot (disimpan sebagai screenshot.png)

Hanya butuh: pip install websocket-client
"""

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# Halaman demo lokal (disajikan dari memori, tanpa file dan tanpa internet)
# ---------------------------------------------------------------------------

DEMO_HTML = """<!doctype html>
<html lang="id"><head><meta charset="utf-8"><title>Demo CDP</title></head>
<body>
<h1 id="judul">Halo dari CDP</h1>
<p id="teks">Halaman demo untuk Chrome DevTools Protocol.</p>
<button id="tombol">Klik aku</button>
<p id="hasil">Belum diklik.</p>
<script>
  console.log('halo cdp');
  console.warn('ini peringatan dari halaman');
  document.getElementById('tombol').addEventListener('click', () => {
    document.getElementById('hasil').textContent = 'Tombol sudah diklik!';
  });
  fetch('/api.json').then(r => r.json()).then(d => {
    console.log('data api:', d.pesan);
  });
</script>
</body></html>
"""

DEMO_API_JSON = b'{"pesan": "halo dari api lokal", "angka": 42}'


class _DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - nama dari stdlib
        if self.path == "/api.json":
            body, ctype = DEMO_API_JSON, "application/json"
        else:
            body, ctype = DEMO_HTML.encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # diam, jangan penuhi stdout
        pass


def start_demo_server(port=8899):
    server = ThreadingHTTPServer(("127.0.0.1", port), _DemoHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}/"


# ---------------------------------------------------------------------------
# Client CDP minimal (WebSocket mentah, tanpa library CDP)
# ---------------------------------------------------------------------------

class CDPError(RuntimeError):
    pass


class CDPClient:
    """Satu koneksi WebSocket ke satu target (tab) Chrome."""

    def __init__(self, ws_url, timeout=15):
        import websocket  # pip install websocket-client

        self._ws = websocket.create_connection(ws_url, timeout=timeout)
        self._timeout = timeout
        self._next_id = 0
        self._lock = threading.Lock()
        self._pending = {}  # id -> (threading.Event, dict hasil)
        self.events = []  # [(method, params)] — semua event yang masuk
        self._reader_stop = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self):
        while not self._reader_stop:
            try:
                msg = json.loads(self._ws.recv())
            except Exception:
                break
            if "id" in msg:
                with self._lock:
                    slot = self._pending.get(msg["id"])
                if slot is not None:
                    slot[1].update(msg)
                    slot[0].set()
            elif "method" in msg:
                with self._lock:
                    self.events.append((msg["method"], msg.get("params", {})))

    def call(self, method, params=None, timeout=None):
        """Kirim perintah, tunggu balasannya. Kembalikan dict `result`."""
        with self._lock:
            self._next_id += 1
            mid = self._next_id
        event = threading.Event()
        slot = [{}, event]
        with self._lock:
            self._pending[mid] = (event, slot[0])
        self._ws.send(json.dumps(
            {"id": mid, "method": method, "params": params or {}}))
        if not event.wait(timeout or self._timeout):
            raise CDPError(f"timeout menunggu balasan {method} (id {mid})")
        with self._lock:
            self._pending.pop(mid, None)
        msg = slot[0]
        if "error" in msg:
            raise CDPError(f"{method} gagal: {msg['error']}")
        return msg.get("result", {})

    def events_of(self, method):
        with self._lock:
            return [p for m, p in self.events if m == method]

    def wait_for_event(self, method, timeout=15):
        """Tunggu satu event bernama `method`, kembalikan params-nya."""
        end = time.time() + timeout
        seen = 0
        while time.time() < end:
            evs = self.events_of(method)
            if len(evs) > seen:
                return evs[-1]
            seen = len(evs)
            time.sleep(0.1)
        raise CDPError(f"timeout menunggu event {method}")

    def evaluate(self, expression):
        """Jalankan JavaScript, kembalikan nilainya (bukan remote object)."""
        res = self.call("Runtime.evaluate",
                        {"expression": expression, "returnByValue": True})
        if "exceptionDetails" in res:
            raise CDPError(f"JS error: {res['exceptionDetails']}")
        return res["result"]["value"]

    def close(self):
        self._reader_stop = True
        try:
            self._ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Helper discovery HTTP
# ---------------------------------------------------------------------------

def http_json(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def wait_for_chrome(port, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            return http_json(f"http://127.0.0.1:{port}/json/version")
        except Exception:
            time.sleep(0.3)
    raise CDPError(f"Chrome tidak menjawab di port {port}. "
                   "Jalankan dulu Chrome dengan --remote-debugging-port.")


def start_chrome(chrome_bin, port):
    profile = tempfile.mkdtemp(prefix="cdp-profile-")
    args = [chrome_bin, "--headless=new",
            f"--remote-debugging-port={port}",
            "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
            f"--user-data-dir={profile}", "about:blank"]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    return proc


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("url", nargs="?", help="URL yang dibuka (default: demo lokal)")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--chrome", help="binary Chrome/Chromium (jalankan sendiri)")
    args = ap.parse_args()

    chrome_proc = None
    if args.chrome:
        print(f"[1] Menjalankan Chrome ({args.chrome}) ...")
        chrome_proc = start_chrome(args.chrome, args.port)
    try:
        # -- 1. Discovery -------------------------------------------------
        version = wait_for_chrome(args.port)
        print(f"[1] {version['Browser']} | Protocol {version['Protocol-Version']}")
        targets = http_json(f"http://127.0.0.1:{args.port}/json/list")
        page = next(t for t in targets if t["type"] == "page")
        print(f"[1] Target page: {page['url']}")

        client = CDPClient(page["webSocketDebuggerUrl"])
        try:
            # -- 2. Aktifkan domain ---------------------------------------
            for method in ("Page.enable", "Runtime.enable",
                           "Network.enable", "Log.enable", "DOM.enable"):
                client.call(method)
            print("[2] Domain diaktifkan: Page, Runtime, Network, Log, DOM")
            # Chrome mengirim ulang pesan console yang tersimpan (buffer)
            # saat client baru mengaktifkan Runtime — jadi catat jumlahnya
            # dulu, supaya yang dilaporkan hanya pesan dari navigasi ini.
            time.sleep(0.5)
            console_baseline = len(
                client.events_of("Runtime.consoleAPICalled"))
            log_baseline = len(client.events_of("Log.entryAdded"))

            # -- 3. Halaman demo / URL ------------------------------------
            if args.url:
                demo_url = args.url
                server = None
            else:
                server, demo_url = start_demo_server()
                # Query unik tiap run: navigasi ke URL yang SAMA dengan URL
                # tab saat ini bisa membuat halaman dimuat dua kali (dan
                # console.log tercatat ganda). Query ini menghindarinya.
                demo_url = demo_url + f"?v={int(time.time())}"
            print(f"[3] Navigasi ke {demo_url}")
            client.call("Page.navigate", {"url": demo_url})
            client.wait_for_event("Page.loadEventFired", timeout=20)
            print("[3] Page.loadEventFired diterima")

            # -- 4. Runtime.evaluate --------------------------------------
            print(f"[4] document.title = {client.evaluate('document.title')!r}")
            print(f"[4] #teks = {client.evaluate('document.querySelector(\"#teks\").textContent')!r}")
            print(f"[4] 1+1 = {client.evaluate('1+1')}")

            # -- 5. Console -----------------------------------------------
            time.sleep(1)  # beri waktu console.log + fetch sampai
            for ev in client.events_of("Runtime.consoleAPICalled")[console_baseline:]:
                args_text = [a.get("value") for a in ev.get("args", [])]
                print(f"[5] console.{ev['type']}: {args_text}")
            for ev in client.events_of("Log.entryAdded")[log_baseline:]:
                e = ev["entry"]
                print(f"[5] log [{e['level']}] {e.get('text', '')} "
                      f"({e.get('source', '')})")

            # -- 6. Network -----------------------------------------------
            sent = client.events_of("Network.requestWillBeSent")
            recv = client.events_of("Network.responseReceived")
            print(f"[6] {len(sent)} request, {len(recv)} response tercatat")
            for r in recv:
                resp = r["response"]
                print(f"[6]   {resp['status']} {resp['mimeType']} {resp['url']}")
            api_req = next((r["requestId"] for r in recv
                            if r["response"]["url"].endswith("/api.json")), None)
            if api_req:
                body = client.call("Network.getResponseBody",
                                   {"requestId": api_req})
                print(f"[6] isi /api.json: {body['body'][:120]}")

            # -- 7. DOM ----------------------------------------------------
            doc = client.call("DOM.getDocument")
            root_id = doc["root"]["nodeId"]
            node = client.call("DOM.querySelector",
                               {"nodeId": root_id, "selector": "#judul"})
            outer = client.call("DOM.getOuterHTML",
                                {"nodeId": node["nodeId"]})
            print(f"[7] DOM.querySelector('#judul') -> {outer['outerHTML']}")

            # -- 8. Emulasi HP + screenshot -------------------------------
            client.call("Emulation.setDeviceMetricsOverride",
                        {"width": 390, "height": 844, "deviceScaleFactor": 2,
                         "mobile": True})
            shot = client.call("Page.captureScreenshot", {"format": "png"})
            with open("screenshot-mobile.png", "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            print("[8] screenshot-mobile.png tersimpan (viewport 390x844)")
            client.call("Emulation.clearDeviceMetricsOverride")

            # -- 9. Klik tombol sungguhan ---------------------------------
            rect = client.evaluate(
                "(() => { const r = document.querySelector('#tombol')"
                ".getBoundingClientRect(); return {x: r.x + r.width/2, "
                "y: r.y + r.height/2}; })()")
            for typ in ("mousePressed", "mouseReleased"):
                client.call("Input.dispatchMouseEvent",
                            {"type": typ, "x": rect["x"], "y": rect["y"],
                             "button": "left", "clickCount": 1})
            time.sleep(0.5)
            print(f"[9] setelah klik: #hasil = "
                  f"{client.evaluate('document.querySelector(\"#hasil\").textContent')!r}")

            # -- 10. Screenshot desktop ------------------------------------
            shot = client.call("Page.captureScreenshot", {"format": "png"})
            with open("screenshot.png", "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            print("[10] screenshot.png tersimpan")

            # -- 11. Tab baru lewat Target ---------------------------------
            new_tab = client.call("Target.createTarget", {"url": "about:blank"})
            print(f"[11] tab baru dibuat: {new_tab['targetId'][:8]}...")
            client.call("Target.closeTarget",
                        {"targetId": new_tab["targetId"]})
            print("[11] tab baru ditutup lagi")
        finally:
            client.close()
        print("\nDemo selesai — semua langkah CDP jalan.")
    finally:
        if chrome_proc is not None:
            chrome_proc.terminate()


if __name__ == "__main__":
    try:
        main()
    except CDPError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
