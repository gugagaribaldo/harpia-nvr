# Harpia NVR 2.0.0

## Português (pt-BR)

Primeira versão principal do Harpia NVR com desenvolvimento próprio: reprodução
profissional, auditoria completa, permissões por câmera, alertas, autenticação
em dois fatores e credenciais cifradas. O modo PWA e o modo kiosk continuam
iguais.

### Reprodução em estilo DVR

- linha do tempo contínua por câmera, sem navegar segmento por segmento;
- até 4 câmeras sincronizadas no mesmo relógio;
- zoom de 24 h, 6 h, 1 h, 15 min e 2 min, arrasto, roda do mouse e posição sob o
  cursor;
- calendário que destaca os dias com gravação, dia anterior/seguinte e "ir para"
  um horário;
- avançar e voltar 1 s, 10 s e 1 min, velocidades de 0,5× a 16×, saltos para o
  evento ou a gravação anterior/seguinte, e intervalos sem gravação pulados
  automaticamente;
- marcadores de eventos e detecções na linha do tempo;
- marcação de entrada/saída e exportação do trecho em MP4 (até 2 h, sem
  recodificação), além de snapshot PNG e download do segmento;
- atalhos de teclado: Espaço, ← →, Shift, `,` `.`, `[` `]`, `+` `−`.

### Auditoria

- banco SQLite separado (`audit.sqlite3`), consultável na página **Audit Log**;
- registra login, logout, falhas, bloqueios, 2FA, troca de senha, usuários,
  câmeras, configurações, PTZ (gestos agrupados), Tapo, gravador, live,
  visualização e download de gravações e exportações;
- filtros por usuário, ação, resultado, período e texto, com exportação CSV
  protegida contra injeção de fórmulas;
- retenção configurável (padrão 365 dias) e limpeza manual, que também fica
  registrada.

### Acesso e segurança

- matriz de permissões no backend: toda rota é explicitamente autorizada por
  capacidade; rotas desconhecidas retornam 404;
- permissões por câmera para operadores e visualizadores;
- autenticação em dois fatores (TOTP, RFC 6238) opcional por usuário;
- bloqueio de conta após 5 falhas em 15 minutos (3 minutos de bloqueio);
- troca da própria senha; troca de senha ou de perfil encerra as outras sessões;
  o administrador pode encerrar sessões e redefinir o 2FA de qualquer usuário;
- sessões armazenadas como hash SHA-256;
- credenciais de câmeras, a senha Tapo, os segredos TOTP e os tokens de
  notificação cifrados com AES-256-GCM;
- token de mídia por usuário, assinado e com validade, no lugar do token de
  stream global; o **token de integração** (Home Assistant) dá acesso apenas a
  `/live/` e `/ha/`;
- operadores não recebem mais URLs RTSP/ONVIF nem credenciais;
- Content-Security-Policy estrita (`script-src 'self'; style-src 'self'`), sem
  scripts inline;
- suporte a proxy reverso confiável (`NVR_TRUSTED_PROXIES`): IP real do
  cliente, cookie `Secure` e HSTS.

### Operação

- página **Events** com filtros, paginação e link "Play" que abre a gravação no
  instante do evento;
- atualizações em tempo real por Server-Sent Events (`/api/stream`);
- notificações por webhook, ntfy e Telegram para problemas de câmera,
  armazenamento baixo, detecções e bloqueio de conta, com período de espera
  entre repetições;
- painel **System health** no Dashboard para administradores;
- página **My Account** para senha e 2FA;
- no mural, clicar na câmera focada volta para o mural, inclusive em tela
  cheia, sem nenhum controle sobreposto ao vídeo; Esc sai primeiro do foco e
  depois da tela cheia.

### Mudanças incompatíveis

- **Fim da compatibilidade com PlainNVR:** o cookie `plainnvr_session`, os nomes
  de stream `plainnvr_<id>`, o alias `plainnvr-tapoctl`, as chaves
  `plainnvr-*` do navegador e a chave `PlainNVRServerAddress` dos apps iOS/macOS
  não são mais lidos. Todos precisam entrar novamente após a atualização.
- A variável `PLAINNVR_STREAM_DIAGNOSTICS` dos apps passou a ser
  `HARPIA_NVR_STREAM_DIAGNOSTICS`.
- `stream_token` em `/api/status` agora é um token por usuário que expira
  (`stream_token_ttl`). Integrações devem usar o token de integração em
  **Settings → Integration token** ou `NVR_INTEGRATION_TOKEN`.
- A migração cifra as credenciais existentes na primeira inicialização. Guarde
  a chave: sem ela, as credenciais armazenadas não podem ser lidas.
- Os apps nativos ainda não suportam o 2FA: uma conta com 2FA ativo não consegue
  entrar por eles.

### Novas variáveis de ambiente

| Variável | Uso |
| --- | --- |
| `NVR_SECRET_KEY` / `NVR_SECRET_KEY_FILE` | Chave de 32 bytes (base64 ou hex) para cifrar credenciais. Sem ela, é gerado `/data/secret.key`. |
| `NVR_INTEGRATION_TOKEN` | Token fixo para Home Assistant (substitui `NVR_STREAM_TOKEN`, que continua aceito). |
| `NVR_TRUSTED_PROXIES` | Redes (CIDR) dos proxies reversos confiáveis. |
| `NVR_COOKIE_SECURE` | `auto` (padrão), `always` ou `never`. |
| `NVR_LOGIN_LOCKOUT_THRESHOLD` / `NVR_LOGIN_LOCKOUT_SECONDS` | Limite e duração do bloqueio de conta. |
| `NVR_MEDIA_TOKEN_TTL_SECONDS` | Validade do token de mídia por usuário (padrão 12 h). |
| `NVR_AUDIT_DB_PATH` | Caminho alternativo para o banco de auditoria. |

