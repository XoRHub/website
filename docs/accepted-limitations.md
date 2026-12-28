---
sidebar_position: 10
title: Accepted limitations
description: What is accepted as it is — KasmVNC and Selkies desktops sharing the portal's web origin by default, what remains once they have their own hostname, and the delegated rights the portal does not surface.
---

# Accepted limitations

## KasmVNC and Selkies share the portal's web origin by default {#desktop-origin}

[KasmVNC](concepts/kasmvnc.md) and [Selkies](concepts/selkies.md) desktops
serve their own web pages. By default these come from the **same web
origin as the portal**. Code
running inside such a desktop can therefore act with the portal session
of the signed-in person viewing it — **with an administrator's rights if
that person is an administrator**.

**The fix is a hostname of their own**: set the chart's
[`desktops.host`](installation/configuration.md#desktops-host). The
browser then keeps these pages away from the portal and its API. It is off
by default because it needs a second DNS name and a certificate for it.

Without it:

- **Administrators: open these desktops from a non-admin account.**
- Treat untrusted content inside these desktops (files, web pages,
  applications, images you do not control) as able to reach the account
  you are viewing them with.

The guacd protocols (`vnc`, `rdp`, `ssh`) are not concerned: the portal
draws those sessions itself and loads no page from the desktop.

### What remains with a separate hostname {#desktops-host-limits}

- **All KasmVNC and Selkies desktops share that one hostname.** They are
  separated from the portal, not from each other: do not open a desktop you
  do not trust next to a sensitive one in the same browser.
- **A desktop's page can still send the browser tab to another site**
  after you click inside it. If a sign-in page shows up unexpectedly, check
  the address bar before you type a password.
- **A desktop's page can still disturb the portal's sign-in** in the same
  browser, because both names share a parent domain. If the portal answers
  `more than one session cookie`, delete the cookies of that domain and
  sign in again; if you find yourself in an account that is not yours, do
  the same. A later release is planned to close this.

Limiting [which images users can run](concepts/governance.md) is what
bounds these three.

## Rights without a portal UI

The portal is a **mirror** of your server-side rights, never the
enforcement point. The admission webhook judges every request the same
way whether it comes from the portal, `curl` or `kubectl` — so a few
delegated rights deliberately have **no portal UI**: they exist, they
are enforced, but exercising them requires the API or the CRDs.

This section lists each of those gaps, what it means in practice, and the
supported way through. Nothing here is a backdoor: every example below
goes through the exact same governance as a portal click.

Getting a token for the `curl` examples (local accounts; with SSO, reuse
the browser session's bearer token):

```sh
TOKEN=$(curl -s -X POST https://waas.example.com/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"marc","password":"…"}' | jq -r .data.accessToken)
```

### Advanced overrides: security contexts and volumes

A template can delegate the `securityContext`, `podSecurityContext` and
`volumes` override rights. The portal offers **no editor** for them —
they are pod-spec-shaped, and a form would only pretend to make them
safe. If the right is delegated to you, you can use it at **creation
time** through the API.

**Example — what it implies.** Your `dev-tools` template delegates
`securityContext` and `volumes`; you need `SYS_PTRACE` to run
`strace`/`gdb` plus a scratch volume. The portal cannot express this;
this request can:

```sh
curl -X POST https://waas.example.com/api/v1/workspaces \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{
    "templateRef": "dev-tools",
    "displayName": "debug box",
    "overrides": {
      "securityContext": {"capabilities": {"add": ["SYS_PTRACE"]}},
      "volumes": [{"name": "scratch", "emptyDir": {"sizeLimit": "2Gi"}}],
      "volumeMounts": [{"name": "scratch", "mountPath": "/scratch"}]
    }
  }'
```

Declaratively, the same thing is a [Workspace CR](guides/using-the-crds)
with the identical `spec.overrides` block.

If the template does not delegate the right, the webhook denies with the
usual `[Reason] message` format:

```
[OverrideNotAllowed] template "dev-tools" does not allow overriding "securityContext" (allowed: [resources env])
```

:::warning Semantics and lifecycle

- `securityContext` and `podSecurityContext` **replace** the template's
  values wholesale; `volumes`/`volumeMounts` are **appended** (an entry
  with the same name as a template volume wins over it).
- These overrides are **creation-time only**: the runtime
  reconfiguration endpoint (`PATCH /workspaces/{id}/overrides`) does not
  accept them. To change them, delete the workspace **keeping its home
  volume**, then recreate with the new overrides and `homeVolumeName`
  pointing at the retained volume.

:::

#### Before you delegate these rights (admins)

:::danger These rights gate the *field*, not its *content*

`allowedFields` decides **whether** a user may set `volumes`,
`securityContext` or `podSecurityContext`. It does not — and
deliberately will not — inspect **what** they put in it. Read literally,
that means:

**`volumes`** accepts any Kubernetes volume source. A user who has the
right can attach:

```yaml
volumes:
  - name: anything
    secret:
      secretName: <any Secret sitting in the workspace namespace>
```

and read that Secret from their desktop. The workspace namespace
normally holds at least the registry pull secret and the pod copy of
the generated desktop password. The same reachability comes through
`projected:`, which can also re-introduce a ServiceAccount token WaaS
otherwise disables. On clusters not enforcing Pod Security Admission
`restricted`, `cephfs`, `rbd` and `iscsi` are reachable too, each with
its own `secretRef`.

**`securityContext`** covers the whole struct, `privileged: true`
included. **`podSecurityContext`** is the pod-level twin — `runAsUser: 0`,
`fsGroup`, `supplementalGroups`, `sysctls`. Only the namespace's Pod
Security Admission level stops either — the level the namespace
carries: by default the one it was created with (the creating
template's [`placement.podSecurity`](concepts/placement.md#pod-security),
else the platform default, `baseline` unless configured).

:::

**Why WaaS does not validate the content.** Pod Security Admission is
not the safety net here: the `restricted` level explicitly **permits**
`secret` and `projected` volumes, because mounting a Secret from your
own namespace is ordinary Kubernetes. Re-implementing that judgement
inside WaaS would mean running a second policy engine over a volume
schema that grows with every Kubernetes release — and it would put the
decision in the wrong place. **Constraining how a delegated pod-spec
field may be used is cluster administration**, and Kubernetes already
ships the tools for it.

**What to do instead.** Treat all three rights as equivalent to handing
out namespace-level access:

1. **Delegate them only to people you would trust with `kubectl` on the
   target namespace.** That is the honest mental model — everything
   above follows from it.
2. **Prefer the alternatives when they fit.** A shared filesystem is
   better served by an admin-provisioned PersistentVolumeClaim, or by a
   volume declared **in the template**, than by a user-authored inline
   volume. Both keep you in control of *which* storage is reachable.
   Same for secrets: inject them from the template, never through a
   user override.
3. **If you must delegate with partial trust, pair it with an admission
   policy.** A `ValidatingAdmissionPolicy` (GA in Kubernetes 1.30, beta
   since 1.28, no extra component), Kyverno or Gatekeeper, scoped to your
   workspace namespaces, is where you express rules like "no `secret`
   volumes in tenant-created pods".

:::info The default policy does not grant these

The bootstrap `WorkspacePolicy` shipped by the Helm chart grants
`env`, `resources` and `schedule` — **not** `volumes`, and never the
security contexts. The reference GitOps policy set does the same.
Granting them is an explicit, auditable change on your side.

**Chart 0.2.x and earlier did grant `volumes`** in that bootstrap
policy; 0.3.0 drops it. Upgrading does not rewrite a policy you already
have, so check `defaultPolicy.overrides.allowedFields` on an existing
install. If you relied on it, add it back deliberately — after reading
the warning above.

:::

### Choosing the target namespace at creation

A template (or policy) can delegate the `placement` right, and the
creation API accepts a `targetNamespace` that overrides the template's
[placement pattern](concepts/placement). The portal never offers this
field — it always uses the resolved pattern and shows you the preview.

**Example — what it implies.** Your team shares `waas-team-blue`
(common quota, team NetworkPolicy) and your template's pattern would
put you in `waas-marc`. With the `placement` right:

```sh
curl -X POST https://waas.example.com/api/v1/workspaces \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{
    "templateRef": "xfce",
    "targetNamespace": "waas-team-blue"
  }'
```

Declaratively: set `spec.targetNamespace` on the Workspace CR. Either
way the value is **frozen at creation** — a workspace never moves.

:::warning Typos create namespaces

Namespace placement is create-only bootstrap: if the target namespace
does not exist, the operator **creates it** — with the full quota /
NetworkPolicy / Pod Security bootstrap. A typo (`waas-team-bleu`) does
not fail; it silently mints a new, fully equipped namespace. Check the
spelling, and check `kubectl get ns` afterwards if in doubt. This
namespace-sprawl risk is exactly why the portal has no free-text field
for it.

:::

### Metadata overrides show your override, not the merged result

With the `metadata` right you can set labels/annotations on your
workspace's workload, from the creation dialog and the runtime settings
tab. The portal shows **your override as stored** — not the final
metadata of the workload, which is the template's metadata merged with
yours, where **platform and template keys always win** and reserved
domains (`waas.xorhub.io/*`, `kubernetes.io/*`, …) are rejected
server-side:

```
[OverrideNotAllowed] overrides.labels: metadata key "waas.xorhub.io/owner" is reserved ("xorhub.io" is on the platform's denylist)
```

**Example — what it implies.** The template stamps `team: platform` on
the workload; you override `team: blue`. The settings tab shows `blue`
(your override, faithfully), but the deployed workload carries
`platform` — the template's key shadows yours.

There is nothing to bypass here; the truth is always on the workload
object, whose namespace and name the workspace card displays:

```sh
kubectl -n <namespace> get deploy <workloadName> \
  -o jsonpath='{.spec.template.metadata.labels}'
```

If a label of yours does not appear there, it collided with a template
or platform key — pick a key the template does not set.
