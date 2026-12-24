---
sidebar_position: 3
title: Templates and protocols
description: How a WorkspaceTemplate shapes the desktop — workload kind, VNC/KasmVNC on Linux and RDP on Windows, credentials, user overrides.
---

# Templates and protocols

A [`WorkspaceTemplate`](../reference/crds/workspacetemplate) is the
admin-authored shape of a desktop. This page covers its three big
levers: the **workload**, the **protocols**, and the **overrides** a
workspace creator may apply.

## Workload

The template picks the workload kind and passes through the pod spec:

```yaml
spec:
  workload:
    kind: Deployment # Deployment (default) | StatefulSet | Pod
    securityContext: {} # container-level
    podSecurityContext: {} # pod-level
    volumes: []
    volumeMounts: []
    nodeSelector: {}
    tolerations: []
    serviceAccountName: ""
    sidecars: [] # extra containers, see below
    initContainers: []
```

- **Deployment** (default): 1 replica, `Recreate` strategy — the home
  PVC is RWO, two desktop pods must never overlap.
- **StatefulSet**: stable identity.
- **Pod**: legacy bare-pod behavior.

The home PVC mount, protocol ports and probes stay platform-managed and
cannot be overridden. Changing a template's workload kind never touches
running workspaces — the new kind applies at the next provisioning.

### Sidecars and init containers

