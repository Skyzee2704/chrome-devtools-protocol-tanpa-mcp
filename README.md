# Chrome DevTools Protocol (CDP) Tanpa MCP

> Tutorial paling lengkap berbahasa Indonesia untuk mengendalikan Chrome
> langsung lewat **Chrome DevTools Protocol** — tanpa server MCP, tanpa
> Puppeteer, tanpa Playwright. Agent kamu berbicara ke Chrome lewat
> WebSocket mentah: navigasi, JavaScript, console, network, DOM, emulasi,
> klik, dan screenshot.

Repo ini berisi tutorial lengkap (**README ini**) + dua contoh yang bisa
dijalankan: [`cdp_agent.py`](cdp_agent.py) (Python) dan
[`cdp_agent.mjs`](cdp_agent.mjs) (Node.js). Keduanya mendemokan 11 langkah
CDP dari nol sampai screenshot — dan semuanya sudah dites langsung.

**Lingkungan yang terverifikasi** (8 Des 2026, VM Linux):

| Komponen | Versi |
| --- | --- |
| Chrome (Chromium bawaan Playwright) | 159.0.8154.6 |
| Protocol-Version | 1.3 |
| Python | 3.12 + `websocket-client` |
| Node.js | v24.22.1 (WebSocket + fetch bawaan, tanpa dependency) |

Versi Chrome di tempat lain boleh berbeda — protokolnya sama. Kalau ada
metode yang tidak ada di Chrome lamamu, cek skema live browser kamu di
`http://127.0.0.1:9222/json/protocol`.

## Daftar isi

