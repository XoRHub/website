---
sidebar_position: 3
title: Templates and protocols
description: How a WorkspaceTemplate shapes the desktop — workload kind, VNC/KasmVNC/Selkies on Linux and RDP on Windows, credentials, user overrides.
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
such as the `waas-agent`), `workload.initContainers` run before it.
Both are plain Kubernetes containers, passed to the pod as written
(full example in [Example manifests](../guides/examples.md#workspacetemplate--sidecar-and-init-container)).

The admission webhook (and the REST API, as `400`s) refuses:

- a name that is not a DNS label, is used twice across both lists, or is
  reserved (`desktop`, `waas-agent`, and its former name
  `kasmvnc-sidecar`); a container without an image;
- a `volumeMounts` or `volumeDevices` entry naming a volume that is
  neither in `workload.volumes` nor `home` (the workspace's home
  volume); the same `mountPath` twice in one container;
- a `containerPort` the pod already holds (one network namespace): a
  protocol port, the audio port 4713 when `exposeAudioPort` is set, the
  waas-agent's 4800 on a kasmvnc template or a `vnc` one that
  [runs the agent](#vnc-files), or a port of another sidecar; a `hostPort` used twice. An init container's ports are only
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
them: a container Kubernetes rejects makes the workload update fail. A
Deployment or StatefulSet workspace can still be paused, but it does not
resume until the template is fixed (see
[refused updates](placement.md#refused-updates)).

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
  desktop image's catalog entry alone (see
  [Private registries](#private-registries)), so a single-arch sidecar
  image can land on a node it cannot run on.
- **A sidecar from a private registry is not supported.** It gets no
  pull secret of its own. Attaching pull secrets to a ServiceAccount
  named in `workload.serviceAccountName` does not work around it either:
  Kubernetes only copies a ServiceAccount's `imagePullSecrets` into a
  pod that declares none, and the desktop pod declares one whenever its
  catalog entry has an `imagePullSecretRef`, so they are ignored exactly
  when the desktop image is private too. The ServiceAccount, with its
  secrets, would also have to exist in every target namespace (one per
  user under the default placement).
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
  restartable init containers, the `waas-agent`), from their
  limits. Run-to-completion init containers are not counted, and no
  policy bound is compared. Warnings returned by a save are shown above
  the template list. The create dialog subtracts the same overhead
  (`sidecarOverhead` on the template) from the room left under the
  aggregate.
- Like any pod-spec change, an edit reaches a running workspace at its
  next boundary (resume or reload).

## Logo

`spec.logo` (optional) sets the template's icon in the portal's picker.
It takes the same three forms as a catalog entry's icon: an absolute
`https://` URL, a `file:<path>` served by the portal itself, or a
dashboard-icons slug (see [Icons](../images/index.md#icons)). The
portal shows `spec.logo` when set, else the icon of the catalog entry
whose image matches the template's image, else the OS icon.

```yaml
spec:
  logo: firefox # or https://…/longhorn.webp, or file:custom/longhorn.svg
```

## Protocols

A template declares its connection protocols in guacd terms:

```yaml
spec:
  protocols:
    - name: vnc # vnc | kasmvnc | selkies (linux) · rdp (reserved for windows)
      port: 5901
      default: true # first entry wins if none is marked
      params: # locked guacd connection parameters
        color-depth: "24"
      userParams: [color-depth, cursor] # user-tunable at connect time
      credentialsSecretRef: my-creds # optional explicit credentials
```

Which protocols a template may declare follows its `os`:

- a **`linux`** template (a waas-workspace-images, `kasmweb/*` or
  `lscr.io/linuxserver/*` pod) declares `vnc`, `kasmvnc` or `selkies`.
  **`kasmvnc` and `selkies` are exclusive**: they bypass guacd entirely,
  so a template declaring one may declare no other protocol;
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

:::warning Selkies is experimental
The `selkies` protocol (linuxserver.io Selkies desktops, see
[Selkies sessions](selkies.md)) is **experimental** too, with the same
caveat. A Selkies session is a shell with sudo: read its security notes
before granting such a template.
:::

The admin template editor flags both protocols **Experimental**: they may
change without a migration path. The workspace card shows it too, when the
active protocol is experimental.

- `protocols` is **required** with at least one entry: nothing is
  synthesized, and there is no template-level `port` (each entry carries
  its own).
- Every `params` key is validated at admission against the platform's
  parameter registry: unknown names and platform-owned parameters
  (credentials, gateways, `enable-sftp`, recording, …) are rejected for
  every caller, kubectl included. The full list of guacd parameters,
  with their exposure tier, is generated in the waas repo:
  [`guacd-parameters.md`](https://github.com/XoRHub/waas/blob/main/operator/docs/guacd-parameters.md).
- The workspace Service exposes the declared port and
  `status.protocols` reports the effective entry. At connect time users
  may tune the parameter names delegated by `userParams` (see
  [Parameter forms](#parameter-forms)).

### REST API

- `POST /api/v1/workspaces/{id}/connect` opens a session and returns
  its connection token. The body is optional:
  `{"protocol": "vnc", "params": {"color-depth": "16"}}`. The workspace
  must be `Running` (409 otherwise). What no longer fits the request does
  not make it fail: it is [ignored with a warning](#ignored-at-connect).
- `POST /api/v1/workspaces/{id}/sessions/{sid}/token` mints a fresh
  connection token for one of the caller's own open sessions, with the
  policy grants resolved again; 409 once the session has ended. The
  portal uses it to keep KasmVNC sessions authenticated.
- The portal remembers each user's protocol and parameter choice per
  workspace in their profile preferences (`workspaceSettings`). It is a
  convenience, not a grant: the server validates it again at every
  connect.

#### Ignored at connect {#ignored-at-connect}

A saved preference can outlive the template or policy it was saved
against. The desktop still opens: the response lists what was ignored in
`warnings`, and the portal shows them in a banner.

- A parameter the user may not override (see
  [`userParams`](#what-userparams-delegates)) is dropped.
- An invalid value or an unknown or platform-owned name is dropped, for
  admins too.
- A protocol the template no longer offers is replaced by the default
  one, without the parameters sent for it.
- If the template no longer offers the protocol the workspace is
  **running**, every parameter is dropped, and clipboard, file transfer
  and audio are denied until the workspace is reconciled.

A dropped restriction such as `disable-copy: "true"` no longer applies to
the session; the policy and the template's own values still do.
[Remote workspaces](../guides/remote-workspaces.md) likewise drop invalid
parameters and replace an undeclared protocol with the default one.

### Which protocol should a Linux template use?

**VNC** — it is the only protocol a
[waas-workspace-images](../images/index.md) desktop serves (no xrdp, no sshd in
those images). `kasmvnc` is for the official `kasmweb/*`
images and their native web client, under the experimental caveat
above; `selkies` is for the linuxserver.io Selkies images, also
experimental ([Selkies sessions](selkies.md)). See
[Protocol support](../reference/protocol-support.mdx) for what each one offers.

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
2. **Generated per-workspace password** — the default for `vnc`,
   `kasmvnc` and `selkies` (linux only; the Selkies pair is the
   `PASSWORD` env and the user `abc`, see
   [Selkies sessions](selkies.md#what-the-operator-adds)) when nothing
   explicit is provided: the
   operator generates a random password per workspace, stores it in a
   Secret next to the CR (`waas-desktop-<name>` for `vnc`,
   `waas-kasm-<name>` for `kasmvnc`, `waas-selkies-<name>` for
`selkies`), wires it into the pod through
   `secretKeyRef` (as `WAAS_DESKTOP_PASSWORD` for the WaaS images, as
   `VNC_PW`, the `kasmweb/*` images' own name, for `kasmvnc`), and the
   api-server resolves the same Secret at connect time. Zero template
   configuration.
3. **Literal `WAAS_DESKTOP_PASSWORD` with `docker run`** — the
   standalone path for running a waas-workspace-images build outside the
   platform. Literal env passwords in a template are **not** read by
   the platform.

Rotation of generated credentials is create-only: delete the Secret and
roll the workload; the operator never rotates on its own.

Usernames default per protocol when no credentials Secret sets one:
`waas_user` for `vnc` (the fixed account of every WaaS image),
`kasm_user` for `kasmvnc` and `abc` for `selkies`. **`rdp` never defaults** — a Windows VM has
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
  `kasmvnc`: `kasm_user`; `selkies`: `abc`). On `kasmvnc` it is KasmVNC's HTTP Basic user,
  which the gateway (wwt) injects — not a unix account. **WaaS does not
  create that account**: wwt sends this name with the generated
  password, so the image must already register the user with that
  password. A name the image does not know gives a **401** on every
  connection. A credentials Secret's `username` still wins, and a remote
  workspace is never affected. It must be 1 to 64 printable characters
  without whitespace or `:` (it travels in a Basic `user:password`
  pair); a template where no protocol has a default user (`rdp` only) is
  refused.
- **`uid` / `gid`** (1 to 2147483647) replace only the kasmvnc
  [`waas-agent`](kasmvnc.md#the-waas-agent) container's
  `1000`/`1000` fallback identity. Precedence, highest first: the
  desktop container's `securityContext.runAsUser`/`runAsGroup`, then the
  pod's `podSecurityContext` ones (in each, a workspace override
  replaces the template's whole struct), then `imageProfile`, then
  `1000`/`1000`; uid and gid resolve independently. They are **never** set on the
  desktop container or the pod: the image's own `USER` still decides
  who the desktop runs as, so state what the image actually does
  (otherwise uploads land under the wrong owner and the sidecar's audio
  socket is unreachable). Only the `waas-agent` of the `kasmvnc` protocol reads them, so a
  template without a `kasmvnc` entry that sets them is refused.

A changed `uid`/`gid` rolls kasmvnc workspaces at their next resume or reload; a
changed `user` only affects the next connection. The home path is not
part of the profile: it is `homeVolume.mountPath`.

### Private registries

Pull credentials belong to the catalog entry, never to the template:
the admin approving a private image or registry names a
`kubernetes.io/dockerconfigjson` Secret, next to the CRs, in the
`WorkspaceImage`'s `spec.imagePullSecretRef`. The operator copies it
into each workspace's target namespace as `waas-pull-<ref>` (one copy
per namespace, shared by its workspaces; a rotation of the source
reaches the copies at their next reconcile) and sets the pod's
`imagePullSecrets`. A missing source Secret fails closed: the workspace
goes `Failed` with reason `PullSecretMissing` and is retried on the
slow loop. Sidecar images: see [above](#sidecars-and-init-containers).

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
  follows the image version, but only when the image's catalog carries
  it (a Kasm catalog synced from the registry does not: set
  `catalogs.kasm.catalogURL` to keep it, see
  [Kasm catalog from the registry API](../images/index.md#kasm-registry-api));
  only keys you set explicitly are written.
  Editing in the structured tabs re-serializes the YAML, which drops
  comments typed in the YAML tab.
- **`protocols[].options.showSidebar: "true"`** (a quoted string; or
  **Show the KasmVNC sidebar** in the editor's Protocols tab) shows KasmVNC's own control bar in the
  session. It is presentation only: it grants no clipboard, file, audio
  or microphone access and changes no policy.
- **`protocols[].agent`** (the **WaaS agent** block of the editor's
  Protocols tab) turns the `waas-agent` off, sizes it and sets its upload
  limit: see [Configuring the agent](kasmvnc.md#configuring-the-agent).

### The configuration file

- **Where it lands.** The operator renders a per-workspace ConfigMap and
  mounts it read-only at `<homeVolume.mountPath>/.vnc/kasmvnc.yaml`,
  KasmVNC's user-level file (the `.vnc` directory itself is an
  operator-managed emptyDir, so KasmVNC can still write there). The file
  is the template's `config`, then the owner's
  [user settings](#kasmvnc-user-settings), then the keys WaaS owns, stamped last
  (see [KasmVNC sessions](kasmvnc.md#what-is-enforced-and-what-is-only-soft)),
  so it is mounted even when `config` is empty. The workspace owner can
  read the effective file with
  `GET /api/v1/workspaces/{id}/protocols/kasmvnc/config`.
- **Reference.** The option list is the image's own
  `/usr/share/kasmvnc/kasmvnc_defaults.yaml`, which the editor reads
  through the catalog, when the catalog carries it (not the case of a
  Kasm catalog synced from the registry, see
  [Kasm catalog](../images/index.md#kasm-registry-api)); the `kasmweb/*` 1.19.0 images bundle KasmVNC
  1.5.1. Units: `user_session.idle_timeout` is in **seconds** (or
  `never`).
- **Keys with no default.** A key the image leaves empty
  (such as `keyboard.remap_keys`) has no shape
  to offer a control for: it is not listed in **Advanced**, only the
  YAML tab can set it. A user's own [key remapping](#portal-comfort-features)
  applies to KasmVNC too; `keyboard.remap_keys` set here still applies,
  after the user's rule.
- **Resolution and frame rate go in `config`.** The file is merged over
  the image's defaults, and its resolution and frame rate win over
  `VNC_RESOLUTION` and `MAX_FRAME_RATE`.
- **Applying a change.** The ConfigMap is updated at once, but a running
  workspace keeps its current file: it shows `TemplateDrifted` and picks
  the new file up at its next resume or reload (see
  [Applying config changes](workspace-lifecycle.md#applying-config-changes-to-a-running-workspace)).
- **Trust.** Templates are admin-written, but `config` may not undo the
  governance or break the session: see
  [Locked-down options](kasmvnc.md#locked-down-options).

:::note
Upgrading from 0.7.x? These settings moved from `spec.kasmvncConfig` and
`spec.kasmvncShowSidebar`: see [Upgrading to 0.8](../installation/upgrade-0.8.md).
:::

:::warning Keys the template may not set
- The keys **WaaS** owns (clipboard DLP, its size limits and watermark
  from the policy, the forced session and runtime override settings) are
  refused in `config` (webhook
  and API; the editor flags them with a **Remove** action, and the API
  refuses the save while they are set). Set clipboard (see
  [Clipboard](clipboard.md#kasmvnc)) and watermark in the
  [policy](governance.md) instead.
- Some other keys, values and environment variables are refused too: see
  [Locked-down options](kasmvnc.md#locked-down-options).
- A key the image does not support stops KasmVNC from starting, so the
  editor warns about it; the save is not blocked, but the workspace
  would not start.
- The `KASM_SVC_*` service toggles and `PULSE_SERVER` (which points
  audio at the sidecar) are operator-owned and refused in template `env`.
  A workspace override setting them is not refused, but the operator
  overwrites it.
:::

### User settings {#kasmvnc-user-settings}

A template can let users set some KasmVNC settings on their own
workspace. The list is closed:

| Setting | `cat:` selector | Value |
|---|---|---|
| `encoding.max_frame_rate` | `cat:display` | integer, 1 to 120: images per second at most |
| `encoding.rect_encoding_mode.min_quality` | `cat:display` | integer, 0 to 9: lowest image quality, while the screen changes fast |
| `encoding.rect_encoding_mode.max_quality` | `cat:display` | integer, 0 to 9: highest image quality, once the screen settles |
| `desktop.resolution.width` | `cat:display` | integer, 640 to 7680 |
| `desktop.resolution.height` | `cat:display` | integer, 480 to 4320 |
| `desktop.allow_resize` | `cat:display` | `true` or `false`: resize the desktop to the browser window |
| `keyboard.raw_keyboard` | `cat:input` | `true` or `false`: send raw key codes, so the desktop's keyboard layout applies |

#### Opening settings (admins) {#opening-kasmvnc-settings}

In the template editor's **Protocols** tab, switch each setting of a
`kasmvnc` entry between **locked** and **user**, or allow a whole
category. The values themselves stay in `config`. Users also need
`protocolParams` ticked in the **User overrides** tab; the editor warns
you when it is not. In YAML:

```yaml
spec:
  protocols:
    - name: kasmvnc
      port: 6901
      config: |
        encoding:
          max_frame_rate: 30
      userParams: # names, or cat:display / cat:input
        - encoding.max_frame_rate
        - encoding.rect_encoding_mode.max_quality
        - cat:input
  overrides:
    allowedFields: [protocolParams]
```

Users need both the names in [`userParams`](#what-userparams-delegates)
and the `protocolParams` override right, in the template's
`overrides.allowedFields` and not excluded by their
[policy](governance.md#override-restriction). The template's `owner`
skips the template side (`userParams` and `allowedFields`), platform
admins skip both. The list and the bounds hold for everyone. Writers that
bypass policy enforcement, such as GitOps tools, are held to the same
rules, except the policy's side of the right.

The bounds also apply to the template's own `config`: a value of one of
these keys that is out of range or empty is refused. A quoted integer
must be written plainly (`"30"`, not `"+30"` or `"030"`).

#### Setting your own values (users) {#setting-kasmvnc-settings}

In the portal, the settings open to you are under **Your settings**, in
the creation dialog and in the workspace's connection settings. Leave a
field empty to keep the template's value (or the image's, if the template
sets none).

In YAML, set `overrides.protocolSettings` on the workspace, with every
value written as a string:

```yaml
spec:
  overrides:
    protocolSettings:
      encoding.max_frame_rate: "24"
      keyboard.raw_keyboard: "true"
```

Over the REST API, send `protocolSettings` in the `overrides` of a
workspace creation, or in the body of
`PATCH /api/v1/workspaces/{id}/overrides`:

```json
{ "protocolSettings": { "encoding.max_frame_rate": "24" } }
```

The `PATCH` replaces the whole map, and `{}` clears it. A request that
changes the settings is checked as a whole, so drop any entry that is no
longer allowed. The workspace's `settableProtocolSettings` field lists the
names its creator may set today.

A running desktop keeps its current file: the new values apply at its
**next restart** (resume or reload, see
[Applying config changes](workspace-lifecycle.md#applying-config-changes-to-a-running-workspace)).

#### Image quality

- A `min_quality` above the `max_quality` in force (yours if you set it,
  else the template's, else 8) is refused, so `min_quality` can never
  raise the quality above that ceiling.
- If you lower `max_quality` under the `min_quality` in force (yours,
  else the template's, else 7), the desktop gets your value for both.

#### When a setting is no longer allowed

If the `protocolParams` right is withdrawn, the template no longer opens
a setting, or a stored value no longer fits its bounds, the value is left
out and the desktop uses the template's (or the image's) value. The
workspace still resumes and reloads. Its card shows **settings not
applied**, and the `ProtocolSettingsIgnored` status condition names the
settings left out. As for any change to the file, a running desktop keeps
its current one until its next restart.

The connection settings also list the stored values whose setting is no
longer open to you. Saving a change to your settings removes them; to
remove them without changing anything else, tick **Remove them when I
save**.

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
`protocolParams` is the override that matters at connect time; on
`kasmvnc` it gates the [user settings](#kasmvnc-user-settings).

Merge semantics: env/volumes/mounts merge by name (workspace wins),
nodeSelector merges key-wise, tolerations append, security contexts
replace. Metadata (`labels`/`annotations`) merges **over** the
template's workload metadata — on a same key the workspace wins, only
platform labels always win, and
[reserved domains](placement.md#reserved-metadata-domains) are
rejected. A schedule override replaces the
template's schedule wholesale.

On top of the template's list, the user's
[**policy**](governance#override-restriction) may restrict further —
the effective allow-list is the **intersection** of both (that page
covers absent and empty policy lists and the admin and `owner`
bypasses). Enforcement is server-side: the admission webhook refuses a
field outside the effective list with `[OverrideNotAllowed]`, and the
reconciler checks again before creating compute. Every applied override is audited as
`workspace.overrides_applied`, with the field and env var _names_,
never the values.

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
falls back to the template; metadata reaches the Deployment or
StatefulSet object [right away](placement.md#workload-metadata)). Security contexts and volumes stay
creation-time-only — see
[Accepted limitations](../accepted-limitations).

## Parameter forms

Every guacd parameter form (template editor, creation dialog, a
workspace's connection settings, remote workspaces) is generated from
the platform's parameter registry, so a template author has nothing to
declare for it:

- **Simple mode** (the default) shows the everyday parameters: resize
  method, keyboard layout, color depth, audio, font size, read-only…
- **Show advanced parameters** adds the rest of the guacd parameters
  the platform accepts.
- Platform-owned parameters (hostname, port, credentials, gateways,
  recording, …) never appear in a form and are never accepted from
  anyone: a template naming one is refused, and one sent at connect time
  is [ignored](#ignored-at-connect).

Simple and advanced differ in display only: both validate the same way.
Parameters are grouped in sections (display, audio, input, clipboard,
session, security, connection); a yes/no parameter has three states,
**Default** / **On** / **Off**, where Default lets guacd apply its own
default.

### What `userParams` delegates

`protocols[].userParams` lists the parameter **names** a user may set at
connect time, never values. An entry is an exact name or a whole
category, `cat:audio` for instance, which also covers a parameter added
to that category later. Platform-owned names stay refused whatever the
syntax, and the webhook rejects unknown names and categories.

`userParams` only takes effect under the `protocolParams` override
right: at connect time, a non-admin needs `protocolParams` in the
template's `overrides.allowedFields` **and** not excluded by their
policy's (the same intersection as for creation-time overrides). The template's
`owner` skips the template side only, admins skip both. Without that
right, a populated `userParams` grants nothing. The portal does not offer
a user the parameters they may not override, and the server
[drops them](#ignored-at-connect) if sent.

On a `kasmvnc` entry, nothing is set at connect time: `userParams` names
the [user settings](#kasmvnc-user-settings) that users set on their
workspace.

## Protocol support

What each protocol offers (clipboard, file transfer, audio, watermark,
resize, full screen, microphone, session sharing and the rest), and
which of it the policy governs, is one page:
[Protocol support](../reference/protocol-support.mdx). `rdp` to a
KubeVirt VM is **Not Implemented Yet**: today it only runs on
[remote workspaces](../guides/remote-workspaces).

Not tied to a protocol:

- **No concurrent shared volume**: the home is RWO; `homeVolumeName`
  reuses a volume one workspace after another, it does not share it.
- **Post-creation overrides** work the same on every protocol (settings
  tab, applied by rollout).
- **Retry** opens a fresh connection on every protocol; there is no
  automatic reconnect.
- **Live (no-reconnect) parameters**: `disable-copy` / `disable-paste`
  only, on the guacd protocols.

### VNC audio {#vnc-audio}

Server-side **audio** needs two things: the `enable-audio` session
parameter and `exposeAudioPort: true` on the `vnc` protocol entry —
that opens PulseAudio's port 4713 on the container and Service
(cluster-internal only). Without the port, sessions degrade silently:
video OK, no sound. The connecting user's policy must also grant
[`audio.playback`](governance.md#file-transfer-audio-and-watermark).

- The port is fixed: 4713 is where the WaaS images' PulseAudio listens.
  Only a `vnc` entry may set `exposeAudioPort` (webhook-enforced), and
  while it is set no protocol or sidecar port may use 4713.
- Service ports converge on every reconcile, so turning it on reaches
  already-provisioned workspaces without recreating them.
- In the template editor, the field only shows once `enable-audio` is
  turned on in the protocol form, right below it.

[Remote workspaces](../guides/remote-workspaces) run every guacd
protocol — `vnc`, `rdp` and `ssh` — with the same clipboard filter;
`kasmvnc` is refused there.

### File transfer on vnc {#vnc-files}

An in-cluster Linux desktop reached over `vnc` can offer the session
menu's **Files** section (browse the home, download, upload into
`~/Uploads`), served by the [`waas-agent`](kasmvnc.md#the-waas-agent)
sidecar. It is **opt-in**: declare an `agent` block on the template's
`vnc` entry, an empty one included.

```yaml
spec:
  protocols:
    - name: vnc
      port: 5901
      agent: {} # enables the sidecar; same keys as on kasmvnc
```

The user's policy must also grant
[`fileTransfer`](governance.md#file-transfer-audio-and-watermark). The
listing, upload and size-cap behavior is the same as
[on KasmVNC](kasmvnc.md#files), and so are the
[agent's settings](kasmvnc.md#configuring-the-agent).

- **Restart needed.** Files are offered only once the running pod has
  the sidecar: pause and resume, or reload, a workspace that was running
  when you added the block. As on kasmvnc, a platform release or a
  change of the block shows workspaces as drifted until their next
  scale-up.
- **Files only.** Sound stays guacd's ([VNC audio](#vnc-audio)).
- **Password.** The sidecar uses the desktop's `WAAS_DESKTOP_PASSWORD`
  env, generated or set by the template. A desktop without that env gets
  no sidecar.
- **Identity.** It runs as the desktop's `securityContext` uid/gid, else
  `1000`/`1000`; `imageProfile.uid`/`gid` are kasmvnc only.
- **Port 4800** is reserved on such a template.
- **Quota.** The sidecar counts as on kasmvnc, see
  [Governance](governance.md#sidecar-and-resource-limits).
- **Ingress.** The file routes are under `/p/agent`: the chart's Ingress
  and HTTPRoute route it to `wwt`, a hand-written one must do the same.
- **Not available** on `rdp` or Windows templates. Remote `ssh` and
  `vnc` endpoints have their own
  [file transfer over SFTP](../guides/remote-workspaces.md#files), switched
  on per endpoint; `enable-sftp` itself stays refused in `params`.

## Portal comfort features

Shipped alongside templates and worth knowing about: **split view**
(1–3 desktops side by side; drag the dividers, or focus one and use the
arrow keys), **folders** to
group workspaces, per-user **connection-parameter preferences**
(see [REST API](#rest-api)), and light/dark **theme**.

Two more worth knowing, both on the Linux protocols' desktop session:

- **Key remapping** — a per-user preference (source key → sent key,
  for instance `Meta_L` → `Alt_L`), at most 64 rules, edited in the
  profile page and in the session menu. It applies to the guacd
  sessions (`vnc`, and `ssh`/`rdp` on remote workspaces) and to KasmVNC
  desktops, not to Selkies. To choose a key, pick a named key in the
  list, type its character in the box next to the list, or click ⌨ and
  press the key itself. Then click **Add rule**: a rule exists only once
  added. An edit applies on the next keystroke, no
  reconnect. A rule on the Windows key (`Meta_L`/`Meta_R`) works on
  both. It only fires when the key actually reaches the page:
  OS-reserved shortcuts such as Alt+Tab never do without the Keyboard
  Lock below. From a Mac, KasmVNC receives the left Command key as
  `Alt_L`, the right one as the Windows key (`Meta_L`), and Command+key
  shortcuts as Control+key: write your rules on those keys.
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
