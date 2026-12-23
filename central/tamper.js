// What an operator with database and log-signing access can do to the audited variant.
// The auditor recomputes the hash chain, compares it with the records table and verifies
// every appraiser signature. A second check uses a log head that the auditor kept earlier.
const crypto = require("crypto"), fs = require("fs"); process.env.MODE = "audited"; const { submit, SCHEMA, pool, sha } = require("./server");
const key = crypto.generateKeyPairSync("ed25519"); const rows = async (q) => (await pool.query(q)).rows; const LOG = "SELECT * FROM audit ORDER BY seq";
const audit = async () => { let prev = "0", n = 0; const rec = new Map((await rows("SELECT id::text, value::text FROM records")).map((r) => [r.id, r.value]));
  for (const r of await rows(LOG)) { const e = JSON.parse(r.entry); if (r.prev !== prev || sha(prev + r.entry) !== r.hash || rec.get(String(e.id)) !== String(e.body.value) || !crypto.verify(null, Buffer.from(JSON.stringify(e.body)), key.publicKey, Buffer.from(e.clientSig, "base64"))) return false; prev = r.hash; n++; } return n === rec.size; };
const head = async () => (await rows(LOG)).at(-1).hash;
const rebuild = async (f) => { let prev = "0"; for (const r of await rows(LOG)) { const e = f(JSON.parse(r.entry)); if (!e) { await pool.query("DELETE FROM audit WHERE seq=$1", [r.seq]); continue; } const s = JSON.stringify(e), h = sha(prev + s); await pool.query("UPDATE audit SET prev=$1,entry=$2,hash=$3 WHERE seq=$4", [prev, s, h, r.seq]); prev = h; } };
async function fresh() { await pool.query(SCHEMA); await pool.query("INSERT INTO appraisers(id,pubkey) VALUES('a',$1)", [key.publicKey.export({ format: "der", type: "spki" }).toString("base64")]); await pool.query("INSERT INTO properties(id,jurisdiction) VALUES('p','J')");
  for (let i = 0; i < 50; i++) { const b = { appraiser: "a", property: "p", value: 45000000 + i, approach: 1, inspected: 1, docHash: "Qm" }; await submit({ ...b, sig: crypto.sign(null, Buffer.from(JSON.stringify(b)), key.privateKey).toString("base64") }); } }
(async () => {
  const out = {}; await fresh(); out.clean = { audit_passes: await audit() };
  await pool.query("UPDATE records SET value=54000000 WHERE id=10"); out.edit_record_only = { audit_passes: await audit() };
  let h = await head(); await rebuild((e) => { if (String(e.id) === "10") e.body.value = 54000000; return e; }); out.edit_and_rebuild_log = { audit_passes: await audit(), matches_kept_head: (await head()) === h };
  await fresh(); h = await head(); await pool.query("DELETE FROM records WHERE id=10"); await rebuild((e) => (String(e.id) === "10" ? null : e)); out.delete_and_rebuild_log = { audit_passes: await audit(), matches_kept_head: (await head()) === h };
  console.log(JSON.stringify(out)); fs.writeFileSync("results/central_tamper.json", JSON.stringify(out, null, 1)); process.exit(0);
})();
