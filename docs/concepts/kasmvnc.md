---
sidebar_position: 8
title: KasmVNC sessions
description: What a KasmVNC session gives users — Files, audio, quality presets, reconnection — and how the kasmvnc-sidecar and the policy fields behind it fit together.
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

A session is served under `/p/kasmvnc/<session>/`; the home directory
defaults to `/home/kasm-user` (the `kasmweb/*` images' home). The
platform authenticates to KasmVNC as the HTTP Basic user `kasm_user`
with the generated password; an image registering another user names it
in the template's [`imageProfile.user`](templates-and-protocols.md#image-profile),
which is the user wwt injects (the image must already know it). Upgrading from 0.7.x?
See [Upgrading to 0.8](../installation/upgrade-0.8.md).

## What users get

Everything below lives in the **session menu**. A section only shows
when the user's policy grants it.

| Feature | What it does | Granted by |
|---|---|---|
| **Files** | Browse the home directory, download files, upload into `~/Uploads` | `fileTransfer.download` / `fileTransfer.upload` |
| **Audio** | *Workspace sound* (playback) and *Microphone* toggles | `audio.playback` / `audio.microphone` |
| **Quality** | Image-quality presets (low, medium, high, lossless), applied live and kept across reconnects | always available |
| **Clipboard** | Manual exchange panel | `clipboard` |

The policy fields are documented once, in
[Governance](governance.md#file-transfer-audio-and-watermark).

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

The upload cap is a chart value, see
[Configuration](../installation/configuration.md#kasmvnc-uploads).

### Audio

- **Playback** streams the workspace's sound to the browser.
- **Microphone** sends the browser's microphone into the workspace, one
  writer at a time. The browser only allows capture on a secure context,
  so the microphone needs **HTTPS**; a plain-HTTP deployment (a local
  dev setup, for instance) has none.

Neither is a feature of the KasmVNC images themselves: the sidecar
below provides both.

### Staying connected

- **Idle timeout**: the client disconnects after **20 minutes without
  keyboard or mouse input**, and the pane says so. This is the client's
  own default and it is not configurable from the portal. The template's
  server-side inactivity disconnect (one of the
  [Essentials](templates-and-protocols.md)) is a separate setting; the
  client's 20 minutes applies on top of it.
- **Lost connection**: the client reconnects by itself (a few retries,
  seconds apart). The platform keeps the session open for a **30 s
  reconnect grace** after the last stream drops, so a network blip does
  not end it.
- **Retry** appears once the client gives up (idle timeout, retries
  exhausted, session ended). It opens a **fresh session**; the desktop
  itself, and anything running in it, is still there.
- The portal refreshes the session cookie in the background for as long
  as the tab is open, so reconnects keep authenticating past the
  connection token's lifetime. A tab that stopped refreshing (closed,
  frozen) fails its reconnect once the token has expired, and Retry is
  the way back.

## The kasmvnc-sidecar

Files and audio are not built into KasmVNC. The operator adds an extra
container, **`kasmvnc-sidecar`**, to every kasmvnc workload. It mounts
the same home volume and hosts the file routes and a PulseAudio daemon
the desktop plays into. The portal never talks to it directly: every
request goes through the platform proxy, which checks the user's grant
first.

```mermaid
flowchart LR
    B[Browser<br/>session menu] --> W[wwt proxy<br/><i>checks the grant</i>]
    W --> D[Desktop container<br/>KasmVNC]
    W --> S[kasmvnc-sidecar<br/>files · audio]
    S --- H[(Home volume)]
    D --- H
```

- **Image**: `<image.registry>/kasmvnc-sidecar:<tag>`, the same tag as
  the other components.
- **Resources**: requests `20m` CPU / `32Mi` memory, limits `500m` CPU /
  `128Mi` memory. Not a chart value.
- **Quotas**: its limits count toward the policy's `limits.aggregate`
  and the namespace ResourceQuota, but not toward `perWorkspace` or the
  image's min/max. See
  [Governance](governance.md#sidecar-and-resource-limits).
- **Switch**: `operator.kasmvncSidecar.enabled: false` removes it. The
  Files section then answers 503 and audio reads "not available" (the
  portal text suggests restarting the workspace, which only helps while
  the sidecar is enabled). A
  kasmvnc template whose desktop has no `VNC_PW` env gets no sidecar
  either.
- **Identity**: it runs as the desktop's uid/gid when the security
  contexts set them, else as the template's `imageProfile.uid`/`gid`,
  else `1000`/`1000` (see
  [Image profile](templates-and-protocols.md#image-profile)).
- **Rollout**: the sidecar is part of the pod template, so it reaches an
  already-running kasmvnc workspace at its next scale-up (pause and
  resume, or a reload). Until then the workspace shows as drifted and
  Files says file transfer is not available yet. This is not a one-off:
  every platform release changes the sidecar's image tag, and a
  `maxUploadSize` change edits its env, so either one shows running
  kasmvnc workspaces as drifted again until their next scale-up.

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

Clipboard rules and the KasmVNC configuration (including which keys the
policy owns) are covered in
[Templates and protocols](templates-and-protocols.md#kasmvnc-configuration).
