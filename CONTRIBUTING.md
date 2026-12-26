# Contributing

This repo is the documentation site for WaaS and its workspace images. Content
lives in `docs/` (Markdown/MDX, Docusaurus). This site is the single
source of user and admin documentation. The `waas` /
`waas-workspace-images` / `waas-core-images` repos are authoritative
only for the code, the ADRs, the generated chart README
(`helm/waas/README.md`) and the image repos' own README/CONTRACT/HARDENING:
every fact written here is checked against them, and a behavior change
there is documented here.

## Local setup

```sh
mise install    # installs the pinned Node from .mise.toml (CI uses the same file)
npm ci
npm start       # http://localhost:3000, live reload
```

`npm run build` must pass before any PR — it regenerates the CRD
reference, builds every doc version and fails on broken links.

## Editing content

- `docs/` = the **Next** version (tracks waas `main`). This is the only
  tree you normally edit.
- `versioned_docs/version-vX.Y.Z/` are **frozen snapshots** — only touch
  them for a factual error in a released version's docs.
- The CRD reference pages (`docs/reference/crds/*.mdx`) are
  **generated and gitignored** — edit the generator
  (`scripts/generate-crd-docs.mjs`) or the source schemas in waas, never
  the output. The section index (`docs/reference/crds/index.md`) is
  hand-written and editable.
- Screenshots: real images go to `static/img/`; every missing one is a
  gray placeholder listed in `IMAGES_TODO.md` — when you add the real
  image, replace the file, delete the `TODO(image)` comment next to the
  reference, and remove the line from `IMAGES_TODO.md`.

## Refreshing the CRD reference

The four CRD pages are generated from JSON Schemas vendored under
`crd-schemas/waas.xorhub.io/` (committed so the build is offline and
reproducible; the synced waas ref is recorded in
`crd-schemas/WAAS_REF`). When waas changes its CRDs:

```sh
node scripts/sync-crd-schemas.mjs --ref vX.Y.Z   # or: --local ../waas
npm run gen:crd                                  # regenerate, eyeball the pages
```

Review the schema diff and commit (`docs: sync CRD schemas to waas vX.Y.Z`).

The same sync refreshes `crd-schemas/support-matrix.json` (its ref is
recorded in `crd-schemas/SUPPORT_MATRIX_REF`), the input of the first
table of the [Protocol support](docs/reference/protocol-support.mdx)
page (`npm run gen:matrix`). A waas ref that predates the file leaves
the vendored copy untouched. The page's second table is written by
hand: update it, and its "checked on" date, with any feature that
changes what a protocol offers.

## Cutting a docs version (waas release)

When waas publishes a `vX.Y.Z` tag, freeze the current docs as that
version. **Nominal path**: nothing to do — the
[`version-cut` workflow](.github/workflows/version-cut.yml) runs daily,
picks up the latest waas `vX.Y.Z` tag not yet in `versions.json`,
syncs the schemas at the tag, runs `docusaurus docs:version vX.Y.Z`,
prunes the previous snapshot and opens a PR to review. Don't want to
wait for the cron: Actions → version-cut → Run workflow (tag optional,
empty = latest).

The equivalent by hand:

```sh
node scripts/sync-crd-schemas.mjs --ref vX.Y.Z
npm run gen
npm run docusaurus docs:version vX.Y.Z
# prune the previous release: remove its versioned_docs/version-<old>/
# and versioned_sidebars/ entry, leave only vX.Y.Z in versions.json
npm run build
# commit docs/-generated versioned_docs/, versioned_sidebars/, versions.json,
# crd-schemas/ — "docs: cut version vX.Y.Z"
```

The workflow also listens to `repository_dispatch` (type
`waas-release`) so the waas release pipeline can trigger the cut
automatically later; until that wiring exists, the manual dispatch
above **is** the documented procedure.

Site policy: only **the latest release + Next** are served. The cut
prunes every older snapshot (their `/vX.Y.Z/` URLs stop existing);
git history keeps them if one ever needs resurrecting.

## Commits

Conventional Commits, atomic — same convention as the source repos:
`docs: …` for content, `feat: …` for site features/generators,
`chore: …`, `ci: …`, `fix: …`.

## Dependency updates

Renovate manages the npm dependencies and GitHub Actions pins
(`renovate.json`). Docusaurus majors are grouped and never automerged.
