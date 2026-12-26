#!/usr/bin/env node
/**
 * Compile crd-schemas/support-matrix.json (produced by waas, vendored
 * by scripts/sync-crd-schemas.mjs) into the data of the Protocol
 * support page: docs/reference/_data/support-matrix.json, gitignored,
 * rendered by src/components/SupportMatrix.
 *
 * Runs before `npm start` / `npm run build` (npm run gen).
 *
 * The upstream file is merged without review by crd-sync.yml, so:
 *  - it only ever reaches the page as JSON data rendered by React,
 *    never as MDX source: no string of it can execute at build time;
 *  - a state or an enforcement this script does not know fails the
 *    build. A cell must never fall back to a plain "yes".
 * Fields added upstream later (notes, conditions, refused settings…)
 * are optional here, so an older ref of the file still compiles.
 */
import assert from 'node:assert/strict';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';

const SRC = join('crd-schemas', 'support-matrix.json');
const OUT_DIR = join('docs', 'reference', '_data');

// Enforcement values under which a policy decision is really applied.
const APPLIED = ['gateway', 'config', 'portal'];
const ENFORCEMENTS = [...APPLIED, 'param', 'none', 'not-applicable'];

const str = (v, what) => {
  assert.equal(typeof v, 'string', `${what} must be a string`);
  return v;
};
/** Optional string: absent reads as empty. */
const opt = (v, what) => (v === undefined ? '' : str(v, what));
const list = (v, what) => {
  assert.ok(Array.isArray(v), `${what} must be an array`);
  return v;
};
/** Any JSON value, shown as text; null (resolved by the platform) stays null. */
const text = (v) => (v === null || v === undefined ? null : typeof v === 'string' ? v : JSON.stringify(v));

/** What a cell shows. `supported` with enforcement `none` is a policy
 * decision that nothing applies: "ungoverned", never "yes". */
function kindOf(state, enforcement, where) {
  assert.ok(ENFORCEMENTS.includes(enforcement), `${where}: unknown enforcement "${enforcement}"`);
  switch (state) {
    case 'enforced-by-policy':
      assert.ok(APPLIED.includes(enforcement), `${where}: enforced-by-policy with enforcement "${enforcement}"`);
      return 'governed';
    case 'supported':
      if (enforcement === 'none') return 'ungoverned';
      assert.equal(enforcement, 'not-applicable', `${where}: supported with enforcement "${enforcement}"`);
      return 'yes';
    case 'unavailable':
      return 'no';
    default:
      assert.fail(`${where}: unknown state "${state}"`);
  }
}

/** [{category, settings: [{name, note}]}] in upstream order. */
function byCategory(settings, where) {
  const groups = new Map();
  for (const s of settings) {
    const category = str(s.category, `${where} setting category`);
    if (!groups.has(category)) groups.set(category, []);
    groups.get(category).push({name: str(s.name, `${where} setting name`), note: opt(s.note, `${where} setting note`)});
  }
  return [...groups].map(([category, settings]) => ({category, settings}));
}