A template may add its own containers to the desktop pod:
`workload.sidecars` run next to the desktop (after the operator's own,
such as the `kasmvnc-sidecar`), `workload.initContainers` run before it.
Both are plain Kubernetes containers, passed to the pod as written
(full example in [Example manifests](../guides/examples.md#workspacetemplate--sidecar-and-init-container)).

The admission webhook (and the REST API, as `400`s) refuses:

- a name that is not a DNS label, is used twice across both lists, or is
  reserved (`desktop`, `kasmvnc-sidecar`); a container without an image;
- a `volumeMounts` or `volumeDevices` entry naming a volume that is
  neither in `workload.volumes` nor `home` (the workspace's home
  volume); the same `mountPath` twice in one container;
- a `containerPort` the pod already holds (one network namespace): a
  protocol port, the audio port 4713 when `exposeAudioPort` is set, the
  kasmvnc sidecar's 4800 on a kasmvnc template, or a port of another
  sidecar; a `hostPort` used twice. An init container's ports are only
  checked when it is restartable (`restartPolicy: Always`), and only
  declared ports are known;
- a `containerPort` out of range, an invalid port name, or the same port
  name twice in one container;
- `restartPolicy` on a sidecar, or other than `Always` on an init
  container (a restartable container goes under `initContainers` with
  `restartPolicy: Always`); probes or `lifecycle` on an init container
  that runs to completion;
- a resource request above its limit;
- any of them on `os: windows` — not supported, a KubeVirt VM takes no
  extra containers.

These mirror the common cases Kubernetes itself refuses, not all of
them: a container Kubernetes rejects makes the workload update fail,
which also blocks the pause of the template's existing workspaces until
the template is fixed.

What the template author takes on:

- **Admin-only, never overridable.** No overridable field reaches them:
  workspace `env`, security-context and mount overrides apply to the
  desktop container only. A template volume is never private to a
  sidecar, though — a creator granted `volumes` can mount any
  `workload.volumes` entry in the desktop.
- **Literal env values are readable by every user.** The template's
  workload block, sidecar `env` included, is returned verbatim by
  `GET /api/v1/workspace-templates` to every user who can see the
  template. Never write a token as a literal `value`: use `valueFrom`
  (`secretKeyRef`).
- **Images are not gated by the catalog.** Only the desktop image is
  checked against `WorkspaceImage` entries and policy image rules; a
  sidecar or init image is not, and there is no `privileged`/`hostPath`
  denylist. The pod's node affinity and `imagePullSecrets` come from the
  desktop image's catalog entry alone, so a single-arch or
  private-registry sidecar image is your responsibility.
- **Failure is the workspace's.** An image that cannot be pulled, a
  failing init container or a crash-looping sidecar fails the whole
  workspace, with the container's reason in its status. A pod the
  [Pod Security level](placement.md#pod-security) refuses (a
  `privileged`, `hostPath` or `hostPort` sidecar under `baseline`) is
  not detected: the workspace
  [stays `Provisioning`](../troubleshooting.md#workspace-stuck-in-provisioning).
- **Quota.** Their limits count in the owner's policy `aggregate`, never
  in the desktop sizing bounds, and a policy can cap them on their own
  with `limits.perWorkspace.sidecars`; under such caps they must declare
  their limits — see [Sidecars cap](governance.md#sidecars-cap) for the
  weight formulas and the `[ResourcesOutOfBounds]` rules. That is checked per
  workspace (the policy depends on its owner), so the template itself is
  only **warned**: the webhook returns an admission warning naming the
  containers (shown by `kubectl apply`), and `POST`/`PUT
  /api/v1/workspace-templates` return the same text in a top-level
  `warnings` list.
- **Portal.** The template dialog's **Sidecars** section edits
  `sidecars` and `initContainers` (keeping the workload block's other
  keys and unknown container fields); it is disabled on Windows
  templates. The templates list shows a **footprint badge**: what runs
  next to the desktop for the workspace's whole life (sidecars,
  restartable init containers, the `kasmvnc-sidecar`), from their
  limits. Run-to-completion init containers are not counted, and no
  policy bound is compared. Warnings returned by a save are shown above
  the template list. The create dialog subtracts the same overhead
  (`sidecarOverhead` on the template) from the room left under the
  aggregate.
- Like any pod-spec change, an edit reaches a running workspace at its
  next boundary (resume or reload).

## Protocols

A template declares its connection protocols in guacd terms:

```yaml
spec:
  protocols:
    - name: vnc # vnc | kasmvnc (linux) · rdp (reserved for windows)
      port: 5901
      default: true # first entry wins if none is marked
      params: # locked guacd connection parameters
        color-depth: "24"
      userParams: [color-depth, cursor] # user-tunable at connect time
      credentialsSecretRef: my-creds # optional explicit credentials
```

Which protocols a template may declare follows its `os`:

- a **`linux`** template (a waas-workspace-images or `kasmweb/*` pod) declares
  `vnc` or `kasmvnc`. **`kasmvnc` is exclusive**: it bypasses guacd
  entirely, so a template declaring it may declare no other protocol;
- `rdp` is **reserved for `windows`** templates — KubeVirt VMs, which
  are **Not Implemented Yet**. The schema already knows the value, but
  there is no Windows workspace to write an `os: windows` template for
  today.

The admission webhook denies `rdp` on a linux template (and `kasmvnc`
on a windows one) — see [Troubleshooting](../troubleshooting#template-denied-rdp-on-a-linux-template-or-ssh-anywhere-in-cluster)
for the exact messages.

:::note Looking for SSH?
`ssh` is **not an in-cluster protocol**: a `WorkspaceTemplate` cannot
declare it. It is still very much part of WaaS — for
[remote workspaces](../guides/remote-workspaces), where an off-cluster
machine you register is reached over `ssh`, `vnc` or `rdp` through the
same guacd chain.
:::

:::warning KasmVNC is experimental
The `kasmvnc` protocol is at an **experimental** stage. It may change
incompatibly or be **removed at any time**, without a deprecation
cycle. Don't build production templates on it — prefer `vnc`.
:::

- `protocols` is **required** with at least one entry: nothing is
  synthesized, and there is no template-level `port` (each entry carries
  its own).
- Every `params` key is validated at admission against the platform's
  parameter registry: unknown names and platform-owned parameters
  (credentials, gateways, `enable-sftp`, recording, …) are rejected for
  every caller, kubectl included.
- The workspace Service exposes the declared port and
  `status.protocols` reports the effective entry. At connect time users
  may tune the parameter names delegated by `userParams` (entries are
  exact names or whole categories like `cat:audio`).

### Which protocol should a Linux template use?

**VNC** — it is the only protocol a
[waas-workspace-images](../images/index.md) desktop serves (no xrdp, no sshd in
those images since 3.0.0). `kasmvnc` is for the official `kasmweb/*`
images and their native web client, under the experimental caveat
above. See the [protocol capability matrix](#protocol--feature-matrix)
below.

### Credentials

Desktop credentials never live in a CR. Three levels, in precedence
order:

1. **`credentialsSecretRef`** — explicit, always wins. Each protocol
   entry may name a Secret with the keys `username` and `password`
   (both optional). The api-server resolves it server-side when a
   session starts — the browser never sees the values. Ship it with
   External Secrets/Vault. On a linux template the same Secret
   typically also feeds the pod via env `valueFrom`
   (`WAAS_DESKTOP_PASSWORD`) so both sides agree. For the future
   windows templates (**Not Implemented Yet**) this is the only
   option: the operator injects nothing into a KubeVirt VM, so the
   `rdp` entry names the Secret holding the VM's own account. Env
   `valueFrom` is a **template-side** channel — workspace
   overrides only ever carry literal values (see
   [Creator overrides](#creator-overrides)).
2. **Generated per-workspace password** — the default for `vnc` and
   `kasmvnc` (linux only) when nothing explicit is provided: the
   operator generates a random password per workspace, stores it in a
   Secret next to the CR, wires it into the pod, and the api-server
   resolves the same Secret at connect time. Zero template
   configuration.
3. **Literal `WAAS_DESKTOP_PASSWORD` with `docker run`** — the
   standalone path for running a waas-workspace-images build outside the
   platform. Literal env passwords in a template are **not** read by
   the platform.

Rotation of generated credentials is create-only: delete the Secret and
roll the workload; the operator never rotates on its own.

Usernames default per protocol when no credentials Secret sets one:
`waas_user` for `vnc` (the fixed account of every WaaS image) and
`kasm_user` for `kasmvnc`. **`rdp` never defaults** — a Windows VM has
no such account — so a windows template (**Not Implemented Yet**)
whose `rdp` entry names no Secret is refused at connect time with an
error saying so. A template whose image uses another account overrides
these defaults with `spec.imageProfile.user` (next section).

### Image profile

`spec.imageProfile` is an optional block for an image that departs from
what the protocols assume (`kasmweb/*` images for `kasmvnc`,
waas-workspace-images for `vnc`). Three fields, each optional:

```yaml
spec:
  imageProfile:
    user: kasm-admin # replaces the protocol's default username
    uid: 1500 # kasmvnc only: the sidecar's fallback uid
    gid: 1500 # kasmvnc only: the sidecar's fallback gid
```

- **`user`** replaces the default username of the protocol a connection
  resolves to, when that protocol has one (`vnc`: `waas_user`;
  `kasmvnc`: `kasm_user`). On `kasmvnc` it is KasmVNC's HTTP Basic user,
  which the gateway (wwt) injects — not a unix account. **WaaS does not
  create that account**: wwt sends this name with the generated
  password, so the image must already register the user with that
  password. A name the image does not know gives a **401** on every
  connection. A credentials Secret's `username` still wins, and a remote
  workspace is never affected. It must be 1 to 64 printable characters
  without whitespace or `:` (it travels in a Basic `user:password`
  pair); a template where no protocol has a default user (`rdp` only) is
  refused.
- **`uid` / `gid`** (1 to 2147483647) replace only the
  [`kasmvnc-sidecar`](kasmvnc.md#the-kasmvnc-sidecar) container's
  `1000`/`1000` fallback identity. Precedence, highest first: the
  desktop container's `securityContext.runAsUser`/`runAsGroup`, then the
  pod's `podSecurityContext` ones (in each, a workspace override
  replaces the template's whole struct), then `imageProfile`, then
  `1000`/`1000`; uid and gid resolve independently. They are **never** set on the
  desktop container or the pod: the image's own `USER` still decides
  who the desktop runs as, so state what the image actually does
  (otherwise uploads land under the wrong owner and the sidecar's audio
  socket is unreachable). Only the kasmvnc sidecar reads them, so a
  template without a `kasmvnc` entry that sets them is refused.

A changed `uid`/`gid` rolls kasmvnc workspaces at their next resume or reload; a
changed `user` only affects the next connection. The home path is not
part of the profile: it is `homeVolume.mountPath`.

## KasmVNC configuration

Two settings on the `kasmvnc` protocol entry shape a `kasmvnc` desktop;
a `config` or `options` on a protocol that reads none is refused. For
what a session offers (Files, audio…) see [KasmVNC sessions](kasmvnc.md).

- **`protocols[].config`** is the raw user-level KasmVNC YAML. KasmVNC
  merges it over the image's own defaults, so a partial file inherits
  every key it leaves out. The admin template editor edits it in three
  tabs over the same text: **Essentials** (everyday controls such as
  resolution, frame rate, image quality, inactivity disconnect),
  **Advanced** (every option the image documents, searchable) and
  **YAML**. The option list is read from the image itself, so it
  follows the image version; only keys you set explicitly are written.
  Editing in the structured tabs re-serializes the YAML, which drops
  comments typed in the YAML tab.
- **`protocols[].options.showSidebar: "true"`** (a quoted string; or
  **Show the KasmVNC sidebar** in the editor's Protocols tab) shows KasmVNC's own control bar in the
  session. It is presentation only: it grants no clipboard, file, audio
  or microphone access and changes no policy.

:::note
Upgrading from 0.7.x? These settings moved from `spec.kasmvncConfig` and
`spec.kasmvncShowSidebar`: see [Upgrading to 0.8](../installation/upgrade-0.8.md).
:::

:::warning Keys the template may not set
- The keys the **policy** owns — the clipboard DLP keys and the
  watermark — are refused in `config` (webhook and API; the editor
  flags them with a **Remove** action, and the API refuses the save while
  they are set). Set clipboard and watermark in the
  [policy](governance.md) instead.
- A key the image does not support stops KasmVNC from starting, so the
  editor warns about it; the save is not blocked, but the workspace
  would not start.
- The `KASM_SVC_*` environment variables and `PULSE_SERVER` (which points
  audio at the sidecar) are operator-owned and refused in template `env`.
  A workspace override setting them is not refused, but the operator
  overwrites it.
:::

## Creator overrides

The template decides what workspace creators may deviate:

```yaml
spec:
  overrides:
    allowedFields:
      [
        env,
        resources,
        protocol,
        protocolParams,
        securityContext,
        podSecurityContext,
        volumes,
        nodeSelector,
        tolerations,
        schedule,
        placement,
        metadata,
      ]
    owner: alice # this platform user may override anything (template-side)
```

`protocol` is still an accepted value but has nothing left to choose:
a template declares a single protocol (`vnc` or `kasmvnc` on linux).
`protocolParams` is the override that matters at connect time.

Merge semantics: env/volumes/mounts merge by name (workspace wins),
nodeSelector merges key-wise, tolerations append, security contexts
replace. Metadata (`labels`/`annotations`) merges **under** the
template's workload metadata — platform and template keys always win,
reserved domains are rejected. A schedule override replaces the
template's schedule wholesale.

On top of the template's list, the user's
[**policy**](governance#override-restriction) may restrict further —
the effective allow-list is the **intersection** of both. Enforcement
is server-side (admission webhook + a reconciler re-check), and every
applied override is audited (field and env var _names_, never values).

:::note Overrides carry literal values, not Secret references
An override `env` entry may set only a **literal `value`**. `valueFrom`
sources — `secretKeyRef`, `configMapKeyRef`, `fieldRef`,
`resourceFieldRef` — are **rejected** in a workspace override (by the
same admission webhook that enforces the allow-list, and stripped again
by the operator when the workload is rendered). Wiring a Secret into a
desktop is a **template** decision: the admin who authors the template
references it through env `valueFrom` or
[`credentialsSecretRef`](#credentials), both resolved against the
workspace's own namespace. Through `env`, therefore, a workspace creator
tunes values and never references Secrets.

This holds for `env` only. A delegated `volumes` override reaches
Secrets directly, by mounting them — see [what delegating that right
grants](../accepted-limitations#before-you-delegate-these-rights-admins).
:::

:::warning
Allow-listing `volumes` lets users mount arbitrary volume sources —
including `hostPath`. Only enable it on templates aimed at trusted
groups.
:::

In the portal, users who hold override rights see an **Advanced
(template overrides)** panel in the creation dialog; everyone else
never sees it. The panel mirrors the webhook's decision — it never
replaces it. Part of the set is also editable **after** creation, from
the workspace's settings tab: env, nodeSelector, tolerations,
resources, metadata and schedule (applied by rollout — clearing one
falls back to the template). Security contexts and volumes stay
creation-time-only — see
[Accepted limitations](../accepted-limitations).

## Protocol × feature matrix

The in-cluster connection paths: VNC to a linux pod, brokered by guacd;
KasmVNC, reverse-proxied by wwt; and — once Windows workspaces exist
(**Not Implemented Yet**) — RDP to a KubeVirt VM through guacd.

| Feature            | VNC (linux pod)                         | RDP (windows VM — Not Implemented Yet)                                                                | KasmVNC (experimental) |
| ------------------ | --------------------------------------- | ----------------------------------------------------------------------------------------------------- | ---------------------- |
| Audio playback     | ✅ (`enable-audio` + `exposeAudioPort`); policy `audio.playback` **not** applied | ⚙️ guacd's RDP audio channel, on unless `disable-audio` is set; policy `audio.playback` **not** applied; no `exposeAudioPort`, PulseAudio is a WaaS-image thing | ✅ policy-gated (`audio.playback`), session-menu toggle |
| Microphone         | ❌                                      | ⚙️ `enable-audio-input` exists but the web client has no capture wiring — inert, and not gated by policy `audio.microphone` either | ✅ policy-gated (`audio.microphone`), session-menu toggle (the browser needs HTTPS) |
| Governed clipboard | ✅ live                                 | ✅ by design, text only (same filter) — not verified in a live session                                | ✅ container-side      |
| Persistent home    | ✅                                      | ✅                                                                                                    | ✅                     |
| File transfer      | 🚫 platform-blocked                     | 🚫                                                                                                    | ✅ policy-gated (`fileTransfer`), session-menu Files: list, download, upload into `~/Uploads` |
| Printing           | ❌                                      | ❌                                                                                                    | ⚙️ policy-gated, follows `download` |
| Watermark          | ❌                                      | ❌                                                                                                    | ✅ policy `watermark` text |
| Session recording  | 🚫 platform-blocked                     | 🚫                                                                                                    | ❌                     |
| Keyboard layout    | N/A (direct keysyms)                    | ✅ `server-layout`, auto-detected from the browser locale                                             | N/A                    |
| Key remapping      | ✅ user preference                      | ✅ same                                                                                               | ❌ guacd protocols only |
| Dynamic resize     | ✅                                      | ❌ no pod to resize in; guacd-native `resize-method` is the only candidate, unverified                | ✅ native              |
| Full screen        | ✅ + Keyboard Lock (Chromium only)      | ✅                                                                                                    | ✅ + Keyboard Lock     |
| Retry / reconnect  | ✅ Retry opens a fresh connection       | ✅                                                                                                    | ✅ client auto-reconnect, then Retry |

Legend: ✅ supported · ⚙️ advanced/YAML only · 🚫 deliberately blocked
for everyone (on guacd protocols, until the feature ships with its own
policy gate) · ❌ absent · N/A not applicable.

:::caution The RDP column is design, not a verified session
Windows workspaces are **Not Implemented Yet**. The column describes
what guacd will do against a KubeVirt VM's own RDP server; none of it
has been exercised in a live session, so read it as the intended
behavior, not as something you can set up today.
:::

Server-side **audio** needs two things: the `enable-audio` session
parameter and `exposeAudioPort: true` on the `vnc` protocol entry —
that opens PulseAudio's port 4713 on the container and Service
(cluster-internal only). Without the port, sessions degrade silently:
video OK, no sound.

[Remote workspaces](../guides/remote-workspaces) run every guacd
protocol — `vnc`, `rdp` and `ssh` — with the same clipboard filter;
`kasmvnc` is refused there.

## Portal comfort features

Shipped alongside templates and worth knowing about: **split view**
(1–3 desktops side by side with draggable dividers), **folders** to
group workspaces, per-user **connection-parameter preferences**
(re-validated server-side at every connect), and light/dark **theme**.

Two more worth knowing, both on the Linux protocols' desktop session:

- **Key remapping** — a per-user preference (source key → sent key,
  for instance `Meta_L` → `Alt_L`), at most 64 rules, edited in the
  profile page and in the session menu. It applies to the guacd
  sessions (`vnc`, and `ssh`/`rdp` on remote workspaces), **not** to
  KasmVNC. An edit applies on the next keystroke, no reconnect. It only
  fires when the key actually reaches the page: OS-reserved shortcuts
  such as Alt+Tab never do without the Keyboard Lock below.
- **Keyboard Lock** — in fullscreen, Chromium-based browsers can hand
  the page keys the OS would otherwise keep (Meta/Win, Alt+Tab,
  Cmd+Tab; Win+L and Ctrl+Alt+Del stay out of reach). It is held when
  fullscreen is entered from the session menu's button (or the KasmVNC
  control bar's, if the template shows it), not with F11, and not in
  split view.

User preferences, including the key-remap rules, are **synced across
tabs**: a change in another tab of the same browser arrives at once,
from another browser or device when the tab becomes visible again.

![Placeholder — template picker with icons in the creation dialog](/img/placeholders/template-picker.png)
