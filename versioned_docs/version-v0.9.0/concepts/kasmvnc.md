---
sidebar_position: 8
title: KasmVNC sessions
description: What a KasmVNC session gives users — Files, audio, reconnection — and how the waas-agent and the policy fields behind it fit together.
---

# KasmVNC sessions

:::warning KasmVNC is experimental
The `kasmvnc` protocol is at an **experimental** stage. It may change
incompatibly or be **removed at any time**, without a deprecation
cycle. Don't build production templates on it — prefer `vnc`.
:::

A `kasmvnc` template serves an official `kasmweb/*` image through its
native web client, reverse-proxied by the platform (see
[Templates and protocols](templates-and-protocols.md) for the protocol
itself). This page covers what such a session offers on top of the
desktop, who controls each feature, and what the admin has to know.

A session is served under `/p/kasmvnc/<session>/`, and its files and audio
under `/p/agent/<session>/`; the home directory
defaults to `/home/kasm-user` (the `kasmweb/*` images' home). The
platform authenticates to KasmVNC as the HTTP Basic user `kasm_user`
with the generated password; an image registering another user names it
in the template's [`imageProfile.user`](templates-and-protocols.md#image-profile),
which is the user wwt injects (the image must already know it). Upgrading from 0.7.x?
See [Upgrading to 0.8](../installation/upgrade-0.8.md).

:::danger A hostname of their own, or an accepted risk
KasmVNC sessions need
[a hostname of their own](../installation/configuration.md#desktops-host)
for the desktops, or an explicit opt-in to the portal's. With the opt-in, a
desktop is [not isolated from your portal session](../accepted-limitations.md#desktop-origin):
administrators, open it from a non-admin account.
:::

## What users get

Everything below lives in the **session menu**. A section only shows
when the user's policy grants it.

| Feature | What it does | Granted by |
|---|---|---|
| **Files** | Browse the home directory, download files, upload into `~/Uploads` | `fileTransfer.download` / `fileTransfer.upload` |
| **Audio** | *Workspace sound* (playback) and *Microphone* toggles | `audio.playback` / `audio.microphone` |
| **Clipboard** | Manual exchange panel (see [Clipboard](clipboard.md#kasmvnc)) | `clipboard` |

The policy fields are documented once, in
[Governance](governance.md#file-transfer-audio-and-watermark).

A template can also let users set a few display and keyboard settings of
their own desktop, outside the session menu:
[User settings](templates-and-protocols.md#kasmvnc-user-settings).

### Files

The section lists the home directory with a breadcrumb. A direction the
policy does not grant is simply unavailable (downloads show locked, no
upload button); with neither direction granted the whole section is
hidden.

- **Download** serves the file as a plain attachment. Only regular files
  can be downloaded.
- **Upload** takes several files at once into `~/Uploads` (created if
  missing). An upload **never overwrites**: a name already taken becomes
  `report (1).pdf`, `report (2).pdf`… There is no delete, rename or move.
- A request above the size cap is refused with **413** and no partial
  file is left behind. A full home volume, or a multi-file upload that
  fails midway, reads "Could not reach the workspace files" in the
  portal. Files already stored stay in `~/Uploads`.
- Directories mounted under the home by the template's `volumes`
  passthrough are not mirrored: the listing shows them empty, and an
  upload into one lands on the home volume, hidden behind the mount in
  the desktop.

The size cap applies to one upload request, all its files together: the
smaller of the template's `agent.files.maxUploadSize` (see
[Configuring the agent](#configuring-the-agent)) and the connecting user's
policy [`fileTransfer.maxUploadBytes`](governance.md#file-transfer-audio-and-watermark).
The request is slightly larger than its files, so a file of exactly the
limit is refused. The Files section shows the limit. Your ingress must
accept bodies of the template's size, see
[Configuration](../installation/configuration.md#kasmvnc-uploads).

### Audio

- **Playback** streams the workspace's sound to the browser.
- **Bell.** *Workspace sound* also governs the desktop's bell (a
  terminal's beep): it is silent while the switch is off, and in a
  session that has no right to sound.
- **Microphone** sends the browser's microphone into the workspace, one
  writer at a time. The browser only allows capture on a secure context,
  so the microphone needs **HTTPS**; a plain-HTTP deployment (a local
  dev setup, for instance) has none.
- **Reconnecting** keeps both on, except that the microphone stays off after
  an unplanned disconnection. Reloading or leaving the page turns both off.

Neither is a feature of the KasmVNC images themselves: the sidecar
below provides both.

### Staying connected

- **Idle timeout**: there is none by default. The portal disables the
  client's own 20-minute cut; a session ends for inactivity only if the
  policy sets
  [`idleDisconnectAfter`](workspace-lifecycle.md#idle-disconnect). The
  template's server-side inactivity disconnect (one of the
  [Essentials](templates-and-protocols.md)) is a separate setting and
  still applies when set.
- **Lost connection**: the client does **not** reconnect by itself. The
  pane shows disconnected with **Retry**: click it once the network is
  back. The platform ends the session **30 s** (the reconnect grace) after
  its last stream drops.
- **Retry** also appears after an idle disconnect, or when another
  connection took the desktop. It opens a **fresh session**; the desktop
  itself, and anything running in it, is still there.
- The portal refreshes the session cookie in the background for as long
  as the tab is open, so an open desktop keeps authenticating past the
  connection token's lifetime.

### One connection per desktop {#one-connection}

A KasmVNC desktop accepts **one live connection at a time, and the last
one wins**. Opening it in another tab, pane, browser or device
disconnects the older window, which shows disconnected
with **Retry** and a hint that the desktop may be open elsewhere. Retry
takes the desktop back.

- **No sharing for now**: two people cannot watch or use the same desktop
  at once.
- KasmVNC's own dual screen (the extra screen window) still works: it does
  not count as a second connection.

## The waas-agent

Files and audio are not built into KasmVNC. The operator adds an extra
container, the **`waas-agent`** sidecar, to a kasmvnc workload, unless its
template turns it off. It mounts
the same home volume and hosts the file routes and a PulseAudio daemon
the desktop plays into. The portal never talks to it directly: every
request goes through the platform proxy, which checks the user's grant
first.

The same sidecar can also serve files (not audio) to `vnc` desktops,
opt-in per template: see
[File transfer on vnc](templates-and-protocols.md#vnc-files).

```mermaid
flowchart LR
    B[Browser<br/>session menu] --> W[wwt proxy<br/><i>checks the grant</i>]
    W --> D[Desktop container<br/>KasmVNC]
    W --> S[waas-agent<br/>files · audio]
    S --- H[(Home volume)]
    D --- H
```

- **Image**: `<image.registry>/waas-agent:<tag>`, the same tag as
  the other components.
- **Configuration**: per template, on the kasmvnc protocol entry. See
  [Configuring the agent](#configuring-the-agent) below.
- **Quotas**: its limits count toward the policy's `limits.aggregate`
  and the namespace ResourceQuota, but not toward the desktop's
  `perWorkspace` cpu and memory or the image's min/max. Once the template
  sets `agent.resources`, they also count toward
  `limits.perWorkspace.sidecars`. See
  [Governance](governance.md#sidecar-and-resource-limits).
- **No `VNC_PW`, no agent**: a kasmvnc template whose desktop has no
  `VNC_PW` env gets no sidecar. The session menu then shows neither Files
  nor Audio.
- **Identity**: it runs as the desktop's uid/gid when the security
  contexts set them, else as the template's `imageProfile.uid`/`gid`,
  else `1000`/`1000` (see
  [Image profile](templates-and-protocols.md#image-profile)).
- **Rollout**: the sidecar is part of the pod template, so it reaches an
  already-running kasmvnc workspace at its next scale-up (pause and
  resume, or a reload). Until then the workspace shows as drifted, and a
  desktop running without the sidecar shows no Files and no Audio section.
  One started by 0.8 keeps its sidecar, under the former name
  `kasmvnc-sidecar`, files and audio included. This is not a one-off:
  every platform release changes the sidecar's image tag, and a change
  of the template's `agent` block edits the pod, so either one shows
  running kasmvnc workspaces as drifted again until their next scale-up.

### Configuring the agent {#configuring-the-agent}

The agent is configured on the template, in the `agent` block of the
protocol entry. Every field is optional; without the block the agent
runs with its defaults.

```yaml
apiVersion: waas.xorhub.io/v1alpha2
kind: WorkspaceTemplate
spec:
  protocols:
    - name: kasmvnc
      port: 6901
      agent:
        enabled: true # default; false = no agent on these workspaces
        resources: # merged key by key over the defaults
          limits:
            memory: 256Mi
        files:
          maxUploadSize: 1Gi # default; larger uploads answer 413
```

- **`enabled`**: `false` removes the agent from the template's
  workspaces: no container, no Service port. File transfer and audio
  are then unavailable **whatever the policy grants**, and the session
  menu no longer shows them. Printing is unaffected: it follows the
  policy's `fileTransfer.download` on the desktop itself.
- **`resources`**: defaults are requests `20m` CPU / `32Mi` memory and
  limits `500m` CPU / `128Mi` memory. Only the keys you set replace
  them, and only `cpu` and `memory` are accepted. A request above its
  limit is refused (set
  `limits.memory: 256Mi` before `requests.memory: 200Mi` can pass), and
  the cpu and memory limits must stay positive. Once you set
  `resources`, the agent's limits also count in the policy's
  [`limits.perWorkspace.sidecars`](governance.md#sidecars-cap).
- **`files.maxUploadSize`**: the largest upload the agent accepts, a
  Kubernetes quantity (`500Mi`, `5Gi`), `1Gi` by default. It is a whole
  number of bytes, at least `1Ki`: `500m`, half a byte, is refused. Your
  ingress
  or gateway must accept bodies of the same size: see
  [Upload size and the ingress](../installation/configuration.md#kasmvnc-uploads).
- The block is only valid on a protocol that has an agent: `kasmvnc`,
  and `vnc` on a Linux template, where the block itself
  [turns the agent on](templates-and-protocols.md#vnc-files). It is
  refused on `rdp`, `selkies` and Windows templates.

In the portal, the template dialog's **Protocols** tab shows these
settings in a **WaaS agent** block for a kasmvnc or vnc entry.

## Printing and watermark

Two more policy fields act on the desktop container itself.

- **Printing** is tied to `fileTransfer.download`: print-to-PDF then a
  browser download is the same kind of egress.
- **Watermark** is a text drawn over the desktop; its syntax is in
  [Governance](governance.md#file-transfer-audio-and-watermark).

Both are **soft controls**: they are rendered inside the user's own
container, which the user can reconfigure. They are a deterrent and a
guard against casual egress, not a hard guarantee.

:::warning Whose policy applies
Printing and the watermark come from the **workspace owner's** policy,
read by the operator at reconcile. Two users opening the same workspace
see the owner's watermark. A policy change reaches a running workspace at
its next scale-up.

`fileTransfer` and `audio` instead come from the **connecting user's**
policy, read when the session starts.
:::

Clipboard rules are covered in [Clipboard](clipboard.md#kasmvnc), the
KasmVNC configuration in
[Templates and protocols](templates-and-protocols.md#kasmvnc-configuration).

## Security notes for the admin

### What is enforced, and what is only soft

The platform proxy checks every Files and audio request against the
connecting user's grant, in front of a container the user cannot
modify: that is the governed path. Everything applied **inside** the
desktop container is soft, because the user owns the KasmVNC server
process there (same container, same uid) and can restart it with
another configuration or environment:

- **Clipboard DLP.** Denying clipboard in the owner's policy disables
  copy and paste inside KasmVNC itself, not only in the portal, through
  keys the operator stamps over the template's `config` (listed in
  [Clipboard](clipboard.md#kasmvnc)). The policy's
  [size limits](clipboard.md#size-limits) are applied the same way. The
  other clipboard keys (`allow_mimetypes`, `delay_between_operations`,
  `primary_clipboard_enabled`) stay the admin's to set in `config`. It holds against the browser client, not
  against an occupant who restarts the server with their own file.
- **Image side services.** The `kasmweb/*` images ship the Kasm
  platform's closed-source side services and start each one unless its
  `KASM_SVC_*` toggle is `0`. The platform proxies none of them, so the
  operator stamps all seven on the desktop container: `KASM_SVC_AUDIO`,
  `KASM_SVC_AUDIO_INPUT`, `KASM_SVC_UPLOADS`, `KASM_SVC_GAMEPAD`,
  `KASM_SVC_WEBCAM` and `KASM_SVC_SMARTCARD` to `"0"`, and
  `KASM_SVC_PRINTER` to `"1"` only when the owner's policy grants
  `download` (`"0"` otherwise). This is **default-off hardening**: fewer
  listeners and fewer closed-source binaries running by default. A user
  can still turn one back on from inside their own session.
- **Printing and the watermark**, as described above.
- **The locked-down options** below.

### Locked-down options {#locked-down-options}

WaaS refuses the KasmVNC settings that would undo the governance or
break the session. Like everything inside the desktop, this is a soft
control: it binds templates and workspace overrides, not a session user
who restarts Xvnc.

#### Keys WaaS forces

The operator controls these whatever the template's `config` says, and a
template setting any of them is refused:

| Key in `kasmvnc.yaml` | Value |
|---|---|
| `data_loss_prevention.clipboard.server_to_client.enabled` | the owner's policy |
| `data_loss_prevention.clipboard.client_to_server.enabled` | the owner's policy |
| `data_loss_prevention.clipboard.server_to_client.size` | the owner's policy `maxCopyBytes`; removed when unset (no limit) |
| `data_loss_prevention.clipboard.client_to_server.size` | the owner's policy `maxPasteBytes`; removed when unset (no limit) |
| `user_session.session_type` | `exclusive` ([one connection per desktop](#one-connection)) |
| `user_session.new_session_disconnects_existing_exclusive_session` | `true`: the last connection wins |
| `data_loss_prevention.watermark.text.template` | the owner's policy, only when it has a watermark |
| `data_loss_prevention.watermark.image` | never stamped, only refused: it conflicts with the text |
| `runtime_configuration.allow_client_to_override_kasm_server_settings` | `false` |
| `runtime_configuration.allow_override_standard_vnc_server_settings` | `true`, with the list below |
| `runtime_configuration.allow_override_list` | `[legacy.desktop_name]`: only the desktop's name may change at runtime |
| `server.allow_environment_variables_to_override_config_settings` | `false`, stamped only when the `config` sets it (KasmVNC older than 1.5 does not know the key) |

#### Refused keys

A template's `config` may not set these either:

| Key or value | Why |
|---|---|
| `data_loss_prevention.logging.level` other than `off` or `info` | verbose logs record keystrokes and clipboard content |
| `data_loss_prevention.watermark.tint`, `.location`, `.repeat_spacing`, `.text.font_size`, `.text.angle`, and `.text.font` other than `auto` | they can hide the policy watermark |
| `user_session.concurrent_connections_prompt` other than `false` | the desktop would refuse every connection, even the first; also removed from the rendered file |
| `network` (the whole section) | it can cut the platform proxy off the desktop, or expose the desktop elsewhere |
| `server.http.httpd_directory` | it replaces the files the desktop serves |
| `server.advanced.kasm_password_file` | it replaces the session's authentication |
| `server.auto_shutdown` | Xvnc would stop on its own |
| any key or string value containing `'` or `${` | it injects into the `vncserver` command line |

An unquoted `off` is accepted: the operator writes it back as `"off"`.

#### Refused environment variables

On a template with a `kasmvnc` entry, these are refused in the
template's `env` and in a workspace's `overrides.env`, administrators
included. The operator also leaves them out of the pod it builds.

| Variable | Why |
|---|---|
| `VNCOPTIONS`, `KASM_SVC_SEND_CUT_TEXT`, `KASM_SVC_ACCEPT_CUT_TEXT` | they pass raw options to Xvnc |
| `KVNC_*` | they replace `kasmvnc.yaml` keys |
| `HOME` | KasmVNC silently skips the `kasmvnc.yaml` it no longer finds |
| `DISPLAY`, `DRINODE`, `KASMVNC_HW3D`, `KASM_VNC_PATH`, `MAX_FRAME_RATE`, `NO_VNC_PORT`, `VNC_COL_DEPTH`, `VNC_RESOLUTION` | refused only when the value contains whitespace or `$(`, or comes from `valueFrom`: the image's startup script expands them unquoted |

The operator-stamped variables (the `KASM_SVC_*` toggles above and
`PULSE_SERVER`) are a separate case, see
[KasmVNC configuration](templates-and-protocols.md#kasmvnc-configuration).

Templates and workspaces stored before these rules are covered in the
[upgrade notes](../installation/index.md#kasmvnc-lockdown).

### KasmVNC's own `/api`

KasmVNC serves an HTTP API under `/api/…`, and the platform injects the
session's credentials on every proxied request, so the user's browser
reaches it.

- **`/api/downloads` and `/Downloads` are blocked** (403) whatever the
  policy: both serve files out of the session (the kasmweb images link
  `~/Downloads` under the web root). The path is normalized before
  matching, so case, dot and slash variants are blocked too. The Files
  section is the one file route.
- **Every other endpoint stays open, by choice**, including
  `get_screenshot` and the user-management ones such as `create_user`. A
  session is single-user and self-owned: a screenshot only shows users
  their own desktop, and an extra KasmVNC account changes nothing, since
  the platform proxy remains the only way in and always injects its own
  user. Blocking them would defend users against their own session.

This closes the HTTP routes only. A print job travels inside the
desktop stream, and the screen itself is an egress channel.

### Proxy to the desktop

The `kasmweb/*` images serve KasmVNC over TLS with a self-signed
certificate, so the platform proxy (wwt) connects to it **without
verifying the certificate**. The hop is pod-to-pod inside the cluster,
behind the workspace namespace's
[NetworkPolicy](placement.md#what-desktops-can-reach-the-waas-default-ingress-policy).
The hop to the waas-agent is plain HTTP, pod to pod. This is a
known limitation.

### Session tokens and the reconnect grace

A connection token lives `apiServer.connectionTokenTTL` (5 minutes by
default, see [Sizing knobs](../installation/configuration.md#sizing-knobs));
the portal re-sets the session cookie from a fresh token as described
under [Staying connected](#staying-connected).

While a desktop stream is open, wwt reports it to the api-server every
10 s; the api-server ends a session whose last report is older than the
[reconnect grace](#staying-connected). **Known limitation**: if wwt cannot reach the
api-server for longer than the grace, the session is ended while its
stream is still live, and the idle sweeper may then pause the workspace
under the user.

### Audio limits

- At most **4 playback connections** per workspace; one more is refused
  (429).
- **One microphone writer** at a time; a second is refused (409).
- The audio grants are checked when the connection opens. An open
  stream outlives a policy change until it closes.

### Pod shape

- **`/dev/shm`**: browsers in `kasmweb/*` images outgrow the container
  runtime's default, so every kasmvnc pod gets a 512Mi in-memory
  emptyDir (`kasmvnc-shm`) mounted at `/dev/shm`. It counts against the
  container's memory limit. A template whose `volumes` passthrough
  already mounts `/dev/shm` keeps its own and gets no second one.
- **Home**: `/home/kasm-user` by default, as noted at the top; an
  explicit `homeVolume.mountPath` wins.

### Catalog

The bootstrap `catalogs.kasm` entry (off by default) approves `docker.io/kasmweb` images
with `tagPolicy: tag`: its catalog is synced from the Kasm registry and
references each image by tag (the `catalogs.kasm.channel`, a moving tag,
plus the matching `1.19.0`-style release). Set
`tagPolicy: digest`, or pin `@sha256:…` per image, if you want
immutability. See
[What the chart bootstraps](../admin/bootstrap-governance.md#the-bootstrap-catalogs--what-approved-means-here).

### Licensing

KasmVNC is GPL-2.0. Running it, commercially included, carries no
obligation: the GPL restricts distribution, and WaaS neither
redistributes nor modifies the `kasmweb/*` images. The Kasm Workspaces
platform is proprietary: **never install a Kasm agent** in these
images. WaaS needs none (files and audio come from the waas-agent)
and the agent is what would fall under Kasm's license.
