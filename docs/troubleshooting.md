---
sidebar_position: 9
title: Troubleshooting
description: Common failure modes and how to read them.
---

# Troubleshooting

The golden rule: **the Workspace CR tells the story**. Phase,
conditions and Events carry every admission decision, denial reason and
teardown failure — start with:

```sh
kubectl -n <cr-namespace> describe workspace <name>
```

## Workspace is denied at creation

Denials read `[ReasonCode] human message` — in the kubectl error, the
HTTP 403, the `Ready` condition and the portal alike.

| Reason | Meaning | Fix |
|---|---|---|
| `NoPolicyMatches` | no `WorkspacePolicy` matches you | ship a `default` policy at priority 0; check your IdP groups are mirrored (they sync at SSO login) |
| `ImageNotInCatalog` | the template's image has no `WorkspaceImage` entry | add/approve the catalog entry with the **exact** ref |
| `ImageDisabled` | catalog kill-switch is off | re-enable the `wsi` |
| `ImageNotAllowed` | the image's `allowedGroups`, the template's `allowedGroups` or the policy's image subset excludes you | check the policy's `images`, the image's `allowedGroups` and the [template's `allowedGroups`](concepts/governance.md#template-groups) (you need a matching group in **both** lists). Your groups are the ones stamped on the workspace at creation: after a group change, create a new workspace |
| `ImageTagPolicy` | the catalog entry requires a digest, or a fixed tag (not `latest` or no tag), and the template's image has none | ask an admin to use a pinned image in the template, or to change the entry's `tagPolicy` |
| `VolumeDenied` | the volume you asked to re-attach does not exist in the target namespace, is not a retained volume, belongs to another user or is already used by another workspace; or the template keeps no home volume | pick one of your retained volumes that is free, in the same namespace, with a template that keeps a home; or create the workspace without a volume |
| `ProtocolMismatch` | template declares a protocol the image doesn't serve | align `protocols` with the `WorkspaceImage.protocols` |
| `ResourcesOutOfBounds` | sizing outside image min/max or policy caps, a template sidecar footprint above `perWorkspace.sidecars`, or a template sidecar/init container without both cpu and memory limits under an aggregate or sidecars cap | pick a size within bounds; for the [sidecar cases](concepts/governance.md#sidecars-cap) the template author sets the limits or the policy is raised |
| `NamespacePodSecurityMismatch` | the template sets `placement.podSecurity.enforce` explicitly and the existing target namespace carries another `enforce` label, or none (the workspace goes `Failed`) | relabel the namespace as the message says (`kubectl label ns … pod-security.kubernetes.io/enforce=<level> --overwrite`); it recovers on its own. See [Pod Security levels](concepts/placement.md#pod-security) |
| `QuotaExceeded` | count, running count or aggregate over the policy limit | delete/pause something, or raise the policy. "running workspace quota reached" also denies **resume** — expected with `maxRunningWorkspaces`, pausing another workspace frees the slot (or create the workspace paused) |
| `IdentityViolation` | `spec.owner` ≠ your authenticated user, or forged identity annotations | set `owner` to your own username; never set `waas.xorhub.io/*` identity annotations |
| `OverrideNotAllowed` | an override field is not delegated to you | template ∩ policy `overrides.allowedFields` must contain the field |
| `PlacementDenied` | the `targetNamespace` you asked for is neither the resolved default, nor labeled with your ownership, nor a free name in your `waas-<user>` territory — a name inside your prefix that already belongs to another user is refused | drop `targetNamespace` to take the default, or ask an admin (they may place anywhere) |
| `PlacementDenied`, "labeled for another owner" | the default namespace already exists and its `waas.xorhub.io/owner` label names another user | an admin corrects the label if the namespace is really this user's, or changes the [placement pattern](concepts/placement.md#how-the-target-namespace-is-resolved) |
| `PlacementDenied`, "cannot be used as a label value" | the workspace name or `spec.owner` is too long, or has a character Kubernetes refuses | see [Identity with direct kubectl](guides/using-the-crds.md#identity-with-direct-kubectl) |

A user whose group mirror is empty matches only subjects-less policies —
that's the "everyone gets the default policy" symptom, not a priority
bug: groups sync from the IdP at every SSO login (or via admin edit).

## Workspace Failed with `NameConflict` {#name-conflict}

An object with a name this workspace needs already exists and is not its
own: a workload, a Service, a Secret, a ConfigMap or a home PVC. The
operator neither changes nor deletes it. The `Ready` condition and a
Warning event name it:

```
Service waas-alice/dev-box already exists and does not belong to this workspace: it is left untouched; delete this workspace and create it under another name, or remove that object
```

| The object | What to do |
|---|---|
| Workload, Service, Secret or ConfigMap | delete the workspace and create it under another name, or remove the object if nothing uses it |
| Home PVC without the right owner label | label it for this workspace's owner if the data is theirs ([how](concepts/volumes.md#owner-label)), or use another name |
| Home PVC of another existing workspace of the same owner | delete that workspace **keeping its volume** first, or use another name |
| Copy of a registry pull secret | remove that Secret, or give the pull secret another name in the image catalog |

The operator retries every 30 seconds: the workspace recovers on its own
once the cause is gone. Deleting the workspace leaves the other object in
place.

## Template denied: `rdp` on a linux template, or `ssh` anywhere in-cluster {#template-denied-rdp-on-a-linux-template-or-ssh-anywhere-in-cluster}

An in-cluster linux template declares `vnc`, `kasmvnc` or `selkies` — nothing
else; `rdp` is reserved for `os: windows` templates (KubeVirt VMs,
**Not Implemented Yet**). Two different gates say no, with two
different messages:

- **`rdp` on a linux template** (or `kasmvnc` on a windows one) is
  denied by the admission webhook, so the error carries the usual
  reason-code prefix:

  ```
  [InvalidTemplate] protocol rdp is only available on windows templates: in-cluster RDP is served by KubeVirt Windows VMs, linux templates use vnc, kasmvnc or selkies
  [InvalidTemplate] protocol kasmvnc is not available on windows templates
  ```

- **`ssh`** is no longer a value of the CRD schema (`WorkspaceTemplate`
  and `WorkspaceImage` alike), so the Kubernetes API refuses the object
  before the webhook is even asked — a plain schema error, no
  `[ReasonCode]`. On a `WorkspaceTemplate`, where each entry is an
  object with a `name`:

  ```
  spec.protocols[0].name: Unsupported value: "ssh": supported values: "vnc", "rdp", "kasmvnc", "selkies"
  ```

  On a `WorkspaceImage`, whose `protocols` is a plain list of names:

  ```
  spec.protocols[0]: Unsupported value: "ssh": supported values: "vnc", "rdp", "kasmvnc", "selkies"
  ```

  SSH did not leave the product: it is a
  [remote-workspace](guides/remote-workspaces) protocol, for off-cluster
  machines. A waas-workspace-images desktop has no sshd to reach anyway
  ([since 3.0.0](images/index.md#the-contract-with-the-workspace-cr)).

**A template that still declares `ssh`** is refused with the message
above, at every apply: drop the entry (see
[Upgrading to 0.8](installation/upgrade-0.8.md#resources-refused-at-re-apply)).
The per-workspace `<workload>-ssh` Secrets the operator used to create
outlive their workspace on **placed** namespaces (they carry no
ownerReference), and a `DeleteWhenEmpty` namespace holding one is never
reclaimed by the janitor; this sweeps them all:

```sh
kubectl get secrets -A -l app.kubernetes.io/managed-by=waas-operator --no-headers \
  -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name \
  | awk '$2 ~ /-ssh$/ { print "kubectl delete secret -n " $1 " " $2 }' | sh
```

## I was signed out right after changing something about myself

Expected, and it is the platform telling you so rather than hiding it.
Changing your password (Profile page), demoting yourself (Users page) or
deactivating / password-resetting your own account through the API
revokes **every** session of that account — the one you did it from
included. The portal returns you to the login page with a notice naming
the reason instead of waiting for the next request to fail.

You cannot be signed back in on the spot: the replacement session would
be minted in the same second as the revocation and refused by it. Sign in
again with the new password or the new rights.

Two things this is **not**: editing someone else's account never touches
your own session, and an edit that revokes nothing (a quota bump on
yourself, for instance) leaves you signed in. If you were signed out
without changing anything, read the next section instead.

## I cannot demote or deactivate my own admin account

```
the platform must keep at least one active administrator — promote another
account first
```

You are the last active administrator. The refusal is deliberate: there
is no in-product way back from zero admins, and `WAAS_ADMIN_PASSWORD`
only seeds an **empty** user table — a redeploy would not restore the
role, only a manual database edit would. Promote another account to
admin, then retry.

## A user cannot log in via SSO

The login page always shows the same generic message — *"SSO login
failed for this account — contact an administrator"* — because the
caller is not authenticated yet and a precise message would disclose
another account. **The reason is in the audit trail**, and there are two
of them:

| Audit action | Meaning | Fix |
|---|---|---|
| `user.sso_link_conflict` | the IdP's username claim matches an **existing** account bound to a different subject (or a local one). Treated as an attempted takeover — many IdPs let users pick their own username claim. With [account linking](installation/configuration.md#link-local-accounts), also: the named account is deactivated or already linked | accounts cannot be renamed. If the local account is this person's, [link it](installation/configuration.md#link-local-accounts); otherwise delete it, or change the username in the IdP. With linking, also fix a wrong claim value or reactivate the account. Never repoint the IdP's `sub` |
| `user.sso_placement_conflict` | the username is distinct, but it **normalizes** onto an existing account's namespace (`alice.smith` vs `alice_smith`) | see [how names are built](concepts/placement#name-rules) — usually a local account created before SSO was set up. If it is this person's, [link it](installation/configuration.md#link-local-accounts); otherwise delete it, or change the username in the IdP |

```sh
# both carry the two usernames and the namespace in their detail
curl -s -H "Authorization: Bearer $TOKEN" \
  'https://waas.example.com/api/v1/admin/audit-logs?action=user.sso_placement_conflict' | jq
```

A user in a non-Latin script (`иван`, `王五`) is **never** refused for
this reason — those resolve through the account id instead.

## Workspace stuck in Provisioning

A pod the cluster refuses to **create** is not detected by the
operator: the workspace stays `Provisioning` with no cause shown (its
condition only says it is waiting for the desktop to become ready). The
usual cause is Pod Security Admission — the namespace's `enforce` level
refuses a container (a `privileged`, `hostPath` or `hostPort` template
sidecar under the default `baseline`, or a container without the
required `securityContext` under `restricted`). The refusal is a
`FailedCreate` event on the ReplicaSet (or StatefulSet) in the target
namespace (with `workload.kind: Pod`, in the operator's log):

```sh
kubectl -n <target-namespace> get events --field-selector reason=FailedCreate
```

Fix the template's security contexts, or the namespace level — see
[Pod Security levels](concepts/placement.md#pod-security).

## Workspace Running but not connectable

- `Ready=True` but `ConnectionReady=False`: the pod runs but the
  desktop server doesn't listen yet (or crashed). Check the pod logs in
  the target namespace.
- The desktop container **refuses to start without
  `WAAS_DESKTOP_PASSWORD`** — under the platform this is injected
  automatically; standalone/custom setups must provide it. The legacy
  name `VNC_PW` is refused with an explicit error.
- `CreateContainerConfigError`: a template `secretKeyRef` resolves in
  the **target** namespace, never the platform one — and with the
  per-user default that namespace is not known in advance. Provision the
  Secret there (External Secrets/Vault), or pin the template to a shared
  namespace where it is pre-provisioned. See
  [Placement](concepts/placement#one-pitfall-to-know-about).
- `PullSecretMissing` condition: the `WorkspaceImage`'s
  `imagePullSecretRef` points at a missing Secret — fail-closed,
  retried automatically once fixed.

## The desktop can't reach something on the network

Placed namespaces carry a **default-deny egress** policy: DNS is always
open, the public internet is allowed minus
`operator.desktopEgress.blockedCIDRs` — the cloud IMDS and, by default,
every RFC1918 range. So an internal service (package mirror, private
Git, on-prem API) is blocked until it is listed in
`operator.desktopEgress.extraAllowedCIDRs`, which wins over the blocked
ranges. Symptoms are timeouts, not errors: name resolution keeps
working. Full rule set:
[Placement](concepts/placement#what-desktops-can-reach-the-waas-default-ingress-policy).

If your CNI does not enforce NetworkPolicy **egress**, the policy is
inert — `operator.desktopEgress.enabled: false` makes that explicit
rather than leaving a policy you believe in.

## Video works, no sound

On `vnc` and `rdp`, check first that the connecting user's policy grants
[`audio.playback`](concepts/governance.md#file-transfer-audio-and-watermark):
without it the session is muted, and the portal does not say so.

`enable-audio` alone is not enough over VNC: the template's `vnc`
protocol entry also needs `exposeAudioPort: true` (opens PulseAudio's
4713 on the container and Service). Without it the session degrades
silently. See
[Templates and protocols](concepts/templates-and-protocols#vnc-audio).

## KasmVNC: Files, audio and configuration problems

How these features work: [KasmVNC sessions](concepts/kasmvnc.md). The
upload and 503 entries also apply to
[file transfer on vnc](concepts/templates-and-protocols.md#vnc-files).

- **No Files section on a `vnc` session**: the policy must grant
  `fileTransfer`, the template's `vnc` entry must declare `agent` (and
  not `enabled: false`), and the running pod must have the sidecar:
  pause and resume it.
- **Files (vnc, KasmVNC) or audio (KasmVNC) fails behind your own
  ingress**: route `/p/agent` to `wwt`, see
  [Your own ingress or gateway](installation/configuration.md#custom-routing).

- **Upload fails with 413**: the whole upload request (all its files, plus
  a little encoding overhead) is over the template's
  `agent.files.maxUploadSize` (1Gi by default), your policy's
  `fileTransfer.maxUploadBytes`, or your ingress
  controller's body limit (1m by default on ingress-nginx). The chart
  sets no body limit: raise your controller's to match, see
  [Configuration](installation/configuration#kasmvnc-uploads).
- **Upload reads "Could not reach the workspace files"**: the portal shows
  this for any failure it has no specific message for, notably a full
  home volume or a multi-file upload that failed midway. Free some space
  in the home volume; files already stored stay in `~/Uploads`.
- **Files and audio are missing from the session menu although the
  policy grants them**: the `waas-agent` is not in the running pod. Pause
  and resume the workspace if it was running when the agent arrived.
  Otherwise the template turns the agent off (`agent.enabled: false` on its
  kasmvnc entry, see
  [Configuring the agent](concepts/kasmvnc.md#configuring-the-agent)) or
  sets no `VNC_PW`.
- **Files shows 503**: the agent is in the pod but does not answer. Check
  the logs of its container.
- **The microphone toggle fails**: the browser only captures audio on
  HTTPS. A plain-HTTP deployment has no microphone, and a refused
  permission or a missing device reads the same.
- **The template editor flags a key in the YAML tab**: a key owned by
  WaaS (clipboard DLP and size limits, watermark, session and runtime
  override settings) or one the
  image does not support. Use **Remove**: the API refuses to save while
  a WaaS-owned key is set, and an unsupported one would stop KasmVNC
  from starting. See
  [Templates and protocols](concepts/templates-and-protocols#kasmvnc-configuration).
- **A template or workspace is refused with `must not set …`**: it sets
  a `kasmvnc.yaml` key or an environment variable that is
  [locked down](concepts/kasmvnc.md#locked-down-options). Remove it. A
  template stored before the upgrade is only refused once its `spec`
  changes, see the
  [upgrade notes](installation/index.md#kasmvnc-lockdown).
- **The desktop shows disconnected with Retry**: it was opened in another
  tab or device (the
  [last connection wins](concepts/kasmvnc.md#one-connection)), or the
  network dropped. Click **Retry**.
- **A large copy or paste does nothing**, or the paste leaves the desktop
  clipboard empty: it is over the policy's
  [size limit](concepts/clipboard.md#size-limits).

## `desktops are not enabled on this platform` {#desktops-host-required}

Opening a KasmVNC or Selkies desktop answers `409`:

```text
kasmvnc desktops are not enabled on this platform: an administrator must give them a hostname of their own (Helm value desktops.host), or accept that they share the portal's origin (desktops.allowSharedOrigin)
```

(`selkies desktops …` for Selkies.) Neither setting is set: choose one, see
[A separate hostname for KasmVNC and Selkies](installation/configuration.md#desktops-host).

## KasmVNC or Selkies does not open with `desktops.host` {#desktops-host}

`vnc` works but KasmVNC and Selkies fail or stay blank, after setting
[`desktops.host`](installation/configuration.md#desktops-host):

- **The portal tab is older than the change**: reload it.
- **The certificate does not cover the name**: the browser shows no
  warning inside the portal. Open `https://<desktops.host>/` in a tab: a
  certificate warning there is the cause (a 404 is normal).
- **The name does not resolve**, or not to the portal's ingress or gateway.
- **Gateway API**: no listener accepts the name. Read the status of the
  `<release>-desktops` HTTPRoute.
- **The name is on another domain than the portal**, or on another scheme
  or port.
- **Your own proxy rewrites the `Host` header**: `wwt` answers 404 `not
  served on this hostname`.

## Remote workspaces: file transfer problems

How it works: [File transfer over SFTP](guides/remote-workspaces.md#files).

- **No Files section**: tick **Files (SFTP)** on the `ssh` or `vnc`
  endpoint, check that your policy grants `fileTransfer`, then reconnect.
- **A `vnc` connect warns that file transfer is off**: the endpoint has no
  complete [SSH login](guides/remote-workspaces.md#vnc-sftp) (a username
  and a password or key). A change of hostname or SSH port deletes it.
- **Sign-in to the machine fails after you changed the
  hostname**: the stored passwords and keys were deleted; type them again.
- **"Could not reach the workspace files", or the session fails once Files
  is on**: the machine may refuse the second SSH connection (one-time
  password, per-account connection limit), reject the SSH login or host
  key, or not offer SFTP; a failed SSH connection ends a `vnc` session
  too. The same
  message shows for a file or folder the SSH account cannot read.
- **Upload reads "Too large for this workspace's upload limit"**: the file
  is over your policy's `fileTransfer.maxUploadBytes`. If the transfer had
  already started, a truncated file is left on the machine.

## Workspace stuck in Terminating

Read the `TeardownFailed` event/condition on the CR — the finalizer
retries forever rather than leak silently. Full procedure, including
the last-resort finalizer bypass:
[Workspace deletion](concepts/workspace-deletion#when-teardown-fails).

## Paused workspace didn't come back on schedule

Remember the arbitration rule: a pause wins until the *next* scheduled
start, whether it came from the user, a creation paused or the idle
suspend — that's the contract, not a missed cron. If that start has passed,
read the `Ready` condition: "scheduled start refused" gives the reason,
often the running quota. See
[Workspace lifecycle](concepts/workspace-lifecycle.md#when-a-manual-action-meets-the-schedule).

The opposite, a workspace paused with `kubectl` that starts again at once,
is explained there too.

## Where the logs are

| Component | What you'll find |
|---|---|
| operator | reconcile decisions, admission re-checks, teardown/janitor activity |
| api-server | auth, policy resolution, audit trail, session sweeper |
| wwt | session/JWT validation, guacd handshakes |
| desktop pod | Xvnc/PulseAudio/supervisord logs, entrypoint warnings (a `-dev` profile booting, a legacy `VNC_RESOLUTION` alias honored) |

All in the platform namespace (`kubectl -n waas logs deploy/...`),
desktop pods in their target namespace.
