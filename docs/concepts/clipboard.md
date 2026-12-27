---
title: Clipboard
description: How the clipboard grant is resolved and enforced per protocol, what each browser allows, and what to expect.
---

# Clipboard

The [`WorkspacePolicy`](governance.md#clipboard-policy) is the only
authority over the clipboard: `spec.clipboard.copyFromWorkspace` and
`pasteToWorkspace`, each allowed when absent. A template can restrict a
direction further, never open one the policy closes. What enforces the
decision depends on the protocol.

## Two mechanisms

| | guacd protocols (`vnc`, `rdp`, and `ssh` on [remote workspaces](../guides/remote-workspaces.md)) | `kasmvnc` |
|---|---|---|
| Whose policy | the **connecting** user's | the workspace **owner's** |
| When it is resolved | at every connection | when the operator reconciles the workspace |
| Template levers | `params` and `userParams` (`disable-copy`, `disable-paste`) | none |
| Enforced by | the wwt proxy, on the connection's clipboard streams | KasmVNC itself, inside the container |
| Live toggles in the session menu | yes, within the grant | no: the menu shows the enforced state read-only |

A resolution failure (no policy matches, unknown user, template that
cannot be read) fails closed on both sides: the session opens, the
clipboard is off in both directions. The same applies on the guacd
protocols when the template no longer offers the running protocol, until
the workspace is reconciled (see
[Ignored at connect](templates-and-protocols.md#ignored-at-connect)).

### guacd protocols

At each connection, for each direction:

1. Start from the connecting user's policy grant.
2. Take the session's `disable-copy` / `disable-paste` value: the
   user's own value from the connection-settings dialog when the
   template delegates that name in `userParams` and both the template
   and the policy allow the `protocolParams` override (admins and the
   template `owner` have
   [bypasses](templates-and-protocols.md#what-userparams-delegates));
   otherwise the template's `params` value; otherwise nothing. A user
   value that is not allowed is
   [ignored](templates-and-protocols.md#ignored-at-connect), even a
   restrictive one.
3. The direction stays open only if the policy grants it **and** that
   value is not `true`. A malformed value closes it too.

The resulting grant travels in the signed connection token, and the
proxy enforces it: a refused copy stream never reaches the browser, a
refused paste stream is answered with an error.

`params` and `userParams` are **not mutually exclusive**. A name in
both gets a default from `params` that the user may change for their
session. To lock a direction for everyone, set it in `params` and leave
the name out of `userParams`. Since a value can only close a direction,
a user can never reopen what the policy or the template closed.

### KasmVNC

The operator resolves the **owner's** policy and writes it into the
workspace's `kasmvnc.yaml`, after the template's own
[`config`](templates-and-protocols.md#kasmvnc-configuration), so it
always wins:
`data_loss_prevention.clipboard.server_to_client.enabled` (copy),
`data_loss_prevention.clipboard.client_to_server.enabled` (paste), and
`runtime_configuration.allow_client_to_override_kasm_server_settings: false`,
so the KasmVNC client cannot reopen what the server closed. The other
runtime override settings are forced with it, see
[Locked-down options](kasmvnc.md#locked-down-options). A policy
change reaches a running workspace at its next resume or reload. The
policy's [size limits](#size-limits) are written into the same file.

Template `params` and `userParams` play no part: `disable-copy` and
`disable-paste` do not exist for `kasmvnc`, and a template naming them
in a `kasmvnc` entry's `params` or `userParams` is **refused at
admission**. The clipboard of a KasmVNC workspace can therefore never
be delegated to its user, even partially.

The session menu is driven by the **connecting** user's policy. Its
manual exchange (below) sends text only when that user may paste and
accepts text only when they may copy, and the container's DLP applies
on top of it: the stricter of the two wins. KasmVNC's own seamless
clipboard bypasses the menu and is bounded by the container DLP alone.

:::note Someone else's KasmVNC workspace
Someone connecting to another user's KasmVNC workspace gets the **owner's**
policy, enforced by the container, while their session menu shows
**their own**. The two can differ. The container is configured from
the owner's policy, so the menu can be more optimistic than what works,
never the reverse — within the limits of a
[soft control](kasmvnc.md#what-is-enforced-and-what-is-only-soft): an
occupant who restarts KasmVNC with their own configuration escapes it.
:::

## Size limits (KasmVNC only) {#size-limits}

A policy can cap how much one transfer carries, per direction:

```yaml
spec:
  clipboard:
    maxCopyBytes: 1048576 # copy FROM the workspace, in bytes
    maxPasteBytes: 1048576 # paste INTO the workspace, in bytes
```

- From `1` to `2147483647` bytes; absent means no limit.
- The limit applies to **each format** of a transfer (plain text, HTML,
  an image), not to their total. A format over the limit is dropped
  whole, never truncated.
- An oversized paste leaves the session clipboard **empty**.
- Only `kasmvnc` applies them. On `vnc`, `rdp`, `ssh` and Selkies the
  limits are **not enforced**: any size passes in an allowed direction.
- Like the rest of the KasmVNC clipboard rules, this is the **owner's**
  policy, applied at the workspace's next resume or reload, and a
  [soft control](kasmvnc.md#what-is-enforced-and-what-is-only-soft).

## What the browser allows

On the guacd protocols the portal relays the clipboard between the
desktop and your browser. How much it can do on its own depends on the
browser and on HTTPS:

| Context | Copy (desktop → local) | Paste (local → desktop) |
|---|---|---|
| HTTPS + Chromium | automatic | automatic when the window gets focus (the browser asks for permission) |
| HTTPS + Firefox | automatic | manual exchange |
| Plain HTTP | manual exchange | manual exchange |

Ctrl+V inside the desktop does not paste your local clipboard by itself:
the desktop receives the keystroke, not the browser's paste. Only text
is relayed, never files or images.

**Manual exchange**: press **Ctrl+Alt+M** to open the session menu,
then **Clipboard → Manual exchange**. It shows the last text received
from the desktop and lets you send a text to it. It works in every
browser, on HTTP and on KasmVNC, and is the way to check the clipboard
independently of browser permissions.

## Per protocol

- **VNC** (Linux pods): both directions work; the desktop's VNC server
  handles the clipboard natively.
- **RDP**: guacd's clipboard channel against the machine's RDP server,
  **text only**. Same policy and filter as VNC.
- **SSH** ([remote workspaces](../guides/remote-workspaces.md) only):
  guacd renders the terminal and has its own terminal clipboard; both
  directions go through the same filter and the same rules.
- **KasmVNC**: no proxy filter. The KasmVNC client's seamless clipboard
  works inside the session, bounded by the container DLP; the manual
  exchange goes through the client, gated by the session menu as above.
- **Selkies**: no proxy filter either. The operator bakes the **owner's**
  grant into `SELKIES_ENABLE_CLIPBOARD` at reconcile (`true`, `in`,
  `out` or `false`) and Selkies enforces it server-side. See
  [Selkies sessions](selkies.md#what-a-session-offers-and-who-controls-it).

## Expected behavior

On the guacd protocols, whatever the protocol:

| Direction | Policy allows | Policy denies |
|---|---|---|
| Copy from the workspace | text copied on the desktop arrives (automatically or in the manual exchange) | the stream is dropped; the toggle is greyed out with a lock |
| Paste to the workspace | the text is pushed on focus (or sent from the manual exchange) and the desktop app pastes it | the stream is refused; the toggle is greyed out with a lock |
| Session-menu toggle off, then on | turns the direction off, then back on, live | stays off: the menu shows the state actually enforced |

A greyed-out direction names what closed it: "Denied by your policy",
or "Disabled by your connection settings" when a `disable-copy` /
`disable-paste` parameter did. When both apply, the policy is named.