## English

Harpia NVR 2.0.0 is the first major release developed independently of
PlainNVR. It adds professional playback, a full audit trail, per-camera
permissions, alerts, two-factor sign-in, and encrypted credentials. PWA and
kiosk modes are unchanged.

### DVR-style playback

- Continuous per-camera timeline instead of a segment list.
- Up to four cameras play in sync on one clock.
- 24 h / 6 h / 1 h / 15 min / 2 min zoom, drag to pan, wheel zoom, and a hover
  time readout.
- Calendar with recorded days highlighted, previous/next day, and go to a time.
- Step ±1 s / 10 s / 1 min, 0.5×–16× speed, jump to the previous or next event
  or recording; gaps are skipped automatically.
- Event and detection markers on the timeline.
- Mark in/out and export the clip as MP4 (up to 2 h, stream copy), plus PNG
  snapshots and segment downloads.
- Keyboard shortcuts: Space, ← →, Shift, `,` `.`, `[` `]`, `+` `−`.

### Audit trail

- Separate SQLite database (`audit.sqlite3`) shown on the **Audit Log** page.
- Records sign-ins, sign-outs, failures, lockouts, 2FA, password changes, users,
  cameras, settings, PTZ (gestures coalesced), Tapo, recorder and live controls,
  recording views and downloads, and exports.
- Filters by user, action, result, period, and text; CSV export guarded against
  formula injection.
- Configurable retention (365 days by default) and manual purge, which is
  itself recorded.

### Access and security

- Backend capability matrix: every route is explicitly authorized; unknown
  routes return 404.
- Per-camera access for operators and viewers.
- Optional per-user TOTP two-factor sign-in (RFC 6238).
- Account lockout after 5 failures in 15 minutes (3-minute lock).
- Self-service password change. Password and role changes end other sessions.
  Administrators can sign users out everywhere and reset their 2FA.
- Sessions stored as SHA-256 hashes.
- Camera URLs and credentials, the Tapo password, TOTP secrets, and notification
  tokens encrypted with AES-256-GCM.
- Signed, expiring per-user media tokens replace the global stream token. The
  **integration token** (Home Assistant) reaches only `/live/` and `/ha/`.
- Operators no longer receive RTSP/ONVIF URLs or credentials.
- Strict Content-Security-Policy (`script-src 'self'; style-src 'self'`) with no
  inline scripts.
- Trusted reverse proxy support (`NVR_TRUSTED_PROXIES`): real client IP,
  `Secure` cookie, and HSTS.

### Operations

- **Events** page with filters, paging, and a "Play" link that opens the
  recording at the event time.
- Live updates over Server-Sent Events (`/api/stream`).
- Webhook, ntfy, and Telegram notifications for camera problems, low storage,
  detections, and account lockouts, with a repeat cool-down.
- **System health** panel on the Dashboard for administrators.
- **My Account** page for password and 2FA.
- On the wall, clicking the focused camera returns to the wall, including in
  fullscreen, with nothing drawn over the video; Esc leaves focus first, then
  fullscreen.

### Breaking changes

- **PlainNVR compatibility removed:** the `plainnvr_session` cookie,
  `plainnvr_<id>` stream names, the `plainnvr-tapoctl` alias, `plainnvr-*`
  browser keys, and the iOS/macOS `PlainNVRServerAddress` key are no longer
  read. Everyone signs in again after upgrading.
- The apps' `PLAINNVR_STREAM_DIAGNOSTICS` variable is now
  `HARPIA_NVR_STREAM_DIAGNOSTICS`.
- `stream_token` in `/api/status` is now a per-user token that expires
  (`stream_token_ttl`). Integrations should use the integration token from
  **Settings → Integration token** or `NVR_INTEGRATION_TOKEN`.
- The first start encrypts stored credentials. Keep the key: without it,
  stored credentials cannot be read.
- The native apps do not support 2FA yet: an account with 2FA enabled cannot
  sign in through them.

### New environment variables

| Variable | Purpose |
| --- | --- |
| `NVR_SECRET_KEY` / `NVR_SECRET_KEY_FILE` | 32-byte key (base64 or hex) for credential encryption. Without it, `/data/secret.key` is generated. |
| `NVR_INTEGRATION_TOKEN` | Fixed Home Assistant token (replaces `NVR_STREAM_TOKEN`, which is still accepted). |
| `NVR_TRUSTED_PROXIES` | CIDR networks of trusted reverse proxies. |
| `NVR_COOKIE_SECURE` | `auto` (default), `always`, or `never`. |
| `NVR_LOGIN_LOCKOUT_THRESHOLD` / `NVR_LOGIN_LOCKOUT_SECONDS` | Account lockout limit and duration. |
| `NVR_MEDIA_TOKEN_TTL_SECONDS` | Per-user media token lifetime (12 h by default). |
| `NVR_AUDIT_DB_PATH` | Alternative audit database path. |

### Validation

- Python: 131 tests (`python -m unittest discover -s tests`), including the
  access matrix, media tokens, session hashing and migration, lockout, TOTP RFC
  vectors, credential encryption, playback timeline, exports, audit, and SSE.
- Node: 29 UI tests (`node --test tests/`), including CSP compliance (no inline
  scripts or style attributes), page/DOM id consistency, and returning from a
  focused camera to the wall.
