// The owner's manual add (XC-217): checks a row written by tools/owner_add.py and signed by the owner, in the same way
// as tools/verify-sig.mjs checks the contract. The envelope evidence/owner-add/<slug>/evidence.dsse.json is DSSE with
// payloadType application/vnd.x402conf.owner-add; its payload is the sha256 of the canonical evidence.json, and the
// evidence binds the row by row_sha256 (the canonical matrix/rows/<slug>.json without `release` and `program_notice`). Verified
// against guard/owner.pub.
//
//   node tools/verify-owner-add.mjs <slug>...       verify each slug's envelope, evidence and row; exit 0 all valid
//   node tools/verify-owner-add.mjs --hash FILE      print sha256 of FILE's canonical JSON (the Python side's check)
//   node tools/verify-owner-add.mjs --row-hash FILE  print the hash a row's evidence is bound to (the row without those two)
//   node tools/verify-owner-add.mjs --self-test      a throwaway key made in memory, never the owner's
// Prints one JSON line per slug. Exit 0 valid, 1 invalid, 3 unsigned (awaiting the owner's signature).
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const PT = 'application/vnd.x402conf.owner-add';
const OWNER_PUB = 'guard/owner.pub';
const canonical = (v) => {
  if (typeof v === 'number' && !Number.isInteger(v)) throw new Error('a float cannot be hashed the same in both languages');
  return Array.isArray(v) ? `[${v.map(canonical).join(',')}]`
    : (v && typeof v === 'object') ? `{${Object.keys(v).sort().map((k) => `${JSON.stringify(k)}:${canonical(v[k])}`).join(',')}}`
      : JSON.stringify(v);
};
const sha = (obj) => crypto.createHash('sha256').update(canonical(obj), 'utf8').digest('hex');
// XC-331, XC-336: the evidence binds the row without `release` and `program_notice`, what the weekly freshness run
// writes into the row afterwards (the same rule as row_sha256 in tools/owner_add.py). Any other change unbinds it.
const UNBOUND_ROW_KEYS = ['release', 'program_notice'];
const rowSha = (row) => sha((row && typeof row === 'object' && !Array.isArray(row))
  ? Object.fromEntries(Object.entries(row).filter(([k]) => !UNBOUND_ROW_KEYS.includes(k))) : row);
const pae = (t, b) => Buffer.concat([Buffer.from(`DSSEv1 ${Buffer.byteLength(t)} `), Buffer.from(t), Buffer.from(` ${b.length} `), b]);
const readJson = (p) => JSON.parse(fs.readFileSync(p, 'utf8'));

// One slug's verdict, given its three documents and a public key. Never throws.
export function check(row, evidence, envelope, publicKey) {
  if (!envelope) return { status: 'unsigned: awaiting the owner signature', code: 3 };
  if (envelope.payloadType !== PT) return { status: 'invalid: payloadType', code: 1 };
  let evHash, rowHash;
  try { evHash = sha(evidence); rowHash = rowSha(row); } catch { return { status: 'invalid: evidence or row cannot be hashed', code: 1 }; }
  const payload = Buffer.from(envelope.payload || '', 'base64');
  if (payload.toString('utf8') !== evHash) return { status: 'invalid: the signature is not over this evidence', code: 1 };
  if (evidence.row_sha256 !== rowHash) return { status: 'invalid: the row is not the one the evidence names', code: 1 };
  if (evidence.passed !== true || !Array.isArray(evidence.checks) || !evidence.checks.length
      || !evidence.checks.every((c) => c && c.pass === true)) return { status: 'invalid: the evidence does not record a passing run', code: 1 };
  if (!/^written agreement, \d{4}-\d{2}-\d{2}$/.test(row?.consent?.basis || '')) return { status: 'invalid: the row has no written-agreement basis', code: 1 };
  try {
    const ok = crypto.verify(null, pae(PT, payload), publicKey, Buffer.from(envelope.signatures?.[0]?.sig || '', 'base64'));
    return ok ? { status: `signed: owner signature matches ${OWNER_PUB}`, code: 0, keyid: envelope.signatures?.[0]?.keyid }
      : { status: `invalid: does not verify against ${OWNER_PUB}`, code: 1 };
  } catch { return { status: 'invalid: signature unusable', code: 1 }; }
}

