---
sidebar_position: 2
title: Day-2 administration
description: What the platform admin actually does day to day — the two portal views, routine maintenance, and the commands behind them.
---

# Day-2 administration

Once WaaS is installed and governance is seeded, running the platform
is mostly _reviewing_ — the operator reconciles, the sweepers pause and
clean up, the webhook enforces. This page maps what the two portal
views offer, then walks the routine tasks.

## The two views

### User view (the portal)

What every authenticated user gets:

- **Dashboard**: one card per workspace — phase, protocol, next
  scheduled transition ("⏰ next stop …"), the "update pending" reload
  badge, pause/resume/delete actions. Users can group cards into
  **folders** and open up to three desktops side by side (**split
  view**).
- **Creation dialog**: template picker (icons and descriptions synced
  from the catalog), sizing sliders pre-filled from the image or policy
  defaults (a template's own sizing applies if you leave the sliders
  untouched and it fits your limits), the resolved target namespace, and — only for users whose
  effective allow-list permits it — the **Advanced (template
  overrides)** panel.
- **Workspace detail**: Events panel (the CR's Kubernetes events
  aggregated with its children's), connection settings (protocol and
  the delegated guacd parameters, re-validated server-side at every
  connect). The dialog asks before dropping changes left unapplied in its
  other sections.
- **Volumes tab**: their retained home volumes — provenance, size,
  delete (with confirmation; retained volumes count against their
  storage quota).
- **Quota**: the home page shows used vs limits, with the "of which X
  retained" storage breakdown.

![Placeholder — user dashboard with workspace cards](/img/placeholders/dashboard.png)

### Admin view (the console)

Everything above, plus:

- **Fleet dashboard**: every workspace on the platform, with a
  **Volumes** tab (all retained volumes, audited deletion) and a
  **Remote workspaces** tab (owner, target, protocol, MAC/WoL, last
  connection — metadata only, never credentials).
