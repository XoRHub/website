---
sidebar_position: 4
title: Governance
description: Catalog and policies — who may create what, and how it is enforced.
---

# Governance

WaaS governance is admin-defined guardrails around self-service: the
admin approves **images** (the catalog) and assigns **limits**
(policies) to IdP users/groups; users deploy freely inside that
envelope — through the portal or straight at the Kubernetes API, the
rules are identical.

## The model

```mermaid
flowchart TB
    IdP[OIDC IdP<br/>groups claim] --> WSP[WorkspacePolicy<br/><i>who may use how much</i>]
    WSP -->|images allow-list| WSI[WorkspaceImage<br/><i>what is approved, for whom</i>]
    WS[Workspace] -->|spec.templateRef| WT[WorkspaceTemplate]
    WT -->|spec.image, verbatim| WSI
```

- **[`WorkspaceImage`](../reference/crds/workspaceimage)**: one
  approved image — exact ref (pin the digest), protocols,
  architectures, an `enabled` kill-switch, `allowedGroups`, and
  default/min/max sizing.
- **[`WorkspacePolicy`](../reference/crds/workspacepolicy)**: priority,
  subjects (`User`/`Group`), image subset, limits (`maxWorkspaces`,
  `maxRunningWorkspaces`, `perWorkspace`, `aggregate`), lifecycle
  (`idleSuspendAfter`,
  [`idleDisconnectAfter`](workspace-lifecycle.md#idle-disconnect),
  `maxLifetime`), clipboard rules, file transfer,
  audio, watermark, override rights.
- A user's **effective images** = enabled catalog ∩ policy `images` ∩
  image `allowedGroups` match. A template adds its own
  [`allowedGroups`](#template-groups) on top: a user can deploy a
  template only if its image is in their effective images **and** the
  template's groups match. The same functions feed the webhook, the
  reconciler and the portal — they cannot disagree.

### Template groups {#template-groups}

`WorkspaceTemplate.spec.allowedGroups` restricts a template to IdP
groups, with the same meaning as the image's `allowedGroups`: one
matching group suffices; empty or absent means no extra restriction. The
image and template lists combine with **AND** — the image stays the
ceiling, a template can only narrow it, never open an image to someone
the image excludes.

| image `allowedGroups` | template `allowedGroups` | who can deploy |
| --- | --- | --- |
| empty | empty | any authenticated user, still subject to a matching policy and its image subset |
| `[dev]` | empty | `dev` |
| empty | `[team-a]` | `team-a` |
| `[dev, ops]` | `[team-a]` | (`dev` or `ops`) AND `team-a` |

- Enforced by the admission webhook and the reconciler, not just hidden
  in the portal — a `kubectl`-created Workspace is refused too. Denials
  carry the `ImageNotAllowed` reason.
- Group names are exact and case-sensitive.
- A user's groups are stamped on the Workspace when it is created, so a
  group change affects **new** workspaces only; existing ones keep the
  groups they were created with, including when they resume. Local
  accounts hold the groups an admin assigns (user creation or edit); SSO
  accounts get theirs from the IdP groups claim at each login.
- Admins see and edit every template; a non-admin does not see the
  templates they may not deploy (see
  [Template visibility](#template-visibility-in-the-api)).

## Policy resolution

Among policies whose subjects match the user, the **highest
`spec.priority` wins and applies as a whole** — no field merging.
`subjects: []` matches every authenticated user. **No matching policy =
denial** (fail closed).

Convention: `0` the default fallback, `100–999` group policies, `1000+`
per-user exceptions, `10000` the admins policy.

Two bootstrap policies can be rendered by the Helm chart:

- `defaultPolicy` (**on** by default): a catch-all at priority 0 with a
  modest quota — without it, a fresh install would deny everyone.
- `adminPolicy` (off by default): an explicit all-rights policy for
  platform admins — the bypass is a visible, auditable CR, not a code
  path.

The exact rights each one grants (and the catalog entries bootstrapped
alongside) are detailed in
[What the chart bootstraps](../admin/bootstrap-governance.md).

Debugging: the admin console (Users page) embeds an
**effective-policy** view that replays the exact resolution the webhook
performs — every candidate policy, its match outcome, the winner and
any tie warnings.

## The admission decision

Every workspace creation or spec change runs the full matrix,
server-side, in the admission webhook (and again in the reconciler
before compute is created):

identity → policy match → image in catalog → image enabled → image
allowed for your groups → template protocols served by the image →
sizing within image and policy bounds → count and aggregates within
quota.

Two cases are settled before that chain runs:

- **Template not found**: the Workspace is **admitted with a warning**
  (GitOps may apply it before its template). It stays `Pending`, and the
  reconciler runs the full check once the template appears, before any
  compute is created.
- **Windows template on a cluster without KubeVirt**: denied
  (`ProtocolMismatch`) for every caller, including those listed in
  [`operator.policyBypass`](../installation/configuration.md#policy-bypass):
  it is a cluster fact, not a policy decision.

Denials read `[ReasonCode] human message with the numbers` — surfaced
verbatim by kubectl, mapped to HTTP 403 by the API, stored in the
`Ready` condition, and shown by the portal. Common reason codes:
`NoPolicyMatches`, `ImageNotInCatalog`, `ImageDisabled`,
`ImageNotAllowed`, `ProtocolMismatch`, `ResourcesOutOfBounds`,
`QuotaExceeded`, `IdentityViolation`.

Notable properties:

- **Grandfathering**: an unchanged spec is always re-admitted; running
  workspaces are never torn down by a policy change (they still count
  toward quotas). The exception is lifecycle: `maxLifetime` deletes
  expired workspaces, `idleSuspendAfter` pauses
  [unused ones](workspace-lifecycle.md#idle-suspend).
- **Pausing is exempt** from override checks — it only frees compute,
  so a workspace that no longer complies can always be paused; resuming
  re-runs the full check.
- **Identity is trusted, not declared**: with kubectl, `spec.owner`
  must equal your authenticated username, and it is immutable
  afterward. Spoofing another owner is denied (`IdentityViolation`).
- **Identity annotations come from the api-server only.** Through the
  portal, the api-server writes `spec.owner` plus the
  `waas.xorhub.io/username`, `waas.xorhub.io/groups` and
  `waas.xorhub.io/role` (the creator's platform role) annotations. The
  webhook takes the owner's identity from username and groups, and
  admins get full override rights from role. It accepts them
  only from the service accounts listed in the operator's
  `WAAS_TRUSTED_WRITERS` variable, which the chart sets to the
  api-server's service account. Any caller outside
  [`operator.policyBypass`](../installation/configuration.md#policy-bypass)
  (default `system:masters`) setting them is denied `IdentityViolation`, and they are immutable after creation, whoever
  calls.
- **Nobody creates a workspace for someone else**, administrators
  included: `POST /api/v1/workspaces` with another user's `ownerId`
  answers **400** (`ownerId: a workspace can only be created for
  yourself`). Leave the field out. Each user creates their own.

## Two workspace quotas: ownership vs concurrency

The policy has two independent per-user counts:

- **`maxWorkspaces` caps ownership** — how many workspaces a user may
  *have*. Paused workspaces count: their home PVC still holds storage
  (an [ephemeral home](volumes#ephemeral-home) has no PVC and counts no
  storage).
- **`maxRunningWorkspaces` caps compute concurrency** — how many may be
  *running* at once. Paused workspaces and retained volumes do **not**
  count: pausing frees a slot, resuming re-acquires one.

What counts as running is what the operator reports, not `spec.paused`
alone:

- a workspace being paused keeps its slot **until its desktop has
  stopped** (phase `Paused`). The portal's "pause another workspace first"
  waits for that before it creates the new one;
- a workspace [stopped by its schedule](workspace-lifecycle.md#scheduled-uptime--downtime)
  keeps its slot: it starts again on its own;
- a paused workspace that its schedule started again counts.

The running quota guards the transitions **into** compute: creating a
non-paused workspace, resuming a paused one, and the
[scheduled start](workspace-lifecycle.md#when-a-manual-action-meets-the-schedule) of a paused
one. When the
slots are full the webhook denies with

```
[QuotaExceeded] policy "…": running workspace quota reached (2/2); pause a workspace to free a slot
```

surfaced as usual (kubectl error, HTTP 403, `Ready` condition, portal
card). A denied resume is working as designed — pause or delete another
workspace to free the slot.

Because only the *running* state is capped, a workspace can be
**created paused** (`spec.paused: true` at creation, or the portal's
"create paused" choice when your slots are full): it exists, owns its
home volume, counts toward `maxWorkspaces` — but takes no running slot
until it first starts, which runs the full check.

Either field absent means unlimited on that axis. The portal banner
shows both counters (`used/max` workspaces and running).

## Sidecar and resource limits

`perWorkspace.cpu`/`memory` and the image's `resources.min`/`max` bound
the **desktop container** alone — what the portal's sizing sliders set.
`aggregate` and the portal's "used" numbers count the **whole pod**.

On a `kasmvnc` workspace, or a `vnc` one whose template
[declares the agent](templates-and-protocols.md#vnc-files), the
difference is the [`waas-agent`](kasmvnc.md#the-waas-agent) container: its limits
count toward `aggregate` and toward the namespace ResourceQuota that an
`aggregate` cap renders, but **not** toward the desktop's
`perWorkspace.cpu`/`memory` or the image's min/max. A desktop sized at
the slider's maximum is therefore not denied for the sidecar's share. A
template that turns the agent off (`agent.enabled: false`) is not
charged for it. A template that sets the agent's resources
(`agent.resources`) also has its limits counted in
[`limits.perWorkspace.sidecars`](#sidecars-cap). The policy check still
counts the sidecar on a template without the desktop password env
(`VNC_PW`, or `WAAS_DESKTOP_PASSWORD` on vnc), where it is not
injected, so the numbers err on the safe side. The namespace
ResourceQuota only sees containers that exist.

A template's own [sidecars and init
containers](templates-and-protocols.md#sidecars-and-init-containers)
count the same way: toward `aggregate`, never toward the desktop
bounds. In the aggregate they weigh what Kubernetes charges the pod:
`max(desktop + waas-agent + sidecars + restartable init containers,
largest run-to-completion init container)`. Init containers that run to
completion run one at a time, so only the largest counts. The sidecars
cap below weighs what the template declares:
`max(sidecars + restartable init containers, largest run-to-completion
init container)`, where a `waas-agent` the template sizes itself counts
among the sidecars.

### Sidecars cap {#sidecars-cap}

`limits.perWorkspace.sidecars` bounds what those template containers
weigh, whatever the desktop's size:

```yaml
spec:
  limits:
    perWorkspace:
      cpu: "2" # the desktop container
      memory: 4Gi
      sidecars: # the template's own sidecars + init containers
        cpu: 500m
        memory: 256Mi
```

Sidecars at 400m with an 800m init container weigh 800m (denied under a
500m cap); 400m with a 300m init container weigh 400m (allowed).

- **Absent = no cap**; an unset `cpu` or `memory` leaves that resource
  uncapped.
- **Zero is a real cap**: `sidecars: {cpu: "0"}` admits no template
  whose sidecars or init containers have a cpu limit above 0 (a template
  without any still passes).
- The `waas-agent` the operator injects is **not** counted here while
  it runs with its default resources: it is the platform's, not the
  template author's (it still counts in `aggregate`). Once the template
  sets [`agent.resources`](kasmvnc.md#configuring-the-agent), the agent's
  limits are added to the template's sidecars.
- Exceeding it denies the workspace `[ResourcesOutOfBounds]`, for
  example `policy "p" caps sidecars cpu at 500m per workspace (got 800m)`.
- **Limits are required under a cap.** When the owner's policy sets an
  `aggregate` or a `sidecars` cpu or memory cap, every template sidecar
  and init container must set **both** `resources.limits.cpu` and
  `.memory` (even when only one is capped), or the workspace is denied
  `[ResourcesOutOfBounds]`, for example `policy "p" caps aggregate
  compute but the template's container "c" does not set both cpu and
  memory limits (…)` (`caps sidecars compute` under a sidecars cap).
- Unlike the desktop's per-workspace caps, it (like the limits
  requirement) is only checked on a transition into compute: a workspace
  created paused is denied at resume.

## Clipboard policy

`spec.clipboard` gates the two directions independently
(`copyFromWorkspace`, `pasteToWorkspace`; absent = allowed). The grant
is stamped into the connection token at session start and enforced by
the proxy on the wire — no policy match means both directions denied
while the session itself still opens. Templates and connection
parameters can only restrict further, never widen. On KasmVNC the
owner's policy is enforced inside the container instead, and only
there do `maxCopyBytes` / `maxPasteBytes`
([size limits](clipboard.md#size-limits)) apply. The full
chain, what each browser allows and the behavior per protocol:
[Clipboard](clipboard.md).

## File transfer, audio and watermark

Three more policy fields. `audio` applies to every protocol that
carries sound (`vnc`, `rdp`, `kasmvnc` and [`selkies`](selkies.md);
`ssh` has none). `fileTransfer` applies to `kasmvnc`, `selkies`,
in-cluster Linux `vnc` desktops whose template
[declares the agent](templates-and-protocols.md#vnc-files), and remote
`ssh` and `vnc` endpoints that enable
[Files (SFTP)](../guides/remote-workspaces.md#files); `rdp` has no
file-transfer route. The
`watermark` applies to `kasmvnc` only (on Selkies it is unavailable and
not applied).

:::warning Absent does not mean the same thing everywhere
An absent `clipboard` means **allowed**; an absent `fileTransfer` or
`audio` means **denied**. Both are wider channels, and denial is the
behavior before the fields existed.
:::

- **`fileTransfer`** (`upload`, `download`) gates the portal's Files
  section independently per direction. Listing needs either direction.
  On KasmVNC and Selkies, granting `download` also turns printing on
  (print-to-PDF then download is the same egress class).
- **`fileTransfer.maxUploadBytes`** (optional, in bytes, `1024` at least;
  absent means no policy limit) caps uploads on kasmvnc, vnc with the
  agent, and remote `ssh` and `vnc` over SFTP. Over SFTP it counts **each file**.
  Through the waas-agent it counts the whole request (all the files together, plus a little
  encoding overhead), so a file of exactly the limit is refused. The
  template's [`agent.files.maxUploadSize`](kasmvnc.md#configuring-the-agent)
  still applies and the smaller of the two wins. It is **not applied** on
  Selkies.
- **`audio`** (`playback`, `microphone`) gates the session's sound per
  direction: the workspace's sound in the browser, and the browser's
  microphone into the workspace (on Selkies the microphone is off without
  playback). On `vnc` and `rdp`, in-cluster and remote, the gateway reads
  the **connecting user's** policy when the session starts and switches
  off each denied direction, whatever the template or the user's
  connection parameters say: `enable-audio=false` on `vnc`;
  `disable-audio=true` (playback) and `enable-audio-input=false`
  (microphone) on `rdp`. A grant forces nothing: `vnc` sound still needs
  [its two settings](templates-and-protocols.md#vnc-audio). `vnc` has no
  microphone, and the portal opens none on `rdp`. The session menu of a
  `vnc` or `rdp` session does not say that sound was denied.
- **`watermark`** is a text rendered over the desktop. `{user}` is
  replaced by the workspace owner's username and `strftime` directives
  (such as `%H:%M`) are expanded live. Empty or absent means no
  watermark. At most **200 characters**; single quotes (`'`), `$` and
  control characters are refused (the admin API answers 400). It is a
  soft control, rendered inside the user's own container.

On **KasmVNC**, `fileTransfer` and `audio` (on **vnc**, `fileTransfer`
too) are read from the
policy when the session starts and fail closed on a
resolution error. The watermark and printing are instead set on the desktop
itself (printing follows the `download` grant): a policy change applies at
its next resume or reload. If the policy cannot be resolved there,
there is simply no watermark.

On **Selkies**, all of it (clipboard, file transfer, audio, printing)
is baked into the desktop's environment by the operator from the
**owner's** policy at reconcile, and everything is off when no policy
resolves. See [Selkies sessions](selkies.md#what-a-session-offers-and-who-controls-it).

## Template visibility in the API

`GET /api/v1/workspace-templates` is **scoped by policy** for
non-admins. An admin gets every template. A user gets the templates they may
deploy — image allowed by their policy (the same computation as
`GET /api/v1/catalog`) and [template groups](#template-groups) matched
— plus those their existing workspaces already use. With no applicable
policy the list is empty.

A template outside that set answers like a missing one: `404` on
`GET /api/v1/workspace-templates/{name}` and
`GET /api/v1/workspaces/namespace-preview`, and `400 template "x" does not
exist` on `POST /api/v1/workspaces`. The portal's creation dialog does not
offer those templates, and shows "no template available, contact your administrator" when none is
left.

## Override restriction

`spec.overrides.allowedFields` on the policy bounds template overrides
for the governed users; the effective allow-list is the **intersection**
with the template's own list. Absent block = no policy restriction;
empty list = all overrides forbidden. Platform admins bypass both
lists; a template's `owner` bypasses the template list only.

**After losing the admin role**, a user's rights on the workspaces they
created as an admin are those they hold today:

- what they had set stays in place and still applies;
- any override or size they add or change through the portal or the API
  must be allowed to them now, or it is refused with the usual
  `[ReasonCode] message` (403);
- they can always remove what they had set, clearing a field as a whole.
  The connection settings dialog lists the KasmVNC settings concerned as
  "Set by an administrator and still applied".

The other way round, a user who becomes an admin gets the admin override
rights on the workspaces they create from then on: a workspace keeps the
role recorded at its creation.

:::warning `volumes` and the security contexts are not like the others

Most fields on that list are bounded by their own type — `resources` is
capped by your limits, `schedule` is a pair of crons. `volumes`,
`securityContext` and `podSecurityContext` are not: they are
pod-spec-shaped, and the allow-list gates the field without inspecting
its content. Granting `volumes` lets a user mount any Secret present in
the workspace namespace; `securityContext` includes `privileged: true`,
and `podSecurityContext` includes `runAsUser: 0` and `sysctls`.

Read [what delegating these rights
grants](../accepted-limitations#before-you-delegate-these-rights-admins)
before adding any of them to a policy. The bootstrap default policy
grants none of them; check that your existing policies do not either.

:::

## Everyday admin procedures

**Approve an image**: add a `WorkspaceImage` with the exact ref (Git or
admin console) → create a `WorkspaceTemplate` using that ref →
reference it from policies (or leave `images: []` for "whole catalog").

**Change a quota**: edit the `WorkspacePolicy`. Applies to new
creations/resumes immediately; running workspaces untouched until their
next spec change.

**Emergency-disable an image**: from the admin console,
`POST /api/v1/admin/images/{name}/disable` (`/enable` turns it back on),
or

```sh
kubectl patch wsi <name> --type=merge -p '{"spec":{"enabled":false}}'
```

New workspaces are blocked instantly and paused ones can no longer be
resumed; running ones keep working (delete the workspaces using the
image from the console if it is actively dangerous; their home volumes
are retained).

**GitOps note**: the admin console edits these CRs directly — CRDs are
the source of truth, Git seeds them. If ArgoCD manages them, a UI edit
is a manual override that the next sync overwrites; configure
`selfHeal`/`ignoreDifferences` accordingly.

## Sessions

Signing in — locally or through SSO — sets an **httpOnly session
cookie** (`SameSite=Strict`), named `__Host-waas_session` over HTTPS and
`waas_session` over plain HTTP. Nothing else: the portal stores no token, in `localStorage` or
anywhere else, and page scripts cannot read the cookie. There is no
credential in the browser for a malicious script to steal.

What that means day to day:

- **Reloading the page keeps you signed in.** The cookie survives it; the
  portal re-reads your profile on load.
- **Nothing appears in the URL.** After an SSO round-trip you land on the
  portal with a clean address bar.
- Sessions last `apiServer.accessTokenTTL` (8 h by default). That bound is
  a fallback, not the security control — see below.
- **The cookie is `Secure` only for HTTPS requests**, judged on the
  first element of the `X-Forwarded-Proto` header (case-insensitive),
  since the ingress terminates TLS. Make sure your ingress sets it, serve
  the portal over HTTPS only and redirect `http` to `https`.
- **A cookie-authenticated request from another origin is refused**
  (`401 cross-site request rejected`, without signing you out). Sign-in is
  guarded the same way and answers `403`. A proxy in front of the portal
  must forward the original `Host`, or legitimate requests can be refused
  too.
- **If the portal answers `401 more than one session cookie`** (plain HTTP
  only), delete the
  cookies of its domain in the browser, then sign in again.

### Changes take effect on the next request, not in 8 hours

Every authenticated request re-checks the account behind the session. So
these are **immediate**, without waiting for any token to expire:

| Action | Effect |
|---|---|
| Deactivate a user | Their next request is refused |
| Change a user's role | Their session stops; they sign in again with the new role |
| Reset or change a password | Existing sessions end |
| Sign out | Every session of that account ends |

**When the target is you, you are signed out on the spot** — not on your
next click. Changing your own password on the Profile page, demoting
yourself from the Users page, or deactivating / password-resetting your
own account through the API, ends the session that made the change: the
portal returns you to the login page with a notice naming what happened,
rather than looking signed in until something 401s. Signing you back in
on the spot would not work either: the new session would be issued in the
same second as the revocation and be refused by it.

:::warning You cannot strand the platform without an administrator

Demoting, deactivating or deleting the **last active administrator** is
refused:

```
the platform must keep at least one active administrator — promote another
account first
```

There is no way back from zero admins through the product. The
`WAAS_ADMIN_PASSWORD` bootstrap only ever seeds an **empty** user table —
it never re-applies to an existing account, so a redeploy would not
restore your access. Recovering would mean editing the database by hand.

Promote a second administrator *first*.

Two cases are not refused. Deletion is refused in every mode.

- **Your IdP.** With `adminGroups` configured, removing someone's admin
  group demotes them at their next login, last admin or not — the
  directory owns the role. That one *is* recoverable: put the group back
  and sign in again.
- **`disableLocalLogin` deployments.** Demoting or deactivating is allowed:
  you can redeploy without the flag and sign in as the bootstrap admin, and
  you can still clean up local admin accounts nobody signs in to.

:::

:::warning Signing out is global, not per device

Signing out on one browser ends that account's sessions **everywhere**.
That is the intended default for a security control — per-device sign-out
would require the platform to track each session individually, which it
deliberately does not.

:::

**One residual to know**: a desktop connection already open keeps running
until it is closed, and so does a live-update stream already open (it
carries change notifications only; fetching the data goes through a
re-checked request). Both are authorized once, when they open, so
revocation gates every *new* connection rather than tearing down a live
one. Pause or delete the workspace to cut an in-progress session
immediately.

:::warning The database is on every authenticated request

That re-check is one database read per request, deliberately not
cached. When PostgreSQL is unreachable, **every authenticated route
fails**, including those that never use the database otherwise (listing
or pausing workspaces): the api-server answers **503**, never 401, so a
database blip does not sign everyone out. Each api-server replica caps
its pool at **25 connections** with a **30-minute** connection lifetime,
so a slow database queues requests in the pool instead of exhausting
connections on the database server.

:::

### Scripts and CI

The cookie is for browsers. Anything else authenticates with the
`Authorization: Bearer` header, using the token `POST /api/v1/auth/login`
returns:

```sh
TOKEN=$(curl -s -X POST https://waas.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"ci","password":"…"}' | jq -r .data.accessToken)

curl -H "Authorization: Bearer $TOKEN" https://waas.example.com/api/v1/workspaces
```

The same rules apply to it — deactivate the account and the token stops
working on the next call. Scripts use the header, not the cookie: the
cookie is a browser transport.

**A request body is limited to 1 MiB** on the whole API. A larger one
answers **413**, with the problem type
`https://waas.xorhub.io/problems/payload-too-large`. The limit is not
configurable. Session file uploads do not go through the API and have
[their own limit](../installation/configuration.md#kasmvnc-uploads).

With [`disableLocalLogin`](../installation/configuration.md#authentication-oidc-sso)
set, `POST /api/v1/auth/login` answers **404** for every account,
bootstrap admin included, and `GET /api/v1/auth/providers` returns
`"local": false`, so the portal shows only the SSO button.

`GET /api/v1/meta/version` returns the platform version
(`{"data":{"version":"…"}}`, the chart's `appVersion`) to any
authenticated user. The version is empty when the api-server runs outside
the chart.

## Policy and catalog API

The admin console drives these endpoints (admin role required):
`GET /api/v1/admin/images`, `PUT`/`DELETE /api/v1/admin/images/{name}`,
`POST /api/v1/admin/images/{name}/enable`, `/disable` and `/sync`
(Sync now), `GET /api/v1/admin/policies`,
`PUT`/`DELETE /api/v1/admin/policies/{name}`, `GET /api/v1/admin/usage`
and `GET /api/v1/admin/groups`. Users read
`GET /api/v1/catalog` and `GET /api/v1/me/quota`.

Each row of `GET /api/v1/admin/usage` carries the user's
`runningWorkspaces`, next to the `maxWorkspaces`,
`maxRunningWorkspaces` and `limits` (the aggregate `cpu`, `memory` and
`storage` caps) of the policy that applies to them. A limit the policy
does not set is absent, and all three are when no policy matches.

A policy's `limits.perWorkspace` follows the CR: the flat `cpu`,
`memory` and `home` keys plus the nested `sidecars: {cpu, memory}`, all
quantities as strings. In this block only, an **empty string means "no
cap"** (the policy editor's scaffold renders `cpu: ""`), and a negative
`sidecars` value is refused with 400. Everywhere else, `aggregate`
included, an empty quantity is a **400**. `GET /api/v1/me/quota` keeps a
flat `perWorkspace` map of the desktop caps.

## Audit

The api-server journals workspace events
(`workspace.created/denied/paused/resumed/deleted`, plus
`workspace.auto_paused` when the idle sweeper pauses one),
`catalog.image_*` and `policy.*` events (who, what, when, which policy,
client IP) in an **append-only** audit table. For user accounts it also
records `user.sso_linked` (an SSO login
[took over a local account](../installation/configuration.md#link-local-accounts)),
`user.role_synced_oidc` (the IdP changed a role) and `user.deleted`. A session closed because
its workspace was deleted outside the API is audited
`session.orphan_ended` (see [Workspace deletion](workspace-deletion.md#sessions)).

The operator emits Kubernetes Events on each Workspace for every
admission decision and phase transition: `PolicyApplied` (admitted
under a named policy) or the denial reason code, and
`MaxLifetimeReached` when the policy's `maxLifetime` deletes it. The
denial reason and message also land in the `Ready` condition.
