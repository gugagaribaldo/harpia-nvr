# Harpia NVR

![Harpia NVR](assets/brand/harpia-nvr-icon.svg)

**Gravador de vídeo em rede (NVR) autohospedado para câmeras RTSP: gratuito,
de código aberto e feito no Brasil.**
**A self-hosted network video recorder for RTSP cameras: free, open source,
and made in Brazil.**

[![Build](https://github.com/gugagaribaldo/harpia-nvr/actions/workflows/docker-image.yml/badge.svg)](https://github.com/gugagaribaldo/harpia-nvr/actions/workflows/docker-image.yml)
Versão atual / Current version: **2.0.0** ·
[Notas da versão / Release notes](docs/RELEASE-2.0.0.md) ·
Licença / License: [AGPL-3.0-or-later](LICENSE)

---

## Português (pt-BR)

O Harpia NVR grava suas câmeras RTSP em disco, mostra tudo ao vivo num mural
profissional e permite revisar as gravações numa linha do tempo, como num DVR.
Roda em um único container Docker, num NAS TrueNAS ou direto com Python, sem
nuvem e sem assinatura.

### Destaques

- **Ao vivo:** mural 1x1, 2x2, 3x3, 4x4, 1+5 e 1+7 com baixa latência
  (WebRTC/MSE via go2rtc), paginação, rotação automática e PTZ sobre o vídeo.
- **Modo app e kiosk:** instale como aplicativo (PWA) e use o modo kiosk para
  deixar um monitor dedicado só com as câmeras.
- **Reprodução estilo DVR:** linha do tempo contínua, até 4 câmeras
  sincronizadas, calendário de gravações, zoom de 24 h a 2 min, velocidades de
  0,5× a 16×, saltos entre eventos e exportação de trechos em MP4.
- **Eventos:** feed com filtros e link direto para o momento da gravação,
  atualizado em tempo real.
- **Auditoria:** quem entrou, o que alterou e qual câmera moveu no PTZ,
  assistiu ou baixou, com exportação CSV e retenção configurável.
- **Segurança:** perfis (administrador, operador e visualizador), permissões por
  câmera, autenticação em dois fatores (TOTP), bloqueio após tentativas falhas e
  credenciais das câmeras cifradas (AES-256-GCM).
- **Alertas:** webhook, ntfy e Telegram para câmera com problema, disco cheio,
  detecções e bloqueio de conta.
- **Câmeras:** descoberta ONVIF, PTZ com presets, controles locais Tapo
  (holofote, sirene, privacidade) e integração com o Home Assistant.

### Início rápido

```bash
git clone https://github.com/gugagaribaldo/harpia-nvr.git
cd harpia-nvr
export NVR_SECRET_KEY="$(openssl rand -base64 32)"   # guarde este valor
docker compose up --build -d
```

Abra `http://localhost:8787`, crie o administrador (senha com 12 caracteres ou
mais) e adicione a primeira câmera em **Cameras → New**. No TrueNAS, instale
pelo catálogo da comunidade; veja o [guia do TrueNAS](docs/truenas-setup.md).

**Vindo da 1.x?** Leia as [notas da 2.0.0](docs/RELEASE-2.0.0.md): todos
precisam entrar de novo, as credenciais são cifradas no primeiro start e os
identificadores antigos do PlainNVR deixaram de ser aceitos.

### Origem

O Harpia NVR começou como fork do
[PlainNVR](https://github.com/endless1233214/plainnvr), de endless1233214, que
deu a base do servidor, da gravação e da compatibilidade com câmeras. Hoje o
desenvolvimento é independente; não há afiliação nem endosso entre os
projetos. Avisos de copyright e de terceiros estão em [LICENSE](LICENSE),
[SOURCE_NOTICE.txt](SOURCE_NOTICE.txt) e
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## English

Harpia NVR records RTSP cameras to disk, shows them live on a professional
camera wall, and lets you review footage on a DVR-style timeline. It runs as a
single Docker container, on TrueNAS, or directly with Python, with no cloud
and no subscription.

### Highlights

- **Live:** 1x1, 2x2, 3x3, 4x4, 1+5, and 1+7 walls with low-latency WebRTC/MSE
  through go2rtc, paging, rotation, and on-video PTZ.
- **App and kiosk modes:** install it as a PWA and use kiosk mode for a
  dedicated camera display.
- **DVR-style playback:** continuous timeline, up to four synchronized cameras,
  recording calendar, 24 h to 2 min zoom, 0.5×–16× speed, event jumps, and MP4
  clip export.
- **Events:** filterable feed that links to the exact moment in the recording,
  updated in real time.
- **Audit trail:** who signed in, what changed, and which camera was moved,
  watched, or downloaded, with CSV export and configurable retention.
- **Security:** administrator, operator, and viewer roles, per-camera access,
  TOTP two-factor sign-in, account lockout, and camera credentials encrypted
  with AES-256-GCM.
- **Alerts:** webhook, ntfy, and Telegram notifications for camera problems,
  low storage, detections, and account lockouts.
- **Cameras:** ONVIF discovery, PTZ with presets, local Tapo controls
  (spotlight, siren, privacy), and a Home Assistant bridge.

### Quick start

```bash
git clone https://github.com/gugagaribaldo/harpia-nvr.git
cd harpia-nvr
export NVR_SECRET_KEY="$(openssl rand -base64 32)"   # keep this value safe
docker compose up --build -d
```

Open `http://localhost:8787`, create the administrator (password of at least
12 characters), and add the first camera under **Cameras → New**. On TrueNAS,
install it from the Community catalog; see the
[TrueNAS guide](docs/truenas-setup.md).

**Upgrading from 1.x?** Read the [2.0.0 release notes](docs/RELEASE-2.0.0.md):
everyone signs in again, credentials are encrypted on first start, and the old
PlainNVR identifiers are no longer accepted.

---

## Reference

The rest of this page is the technical reference, in English.

### Installation

#### Docker Compose

The bundled [`compose.yaml`](compose.yaml) builds the image and stores data in
`./data` (database, audit log, key) and `./recordings` (video). Prebuilt images
are published as `ghcr.io/gugagaribaldo/harpia-nvr:<version>`; replace
`build: .` with `image: ghcr.io/gugagaribaldo/harpia-nvr:2.0.0` to use one.

| Port | Purpose |
| --- | --- |
| `8787/tcp` | Web interface and API |
| `8555/tcp` and `8555/udp` | go2rtc WebRTC media |

The go2rtc API (`1984`) and RTSP relay (`8554`) stay on localhost inside the
container. The image runs as UID/GID 568; mounted folders must be writable by
that user.

Harpia NVR serves plain HTTP. Open it with the full `http://` address; if the
browser upgrades it to HTTPS (`ERR_SSL_PROTOCOL_ERROR`), allow HTTP for that
address. For remote access, use a VPN or an HTTPS reverse proxy (see
[Security](#security)).

#### Python

Direct execution needs Python 3, FFmpeg/FFprobe and `go2rtc` in `PATH`, and the
`cryptography` package:

```bash
python3 -m pip install cryptography==51.0.1
NVR_DATA_DIR="$PWD/data" \
NVR_RECORDINGS_DIR="$PWD/recordings" \
NVR_STATIC_DIR="$PWD/static" \
python3 app/server.py
```

Local Tapo controls also need the `harpia-nvr-tapoctl` helper built from
[`build/tapoctl`](build/tapoctl) (set `TAPOCTL_BIN` if it is not in
`/usr/local/bin`). To create the administrator without the setup page, set
`NVR_AUTH_USERNAME` and `NVR_AUTH_PASSWORD` on first start.

### Adding cameras

1. Open **Cameras → New**, enter a name and the camera's main RTSP URL, and
   select **Test Stream**.
2. Choose the segment length, retention, RTSP transport, and rotation.
3. Choose **Always** for continuous recording or set a weekly schedule.
4. Save. The recorder starts immediately when **Enabled** is selected.

```text
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/Streaming/Channels/101
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/h264Preview_01_main
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/cam/realmonitor?channel=1&subtype=0
```

H.264 gives the widest browser, iPhone, and Home Assistant compatibility; H.265
records fine but does not play in every browser. Video is copied, not
re-encoded. Audio must be on the main stream.

### Users and permissions

| Role | Can do |
| --- | --- |
| Administrator | Everything: cameras, users, settings, audit log |
| User / operator | Live view, playback and export, PTZ, Tapo and recorder controls. No camera, user, or server configuration, and no camera URLs or passwords. |
| Viewer | Live view only |

Operators and viewers can be limited to selected cameras (**Settings → Users →
Cameras**). From the same list an administrator can reset a password, sign a
user out everywhere, or reset their two-factor sign-in. Everyone can change
their own password and turn on two-factor sign-in under **My Account**.

The server enforces all of this; the interface only hides what a role cannot
use.

### Live view, wall, and kiosk

Live View shows a camera wall in 1x1, 2x2, 3x3, 4x4, 1+5, or 1+7. The browser
remembers the layout and camera order, and pages or rotates when there are more
cameras than cells. Click a camera to focus it and click it again to return to
the wall. **Fullscreen** fills the screen; **Esc** leaves focus first, then
fullscreen.

Install Harpia NVR from the browser as an app (PWA) to give it its own window.
**Kiosk** hides the navigation inside that window. The `/wall` route opens
straight into kiosk mode for dedicated displays; browsers still require one
click before entering fullscreen. For a display without browser chrome, start
Chrome or Edge in app/kiosk mode on that URL with a dedicated profile.

Stalled restreams, recorders, and wall players are restarted automatically
instead of freezing on the last frame. WebRTC needs port `8555` reachable over
TCP and UDP; set `NVR_GO2RTC_WEBRTC_CANDIDATES` to an address clients can reach
(for example `192.0.2.1:8555`) when the container's own address is not.

### Recordings

**Recordings** is a synchronized multi-camera player:

- pick up to four cameras and a day on the calendar (days with footage are
  shaded by how much was recorded);
- drag the timeline to move through time, scroll or use the 24h/6h/1h/15m/2m
  buttons to zoom, and click to jump;
- event and detection markers appear on each camera's lane;
- step ±1 s / 10 s / 1 min, change speed, or jump to the previous/next event
  or recording; gaps without footage are skipped;
- mark in/out (or Shift-drag on the timeline) and **Export clip** to get an MP4
  of up to two hours per camera, without re-encoding;
- save a snapshot or download the current segment from each tile.

Keyboard: `Space` play/pause, `←`/`→` 10 s (`Shift` 1 min), `,`/`.` 1 s,
`[`/`]` mark in/out, `+`/`-` zoom.

Recordings are timestamped MP4 segments in one folder per camera. Deleting a
camera keeps its recordings. When free space drops below 20 GiB, the oldest
clips can be removed automatically until 30 GiB is free; recording always stops
at 10 GiB free. Plan roughly `camera bitrate in Mbps × 10.8` GB per camera per
day.

### Events, audit log, and alerts

**Events** lists recorder activity and detections with filters by camera,
level, type, and date; **Play** opens the recording at that moment. New events
arrive in real time.

**Audit Log** (administrators) records sign-ins and failures, lockouts,
two-factor changes, password changes, user and camera changes, settings, PTZ
commands (a press-and-hold gesture is one entry), Tapo and recorder controls,
live views, recording views and downloads, and exports, with the user, IP
address, and result. Filter, page, export to CSV, set the retention (365 days
by default), or purge old entries. The audit log lives in its own
`audit.sqlite3` next to the main database.

**Settings → Notifications** sends alerts to webhooks, ntfy topics, or Telegram
chats when a camera or recorder fails, storage runs low, an app reports a
detection, or an account is locked. Repeats are held back for a configurable
cool-down; **Send test** checks each channel.

The **System health** panel on the Dashboard shows the version, uptime,
storage, database sizes, and security warnings.

### ONVIF and PTZ

**Discover ONVIF** reads device identity, media profiles and stream URLs, and
any PTZ capabilities, home position, and presets. It works for fixed cameras too
and derives common endpoints from the RTSP host (including port `2020` used by
Tapo). Selecting a discovered stream fills in the RTSP URL. Controls only show
capabilities the camera reports.

Movement is press-and-hold with an automatic stop on release. Zoom can be
hardware, digital (viewer only), or hidden. Manual control URL and profile
fields remain for devices with incomplete discovery. Two vendor fallbacks are
included: **Victure Direct Stepper** (port `8088`) and **Victure DVRIP**, both
with camera clock read/set.

Each camera can download a redacted compatibility report. See
[Camera compatibility](docs/CAMERA-COMPATIBILITY.md).

### Local Tapo controls

Supported Tapo cameras can be controlled over the LAN, with no Tapo app or
cloud connection: spotlight, siren, privacy mode, status LED, night vision,
microphone and speaker volume, and reboot. Enable **Local Tapo Control** on a
saved camera and enter the local IP (or leave it empty to use the RTSP host).
Newer firmware needs a password derived from the TP-Link account; the camera
checks it locally. Harpia NVR stores it encrypted, passes it to the helper over
stdin, and never returns it through the API. Only named operations are exposed,
and targets must be private, loopback, or link-local IP addresses.

### Home Assistant

Enable **Home Assistant** in **Settings**. Each camera editor then shows
ready-to-paste URLs and YAML for the Generic Camera integration:

```text
http://HARPIA-NVR-HOST:8787/live/CAMERA_ID/stream.m3u8?token=INTEGRATION_TOKEN
http://HARPIA-NVR-HOST:8787/ha/CAMERA_ID/snapshot.jpg?token=INTEGRATION_TOKEN
```

The integration token only opens these two routes, never recordings or the
API. View or rotate it under **Settings → Integration token**, or pin it with
`NVR_INTEGRATION_TOKEN`. HTTP Basic authentication with a Harpia NVR account
also works.

### Apps and drivers

Optional detection apps and camera drivers run as separate containers. An app
reads a go2rtc restream and posts typed events to `POST /api/apps/events` with
the bearer token from `NVR_APP_TOKEN`; it never receives the database or camera
passwords. To let another container read the RTSP restream, bind
`NVR_GO2RTC_RTSP_HOST=0.0.0.0` on a trusted private network only; that relay
has no authentication.

### Native apps

[`ios/HarpiaNVRiPhone`](ios/HarpiaNVRiPhone) is a SwiftUI iPhone app with
WebRTC and HLS live view, audio, PTZ, recorder controls, and recording
download ([details and TestFlight](ios/HarpiaNVRiPhone/README.md)). A macOS
app lives in [`MacOS`](MacOS) and an Android app in [`android`](android). The
native apps do not support two-factor sign-in yet.

### Security

- **Access control:** every API route is mapped to a capability on the server;
  unknown routes return 404. Operators and viewers only see their assigned
  cameras, and never camera URLs or credentials.
- **Sign-in:** passwords are hashed with PBKDF2-SHA256. Sessions are stored as
  SHA-256 hashes and expire after 7 days. Five failed attempts within 15
  minutes lock an account for three minutes. Password or role changes end the
  user's other sessions. TOTP two-factor sign-in is available per user.
- **Encryption at rest:** camera URLs and credentials, the Tapo password, TOTP
  secrets, and notification tokens are encrypted with AES-256-GCM. The key
  comes from `NVR_SECRET_KEY`, `NVR_SECRET_KEY_FILE`, or a generated
  `secret.key` in the data folder. Keep the key outside the data folder so a
  copied backup does not expose camera passwords, and keep a copy of it:
  without the key, stored credentials cannot be read.
- **Media:** browsers use signed per-user media tokens that expire after 12
  hours; Home Assistant uses the narrower integration token.
- **Browser hardening:** strict Content-Security-Policy with no inline scripts
  or styles, `X-Frame-Options: DENY`, and requests from foreign origins
  rejected.
- **Network:** go2rtc's API and RTSP relay listen on localhost. Use HTTPS
  through a reverse proxy or a VPN for remote access, and set
  `NVR_TRUSTED_PROXIES` to the proxy address so Harpia NVR logs real client
  IPs, marks cookies `Secure`, and sends HSTS. Do not expose an unconfigured
  instance: the first visitor creates the administrator.

More detail: [FFmpeg security notes](docs/FFMPEG-SECURITY.md) and
[third-party notices](THIRD_PARTY_NOTICES.md).

### Configuration

All settings are optional environment variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `TZ` | `Etc/UTC` | Time zone for recording file names and the timeline. Keep it unchanged across upgrades. |
| `NVR_DATA_DIR` | `/data` | Database, audit log, encryption key |
| `NVR_RECORDINGS_DIR` | `/recordings` | Video segments |
| `NVR_PORT` / `NVR_HOST` | `8787` / `0.0.0.0` | Web listener |
| `NVR_DEFAULT_SEGMENT_SECONDS` | `60` | Segment length for new cameras |
| `NVR_SECRET_KEY` / `NVR_SECRET_KEY_FILE` | generated file | 32-byte credential encryption key (base64 or hex) |
| `NVR_TRUSTED_PROXIES` | empty | CIDR list of reverse proxies trusted for `X-Forwarded-*` |
| `NVR_COOKIE_SECURE` | `auto` | `always`, `never`, or `auto` (HTTPS behind a trusted proxy) |
| `NVR_LOGIN_LOCKOUT_THRESHOLD` / `NVR_LOGIN_LOCKOUT_SECONDS` | `5` / `180` | Account lockout |
| `NVR_SESSION_TTL_SECONDS` | `604800` | Session lifetime |
| `NVR_MEDIA_TOKEN_TTL_SECONDS` | `43200` | Browser media token lifetime |
| `NVR_INTEGRATION_TOKEN` | generated | Fixed Home Assistant token (`NVR_STREAM_TOKEN` is still read) |
| `NVR_APP_TOKEN` | empty | Enables `/api/apps/events` for sidecar apps |
| `NVR_AUDIT_DB_PATH` | `<data>/audit.sqlite3` | Audit database location |
| `NVR_AUTH_USERNAME` / `NVR_AUTH_PASSWORD` | empty | Create the first administrator on start |
| `NVR_GO2RTC_WEBRTC_CANDIDATES` | empty | Address(es) advertised for WebRTC, e.g. `192.0.2.1:8555` |
| `NVR_GO2RTC_WEBRTC_NETWORKS` | `udp4,tcp4` | Add `udp6,tcp6` only for a verified dual-stack setup |
| `NVR_GO2RTC_RTSP_HOST` | `127.0.0.1` | RTSP relay bind address (see Apps and drivers) |
| `NVR_RTSP_READ_TIMEOUT_SECONDS` | `15` | Camera read timeout |
| `NVR_RECORDER_START_GRACE_SECONDS` / `NVR_RECORDER_STALE_SECONDS` | `45` / `90` | Recorder supervision |
| `NVR_RETENTION_INTERVAL_SECONDS` | `3600` | How often retention runs |

### Project layout

- [`app/`](app): Python standard-library server; see
  [Architecture](docs/ARCHITECTURE.md)
- [`static/`](static): web interface (no framework, no build step)
- [`build/`](build): pinned go2rtc, FFmpeg, Tapo helper, and Python
  dependencies for the image
- [`tests/`](tests): `python -m unittest discover -s tests` and
  `node --test tests/*.test.cjs`
- [`docs/`](docs): release notes, TrueNAS guide, camera compatibility

go2rtc `v1.9.14` provides restreaming and the vendored MIT-licensed browser
player under `static/vendor/go2rtc`. Frigate's public ONVIF probe and PTZ
interface served as behavioral references; Harpia NVR's implementation is
independent.

### License

Harpia NVR is distributed under the GNU Affero General Public License v3.0 or
later. It is a fork of [PlainNVR](https://github.com/endless1233214/plainnvr)
by endless1233214; copyright and third-party notices are preserved in
[LICENSE](LICENSE), [SOURCE_NOTICE.txt](SOURCE_NOTICE.txt), and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