- [1. Apa itu CDP — dan kenapa tanpa MCP?](#1-apa-itu-cdp--dan-kenapa-tanpa-mcp)
- [2. Cara kerja CDP dalam 3 langkah](#2-cara-kerja-cdp-dalam-3-langkah)
- [3. Menjalankan Chrome dengan port debugging](#3-menjalankan-chrome-dengan-port-debugging)
- [4. Discovery lewat HTTP](#4-discovery-lewat-http)
- [5. Sesi WebSocket: format pesan](#5-sesi-websocket-format-pesan)
- [6. Domain-domain penting](#6-domain-domain-penting)
- [7. Contoh lengkap Python](#7-contoh-lengkap-python)
- [8. Contoh lengkap Node.js](#8-contoh-lengkap-nodejs)
- [9. Pola integrasi ke agent](#9-pola-integrasi-ke-agent)
- [10. MCP vs CDP langsung](#10-mcp-vs-cdp-langsung)
- [11. Troubleshooting](#11-troubleshooting)
- [12. Keamanan](#12-keamanan)
- [Referensi](#referensi)

## 1. Apa itu CDP — dan kenapa tanpa MCP?

**Chrome DevTools Protocol (CDP)** adalah protokol resmi berbasis JSON
yang dipakai Chrome DevTools sendiri untuk mengendalikan Chrome. Semua
yang bisa dilakukan panel DevTools — navigasi, menjalankan JavaScript,
membaca console, memantau network, menginspeksi DOM, mengambil screenshot
— tersedia sebagai perintah CDP. Puppeteer, Playwright, Lighthouse, dan
`chrome-devtools-mcp` semuanya dibangun di atas protokol yang sama.

**MCP** (`chrome-devtools-mcp`) adalah *server perantara*: agent memanggil
tool MCP, server itu menerjemahkan tool menjadi perintah CDP, lalu
meneruskannya ke Chrome. **Tanpa MCP**, agent mengirim perintah CDP
langsung ke Chrome.

```
Tanpa MCP:
  Agent  --WebSocket (JSON)-->  Chrome (DevTools Protocol)

Dengan MCP:
  Agent  --MCP-->  chrome-devtools-mcp server  --CDP-->  Chrome

Dengan library (Puppeteer / Playwright):
  Agent  --API library-->  library  --CDP-->  Chrome
```

**Kenapa tanpa MCP?**

- **Lebih ringan** — tidak ada proses server Node tambahan di tengah.
- **Kontrol penuh** — kamu yang memegang sesi, id perintah, event, dan
  target (tab). Tidak ada yang disembunyikan.
- **Tanpa dependency berat** — Python cukup `websocket-client`; Node 22+
  tidak butuh dependency sama sekali.
- **Bisa di-embed** — client CDP adalah ~100 baris kode yang bisa tinggal
  di dalam agent kamu sendiri.

**Kapan tetap pakai MCP?** Kalau kamu mau langsung pakai tanpa menulis
client sama sekali — `chrome-devtools-mcp` menyediakan 33 tool siap pakai
(navigasi, klik, screenshot, trace performa, dan lain-lain) plus 8 skill
debugging. Perbandingan lengkap ada di
[Bagian 10](#10-mcp-vs-cdp-langsung).

> **Catatan resmi dari Google:** CDP bukan API publik yang didukung penuh
> dan tidak ada jaminan kompatibilitas mundur — sintaks dan semantiknya
> bisa berubah tanpa pemberitahuan mengikuti kebutuhan Chromium. Untuk
> otomasi browser yang didukung resmi, Google merekomendasikan Puppeteer
> atau ChromeDriver. Praktiknya: sematkan (pin) versi Chrome yang kamu
> pakai, dan uji ulang perintahmu setiap kali Chrome naik versi mayor.

## 2. Cara kerja CDP dalam 3 langkah

```
┌─────────┐      1. jalankan Chrome       ┌──────────────────┐
│  Agent  │ ───────────────────────────▶ │ Chrome headless  │
│ (kamu)  │   --remote-debugging-port    │ port 9222        │
└────┬────┘                              └────────┬─────────┘
     │ 2. discovery (HTTP)                        │
     │    GET /json/version, /json/list           │
     │    → dapatkan webSocketDebuggerUrl         │
     │                                            │
     │ 3. perintah (WebSocket JSON)               │
     │    {"id":1,"method":"Page.navigate",...}   │
     │    ← {"id":1,"result":{...}}               │
     │    ← {"method":"Network.requestWillBeSent" │
     │        ,"params":{...}}   (event)          │
     ▼                                            ▼
```

1. **Jalankan Chrome** dengan flag `--remote-debugging-port`. Chrome
   membuka server HTTP kecil di port itu.
2. **Discovery lewat HTTP** — tanya `GET /json/version` (info browser)
   dan `GET /json/list` (daftar tab) untuk mendapatkan alamat WebSocket
   tiap target.
3. **Sambung WebSocket** ke `webSocketDebuggerUrl` target, lalu kirim
   perintah JSON dan terima balasan + event.

Satu WebSocket = satu **target** (satu tab). Browser punya WebSocket
sendiri (`/devtools/browser/...`) untuk perintah level browser
(mis. `Target.createTarget`, `Browser.getVersion`).

## 3. Menjalankan Chrome dengan port debugging

### Linux

```bash
google-chrome --headless=new --remote-debugging-port=9222 \
  --no-sandbox --disable-dev-shm-usage --disable-gpu \
  --user-data-dir=/tmp/cdp-profile about:blank
```

Kalau belum ada Chrome, pasang Google Chrome, Chromium, atau Chrome for
Testing. Di server tanpa Chrome, Chromium bawaan Playwright juga bisa
dipakai (terverifikasi di VM ini):

```bash
~/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome \
  --headless=new --remote-debugging-port=9222 \
  --no-sandbox --disable-dev-shm-usage --disable-gpu \
  --user-data-dir=/tmp/cdp-profile about:blank
```

### macOS

```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --user-data-dir=/tmp/chrome-profile-stable
```

### Windows

```cmd
start chrome --remote-debugging-port=9222 --user-data-dir=%TEMP%\chrome-profile-stable
```

### Penjelasan flag

| Flag | Fungsi |
| --- | --- |
| `--headless=new` | Mode headless baru (tanpa jendela). Mode headless lama (`--headless` saja) sudah ditinggalkan. |
| `--remote-debugging-port=9222` | Buka endpoint CDP di port 9222. Tanpa flag ini tidak ada yang bisa disambung. |
| `--no-sandbox` | Matikan sandbox Chrome. Wajib di server/VM tanpa tampilan dan saat jalan sebagai root. |
| `--disable-dev-shm-usage` | Jangan pakai `/dev/shm` (kecil di container/VM) — pakai disk biasa supaya tab tidak crash. |
| `--disable-gpu` | Matikan GPU. Wajib di mesin tanpa GPU. |
| `--user-data-dir=...` | Profil Chrome terpisah khusus otomasi. **Wajib diisi** — sejak Chrome 136, debugging dengan profil default dibatasi; pakai direktori profil sendiri. Tanpa ini, Chrome kedua bisa gagal start karena profil sedang dikunci Chrome lain. |
| `--remote-debugging-address=127.0.0.1` | (Opsional) ikat endpoint hanya ke localhost. Default sudah localhost — jangan ubah ke `0.0.0.0`. |
| `--proxy-server=http://...` | (Opsional) kalau Chrome harus lewat proxy untuk akses internet. |
| `--no-first-run` | (Opsional) lewati wizard pertama kali jalan. |

### Cek Chrome sudah jalan

```bash
curl http://127.0.0.1:9222/json/version
```

Kalau keluar JSON berisi `Browser` dan `webSocketDebuggerUrl`, Chrome
siap menerima perintah CDP.

## 4. Discovery lewat HTTP

Selama Chrome jalan, endpoint HTTP ini aktif di `http://127.0.0.1:9222`.
Endpoint HTTP hanya untuk **discovery** — perintahnya sendiri selalu
lewat WebSocket.

### `GET /json/version` — info browser

```bash
curl http://127.0.0.1:9222/json/version
```

```json
{
   "Browser": "Chrome/159.0.8154.6",
   "Protocol-Version": "1.3",
   "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) ... HeadlessChrome/159.0.0.0 ...",
   "V8-Version": "15.9.128.1",
   "WebKit-Version": "537.36 (@98a2592026af8d673b9fa83b626ac68bdf4ae78a)",
   "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/..."
}
```

`webSocketDebuggerUrl` di sini adalah soket **level browser** — untuk
perintah `Target.*` dan `Browser.*`.

### `GET /json/list` — daftar target (alias: `GET /json`)

```bash
curl http://127.0.0.1:9222/json/list
```

```json
[
  {
    "description": "",
    "devtoolsFrontendUrl": "https://chrome-devtools-frontend.appspot.com/.../inspector.html?ws=127.0.0.1:9222/devtools/page/...",
    "id": "F29E9ED5BFAD649E0560A4C7C24FBB59",
    "title": "Demo CDP",
    "type": "page",
    "url": "http://127.0.0.1:8899/",
    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/F29E9ED5BFAD649E0560A4C7C24FBB59"
  }
]
```

Pilih target dengan `"type": "page"` dan pakai `webSocketDebuggerUrl`-nya.
Tipe lain yang mungkin muncul: `service_worker` (dari ekstensi internal),
`browser`, `shared_worker`, `worker`. Untuk otomasi halaman, selalu pilih
`type: page`.

### `PUT /json/new?url=...` — buka tab baru

```bash
curl -X PUT "http://127.0.0.1:9222/json/new?https://example.com"
```

Mengembalikan JSON target yang sama seperti `/json/list` (dengan `id` dan
`webSocketDebuggerUrl` baru). Perhatikan: metodenya **PUT**, bukan GET —
di Chrome modern, `GET /json/new` sudah tidak diterima. Alternatifnya
lewat WebSocket: `Target.createTarget`.

### `GET /json/activate/{targetId}` — pindahkan fokus ke tab

```bash
curl http://127.0.0.1:9222/json/activate/F29E9ED5BFAD649E0560A4C7C24FBB59
# → Target activated
```

### `GET /json/close/{targetId}` — tutup tab

```bash
curl http://127.0.0.1:9222/json/close/F29E9ED5BFAD649E0560A4C7C24FBB59
# → Target is closing
```

### `GET /json/protocol` — skema protokol live

```bash
curl http://127.0.0.1:9222/json/protocol
```

Mengembalikan definisi lengkap protokol yang didukung browser yang sedang
jalan (domain, perintah, parameter, event). Ini sumber kebenaran paling
akurat kalau sebuah metode diragukan: **cek di sini, bukan dari ingatan.**
Di Chrome 159, skemanya berisi 909 perintah + event.

## 5. Sesi WebSocket: format pesan

Semua yang lewat WebSocket adalah JSON. Ada tiga bentuk pesan:

### Perintah (client → Chrome)

```json
{"id": 1, "method": "Page.enable", "params": {}}
```

| Field | Arti |
| --- | --- |
| `id` | Nomor urut perintah (angka). Balasan membawa `id` yang sama — ini cara mencocokkan balasan saat beberapa perintah dikirim bersamaan. |
| `method` | `Domain.perintah`, mis. `Runtime.evaluate`, `Page.navigate`. |
| `params` | Argumen perintah. Boleh `{}` atau dihilangkan kalau tidak ada argumen. |

### Balasan sukses (Chrome → client)

```json
{"id": 1, "result": {"frameId": "ABC123", "loaderId": "DEF456"}}
```

### Balasan gagal (Chrome → client)

```json
{"id": 2, "error": {"code": -32601, "message": "'Page.tidakAda' wasn't found"}}
```

Selalu periksa field `error` — perintah yang gagal tidak melempar
exception di sisi WebSocket, ia hanya mengembalikan objek error.

### Event (Chrome → client, tanpa diminta)

```json
{"method": "Runtime.consoleAPICalled", "params": {"type": "log", "args": [...]}}
```

Event **tidak punya `id`**. Event bisa datang kapan saja, termasuk di
antara perintah dan balasannya. Karena itu client harus punya loop baca
yang memisahkan: pesan ber-`id` → balasan perintah, pesan ber-`method` →
event. Jangan pernah menganggap "pesan berikutnya pasti balasan perintah
saya" — itu sumber bug paling umum di client CDP.

### Sesi (sessionId) — satu soket, banyak tab

Secara default, satu WebSocket terhubung ke satu target dan tidak ada
`sessionId` di pesan. Kalau memakai soket level browser +
`Target.attachToTarget`, Chrome menambahkan `sessionId` ke tiap pesan
supaya satu soket bisa membawa percakapan banyak tab sekaligus. Untuk
kebanyakan agent, pola satu WebSocket per tab (tanpa `sessionId`) sudah
cukup dan jauh lebih sederhana.

## 6. Domain-domain penting

Domain adalah kelompok perintah + event untuk satu bidang. Domain yang
umumnya harus diaktifkan dulu (`<Domain>.enable`) sebelum dipakai:
`Page`, `Runtime`, `Network`, `Log`, `DOM`. Semua contoh di bawah
terverifikasi ada di skema Chrome 159 (`/json/protocol`).

### Page — navigasi, lifecycle, screenshot

| Perintah / event | Fungsi | Contoh |
| --- | --- | --- |
| `Page.enable` | Aktifkan domain Page | `{"id":1,"method":"Page.enable"}` |
| `Page.navigate` | Buka URL | `{"id":2,"method":"Page.navigate","params":{"url":"https://example.com"}}` → `{"frameId":"...","loaderId":"..."}` |
| `Page.reload` | Muat ulang halaman | `{"method":"Page.reload"}` |
| `Page.captureScreenshot` | Screenshot tab (base64 PNG/JPEG) | `{"method":"Page.captureScreenshot","params":{"format":"png"}}` → `{"data":"iVBORw0K..."}` |
| `Page.printToPDF` | Simpan halaman sebagai PDF (base64) | `{"method":"Page.printToPDF"}` → `{"data":"JVBERi0x..."}` |
| `Page.addScriptToEvaluateOnNewDocument` | Jalankan JS otomatis di setiap dokumen baru (mis. pasang hook sebelum script halaman jalan) | `{"method":"Page.addScriptToEvaluateOnNewDocument","params":{"source":"window.__agent=true;"}}` |
| `Page.loadEventFired` (event) | Halaman selesai dimuat | `{"method":"Page.loadEventFired","params":{"timestamp":1234.5}}` |

### Runtime — jalankan JavaScript, tangkap console

| Perintah / event | Fungsi | Contoh |
| --- | --- | --- |
| `Runtime.enable` | Aktifkan domain Runtime | `{"id":1,"method":"Runtime.enable"}` |
| `Runtime.evaluate` | Jalankan JS, ambil hasilnya | `{"method":"Runtime.evaluate","params":{"expression":"document.title","returnByValue":true}}` → `{"result":{"type":"string","value":"Demo CDP"}}` |
| `Runtime.callFunctionOn` | Panggil fungsi pada objek yang sudah ada (dengan `objectId`) | `{"method":"Runtime.callFunctionOn","params":{"functionDeclaration":"function(){return this.textContent}","objectId":"..."}}` |
| `Runtime.consoleAPICalled` (event) | `console.log/warn/error` dari halaman | `{"method":"Runtime.consoleAPICalled","params":{"type":"log","args":[{"type":"string","value":"halo cdp"}]}}` |
| `Runtime.exceptionThrown` (event) | Exception yang tidak tertangkap di halaman | `{"method":"Runtime.exceptionThrown","params":{"exceptionDetails":{"text":"Uncaught","exception":{"description":"..."}}}}` |

**Catatan penting — `returnByValue`:** tanpa `"returnByValue": true`,
`Runtime.evaluate` hanya mengembalikan *referensi* objek
(`{"type":"object","objectId":"..."}`), bukan nilainya. Untuk string,
angka, dan boolean, selalu pakai `returnByValue: true`. Untuk objek besar,
ambil field yang dibutuhkan lewat JS-nya (mis. `JSON.stringify(...)`),
bukan objek mentahnya.

**Catatan penting — pesan console yang dikirim ulang:** Chrome menyimpan
pesan console dan **mengirimkannya lagi ke client yang baru terhubung**
saat `Runtime.enable` dipanggil. Ini perilaku asli Chrome (DevTools juga
menampilkan console lama saat dibuka). Akibatnya: kalau agent kamu
menyambung ke tab yang sudah dipakai, event console dari muatan halaman
sebelumnya ikut terkirim. Solusinya: catat jumlah event console tepat
setelah `enable`, dan hanya hitung event yang datang setelah navigasi —
atau pakai tab baru (`Target.createTarget`). Perilaku ini terverifikasi
langsung: client baru yang menyambung ke tab bekas menerima 3 event
console lama (timestamp + `executionContextId` sama dengan muatan
sebelumnya), lalu 3 event baru setelah navigasi.

### Network — pantau request & response

| Perintah / event | Fungsi | Contoh |
| --- | --- | --- |
| `Network.enable` | Aktifkan domain Network | `{"id":1,"method":"Network.enable"}` |
| `Network.requestWillBeSent` (event) | Request akan dikirim | `{"params":{"requestId":"...","request":{"url":"https://...","method":"GET"}}}` |
| `Network.responseReceived` (event) | Response diterima (header + status) | `{"params":{"requestId":"...","response":{"url":"...","status":200,"mimeType":"application/json"}}}` |
| `Network.loadingFinished` (event) | Body response selesai diunduh | `{"params":{"requestId":"...","encodedDataLength":1234}}` |
| `Network.getResponseBody` | Ambil isi body response (base64 kalau biner) | `{"method":"Network.getResponseBody","params":{"requestId":"..."}}` → `{"body":"{...}","base64Encoded":false}` |
| `Network.getCookies` | Baca semua cookie browser | `{"method":"Network.getCookies"}` → `{"cookies":[...]}` |

Pola umum: simpan `requestId` dari `responseReceived`, tunggu
`loadingFinished` untuk request yang sama, baru panggil
`Network.getResponseBody`. Memanggil `getResponseBody` sebelum body
selesai bisa gagal.

### Log — log browser

| Perintah / event | Fungsi |
| --- | --- |
| `Log.enable` | Aktifkan domain Log |
| `Log.entryAdded` (event) | Entri log: JS error, error jaringan, dsb. `params.entry` berisi `level` (`error`/`warning`/`info`), `text`, `source`, `url`, `lineNumber`. |

### DOM — inspeksi dokumen

| Perintah | Fungsi | Contoh |
| --- | --- | --- |
| `DOM.enable` | Aktifkan domain DOM | `{"id":1,"method":"DOM.enable"}` |
| `DOM.getDocument` | Ambil node root dokumen | → `{"root":{"nodeId":1,"nodeName":"#document"}}` |
| `DOM.querySelector` | Cari elemen dengan CSS selector | `{"method":"DOM.querySelector","params":{"nodeId":1,"selector":"#judul"}}` → `{"nodeId":5}` |
| `DOM.getOuterHTML` | Ambil HTML luar sebuah node | `{"method":"DOM.getOuterHTML","params":{"nodeId":5}}` → `{"outerHTML":"<h1 id=\"judul\">Halo dari CDP</h1>"}` |
| `DOM.resolveNode` | Dapatkan remote object dari node (untuk dipakai `Runtime.callFunctionOn`) | `{"method":"DOM.resolveNode","params":{"nodeId":5}}` |

Untuk sekadar membaca teks/konten, `Runtime.evaluate` biasanya lebih
singkat (`document.querySelector('#x').textContent`). Pakai domain DOM
kalau kamu butuh struktur node (naik-turun tree, atribut, dsb.).

### Emulation — viewport, user agent, perangkat

| Perintah | Fungsi | Contoh |
| --- | --- | --- |
| `Emulation.setDeviceMetricsOverride` | Ubah ukuran viewport (dan DPR/mode HP) | `{"method":"Emulation.setDeviceMetricsOverride","params":{"width":390,"height":844,"deviceScaleFactor":2,"mobile":true}}` |
| `Emulation.clearDeviceMetricsOverride` | Kembalikan ukuran asli | `{"method":"Emulation.clearDeviceMetricsOverride"}` |
| `Emulation.setUserAgentOverride` | Ganti user agent | `{"method":"Emulation.setUserAgentOverride","params":{"userAgent":"Mozilla/5.0 ..."}}` |

### Input — klik, ketik, sentuh

| Perintah | Fungsi | Contoh |
| --- | --- | --- |
| `Input.dispatchMouseEvent` | Klik/gerak mouse | `{"method":"Input.dispatchMouseEvent","params":{"type":"mousePressed","x":100,"y":200,"button":"left","clickCount":1}}` — selalu kirim berpasangan `mousePressed` lalu `mouseReleased` |
| `Input.dispatchKeyEvent` | Tekan tombol keyboard | `{"method":"Input.dispatchKeyEvent","params":{"type":"keyDown","key":"Enter","code":"Enter","text":"\r"}}` |
| `Input.insertText` | Ketik teks (tanpa event tombol) | `{"method":"Input.insertText","params":{"text":"halo"}}` |

Untuk klik sebuah elemen, ambil dulu koordinat tengahnya lewat
`Runtime.evaluate` (`getBoundingClientRect()`), baru dispatch mouse
event di koordinat itu. Contoh lengkapnya ada di `cdp_agent.py` langkah 9.

### Target — kelola tab & konteks

| Perintah | Fungsi | Contoh |
| --- | --- | --- |
| `Target.createTarget` | Buka tab baru | `{"method":"Target.createTarget","params":{"url":"about:blank"}}` → `{"targetId":"..."}` |
| `Target.closeTarget` | Tutup tab | `{"method":"Target.closeTarget","params":{"targetId":"..."}}` |
| `Target.getTargets` | Daftar semua target | `{"method":"Target.getTargets"}` → `{"targetInfos":[...]}` |
| `Target.attachToTarget` | Sambungkan sesi ke target lain (soket level browser; balasan membawa `sessionId`) | `{"method":"Target.attachToTarget","params":{"targetId":"...","flatten":true}}` |

### Browser — info & kontrol browser

| Perintah | Fungsi | Contoh |
| --- | --- | --- |
| `Browser.getVersion` | Versi browser + protokol + user agent | `{"method":"Browser.getVersion"}` → `{"product":"Chrome/159.0.8154.6","protocolVersion":"1.3","userAgent":"..."}` |
| `Browser.close` | Tutup seluruh browser | `{"method":"Browser.close"}` |

## 7. Contoh lengkap Python

File: [`cdp_agent.py`](cdp_agent.py) — 11 langkah, tanpa library CDP.

```bash
pip install websocket-client
python3 cdp_agent.py
```

Script ini menyajikan halaman demo lokal sendiri (server HTTP kecil di
`127.0.0.1:8899`, tanpa file dan tanpa internet), lalu:

1. Discovery HTTP (`/json/version`, `/json/list`)
2. Mengaktifkan domain Page, Runtime, Network, Log, DOM
3. `Page.navigate` + menunggu `Page.loadEventFired`
4. `Runtime.evaluate` (judul, teks, `1+1`)
5. Menangkap `Runtime.consoleAPICalled` + `Log.entryAdded`
6. Mencatat `Network.requestWillBeSent`/`responseReceived` +
   `Network.getResponseBody`
7. `DOM.getDocument` / `querySelector` / `getOuterHTML`
8. `Emulation.setDeviceMetricsOverride` (viewport HP 390×844) + screenshot
9. `Input.dispatchMouseEvent` (klik tombol sungguhan, lalu baca hasilnya)
10. `Page.captureScreenshot` → `screenshot.png`
11. `Target.createTarget` + `Target.closeTarget`

Opsi:

```bash
python3 cdp_agent.py https://example.com   # buka URL lain, bukan demo lokal
python3 cdp_agent.py --port 9223             # port debugging lain
python3 cdp_agent.py --chrome /usr/bin/google-chrome   # jalankan Chrome sendiri
```

Keluaran yang diharapkan (dites 8 Des 2026, Chrome 159):

```
[1] Chrome/159.0.8154.6 | Protocol 1.3
[1] Target page: about:blank
[2] Domain diaktifkan: Page, Runtime, Network, Log, DOM
[3] Navigasi ke http://127.0.0.1:8899/?v=...
[3] Page.loadEventFired diterima
[4] document.title = 'Demo CDP'
[4] #teks = 'Halaman demo untuk Chrome DevTools Protocol.'
[4] 1+1 = 2
[5] console.log: ['halo cdp']
[5] console.warning: ['ini peringatan dari halaman']
[5] console.log: ['data api:', 'halo dari api lokal']
[6] 3 request, 3 response tercatat
[6]   200 text/html http://127.0.0.1:8899/
[6]   200 application/json http://127.0.0.1:8899/api.json
[6]   200 text/html http://127.0.0.1:8899/favicon.ico
[6] isi /api.json: {"pesan": "halo dari api lokal", "angka": 42}
[7] DOM.querySelector('#judul') -> <h1 id="judul">Halo dari CDP</h1>
[8] screenshot-mobile.png tersimpan (viewport 390x844)
[9] setelah klik: #hasil = 'Tombol sudah diklik!'
[10] screenshot.png tersimpan
[11] tab baru dibuat: DB92DFE8...
[11] tab baru ditutup lagi

Demo selesai — semua langkah CDP jalan.
```

## 8. Contoh lengkap Node.js

File: [`cdp_agent.mjs`](cdp_agent.mjs) — demo yang sama persis, tanpa
dependency (Node 22+ sudah punya `WebSocket` dan `fetch` bawaan).

```bash
node cdp_agent.mjs
node cdp_agent.mjs https://example.com   # buka URL lain
CDP_PORT=9223 node cdp_agent.mjs           # port debugging lain
```

Keluaran yang diharapkan sama dengan versi Python (langkah [1]–[11]).

> **Jebakan Node yang sudah diperbaiki di contoh ini:**
> `server.close()` saja tidak cukup untuk mematikan server demo —
> Chrome menahan koneksi keep-alive, dan `close()` menunggu koneksi itu
> selesai sehingga proses tidak pernah keluar. Contoh ini memanggil
> `server.closeAllConnections()` dulu sebelum `server.close()`.

## 9. Pola integrasi ke agent

Jangan panggil WebSocket mentah dari tiap tool agent. Bungkus sekali jadi
client kecil, lalu tool agent memanggil method client itu.

### Client minimal (intisari dari contoh)

```python
class CDPClient:
    """Satu koneksi WebSocket ke satu tab. Reader thread memisahkan
    balasan (ber-id) dari event (ber-method)."""

    def call(self, method, params=None, timeout=15):
        # kirim {"id": n, "method": ..., "params": ...}
        # tunggu balasan dengan id yang sama, lempar kalau ada "error"
        ...

    def evaluate(self, expression):
        # Runtime.evaluate + returnByValue=True -> nilai langsung
        ...

    def wait_for_event(self, method, timeout=15):
        # tunggu satu event bernama `method`
        ...
```

Lalu tool agent-nya tinggal:

```python
client = CDPClient(ws_url)
client.call("Page.enable"); client.call("Runtime.enable")
client.call("Network.enable"); client.call("Log.enable")

def tool_navigate(url): ...       # Page.navigate + tunggu loadEventFired
def tool_evaluate(js): ...        # Runtime.evaluate -> value
def tool_console(): ...           # kumpulkan Runtime.consoleAPICalled
def tool_network(): ...           # kumpulkan request/response + getResponseBody
def tool_screenshot(path): ...    # Page.captureScreenshot -> file PNG
def tool_click(selector): ...     # rect via evaluate + dispatchMouseEvent
def tool_new_tab(url): ...        # Target.createTarget
```

Satu client = satu tab. Kalau agent perlu beberapa halaman sekaligus,
buka tab baru dengan `Target.createTarget` dan buat satu client per tab.

### Aturan praktis untuk client agent

- **Selalu pakai timeout** di tiap `call` dan `wait_for_event` — jangan
  pernah menunggu balasan tanpa batas. Kalau timeout, tutup dan sambung
  ulang.
- **Jangan anggap pesan berikutnya adalah balasanmu.** Baca terus di
  thread/task terpisah, cocokkan dengan `id`, sisanya simpan sebagai event.
- **Aktifkan hanya domain yang dipakai.** Tiap domain yang aktif menambah
  event yang harus dibaca dan disimpan.
- **Catat baseline event console** setelah `Runtime.enable` (lihat
  [catatan di atas](#runtime--jalankan-javascript-tangkap-console)) —
  atau pakai tab baru untuk tiap tugas.
- **Tunggu `Page.loadEventFired`** setelah `Page.navigate` sebelum
  mengevaluasi DOM — kecuali halaman yang memang butuh interaksi lebih awal.
- **Tutup yang dibuka:** `ws.close()` di akhir, dan matikan Chrome yang
  kamu jalankan sendiri (`proc.terminate()`).
- **Satu tab, satu tugas.** Tab yang dipakai ulang membawa riwayat
  console + state halaman sebelumnya; tugas baru sebaiknya di tab baru.

## 10. MCP vs CDP langsung

|  | CDP langsung (repo ini) | MCP (`chrome-devtools-mcp`) | Library (Puppeteer / Playwright) |
| --- | --- | --- | --- |
| Yang ditulis | Client WebSocket sendiri (~100 baris) | Tidak menulis client — panggil tool yang sudah jadi | Panggil API library (`page.goto`, `page.click`) |
| Proses tambahan | Hanya Chrome | Server MCP (Node) + Chrome | Hanya Chrome (library mengatur koneksinya) |
| Kontrol sesi | Penuh (id, event, target, buffer) | Lewat tool server | Lewat API library |
| Tool siap pakai | Tidak ada — kamu yang membungkus perintah jadi tool | 33 tool (navigasi, klik, screenshot, trace performa, dsb.) + 8 skill debugging | API lengkap (locator, assertion, fixture, dsb.) |
| Cocok untuk | Agent custom, embedding, otomasi khusus, belajar cara kerja browser | Cepat pakai di coding agent (Claude Code, Cursor, Codex, Copilot) tanpa koding client | Testing end-to-end, workflow kompleks, ketahanan selector |
| Kelemahan | Kamu yang menangani framing, id, event, dan reconnect | Ada server perantara; statistik pemakaian dikumpulkan Google secara default | Abstraksi menyembunyikan protokol; tidak semua perintah CDP terekspos |

Ketiganya mengendalikan Chrome yang sama lewat protokol yang sama —
bedanya hanya ada tidaknya lapisan di tengah.

### Tentang `chrome-devtools-mcp` (untuk perbandingan)

- Repo: https://github.com/ChromeDevTools/chrome-devtools-mcp
  (Apache-2.0, 61.736 stars per 8 Des 2026).
- Tersedia sebagai server MCP dan sebagai CLI (`chrome-devtools`).
- Mendukung Google Chrome dan Chrome for Testing resmi; Chromium lain
  mungkin jalan tapi tidak dijamin.
- 8 skill bawaan: `chrome-devtools`, `chrome-devtools-cli`,
  `a11y-debugging`, `cookie-debugging`, `debug-optimize-lcp`,
  `inspect-in-devtools`, `memory-leak-debugging`, `troubleshooting`.
- Sejak Chrome 144, ada opsi `--autoConnect` untuk menyambung ke Chrome
  yang sedang jalan (aktifkan dulu Remote Debugging di
  `chrome://inspect/#remote-debugging`).
- **Statistik pemakaian aktif secara default** (tingkat sukses tool,
  latensi, info environment). Matikan dengan flag
  `--no-usage-statistics` atau variabel `CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS`.

## 11. Troubleshooting

### Chrome tidak mau start / langsung mati

- Pastikan flag `--no-sandbox --disable-dev-shm-usage --disable-gpu`
  dipakai, terutama di server/VM/container atau saat jalan sebagai root.
- `--user-data-dir` harus menunjuk direktori yang belum dipakai Chrome
  lain. Kalau ragu, hapus atau ganti direktorinya.
- Cek log Chrome (stderr) — sering ada baris `ERROR` yang menjelaskan
  penyebabnya.

### `curl: (7) Failed to connect` ke port 9222

- Chrome belum jalan, atau port-nya beda. Cek proses Chrome
  (`ps aux | grep chrome`) dan coba lagi setelah beberapa detik —
  endpoint baru muncul setelah Chrome selesai start.
- Port sudah dipakai proses lain? Ganti port
  (`--remote-debugging-port=9223`) dan sesuaikan semua URL.

### `/json/list` kosong / tidak ada target page

- Chrome belum sempat membuka tab. Tunggu sebentar lalu ulangi.
- Buka tab baru: `curl -X PUT "http://127.0.0.1:9222/json/new?about:blank"`.
- Periksa `type` tiap target — target `service_worker` bukan halaman.

### `{"error": {"code": -32601, "message": "'X.y' wasn't found"}}`

- Metode tidak ada di versi Chrome kamu. Cek di
  `http://127.0.0.1:9222/json/protocol` (cari nama domain + metodenya),
  lalu pakai metode yang tersedia atau upgrade Chrome.
- Periksa ejaan: nama domain dan metode case-sensitive
  (`Page.navigate`, bukan `page.navigate`).

### `{"error": {"code": -32602, "message": "Invalid parameters"}}`

- Parameter salah nama atau salah tipe. Cek skema di `/json/protocol`:
  tiap parameter punya nama dan tipe yang wajib dipenuhi.

### Balasan tidak kunjung datang / client menggantung

- Pastikan kamu mencocokkan balasan dengan `id`, dan event (pesan
  ber-`method` tanpa `id`) dilewati, bukan dianggap balasan.
- Selalu pakai timeout di `call`. Kalau timeout, jangan kirim ulang
  perintah yang sama secara buta — sambung ulang dan cek state tab dulu.

### WebSocket langsung putus

- Pastikan URL WebSocket diambil dari `/json/list` yang sama (bukan
  ditebak), dan Chrome belum dimatikan.
- Target ditutup dari tempat lain (tab ditutup manual / `Target.closeTarget`)
  akan menutup soketnya. Ambil daftar target baru dan sambung ulang.

### `Runtime.evaluate` mengembalikan `undefined` / `objectId`

- Tambahkan `"returnByValue": true` supaya nilainya ikut terkirim, bukan
  hanya referensi objek.
- Kalau hasilnya `undefined`, ekspresinya tidak mengembalikan nilai —
  cek dengan `typeof` atau bungkus dalam IIFE yang me-return nilai.

### Console.log muncul dua kali

- Itu buffer replay Chrome (lihat
  [catatan Runtime](#runtime--jalankan-javascript-tangkap-console)):
  client baru menerima pesan console dari muatan sebelumnya saat
  `Runtime.enable`. Catat baseline setelah `enable`, atau pakai tab baru
  untuk tiap tugas.

### Screenshot kosong / hitam

- Pastikan `Page.enable` dipanggil dulu dan halaman sudah dimuat
  (`Page.loadEventFired`) sebelum `Page.captureScreenshot`.
- Di headless, halaman `about:blank` memang menghasilkan gambar kosong —
  itu benar, bukan error. Navigasi dulu ke halaman berisi konten.

### Halaman tidak bisa dibuka (navigasi gagal / timeout)

- Navigasi ke `https://` butuh internet dari sisi Chrome. Kalau Chrome
  jalan di balik proxy, jalankan dengan `--proxy-server=http://...`.
- Untuk tes tanpa internet, pakai halaman lokal (`http://127.0.0.1:...`)
  atau `data:text/html,...` seperti contoh di repo ini.
- `Page.navigate` mengembalikan `frameId` walau navigasi gagal di
  jaringan — cek `Network.responseReceived` / `Log.entryAdded` untuk
  tahu error-nya (DNS, sertifikat, dsb.).

### Metode dari tip-of-tree tidak ada di Chrome saya

- Dokumentasi online mengikuti tip-of-tree (versi terbaru Chromium)
  yang bisa berubah sewaktu-waktu. Skema live di `/json/protocol`
  adalah kebenaran untuk browser yang sedang jalan — cocokkan di sana.

## 12. Keamanan

CDP adalah **kontrol penuh atas browser**. Siapa pun yang bisa mencapai
port debugging bisa membaca dan mengubah apa pun di browser itu: cookie,
password tersimpan, halaman yang sedang login, dan lain-lain.

- **Jangan pernah membuka port debugging ke jaringan.** Ikat ke
  `127.0.0.1` saja (default). Jangan pakai `--remote-debugging-address=0.0.0.0`.
- **Pakai profil terpisah** (`--user-data-dir`) khusus otomasi — jangan
  debugging memakai profil harian yang berisi akun login kamu.
- **Matikan Chrome setelah selesai.** Port yang tertinggal terbuka adalah
  pintu masuk.
- **Jangan jalankan perintah CDP dari sumber yang tidak dipercaya.**
  `Runtime.evaluate` menjalankan JavaScript apa pun di halaman — sama
  berbahayanya dengan XSS kalau inputnya dari pihak luar.
- **Jangan kirim kredensial lewat contoh.** Contoh di repo ini tidak
  memakai login apa pun; kalau agent kamu butuh login, kelola kredensial
  lewat mekanisme aman (vault/secret store), bukan ditempel di kode.

## Referensi

Sumber yang dipakai untuk menulis tutorial ini (dibaca langsung, bukan
dari ingatan):

1. **Spesifikasi resmi CDP (DevTools Protocol Viewer)** —
   https://chromedevtools.github.io/devtools-protocol/
   Definisi domain, perintah, dan event; tip-of-tree, stable 1.3, dan
   v8-inspector.
2. **Chrome DevTools Protocol (CDP) for Scraping with Python** —
   https://dataimpulse.com/blog/chrome-devtools-protocol/
   Contoh Python mentah teruji (Chrome for Testing 147, `websockets`
   15.0.1): launch Chrome, discovery, `Network.getResponseBody`,
   autentikasi proxy lewat `Fetch`.
3. **What Is Chrome DevTools Protocol (CDP)? Architecture, Connection
   and Versions** —
   https://blog.rottenwifi.com/what-is-chrome-devtools-protocol-cdp-and-how-does-it-work/
   Arsitektur, alur koneksi, versi protokol, contoh Python + Node,
   dan troubleshooting umum.
4. **From Spawn to JSON: Launching Chrome and Attaching CDP in Pure
   Python** —
   https://dev.to/saiful7778/from-spawn-to-json-launching-chrome-and-attaching-cdp-in-pure-python-1cma
   Pola service-layer: pemisahan Browser / Connection / Page, multiplex
   perintah + event, dan WebSocket stdlib tanpa dependency.
5. **Chromium Remote Debugging (SecByte)** —
   https://learn.secbyte.org/tools/chromium-remote-debugging
   Endpoint discovery, domain-domain, dan contoh minimal Python.
6. **chrome-devtools-mcp (repo resmi Google)** —
   https://github.com/ChromeDevTools/chrome-devtools-mcp
   Server MCP + CLI + 8 skill; dipakai sebagai pembanding di Bagian 10.
7. **Chrome DevTools MCP — Configuration (Chrome for Developers)** —
   https://developer.chrome.com/docs/devtools/agents/get-started/configuration
   Flag `--browserUrl`, `--autoConnect`, `--headless`; perintah launch
   Chrome di macOS dan Windows.
8. **Let your Coding Agent debug your browser session with Chrome
   DevTools MCP** —
   https://developer.chrome.com/blog/chrome-devtools-mcp-debug-your-browser-session
   Fitur auto-connect ke sesi Chrome aktif (Chrome 144+).

Selain itu, semua metode yang didokumentasikan di README ini diverifikasi
keberadaannya di skema live Chrome 159 (`/json/protocol`, 909 perintah +
event) dan perilaku kuncinya (navigasi, evaluate, console, network,
screenshot, klik, tab baru) dijalankan langsung pada 8 Des 2026 —
lihat keluaran contoh di [Bagian 7](#7-contoh-lengkap-python).

---

Lisensi: MIT — lihat [LICENSE](LICENSE). Dibuat oleh Skyzee2704.
