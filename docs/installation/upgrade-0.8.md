---
sidebar_position: 5
title: Upgrading to 0.8
description: Migrate WaaS 0.7.x to 0.8.x — the procedure first, then what to change if you write templates, run infrastructure around WaaS or use the REST API.
---

# Upgrading from 0.7.x to 0.8.x

## Am I affected?

Yes. 0.8.0 is a **migration, not a Helm upgrade**.

- The API version `waas.xorhub.io/v1alpha2` replaces `v1alpha1`. There is
  **no conversion webhook**, and the operator refuses to start while the
  old CRDs are installed or while `v1alpha2` is not served.
- Every WaaS custom resource (Workspaces, templates, policies, images) is
  exported, deleted and re-created, and some manifests must be rewritten
  first.
- Workloads are recreated, so **open sessions end**, and the portal shows
  no workspaces between the deletion and the re-apply.
- **Plan a maintenance window.**
- Home volumes survive, provided you follow the [procedure](#migrate) in
  order.

:::info Converting manifests
A converter script is planned. Until it ships, conversion is manual:
rewrite your manifests following [If you write templates](#if-you-write-templates)
below.
:::

| If you... | Go to |
|---|---|
| Write templates (or any WaaS manifest) | [If you write templates](#if-you-write-templates) |
| Run a custom ingress, proxy, WAF, or alerts | [If you run infrastructure around WaaS](#if-you-run-infrastructure-around-waas) |
| Use the REST API | [If you use the REST API](#if-you-use-the-rest-api) |
| Only use the portal | [If you only use the portal](#if-you-only-use-the-portal) |

Everyone follows the [migration procedure](#migrate).

## Migrate

1. **With 0.7.x still running**, make sure no Workspace carries the
   `waas.xorhub.io/delete-home: "true"` annotation: such a Workspace has
   its home volume deleted with it at step 4. Remove the annotation now,
   and keep it out of the export.

   A template's `placement.cleanup` needs no change: the cleanup policy
   of a namespace is fixed when the namespace is created, and the
   operator never deletes a namespace that still holds a retained home
   volume. Editing it now only affects namespaces created afterwards.
2. Export every WaaS custom resource: `workspaceimages`,
   `workspacepolicies`, `workspacetemplates`, `workspaces`.
3. Rewrite the export for `v1alpha2`, following
   [If you write templates](#if-you-write-templates), and fix the
   [refused resources](#resources-refused-at-re-apply). `kubectl`
   refuses a `v1alpha2` object that still carries a removed field
   (`strict decoding error: unknown field "spec.kasmvncConfig"`, or
   `field not declared in schema` with server-side apply). Do not get
   around it with `--validate=false`: the API server would store the
   object and **silently drop** the field, as would a client that does
   not validate.
4. **Delete the Workspaces** while the 0.7.x operator still runs: it
   retains each home volume. Wait until `kubectl get workspaces -A`
   lists none (the 0.7.x operator finalizes each one). Then delete the
   other WaaS resources. Wait until their Deployments, Services,
   Secrets and ConfigMaps are gone, then delete the four WaaS CRDs.
   Deleting the CRDs too early leaves those objects orphaned.
5. Apply the 0.8 CRDs and upgrade the release, following the
   [Upgrade section](index.md#upgrade) with a 0.8 chart version.
6. Re-apply the converted resources. A re-created Workspace with the
   same workload name, target namespace and owner re-adopts its retained
   home volume, and a template that asks for a larger size grows it.

Each re-created Workspace gets a **new UID**. The session history and
audit rows in the database stay, but past sessions keep the old UID and
no longer point at a live workspace.

## Resources refused at re-apply

The admission webhook is on by default (`operator.webhook.enabled`), and
it refuses these 0.7.x objects. Fix them before re-applying:

- a Workspace whose `overrides.env` uses `valueFrom`, for any variable
  (the desktop password `VNC_PW` / `WAAS_DESKTOP_PASSWORD` included):
  use a literal value or drop the entry. This applies to every caller,
  `operator.policyBypass` included;
- a template that combines `kasmvnc` with `vnc` or `rdp`;
- a `kasmvnc` template whose `env` lists a name the operator manages
  (for example `KASM_SVC_AUDIO`);
- a template with no protocol, an explicit `storageClassName: ""`, or
  `volumeMode: Block`;
- a template still declaring `ssh`, which is not a protocol of the CRD
  (the schema refuses it; the 0.7.0 schema already did).

The Workspace webhook also checks that `spec.owner` matches the caller
and that the owner's policy allows the workspace, unless the caller is
listed in `operator.policyBypass` (default `system:masters`). **Apply
the Workspaces as such a caller** (a cluster admin).

Alternatively, you can set `operator.webhook.enabled: false` for the
duration of the migration and turn it back on afterwards. Prefer fixing
the resources: with the webhook off, the re-applied objects are stored
without any of these checks.

## If you write templates

### API version

`v1alpha2` is the only served and stored version. Update the
`apiVersion` of every manifest you own (GitOps, policies, templates,
images, workspaces).

**0.7.x**

```yaml
apiVersion: waas.xorhub.io/v1alpha1
```

**0.8.x**

```yaml
apiVersion: waas.xorhub.io/v1alpha2
```

### Protocols

`spec.protocols` is now **required**, with at least one entry; nothing is
synthesized. `spec.port` is **removed**. Before, a template without
`protocols` got `vnc` on 5901 (Linux) or `rdp` on 3389 (Windows), and
`spec.port` moved that implicit entry.

Declare the protocol in every template that has none (`vnc` 5901 on
Linux, `rdp` 3389 on Windows, or the port `spec.port` gave), and drop
`spec.port`.

**0.7.x**

```yaml
spec:
  os: linux
  image: ghcr.io/xorhub/waas-workspace-images/ubuntu-desktop-noble:0.6.1
  port: 5901            # optional, only moved the implicit entry
```

**0.8.x**

```yaml
spec:
  os: linux
  image: ghcr.io/xorhub/waas-workspace-images/ubuntu-desktop-noble:0.6.1
  protocols:
    - name: vnc
      port: 5901
      default: true
```

### KasmVNC config and sidebar

`spec.kasmvncConfig` becomes `spec.protocols[].config` on the `kasmvnc`
entry, same content. `spec.kasmvncShowSidebar: true` (a boolean) becomes
`spec.protocols[].options.showSidebar: "true"`, a **quoted string**
(`"true"` or `"false"`). An unquoted `true` is refused by the CRD schema.

Move the content verbatim. A template with `kasmvncConfig` but no
`kasmvnc` entry cannot be represented: drop the field (it had no effect).

The CRD refuses:

- a `config` on a protocol that reads none;
- unknown option keys.

In the example below, the template already has its `kasmvnc` entry: add
`config` and `options` to it.

**0.7.x**

```yaml
spec:
  protocols:
    - name: kasmvnc
      port: 6901
      default: true
  kasmvncConfig: |
    # your kasmvnc.yaml content
  kasmvncShowSidebar: true
```

**0.8.x**

```yaml
spec:
  protocols:
    - name: kasmvnc
      port: 6901
      default: true
      config: |            # the same content as kasmvncConfig
        # your kasmvnc.yaml content
      options:
        showSidebar: "true"   # a quoted string, "true" or "false"
```

### Home volume

The loose fields (`homeSize`, `storageClassName`, `homeMountPath`,
`homeVolume.labels` / `.annotations`) become one block: `homeVolume.mountPath`
and `homeVolume.volumeClaimTemplate` with `metadata` (labels, annotations)
and `spec` (a standard `PersistentVolumeClaimSpec`, default
`ReadWriteOnce` and 10Gi). There is no alias for the old fields: move
them.

**0.7.x**

```yaml
spec:
  homeSize: 20Gi
  storageClassName: longhorn
  homeMountPath: /home/waas_user
  homeVolume:
    labels:
      backup: daily
```

**0.8.x**

```yaml
spec:
  homeVolume:
    mountPath: /home/waas_user
    volumeClaimTemplate:
      metadata:
        labels:
          backup: daily
      spec:
        storageClassName: longhorn
        resources:
          requests:
            storage: 20Gi
```

:::warning KasmVNC home path
Under 0.7.x, an empty `homeMountPath` mounted
`/home/waas_user` for every protocol. Now an empty `homeVolume.mountPath`
mounts `/home/kasm-user` (the home of the `kasmweb/*` images) on a
template with a `kasmvnc` entry, and `/home/waas_user` otherwise. No data
is removed: the same volume appears at the new path. Set
`homeVolume.mountPath: /home/waas_user` to keep the old path.
:::

The mapping, field by field:

| 0.7.x | 0.8.x |
|---|---|
| `homeSize` | `homeVolume.volumeClaimTemplate.spec.resources.requests.storage` |
| `storageClassName` | `homeVolume.volumeClaimTemplate.spec.storageClassName` (drop it if it is `""`) |
| `homeMountPath` | `homeVolume.mountPath` |
| `homeVolume.labels` / `.annotations` | `homeVolume.volumeClaimTemplate.metadata.labels` / `.annotations` |

Under 0.7.x, `storageClassName: ""` only bound pre-provisioned volumes
that have no class. Once it is dropped, **new** home volumes use the
cluster's default class; home volumes re-adopted at the re-apply keep
their existing class.

**Home volume rules.** The home volume now follows the rules of a PVC
(see [Volumes](../concepts/volumes.md)). The class and size rules apply to
template **updates** only; the migration's re-apply is a create, so they
don't block it.

## If you run infrastructure around WaaS

| What | 0.7.x | 0.8.x | What you do |
|---|---|---|---|
| KasmVNC session URL | `/kasm/<session>/...` | `/p/kasmvnc/<session>/...`; `/kasm/` answers 404, no alias | Update bookmarks, external proxies, WAF and path allow-lists on `/kasm` |
| KasmVNC session cookie | `waas_kasm` | `waas_annex` | Update proxy, WAF or cookie rules that match the old name |
| Ingress / HTTPRoute | A `/kasm` path rule routed to the WebSocket proxy | A prefix rule on `/p/kasmvnc`, same backend | Nothing with the chart's own Ingress or HTTPRoute. Replace the `/kasm` rule in any custom ingress or gateway object |
| Placed-namespace NetworkPolicy | The operator's `waas-default-ingress` policy admitted traffic on every port | Same peers, only the TCP ports the workspace Services expose (protocol ports, the PulseAudio port when exposed, the kasmvnc sidecar port) | Nothing with the chart. Route anything else reaching an unexposed desktop port through a Service port |
| Template webhook refusal reason | `[InvalidProtocolParams]` on every template refusal | `[InvalidTemplate]` on every template refusal; the messages after it are unchanged | Update scripts or alerts that match the old text |

## If you use the REST API

Switch clients to the 0.8.x names and routes. The API stays at `/api/v1`;
only the following changes.

| What | 0.7.x | 0.8.x |
|---|---|---|
| Template fields | `kasmvncConfig`, `kasmvncShowSidebar`, `homeSize`, `storageClassName`, `homeMountPath`, `homeVolume{labels,annotations}` | `protocols[].config`, `protocols[].options`, and the nested `homeVolume{mountPath, volumeClaimTemplate{metadata, spec}}` block, as in the CR. A request still sending an old field with a value gets a `400` naming the new place (for example `kasmvncConfig moved to protocols[].config: …`); empty values are ignored. The template also carries the new `imageProfile` |
| Template `port` | Top-level `port` on the template | Removed: each `protocols` entry carries its own port; a body still sending it has it ignored. A body without `protocols` gets a `400`. Always send `protocols`; read the port from its entries |
| KasmVNC config route | `GET /api/v1/workspaces/{id}/kasmvnc-config` | `GET /api/v1/workspaces/{id}/protocols/{protocol}/config` (404 when the template doesn't declare the protocol or it has no config) |
| Managed config keys | `GET /api/v1/meta/kasmvnc-managed-keys` | `managedConfigKeys` of each entry in `GET /api/v1/meta/protocols` (which gains other fields too). Its response is cached for one hour, so a browser may read a pre-upgrade body for up to an hour |
| Session capabilities | `kasmvncShowSidebar` | `extras.showSidebar` (`"true"` when the template's kasmvnc entry opts in). New: `unenforcedDenials`, the capabilities whose denial the session's protocol does not apply |
| Quota field (`GET /api/v1/me/quota`) | `kasmvncSidecarOverhead` | `sidecarOverhead` |
| Validation errors | The API ran its own copy of the template rules | The webhook's rules and order. Messages are unchanged, but the **first** error reported for a template with several problems can differ. A body that cannot be decoded already got a `400`; on endpoints that take a JSON body, the message now ends with the reason: `invalid JSON body: <reason>`. Update clients that match on error text |

## If you only use the portal

Reconnect after the upgrade. Open sessions end during the migration.
Bookmarked `/kasm/...` session URLs now answer 404: reopen the workspace
from the portal.

## Nothing to do

- Helm values and env names: `operator.kasmvncSidecar.*`,
  `operator.webhook.enabled`, `VNC_PW`, `WAAS_DESKTOP_PASSWORD`, the
  `waas-kasm-` / `waas-desktop-` Secret prefixes.
- The REST API version, `/api/v1`.
- The database: no migration.
- The image catalog schema.
- `vnc` and `rdp` templates that declare their protocols: same fields,
  minus `spec.port`, and the same produced objects, except for the
  `apiVersion` of their owner references.
- Protocol names (`vnc`, `rdp`, `kasmvnc`) and the connection token
  claims.
- `AudioPolicy` is now enforced on `kasmvnc` only. On guacd `vnc` and
  `rdp` it denies nothing; the session menu shows a warning instead.
- The KasmVNC key remap, hidden from the session menu before, is shown as
  unavailable, with its reason.
- `spec.imageProfile` (`user`, `uid`, `gid`) is new and **optional**. It
  overrides the protocol's default user and the kasmvnc sidecar's
  1000/1000 fallback identity. Templates without it behave as before. Set
  it only when the image's user or uid differs from the default; the
  image must already have that user.
- guacd `audio-servername` is platform-managed, like `hostname` and
  `port`: vnc always gets the session host. A template or user value is
  still accepted, but ignored. Removing it from templates is cleanup.

The exhaustive list of changes is the
[before/after matrix of ADR 0005](https://github.com/XoRHub/waas/blob/v0.8.0/docs/adr/0005-protocol-driver-contract.md#beforeafter-matrix)
in the waas repository.
