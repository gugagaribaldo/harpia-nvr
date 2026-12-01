# Harpia NVR 1.0.0

## Português (pt-BR)

Primeiro release estável do Harpia NVR após a conclusão do rebrand.

### Novidades

- mural de câmeras com grades 1x1, 2x2, 3x3, 4x4, 1+5 e 1+7;
- fullscreen do mural e URL dedicada `/wall?kiosk=1` para monitores de parede;
- paginação e rotação automática quando há mais câmeras que células;
- ampliação de uma câmera por clique e retorno por `Esc`;
- reconexão automática de players travados;
- controles PTZ sobrepostos no hover, com movimento contínuo, Home e preset
  `main` atualizável;
- tema escuro Blue Steel, favicon e logo Harpia no shell;
- instalação como PWA em janela própria, com modo Kiosk interno e saída por
  `Esc`;
- mural ajustado à proporção das câmeras, sem barras ou cortes desnecessários,
  e nomes no canto inferior direito;
- perfis Administrador, Usuário/operador e Visualizador;
- migração automática de contas existentes para Administrador;
- proteção de backend por perfil, com dados de configuração ocultos de
  visualizadores.

### Compatibilidade

Instalações existentes continuam funcionando. Cookies, streams, preferências e
o helper Tapo legados permanecem aceitos durante a migração. Os identificadores
Harpia passam a ser o padrão.

### Validação

Esta versão inclui testes para migração do banco, autorização por perfil, mural,
layouts, kiosk, PTZ e shell web.

## English

First stable release of Harpia NVR after completing the rebrand.

### Highlights

- Camera wall with 1x1, 2x2, 3x3, 4x4, 1+5, and 1+7 layouts.
- Wall fullscreen and the dedicated `/wall?kiosk=1` display URL.
- Paging and automatic rotation when cameras exceed available cells.
- Click-to-expand camera view and `Esc` to return.
- Automatic recovery of stalled wall players.
- Hover PTZ controls with continuous movement, Home, and an updateable `main`
  preset.
- Dark Blue Steel theme, Harpia favicon, and sidebar logo.
- Installable PWA with its own app window, in-window Kiosk mode, and `Esc` exit.
- Aspect-fitted camera wall without unnecessary bars or cropping, with names
  placed in the lower-right corner.
- Administrator, User/operator, and Viewer profiles.
- Existing accounts automatically migrate to Administrator.
- Server-side profile authorization, including redacted viewer responses.

### Compatibility

Existing installations continue to work. Legacy cookies, streams, preferences,
and the Tapo helper remain accepted during migration. Harpia identifiers are
now the default.

### Verification

This release includes coverage for database migration, role authorization,
camera walls, layouts, kiosk mode, PTZ, and the web shell.
