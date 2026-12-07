#!/usr/bin/env node
/**
 * Demo lengkap Chrome DevTools Protocol (CDP) tanpa MCP — Node.js.
 *
 * Node 22+ sudah punya WebSocket dan fetch bawaan: tanpa dependency.
 *
 * Jalankan Chrome dulu dengan port debugging (lihat README.md), lalu:
 *
 *     node cdp_agent.mjs [URL]
 *
 * Tanpa argumen URL, demo memakai halaman lokal (server HTTP kecil di
 * 127.0.0.1:8899). Dengan URL, halaman itu yang dibuka.
 *
 * Opsi lewat environment:
 *     CDP_PORT=9222   Port debugging Chrome (default 9222)
 *
 * Yang didemokan (semua lewat WebSocket CDP mentah):
 *     1. Discovery HTTP (/json/version, /json/list)
 *     2. Page.navigate + menunggu Page.loadEventFired
 *     3. Runtime.evaluate (baca judul, teks, dan hasil klik)
 *     4. Runtime.consoleAPICalled (tangkap console.log halaman)
 *     5. Network.requestWillBeSent / responseReceived + Network.getResponseBody
 *     6. DOM.getDocument / DOM.querySelector / DOM.getOuterHTML
 *     7. Emulation.setDeviceMetricsOverride (viewport HP) + screenshot
 *     8. Input.dispatchMouseEvent (klik tombol sungguhan)
 *     9. Target.createTarget / Target.closeTarget (tab baru)
 *     10. Page.captureScreenshot (disimpan sebagai screenshot.png)
 */

import http from "node:http";
import { writeFileSync } from "node:fs";

// ---------------------------------------------------------------------------
// Halaman demo lokal (disajikan dari memori, tanpa file dan tanpa internet)
// ---------------------------------------------------------------------------

const DEMO_HTML = `<!doctype html>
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
`;

const DEMO_API_JSON = JSON.stringify({ pesan: "halo dari api lokal", angka: 42 });

