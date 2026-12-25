---
sidebar_position: 1
title: Workspace images
description: What runs inside a Linux workspace — design, the contract with the Workspace CR, and the image catalog.
---

# Workspace images

Linux workspaces run Kasm-style, 100% OSS desktop images
purpose-built for the platform, built in two repos:

- [waas-core-images](https://github.com/XoRHub/waas-core-images) — the `core-*` base images (Xvnc,
  audio, entrypoint, hardening), the runtime contract
  ([`CONTRACT.md`](https://github.com/XoRHub/waas-core-images/blob/main/CONTRACT.md)) and the CI
  toolkit every image is built with. Never in the catalog.
- [waas-workspace-images](https://github.com/XoRHub/waas-workspace-images) — the desktops and apps the
  picker shows, each built `FROM` a core pinned by digest.

## Design in one paragraph

TigerVNC's **Xvnc is the display server** (no Xvfb double stack): it
serves RFB natively — exactly what guacd's VNC client speaks — and
supports dynamic resize. **VNC is the only protocol**: the platform
reaches a Linux workspace over VNC and nothing else (`rdp` is reserved
for Windows VMs — **Not Implemented Yet** — and `ssh` belongs to
[remote workspaces](../guides/remote-workspaces.md)), so no image ships
`xrdp` or `sshd`, no build arg can add them, and ports 3389/2222 are
not exposed. Services run under **tini + supervisord**,
entirely unprivileged; the entrypoint renders all mutable config into
tmpfs so the **root filesystem can be read-only**. The web client is
guacd/wwt from the platform — no noVNC in the images. Every image boots
in CI with `--read-only --cap-drop ALL --security-opt
no-new-privileges` and must answer a real RFB banner — the hardening
checklist is enforced, not aspirational.

## How the images are built

Every image declares one parent (`from:` in its manifest): either a
`core-*` image pinned by tag + digest in `images.yaml`, or another
image of the same repo, which CI resolves to the exact ref built
earlier in the same pipeline. An image
contains its own layer plus every ancestor's — so **capability is
inherited, never added later**: every image gets the Xvnc stack, the
PulseAudio daemon and the hardening from the core at the root of its
chain, and `devtools` gets Firefox, git and mise for free because it
descends from the published Ubuntu desktop.

```mermaid
flowchart TB
    subgraph base ["waas-core-images — core-* parents, pinned by digest"]
        CORE["core-ubuntu-noble<br/>core-debian-13 · core-fedora-43<br/><b>VNC only</b>"]
    end

    subgraph desktop ["waas-workspace-images desktop/ — XFCE + baseline (browser, git, ssh client, mise)"]
        OSD["ubuntu-desktop-noble<br/>debian-desktop-13<br/>fedora-desktop-43"]
    end

    subgraph apps ["waas-workspace-images apps/"]
        KIOSK["single-app kiosks (WAAS_APP)<br/>no desktop in the image"]
        DT["devtools<br/>full XFCE desktop + VS Code"]
    end

    CORE --> OSD
    CORE --> KIOSK
    OSD --> DT
```

One OS-parameterized Dockerfile builds the Ubuntu and Debian cores
(Fedora, dnf-based, has its own). Each OS desktop descends from the
core of its own OS (`fedora-desktop-43` from `core-fedora-43`), the
kiosks from `core-ubuntu-noble`, and `devtools` from the published
`ubuntu-desktop-noble`. A `-dev` variant is a separate **tag** from the
same build, not a runtime flag.

### Build order

The cores are released on their own in waas-core-images (`X.Y.Z`,
plus a full no-cache rebuild and patch release every Monday). The
workspace repo never builds a core: Renovate proposes each new core
release as a PR bumping the pinned digests, which rebuilds every
dependent image — so a security fix in a core reaches the desktops
through one reviewed (patch: auto-merged) PR.

Within the workspace repo, CI derives each image's **depth** from its
parentage — 0 when the parent is a pinned core, parent + 1 otherwise —
and builds one depth at a time:

```mermaid
flowchart LR
    C["<b>pinned cores</b><br/>core-ubuntu-noble<br/>core-debian-13<br/>core-fedora-43"]
    L0["<b>layer-0</b> — 8 images<br/>ubuntu-desktop-noble<br/>debian-desktop-13 · fedora-desktop-43<br/>firefox · chrome · libreoffice<br/>hermes-agent · -dev"]
    L1["<b>layer-1</b> — 2 images<br/>devtools · devtools-dev"]
    C -->|"FROM tag@digest"| L0 -->|"merge + push"| L1
```

Within a wave everything runs in parallel — one job per image **per
architecture**, each doing build → smoke → scan, then a merge job that
publishes the multi-arch index. The next wave cannot start before that
merge: a child's `BASE_IMAGE` is the exact ref its parent just pushed,
which is what makes a change to a base propagate through the whole tree
in a single pipeline run.

Depth is a *consequence* of `from:`, not something you set. Only
`devtools` reaches depth 1 today, and the generator hard-fails above
the `max-depth` the workflow declares — a deeper tree is a deliberate
`layer-N`/`merge-N` addition to `build.yml`, never a silent one.

A kiosk's `WAAS_APP` session mode runs its one application undecorated
and maximized, with no panel, terminal or window-manager keybindings
behind it.

The OS desktops ship a **working baseline**, not a bare XFCE:
Firefox, git, an **SSH client** (the client half only — for outbound
`git push`; no image ships an sshd), curl, vim and less — enough to
clone, edit and push without installing anything first. `devtools`
inherits that and adds VS Code plus the system build toolchain on top;
the kiosks deliberately do not, having no shell to use it from.

## The contract with the Workspace CR

Any image honoring this contract works as a WaaS Linux workspace —
that's the whole interface, whether the image comes from
waas-workspace-images or [your own build](build-your-own.md). The
normative, semver'd version is the core's
[`CONTRACT.md`](https://github.com/XoRHub/waas-core-images/blob/main/CONTRACT.md):

| Aspect                          | Value                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| VNC port                        | `5901` (RFB 3.8, VncAuth) — guacd protocol `vnc`, the only protocol for `os: linux`                                                                                                                                                                                                                                                                                        |
| Audio                           | PulseAudio native protocol on `4713`, streamed by guacd when the session enables audio. Not used by KasmVNC: its audio goes through the `kasmvnc-sidecar`'s own PulseAudio, never port 4713                                                                                                                                                                                                                                                                                     |
| Readiness                       | TCP open on `5901` ⇔ Xvnc accepts connections (matches the operator's probes)                                                                                                                                                                                                                                                                                              |
| User                            | `waas_user`, UID/GID `1000:1000`, home **`/home/waas_user`** = the operator's PVC mount; fresh volumes are seeded from `/etc/skel`                                                                                                                                                                                                                                         |
| Writable paths                  | `/home/waas_user` (PVC), `/tmp`, `/run` (emptyDirs) — everything else read-only-safe                                                                                                                                                                                                                                                                                       |
| Required env                    | **`WAAS_DESKTOP_PASSWORD`** — the VNC session password. The image **refuses to start without it**. The legacy name `VNC_PW` is refused with an explicit error.                                                                                                                                                                                                             |
| Optional env                    | `WAAS_VNC_RESOLUTION`, `WAAS_VNC_COL_DEPTH`, `WAAS_AUDIO_ENABLED`, `WAAS_STARTUP` (full session command), `WAAS_APP` (single-app kiosk command — mutually exclusive with `WAAS_STARTUP`)                                                                                                                                                                                   |
| Init hook                       | optional ConfigMap mounted at `/etc/waas/init.d/` — `*.sh` sourced at boot, as UID 1000                                                                                                                                                                                                                                                                                    |
| Recommended pod securityContext | `runAsNonRoot`, `runAsUser/fsGroup: 1000`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `allowPrivilegeEscalation: false`, `seccompProfile: RuntimeDefault` → PodSecurity **restricted** compliant                                                                                                                                                          |

Every runtime variable is `WAAS_`-prefixed — that is the whole naming
contract. Under the platform you rarely set the password yourself:
when a template has no explicit credential source, the operator
generates a per-workspace password and injects `WAAS_DESKTOP_PASSWORD`
via `secretKeyRef` on its own (see
[Credentials](../concepts/templates-and-protocols.md#credentials)).

Security defaults worth knowing:

- **VNC authentication is always on** (`VncAuth`); an empty password
  refuses to start. There is no credential-less mode to opt into: the
  only session listener is Xvnc, and it always asks.
- No secrets are ever baked into layers; the password arrives via env
  at runtime, is hashed into tmpfs and scrubbed from the environment.
- `-dev` tagged variants (e.g. `devtools-dev`) are a documented reduced
  profile — sudo baked in, requires a relaxed pod securityContext —
  meant to be gated behind `allowedGroups` in the catalog. Reach for
  one only when you genuinely need system packages: for language
  runtimes and CLI tools, the hardened image is enough (see below).

:::note Upgrading from the `docker.io/xorhub` images (waas ≤ 0.3)
The images moved to GHCR (`ghcr.io/xorhub/waas-workspace-images`)
with waas 0.4. Running workspaces keep their old image; the bootstrap
catalog now approves the GHCR registry only, so move templates to the
matching `X.Y.n` ref (or keep an explicit `WorkspaceImage` for the old
one).

The GHCR images have no xrdp or sshd: `WAAS_RDP_ENABLED`,
`WAAS_RDP_AUTH_ENABLED`, `WAAS_SSH_ENABLED`,
`WAAS_SSH_AUTHORIZED_KEYS(_FILE)` and `WAAS_TLS_CERT`/`_KEY` do
nothing, and a template still declaring `rdp` or `ssh` on one of these
images is rejected by the platform itself, not by the image —
see [Troubleshooting](../troubleshooting.md#template-denied-rdp-on-a-linux-template-or-ssh-anywhere-in-cluster).
:::

## Installing tools that survive a restart

Only `/home/waas_user` is a volume, so anything `apt install` writes
lands in the container layer and dies with the pod. The desktop images
therefore ship **mise**: it installs language runtimes and CLI tools
under `~/.local/share/mise` — on the home PVC — so they survive
restarts, pauses and image changes exactly like the rest of the home.

```bash
mise use -g node@22      # persists; still there after a pod restart
mise use -g python@3.13
```

It needs no privileges and writes nothing outside `$HOME` and `/tmp`,
so it works on the **hardened** images under a read-only root
filesystem. A workspace that only needs a runtime or a CLI tool
therefore does **not** need a `-dev` tag.

What it does not cover: **system libraries**. Anything requiring a
shared object, a codec or an apt package's maintainer scripts still
means `sudo apt install` on a `-dev` image — and that is still lost on
restart. Two consequences worth knowing: what a user installs this way
lives on the PVC, so it sits outside the image's trivy gate and SBOM by
construction; and mise's shims come first on `PATH`, so a
user-installed `python3` shadows the image's own.

## Which images exist?

The list of published images is deliberately **not** duplicated here —
it changes with every release. The authoritative, machine-readable list
is the unified registry the platform itself syncs from,
[`catalog.json`](https://xorhub.github.io/waas-workspace-images/catalog.json)
(see [The WaaS images registry](#waas-images-registry); the same site
root is a browsable page of the images, and its JSON Schema is at
[`/schema/v1.schema.json`](https://xorhub.github.io/waas-workspace-images/schema/v1.schema.json)).
The optional upstream Kasm images come from the Kasm registry by
default, see [Kasm catalog from the registry API](#kasm-registry-api),
and the experimental linuxserver.io Selkies desktops from
[their own API](#linuxserver-registry-api).
Roughly: OS desktops
(Ubuntu/Debian/Fedora XFCE) and per-app images (Firefox, Chrome,
LibreOffice, VS Code devtools, Hermes Agent) on amd64 + arm64.

Images are published as `ghcr.io/xorhub/waas-workspace-images/<image>`.
Release tags are `X.Y.n` — **`X.Y` is the waas minor** the image
targets, `n` the image's own patch — and **immutable**; the catalog
references them by tag. Moving tags exist too (`X.Y`, `latest`,
`edge` for the latest green `main`). Releases are cosign-signed
(keyless) with a CycloneDX SBOM attested to the digest.

## The catalog in the portal

A registry-wide `WorkspaceImage` with a `spec.catalog` source gets the
published catalog synced into the portal, so pickers show cards with
names, icons and descriptions instead of raw references. This metadata
is cosmetic: approval and policy checks never read it, and a sync can
never block or delay a workspace. The triggers (creation, source
change, periodic pass, **Sync now**) are described in
[What the chart bootstraps](../admin/bootstrap-governance.md#the-bootstrap-catalogs--what-approved-means-here),
and what happens when a sync fails in
[Catalog care](../admin/daily-operations.md#catalog-care).

**Visibility** is inherited: a user sees the discovered entries of the
`WorkspaceImage` entries their policy allows (images and
`allowedGroups`), through the same check as workspace creation. There
is no second filter to configure.

The source is `spec.catalog.from`, exactly **one** of `url`,
`configMapKeyRef`, `secretKeyRef` or `registryAPI` (`type: kasm` or
`type: linuxserver`). `auth` only works with `from.url`.

### The WaaS images registry {#waas-images-registry}

By default the chart's `catalogs.waasImages` bootstrap syncs **one
unified registry**, published by waas-workspace-images on GitHub Pages:
`https://xorhub.github.io/waas-workspace-images/catalog.json`. It is
not derived from the chart's version any more: instead of one
`catalogs/X.Y/catalog.yaml` per WaaS minor (the "per-minor" files, one
per `X.Y` release line), which returned a 404 until the first image
release of a new minor, the registry exists before that release.

- **Content.** For every image, the latest patch of every published
  minor, each version with the WaaS range it was built for (`>=M.m`,
  lower bound only). An image that left the latest minor stays listed,
  flagged deprecated. The flags (deprecated, incompatible) are display
  hints, never enforced: the admin template form's image picker shows
  them in its **Version** select, and picking a flagged version only
  shows a non-blocking warning.
- **Cluster older than the newest image minor.** Each image's default
  row is its newest version, flagged incompatible, with its
  recommendations, profile and description coming from that minor. Pick
  the version built for your cluster's own minor in the **Version**
  select, or pin
  `https://raw.githubusercontent.com/XoRHub/waas-workspace-images/main/catalogs/X.Y/catalog.yaml`
  through `catalogs.waasImages.catalogURL` to keep the one-minor
  behaviour (that file is fetched from `raw.githubusercontent.com`, so
  allow that host instead of, or besides, `xorhub.github.io`, see
  Egress). A cluster at or above the newest minor sees nothing flagged
  incompatible.
- **Override.** `catalogs.waasImages.catalogURL` replaces the default URL
  (a mirror, or a pinned per-minor file). The per-minor
  [`catalogs/X.Y/catalog.yaml`](https://github.com/XoRHub/waas-workspace-images/tree/main/catalogs)
  files stay published, and the unified registry merges them, so
  already-deployed charts keep reading theirs.
- **Egress.** The default fetch host is now `xorhub.github.io` instead
  of `raw.githubusercontent.com`. A site with an egress allowlist or
  proxy must allow it, otherwise the sync fails after the upgrade: the
  previous catalog rows stay served and only `status.catalog.lastSyncError`
  shows it.
- **Air-gapped.** Download `catalog.json` into a ConfigMap in the
  platform workspaces namespace and read it with
  `spec.catalog.from.configMapKeyRef`. The key defaults to
  `catalog.yaml`, so set `key: catalog.json` explicitly:

  ```sh
  curl -fsSLO https://xorhub.github.io/waas-workspace-images/catalog.json
  kubectl -n <platform-namespace> create configmap image-catalog \
    --from-file=catalog.json
  ```

  ```yaml
  spec:
    catalog:
      from:
        configMapKeyRef:
          name: image-catalog
          key: catalog.json
  ```

  The chart bootstrap only renders a URL source, so such a site sets
  `catalogs.waasImages.enabled: false` and defines its own
  `WorkspaceImage` (registry `ghcr.io/xorhub/waas-workspace-images`,
  `tagPolicy: tag`, `protocols: [vnc]`). `catalogs.kasm` is not covered:
  it uses the Kasm registry listing, mirrored with
  `spec.catalog.from.registryAPI.url` (see
  [Kasm catalog from the registry API](#kasm-registry-api)).

### Kasm catalog from the registry API {#kasm-registry-api}

`from.registryAPI: {type: kasm, url?, channel?}` makes the api-server
sync the Kasm workspace registry itself, converting its listing into
catalog entries, so no catalog file has to be published. `url` defaults
to `https://registry.kasmweb.com/1.1/list.json`; set it for a mirror or
a self-hosted registry. The chart's `catalogs.kasm` bootstrap uses it,
with `catalogs.kasm.channel`
([configuration](../installation/configuration.md#bootstrap-policies-and-catalogs)).

- **Channel.** Each workspace that publishes the channel is referenced at
  `docker.io/kasmweb/<name>:<channel>`, plus the channel's own `X.Y.Z`
  release (`1.19.0` for `1.19.0-rolling-weekly`) as a second version row
  when the registry publishes it. An empty `channel` follows the
  registry's `default_channel`; an unknown channel, or a listing with no
  usable entry, is a sync error (the last catalog is kept and
  `status.catalog.lastSyncError` is set).
- **Moving tag.** The channel is a rolling tag: the image behind the
  reference changes without the reference changing, within its release
  line, never across Kasm versions. `tagPolicy: tag` accepts it. Pick
  the `X.Y.Z` version row for a reproducible template.
- **Icons, no hints.** Each entry shows the registry's own icon, served
  under `icons/` next to the listing. A `registryAPI.url` mirror should
  serve them over `https`, reachable from users' browsers without
  authentication, otherwise the OS icon shows (the sync still succeeds);
  its URL path is visible to portal users, so keep no secret in it. See
  [Icons](#icons). The registry has no
  `profile`/`recommended`/`kasmvnc` data, so these entries carry none. In
  the template editor that means no "Apply catalog recommendations"
  button and no KasmVNC option list: the Advanced tab of the KasmVNC
  config needs it, so use the YAML tab (the essentials are still offered,
  without the image's defaults).
- **Trust and scope.** The registry's signature is **not verified**: TLS
  is the only integrity guarantee. Workspaces whose registry is
  `kcr.kasmweb.com` are listed under `docker.io/kasmweb`, where the same
  images are published.

:::warning Upgrading
An install with `catalogs.kasm.enabled=true` and no `catalogURL` moves
from the pinned `1.19.0` with hints to the channel tag without hints.
Templates referencing `1.19.0` still match, as that release stays listed
as a second version. To keep the hints, set `catalogs.kasm.catalogURL`
to
`https://raw.githubusercontent.com/XoRHub/waas-workspace-images/main/catalogs/<X.Y>/catalog-kasmweb.yaml`
(a pinned per-minor file). Apply the
new CRDs before upgrading, see
[Upgrade](../installation/index.md#upgrade).
:::

### linuxserver.io catalog from the images API {#linuxserver-registry-api}

:::warning The linuxserver source is experimental
`from.registryAPI: {type: linuxserver, url?, channel?}` and the
[`selkies`](../concepts/selkies.md) protocol it feeds are
**experimental**: images are picked by a heuristic over a third-party
API, and both may change incompatibly. It is off by default.
:::

This source makes the api-server sync the Selkies desktops of
`lscr.io/linuxserver/*` (such as `webtop`) from the linuxserver.io images
API, converting its listing into catalog entries. The chart's
`catalogs.linuxserver` bootstrap uses it
([configuration](../installation/configuration.md#bootstrap-policies-and-catalogs)).

- **Source.** `url` defaults to
  `https://api.linuxserver.io/api/v1/images?include_config=true`. The
  `include_config=true` query is required: without it the listing has no
  ports, no image can pass the check below, and the sync fails with an
  explicit error (`use include_config=true`) instead of emptying the
  picker. A custom `url` (a mirror) is used as given, so it must keep
  that query.
- **Channel.** `channel` is the image **tag**: every entry is
  `lscr.io/linuxserver/<name>:<channel>` (`ubuntu-xfce` for `webtop`,
  for instance), `latest` when empty. An image that does not publish the
  tag is skipped.
- **Which images.** The API has no base-image field, so an image is
  taken for a Selkies desktop when it exposes **both** ports `3000` and
  `3001` (93 of 202 images when measured in December 2026). Web apps serving on `3000`
  alone are skipped, as are deprecated and non-stable images. Nothing
  guarantees a match is really Selkies-based: the `WorkspaceImage`'s
  `protocols` and the policy stay the boundary, the catalog only decides
  what the picker shows.
- **What entries carry.** The image name title-cased as display name,
  description, architectures, the `project_logo` as icon (kept only if
  it is an `https` URL of at most 2048 bytes), and the image's documented env vars as
  recommendation hints (name and description, **no default**: the
  listing's value is a docker-compose example; `PUID`, `PGID` and `TZ`
  are left out). No `versions[]` (the listing only names moving tags),
  no profile, and categories are not stored yet.
- **Tag policy.** The chart defaults `tagPolicy` to **`any`**: the images
  are on moving tags, and `tag` refuses `latest`, which is the default
  channel. To tighten it, pin `channel` (for example `ubuntu-xfce`) and
  set `tagPolicy: tag`; only the images publishing that tag are then
  offered. A hand-written `WorkspaceImage` without `tagPolicy` gets the
  CRD default, `tag`, which with the default channel `latest` makes every
  synced entry refused at workspace admission: a hand-written CR needs
  `tagPolicy: any`, or a pinned `channel` together with `tag`.
- **Approval is registry-wide.** The `WorkspaceImage` approves every
  image under `lscr.io/linuxserver` its `tagPolicy` allows, not only the
  ones the heuristic keeps. A policy whose `images` list restricts the
  catalog **must name that `WorkspaceImage`** (`linuxserver` for the
  chart bootstrap) to see them (an empty list sees everything).
- **Trust and egress.** The listing is third-party and fetched
  **unauthenticated**: TLS is the only integrity guarantee, acceptable
  for display-only data. The api-server needs egress to
  `api.linuxserver.io`, or to your mirror.
- **Sizing.** A Selkies desktop needs more than the chart's default
  policy limits (1 CPU / 1Gi per workspace): raise them for the users
  who get these templates.

### Icons {#icons}

A catalog entry's `icon`, like a template's
[`spec.logo`](../concepts/templates-and-protocols.md#logo), takes one of
three forms:

- **An absolute `https://` URL**, used as is. There is no host
  allow-list; plain `http://` is refused.
- **`file:<path>`**, a file served by the portal itself:
  `file:custom/longhorn.svg` loads `/custom/longhorn.svg`. Mount the
  file into the frontend's nginx container under
  `/usr/share/nginx/html/<path>`, or bake it into a custom frontend
  image (`FROM` the published one, then `COPY`). A path starting with
  `/`, containing `..`, a scheme or a backslash is refused.
- **A [dashboard-icons](https://github.com/homarr-labs/dashboard-icons)
  slug** (`firefox`), loaded live from its CDN. A slug must match
  `^[a-z0-9][a-z0-9-]*$`; anything else is never fetched.

An absent or invalid reference, or an icon that fails to load (unknown
slug, offline), shows the OS icon instead.

:::note Privacy
With a slug or an `https://` URL, every user's browser contacts a third
party when it renders the icon: `cdn.jsdelivr.net`, or the URL's host.
`file:` never leaves the portal's origin.
:::

### What the template editor fills in

When an admin picks an image from the catalog in the template editor:

- **Architecture.** An image published for exactly **one**
  architecture stamps `kubernetes.io/arch: <arch>` into the workload's
  `nodeSelector` (and opens the Workload section to show it). A
  multi-arch or unknown pick removes a stale `kubernetes.io/arch`
  instead. No other key is touched, and YAML that does not parse is
  left alone.
- **Name and description.** The entry's display name and description
  fill the template's fields **only while they are empty**, each field
  on its own: nothing the admin typed is overwritten.
- **Protocols.** A new template starts with **no protocol**. Picking an
  image in the editor's catalog picker, or choosing an exact-image
  `WorkspaceImage` (which fills its one image), fills the template's
  protocols from the image (its own list, else the catalog's
  `spec.protocols`, only the protocols the OS allows), but only for a
  new template whose protocol list is empty. A free-typed reference fills
  nothing, and a pick never writes the protocols of an existing
  template. Saving still needs at least one protocol. Switching the OS
  afterwards (a Linux image, then Windows) keeps the protocol, with the
  existing OS-mismatch warning.
- **Recommendations** are never applied on selection: see
  [How the template form consumes your `recommended` block](build-your-own.md#how-the-template-form-consumes-your-recommended-block).
  The **"Apply catalog recommendations"** button (shown only when the
  entry has a recommendation) also fills an empty protocol list.

The `profile` badge (`hardened` / `normal`) only appears in this admin
picker. The user's creation dialog lists templates, not catalog
entries, and borrows only the entry's icon: a template's workload may
have drifted from the catalog's recommendation, so the badge would
claim a hardening the template may not have.

The interesting part is building your own → next page.