function verifySlug(slug, root, publicKey) {
  if (!/^[a-z0-9][a-z0-9-]{0,62}$/.test(slug)) return { slug, status: 'invalid: slug', code: 1 };
  const dir = path.join(root, 'evidence/owner-add', slug);
  let row, evidence, envelope = null;
  try { row = readJson(path.join(root, 'matrix/rows', `${slug}.json`)); evidence = readJson(path.join(dir, 'evidence.json')); } catch { return { slug, status: 'invalid: row or evidence missing or not JSON', code: 1 }; }
  const envPath = path.join(dir, 'evidence.dsse.json');
  if (fs.existsSync(envPath)) { try { envelope = readJson(envPath); } catch { return { slug, status: 'invalid: envelope not JSON', code: 1 }; } }
  return { slug, ...check(row, evidence, envelope, publicKey) };
}

function sign(payloadText, privateKey) {
  const payload = Buffer.from(payloadText, 'utf8');
  return { payloadType: PT, payload: payload.toString('base64'), signatures: [{ keyid: 'self-test', sig: crypto.sign(null, pae(PT, payload), privateKey).toString('base64') }] };
}

function selfTest() {
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  const other = crypto.generateKeyPairSync('ed25519');
  const row = { slug: 'demo', consent: { basis: 'written agreement, 2026-12-14' }, note: 'Zürich' };
  const evidence = { slug: 'demo', passed: true, checks: [{ id: 'P1', pass: true }], row_sha256: rowSha(row) };
  const env = sign(sha(evidence), privateKey);
  const cases = [
    ['accepts its own signature', check(row, evidence, env, publicKey).code === 0],
    ['refuses another key', check(row, evidence, env, other.publicKey).code === 1],
    ['refuses a changed payload', check(row, evidence, { ...env, payload: Buffer.from('0'.repeat(64)).toString('base64') }, publicKey).code === 1],
    ['refuses a changed evidence file', check(row, { ...evidence, checks: [{ id: 'P1', pass: true }, { id: 'P2', pass: true }] }, env, publicKey).code === 1],
    ['refuses a changed row', check({ ...row, slug: 'other' }, evidence, env, publicKey).code === 1],
    ['accepts a row that only gained release facts', check({ ...row, release: { latest: 'v2.0.0', checked_at: '2026-12-21' } }, evidence, env, publicKey).code === 0],
    ['accepts a row that only gained a program notice', check({ ...row, program_notice: '2027-05-20' }, evidence, env, publicKey).code === 0],
    ['refuses release facts beside another change', check({ ...row, release: { latest: 'v2.0.0' }, note: 'x' }, evidence, env, publicKey).code === 1],
    ['refuses a failing run, even signed', (() => { const ev = { ...evidence, passed: false }; return check(row, ev, sign(sha(ev), privateKey), publicKey).code === 1; })()],
    ['unsigned waits', check(row, evidence, null, publicKey).code === 3],
  ];
  for (const [name, ok] of cases) console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}`);
  process.exit(cases.every(([, ok]) => ok) ? 0 : 1);
}

const args = process.argv.slice(2);
if (args[0] === '--self-test') selfTest();
else if (args[0] === '--hash') {
  try { console.log(sha(readJson(args[1]))); } catch (e) { console.error(`--hash: ${e.message}`); process.exit(1); }
} else if (args[0] === '--row-hash') {
  try { console.log(rowSha(readJson(args[1]))); } catch (e) { console.error(`--row-hash: ${e.message}`); process.exit(1); }
} else if (args.length) {
  let key;
  try { key = crypto.createPublicKey(fs.readFileSync(OWNER_PUB, 'utf8')); } catch { console.log(JSON.stringify({ status: `invalid: ${OWNER_PUB} unusable` })); process.exit(1); }
  let worst = 0;
  for (const slug of args) {
    const r = verifySlug(slug, '.', key);
    console.log(JSON.stringify({ slug: r.slug, status: r.status, ...(r.keyid ? { keyid: r.keyid } : {}) }));
    worst = Math.max(worst, r.code === 3 ? (worst === 1 ? 1 : 3) : r.code);
    if (r.code === 1) worst = 1;
  }
  process.exit(worst);
} else {
  console.log('usage: node tools/verify-owner-add.mjs <slug>... | --hash FILE | --row-hash FILE | --self-test');
  process.exit(2);
}
