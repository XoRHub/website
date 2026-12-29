#!/usr/bin/env node
/**
 * Refresh the vendored CRD JSON Schemas from the XoRHub/waas repo.
 *
 * The vendored copies under crd-schemas/waas.xorhub.io/ are the single
 * input of the CRD reference pages (scripts/generate-crd-docs.mjs, run
 * automatically before every build). They are committed on purpose:
 * the site must build offline and reproducibly, so it never fetches
 * schemas at build time. This script is the explicit refresh step —
 * run it when waas publishes a new tag, review the diff, commit.
 *
 * Usage:
 *   node scripts/sync-crd-schemas.mjs --ref v0.2.0        # fetch from GitHub
 *   node scripts/sync-crd-schemas.mjs --local ../waas     # copy from a checkout
 *
 * Both modes rewrite crd-schemas/WAAS_REF with the ref they synced
 * (the git ref for --ref, the checkout's HEAD for --local).
 *
 * Both also refresh crd-schemas/support-matrix.json, the input of the
 * Protocol support page (scripts/generate-support-matrix.mjs), and
 * record its ref in crd-schemas/SUPPORT_MATRIX_REF. A waas ref that
 * predates the file is tolerated: the vendored copy and its ref are
 * left as they are.
 */
import {execFileSync} from 'node:child_process';
import {copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {setTimeout as sleep} from 'node:timers/promises';

const GROUP = 'waas.xorhub.io';
const VERSION = 'v1alpha2';
const SCHEMAS = ['workspace', 'workspacetemplate', 'workspacepolicy', 'workspaceimage'].map(
  (k) => `${k}_${VERSION}.json`,
);
const OUT_DIR = join('crd-schemas', GROUP);
const MATRIX = 'support-matrix.json';

// Round-trip through JSON.parse so a truncated download fails here,
// not later at generation time.
const writeJson = (dest, text) => writeFileSync(dest, JSON.stringify(JSON.parse(text), null, 2) + '\n');

// raw.githubusercontent.com answers 5xx now and then: retry those and network
// errors (a cut body included). Any other status is the caller's to judge.
const ATTEMPTS = 4;
async function get(url) {
  for (let attempt = 1; ; attempt++) {
    let failure;
    try {
      const res = await fetch(url, {signal: AbortSignal.timeout(30_000)});
      const text = await res.text();
      if (res.status < 500 || attempt === ATTEMPTS) return {ok: res.ok, status: res.status, text};
      failure = res.status;
    } catch (err) {
      if (attempt === ATTEMPTS) throw err;
      failure = err.cause?.message ?? err.message;
    }
    console.warn(`GET ${url} -> ${failure}, retrying (${attempt}/${ATTEMPTS - 1})`);
    await sleep(2000 * 2 ** (attempt - 1));
  }
}

const args = process.argv.slice(2);
const flag = (name) => {
  const i = args.indexOf(name);
  return i === -1 ? undefined : args[i + 1];
};

const ref = flag('--ref');
const local = flag('--local');
if (!ref === !local) {
  console.error('Pass exactly one of --ref <git-ref> or --local <waas-checkout>');
  process.exit(1);
}

mkdirSync(OUT_DIR, {recursive: true});

let syncedRef;
let matrixText;
if (local) {
  const src = join(local, 'crd-schemas', GROUP);
  for (const f of SCHEMAS) copyFileSync(join(src, f), join(OUT_DIR, f));
  const matrix = join(local, 'crd-schemas', MATRIX);
  if (existsSync(matrix)) matrixText = readFileSync(matrix, 'utf8');
  syncedRef = execFileSync('git', ['-C', local, 'rev-parse', '--short', 'HEAD'])
    .toString()
    .trim();
} else {
  const base = `https://raw.githubusercontent.com/XoRHub/waas/${ref}/crd-schemas/${GROUP}`;
  for (const f of SCHEMAS) {
    const res = await get(`${base}/${f}`);
    if (!res.ok) {
      console.error(`GET ${base}/${f} -> ${res.status}`);
      process.exit(1);
    }
    writeJson(join(OUT_DIR, f), res.text);
  }
  const url = `https://raw.githubusercontent.com/XoRHub/waas/${ref}/crd-schemas/${MATRIX}`;
  const res = await get(url);
  // Only "not there" is tolerated: any other failure stops the sync.
  if (res.ok) matrixText = res.text;
  else if (res.status !== 404) {
    console.error(`GET ${url} -> ${res.status}`);
    process.exit(1);
  }
  syncedRef = ref;
}

writeFileSync(join('crd-schemas', 'WAAS_REF'), syncedRef + '\n');
if (matrixText === undefined) {
  console.warn(`waas@${syncedRef} has no crd-schemas/${MATRIX}: vendored copy kept as is`);
} else {
  writeJson(join('crd-schemas', MATRIX), matrixText);
  writeFileSync(join('crd-schemas', 'SUPPORT_MATRIX_REF'), syncedRef + '\n');
  console.log(`Synced ${MATRIX} from waas@${syncedRef}`);
}
const files = readdirSync(OUT_DIR).filter((f) => f.endsWith('.json'));
console.log(`Synced ${files.length} schemas from waas@${syncedRef} into ${OUT_DIR}/`);
console.log('Review the diff, then regenerate the pages: npm run gen');
