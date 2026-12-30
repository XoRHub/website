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

### Your own ingress or gateway {#custom-routing}

If you route to WaaS with objects of your own, send:

| Hostname | Path | Service (port) |
|---|---|---|
| portal | `/api`, `/.well-known/jwks.json` | `<release>-api-server` (8080) |
| portal | `/ws`, `/p/agent` | `<release>-wwt` (8081) |
| portal, or `desktops.host` when set | `/p/kasmvnc`, `/p/selkies` | `<release>-wwt` (8081) |
| portal | everything else | `<release>-frontend` (8080) |

- `/p/agent` carries the files of `vnc` and `kasmvnc` sessions and the
  audio of `kasmvnc` ones. It always stays on the portal's hostname.
- The `wwt` routes need WebSocket upgrades and long timeouts (the chart's
  Ingress uses 3600 s); `/p/agent` also needs the
  [upload body limit](#kasmvnc-uploads).
- Forward the original `Host` and set `X-Forwarded-Proto` to the scheme the
  browser used.
- Serve the portal over HTTPS only: redirect `http` to `https`.

## A separate hostname for KasmVNC and Selkies {#desktops-host}

KasmVNC and Selkies desktops serve their own web pages. Their sessions
open only with one of these two settings; by default neither is set and
they are [refused](../troubleshooting.md#desktops-host-required):

| Setting | KasmVNC and Selkies sessions |
|---|---|
| `desktops.host` set (recommended) | open, isolated from the portal |
| no `desktops.host`, `desktops.allowSharedOrigin: true` | open on the portal's hostname, [not isolated from the portal session](../accepted-limitations.md#desktop-origin): you accept the risk |
| neither (default) | refused (`409`) |

To isolate them:

```yaml
ingress:
  host: waas.example.com
desktops:
  host: desktops.waas.example.com   # empty by default
```

To keep a single hostname instead:

```yaml
desktops:
  allowSharedOrigin: true   # no effect once host is set
```

A page served by a desktop then runs with the portal's origin and can act
as the signed-in user: only offer images you trust, and do not administer
WaaS from an account that opens these desktops. After withdrawing this
opt-in, restart `wwt` to cut the sessions already running.

`vnc`, `rdp` and `ssh` sessions use neither setting.

**Choosing the name.** The chart refuses to render when one of the first
three rules is broken; the last one is yours to check:

- a bare hostname, without scheme, port or path;
- different from `ingress.host` and every `httpRoute.hostnames` entry, and
  not covered by a wildcard among them;
- the portal itself on **exactly one** hostname, not a wildcard. With both
  `ingress` and `httpRoute` enabled, they must use the same one;
- on the **same site** as the portal: the same registrable domain
  (`example.com` here), scheme and port. Otherwise the desktops
  do not open.

**Setting it up:**

1. **DNS**: point the new name at the same ingress or gateway as the
   portal. Do it first if your certificates use an HTTP-01 challenge.
2. **Certificate**:
   - *Ingress*: the chart adds the name to the Ingress' TLS hosts. With
     `ingress.tls.issuerRef` set, cert-manager reissues the certificate for
     both names. If you fill the `<release>-public-tls` Secret yourself, its
     certificate must cover both.
   - *Gateway API*: the chart creates a second `HTTPRoute`,
     `<release>-desktops`, with the same `httpRoute.parentRefs`. The Gateway
     is yours: a listener must accept the new name, with a certificate for
     it (below).
3. **Upgrade** the release with the value, then **reload every open portal
   tab**: KasmVNC and Selkies desktops no longer open in a tab loaded
   before. The same applies when you change or remove the value. As on any
   upgrade that restarts `wwt`, sessions in progress are cut.
4. **Check**: open a KasmVNC or Selkies desktop. If it stays blank, see
   [Troubleshooting](../troubleshooting.md#desktops-host).

A Gateway with one listener per name:

```yaml
spec:
  listeners:
    - name: portal
      hostname: waas.example.com
      port: 443
      protocol: HTTPS
      tls: { certificateRefs: [{ name: waas-tls }] }
    - name: desktops
      hostname: desktops.waas.example.com
      port: 443
      protocol: HTTPS
      tls: { certificateRefs: [{ name: waas-desktops-tls }] }
```

Both routes use the same `parentRefs`: with a `sectionName`, that single
listener must accept both names. Leave it out to use two listeners as
above, and set the listeners' `allowedRoutes` if the Gateway lives in
another namespace.

**What each name serves.** The desktops' hostname serves `/p/kasmvnc` and
`/p/selkies` and nothing else; the portal's no longer serves these two.
With [your own routing](#custom-routing), move them, and still set
`desktops.host` and `ingress.host`: the components read both names from
there.

What this does not cover is listed in
[Accepted limitations](../accepted-limitations.md#desktops-host-limits).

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

### Adding SSO when local accounts already exist {#link-local-accounts}

By default an SSO login never takes over an existing account: a person
who already has a local account is refused (same username) or gets a new,
empty one. `linkClaim` (environment variable `WAAS_OIDC_LINK_CLAIM`, off
by default) lets their **first** SSO login take over the local account,
with its workspaces, volumes and namespace.

```yaml
apiServer:
  oidc:
    linkClaim: waas_account
```

In the IdP:

1. Create a **dedicated** claim (here `waas_account`) that only the SSO
   administrator can set. Users must not be able to edit it: its value
   chooses which account they get.
2. Send it in the **id_token** (the userinfo endpoint is not read). If
   your IdP ties the claim to a scope, add that scope to
   `apiServer.oidc.scopes`.
3. For each person with a local account, set the value to their local
   username, **exactly** (same case, no extra spaces).

Set the values **before** people first sign in through SSO: the claim is
read on the first login only.

The api-server refuses to start if `linkClaim` names the username claim,
the groups claim, or one of `sub`, `preferred_username`, `email`, `name`,
`given_name`, `family_name`, `middle_name`, `nickname`, `upn`.

The login is refused (audit action `user.sso_link_conflict`) when the
named account is deactivated or already linked to another SSO identity.
There is no unlink operation.

After linking:

- The account keeps its local username.
- Its local password keeps working, unless `disableLocalLogin` is set.
  An account created by SSO has no password.
- The person can change that password on their **Profile** page, unless
  local login is disabled.
- Groups come from the IdP. So does the role when `adminGroups` is set:
  **a local admin who is not in one of those groups becomes a user.**
- **Do not give the claim to the bootstrap admin.** Keep that account
  local: it is your way back in when the IdP is down.

**If a value was wrong** (it matches no account), the person gets a new,
empty account and the claim is not read again for them. Fix the value in
the IdP, delete the new account, then have them sign in again.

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

`postgres.networkPolicy.enabled: true` lets only the api-server reach the
bundled PostgreSQL (it needs a CNI that enforces NetworkPolicy). It is off
by default. Before turning it on, add a NetworkPolicy of your own for every
other client, such as backup jobs, dashboards or admin tools: they are cut
off otherwise.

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

## Pod Security {#pod-security}

The platform defaults of the Pod Security Admission levels the operator
stamps on the namespaces it **creates**, for each mode a template's
`placement.podSecurity` leaves unset:

```yaml
operator:
  podSecurity:
    enforce: baseline     # privileged | baseline | restricted
    warn: restricted
    audit: ""             # empty = no audit label
```

An empty `enforce` or `warn` falls back to the built-in (`baseline`,
`restricted`); `privileged` neutralizes a mode. An unknown level makes
the operator refuse to start. Create-only: existing namespaces keep
their Pod Security labels. Resolution, the fail-closed check and the `restricted`
prerequisites: [Pod Security levels](../concepts/placement.md#pod-security).

## Policy bypass

```yaml
operator:
  policyBypass: "system:masters"   # comma-separated users and groups
```

Callers listed here (Kubernetes usernames or groups) are admitted by the
Workspace admission webhook **without** the identity and policy checks
(owner match, policy, catalog, quotas), with an admission warning
instead. Identity immutability on update, home-volume adoption and the
structural placement rules still apply to them. Add your GitOps applier
ServiceAccount if it manages Workspace CRs, for example
`system:masters,system:serviceaccount:argocd:argocd-application-controller`,
and keep the list short. The bypass covers admission only: before
creating compute, the operator still re-checks the workspace against its
owner's policy, the catalog and the quotas, so a workspace its owner may
not have is admitted, then goes `Failed` with the denial reason.

## Upload size and the ingress {#kasmvnc-uploads}

The `waas-agent` next to a kasmvnc or
[vnc](../concepts/templates-and-protocols.md#vnc-files) desktop accepts uploads up to its
template's `agent.files.maxUploadSize`, `1Gi` by default (see
[Configuring the agent](../concepts/kasmvnc.md#configuring-the-agent)).
The chart has no value for it. A policy can lower the limit for its users
with [`fileTransfer.maxUploadBytes`](../concepts/governance.md#file-transfer-audio-and-watermark).

The upload also crosses your ingress or gateway, which has its own body
limit. **The chart does not set it**: it depends on your controller and
must be at least the largest upload size of your templates. ingress-nginx
cuts bodies at **1m** by default, so set:

```yaml
ingress:
  annotations:
    nginx.ingress.kubernetes.io/proxy-body-size: "1g"
```

`ingress.annotations` are added to the chart's `Ingress` and win over the
chart's own annotations (the proxy timeouts and
`proxy-request-buffering: "off"`). They apply to the whole Ingress, so
every path gets the larger limit.

:::note Another ingress controller or a Gateway
Use your controller's own annotation or configuration for the request
body limit; without it uploads fail at the edge before reaching WaaS. The
Gateway API `HTTPRoute` sets no body limit of its own; whether your
Gateway implementation adds one is its own configuration.
:::

## Extra env, volumes and mounts

Every component (`operator`, `apiServer`, `wwt`, `frontend`, `guacd`)
accepts `extraEnv`, `extraEnvFrom`, `extraVolumes` and
`extraVolumeMounts`, appended to its container after the chart's own
entries. An `extraEnv` entry with the name of a chart-set variable comes
last and wins.

The typical use is a **custom CA** for the api-server's outbound TLS (OIDC
provider, catalog sync, Wake-on-LAN relay). The image is distroless with a
read-only root, so a mounted volume is the only way, and Go honors
`SSL_CERT_FILE`:

```yaml
apiServer:
  extraVolumes:
    - name: ca
      secret: { secretName: my-ca }
  extraVolumeMounts:
    - { name: ca, mountPath: /etc/waas/ca, readOnly: true }
  extraEnv:
    - name: SSL_CERT_FILE
      value: /etc/waas/ca/ca.crt
```

## guacd network policy

```yaml
guacd:
  networkPolicy:
    enabled: true    # default
```

On by default since chart 0.6.0: guacd accepts ingress from wwt only, and
its egress is limited to DNS, the operator-managed desktop pods and
remote machines outside link-local addresses and
`apiServer.remoteBlockedCIDRs`. It needs a CNI that **enforces
NetworkPolicy egress**; on one that does not, the policy is inert, and
`enabled: false` says so explicitly.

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
  waasImages:
    enabled: true                  # official XorHub images (ghcr.io/xorhub/waas-workspace-images)
    catalogURL: ""                 # empty = the unified registry on xorhub.github.io; a mirror or pinned per-minor file otherwise
  kasm:
    enabled: false                 # upstream kasmweb images (KasmVNC — experimental)
    channel: "1.19.0-rolling-weekly"  # Kasm registry channel the images are referenced at
    catalogURL: ""                 # a published catalog.yaml to sync instead of the Kasm registry
    registryURL: ""                # a mirror of the Kasm registry API (ignored when catalogURL is set)
  linuxserver:
    enabled: false                 # linuxserver.io Selkies desktops (EXPERIMENTAL)
    channel: ""                    # image tag the images are referenced at; empty = latest
    registryURL: ""                # a mirror of the linuxserver.io images API
    tagPolicy: any                 # any | tag | digest
```

The default `catalogs.waasImages` fetch host is `xorhub.github.io`: allow
it in an egress allowlist or proxy. Details, older clusters and
air-gapped sites:
[The WaaS images registry](../images/index.md#waas-images-registry).

`catalogs.kasm` syncs `docker.io/kasmweb` straight from the Kasm
workspace registry (`spec.catalog.from.registryAPI`), every image
referenced at `channel`. The default is pinned to a release line on
purpose: a rolling tag moves within its release line, never across Kasm
versions; never use `develop`.
An empty `channel` follows the registry's own default channel, which
jumps to the next Kasm release when upstream publishes it. Setting
`catalogURL` switches back to a published `catalog.yaml` (`channel` is
then unused). `registryURL` points that source at a mirror or a
self-hosted copy of the registry API; `catalogURL` wins when both are
set. What this source gives and omits:
[Kasm catalog from the registry API](../images/index.md#kasm-registry-api).

:::warning catalogs.linuxserver is experimental
`catalogs.linuxserver` is **off by default** and **experimental**:
enable it with `--set catalogs.linuxserver.enabled=true`. It syncs the
Selkies desktops of `lscr.io/linuxserver` from the linuxserver.io images
API (egress to `api.linuxserver.io` needed) for the experimental
[`selkies`](../concepts/selkies.md) protocol.
:::

- `channel` is the image tag every image is referenced at (`ubuntu-xfce`
  for `webtop`); empty means `latest`.
- `registryURL` replaces the public API with a mirror; it must keep the
  `include_config=true` query. There is no `catalogURL`: no catalog file
  is published for this source.
- `tagPolicy` defaults to `any`, because the images sit on moving tags
  and `tag` refuses `latest`. To tighten it, pin `channel` and set `tag`.
- A policy that restricts `images` must name `linuxserver` to see these
  images; `images: []` sees everything.
- The chart's default policy limits (1 CPU / 1Gi per workspace) are
  below what a Selkies desktop needs: raise them for the users who get
  these templates.

What the source detects, carries and trusts:
[linuxserver.io catalog from the images API](../images/index.md#linuxserver-registry-api).

Doctrine: these bootstrap CRs exist so a fresh install works without a
GitOps repo. Once `gitops/`-managed policies and images take over,
disable the matching flag — never run both for the same object name.

## Observability

All off by default:

```yaml
metrics:
  enabled: true                    # /metrics on every component (cluster-internal)
  serviceMonitor: { enabled: true }  # api-server + wwt (prometheus-operator)
  podMonitor: { enabled: true }      # operator
grafana:
  dashboards: { enabled: true }      # bundled dashboards (configmap or operator mode)
```

Scrape options, the metrics catalogue and the dashboard modes:
[Observability](../admin/observability.md).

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
