---
sidebar_position: 6
title: Volumes
description: Home volume retention, reuse and storage quotas.
---

# Volumes

By default every workspace gets a **home volume** — a PVC mounted at the desktop
user's home directory (default `/home/waas_user`, `/home/kasm-user`
on a `kasmvnc` template or `/config` on a `selkies` one; configurable per template via
`spec.homeVolume.mountPath`). It is the only thing that survives
pod restarts, pauses, image changes… and, by default, workspace
deletion.

That "only" is load-bearing: a package installed with `apt` goes to the
container layer and is gone on the next restart. The waas-workspace-images
desktops ship **mise** for exactly this reason — it installs runtimes
and CLI tools under `~/.local/share/mise`, on the volume, so they
persist with the rest of the home (see
[Workspace images](../images/index.md#installing-tools-that-survive-a-restart)).

A template can also opt out of persistence altogether: see
[Ephemeral home](#ephemeral-home). The rest of this page describes the
persistent default.

## Retention model

The PVC is the source of truth — no separate database of volumes. A
**retained volume** is a WaaS-managed home PVC whose workspace no
longer exists, identified by its labels and annotations:

| Key | Role |
|---|---|
| label `app.kubernetes.io/managed-by: waas-operator` | platform-managed object |
| label `waas.xorhub.io/owner: <user id>` | owner (quota key) |
| label `waas.xorhub.io/retained: "true"` | detached from a deleted workspace |
| annotation `waas.xorhub.io/origin-workspace` | display name of the workspace it came from |
| annotation `waas.xorhub.io/retained-at` | detachment date (RFC 3339) |

The per-workspace labels (`waas.xorhub.io/workspace`,
`waas.xorhub.io/workspace-namespace`) are removed on detachment.

```
creation ──► home PVC "<workload>-home"
   │
workspace deletion
   │
   ├── keep volume (DEFAULT) ── the PVC is DETACHED, not deleted
   │     still yours, still counted against your storage quota
   │     │
   │     ├── reuse: create a new workspace "from an existing volume"
   │     │     (same owner, same target namespace — a PVC is namespaced)
   │     │
   │     └── delete it later: portal Volumes tab (or admin Fleet → Volumes)
   │
   └── delete volume (EXPLICIT opt-in in the deletion dialog)
         the PVC is deleted along with the workspace
```

Two deliberate consequences:

- **Deleting through GitOps keeps the data**: `kubectl delete` / ArgoCD
  prune of a `Workspace` never carry the opt-in, so they always retain
  the volume. Applying `homeVolume.enabled: false` to a template is the
  exception: it [deletes volumes](#ephemeral-home).
- **A policy TTL deletes the volume**: `lifecycle.maxLifetime` deletes
  the workspace _and_ its home on expiry — reclaiming storage is
  precisely what a TTL is for.

![Placeholder — Volumes tab listing retained volumes](/img/placeholders/volumes-tab.png)

## Reusing a volume

At creation, pass the retained volume's name:

```yaml
spec:
  templateRef: ubuntu-desktop
  homeVolumeName: my-old-workspace-home # "start from an existing volume"
```

The webhook checks: same owner, volume actually retained, same target
namespace. The operator then re-labels the volume as live. A retained volume
that another workspace already names is refused.

:::caution After a placement-pattern change
"Same target namespace" is a hard constraint — a PVC is only attachable
where it lives. Volumes retained under a previous
[pattern](placement#how-the-target-namespace-is-resolved) (a shared
`waas-workspaces`, for instance) do **not** appear when the new
workspace resolves to another namespace, such as `waas-<user>`. Moving
them is a storage operation outside the platform's scope: use the usual
tooling (VolumeSnapshot, or a backup/restore round-trip with Longhorn,
Velero or equivalent).
:::

### Which existing claim a workspace reuses {#owner-label}

A workspace whose home PVC name already exists reuses that claim, with
its data, only when **both** hold:

- its `waas.xorhub.io/owner` label is the workspace's `spec.owner`. A
  claim **without** that label is refused too: the operator sets it on
  every home volume it creates;
- it is not the current home of another existing workspace.

Otherwise the workspace goes `Failed` with the reason
[`NameConflict`](../troubleshooting.md#name-conflict) and the claim is left
as it is. To hand over a claim you created or restored yourself, label it
with the owner's id; the workspace recovers on its own:

```sh
kubectl -n <target-namespace> label pvc <workload>-home waas.xorhub.io/owner=<spec.owner>
```

Whoever that owner is gets the data on the volume: check whose it is
first.

## The template's home volume

One block of the template, `spec.homeVolume`, sets where the pod mounts
the home and the claim new volumes are created from:

```yaml
spec:
  homeVolume:
    mountPath: /home/waas_user        # default: /home/kasm-user (kasmvnc), /config (selkies), /home/waas_user otherwise
    volumeClaimTemplate:
      metadata:                       # labels and annotations only
        labels:
          recurring-job.longhorn.io/source: enabled
      spec:                           # a PersistentVolumeClaim spec
        storageClassName: longhorn    # absent = the cluster's default class; "" is refused
        accessModes: [ReadWriteOnce]  # absent = ReadWriteOnce
        resources:
          requests:
            storage: 20Gi             # absent = 10Gi
```

:::note
Upgrading from 0.7.x? `homeSize`, `storageClassName`, `homeMountPath`
and `homeVolume.labels` / `.annotations` moved into this block: see
[Upgrading to 0.8](../installation/upgrade-0.8.md).
:::

The claim `spec` applies **when a home volume is created**. On
template updates:

- the **storage class cannot change** once set (unset to set is
  allowed); leave it unset to use the cluster's default class;
- the **size can only grow**; growing it **expands the existing home
  volumes in place** (see [below](#expanding-existing-volumes));
- the other claim fields (`accessModes`, …) apply to new volumes only.

These two refusals apply on **update only**: a new template may declare
any class and size. To change the class or shrink the size, create
another template.

`volumeMode: Block` and an explicit `storageClassName: ""` are refused
on create and update alike (on a PVC, `""` means "no class", not the
default class).

WaaS does not vet `volumeName`, `selector`, `dataSource` or
`dataSourceRef`: they reach Kubernetes as written, and which volume or
snapshot a claim may bind or clone is the cluster's to control (RBAC on
templates, storage classes, admission policies). A template that pins
`volumeName` can only ever provision one workspace.

`mountPath` must be an absolute path of at least 3 characters, without a
trailing slash.

Changing `mountPath` only affects pods rolled out afterwards.

### Expanding existing volumes

When the template's size (absent counts as 10Gi) is larger than what an
existing home PVC requests, the operator raises that PVC's storage
request at the next reconcile of its workspace, running or paused.
Nothing else in the claim is touched, and a volume is never shrunk.

- **Which volumes.** The volume a workspace was provisioned with,
  including one it took over by name (a kept volume re-attached to a
  re-created workspace grows to the template's size). **Not expanded**:
  a volume attached through `spec.homeVolumeName`, which keeps the size
  it was adopted with; a claim not `Bound` yet (expanded once bound); a
  retained volume no workspace holds.
- **Refusals.** The API server must accept the change: the storage
  class needs `allowVolumeExpansion: true`, and a namespace
  ResourceQuota, a LimitRange or missing RBAC can refuse it too. A
  refusal becomes a `HomeVolumeExpansionRefused` Warning event with the
  API server's reason, and the workspace keeps running on its current
  volume.
- **Retries.** The request is retried at the next reconcile of the
  workspace, not on a timer, and PVCs and storage classes are not
  watched: after fixing the cause, nothing happens until something
  triggers a reconcile (a pod change, an edit of the workspace or its
  template, a pause and resume, an operator restart).
- **Completion.** The resize itself is the storage driver's. A
  `HomeVolumeExpanded` event records the request (old and new size),
  not its completion: follow the PVC's `status.capacity` and conditions.
  Depending on the driver, the filesystem only grows while the volume
  is mounted, so a paused workspace may see the new size at its next
  start.
- **Fleet cost.** Growing a template's size grows every one of its
  workspaces' volumes, with no quota re-check: an owner pushed past
  their aggregate storage cap really holds that storage, and is refused
  new workspaces, resumes and settings changes.
- **Smaller template size.** A volume larger than its template's size keeps
  its own. The admin Fleet view flags it, and saving the template warns
  without blocking.

### REST API and portal

`/api/v1/workspace-templates` carries the same block under the same
names. Two differences from the CR, in both directions: an empty
storage class is treated as unset, and an empty block as absent. The
API therefore stores a `""` class it receives as no class, and serves a
CR holding `""` without the field, so saving such a template from the
portal drops the `""`. New claims then use the cluster's default class,
and a template that relied on a static `selector` pool sees its new PVCs
stay `Pending`.

The template editor has controls for the size, the storage class, the
mount path and the claim's labels and annotations. Its **Home volume**
tab (persistent home only) also edits the whole claim `spec` as YAML,
for `accessModes`, `volumeName`, `selector`, `dataSource` and the rest.
The size and storage class there are the same values as in the General
tab, and both sides stay in step. The YAML is passed through as written
and the rules above still apply, with two exceptions: a field that is not
part of a `PersistentVolumeClaimSpec` is refused, and an empty
`storageClassName` counts as unset. A storage request must be greater
than zero. YAML that does not parse to a mapping blocks the save. Editing the size or the storage class in the General
tab rewrites the YAML, dropping its comments. Comments are never stored.

### Claim labels and annotations

The driving use case for `volumeClaimTemplate.metadata` is storage
machinery driven by PVC labels — e.g. enrolling every home into
Longhorn recurring backup jobs:

```yaml
spec:
  homeVolume:
    volumeClaimTemplate:
      metadata:
        labels:
          recurring-job.longhorn.io/source: enabled
          recurring-job-group.longhorn.io/backup-daily: enabled
```

Like
[namespace metadata](placement.md#namespace-metadata) and the
[workload object's metadata](placement.md#workload-metadata), homeVolume
metadata is **synced in place on every reconcile**. Editing the template enrolls volumes provisioned
long ago without touching the workspaces — and since PVC metadata sits
outside the pod-template fingerprint, enabling a backup never restarts
a desktop.

Removals propagate too. The operator records the keys it stamped in a
ledger annotation on the PVC (`waas.xorhub.io/template-meta`); a key
dropped from the template is removed at the next reconcile, while keys
an admin set on the PVC by hand are never in the ledger and never
touched. The usual [reserved-domain denylist](placement.md#reserved-metadata-domains)
applies (`longhorn.io` is deliberately allowed) and operator-owned
labels always win.

Retained volumes keep their metadata and ledger — a detached volume
still holds the user's data, exactly the one worth keeping in the
backup rotation. It is _not_ re-synced while detached (no workspace
reconciles it); the next adoption converges it against the adopting
template, removing the old template's ledgered keys and stamping the
new ones.

This surface is admin-only by design: there is no overridable field
for it, because PVC labels drive platform machinery (backup, DR), not
user preference.

## Ephemeral home

`spec.homeVolume.enabled: false` gives the workspaces of a linux
template an [`emptyDir`](https://kubernetes.io/docs/concepts/storage/volumes/#emptydir)
instead of a PVC, at the same mount path. Absent means `true`: existing
templates are unchanged.

```yaml
spec:
  homeVolume:
    enabled: false
    mountPath: /home/waas_user   # optional, same defaults as above
    emptyDir:                    # optional, the Kubernetes emptyDir block
      sizeLimit: 5Gi             # absent = no limit
      medium: Memory             # absent = the node's disk
```

In the template editor, clear **Persistent home**: the size, storage
class and PVC metadata controls give way to the size limit and the
storage medium.

:::danger Turning it off deletes data
Changing `enabled` from `true` to `false` **permanently deletes the home
volumes of the template's workspaces**, a volume re-attached with
`spec.homeVolumeName` included. There is no undo: back up what matters
first.

- The same happens when a workspace is moved to such a template
  (`spec.templateRef`), or when a template is re-created with
  `enabled: false` under a name workspaces still reference.
- A paused or stopped workspace loses its volume at once.
- A running one keeps it until its next pause (the policy's idle suspend
  included), scheduled stop or manual reload. Until then its card shows **update pending** with a warning, and
  a `HomeVolumeDeletionPending` Warning event is emitted. Until then, a
  Deployment or StatefulSet pod that Kubernetes replaces on its own keeps
  the volume; a bare `Pod` workload switches as soon as it is recreated.
- Each deletion emits a `HomeVolumeDeleted` event.
- A workspace the operator cannot currently start (Pod Security or
  registry pull secret refusal) keeps its volume and shows no warning
  until that is fixed; the deletion then applies.
- [Retained volumes](#retention-model) are never touched.

The editor asks for confirmation, `kubectl` or GitOps receive an
admission warning, and the portal asks again before a pause or reload
that would delete a volume. Turning it back to `true` gives new, **empty**
volumes, with two exceptions: a volume still awaiting deletion is kept as
it is, and a [retained volume](#retention-model) already named
`<workload>-home` (a workspace re-applied by `kubectl` or GitOps) is taken
over with its data.
:::

What to expect from an ephemeral home:

- **Its content is lost** at every pause (idle suspend included),
  scheduled stop, reload and pod
  replacement (eviction, node drain). A container restart inside the same
  pod keeps it.
- **No size limit by default**: it can fill the node's disk. Set
  `sizeLimit`; Kubernetes **evicts the pod** that exceeds it. With
  `medium: Memory` the files also count against the containers' memory
  limits.
- **It weighs nothing in storage quotas**, and neither `sizeLimit` nor the
  policy's per-workspace `home` cap applies to it.
- Deleting the workspace has no volume to keep, and no retained volume can
  be attached (`spec.homeVolumeName` is refused). A volume still awaiting
  deletion is the exception: the usual keep/delete choice applies, and a
  kept one is retained. A policy TTL deletes it.
- `volumeClaimTemplate` is ignored.
- **Windows** templates refuse `enabled: false`: the VM needs its volume.
  An existing Windows template cannot switch to another OS with
  `enabled: false` either: create a new template.

## Quotas

Retained volumes count against the policy's aggregate **storage** quota
exactly as attached ones do (never against `maxWorkspaces` or compute).
The portal home page shows `used / limit` with a "of which X retained"
breakdown. The admission check, the operator and the portal count a home
volume the same way, from the size its PVC requests:

| Home volume | Counted at |
|---|---|
| attached with `spec.homeVolumeName` | its **own** size, larger or smaller than the template's: it is never resized |
| the workspace's own `<workload>-home` | the **larger** of its size and the template's, since it is [expanded](#expanding-existing-volumes) to the template's |
| retained, not attached | its own size |
| [ephemeral home](#ephemeral-home) | nothing |

A retained volume that a workspace reuses is counted once, with that
workspace. The volume kept from a workspace still being deleted counts too.

An owner over the storage cap can still pause or delete, but cannot create,
resume or change a workspace. Delete retained volumes, or delete a workspace
together with its volume, or ask an administrator to raise the cap.

## REST API

- `DELETE /api/v1/workspaces/{id}?keepVolume=true|false`: absent means
  `true`, the volume is kept.
- `POST /api/v1/workspaces` accepts `homeVolumeName` to start from a
  retained volume.
- `GET /api/v1/volumes` and `DELETE /api/v1/volumes/{namespace}/{name}`:
  the caller's own retained volumes.
- `GET /api/v1/admin/volumes` and
  `DELETE /api/v1/admin/volumes/{namespace}/{name}`: every retained
  volume, for admins; deletion is audited.
