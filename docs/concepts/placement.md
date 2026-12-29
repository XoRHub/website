---
sidebar_position: 5
title: Placement
description: Which namespace workspace workloads land in — patterns, naming, per-namespace guardrails.
---

# Placement

The Workspace **CRs** (and all governance objects) stay in the platform
namespace; only the **workloads** — Deployment/StatefulSet/Pod,
Service, home PVC, VM — go into a target namespace. This page explains
how that target namespace is chosen and what the operator sets up in
it.

## How the target namespace is resolved

From highest to lowest priority — enforced server-side:

1. **`spec.placement.namespace` of the template** (overridable at
   instantiation if the `placement` field is delegated);
2. **the platform-wide pattern** — Helm value
   `workspaces.defaultNamespacePattern`, shared by the operator and the
   api-server. An invalid pattern makes both components **refuse to
   start** — never a silent fallback;
3. **built-in `waas-{user}`**: one namespace per user.

The built-in default isolates because the namespace is where every
per-user protection attaches — ownership label, policy-derived quota,
default-deny NetworkPolicy — and because it matches the `waas-<user>`
prefix the webhook already treats as the owner's territory. A **shared**
namespace remains perfectly legitimate, but it is an explicit admin
choice (a literal pattern on a template or in
`workspaces.defaultNamespacePattern`), never what you get by
default.

Patterns accept these placeholders — each value is sanitized (NFKD,
lowercase, DNS-1123) and hash-suffixed on truncation/collision, so two
distinct values can never silently merge:

| Token | Source |
|---|---|
| `{user}` | username — the account's label, not its internal id |
| `{workspace}` | workspace displayName |
| `{templateName}` | template `metadata.name` |
| `{os}` | template `spec.os` (`linux`/`windows`) |

An unknown placeholder is refused, never resolved to an empty string:
by the template webhook, by the API (400), and at startup for
`workspaces.defaultNamespacePattern`. A value that sanitizes to nothing
(an empty `{workspace}`, for instance) becomes `x`.

:::info Frozen at creation
The resolved value is written into `spec.targetNamespace` at creation
and **immutable** afterward. Changing the pattern only affects **new**
workspaces — existing ones keep their namespace, by design. Moving a
workspace means recreating it.
:::


The portal shows the resolved namespace at creation time, and the
template editor lists the valid placeholders.

## How names are built — and what it constrains {#name-rules}

A Kubernetes namespace name is a **DNS-1123 label**: lowercase letters,
digits and dashes, 63 characters maximum. Nothing else. Every value that
enters a name is therefore normalized first (accents folded, uppercase
lowered, anything else collapsed into `-`), and that normalization is
**lossy**. Three consequences are worth knowing before you pick a
pattern or hand out usernames.

### 1. Two usernames must not normalize to the same thing

`alice.smith`, `alice_smith`, `alice-smith` and `Alice Smith` all become
`alice-smith`. Your directory treats them as four distinct people; the
namespace cannot. WaaS refuses the second account rather than renaming
it behind your back:

- **creating a local account** returns `409` and names both sides:

  ```
  username "alice_smith" collides with the existing account "alice.smith":
  both resolve to the personal namespace "waas-alice-smith" — pick a username
  that differs by more than case, accents or separators
  ```

