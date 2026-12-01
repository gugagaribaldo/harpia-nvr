# Harpia NVR

![Harpia NVR](assets/brand/harpia-nvr-icon.svg)

**Português (pt-BR):** Harpia NVR é um gravador de vídeo em rede (NVR)
gratuito e de código aberto, feito no Brasil, para câmeras RTSP. Oferece
interface web para cadastro de câmeras, gravação contínua ou agendada,
retenção, visualização ao vivo, reprodução de gravações, descoberta ONVIF e
controle PTZ. O projeto é licenciado sob a AGPLv3 (ou posterior).

O Harpia NVR começou como fork do
[PlainNVR](https://github.com/endless1233214/plainnvr). Mantivemos a base
autohospedável e a compatibilidade necessária, mas direcionamos o desenvolvimento
para uma experiência operacional mais completa: mural profissional, aplicação
web instalável, modo kiosk, PTZ sobre o vídeo, controle de acesso por perfil e
uma interface Blue Steel voltada para monitores e operação contínua. Não há
afiliação ou endosso entre os projetos.

**English:** Harpia NVR is a free, open-source, Brazilian-made network video
recorder for RTSP cameras. It provides a web interface for camera setup,
continuous or scheduled recording, retention cleanup, live monitoring,
recording playback, ONVIF discovery, and PTZ control.

Versão atual: **1.0.1**. Consulte as
[notas da versão](docs/RELEASE-1.0.1.md).

## O que foi aprimorado no Harpia NVR

Em relação à base original, esta evolução inclui:

- mural de câmeras com grades 1x1, 2x2, 3x3, 4x4, 1+5 e 1+7;
- paginação e rotação para ambientes com mais câmeras que células;
- tela cheia real, foco por câmera e saída com `Esc`;
- PWA instalável pelo navegador, abrindo como aplicativo em janela própria;
- modo Kiosk que remove a navegação dentro da janela, sem confundir com
  Fullscreen do sistema;
- players com reconexão automática e visualização sem crop desnecessário;
- nome das câmeras no canto inferior direito;
- controles PTZ no hover: cima, baixo, esquerda, direita, Home e preset `main`;
- possibilidade de salvar a posição principal da câmera;
- tema escuro Blue Steel, favicon e identidade visual Harpia;
- perfis Administrador, Usuário/operador e Visualizador;
- logout no mural para todos os perfis;
- operador sem permissão para cadastrar, editar ou excluir câmeras;
- proteção no backend, não apenas na interface;
- migração automática de bancos e sessões legadas;
- build auditável, scan Trivy e imagens GHCR publicadas por CI.

## Licença e atribuição

Harpia NVR é um fork do
[PlainNVR](https://github.com/endless1233214/plainnvr), criado por
endless1233214. O projeto original deu a base do servidor, gravação e
compatibilidade com câmeras. O Harpia NVR mantém hoje um desenvolvimento
independente, com foco nas melhorias descritas acima.

O projeto é distribuído sob a GNU Affero General Public License v3.0 ou
posterior. Copyright, origem do código e avisos de terceiros são preservados em
[LICENSE](LICENSE), [SOURCE_NOTICE.txt](SOURCE_NOTICE.txt) e
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Compatibilidade:** identificadores com o prefixo Harpia agora são o padrão. The server
continues to accept the legacy `plainnvr_session` cookie and `plainnvr_*` stream
names during migration, and the Docker image retains a
`plainnvr-tapoctl` alias. Browser and native app preferences are read from the
legacy keys before being written under Harpia-prefixed keys. See the migration
notes below before building custom integrations that depend on an old internal
identifier.

### Identifier migration

- New server responses issue `harpia_nvr_session`; the server still accepts
  `plainnvr_session` so existing browser sessions survive an upgrade.
- go2rtc streams now use `harpia_nvr_<camera_id>`. The authenticated WebSocket
  proxy translates the legacy `plainnvr_<camera_id>` spelling to the new stream.
- Browser storage migrates on read: existing `plainnvr-*` preferences remain
  usable and subsequent writes use `harpia-nvr-*`.
- The iPhone and macOS apps keep their published bundle IDs, so updates retain
  installed app data. Their legacy `PlainNVRServerAddress` preference is read
  and copied to the new key the next time a connection is configured.
- The container installs `harpia-nvr-tapoctl` and a legacy
  `plainnvr-tapoctl` alias. Direct installations should update `TAPOCTL_BIN` or
  copy the helper to the new path.

The legacy spellings are migration compatibility paths, not the preferred
contract. Remove dependencies on them before the next major release.

Harpia NVR is a self-hosted network video recorder for RTSP cameras. It provides
a web interface for camera setup, continuous or scheduled recording, retention
cleanup, live monitoring, recording playback, ONVIF discovery, and PTZ control.

The recorder copies camera video whenever possible instead of re-encoding it.
H.264 camera streams provide the broadest compatibility with browsers, iPhone,
Home Assistant, and the bundled go2rtc live-view layer.

## Features

- Continuous or weekly scheduled recording
- Configurable segment length and retention per camera
- Low-latency web live view through go2rtc MSE/HLS
- ONVIF service, profile, stream, and PTZ capability discovery
- Press-and-hold ONVIF movement, home position, hardware zoom, and presets
- Direct local Tapo spotlight, siren, privacy, LED, night-vision, and audio controls
- Downloadable redacted camera compatibility reports
- Optional Home Assistant HLS and snapshot bridge
- Native SwiftUI companion app for iPhone
- Recorder, go2rtc, and frozen-stream health monitoring

## Quick Start With Docker

Docker Engine and the Docker Compose plugin are the recommended installation
method.

```bash
git clone https://github.com/gugagaribaldo/harpia-nvr.git
cd harpia-nvr
docker compose up --build -d
```

Open `http://localhost:8787`. The first visit opens account setup. Create the
local administrator account with a password of at least 12 characters.

Harpia NVR serves plain HTTP by default. Include the full `http://` address when
opening it from another computer, for example `http://192.168.1.50:8787`.
If Brave or Chrome shows `ERR_SSL_PROTOCOL_ERROR`, the browser upgraded the
address to HTTPS. Allow HTTP for the local address or turn off **Always use
secure connections** for local access. Use `https://` only after placing
Harpia NVR behind an HTTPS reverse proxy.

The default Compose configuration stores persistent files in:

```text
./data
./recordings
```

It publishes these ports:

| Port | Purpose |
| --- | --- |
| `8787/tcp` | Harpia NVR web interface and API |
| `8555/tcp` and `8555/udp` | go2rtc WebRTC media |

The default Compose file does not publish the RTSP relay. go2rtc's management API
on port `1984` also stays internal. Harpia NVR exposes signaling and HLS through
its authenticated web interface instead of exposing the go2rtc API directly.

## Add The First Camera

1. Open the **Cameras** panel and select **New**.
2. Enter a descriptive name and the camera's main RTSP URL.
3. Select **Test Stream** and confirm that the probe detects the expected
   codecs.
4. Choose the segment length, retention period, RTSP transport, and view
   rotation.
5. Leave **Enabled** selected to start the recorder after saving. Select
   **Audio** when audio should be recorded.
6. Use **Always** for continuous recording or configure a weekly schedule.
7. Select **Save Camera**.

Common RTSP URL shapes include:

```text
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/Streaming/Channels/101
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/h264Preview_01_main
rtsp://USERNAME:PASSWORD@CAMERA-HOST:554/cam/realmonitor?channel=1&subtype=0
```

The path varies by manufacturer and firmware. Harpia NVR's go2rtc-only restream
path expects audio to be present on the main camera stream.

## Run Directly With Python

Direct execution requires Python 3 and FFmpeg/FFprobe in `PATH`.

```bash
NVR_DATA_DIR="$PWD/data" \
NVR_RECORDINGS_DIR="$PWD/recordings" \
NVR_STATIC_DIR="$PWD/static" \
python3 app/server.py
```

Open `http://localhost:8787`.

The Docker image includes the pinned go2rtc version used by the project. Direct
Python runs also need a `go2rtc` binary in `PATH` for live viewing and
restream-based recording. Local Tapo controls additionally require the
`harpia-nvr-tapoctl` helper built from `build/tapoctl`; set `TAPOCTL_BIN` when it
is not installed at `/usr/local/bin/harpia-nvr-tapoctl`. Existing images expose
the old `plainnvr-tapoctl` path as a compatibility alias.

The initial administrator can also be created non-interactively:

```bash
NVR_AUTH_USERNAME=admin \
NVR_AUTH_PASSWORD="use-a-long-unique-password" \
NVR_DATA_DIR="$PWD/data" \
NVR_RECORDINGS_DIR="$PWD/recordings" \
NVR_STATIC_DIR="$PWD/static" \
python3 app/server.py
```

Additional accounts can be created from the **Users** panel with one of three
profiles:

- **Administrator:** full access, including users, settings, cameras, and
  recordings.
- **User / operator:** uses PTZ and camera controls, manages recorders, and
  accesses playback, but cannot create, edit, or delete cameras, users, or
  server settings.
- **Viewer:** read-only access to live cameras. Camera URLs,
  credentials, diagnostics, and PTZ controls are not exposed.

Existing accounts are migrated to Administrator, preserving access after an
upgrade. Harpia NVR always requires at least one administrator account.

**Português (pt-BR):** administradores têm acesso total; usuários operacionais
podem operar PTZ, controles das câmeras, gravação e reprodução, sem cadastrar,
editar ou excluir câmeras; visualizadores recebem
acesso somente de leitura às câmeras ao vivo, sem credenciais, configuração
ou controles. Contas existentes permanecem como administradores após a migração.

## TrueNAS

Harpia NVR is available in the TrueNAS Community catalog. Install it from
**Discover Apps** instead of maintaining a separate custom Compose deployment.

See [the TrueNAS setup guide](docs/truenas-setup.md) for the recommended storage,
network, and WebRTC settings.

## Live Streaming

The Docker image uses go2rtc as the live and restream layer. Recording,
snapshots, and live viewers can share a local RTSP restream instead of opening a
separate connection to the camera for every consumer.

The web viewer prefers go2rtc MSE for native frame rate, source resolution, and
low latency, with go2rtc HLS for clients that need an HLS URL.

The iPhone app starts HLS immediately while it negotiates native WebRTC, then
switches to WebRTC when the first video frame arrives. If WebRTC is unavailable,
HLS stays active. The optional Home Assistant bridge uses the authenticated HLS
and snapshot endpoints.

Harpia NVR checks for fresh media output rather than only checking whether a
process exists. A stalled go2rtc restream, recorder, or viewer is restarted
instead of leaving a frozen final frame.

### Camera wall and kiosk mode

**Português (pt-BR):** a visualização ao vivo inclui mural em 1x1, 2x2, 3x3,
4x4, 1+5 e 1+7. Layout e ordem das câmeras são salvos no navegador; quando há
mais câmeras que células, o mural oferece paginação e rotação opcional. Clique
em uma célula para ampliá-la e pressione **Esc** para voltar à grade. O botão
**Fullscreen** usa a Fullscreen API, inclusive a saída nativa com **Esc**.

O Harpia NVR pode ser instalado como Progressive Web App em navegadores
compatíveis. Depois da instalação ele abre em uma janela própria. O botão
**Kiosk** oculta o menu lateral e amplia o mural dentro dessa janela, sem abrir
nova aba nem acionar fullscreen do sistema. Pressione **Esc** ou **Sair do
kiosk** na barra suspensa para restaurar a navegação.

Para um monitor dedicado, a rota `/wall` inicia diretamente em kiosk. Os
controles aparecem quando o mouse passa sobre o topo. Na primeira interação,
use **Fullscreen**; navegadores não permitem solicitar fullscreen
automaticamente sem uma ação do usuário. O modo kiosk paginará automaticamente
quando necessário e reinicia jogadores que perderem o avanço do vídeo. Para um
kiosk real sem interface do navegador, inicie o Chrome ou Edge nessa URL em
modo aplicativo/kiosk e associe-o a um perfil dedicado.

**English:** Live View includes 1x1, 2x2, 3x3, 4x4, 1+5, and 1+7 camera walls.
The browser persists the layout and camera order. When cameras exceed the
available cells, the wall supports paging and optional automatic rotation.
Click a tile to expand that camera, then press **Esc** to return to the grid.
The **Fullscreen** button uses the Fullscreen API and native **Esc** exit.

Harpia NVR can be installed as a Progressive Web App from a supported browser.
After installation it opens in its own app window. The **Kiosk** button hides
the application sidebar and expands the wall inside that window; it does not
open a new tab or invoke operating-system fullscreen. Press **Esc** or select
**Exit kiosk** from the hover toolbar to restore navigation.

For a dedicated display, the `/wall` route starts directly in kiosk mode;
controls appear when the pointer moves over the top. After opening it, press
**Fullscreen** because browsers require a user gesture before entering
fullscreen. Kiosk mode advances pages automatically and restarts wall players
whose video stops progressing. For a browser-free kiosk experience, launch
Chrome or Edge in app/kiosk mode with this URL and a dedicated profile.

### Live Stream Tuning

go2rtc and recorder supervision can be tuned with:

- `NVR_GO2RTC_WEBRTC_CANDIDATES`
- `NVR_GO2RTC_WEBRTC_NETWORKS` (default `udp4,tcp4`; use `udp4,tcp4,udp6,tcp6` for a verified dual-stack deployment)
- `NVR_RTSP_READ_TIMEOUT_SECONDS`
- `NVR_RECORDER_START_GRACE_SECONDS`
- `NVR_RECORDER_STALE_SECONDS`

WebRTC defaults to IPv4. In container deployments, publish the WebRTC media port
for both TCP and UDP and set `NVR_GO2RTC_WEBRTC_CANDIDATES` to an address the
client can actually reach when go2rtc would otherwise advertise only a container
address (for example, `192.0.2.1:8555`). Enable IPv6 only after verifying the
host and container networking path.

Release-specific streaming fixes and validation are kept in
[the 0.1.3 release audit](docs/RELEASE-0.1.3-AUDIT.md) instead of this evergreen
setup guide.

## ONVIF And PTZ

**Discover ONVIF** works for fixed cameras as well as PTZ models. Harpia NVR
derives common device endpoints from the RTSP host, including port `2020` used
by Tapo Profile-S cameras. The optional **ONVIF Device URL** overrides discovery
without implying that the camera can move. Discovery queries:

- Device, media, imaging, events, and advertised PTZ service endpoints
- Manufacturer, model, and firmware identity
- Media profiles, stream URIs, video, and audio encodings
- PTZ configuration and movement spaces, when present
- Pan, tilt, and zoom capabilities
- Home position and presets

Selecting a discovered stream updates the camera RTSP URL. Fixed ONVIF cameras
remain fully supported for media discovery while PTZ stays disabled. The web
and iPhone controls display only capabilities reported by the camera.

ONVIF movement uses continuous press-and-hold commands and sends STOP when the
control is released. Manual **Control URL** and **Profile / Hash** fields remain
available for movable devices with incomplete discovery. Credentials may be
included in the ONVIF Device URL when WS-Security is required:

```text
http://USERNAME:PASSWORD@CAMERA-HOST:2020/onvif/device_service
```

ONVIF Profile S does not by itself guarantee spotlight, siren, or two-way-talk
control. Camera microphone audio contained in the RTSP stream is supported for
live view and recording.

### Local Tapo Controls

Harpia NVR can control supported Tapo cameras directly over the LAN without the
Tapo app or an active camera-to-cloud connection. Enable **Local Tapo Control**
for a saved camera, enter a literal local camera IP (or leave it blank to use
the RTSP host), and test the connection. The live-view panel discovers and
shows locally available controls for:

- Spotlight power and intensity
- Siren start and stop
- Privacy mode and status LED
- Night-vision mode
- Microphone and speaker volume
- Camera reboot

The driver supports legacy, AES-CBC, and newer TPAP/SPAKE2+ local transports.
New TPAP firmware verifies a password derived from the TP-Link account password
locally on the camera; this is usually different from the RTSP/ONVIF account.
Supplying it does not grant Harpia NVR cloud access, and the camera can remain
blocked from the internet. The password is sent to the local helper over stdin,
is never placed in process arguments, and is write-only through Harpia NVR's API.

The control API accepts only named operations implemented by Harpia NVR. It does
not expose a generic vendor-RPC endpoint. Targets must be literal private,
loopback, or link-local IP addresses.

### Optional apps and camera drivers

Optional detection apps and camera drivers can be maintained separately. The
core stays small; an app reads a Harpia NVR restream and posts typed events,
while a driver provides isolated vendor capabilities. Apps do not receive the
database, camera passwords, or Docker socket.

Set `NVR_APP_TOKEN` to enable the authenticated app event endpoint:
`POST /api/apps/events`. The token is separate from the viewer stream token.
For an app to consume a go2rtc RTSP restream from another container, explicitly
bind `NVR_GO2RTC_RTSP_HOST=0.0.0.0` on a trusted private network; the secure
default remains loopback-only.

PTZ zoom is configured separately from pan and tilt:

| Setting | Behavior |
| --- | --- |
| `Auto` | Hardware zoom for standard PTZ drivers; digital zoom for the direct-stepper driver |
| `Digital` | Changes only the local viewer |
| `Hardware` | Sends zoom commands to the camera |
| `None` | Hides zoom controls |

### Vendor-Specific Drivers

Vendor drivers are explicit compatibility fallbacks, not general camera
profiles.

- **Victure Direct Stepper** supports compatible Victure/Alloca firmware that
  exposes the direct stepper helper. When **Control URL** is empty, Harpia NVR
  derives the camera host from the RTSP URL and uses port `8088`. An explicit
  value can use `http://CAMERA-HOST:8088`.
- **Victure DVRIP** supports compatible legacy DVRIP firmware.

These drivers expose the **Camera Clock** controls when the firmware supports
them. **Read** retrieves the overlay clock, **Now** fills the local browser time,
and **Set** writes and verifies the selected time.

Each saved camera can download a redacted compatibility report containing its
stream probe, firmware identity, discovered profiles, individual PTZ features,
go2rtc state, recorder health, and recommendations. See
[`docs/CAMERA-COMPATIBILITY.md`](docs/CAMERA-COMPATIBILITY.md) for the support
levels and verification procedure.

## Home Assistant

The Home Assistant bridge is optional. Enable **Home Assistant** in **Server
Settings** before using the generated camera URLs.

Enabled cameras expose a go2rtc-backed HLS stream and snapshot endpoint:

```text
http://HARPIA-NVR-HOST:8787/live/CAMERA_ID/stream.m3u8
http://HARPIA-NVR-HOST:8787/ha/CAMERA_ID/snapshot.jpg
```

Use Home Assistant's Generic Camera integration with `stream_source` set to the
HLS URL and `still_image_url` set to the snapshot URL.

After a camera is saved, its editor displays complete URLs and example YAML.
Generated URLs include a private stream token so Home Assistant can read media
without a browser session. The bridge endpoints also accept HTTP Basic
authentication when an integration requires a username and password.

## iPhone Companion App

[`ios/HarpiaNVRiPhone`](ios/HarpiaNVRiPhone) contains the SwiftUI companion app.
It supports authenticated server access, low-latency WebRTC with HLS fallback,
camera audio, capability-aware PTZ controls, recorder controls, recording
browsing, and MP4 sharing or saving.

The app is also available through TestFlight. See the
[iPhone app README](ios/HarpiaNVRiPhone/README.md) for the invite link, Xcode
installation, and server/network requirements.

## Storage Estimate

Use this estimate for continuously recorded camera video:

```text
GB per day = camera bitrate in Mbps * 10.8
```

Four cameras at 4 Mbps each require approximately 173 GB per day before
filesystem overhead.

## Current Limits

- Playback is per recording segment rather than a merged scrub timeline.
- H.265 can record successfully but does not play in every browser.
- WebRTC requires reachable port `8555` and suitable ICE candidates; MSE is the
  default low-latency web path.
- Separate audio-only URLs are not supported in the go2rtc-only restream path.
- Recordings are timestamped MP4 files stored under each camera directory.
- The playback panel displays one date at a time with recording coverage and
  available-date summaries.
- Deleting a camera does not delete its existing recordings.

## Upstream Components

- go2rtc `v1.9.14` provides restreaming and the vendored MIT-licensed browser
  player under `static/vendor/go2rtc`.
- Frigate's public ONVIF probe, capability-driven PTZ interface, and live-view
  architecture served as behavioral references. Harpia NVR's discovery and
  integration code is independently implemented for this smaller codebase.

## Server Security And Deployment

The go2rtc management API and RTSP relay bind to localhost by default. Native
and browser playback use authenticated Harpia NVR routes; only the WebRTC media
port needs external TCP/UDP access. Publishing the RTSP container port alone
no longer exposes the relay. An administrator can explicitly set
`NVR_GO2RTC_RTSP_HOST=0.0.0.0` for trusted-network RTSP integrations, but that
relay has no authentication: restrict access with the network firewall.
Keep `NVR_GO2RTC_API_HOST` on localhost.

Treat every Harpia NVR account as an administrator. Camera credentials are stored
in the data volume; restrict filesystem access and protect backups. For remote
access, use HTTPS through a trusted reverse proxy or a VPN; direct HTTP sends
login credentials and session cookies without transport encryption. Do not
expose an unconfigured instance: first-run setup creates the administrator.

Mutations accept JSON objects up to 1 MiB, reject foreign browser origins, and
login/setup attempts are limited to 20 per minute per network peer. Behind a
reverse proxy, users share that limit unless the proxy connects from different
addresses. Playback WebSockets accept configured camera IDs only. The HLS
proxy exposes only fixed playlist and segment routes.

The release image runs as UID/GID 568 by default; mounted data and recording
folders must be writable by the configured user. New files are private to that
user. HTTP connections are capped at 128 and slow requests time out after 30
seconds. Failed Basic streaming logins also have a per-peer limit; successful
stream requests do not consume it.

Dependency versions, security review notes, and release-specific validation live
in the [release audit](docs/RELEASE-0.1.3-AUDIT.md),
[FFmpeg security notes](docs/FFMPEG-SECURITY.md), and
[third-party notices](THIRD_PARTY_NOTICES.md).
