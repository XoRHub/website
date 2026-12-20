---
sidebar_position: 2
title: Configuration
description: The Helm values that matter — ingress, SSO, database, policies, placement, metrics.
---

# Configuration

The full value list is generated into the chart's own
[README](https://github.com/XoRHub/waas/blob/main/helm/waas/README.md)
by helm-docs, and every value is documented inline in `values.yaml`.
This page walks through the groups you will actually touch.

## Ingress / routing

```yaml
ingress:
  enabled: true
  host: waas.example.com
  className: ""            # empty = cluster default
  tls:
    enabled: true
    issuerRef:
      kind: ClusterIssuer
      name: letsencrypt
```

Prefer Gateway API? Set `httpRoute.enabled: true` with your
`parentRefs`; hostnames default to `ingress.host`.

guacd is **never** routed by either — it stays ClusterIP-only, reached
exclusively through the wwt proxy after JWT validation.

## Authentication (OIDC SSO)

Local accounts work out of the box (bootstrap `admin` +
admin-created users). For SSO (worked end-to-end example:
[SSO with Authentik](oidc-authentik.md)):

```yaml
apiServer:
  oidc:
    issuerURL: https://idp.example.com/realms/main
    clientID: waas
    clientSecretRef: { name: waas-oidc, key: client-secret }
    redirectURL: https://waas.example.com/api/v1/auth/oidc/callback
    groupsClaim: groups
    adminGroups: [platform-admins]   # IdP groups granted the admin role
    disableLocalLogin: false
```

Notes worth knowing:

- The IdP's `groups` claim is mirrored at **every** SSO login and is
  what [`WorkspacePolicy` subjects](../concepts/governance) match
  against.
- `disableLocalLogin: true` disables username/password for **everyone,
  bootstrap admin included** — the api-server refuses to start if OIDC
  is not configured at the same time (a typo can never lock everyone
  out silently). Break-glass is redeploying without the flag.
- Set `adminGroups` together with `disableLocalLogin`, otherwise no
  account can ever reach the admin role through SSO.

## Database

The chart bundles PostgreSQL 18 for convenience. For production, bring
your own:

```yaml
postgres:
  enabled: false
  externalURLSecretRef: { name: waas-db, key: database-url }
```

An external URL carries its own `sslmode` — securing that connection is
yours to do. For the **bundled** instance the chart builds the URL and
pins `postgres.sslMode: disable`: the bundled StatefulSet serves no TLS,
so that is a description of reality rather than a downgrade. Raise it
only after wiring certificates into that instance yourself.

### PostgreSQL major upgrades

:::warning
The chart does **not** migrate data between PostgreSQL major versions.
Changing the major of `postgres.image` on an existing PVC makes the pod
fail with `database files are incompatible with server`.
:::

To change major, either back up the old instance with `pg_dumpall` and
restore into a new instance (delete the old `data-<release>-postgres-0`
PVC before starting the new major, or install under a new release name),
or point the chart at an external database with `postgres.enabled: false`
and `postgres.externalURL` (or `postgres.externalURLSecretRef`). Minor and
patch updates within the same major remain safe.

## Workspace placement

Where workspace **workloads** (pods, services, home PVCs) land — the
CRs themselves stay in the platform namespace:

```yaml
workspaces:
  namespace: ""                        # CR namespace; empty = release namespace
  defaultNamespacePattern: "waas-{user}"   # workload namespace pattern
```

`waas-{user}` — one namespace per user — is also the built-in default
since chart 0.3.0 (it was the shared `waas-workspaces` before). A shared
namespace is still supported, as an explicit choice:
`defaultNamespacePattern: "waas-workspaces"`. Existing workspaces never
move, and **retained home volumes do not follow a default change** — see
the migration note in [Placement](../concepts/placement).

The pattern accepts `{user}`, `{workspace}`, `{templateName}` and
`{os}` placeholders; an invalid pattern makes the operator and
api-server **refuse to start** rather than silently fall back. Details
and the precedence chain: [Placement](../concepts/placement).

## Desktop egress

Placed namespaces get a default-deny egress policy: DNS always, then the
internet minus the blocked ranges.

```yaml
operator:
  desktopEgress:
    enabled: true            # false = historical ingress-only policy (CNI escape hatch)
    allowInternet: true      # false = DNS + extraAllowedCIDRs only
    blockedCIDRs:            # defaults: cloud IMDS + RFC1918
      - 169.254.169.254/32
      - 10.0.0.0/8
      - 172.16.0.0/12
      - 192.168.0.0/16
    extraAllowedCIDRs: []    # wins over blockedCIDRs (your mirrors, internal Git…)
```

The defaults assume RFC1918 cluster networks. **On GKE** (Service CIDR
`34.118.224.0/20` by default) append your own range or the kube-apiserver
stays reachable from desktops — check with `kubectl get svc kubernetes -n
default -o jsonpath='{.spec.clusterIP}'`. Emptying the list carves out
nothing rather than restoring the defaults. Rationale and the full rule
set: [Placement](../concepts/placement#what-desktops-can-reach-the-waas-default-ingress-policy).

## Remote-workspace target guard

```yaml
apiServer:
  clusterDomain: ""        # empty = discovered from the pod's resolv.conf
  remoteBlockedCIDRs: []   # add your cluster's pod and service CIDRs
```

Remote workspaces may not point back at the cluster; the built-in filter
(loopback, link-local/IMDS, kube-apiserver ClusterIP, in-cluster names)
cannot know your pod/service CIDRs, so list them here. Scope and
deliberate exceptions: [Remote
workspaces](../guides/remote-workspaces#targets-the-api-server-refuses).

## Bootstrap policies and catalogs

```yaml
defaultPolicy:
  enabled: true          # catch-all policy, priority 0 — see values.yaml
adminPolicy:
  enabled: false         # explicit all-rights policy for admins (off by default)
catalogs:
  waasImages: { enabled: true }    # official XorHub images (ghcr.io/xorhub/waas-workspace-images)
  kasm: { enabled: false }         # upstream kasmweb images (KasmVNC — experimental)
```

Doctrine: these bootstrap CRs exist so a fresh install works without a
GitOps repo. Once `gitops/`-managed policies and images take over,
disable the matching flag — never run both for the same object name.

## Observability

```yaml
metrics:
  enabled: true                    # /metrics on every component (cluster-internal)
  serviceMonitor: { enabled: true }  # api-server + wwt (prometheus-operator)
  podMonitor: { enabled: true }      # operator
grafana:
  dashboards: { enabled: true }      # bundled dashboards (configmap or operator mode)
```

## Sizing knobs

Every component exposes `replicas`, `resources`,
`deploymentLabels/Annotations` and `podLabels/Annotations`
(`operator.*`, `apiServer.*`, `wwt.*`, `frontend.*`, `guacd.*`,
`postgres.*`). Session-related tunables live under `apiServer.*`
(`accessTokenTTL`, `connectionTokenTTL`, `streamTokenTTL`,
`eventsPollInterval`, `catalogSyncInterval`).

`streamTokenTTL` (2 min) is the lifetime of the token the portal mints
for the live-events stream. It rides the URL query string — `EventSource`
cannot set headers — so it lands in proxy access logs, and the short TTL
is what keeps such a leak worthless. Do not lengthen it to "avoid
reconnections": the frontend re-mints on every reconnect anyway, so a
longer TTL buys nothing and only widens the window.