export function compile(matrix, ref) {
  const capabilities = list(matrix.capabilities, 'capabilities');
  const protocols = list(matrix.protocols, 'protocols');
  assert.ok(capabilities.length > 0 && protocols.length > 0, 'empty matrix');

  // Reasons and notes are footnotes, numbered in reading order and
  // deduplicated.
  const notes = [];
  const noteOf = (s) => {
    let i = notes.indexOf(s);
    if (i === -1) i = notes.push(s) - 1;
    return i + 1;
  };

  const cells = protocols.map((p) => {
    const byName = new Map(list(p.capabilities, `${p.name}.capabilities`).map((c) => [c.name, c]));
    assert.equal(byName.size, capabilities.length, `${p.name}: one cell per capability expected`);
    return byName;
  });

  const rows = capabilities.map((cap) => ({
    name: str(cap.name, 'capability name'),
    label: str(cap.label, `${cap.name}.label`),
    description: str(cap.description, `${cap.name}.description`),
    policyField: str(cap.policyField, `${cap.name}.policyField`),
    cells: protocols.map((p, i) => {
      const where = `${p.name}/${cap.name}`;
      const c = cells[i].get(cap.name);
      assert.ok(c, `${where}: missing cell`);
      const kind = kindOf(c.state, c.enforcement, where);
      return {
        kind,
        enforcement: kind === 'governed' ? c.enforcement : null,
        // An unavailable capability whose policy field is silently ignored.
        ignored: kind === 'no' && c.enforcement === 'none',
        notes: [str(c.reason, `${where}.reason`), opt(c.note, `${where}.note`)].filter(Boolean).map(noteOf),
      };
    }),
  }));

  // Header: the guacd protocols share one group, the others stand alone.
  const groups = [];
  for (const p of protocols) {
    const label = str(p.class, `${p.name}.class`) === 'guacd' ? 'guacd' : null;
    const last = groups.at(-1);
    if (label && last?.label === label) last.span += 1;
    else groups.push({label, span: 1});
  }

  const rule = (r, where) => ({
    target: str(r.target, `${where} target`),
    setting: str(r.setting, `${where} setting`),
    reason: str(r.reason, `${where} reason`),
  });

  return {
    ref,
    groups,
    rows,
    notes,
    protocols: protocols.map((p) => {
      const name = str(p.name, 'protocol name');
      assert.equal(typeof p.experimental, 'boolean', `${name}.experimental must be a boolean`);
      return {
        name,
        experimental: p.experimental,
        // Not exercised in a live session upstream.
        unverified: p.unverified === true,
        // null: the upstream file does not say.
        remote: typeof p.remoteAllowed === 'boolean' ? p.remoteAllowed : null,
        inClusterOs: p.inClusterOs === undefined ? null : list(p.inClusterOs, `${name}.inClusterOs`).map((os) => str(os, `${name} os`)),
        platformRules: list(p.platformRules, `${name}.platformRules`).map((r) => ({
          ...rule(r, `${name} rule`),
          value: text(r.value),
          condition: opt(r.condition, `${name} rule condition`),
        })),
        refused: list(p.refused ?? [], `${name}.refused`).map((r) => ({
          ...rule(r, `${name} refused`),
          allowed: list(r.allowed ?? [], `${name} refused allowed`).map(text),
        })),
        userSettings: byCategory(list(p.userSettings, `${name}.userSettings`), name),
        userSettingsNote: opt(p.userSettingsNote, `${name}.userSettingsNote`),
      };
    }),
  };
}

function selfCheck() {
  const cell = (state, enforcement, reason = '') => ({name: 'c', state, handler: '', reason, enforcement});
  const one = (c) => ({
    capabilities: [{name: 'c', label: 'C', description: '', policyField: 'c'}],
    protocols: [{name: 'p', class: 'guacd', experimental: false, capabilities: [c], platformRules: [], userSettings: []}],
  });
  const kind = (c) => compile(one(c), 'x').rows[0].cells[0];
  assert.equal(kind(cell('enforced-by-policy', 'gateway')).kind, 'governed');
  assert.equal(kind(cell('supported', 'not-applicable')).kind, 'yes');
  assert.equal(kind(cell('supported', 'none')).kind, 'ungoverned');
  assert.deepEqual(kind(cell('unavailable', 'none', 'why')), {kind: 'no', enforcement: null, ignored: true, notes: [1]});
  assert.deepEqual(kind({...cell('supported', 'none', 'a'), note: 'b'}).notes, [1, 2]);
  assert.throws(() => kind(cell('supported', 'gateway')));
  assert.throws(() => kind(cell('enforced-by-policy', 'none')));
  assert.throws(() => kind(cell('new-state', 'none')));
  assert.throws(() => kind(cell('supported', 'new-enforcement')));
  assert.throws(() => kind({...cell('supported', 'none'), note: 1}));
  assert.throws(() => compile({...one(cell('supported', 'none')), capabilities: []}, 'x'));
}

selfCheck();
const ref = readFileSync(join('crd-schemas', 'SUPPORT_MATRIX_REF'), 'utf8').trim();
const data = compile(JSON.parse(readFileSync(SRC, 'utf8')), ref);
mkdirSync(OUT_DIR, {recursive: true});
const out = join(OUT_DIR, 'support-matrix.json');
writeFileSync(out, JSON.stringify(data, null, 1));
console.log(`generated ${out}`);
