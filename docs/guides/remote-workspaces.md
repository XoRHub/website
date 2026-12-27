---
sidebar_position: 3
title: Remote workspaces
description: Connect to machines outside the cluster through the same browser session flow.
---

# Remote workspaces

Distinct from provisioned workspaces: an authorized user registers
machines **external to the cluster** (hostname, port, protocol,
credentials) and connects to them through the same browser → proxy →
guacd chain. Nothing is provisioned — the machine's lifecycle is
managed elsewhere.

A remote workspace is **not** a `Workspace` resource: it is a row in
the platform database, with no pause, schedule, TTL or home volume.
Deleting it removes the row and its credentials Secret and closes its
open sessions, nothing else.

- Protocols: `ssh`, `vnc`, `rdp` — every guacd protocol. This is the
  only place `ssh` exists in WaaS: an in-cluster
  [`WorkspaceTemplate`](../concepts/templates-and-protocols#protocols)
  cannot declare it. KasmVNC and Selkies are refused — they have no meaning for an
  external machine.
- **Opt-in via policy, fail-closed**: `spec.remoteWorkspaces: true` on
  a [`WorkspacePolicy`](../reference/crds/workspacepolicy), resolved
  like the rest of [governance](../concepts/governance.md#policy-resolution).
  Without it the feature is invisible in the portal and refused by the
  API. Platform admins always have it. The portal learns it from
  `GET /api/v1/me/quota` (`features.remoteWorkspaces`).
- **Credentials are write-only**: `username`, `password`, `privateKey`,
  `passphrase`, sent at registration or edit, stored in a per-entry
  Kubernetes Secret (`waas-remote-<id>`, next to the Workspace CRs),
  resolved server-side at connect time, never returned by the API (it
  only lists which keys are stored, `credentialKeys`). For that the
  api-server's Role holds `get`, `create`, `update` and `delete` on
  Secrets, without `list` or `watch`.
- **Private entries**: each entry belongs strictly to its creator —
  even admins cannot see another user's remotes or credentials. The
  admin Fleet dashboard's *Remote workspaces* tab lists metadata only.
- [Clipboard policies](../concepts/clipboard.md) apply to remote
  sessions exactly as to provisioned ones, `ssh` included.
- [File transfer](#files) is available on `ssh` endpoints that enable it.

## Connection parameters

The registration form uses the same guacd parameter registry as
templates (`GET /api/v1/meta/protocols`): the common parameters by
default, the rest behind an **advanced parameters** checkbox.
Platform-owned parameters (hostname, port, credentials, gateways…) are
refused, at registration and again at connect.

## File transfer over SFTP {#files}

An `ssh` endpoint can serve the machine's files in the session menu's
**Files** section, over SFTP. `vnc` and `rdp` endpoints have no file
transfer yet.

Two things are needed:

1. Tick **Files (SFTP)** on the endpoint in the registration form (`files:
   true` in the API). It is off by default.
2. The connecting user's policy grants
   [`fileTransfer`](../concepts/governance.md#file-transfer-audio-and-watermark),
   upload, download or both.

The gateway reads both when the session starts: reconnect after changing
either one. Transfers use the terminal's host, port and credentials, over
a **second SSH connection**. A machine that asks for a one-time password
or limits an account's connections may refuse it; if sessions stop
working once Files is on, turn it off again.

:::warning Set a host key
The server's identity is only verified against the `host-key` connection
parameter. It is optional; without it the server is **not verified**, for
the terminal and the files alike.
:::

- **Browsing** starts at `/`, as the SSH account sees it. Permissions are
  those of the account.
- **Uploads** go into the folder shown and **overwrite** a file of the same
  name. The portal asks first when that name is in the folder listing.
- **Upload size**: the policy's `fileTransfer.maxUploadBytes` caps **each
  file**, and the gateway enforces it.
- **A cut upload leaves a truncated file** on the machine, whether the size
  limit or anything else stopped it. Delete or re-upload it.
- **Downloads are held in the browser's memory** before being saved, so
  very large files may fail. A download that the machine side ends early
  is saved truncated, without a warning: check the size of important files.
- Uploads are slower on a high-latency link: each chunk waits for an
  acknowledgement.
- A download started from the remote shell with `guacctl` is not handled by
  the portal.

:::warning Not a data boundary
`fileTransfer` governs this file transfer, not the session. A user with a
shell can still move data through the terminal, or from the machine itself
(`scp`, `curl`).
:::

## Targets the api-server refuses

A "remote machine" pointed at the cluster itself would turn the feature
into a pivot into your own network, so the api-server rejects:
loopback, link-local (the cloud IMDS at `169.254.169.254` included), the
kube-apiserver ClusterIP, single-label names, `*.svc` and
`*.<cluster domain>` names, plus any CIDR listed in
`apiServer.remoteBlockedCIDRs`. Add your cluster's **pod and service
CIDRs** there — they cannot be discovered from inside a pod. The cluster
DNS domain is auto-discovered from the api-server pod's
`/etc/resolv.conf` (`cluster.local` fallback); override it with
`apiServer.clusterDomain` only if that discovery is wrong for your
cluster.

The check runs at create, update **and** connect, so entries registered
before the guard existed are covered too. Two deliberate
non-restrictions:

- **RFC1918 addresses stay allowed** — a legitimate remote machine
  commonly sits on a private LAN reached over VPN or peering. That is
  also why `remoteBlockedCIDRs` does not default to those ranges.
- **A hostname that fails to resolve stays allowed** — registering a
  machine that is off, or behind DNS the api-server cannot see, must
  keep working.

:::warning Guardrail, not a security boundary
guacd re-resolves the name when it dials, so DNS rebinding bypasses the
check. The structural answer is the chart's
[guacd NetworkPolicy](../installation/configuration.md#guacd-network-policy),
on by default: guacd's egress is limited to DNS, the operator-managed
desktop pods, and remote addresses outside link-local
(`169.254.0.0/16`, `fe80::/10`) and `apiServer.remoteBlockedCIDRs`. A
rebound name therefore reaches only what those rules let through:
RFC1918 stays reachable, and your pod and service CIDRs are only cut
off if you list them in `remoteBlockedCIDRs`. The policy covers guacd
alone, and only on a CNI that enforces NetworkPolicy egress.
:::

## Wake-on-LAN

A remote machine with a registered MAC address can be woken from the
portal — manually ("Wake" button) or automatically when opening a
machine that turns out to be off (one WoL attempt, ~20 s boot grace,
then reconnect).

The MAC address is validated and normalised to `aa:bb:cc:dd:ee:ff`
when you save it (colon, hyphen and dot notations are accepted).

A cluster pod cannot broadcast on the target's physical L2 network, so
the magic packet is **delegated to an external relay** on the target's
LAN (a WoL-capable router, a managed device or a small agent), which
the api-server calls over HTTP:

```yaml
apiServer:
  wol:
    relayURL: http://wol-relay.lan:8080/wake   # empty = feature off
    existingSecret: wol-relay                  # optional bearer token
    existingSecretKey: wol-relay-token         # the default key
```

The relay is **one for the whole platform**, not per machine: the
magic packet only reaches machines on the relay's L2 segment, so with
several sites the relay itself must route by subnet.

### Relay contract

To build a relay, accept:

```http
POST <relayURL>
Content-Type: application/json
Authorization: Bearer <token>        # only when a token is configured

{"mac": "aa:bb:cc:dd:ee:ff"}
```

and emit the magic packet for that MAC. Answer any 2xx on success. The
api-server waits up to 10 s; a timeout or any other status makes the
wake call answer **503**. With no `relayURL`, waking answers **503**
and the Wake button has no effect. A magic packet to a machine that is
already on does nothing, so a repeated wake is harmless.

## REST API

```
GET    /api/v1/remote-workspaces              # your own entries
POST   /api/v1/remote-workspaces              # register
GET    /api/v1/remote-workspaces/{id}
PUT    /api/v1/remote-workspaces/{id}         # edit
DELETE /api/v1/remote-workspaces/{id}         # also deletes the credentials Secret
POST   /api/v1/remote-workspaces/{id}/connect # open a session
POST   /api/v1/remote-workspaces/{id}/wake    # Wake-on-LAN
GET    /api/v1/admin/remote-workspaces        # admins: fleet metadata, never credentials
```

The body of `POST` and `PUT` carries `name`, `hostname`, the protocols
(`protocols: [{name, port, default, params, files}]`; `files` is accepted
on `ssh` only, else 400), an optional
`macAddress` and `credentials`. On `PUT`, a credential field left out
keeps the stored value, an empty string removes it. `kasmvnc` and `selkies` are
refused with 400 at registration and at connect.

The audit trail records `remote_workspace.created`, `.updated`,
`.deleted` and `.woke`, and `session.started` for each connection
(target included, never credentials).

## Network prerequisite

guacd must be able to **egress** to the target machines. The chart's
[guacd NetworkPolicy](../installation/configuration.md#guacd-network-policy)
already allows any remote address outside link-local and
`apiServer.remoteBlockedCIDRs`, on every port, so a target in one of
those ranges is unreachable by design. If you restrict egress with
policies of your own, they must let guacd reach the targets too.