- **Users page**: create/edit users, group chips (known groups =
  policy subjects ∪ existing users' groups, plus free entry), role
  management (beyond 200 users the list shows the first ones and says how
  many of the total are shown), and the **effective-policy debugger** — it replays the
  exact resolution the webhook performs: every candidate policy, its
  match outcome, the winner, tie warnings. Your first stop for any
  "why can't this user…" question.
- **Catalog editor** (`WorkspaceImage`) and **policy editor**
  (`WorkspacePolicy`): YAML editors pre-filled with the whole schema
  (generated server-side, never a stale hand-maintained template), plus
  the enable/disable kill-switch per image.
- **Usage** view for capacity questions.

![Placeholder — admin fleet dashboard](/img/placeholders/fleet-view.png)

![Placeholder — Users page with the effective-policy debugger](/img/placeholders/admin-users.png)

Remember the writing model: the console edits the CRs **directly**. If
those CRs are GitOps-managed, a console edit is a manual override the
next sync overwrites — for quick actions (disable an image, bump a
quota) that's fine, just mirror the change in Git.

## Routine tasks

### Catalog care

- **Approve a new image**: add the `WorkspaceImage` (console or Git),
  exact ref, digest pinned if you run per-image entries. Without the
  catalog entry, templates using the image fail with
  `ImageNotInCatalog`.
- **Emergency-disable an image** (CVE, misbehavior):

  ```sh
  kubectl patch wsi <name> --type=merge -p '{"spec":{"enabled":false}}'
  ```

  New workspaces are blocked instantly and paused ones can no longer be
  resumed; running ones keep working. If the image is actively dangerous,
  delete the workspaces using it from the Fleet view (their home volumes
  are retained).

- If you kept the bootstrap **registry-wide** entry, new official
  images appear in the picker on their own (catalog sync) — review the
  [waas-workspace-images releases](https://github.com/XoRHub/waas-workspace-images/releases) rather
  than the picker.
- **A new or repointed image syncs immediately** — console save or
  `kubectl apply`, both show the discovered entries within seconds, and
  the catalog table surfaces `lastSyncTime`, the entry count and
  `lastSyncError`. Use **Sync now** when the catalog file was
  re-published under the *same* URL (nothing can observe that), or to
  retry after a failed fetch. See [the sync
  triggers](bootstrap-governance#the-bootstrap-catalogs--what-approved-means-here).
- **A failed sync keeps the picker as it was**: the discovered entries
  stay untouched and only `lastSyncError` is set, so a registry outage
  never empties the picker. Each fetch gives up after 10 s. A **Sync
  now** that fails answers 502 with the error; the periodic pass retries
  on its own. A `registryAPI` source (the Kasm and linuxserver bootstraps) also fails on
  an unknown channel or a listing with no usable entry, see
  [the Kasm catalog](../images/index.md#kasm-registry-api).
- **The linuxserver source fails the same way**: the
  previous rows stay served and only `lastSyncError` says so. The source
  is **experimental** and off by default. Its specific cases are a listing with no Selkies desktop publishing the
  channel's tag, and a `registryURL` lacking `include_config=true`, which
  reads `the linuxserver registry listing carries no ports: use
  include_config=true`. See
  [the linuxserver catalog](../images/index.md#linuxserver-registry-api).
- **The api-server syncs at startup**, then every
  `apiServer.catalogSyncInterval` (6h by default; an invalid or
  non-positive value is logged as an error and falls back to 6h). A
  catalog read from a ConfigMap or Secret (`spec.catalog.from`) is not
  watched: a change to its content is picked up at the next pass or by
  **Sync now**, like a re-published URL.
- **What the portal makes of the catalog** (icons, the template
  editor's prefill, visibility): see
  [The catalog in the portal](../images/index.md#the-catalog-in-the-portal).

### Policy and quota care

- Quota changes are a policy edit — they apply to **new**
  creations/resumes immediately, running workspaces are untouched until
  their next spec change (grandfathering; they still count toward
  quotas).
- Diagnose access questions with the effective-policy debugger before
  touching priorities. An empty group mirror (user matched only by the
  `default` policy) means the user hasn't done an SSO login since the
  group was added — or needs an admin edit of their groups.
- Keep the priority conventions: 0 default, 100–999 groups, 1000+
  per-user exceptions, 10000 admins.

### Fleet hygiene

- **Stuck deletions**: a workspace in `Terminating` carries a
  `TeardownFailed` event/condition with the cause — fix the cause and
  deletion resumes alone; the finalizer bypass is a last resort
  ([procedure](../concepts/workspace-deletion.md#when-teardown-fails)).
- **Failed workspaces**: the `Ready` condition carries the denial
  reason code — the [troubleshooting table](../troubleshooting.md)
  maps each one to its fix.
- **Volumes**: retained volumes live until their owner (or you, from
  Fleet → Volumes, audited) deletes them — and they count against the
  owner's storage quota, so "quota full" complaints often end there.
- The waas repo ships `hack/audit-orphans.sh` for a periodic sweep of
  anything a bypassed finalizer or pre-feature deletion left behind
  ([how it decides](../concepts/workspace-deletion.md#when-teardown-fails)).

### People care

- With OIDC configured, the IdP is the source of truth: the groups
  claim overwrites the mirror at **every** SSO login, and
  `adminGroups` syncs the admin role. Local login stays available as
  break-glass unless you set `disableLocalLogin` (see
  [Configuration](../installation/configuration.md#authentication-oidc-sso)).
- Manual group edits (Users page) are the path when OIDC is not
  configured — and are overwritten at the user's next SSO login when it
  is.
- **Deleting a user** also removes their session history and remote
  workspaces, and is refused while they own workspaces or volumes. Their
  empty personal namespace is then removed (within about 30 seconds), so
  the same username can be used again. A namespace that still holds
  something is kept (`DeletedOwnerNamespaceKept` event): check it and
  remove it yourself. Custom resources are not checked: a namespace
  holding only those counts as empty and is deleted with them. For an
  account deleted before you upgraded to this behavior, a new account with
  the same username may still need an administrator to relabel the old
  personal namespace before it can create workspaces.
- **Keep a second administrator.** Demoting or deactivating the last
  active admin is refused, because nothing in the product could undo it —
  `WAAS_ADMIN_PASSWORD` only seeds an empty user table, so not even a
  redeploy brings the role back. Promote the replacement first; the
  order matters.
- **Editing your own account signs you out immediately**, by design: a
  role change, a deactivation or a password reset revokes every session
  of that account, yours included. From the console that means a
  self-demotion (the edit dialog carries role, quota and groups);
  deactivation and password reset are API-only on an existing account.
  Expect to sign in again — with the new rights — right after doing it.
  Editing *someone else's* account never touches your own session.

### Watching the platform

- **Audit**: the api-server journals who did what
  (`workspace.created/denied/…`, `catalog.image_*`, `policy.*`,
  volume and remote-workspace events) — append-only, with client IP.
- **Metrics/dashboards**: turn on `metrics.enabled` plus
  ServiceMonitor/PodMonitor and the bundled Grafana dashboards
  ([Configuration](../installation/configuration.md#observability));
  the metrics and scrape options are in [Observability](observability.md).
- **Events**: every admission decision and phase transition is a
  Kubernetes Event on the Workspace CR — `kubectl describe workspace`
  is always the ground truth.

### Upgrades

See [Installation, Upgrade](../installation/index.md#upgrade) for the
steps (the CRDs are applied separately, before `helm upgrade`), and
[Upgrading to 0.8](../installation/upgrade-0.8.md) when coming from 0.7.x.
Coming from 0.8.x, read
[Upgrading to 0.9.0](../installation/index.md#upgrading-to-09) first.
