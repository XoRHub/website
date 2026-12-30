---
sidebar_position: 1
title: Installation
description: Install WaaS with the Helm chart — prerequisites, install, upgrade, uninstall.
---

# Installation

WaaS ships as a **single Helm chart** that installs every component:
operator, API server, WebSocket proxy (wwt), frontend, guacd and
PostgreSQL.

## Prerequisites

| Requirement | Why |
|---|---|
| Kubernetes `>= 1.26` | chart requirement |
| [cert-manager](https://cert-manager.io/docs/installation/) | issues the admission-webhook certificate and (optionally) the ingress TLS certificate. The **only** hard prerequisite. |
| KubeVirt (optional) | Windows workspaces only (**Not Implemented Yet**). Auto-detected at runtime — a Linux-only install needs nothing. |
| A default StorageClass | home volumes (PVCs) and the bundled PostgreSQL |

## Install

From the OCI registry (a chart version is published on every chart
release — the chart follows its own SemVer, independent from the app,
see `Chart.yaml`'s `version` vs `appVersion`):

```sh
helm install waas oci://ghcr.io/xorhub/waas/charts/waas \
  --namespace waas --create-namespace \
  --version <chart-version>
```

From a source checkout:

```sh
helm install waas ./helm/waas --namespace waas --create-namespace
```

Then retrieve the bootstrap admin password (unless you set
`apiServer.adminPassword` or `apiServer.adminPasswordSecretRef`):

```sh
kubectl -n waas logs deploy/waas-api-server | grep -i password
```

## Upgrade

Helm installs the chart's `crds/` on first install only and never
upgrades them: apply the new CRDs before every `helm upgrade`. Apply them
server-side (the larger CRDs come close to the 256 KiB annotation limit
of a client-side apply), forcing conflicts with the field manager of the
first install. From a source checkout, `make crds-apply` does the same.

```sh
helm pull oci://ghcr.io/xorhub/waas/charts/waas --version <chart-version> --untar
kubectl apply --server-side --force-conflicts -f waas/crds/
helm upgrade waas oci://ghcr.io/xorhub/waas/charts/waas --version <chart-version>
```

`helm pull --untar` extracts the chart into `./waas/`, hence the
`waas/crds/` path.

Upgrading from 0.7.x to 0.8.x is a migration, not a plain upgrade: see
[Upgrading to 0.8](upgrade-0.8.md).

Generated secrets (JWT signing key, internal token, PostgreSQL
password) are kept across upgrades.

Upgrading to 0.7.0: the template list API is now scoped by policy for
non-admin users, see
[Governance, template visibility](../concepts/governance.md#template-visibility-in-the-api).

Upgrading to 0.7.0 also adds the **`kasmvnc-sidecar`** container to
kasmvnc workloads (see [KasmVNC sessions](../concepts/kasmvnc.md)). It is
part of the pod template, so already-running kasmvnc workspaces show as
drifted and get it at their **next scale-up**, not immediately; until
then the Files section reports that file transfer is not available yet.
The same happens on every later upgrade, since the sidecar's image tag
follows the platform release.
In 0.9.0 this sidecar is [renamed `waas-agent`](#waas-agent).
The sidecar is a new image, `<image.registry>/kasmvnc-sidecar:<tag>`, with
the same tag as the other components: if you mirror images (for an
air-gapped install, for example), mirror it too.

## Upgrading to 0.9.0 {#upgrading-to-09}

### The sidecar is now `waas-agent` {#waas-agent}

The `kasmvnc-sidecar` component is renamed to **`waas-agent`**. This is a
breaking change:

- The chart values `operator.kasmvncSidecar.*` are gone, with no chart
  replacement: the agent is now configured on each template, in the `agent`
  block of its kasmvnc protocol entry (see
  [Configuring the agent](../concepts/kasmvnc.md#configuring-the-agent)).
  `enabled: false` becomes `agent.enabled: false` on the templates that must
  run without it, and `maxUploadSize` becomes `agent.files.maxUploadSize`
  (default `1Gi`). The chart refuses to render while the old values key is
  still set.
- The chart's Ingress no longer sets an nginx body limit. Set it yourself in
  `ingress.annotations`, at least the largest upload size of your templates,
  or uploads above your controller's default fail after the upgrade (1m on
  ingress-nginx). See
  [Upload size and the ingress](configuration.md#kasmvnc-uploads).
- The operator env `WAAS_KASMVNC_SIDECAR_IMAGE` is now `WAAS_AGENT_IMAGE`, and
  `WAAS_KASMVNC_SIDECAR_MAX_UPLOAD_SIZE` is no longer read.
- `helm upgrade --reuse-values` carries the previous chart's defaults over,
  so it trips that refusal even if you never set the key: use
  `--reset-then-reuse-values` instead, and add
  `--set operator.kasmvncSidecar=null` if you did set it.
- The container names `waas-agent` and `kasmvnc-sidecar` are now reserved:
  rename any container of either name declared by a template before
  upgrading.
- Upgrade the app along with the chart: an operator older than 0.9.0 ignores
  the new envs and silently runs without the agent.
- If you mirror images, mirror `<image.registry>/waas-agent:<tag>`.
- The new policy field
  [`fileTransfer.maxUploadBytes`](../concepts/governance.md#file-transfer-audio-and-watermark)
  is applied by the gateway (`wwt`): an older gateway ignores it, so upgrade
  it too before relying on the limit.
- **New `/p/agent` route**, served by `wwt`. It carries the files of `vnc`
  sessions (new, see
  [file transfer on vnc](../concepts/templates-and-protocols.md#vnc-files))
  and the files and audio of `kasmvnc` sessions, which leave
  `/p/kasmvnc/…/waas/`. The chart's Ingress and HTTPRoute include it. Add it
  to any [hand-written routing](configuration.md#custom-routing) or WAF
  rule, or files and audio stop working on KasmVNC.
- Reload the portal tabs left open during the upgrade.

### Key remapping reaches KasmVNC {#kasmvnc-remap}

Your [key remapping](../concepts/templates-and-protocols.md#portal-comfort-features)
rules now apply to KasmVNC desktops too. Rules you saved earlier, for
other sessions, start applying there after the upgrade. A template's
`keyboard.remap_keys` still applies, after your rule.

### A hostname for KasmVNC and Selkies desktops {#desktops-host}

This is a **breaking change** if you serve KasmVNC or Selkies on a single
hostname: their sessions are refused unless you set one of these in the
values of the upgrade (the DNS record for `desktops.host` can be prepared
beforehand):

- `desktops.host` (recommended): serves these desktops on a hostname of
  their own, isolated from the portal's;
- `desktops.allowSharedOrigin: true`: keeps one hostname, and you accept
  the risk.

See [A separate hostname for KasmVNC and Selkies](configuration.md#desktops-host).
`vnc`, `rdp` and `ssh` are not affected.

### Session cookies are renamed over HTTPS {#session-cookie}

Over HTTPS, the portal's cookies are now named `__Host-waas_session` and
`__Host-waas_oidc_state` (SSO sign-in):

- **Users on HTTPS sign in again once** after the upgrade.
- Update any WAF or proxy rule that matches the old cookie names.
- Serve the portal over HTTPS only (redirect `http` to `https`), and check
  that your proxy sends `X-Forwarded-Proto` with the scheme the browser
  used.

### Workspaces only touch their own objects {#name-conflict}

The operator only uses an object whose labels say it belongs to the
workspace. Otherwise the workspace
goes `Failed` with the reason
[`NameConflict`](../troubleshooting.md#name-conflict).

Objects the operator created already carry these labels. Check the ones
that did not come from it, such as a **home PVC you created or restored by
hand**: without the `waas.xorhub.io/owner` label it is now refused. List
them before upgrading:

```sh
kubectl get pvc -A -l '!waas.xorhub.io/owner'
```

Label those that are workspace homes, as described in
[Volumes](../concepts/volumes.md#owner-label).

If you put the `waas.xorhub.io/owner` label on a namespace shared by
several users, remove it: only the user it names and administrators can
now create workspaces there. Existing workspaces keep working.

### Pauses, schedules and quotas {#pause-schedule}

- **A pause holds until the next scheduled start**, whoever made it. A
  workspace created paused or idle-suspended during its uptime window used
  to be started again by its schedule. See
  [When a manual action meets the schedule](../concepts/workspace-lifecycle.md#when-a-manual-action-meets-the-schedule),
  also for pauses made with `kubectl` or GitOps.
- **The scheduled start of a paused workspace is checked against the
  policy** and can be refused, for example when the running quota is
  reached.
- **A resume and a scheduled start restart the
  [idle clock](../concepts/workspace-lifecycle.md#idle-suspend)**: a
  desktop is no longer suspended minutes after it came back.
- **Home volumes count at their real size** in every
  [storage quota](../concepts/volumes.md#quotas) check and in the portal. A
  user with a re-attached volume larger than its template's size may see
  their usage go up, and be refused a new workspace, a resume, a scheduled
  start or a settings change, when the total exceeds `aggregate.storage` or
  one volume exceeds `perWorkspace.home`. Running desktops are not stopped.
  Before upgrading, check users with re-attached volumes.

### API and administrator rights {#api-rights}

- **Breaking: `POST /api/v1/workspaces` refuses another user's `ownerId`**
  with a 400, for administrators too. Scripts that created workspaces for
  others must change: each user creates their own.
- **Override changes follow the rights a user holds today**, including on
  workspaces they created as an admin, see
  [Override restriction](../concepts/governance.md#override-restriction).
- **Request bodies over 1 MiB are refused** with a 413, see
  [Scripts and CI](../concepts/governance.md#scripts-and-ci).

### Audio policy now applies to vnc and rdp {#guacd-audio}

The policy's
[`audio`](../concepts/governance.md#file-transfer-audio-and-watermark)
block is applied to `vnc` and `rdp` sessions, where it had no effect
before. This is a breaking change: **a policy without an `audio` block
now mutes them**. Before upgrading, add `audio: { playback: true }` to
every policy whose users need sound; the chart's default policy already
grants playback. The gateway (`wwt`) applies the rule, so upgrade it
with the rest of the app.

### KasmVNC options are locked down {#kasmvnc-lockdown}

WaaS forces or refuses a set of `kasmvnc.yaml` keys and
environment variables, listed in
[Locked-down options](../concepts/kasmvnc.md#locked-down-options).
Check your kasmvnc templates against that list.

- **A stored template that does not comply keeps working** until its
  `spec` next changes: that change is rejected until the template
  complies. A metadata-only update still goes through. Until you fix the
  template, the refused `config` keys it holds **still apply**; the
  refused environment variables are already left out of the pod.
- **A stored workspace override** holding a refused variable does not
  block the workspace. It is checked again only when the override `env`
  or the template reference changes, and the operator leaves the
  variable out of the pod.
- **KasmVNC workspaces show `TemplateDrifted`** after the upgrade, and
  get the forced keys at their next
  [resume or reload](../concepts/workspace-lifecycle.md#applying-config-changes-to-a-running-workspace),
  not before.
- These are **soft controls**: the session user owns Xvnc.

### KasmVNC: clipboard size limits and one connection {#kasmvnc-one-connection}

- **A second connection now closes the first one**, and the client no
  longer reconnects by itself, see
  [One connection per desktop](../concepts/kasmvnc.md#one-connection).
- **A template setting a clipboard `size` key, `user_session.session_type`,
  `user_session.new_session_disconnects_existing_exclusive_session`, or
  `user_session.concurrent_connections_prompt` to anything but `false`**,
  is rejected at its next `spec` change. Remove the keys. Once the
  workspace resumes or reloads, they no longer have any effect.
- **Move clipboard size limits to the policy.** A `size` set in a template
  is replaced by the policy's
  [`maxCopyBytes` / `maxPasteBytes`](../concepts/clipboard.md#size-limits),
  and with none set there is **no limit**. The template editor's
  *Clipboard max transfer size* row is gone.
- **KasmVNC workspaces show `TemplateDrifted`** and pick up the new keys
  at their next resume or reload.

### KasmVNC: user settings {#kasmvnc-user-settings}

Templates can open
[some KasmVNC settings to their users](../concepts/templates-and-protocols.md#kasmvnc-user-settings).
Check your kasmvnc templates:

- **`cat:display` or `cat:input` in the `userParams` of a `kasmvnc`
  entry now opens settings** to users who hold the `protocolParams` right.
  Remove the selector if you don't want that.
- **Those settings are now bounded in the template's `config` too.** A
  stored template with an out-of-range or empty value keeps it until its
  `spec` next changes: that change is rejected until the value is fixed.

### KasmVNC: no more 20-minute disconnect {#idle-disconnect}

KasmVNC sessions are **no longer disconnected after 20
minutes without input**. A forgotten tab now keeps its session open, so
the workspace is not idle-suspended. To keep the old behavior, set
[`lifecycle.idleDisconnectAfter: 20m`](../concepts/workspace-lifecycle.md#idle-disconnect)
on your policies. It applies to every protocol, not only KasmVNC. Apply
the new CRDs first (see [Upgrade](#upgrade)).

### Reserved metadata keys {#metadata-denylist}

The
[reserved metadata list](../concepts/placement.md#reserved-metadata-domains)
is configurable (`workspaces.metadataDenylist`), and its default now also
refuses `istio-injection` and `gatekeeper.sh` keys (such as
`admission.gatekeeper.sh/ignore`).

- **A stored template using one of them** is refused at its next spec change,
  until you remove the key or remove the entry from the list. Check your
  templates before upgrading.
- **A stored workspace override** using one does not block the
  workspace, but the key is no longer applied to its workload.
- **A key already stamped** on a namespace, a home volume or a
  Deployment/StatefulSet object stays there.

If your templates rely on one of these keys, remove its entry from the
list in the same upgrade.

### Image catalogs move to new sources {#catalog-sources}

- **The default XorHub catalog is now fetched from `xorhub.github.io`.**
  Allow that host in your egress rules or proxy. Otherwise the sync fails
  after the upgrade: the old entries stay, and only the catalog's last sync
  error says so. See
  [The WaaS images registry](../images/index.md#waas-images-registry).
- **With `catalogs.kasm.enabled` and no `catalogURL`, the Kasm catalog now
  comes from `registry.kasmweb.com`.** Images are referenced at a rolling
  tag, and the entries carry no recommended settings. To keep the previous
  file, set `catalogs.kasm.catalogURL` to
  `https://raw.githubusercontent.com/XoRHub/waas-workspace-images/main/catalogs/0.8/catalog-kasmweb.yaml`.
  See [Kasm catalog from the registry API](../images/index.md#kasm-registry-api).

### Template labels and annotations replace hand edits {#template-metadata}

Labels and annotations a template declares for the
[namespace](../concepts/placement.md#namespace-metadata) and for the
[Deployment or StatefulSet](../concepts/placement.md#workload-metadata) are
now kept up to date on existing objects:

- **Your hand edits on those keys are overwritten** after the upgrade.
- In a namespace shared by several workspaces, the template of the oldest
  one decides the namespace labels and annotations.
- Keys you removed from a template before upgrading stay on the objects.
  Remove them by hand.

### Deleting a user {#user-deletion}

- Deleting a user is **refused while they own workspaces or retained
  volumes**. Remove those first, or deactivate the account instead.
- Otherwise the deletion **also removes their empty personal namespaces**,
  even those set to be kept (`Retain`). Custom resources are not checked: a
  namespace holding only those is removed with them. See
  [People care](../admin/daily-operations.md#people-care).

### Connecting and API errors {#connect-errors}

- A desktop opened with a saved protocol or connection parameter that is no
  longer allowed now **opens with a warning** instead of being refused.
- An object the cluster rejects as invalid now answers **400** with the
  reason, instead of 500. Check scripts that retry on 500.

### No more quality menu in KasmVNC sessions {#kasmvnc-quality-menu}

The quality menu inside KasmVNC sessions is gone. Set the image quality in
the [template](../concepts/templates-and-protocols.md#kasmvnc-configuration),
or let users choose it in their
[settings](../concepts/templates-and-protocols.md#kasmvnc-user-settings).

## Upgrading from 0.9 {#upgrading-from-09}

### Schedules look back 62 days {#schedule-lookback}

The last start or stop edge of the past
[62 days](../concepts/workspace-lifecycle.md#scheduled-uptime--downtime)
now decides a workspace's state, against 8 days before. A workspace whose
latest edge is 8 to 62 days old may therefore be **stopped (open session
included) or started** at the first reconcile after the upgrade. A stop
also loses the content of an
[ephemeral home](../concepts/volumes.md#ephemeral-home).

Before upgrading, review your monthly, twice-monthly, quarterly and
holiday crons.

## Uninstall

```sh
helm uninstall waas -n waas
```

Home volumes (PVCs) are deliberately **not** deleted by an uninstall —
see [Volumes](../concepts/volumes.md) for the retention model.

## What a default install gives you

- **Ingress enabled** on `waas.example.com` (change `ingress.host`),
  TLS via your cert-manager issuer (`ingress.tls.issuerRef`). A Gateway
  API `HTTPRoute` can be used instead (`httpRoute.enabled`).
- A bundled **PostgreSQL 18** StatefulSet (`postgres.enabled: true`).
  Point `postgres.externalURL`/`externalURLSecretRef` at your own
  instance for production. Its major version is never migrated for
  you — see [PostgreSQL major upgrades](configuration.md#postgresql-major-upgrades).
- A **default `WorkspacePolicy`** (`defaultPolicy.*`): without at least
  one policy **nobody** can create a workspace — WaaS is fail-closed by
  design. The bootstrap policy is a visible, auditable CR you can edit
  or disable once your GitOps repo defines the real ones.
- The **XorHub images catalog** (`catalogs.waasImages`, on by default):
  approves the official `ghcr.io/xorhub/waas-workspace-images` desktop images so the
  workspace picker is not empty on day one. `catalogs.kasm` (upstream
  `docker.io/kasmweb` images, experimental KasmVNC protocol — may be
  removed at any time) exists too but is off by default, as does the
  experimental `catalogs.linuxserver` (linuxserver.io Selkies desktops,
  see [Configuration](configuration.md#bootstrap-policies-and-catalogs)).
  KasmVNC and Selkies sessions also need
  [`desktops.host` or the shared-origin opt-in](configuration.md#desktops-host).

Continue with [Configuration](configuration.md) for the values worth
reviewing before a real deployment, and
[What the chart bootstraps](../admin/bootstrap-governance.md) for
exactly which rights the bootstrap policy and catalogs grant.
