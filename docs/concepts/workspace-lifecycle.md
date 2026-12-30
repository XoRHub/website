---
sidebar_position: 2
title: Workspace lifecycle
description: Phases, conditions, pause and resume, scheduled uptime/downtime.
---

# Workspace lifecycle

## Phases

The `Workspace` resource surfaces a coarse phase — shown on the portal
cards and by `kubectl get workspace`:

| Phase | Meaning | Compute |
|---|---|---|
| `Pending` | accepted, not yet reconciled | none |
| `Provisioning` | starting up, not ready | scaling up |
| `Running` | desktop up and reachable | 1 replica, ready |
| `Paused` | paused by its **user**, created paused, or [idle-suspended](#idle-suspend) | scaled to 0 |
| `Stopped` | **scheduled** downtime window | scaled to 0 |
| `Failed` | admission/governance denial, a [name already taken](../troubleshooting.md#name-conflict), or the desktop pod stuck in a container error (`CrashLoopBackOff`, `ImagePullBackOff`, eviction…) — recovers to `Provisioning`/`Running` on its own once the pod comes up | none/blocked |
| `Terminating` | being deleted | tearing down |

`Paused` and `Stopped` share the same scale-to-0 mechanism; they only
differ in *why* the desktop is down (manual vs schedule), so the UI can
offer the right action (resume vs "next uptime at …").

## Conditions

`status.conditions` follow the standard Kubernetes convention:

| Type | True when |
|---|---|
| `Ready` | the workload reports ready — when `False`, its reason is `Provisioning`, `Paused`, `NameConflict`, an admission denial code (`ImageNotInCatalog`, `QuotaExceeded`, `PullSecretMissing`, …) or the kubelet's container error reason verbatim (`CrashLoopBackOff`, `ImagePullBackOff`, `ErrImagePull`, `CreateContainerConfigError`, `Evicted`, …), with the last exit code and termination reason (such as `OOMKilled`) in the message when the container crashed |
| `ConnectionReady` | the desktop server **accepts TCP connections** on the default protocol port. Pod readiness proves the container runs; this proves the desktop actually listens. Reasons: `DesktopListening`, `DesktopNotListening` (the pod is ready but the port refuses connections), `DesktopDown` (the workload is not ready) |

`WorkspaceTemplate` and `WorkspacePolicy` have no status by design: the
admission webhook validates both, so there is nothing left to report
once they are accepted.

The operator also emits Kubernetes **Events** on the Workspace at every
phase transition and admission decision. The portal aggregates them
with the children's events in the workspace's Events panel.

## Pause = scale to 0, not delete

Pausing a workspace scales its workload to 0 replicas — it does **not**
delete anything. Resume is a scale back to 1: fast, no reconstruction.
The home volume is retained, unless the template has an
[ephemeral home](volumes#ephemeral-home): the home's content is then lost
at each pause (idle suspend included) or scheduled stop, and a volume left
from before the template changed is **permanently deleted** at the first
one.

Pausing is always allowed (it only frees compute), but **resuming is a
governed transition**: it re-runs the admission check, and when the
policy sets
[`limits.maxRunningWorkspaces`](governance.md#two-workspace-quotas-ownership-vs-concurrency)
a resume can be denied with `[QuotaExceeded] … running workspace quota
reached (N/N); pause a workspace to free a slot`. The portal shows the
denial on the workspace card; freeing a slot (pause or delete another
workspace) unblocks it. The flip side: a workspace can be **created
paused** and take no running slot until it first starts (a resume, or its
[schedule](#when-a-manual-action-meets-the-schedule)).

- **Deployment / StatefulSet**: `spec.replicas` patched 0 ⇄ 1 in place.
  The Service is kept across pause (stable in-cluster DNS name; it has
  no endpoints while scaled to 0).
- **Bare Pod** (legacy workload kind): deleted on pause, recreated from
  the same home PVC on resume — equivalent for the user, state lives on
  the PVC.
- **Windows / KubeVirt VM** (**Not Implemented Yet**): `spec.running`
  toggled; the VM object and its disks are kept.

While paused, `status.address/port/protocol` are cleared and `Ready` is
`False` with reason `Paused`.

## Scheduled uptime / downtime

A template can plan start/stop by cron to cap resource use:

```yaml
spec:
  schedule:
    timezone: Europe/Paris        # IANA name, REQUIRED when crons are set
    uptime:   ["0 8 * * 1-5"]     # start weekdays at 08:00
    downtime: ["0 20 * * *"]      # stop every day at 20:00
```

- Standard 5-field cron, evaluated in the template's **explicit**
  timezone — never the controller's own.
- Scheduled downtime uses the pause mechanism; the phase reads
  `Stopped` (scheduled) rather than `Paused` (manual).
- Like any template option, the schedule can be delegated to workspace
  creators via `overrides.allowedFields: [schedule]` — settable at
  creation **and editable at runtime** from the workspace settings tab
  (a cleared override falls back to the template's schedule).
- The **last start or stop of the past 62 days** decides the state, so
  every monthly cron works, days 29 to 31 included. If two edges are
  further apart, the first one lapses after 62 days and the pause flag
  (`spec.paused`) applies until the next edge.
- `status.nextTransition` is the next scheduled **start** of a workspace
  that is down (a refused start being retried included), or the next
  **stop** of one that is up. It is absent when none is planned. The
  portal card shows it ("⏰ next stop …").

### When a manual action meets the schedule

A manual pause/resume **wins until the next scheduled edge of the
opposite kind**, then the schedule regains control:

- Manual **resume** during a downtime window → stays up until the next
  scheduled **stop** (wake it after hours, it runs the evening, stops on
  schedule).
- **Pause** during an uptime window → stays down until the next
  scheduled **start** ("done for today", back tomorrow morning). The same
  holds for a workspace created paused and for an
  [idle suspend](#idle-suspend).

With no schedule, `spec.paused` is the only signal — pure manual
pause/resume.

**The scheduled start of a paused workspace** goes through the same checks
as a resume. If it is refused (running or storage quota exceeded, image disabled), the
workspace stays `Paused`, its `Ready` condition reads "scheduled start
refused, the workspace stays paused: …" with the reason, and the start is
retried every 30 seconds. Once it has started, `spec.paused` is still
`true` on the CR: the operator never rewrites it. The portal and the API
report the workspace as running (`paused: false`).

:::note Pausing with kubectl or GitOps
The rule relies on the time of the action, which only the portal and the
API record, in the `waas.xorhub.io/manual-state-at` annotation. When only
`spec.paused` is edited on a workspace that has a schedule, **the schedule
decides**: a workspace paused that way during an uptime window starts
again. To hold the pause until the next scheduled start, write the
annotation with it:

```sh
kubectl -n <cr-namespace> patch workspace <name> --type=merge -p \
  "{\"metadata\":{\"annotations\":{\"waas.xorhub.io/manual-state-at\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}},\"spec\":{\"paused\":true}}"
```
:::

## Idle suspend {#idle-suspend}

`lifecycle.idleSuspendAfter` in the
[`WorkspacePolicy`](../reference/crds/workspacepolicy) pauses a workspace
nobody has used for that long. A workspace with an open session is never
idle. Otherwise the clock starts at the **latest** of:

- the workspace's creation;
- its last pause or resume through the portal or the API;
- its last scheduled start;
- the end of its last session.

So a desktop just resumed, or started by its schedule in the morning, gets
the full delay before it is suspended. A resume made with `kubectl` does
not restart the clock, unless it writes the annotation above.

The check runs every 5 minutes (`WAAS_IDLE_SWEEP_INTERVAL`, an environment
variable to set through
[`apiServer.extraEnv`](../installation/configuration.md#extra-env-volumes-and-mounts)).

## Idle disconnect {#idle-disconnect}

An open session counts as activity, so a desktop left open in a forgotten
tab is never idle-suspended. A
[`WorkspacePolicy`](../reference/crds/workspacepolicy) can end such a
session:

```yaml
spec:
  lifecycle:
    idleDisconnectAfter: 15m      # at least 2m
    idleSuspendAfter: 2h          # then counts from the end of the session
```

**Nothing is disconnected for inactivity unless the policy sets this
field**, on any protocol. It applies to workspaces and
[remote workspaces](../guides/remote-workspaces.md), following the policy
of the user who connects. A policy change applies at the next connection.

- One minute before the end, the pane shows a warning with a **Stay
  connected** button. Any input has the same effect.
- Then the session is disconnected, with **Retry** to reconnect.
- Activity is keyboard, mouse, pen, touch or wheel input, in the desktop
  or the session menu. An upload from the session menu counts while it
  runs, as does a remote machine's
  [SFTP download](../guides/remote-workspaces.md#files).
- In a split view, each pane counts on its own.

### After a suspension

If the workspace is paused or stopped while its page is open, the page
says it has been suspended and offers **Resume**. It does not wake the
workspace by itself. Opening the page of a workspace that is already down
still resumes it. A split view pane only offers **Retry**.

### Limits

- This is a **soft control**, applied by the portal page: the user can
  reconnect at once, and someone who alters the page is not disconnected.
  It handles forgotten sessions, not a determined user.
- Screen output is not activity: watching a video or a long build without
  touching anything counts as idle.
- Some input is not seen, so the session counts as idle: a gamepad on
  Selkies, input in a second-screen window of the desktop client, and an
  upload made inside the Selkies client.
- If no policy can be resolved at connection, there is no disconnect.

## Applying config changes to a running workspace

A workspace whose configuration changed while it runs (template edit,
or a runtime override update through the portal/API) normally picks the
new shape up at its next scale-up boundary — the next resume. The
portal shows a clickable **"update pending"** badge that forces that
boundary immediately: the operator applies the pending pod template
mid-session (the old pod stops before the new one starts) and emits a
`WorkloadReloaded` event. A reload is not a pause/resume — it never
shifts the schedule arbitration above.

Over the API it is `POST /api/v1/workspaces/{id}/reload`. It only
applies to a `Running` workspace and answers **409** otherwise (a
workspace that is down picks the change up when it next starts). A
reload with nothing pending is consumed silently.

Saving the settings of a workspace without touching its CPU and memory
sliders never resizes it, even when its size is outside today's bounds.