function startDemoServer(port = 8899) {
  const server = http.createServer((req, res) => {
    if (req.url === "/api.json") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(DEMO_API_JSON);
    } else {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end(DEMO_HTML);
    }
  });
  return new Promise((resolve) => {
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}

// ---------------------------------------------------------------------------
// Client CDP minimal (WebSocket mentah, tanpa library CDP)
// ---------------------------------------------------------------------------

class CDPClient {
  /** Satu koneksi WebSocket ke satu target (tab) Chrome. */
  constructor(wsUrl, timeoutMs = 15000) {
    this.ws = new WebSocket(wsUrl);
    this.timeoutMs = timeoutMs;
    this.nextId = 0;
    this.pending = new Map(); // id -> { resolve, reject, timer }
    this.events = []; // [{ method, params }] — semua event yang masuk
    this.ws.addEventListener("message", (e) => {
      const msg = JSON.parse(e.data);
      if (msg.id !== undefined && this.pending.has(msg.id)) {
        const { resolve, reject, timer } = this.pending.get(msg.id);
        clearTimeout(timer);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${msg.error.message}`));
        else resolve(msg.result ?? {});
      } else if (msg.method) {
        this.events.push({ method: msg.method, params: msg.params ?? {} });
      }
    });
  }

  ready() {
    return new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
  }

  /** Kirim perintah, tunggu balasannya. Kembalikan dict `result`. */
  call(method, params = {}, timeoutMs = this.timeoutMs) {
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => reject(new Error(`timeout menunggu balasan ${method} (id ${id})`)),
        timeoutMs,
      );
      this.pending.set(id, { resolve, reject, timer });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  eventsOf(method) {
    return this.events.filter((e) => e.method === method).map((e) => e.params);
  }

  async waitForEvent(method, timeoutMs = 20000) {
    const end = Date.now() + timeoutMs;
    let seen = 0;
    while (Date.now() < end) {
      const evs = this.eventsOf(method);
      if (evs.length > seen) return evs.at(-1);
      seen = evs.length;
      await new Promise((r) => setTimeout(r, 100));
    }
    throw new Error(`timeout menunggu event ${method}`);
  }

  /** Jalankan JavaScript, kembalikan nilainya (bukan remote object). */
  async evaluate(expression) {
    const res = await this.call("Runtime.evaluate", {
      expression,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`JS error: ${JSON.stringify(res.exceptionDetails)}`);
    }
    return res.result.value;
  }

  close() {
    this.ws.close();
  }
}

// ---------------------------------------------------------------------------
// Demo
// ---------------------------------------------------------------------------

const PORT = Number(process.env.CDP_PORT ?? 9222);
const base = `http://127.0.0.1:${PORT}`;

async function getJson(path) {
  const res = await fetch(`${base}${path}`);
  if (!res.ok) throw new Error(`HTTP ${res.status} untuk ${path}`);
  return res.json();
}

async function waitForChrome(timeoutMs = 20000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    try {
      return await getJson("/json/version");
    } catch {
      await new Promise((r) => setTimeout(r, 300));
    }
  }
  throw new Error(
    `Chrome tidak menjawab di port ${PORT}. Jalankan dulu Chrome dengan --remote-debugging-port.`,
  );
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const demoUrlArg = process.argv[2];

  // -- 1. Discovery -------------------------------------------------------
  const version = await waitForChrome();
  console.log(`[1] ${version.Browser} | Protocol ${version["Protocol-Version"]}`);
  const targets = await getJson("/json/list");
  const page = targets.find((t) => t.type === "page");
  console.log(`[1] Target page: ${page.url}`);

  const client = new CDPClient(page.webSocketDebuggerUrl);
  await client.ready();
  let server = null;
  try {
    // -- 2. Aktifkan domain -----------------------------------------------
    for (const m of ["Page.enable", "Runtime.enable", "Network.enable", "Log.enable", "DOM.enable"]) {
      await client.call(m);
    }
    console.log("[2] Domain diaktifkan: Page, Runtime, Network, Log, DOM");
    // Chrome mengirim ulang pesan console yang tersimpan (buffer) saat
    // client baru mengaktifkan Runtime — jadi catat jumlahnya dulu, supaya
    // yang dilaporkan hanya pesan dari navigasi ini.
    await sleep(500);
    const consoleBaseline = client.eventsOf("Runtime.consoleAPICalled").length;
    const logBaseline = client.eventsOf("Log.entryAdded").length;

    // -- 3. Halaman demo / URL --------------------------------------------
    let demoUrl = demoUrlArg;
    if (!demoUrl) {
      server = await startDemoServer();
      // Query unik tiap run: navigasi ke URL yang SAMA dengan URL tab saat
      // ini bisa membuat halaman dimuat dua kali (dan console.log tercatat
      // ganda). Query ini menghindarinya.
      demoUrl = `http://127.0.0.1:8899/?v=${Date.now()}`;
    }
    console.log(`[3] Navigasi ke ${demoUrl}`);
    await client.call("Page.navigate", { url: demoUrl });
    await client.waitForEvent("Page.loadEventFired");
    console.log("[3] Page.loadEventFired diterima");

    // -- 4. Runtime.evaluate ----------------------------------------------
    console.log(`[4] document.title = ${JSON.stringify(await client.evaluate("document.title"))}`);
    console.log(`[4] #teks = ${JSON.stringify(await client.evaluate('document.querySelector("#teks").textContent'))}`);
    console.log(`[4] 1+1 = ${await client.evaluate("1+1")}`);

    // -- 5. Console --------------------------------------------------------
    await sleep(1000); // beri waktu console.log + fetch sampai
    for (const ev of client.eventsOf("Runtime.consoleAPICalled").slice(consoleBaseline)) {
      console.log(`[5] console.${ev.type}:`, (ev.args ?? []).map((a) => a.value));
    }
    for (const ev of client.eventsOf("Log.entryAdded").slice(logBaseline)) {
      console.log(`[5] log [${ev.entry.level}] ${ev.entry.text ?? ""} (${ev.entry.source ?? ""})`);
    }

    // -- 6. Network --------------------------------------------------------
    const sent = client.eventsOf("Network.requestWillBeSent");
    const recv = client.eventsOf("Network.responseReceived");
    console.log(`[6] ${sent.length} request, ${recv.length} response tercatat`);
    for (const r of recv) {
      console.log(`[6]   ${r.response.status} ${r.response.mimeType} ${r.response.url}`);
    }
    const apiReq = recv.find((r) => r.response.url.endsWith("/api.json"));
    if (apiReq) {
      const body = await client.call("Network.getResponseBody", { requestId: apiReq.requestId });
      console.log(`[6] isi /api.json: ${body.body.slice(0, 120)}`);
    }

    // -- 7. DOM ------------------------------------------------------------
    const doc = await client.call("DOM.getDocument");
    const node = await client.call("DOM.querySelector", {
      nodeId: doc.root.nodeId,
      selector: "#judul",
    });
    const outer = await client.call("DOM.getOuterHTML", { nodeId: node.nodeId });
    console.log(`[7] DOM.querySelector('#judul') -> ${outer.outerHTML}`);

    // -- 8. Emulasi HP + screenshot ----------------------------------------
    await client.call("Emulation.setDeviceMetricsOverride", {
      width: 390,
      height: 844,
      deviceScaleFactor: 2,
      mobile: true,
    });
    const shotMobile = await client.call("Page.captureScreenshot", { format: "png" });
    writeFileSync("screenshot-mobile.png", Buffer.from(shotMobile.data, "base64"));
    console.log("[8] screenshot-mobile.png tersimpan (viewport 390x844)");
    await client.call("Emulation.clearDeviceMetricsOverride");

    // -- 9. Klik tombol sungguhan ------------------------------------------
    const rect = await client.evaluate(
      `(() => { const r = document.querySelector('#tombol').getBoundingClientRect();
         return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()`,
    );
    for (const type of ["mousePressed", "mouseReleased"]) {
      await client.call("Input.dispatchMouseEvent", {
        type,
        x: rect.x,
        y: rect.y,
        button: "left",
        clickCount: 1,
      });
    }
    await sleep(500);
    console.log(
      `[9] setelah klik: #hasil = ${JSON.stringify(await client.evaluate('document.querySelector("#hasil").textContent'))}`,
    );

    // -- 10. Screenshot desktop ---------------------------------------------
    const shot = await client.call("Page.captureScreenshot", { format: "png" });
    writeFileSync("screenshot.png", Buffer.from(shot.data, "base64"));
    console.log("[10] screenshot.png tersimpan");

    // -- 11. Tab baru lewat Target ------------------------------------------
    const newTab = await client.call("Target.createTarget", { url: "about:blank" });
    console.log(`[11] tab baru dibuat: ${newTab.targetId.slice(0, 8)}...`);
    await client.call("Target.closeTarget", { targetId: newTab.targetId });
    console.log("[11] tab baru ditutup lagi");
  } finally {
    client.close();
    // Matikan server demo supaya proses Node benar-benar selesai.
    // closeAllConnections wajib: Chrome menahan koneksi keep-alive ke
    // server demo, dan server.close() saja menunggu koneksi itu selesai.
    if (server) {
      server.closeAllConnections?.();
      await new Promise((r) => server.close(r));
    }
  }
  console.log("\nDemo selesai — semua langkah CDP jalan.");
}

main().catch((err) => {
  console.error(`ERROR: ${err.message}`);
  process.exit(1);
});