- **first SSO login** fails with the generic
  *"SSO login failed for this account — contact an administrator"*. The
  detail never reaches the login page (the caller is not authenticated
  yet and it would disclose another account's username) — it is in the
  audit trail, action `user.sso_placement_conflict`:

  ```
  username "alice.smith" resolves to the personal namespace "waas-alice-smith",
  already used by account "alice-smith"
  ```

**Recommendation.** Treat it as directory hygiene, not as a WaaS
setting. Directories already disambiguate homonyms (`jdoe`, `jdoe2`) —
apply the same convention here, and make usernames differ by more than
case, accents or separators. The most common way to hit this is a
**local account created before SSO was wired**, then re-created by the
IdP under a different separator: delete the stale local account rather
than renaming the person in the directory. To keep the local account
instead, [link it](../installation/configuration.md#link-local-accounts)
before that first SSO login.

:::note This rule holds whatever your pattern is

The check does not ask whether the resolved namespace is per-user. Two
accounts indistinguishable in every DNS-derived name are a defect on
their own, and a template added later can put `{user}` back into a
pattern at any time.

:::

### 2. Usernames in a non-Latin script are handled, not refused

`иван`, `王五`, `Ωμέγα` and `علي` leave **no** usable character at all —
Kubernetes accepts none of them in a namespace name, nor in a label
value (only annotation values are free-form UTF-8, which is where WaaS
keeps the username itself). Rather than collapsing every such account
into one namespace, `{user}` resolves through the account id — its first
and last groups:

```
account a1b2c3d4-5e6f-7890-abcd-ef1234567890  →  waas-a1b2c3d4-ef1234567890
account f0e9d8c7-6b5a-4321-9876-543210fedcba  →  waas-f0e9d8c7-543210fedcba
```

Predictable rather than hashed, on purpose: you can go from a namespace
back to its owner with a prefix query, and the name derives from the
same key as the namespace's `waas.xorhub.io/owner` label. Nothing to
configure, no account is ever refused for this reason.

### 3. Long values get truncated — and each token's share is fixed

The 63 characters are split as `(63 − literals) ÷ number of tokens`,
computed from the **pattern alone**. A value that fits is kept whole; a
value that overflows its share is cut and given a short hash so two long
values can never silently merge:

| Pattern | Tokens | Budget each | A value is hashed above |
|---|---|---|---|
| `waas-{user}` (built-in) | 1 | 58 | 58 characters — unreachable in practice |
| `waas-{user}-{workspace}` | 2 | 28 | 28 characters |
| `waas-{os}-{templateName}` | 2 | 28 | 28 characters |
| `waas-{user}-{templateName}-{workspace}` | 3 | 18 | 18 characters |

The share is **fixed**: a short value does not lend its unused
characters to a long one.

```
pattern  waas-{user}-{workspace}     user "alice", 28 characters each

"Poste de travail graphique"        → waas-alice-poste-de-travail-graphique
"Poste de travail graphique Ubuntu" → waas-alice-poste-de-travail-graph-8b0d3
                                       hashed, although the full name would
                                       have fit in 44 of the 63 available
```

This is deliberate: making the split adaptive would move the **future**
workspaces of users whose names are truncated today, for a cosmetic
gain.

**Recommendations.**

- **Prefer few tokens.** Each one you add roughly halves, then thirds,
  the room. The built-in `waas-{user}` is the only shape where
  truncation is effectively out of reach.
- **Think twice before putting `{workspace}` in a pattern.** Display
  names are typed by users and routinely exceed 28 characters, so hashed
  namespaces become the norm rather than the exception. `{templateName}`
  and `{os}` are admin-controlled and short — much safer companions.
- **Check the preview.** The creation dialog shows the resolved
  namespace before you commit, and the template editor shows it for the
  pattern you are writing. A hash in the preview is your signal that the
  pattern is too tight for the values it will meet.

## What the operator bootstraps in a new namespace

The namespace is created on first workload if missing. Afterward, on
namespaces the operator manages, the template's
[namespace labels and annotations](#namespace-metadata), the quota and
the network policy below are kept in sync. The Pod Security labels and
the cleanup-policy label are create-only (a missing cleanup-policy label
is back-filled on namespaces the operator created):

- **Labels**: `app.kubernetes.io/managed-by=waas-operator`, the owner
  label (personal namespaces only — the nominal case under the per-user
  default), and the [Pod Security levels](#pod-security) (by default
  `enforce=baseline`, `warn=restricted`) — plus the template's
  `placement.namespaceLabels/Annotations`, filtered by the
  [reserved-domain denylist](#reserved-metadata-domains).
- A **`waas-quota` ResourceQuota** derived from the owner's policy
  aggregate caps, personal namespaces only (defense in depth — the
  webhook remains the primary enforcement). It follows the policy on
  every reconcile, in both directions: a policy edit raises or lowers
  it, and it is removed when the policy drops its aggregate caps. A
  hand-edited quota carrying the `managed-by` label is reverted at the
  next reconcile; to take the quota over (admin, GitOps), remove its
  `app.kubernetes.io/managed-by=waas-operator` label and the operator
  leaves it alone. When several workspaces of one owner share the
  namespace, the oldest one drives the quota. Nothing changes while the
  owner's policy cannot be resolved. Lowering it below current usage is
  applied anyway, with a `NamespaceQuotaBelowUsage` Warning event:
  Kubernetes keeps the running pods and refuses new ones until usage
  drops.
- A **`waas-default-ingress` NetworkPolicy**, ingress *and* egress
  (see below). Like the quota, it is reconciled — drift on it is healed,
  unless it lost its `managed-by` label (then it is yours).
- **No user RBAC**, and no ServiceAccount token mounted in the desktop
  pod: users never talk to the Kubernetes API directly — everything goes
  through the portal or your GitOps pipeline.

Namespace metadata is only one of the template's three metadata
surfaces, each with its own sync model: namespace labels/annotations
are **synced in place** with removal tracking
([below](#namespace-metadata)), so are
[workload metadata](#workload-metadata) on the Deployment or StatefulSet
object (its pods follow **by rollout**) and home-PVC metadata
(`spec.homeVolume`, see [Volumes](volumes)).

### Workload labels and annotations {#workload-metadata}

`workload.labels` and `workload.annotations`, merged with the workspace's
`metadata` override, are set on the desktop's Deployment or StatefulSet
and on its pods.

- **On the Deployment or StatefulSet object**, added, changed and removed
  keys are applied at reconcile, without restarting the desktop. Keys
  never declared are left alone.
- **On the pods**, the change applies when the desktop is next stopped,
  resumed or reloaded.
- **Bare `Pod` workloads and KubeVirt VMs** have no in-place sync.
- **Upgrading from a release where the object's metadata was
  create-only:** the first reconcile after the upgrade overwrites hand
  edits on declared keys. Keys removed before the upgrade stay on the
  object; remove them by hand.
- **A value Kubernetes rejects** (a label value containing a space, for
  instance) is reported as a [refused update](#refused-updates), and no
  metadata change is applied to the object until it is fixed. The pods
  carry the same value, so the pod update is refused too.

### Refused updates {#refused-updates}

When Kubernetes refuses to create or update a desktop's workload (an
invalid template value, an admission webhook), the workspace card shows
the reason. A `WorkloadUpdateRejected` Warning event and an operator log
line carry the same message, once per occurrence. The message goes when
the update passes.

| Case | What happens | Message starts with |
|---|---|---|
| The workload cannot be created | The workspace is `Failed`. Retried every 30 seconds. | `creation refused, the desktop was not created` |
| **Resume** is refused | The desktop is **not** started on its previous pod template. The workspace is `Failed` and stays down. Retried every 30 seconds and when the template is edited; it then resumes by itself. | `resume refused, the desktop was not started` |
| **Pause**, manual or scheduled, with a refused pod template | The pause still works: the desktop stops on its previous pod template and the update stays pending. | `new configuration refused, the workspace is stopped on its previous one` |
| Kubernetes refuses the **stop itself** | The desktop keeps running and the workspace is not reported as paused. Retried every 30 seconds. | `pause refused, the desktop is still running` |
| **Reload** is refused | The desktop keeps running and the request is dropped: it never restarts the desktop later. Reload again once the template is fixed. | `reload refused, the desktop keeps running on its previous configuration` |
| Labels or annotations of the Deployment or StatefulSet are refused | The object keeps its previous ones. | `labels and annotations refused, the workload object keeps its previous ones` |

The rest of the message is the fingerprint of the refused configuration
and the error Kubernetes returned.

A bare `Pod` workload is reloaded by deleting the pod and creating a new
one. If Kubernetes refuses the new pod, the previous one is already
gone: the workspace is `Failed` with `creation refused` until the
template is fixed.

### Namespace labels and annotations {#namespace-metadata}

`placement.namespaceLabels` and `placement.namespaceAnnotations` follow
the template on namespaces the operator manages (those carrying its
`managed-by` label), existing ones included: added, changed and removed
keys are applied at reconcile. Other namespaces are never written.

- **Keys the template never declared are left alone.** A key it declares
  is taken over, whoever set it first, and removed if the template later
  drops it.
- **Upgrading from a release where this metadata was create-only:** the
  first reconcile after the upgrade overwrites hand edits on keys the
  template declares. Keys dropped from a template before the upgrade stay
  on the namespace; remove them by hand.
- **Shared namespaces:** the template of the oldest live workspace in the
  namespace decides, whoever owns it. If that workspace is stuck (its
  template was deleted, or it is denied), the metadata stays as it is
  until the workspace is fixed or deleted. Once it is deleted, the next
  oldest one applies at its next reconcile.
- **A value Kubernetes rejects** (a label value containing a space, for
  instance) raises a `NamespaceMetaRejected` Warning event on the
  workspace, which otherwise reconciles normally. No metadata change on
  that namespace is applied until the template is fixed.

Shared namespaces — the opt-in exception: a literal pattern like
`waas-workspaces`, or `{os}`/`{templateName}` — get **neither** an
ownership label **nor** an auto ResourceQuota, since they host several
owners and a shared quota would cap the whole team at one person's
budget; set your own namespace quota if you want one. The webhook stays
the per-user enforcement either way.

For non-admins, a namespace **deviating** from the server-resolved
default must either be an existing namespace labeled with their
ownership, or match the `waas-<user>` prefix recomputed from the trusted
identity — and in that second case only while the namespace is free or
already theirs. Under the `waas-{user}` default, a name inside
someone's prefix territory (`waas-alice-lab` for `alice`) may well be
the personal namespace of the user `alice-lab`, quota and retained
volumes included: the prefix is a name rule, not proof of ownership, so
the webhook refuses it with `PlacementDenied`. Anti-spoofing is
webhook-enforced, fail-closed. System namespaces (`kube-*`, the platform
namespace) are refused for everyone.

### What desktops can reach: the `waas-default-ingress` policy

Despite its name, it shapes both directions:

- **Ingress**: denied except from the CR namespace and the release
  namespace — that's where guacd/wwt run, and they need to reach the
  desktops — and only on the TCP ports the workspace Services of the
  namespace expose (protocol ports, the PulseAudio port when a template
  exposes it, the waas-agent port).
- **Egress**: **default-deny** as well. DNS (53 UDP+TCP, any
  destination) is always allowed — a desktop that cannot resolve is a
  broken desktop — then the public internet minus
  `operator.desktopEgress.blockedCIDRs`, plus any `extraAllowedCIDRs`.

The blocked defaults are the cloud IMDS `/32` and the RFC1918 ranges, so
a desktop reaches neither the kube-apiserver nor the platform namespace.

:::warning Those defaults assume RFC1918 cluster networks
On a provider that puts the Service CIDR outside RFC1918 — GKE defaults
to `34.118.224.0/20` — the kube-apiserver stays reachable from desktops
until you append your own range. Check it:

```sh
kubectl get svc kubernetes -n default -o jsonpath='{.spec.clusterIP}'
```

Emptying `blockedCIDRs` means "carve out **nothing**", not "use the
defaults" — override entries, never reset the key.
:::

Desktops needing an internal service (a package mirror, a private Git)
get it through `extraAllowedCIDRs`, which wins over the blocked ranges.
`operator.desktopEgress.enabled: false` renders an
ingress-only policy — the escape hatch for CNIs that do not enforce
egress rules.

### Pod Security levels {#pod-security}

The Pod Security Admission levels (`pod-security.kubernetes.io/<mode>`)
stamped on a namespace the operator **creates** resolve per mode
(`enforce`, `warn`, `audit`), first set wins:

1. the template's `spec.placement.podSecurity.{enforce,warn,audit}`
   (`privileged`, `baseline` or `restricted`, each optional);
2. the platform default, Helm `operator.podSecurity.{enforce,warn,audit}`
   (see [Configuration](../installation/configuration.md#pod-security));
   an unknown level makes the operator refuse to start;
3. the built-in: `enforce=baseline`, `warn=restricted`, no `audit` label.

```yaml
spec:
  placement:
    namespace: waas-priv-{user} # its own namespaces, see below
    podSecurity:
      enforce: restricted
```

- **Create-only.** The levels shape namespaces created from then on.
  Changing a template or the Helm defaults never relabels an existing
  namespace — align it by hand, the operator never reverts you:

  ```sh
  kubectl label ns <workspace-namespace> \
    pod-security.kubernetes.io/enforce=restricted --overwrite
  ```

- **`placement.podSecurity` is the only door.** The labels cannot be
  set through `placement.namespaceLabels`: every `*.kubernetes.io` key
  is reserved there, `pod-security.kubernetes.io/*` included.
- **Shared namespaces keep their first creator's levels.** Templates
  whose pattern resolves to the same namespace (two templates on the
  default `waas-{user}`, for instance) share it, and the namespace keeps
  the levels of whichever template created it. Give templates with
  different levels distinct `placement.namespace` patterns, such as
  `waas-priv-{user}`. The template webhook (shown by `kubectl apply`)
  and the portal's template editor (after the save) **warn, without
  refusing**, when a template with an explicit `enforce` shares its
  pattern with another template whose explicit `enforce` differs; a
  template that sets no `enforce` is not compared.

#### The fail-closed check

When a template sets `podSecurity.enforce` **explicitly**, the operator
reads the existing target namespace before creating a workspace's
compute. Unless its `pod-security.kubernetes.io/enforce` label is
exactly that level, the workspace goes **`Failed`** with reason
`NamespacePodSecurityMismatch` and a Warning event of the same reason,
naming the fix:

```
namespace "waas-alice" has enforce=baseline, template "prod" requires
restricted; relabel the namespace (pod-security.kubernetes.io/enforce=restricted),
or recreate the workspace once the template has its own placement.namespace pattern
```

Looser would silently weaken the template, stricter would get its pods
refused; a namespace without the label (typically admin-created) counts
as a mismatch.

- It **recovers on its own**: the check retries on a slow loop, so
  relabelling the namespace unblocks the workspace. Changing the
  template's `placement.namespace` does not — the target namespace is
  [frozen at creation](#how-the-target-namespace-is-resolved), so delete
  and recreate the failed workspace.
- It only gates **workspaces without compute** (paused ones included): a
  workspace whose pods already exist is never failed by it.
- Templates **without** an explicit `enforce` are not checked.
- `warn` and `audit` are only compared when `enforce` is explicit too;
  a mismatch there only raises a Warning event, the workspace proceeds.

#### Why `baseline` by default, and raising it

The default is `baseline` because **choosing the level is the cluster
administrator's call, not the platform's** — the same reason the desktop
container ships no `securityContext` of its own. A hardened cluster
usually fills that field with a cluster-wide mutation policy (Kyverno,
`MutatingAdmissionPolicy`, Gatekeeper), and those are almost always
written *add-if-absent*: a pre-filled field would silently take desktop
pods out of your policy. `warn=restricted` is the canary — the cluster
tells you what raising `enforce` would cost, without breaking a session.

**`restricted` prerequisite**: every container must run as non-root
(`runAsNonRoot: true`, pod or container level) and carry
`allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` and
`seccompProfile: RuntimeDefault`. WaaS leaves the desktop's
`securityContext` empty on purpose, so supply them with a template
`workload.securityContext`/`podSecurityContext` (and on each template
sidecar and init container) or a cluster mutation policy, otherwise the
pods are refused and the workspace
[stays `Provisioning`](../troubleshooting.md#workspace-stuck-in-provisioning).

:::warning Template write access includes `privileged`
`podSecurity` is an enumerated field, so a `privileged` level is
explicit and visible in review — but anyone who can write templates can
request it for the namespaces their templates create. The portal only
lets admins write templates; grant Kubernetes write access to
`WorkspaceTemplate` accordingly.
:::

## Namespace cleanup

`placement.cleanup` on the template, **frozen on the namespace at
creation**:

- **`Retain`** (default): the namespace is never auto-deleted.
  Rationale: deleting a namespace deletes its PVCs, and home volumes
  outlive workspace deletion — Retain is the only default that cannot
  destroy data.
- **`DeleteWhenEmpty`** (opt-in): the operator's namespace janitor
  deletes the namespace once no WaaS-managed object remains in it — a
  [retained home volume](volumes) keeps it alive, and the volume's
  later deletion re-triggers the janitor.

One exception to both: when an **account is deleted**, its empty personal
namespaces are removed (see
[Deleting a user](../admin/daily-operations.md#people-care)).

With the per-user default, `Retain` means one `waas-<user>` namespace
per user survives the deletion of their last workspace — coherent with
the reason `Retain` exists (the retained home PVC lives there) and
reused by that user's next workspace.

## Workload naming

The api-server computes a workload name from the display name
(sanitized, collision-suffixed per namespace) and freezes it:
Deployment/Service = `<workloadName>`, home PVC =
`<workloadName>-home`. Renaming a workspace's display name never
renames the compute. The workspace webhook refuses two workspaces with
the same workload name in one target namespace.

A Workspace with an empty `spec.targetNamespace` and
`spec.workloadName` (one applied with `kubectl` without them) keeps the
legacy placement: its workload lives next to the CR, named
`ws-<CR name>`. Those legacy names count in the collision check too.

## Reserved metadata domains {#reserved-metadata-domains}

Every custom label or annotation a template or workspace sets
(`placement.namespaceLabels/Annotations`, the workload's
`labels/annotations`, `homeVolume.volumeClaimTemplate.metadata`, the
`metadata` override) is checked against the same denylist, at admission
and again at reconcile.

These domains are always refused, subdomains included:

- `kubernetes.io` (so `pod-security.kubernetes.io`, `kubectl.kubernetes.io`…)
- `k8s.io`
- `xorhub.io` (the platform's own labels)

The rest of the list is yours, in the chart value
`workspaces.metadataDenylist`, shared by the operator and the api-server.
By default:

```yaml
workspaces:
  metadataDenylist:
    - argoproj.io         # GitOps ownership
    - istio.io            # injectors
    - istio-injection     # a bare key, without a domain
    - linkerd.io
    - vault.hashicorp.com
    - cilium.io
    - openshift.io
    - gatekeeper.sh       # includes admission.gatekeeper.sh/ignore
```

An entry is a domain, which refuses the keys of that domain and of its
subdomains (`argoproj.io` refuses `argocd.argoproj.io/sync-options`), a
bare key name, which refuses that exact key without a domain, or a full
key such as `sidecar.istio.io/inject`, which refuses that key only. You
may remove any entry, for example `istio-injection` to let a template
opt its namespaces into the mesh; `[]` keeps only the three domains
above. Removing an entry lets every template author and, with the
`metadata` right, every user set those keys where they apply.

If your cluster uses Multus, add `cni.cncf.io` to stop templates and
workspaces from attaching extra networks.

Other keys without a domain are allowed. The operator's own labels are
applied after the merge, so they always win.

:::note

Adding an entry does not clean up what is already there: a key the
operator stamped earlier on a namespace, a home volume or a
Deployment/StatefulSet object stays, and the operator no longer updates or
removes it. Remove it by hand.

:::

## One pitfall to know about

A template's `env.valueFrom.secretKeyRef` resolves in the **pod's**
namespace — the target namespace, never the platform namespace,
whatever the pattern. A template referencing a Secret that only exists
in the platform namespace breaks at startup
(`CreateContainerConfigError`).

What the per-user default changes is that the target namespace is no
longer **known in advance**, so the Secret cannot simply be
pre-provisioned once. Two supported ways out: provision it into the
target namespaces (External Secrets/Vault), or pin the template to a
shared namespace known in advance where the Secret is pre-provisioned
(`placement.namespace: waas-workspaces`, an explicit literal instead of
the `waas-{user}` default).

Protocol `credentialsSecretRef`s are **not** affected — they resolve
server-side in the platform namespace.
