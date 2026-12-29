---
sidebar_position: 7
title: Workspace deletion
description: What gets destroyed, what survives, and how to unblock a stuck teardown.
---

# Workspace deletion

Contract: deleting a `Workspace` destroys **everything** it owned — in
the cluster and in the platform database — except what the user
explicitly chose to keep (the home volume, when the workspace has one:
see [ephemeral home](volumes#ephemeral-home)). Deletion behaves
identically whatever triggered it: portal, `kubectl delete`, ArgoCD
prune, or a policy TTL.

## What is cleaned up, by whom

| Resource | Mechanism |
|---|---|
| Workload + Service in the CR's namespace | ownerReference (native cascade) |
| Workload + Service **placed** in another namespace | `waas.xorhub.io/teardown` finalizer (ownerReferences cannot cross namespaces) |
| Home PVC | finalizer, applying your keep/delete choice — see [Volumes](volumes) |
| ResourceQuota + NetworkPolicy of a placed namespace | never deleted one by one: they go with the namespace |
| Namespace (if `DeleteWhenEmpty`) | the operator's [namespace janitor](#namespace-janitor), once truly empty |
| An object of the same name that belongs to someone else | never touched: only objects labeled for this workspace are deleted (see [`NameConflict`](../troubleshooting.md#name-conflict)) |
| Session rows (database) | api-server — immediately on API deletion, by the [session sweeper](#sessions) otherwise |
| Credentials Secret of a [remote workspace](../guides/remote-workspaces) | api-server, when the remote workspace is deleted |

## Deletion sequence

```mermaid
sequenceDiagram
    participant U as Portal / kubectl / ArgoCD
    participant K as kube-apiserver
    participant O as operator (finalizer)
    participant J as namespace janitor
    participant A as api-server

    U->>K: DELETE Workspace (the portal records the delete-home choice)
    K-->>O: deletionTimestamp set (the finalizer holds the CR)
    O->>K: home PVC: delete (opt-in) or detach as retained
    O->>K: delete the placed workload and Service
    O->>K: remove the finalizer, the CR is gone
    Note over K: pods drain, objects disappear
    K-->>J: deletion events in the namespace
    J->>K: empty and DeleteWhenEmpty? delete the namespace
    A->>A: close open sessions (immediately on API delete, sweeper otherwise)
```

## Namespace janitor

A template's `placement.cleanup` (`Retain` by default, or
`DeleteWhenEmpty`) is frozen on the namespace when the operator creates
it, in the `waas.xorhub.io/cleanup` label. The janitor reads that
label, never the template, so deleting or editing the template later
changes nothing for existing namespaces.

The janitor deletes a namespace only when **all four** hold:

1. it carries the operator's `app.kubernetes.io/managed-by` label;
2. its cleanup label is `DeleteWhenEmpty`;
3. no Workspace targets it, terminating ones included;
4. it holds no object WaaS manages — a **retained home volume** keeps
   its namespace alive, and deleting that volume later re-triggers the
   janitor.

A namespace the operator created that lacks the cleanup label gets it
back-filled from the template the next time a workspace is reconciled
into it; until then the janitor treats it as `Retain`. An existing
label is never changed.

These conditions do not apply to a **deleted account**: its empty personal
namespaces are removed whatever their cleanup label (see
[Deleting a user](../admin/daily-operations.md#people-care)).

## Sessions

Deleting a workspace (or a remote workspace) through the API closes
its open sessions immediately. Deletions the API never sees (kubectl,
ArgoCD prune) are covered by the api-server's **session sweeper**: any
open session whose workspace or remote workspace no longer exists is
closed and audited as `session.orphan_ended`.

The same sweeper ends KasmVNC sessions that stopped sending a heartbeat
(after a 30 s grace), audited as `session.stream_ended`. A guacd
end-of-session callback lost to a wwt crash is only cleaned up when its
workspace is deleted.

The sweeper runs every minute. `WAAS_SESSION_SWEEP_INTERVAL` (a Go
duration; `0` disables the sweeper) is an environment variable, not a
chart value: set it through
[`apiServer.extraEnv`](../installation/configuration.md#extra-env-volumes-and-mounts).

## When teardown fails

A failing teardown is **never silent**: every attempt emits a Warning
event `TeardownFailed` on the CR and sets the `Ready` condition with
the cause — visible in `kubectl describe workspace` and on the portal
card. Retries continue with backoff; the finalizer is never removed
automatically (that would trade a visible stuck deletion for a silent
resource leak).

If a workspace stays in `Terminating`:

```sh
kubectl -n <cr-namespace> describe workspace <name>   # read the TeardownFailed cause
# fix the cause (RBAC, API availability, webhook…) — deletion resumes on its own
```

Last resort — this **knowingly abandons** the remaining cleanup:

```sh
kubectl -n <cr-namespace> patch workspace <name> --type=merge \
  -p '{"metadata":{"finalizers":null}}'
```

Then, right away, reap what the finalizer could not with the waas
repository's `hack/audit-orphans.sh`:

```sh
hack/audit-orphans.sh          # report: orphaned objects, empty managed namespaces, retained volumes
hack/audit-orphans.sh --clean  # also delete the orphaned objects and the empty DeleteWhenEmpty namespaces
```

Retained volumes are listed for visibility only. `--clean` never
deletes them, nor an empty managed namespace without a cleanup label,
which it reports for a human decision.

The script only treats an object as orphaned when it could read the
cluster properly:

- **A failed listing stops it** (expired token, missing right, API server
  down) with a non-zero exit code: nothing more is deleted. Fix the access
  and run it again.
- **A resource type it cannot list** is reported as `SKIPPED` on stderr.
  Nothing of that type is deleted, but nothing of it was checked either:
  look for these lines before calling a cluster clean.
- **Before each orphaned object it deletes**, it checks again that the
  workspace is gone. An object whose workspace was created in the meantime
  is reported as `KEPT`.

One class of leftover exists on upgraded platforms without any bypass:
the `<workload>-ssh` Secrets of the retired in-cluster `ssh` protocol — see
[Troubleshooting](../troubleshooting#template-denied-rdp-on-a-linux-template-or-ssh-anywhere-in-cluster).
