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
- **Plan a maintenance window**, with user access stopped from the last
  export to the re-apply: a Workspace created or changed after the
  export is lost at the deletion (see [step 4](#migrate)).
- Home volumes survive, provided you follow the [procedure](#migrate) in
  order.

:::danger Back up before you start
The converter is a best-effort helper, not an infallible one, and a
migration can lose a Workspace or its home volume. Before the first
destructive step (step 4):

- Keep the raw export of the four WaaS kinds (`export.yaml`, unconverted,
  from the last export made just before step 4) somewhere safe.
- Back up the home volume data with what your cluster offers (volume
  snapshots, your storage backend's own backup, or a cluster backup
  tool). The 0.7 operator retains a home volume only if you follow the
  procedure in order: the 0.7 operator still running when the Workspaces
  are deleted, no `waas.xorhub.io/delete-home: "true"` annotation, and
  no target namespace deleted by hand.
- Back up the API server's PostgreSQL database (users, sessions, audit
  rows), even though 0.8 needs no database migration.

The converter never talks to the cluster, so it cannot protect your
data: the destructive steps are your own commands.
:::

:::info Converting manifests
A [converter script](#convert-the-export) rewrites the export for you
and reports what it cannot fix. [If you write templates](#if-you-write-templates)
below is the field-by-field reference of what it does, and what to
change in manifests you keep elsewhere (GitOps).
:::

| If you... | Go to |
|---|---|
| Write templates (or any WaaS manifest) | [If you write templates](#if-you-write-templates) |
| Run a custom ingress, proxy, WAF, or alerts | [If you run infrastructure around WaaS](#if-you-run-infrastructure-around-waas) |
| Use the REST API | [If you use the REST API](#if-you-use-the-rest-api) |
| Only use the portal | [If you only use the portal](#if-you-only-use-the-portal) |

Everyone follows the [migration procedure](#migrate).

## Migrate

Take the [backups](#am-i-affected) first. Steps 1 and 4 run destructive commands, and neither the converter's
commands nor the ones below name a `--context`: they act on the current
kube context, as do the export, CRD, `helm` and apply commands of steps
2, 5 and 6. Check `kubectl config current-context` before each step, or
pass `--context` (`--kube-context` for `helm`) everywhere. With GitOps, pause
auto-sync for the duration of the migration, and remove `delete-home`
and commit the converted manifests in Git too.

1. **With 0.7.x still running**, make sure no Workspace carries the
   `waas.xorhub.io/delete-home: "true"` annotation: such a Workspace has
   its home volume deleted with it at step 4. To find them, run steps 2
   and 3 first: the converter reports each such Workspace as `must-fix`,
   with the command that removes the annotation from the live object.
   Run those commands before step 4.

   A template's `placement.cleanup` needs no change: the cleanup policy
   of a namespace is fixed when the namespace is created, and the
   operator never deletes a namespace that still holds a retained home
   volume. Editing it now only affects namespaces created afterwards.
2. Export every WaaS custom resource:

   ```sh
   kubectl get workspaceimages.waas.xorhub.io,workspacepolicies.waas.xorhub.io,workspacetemplates.waas.xorhub.io,workspaces.waas.xorhub.io \
     -A -o yaml > export.yaml
   ```

3. Convert the export for `v1alpha2` with the
   [converter script](#convert-the-export), and fix every `must-fix`
   item it reports, including the
   [refused resources](#resources-refused-at-re-apply). Keep
   `export.yaml`: it is your backup. `kubectl`
   refuses a `v1alpha2` object that still carries a removed field
   (`strict decoding error: unknown field "spec.kasmvncConfig"`, or
   `field not declared in schema` with server-side apply). Do not get
   around it with `--validate=false`: the API server would store the
   object and **silently drop** the field, as would a client that does
   not validate.
4. **Stop user access, then export and convert again.** The portal and
   the API keep running during steps 1 to 3, and a Workspace created or
   changed after the export is lost at the deletion below. Stop user
   access now, for example by scaling the api-server and wwt Deployments
   to 0 or by blocking the ingress, but **leave the 0.7.x operator
   running**: it retains the home volumes at the deletion. Then, after
   the `delete-home` commands of step 1, run the export of step 2 and the
   converter of step 3 again, so that `converted.yaml` reflects the final
   state. This last `export.yaml` is the backup to keep (export to
   another file name if you also want to keep the earlier one).

   **Delete the Workspaces** while the 0.7.x operator still runs: it
   retains each home volume. Wait until
   `kubectl get workspaces.waas.xorhub.io -A` lists none (the 0.7.x
   operator finalizes each one). If you upgrade WaaS with `helm upgrade`,
   now apply the fix in the warning of step 5. Then delete the other
   WaaS resources. Wait until the workloads, Services, Secrets and
   ConfigMaps the operator created are gone, then delete the four WaaS
   CRDs. Deleting the CRDs too early leaves those objects orphaned.

   ```sh
   kubectl delete workspaces.waas.xorhub.io -A --all
   kubectl get workspaces.waas.xorhub.io -A   # until it lists none
   # Only if you upgrade with helm, see the warning of step 5.
   # Save the values of the current revision, once, before the fix:
   helm get values <release> -n <namespace> -o yaml > waas-values.yaml
   # The fix (the chart of the version you run now, not the 0.8 one):
   helm upgrade <release> oci://ghcr.io/xorhub/waas/charts/waas \
     --version <current-chart-version> -n <namespace> -f waas-values.yaml \
     --set defaultPolicy.enabled=false --set adminPolicy.enabled=false \
     --set catalogs.waasImages.enabled=false --set catalogs.kasm.enabled=false
   kubectl delete workspacetemplates.waas.xorhub.io,workspacepolicies.waas.xorhub.io,workspaceimages.waas.xorhub.io -A --all
   # until it lists nothing:
   kubectl get deployments,statefulsets,pods,services,secrets,configmaps -A \
     -l 'app.kubernetes.io/managed-by=waas-operator,waas.xorhub.io/pull-secret!=true'
   kubectl delete crd workspaces.waas.xorhub.io workspacetemplates.waas.xorhub.io \
     workspacepolicies.waas.xorhub.io workspaceimages.waas.xorhub.io
   ```

   The operator labels what it creates for a Workspace
   `app.kubernetes.io/managed-by=waas-operator`. What that command leaves
   out stays, as expected: the retained home volumes (PVCs), the image
   pull Secrets it copies into a placed namespace (labelled
   `waas.xorhub.io/pull-secret=true`), and the namespaces themselves with
   their ResourceQuota and NetworkPolicy.

   With KubeVirt (Windows) workspaces, also wait until
   `kubectl get virtualmachines.kubevirt.io -A -l app.kubernetes.io/managed-by=waas-operator`
   lists nothing before you delete the CRDs (run it on its own: it fails
   on a cluster without the KubeVirt CRD).

5. Apply the 0.8 CRDs, then upgrade WaaS to 0.8 the way you deploy it,
   with your original values (with Helm, the `waas-values.yaml` saved at
   step 4, without the four `--set` of the fix; see the
   [Upgrade section](index.md#upgrade)).

   :::warning `helm upgrade` fails after the CRDs are replaced
   If you upgrade with `helm upgrade`, the 0.8 upgrade can fail with:

   ```text
   Error: UPGRADE FAILED: unable to build kubernetes objects from current release manifest: resource mapping not found for name: "waas-images" namespace: "waas" from "": no matches for kind "WorkspaceImage" in version "waas.xorhub.io/v1alpha1"
   ```

   The 0.7 chart creates WaaS objects itself (by default the `default`
   WorkspacePolicy and the `waas-images` WorkspaceImage), and Helm's
   record of the 0.7 release lists them as `waas.xorhub.io/v1alpha1`, a
   version that no longer exists once the CRDs are replaced. Rendering
   with `helm template` (GitOps) is not affected.

   To avoid it, at step 4, after the Workspaces are gone and before you
   delete the other resources and the CRDs:

   1. Save the values of the current revision:
      `helm get values <release> -n <namespace> -o yaml > waas-values.yaml`.
      The file holds exactly the values you supplied (`-f` files and
      `--set` flags merged), not the chart defaults, so it works whether
      you installed with one values file, several, or `--set`. Run it
      once, before the fix: run after it, it would capture the fix.
   2. Run one last `helm upgrade` with the chart version you run now (the
      `CHART` column of `helm list`), same release, `-f waas-values.yaml`,
      plus `--set` of `defaultPolicy.enabled=false`,
      `adminPolicy.enabled=false`, `catalogs.waasImages.enabled=false`
      and `catalogs.kasm.enabled=false` (the commented `helm upgrade` of
      step 4). The four `--set` flags go on the command line, so
      `waas-values.yaml` itself stays as it was. Like every command of
      this procedure, it must carry your namespace (`-n`), which the
      example of the Upgrade section leaves out.

   Helm then deletes these objects while the 0.7 CRDs still exist and
   drops them from its record; the 0.8 chart creates them again, provided
   you give it your original values. Your export still holds their 0.7
   copy, reported `check` as owned by a Helm release: remove them from
   `converted.yaml` before step 6, unless you customised them outside the
   Helm values and want that copy back. A kept copy of the `waas-images`
   WorkspaceImage still points at the 0.7 catalog: the 0.7.0 chart
   renders its `spec.catalog.from.url` ending in
   `catalogs/0.7/catalog.yaml` (`catalogs/0.7/catalog-kasmweb.yaml` for
   the `kasm` one) unless you set `catalogURL`. Change that URL to the
   0.8 catalog (`catalogs/0.8/`) before you apply the copy, or drop the
   copy and let the 0.8 chart create its own.

   Upgrade to 0.8 with `-f waas-values.yaml` and **without** the four
   `--set` flags of the fix, not with `--reuse-values` and not with no
   values at all: Helm then reuses the values of the previous revision,
   the fix, with these four objects switched off. The 0.8 chart would
   create no `default` WorkspacePolicy, so non-admin users cannot create
   workspaces (fail-closed), and no `waas-images` catalog.

   The same failure hits **every Helm release that holds WaaS objects**,
   not only the WaaS chart: for example a chart of your own that
   templates your WorkspaceTemplates (the converter reports their objects
   `check`, owned by that release). Give each such release the same
   treatment: at step 4, before the CRDs are deleted, run a last
   `helm upgrade` of that release that no longer renders them (remove the
   WaaS objects from its templates or values for that revision), then
   add them back, rewritten for `v1alpha2`, once the 0.8 CRDs are
   installed.

   The core of this procedure, the Helm fix included, was verified end to
   end on a test cluster, from 0.7.0 to 0.8, with every Workspace paused:
   no desktop session was started. The freeze and re-export, the
   `helm get values` step and the handling of your own Helm releases were
   not run there.
   :::

6. Re-apply the converted resources (`kubectl apply -f converted.yaml`,
   as a caller listed in `operator.policyBypass`, see
   [below](#resources-refused-at-re-apply)). A re-created Workspace with the
   same workload name, target namespace and owner re-adopts its retained
   home volume, and a template that asks for a larger size grows it.
   Leave out the objects the 0.8 chart created again (reported `check`,
   owned by a Helm release): re-applying their 0.7 copy overwrites the
   chart's version. Then restore user access.

Each re-created Workspace gets a **new UID**. The session history and
audit rows in the database stay, but past sessions keep the old UID and
no longer point at a live workspace.

## Convert the export

The converter is a single Python file. Run it with
[uv](https://docs.astral.sh/uv/), which installs its one dependency
(PyYAML) on its own, or with `python3` if PyYAML is installed. It reads
the export offline and never contacts the cluster.

It is a best-effort helper: it converts the WaaS custom resources only,
and does not upgrade WaaS itself. The 0.8 admission webhook remains the
authority on what the cluster accepts.

```sh
curl -fsSLO https://raw.githubusercontent.com/XoRHub/website/main/scripts/waas-migrate-0.8.py
uv run --script waas-migrate-0.8.py export.yaml -o converted.yaml
# or: python3 waas-migrate-0.8.py export.yaml -o converted.yaml
```

The URL tracks the `main` branch, so the script can change between two
runs: download it again before each migration attempt.

It accepts several files, or `-` for standard input, and writes to
standard output without `-o`. It refuses an `-o` file that is also an
input, so it never overwrites your export. The output holds the images, policies,
templates, then the Workspaces, in `v1alpha2`, ready for
`kubectl apply`. Objects that are not WaaS `v1alpha1` (already
`v1alpha2`, or another kind) pass through unchanged.

What it does:

- sets `apiVersion: waas.xorhub.io/v1alpha2` on every WaaS object;
- removes what the cluster populates (`status`, `uid`,
  `resourceVersion`, `generation`, `creationTimestamp`,
  `managedFields`, `finalizers`, the
  `kubectl.kubernetes.io/last-applied-configuration` annotation, owner
  references to `v1alpha1` objects), and keeps everything else:
  each Workspace's `workloadName`, `targetNamespace` and `owner`, so it
  re-adopts its home volume, and its `waas.xorhub.io/username`,
  `groups` and `role` annotations, which the operator reads for policy
  resolution, placement and admin overrides;
- rewrites templates as described in
  [If you write templates](#if-you-write-templates): it removes
  `spec.port`, adds the protocol 0.7 synthesized to a template that
  declares none, moves `kasmvncConfig` and `kasmvncShowSidebar` to the
  `kasmvnc` entry, and moves the home volume fields. It drops an
  explicit `storageClassName: ""` and the KasmVNC fields of a template
  with no `kasmvnc` entry;
- removes the `waas.xorhub.io/delete-home` annotation from Workspaces.

It never invents a fix: what it cannot convert safely is left as is and
reported. The report, on standard error, lists each object
(`Kind/namespace/name`) with one line per finding, then the counts:

| Level | Meaning |
|---|---|
| `converted` | Done, for your information |
| `check` | Converted, but review it: a protocol entry was added, a field was dropped, the KasmVNC home path changes, or a Helm release owns the object (see step 6) |
| `must-fix` | Fix it before going on: the 0.8 admission webhook refuses the object, or the live cluster needs an action |

The exit code is `0` when nothing is left to fix, `2` when the output
was written but `must-fix` items remain, and `1` on a usage, read or
parse error.

`must-fix` items:

- **A Workspace with `waas.xorhub.io/delete-home: "true"`**: the
  converted file no longer carries it, but the **live** object still
  does. Run the reported command
  (`kubectl annotate workspace.waas.xorhub.io -n <namespace> <name> waas.xorhub.io/delete-home-`)
  **before step 4**, or deleting the Workspace deletes its home volume.
- The [refused resources](#resources-refused-at-re-apply) below: edit
  `converted.yaml` (or fix the object and export again).
- A `malformed` object (a field of an unexpected type, for example a
  protocol entry that is not a mapping): it is written unchanged, still
  `v1alpha1`, and counted as `malformed`, not `converted`, in the
  summary. Fix it in the export and convert again.

Running the converter on an edited `converted.yaml` checks nothing: its
objects are already `v1alpha2`, so they pass through unchanged. To
re-run the checks, fix the live objects and export again; otherwise
verify your edits by hand, and the 0.8 webhook refuses what is still
wrong at the re-apply.

A `check` on `spec.homeVolume.mountPath` means a `kasmvnc` template
had no `homeMountPath`: see the KasmVNC home path warning under
[Home volume](#home-volume). The converter does not set it for you.

A `check` on `metadata` means a Helm release owns the object (the
`meta.helm.sh/release-name` annotation or the
`app.kubernetes.io/managed-by: Helm` label). The converter keeps it,
since a chart of your own may own it: if that release's chart creates
it again, remove it from `converted.yaml` before applying (see step 6
and the Helm warning of step 5).

## Resources refused at re-apply

The admission webhook is on by default (`operator.webhook.enabled`), and
it refuses these 0.7.x objects. Fix them before re-applying:

- a Workspace whose `overrides.env` uses `valueFrom`, for any variable
  (the desktop password `VNC_PW` / `WAAS_DESKTOP_PASSWORD` included):
  use a literal value or drop the entry. This applies to every caller,
  `operator.policyBypass` included;
- a template that combines `kasmvnc` with `vnc` or `rdp`;
- a `kasmvnc` template whose `env` lists a name the operator manages
  (for example `KASM_SVC_AUDIO`). The converter checks a copy of the
  operator's list, which may lag behind it; the webhook is the
  authority, and its refusal names each offending variable
  (`env must not set …: operator-owned on kasmvnc containers`);
- a template with no protocol, or with an explicit
  `storageClassName: ""`, unless converted: the converter adds the
  protocol and drops the empty class;
- a template still declaring `ssh`, which is not a protocol of the CRD
  (the schema refuses it; the 0.7.0 schema already did).

The Workspace webhook also checks that `spec.owner` matches the caller
and that the owner's policy allows the workspace, unless the caller is
listed in `operator.policyBypass` (default `system:masters`). **Apply
the Workspaces as a caller listed in `operator.policyBypass`**, for
example with the admin kubeconfig (`system:masters`). Any other caller
is refused for a Workspace carrying the `waas.xorhub.io/username`,
`waas.xorhub.io/groups` or `waas.xorhub.io/role` annotation, as every
Workspace created through the portal does, even with the
`cluster-admin` ClusterRole (for example through an OIDC admin group).

Alternatively, you can set `operator.webhook.enabled: false` for the
duration of the migration and turn it back on afterwards. Prefer fixing
the resources: with the webhook off, the re-applied objects are stored
without any of these checks.

## Check the identity annotations of existing Workspaces

The `waas.xorhub.io/username`, `waas.xorhub.io/groups` and
`waas.xorhub.io/role` annotations are only meant to be written by the
api-server. The webhook enforces this for `role` too, except for
callers listed in `operator.policyBypass`. Workspaces that already
exist, and those re-applied by such a caller during the migration, are
not checked. GitOps appliers that create Workspaces for other owners
must be listed in `operator.policyBypass`.

After upgrading, list the Workspaces carrying `role: admin`. The
annotation records the platform role of the user who created the
Workspace, who can be an admin creating it for someone else:

```bash
kubectl get workspaces -A -o jsonpath='{range .items[?(@.metadata.annotations.waas\.xorhub\.io/role=="admin")]}{.metadata.namespace}/{.metadata.name}{"\t"}{.spec.owner}{"\t"}{.metadata.annotations.waas\.xorhub\.io/username}{"\n"}{end}'
```

An empty `username` annotation means the Workspace was not created
through the portal, for example by a GitOps applier. Check that each
such Workspace, and each one whose owner is not a platform user, is one
you expect. The annotations are immutable: delete and recreate a
Workspace you do not recognize.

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
| Sidecar overhead | `kasmvncSidecarOverhead` in `GET /api/v1/me/quota` | Removed from `GET /api/v1/me/quota`, no alias. Each template of `GET /api/v1/workspace-templates[/{name}]` carries `sidecarOverhead: {cpu, memory}` (the `kasmvnc-sidecar`, plus the template's own sidecars and restartable init containers), absent when nothing runs beside the desktop |
| Policy `limits.perWorkspace` (admin policy endpoints) | A flat `cpu`, `memory`, `home` map | The same keys and values, in a different JSON key order, plus the nested `sidecars: {cpu, memory}`. `GET /api/v1/me/quota` keeps its flat `perWorkspace` map |
| Template writes (`POST`/`PUT /api/v1/workspace-templates`) | `data` only | May also carry a top-level `warnings: [string]` next to `data` (omitted when empty) |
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
