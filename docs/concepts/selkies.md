---
sidebar_position: 9
title: Selkies sessions
description: Serving linuxserver.io Selkies desktops as they are — the security model, enabling the protocol, what the policy governs, the template settings and the hardening levers.
---

# Selkies sessions

:::warning Selkies is experimental
The `selkies` protocol is at an **experimental** stage. It may change
incompatibly or be **removed at any time**, without a deprecation
cycle. Don't build production templates on it — prefer `vnc`.
:::

A `selkies` template serves a [linuxserver.io](https://www.linuxserver.io/)
Selkies image (`lscr.io/linuxserver/*`, for example `webtop`) **as it
is**: no sidecar, no agent, no image of our own. Those images run
Selkies, which serves its own web client, API and WebSocket (plain HTTP on
port 3000, HTTPS with a self-signed certificate on 3001); the platform
reverse-proxies it. guacd cannot connect to it, so `selkies` is an
**annex protocol** like [`kasmvnc`](kasmvnc.md): a separate data plane,
and **exclusive** on a template — a template declaring it may declare no
other protocol (see
[Templates and protocols](templates-and-protocols.md#protocols)).

:::danger A hostname of their own, or an accepted risk
Selkies sessions need
[a hostname of their own](../installation/configuration.md#desktops-host)
for the desktops, or an explicit opt-in to the portal's. With the opt-in, a
desktop is [not isolated from your portal session](../accepted-limitations.md#desktop-origin):
administrators, open it from a non-admin account.
:::

## Security: a Selkies session is a shell with sudo

The linuxserver.io desktops give their user (`abc`) passwordless `sudo`,
and the image starts as root before dropping to `PUID`/`PGID`. Whoever
may open a session owns the container: grant these templates as you
would grant a root shell in the workspace namespace.

- The policy described below is a **soft** control. It holds against the
  Selkies web client, not against the session's occupant, who can restart
  Selkies with another environment. Same caveat as
  [KasmVNC's](kasmvnc.md#what-is-enforced-and-what-is-only-soft). What
  the admin can do: [Hardening](#hardening).
- A selkies template **cannot run under `runAsNonRoot`**, nor in a
  namespace enforcing the `restricted` Pod Security level. The namespaces
  the operator creates enforce `baseline` by default, which admits it
  (configurable through `operator.podSecurity.enforce` or the template's
  `placement.podSecurity`, see
  [Pod Security levels](placement.md#pod-security)).

## Requirement: the portal over HTTPS

The Selkies client refuses to run outside a secure context: it decodes
the stream with WebCodecs, which browsers only expose over HTTPS (or on
`localhost`). Serve the portal over HTTPS; over plain HTTP the session
fails with "This desktop needs a secure connection: open the portal over
HTTPS."

## Enabling it

1. **Approve the image.** A `WorkspaceImage` whose `protocols` is
   `[selkies]`, listed in the policies that should see it. To approve the
   whole linuxserver.io registry at once, use the experimental
   [linuxserver.io catalog](../images/index.md#linuxserver-registry-api)
   (chart: `catalogs.linuxserver`, see
   [Configuration](../installation/configuration.md#bootstrap-policies-and-catalogs)).
   A Selkies desktop needs more than the chart's default policy limits
   (1 CPU / 1Gi): raise them.
2. **Declare the protocol in a template:**

   ```yaml
   apiVersion: waas.xorhub.io/v1alpha2
   kind: WorkspaceTemplate
   metadata:
     name: selkies-webtop
   spec:
     displayName: Webtop (Selkies)
     os: linux
     image: lscr.io/linuxserver/webtop:ubuntu-xfce
     resources:
       requests: { cpu: 500m, memory: 2Gi }
       limits: { cpu: "2", memory: 4Gi }
     protocols:
       - name: selkies
         port: 3000
         default: true
   ```

   No `config`, no `options` and no guacd `params`: the admission
   webhook refuses them on this protocol. No `runAsNonRoot` security
   context either (see above): it is not refused at admission, the
   container fails at runtime.
3. **Open the data plane.** Set
   [`desktops.host`](../installation/configuration.md#desktops-host)
   (recommended), or accept the portal's shared origin with
   `desktops.allowSharedOrigin: true`.

### What the operator adds

- **A generated `PASSWORD`**, per workspace, in a Secret next to the
  workspace CR. Without it the images serve the desktop with no
  authentication at all; with it they ask for HTTP Basic, user `abc`.
  The platform injects the pair: the browser never sees it. An image with
  another user names it in
  [`imageProfile.user`](templates-and-protocols.md#image-profile).
  A template may bring its own password (as for KasmVNC, see
  [Credentials](templates-and-protocols.md#credentials)): the entry's
  `credentialsSecretRef` (where the api-server reads the pair) and a
  `PASSWORD` env (what the image reads). The webhook refuses a
  `credentialsSecretRef` without a `PASSWORD` env, and an empty
  `PASSWORD` (the desktop would be served unauthenticated). A non-empty
  `PASSWORD` env without `credentialsSecretRef` is admitted but cannot
  connect: the api-server never reads a literal env password.
- **`/dev/shm`**: a 1Gi in-memory volume, counted against the memory
  limit as it fills. A mount of your own at `/dev/shm` wins.
- **The home volume at `/config`**, the images' home, unless
  `homeVolume.mountPath` says otherwise.
- **The policy settings**, below.

## What a session offers, and who controls it

Selkies handles every capability in its own client and server; the
platform bakes the workspace **owner's** policy into the desktop's
environment at reconcile time. A policy edit marks the running workspace
as drifted: the new settings apply at its next resume or manual reload.

Which capabilities the policy governs on `selkies`, and which policy
fields are **not** applied to it (watermark, clipboard and upload size
limits), is in the [Protocol support](../reference/protocol-support.mdx)
tables. How the governed ones behave here:

- **Clipboard**: `true`, `in` (paste only), `out` (copy only) or `false`.
- **File transfer**: upload, download, both, or none.
- **Audio**: playback; the microphone has its own grant and is off
  without playback.
- **Printing**: on with the `download` right: a print job reaches the
  browser as a PDF.

**With no policy resolved, everything is off** (fail-closed). The policy
fields themselves are documented once, in
[Governance](governance.md#file-transfer-audio-and-watermark); the
clipboard rules in [Clipboard](clipboard.md).

What the Selkies client is left with, checked on
`lscr.io/linuxserver/webtop:ubuntu-xfce`:

- Audio, microphone and printing are reported **locked** by the server,
  so the client cannot override them.
- Clipboard and file transfers are server-side: a client message asking
  for more is ignored, a clipboard write does not reach the desktop and a
  denied upload answers `403`.
- Selkies' own **sharing links** are always disabled. The portal offers no
  session sharing: only the owner can open a workspace.
- Sidebar sections are **hidden** (not greyed) as follows: clipboard and
  files when the policy denies both directions, audio when it denies
  playback (whatever the microphone grant), sharing always. The session menu shows the
  clipboard state read-only and no Files or Audio section: those live in
  the Selkies sidebar.

Not governed by the platform, and left as the image has them: the
sidebar's video, screen, stats, shortcuts, gamepads and **apps**
sections (the last one installs applications in the session), the webcam,
the fullscreen and quality controls. They are the template's to set.

## Template settings in the editor

For a template declaring `selkies`, the admin template editor shows a
**Selkies settings** fieldset, in five tabs:

| Tab | Settings |
|---|---|
| **Encoding** | video encoder, frame rate, rate control mode, video quality (CRF), video bitrate |
| **Display** | resize to the browser window, forced width and height, scaling (DPI) |
| **Client UI** | client layout, browser tab title, and which sidebar sections to show (video settings, screen settings, statistics, shortcuts, apps, gamepads, webcam, fullscreen) |
| **Image** | locale, time zone, no window decorations, no fullscreen windows |
| **Hardening** | harden the desktop, disable sudo, disable terminals, disable open tools (see [Hardening](#hardening)) |

- Each control offers **Image default** (the variable is removed from the
  template), or an explicit value.
- **Lock** makes a setting unchangeable by the user in the Selkies
  client: on an on/off setting it pins the value, on a list it keeps that
  single choice, on a range setting (frame rate, CRF, bitrate) it fixes
  it (written `v-v`). The forced width and height are numeric text
  settings with no lock, like the free-text settings and the plain
  on/off switches of the Image and Hardening tabs. The checkbox only
  appears once an explicit value is set.
- The settings are **written to the template's `env`**, visible and
  editable in the **Environment** tab, which stays the single source of
  truth. A value the fieldset cannot read is kept as is, and a variable
  set from a Secret is not editable here.
- **Operator-owned variables are never offered** (copy/paste, files,
  audio, sharing): the fieldset says they are managed by the
  WorkspacePolicy. The editor is only a convenience; **the admission
  webhook is the enforcer**.

### Environment a template may not set

The webhook refuses a template `env` naming any of these (`env must not
set …`), because the operator stamps them from the policy or the data
plane depends on them:

- `SELKIES_ENABLE_CLIPBOARD`, `SELKIES_FILE_TRANSFERS`,
  `SELKIES_AUDIO_ENABLED`, `SELKIES_MICROPHONE_ENABLED`,
  `SELKIES_PRINTING_ENABLED`, `SELKIES_ENABLE_SHARING`;
- `SELKIES_UI_SIDEBAR_SHOW_CLIPBOARD`, `SELKIES_UI_SIDEBAR_SHOW_FILES`,
  `SELKIES_UI_SIDEBAR_SHOW_AUDIO_SETTINGS`,
  `SELKIES_UI_SIDEBAR_SHOW_SHARING`;
- `SELKIES_CLIPBOARD_ENABLED` (the legacy clipboard name);
- `SELKIES_ENABLE_BASIC_AUTH` (turning it off would open the desktop);
- `SUBFOLDER` and `SELKIES_SUBFOLDER` (the platform serves the client
  under its own path);
- `SELKIES_BASIC_AUTH_PASSWORD` (Selkies reads it before `PASSWORD`, so
  the generated password the platform presents would be refused);
- `SELKIES_MASTER_TOKEN` (it switches Selkies to secure mode, where the
  WebSocket handshake needs a session token the platform does not have);
- `SELKIES_ENABLE_HTTPS` (port 3000 would then serve HTTPS, and the
  platform speaks plain HTTP to it).

The last three do not widen anyone's rights: they make the connection
fail. They were measured on `lscr.io/linuxserver/webtop:ubuntu-xfce`
next to the generated `PASSWORD`.

Every other Selkies or linuxserver.io variable (`PUID`, `TZ`,
`SELKIES_ENCODER`, …) is the template's to set. That includes
`CUSTOM_USER` (declare a non-default user in the image profile `user`
too) and the port variables (`CUSTOM_PORT`, `CUSTOM_HTTPS_PORT`,
`SELKIES_PORT`), as long as the entry's `port` follows. A workspace
override that names one of the variables above is not refused: it is
dropped when the pod is built.

## Hardening

What the platform guarantees: the Selkies **web client and server** obey
the owner's policy as described above, and the desktop is only reachable
through the platform proxy, with a WaaS session. What it does not:
anything against the session's **occupant**, who with passwordless sudo
can restart Selkies with another environment, read `PASSWORD`, or move
files, clipboard content and audio with tools of their own. Hardening the
pod is the admin's, with these levers:

- **Who gets the template.** The image's and the template's
  `allowedGroups` ([Template groups](governance.md#template-groups)) and
  the policies' `images` list: the first control, and the only one that
  does not depend on the image.
- **The image's own switches**, set as template `env` (the Hardening tab).
  They are linuxserver.io's, **not verified by WaaS**:
  - `DISABLE_SUDO` removes sudo's execute permission;
  - `DISABLE_TERMINALS` disables the common terminal emulators and hides
    their menu entries;
  - `DISABLE_OPEN_TOOLS` disables `xdg-open` and `exo-open`;
  - `HARDEN_DESKTOP` applies the three above plus defaults for the apps
    and files sections, file transfers and printing. It only sets the
    latter when you do not, and the operator does: file transfers,
    printing and the files section keep following the policy.

  They narrow what the desktop offers; they are **not a sandbox** (the
  container still starts as root). To keep users from changing them, leave
  `env` out of the template's `overrides.allowedFields`.
- **A derived image** without sudo, or built to run as a non-root user:
  the published images start as root, so `runAsNonRoot` cannot simply be
  set on the template.
- **Network egress.** By default the namespace
  [NetworkPolicy](placement.md#what-desktops-can-reach-the-waas-default-ingress-policy)
  lets a desktop reach the internet but not the cluster. Setting
  `operator.desktopEgress.allowInternet: false` plus `extraAllowedCIDRs`
  closes the exfiltration path a denied download leaves open (it needs a
  CNI that enforces egress policies).

## Data plane in short

The browser renders the Selkies client in an iframe, and wwt
reverse-proxies everything under `/p/selkies/{sessionID}/` to the
selkies entry's `port` (3000 by default), like the other annex protocols.
The iframe is served on
[`desktops.host`](../installation/configuration.md#desktops-host), or on the
portal's hostname with `desktops.allowSharedOrigin`.

- The platform injects the generated Basic credentials upstream; neither
  the platform cookie nor the connection token is ever forwarded.
- The connection token is exchanged for a session-scoped **cookie**
  first, then the client loads without a token in its URL.
- Selkies' `Set-Cookie`, `Service-Worker-Allowed` and `WWW-Authenticate`
  headers are dropped on the way back, and service workers are refused.
- **WebSocket only**: Selkies' WebRTC mode needs UDP or a TURN relay to
  the pod, which the platform does not carry.
- While a WebSocket is open, wwt reports the session every 10 s; it ends
  30 s after the last report, as for KasmVNC.

## Not verified

Verified on a dev cluster with `lscr.io/linuxserver/webtop:ubuntu-xfce`:
the desktop renders through the portal over HTTPS and the settings above
read back as described. **Not verified**: audio and microphone end to
end, printing, WebRTC (not carried), and the image's `HARDEN_*` /
`DISABLE_*` switches.
