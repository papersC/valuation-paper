// Centralised equivalent of the VDL: one operator, PostgreSQL, the same rules.
// MODE=plain    ACID transactions only.
// MODE=audited  adds a hash-chained, operator-signed log entry with the appraiser signature.
const http = require("http"), crypto = require("crypto"); const { Pool } = require("pg");
const MODE = process.env.MODE || "plain"; const pool = new Pool({ max: 16 });
const opKey = crypto.generateKeyPairSync("ed25519"); const DAY = 86400;
const sha = (x) => crypto.createHash("sha256").update(x).digest("hex");
const SCHEMA = `
DROP TABLE IF EXISTS audit, records, appraisers, properties, accounts;
CREATE TABLE appraisers(id text PRIMARY KEY, pubkey text, submissions int DEFAULT 0);
CREATE TABLE properties(id text PRIMARY KEY, jurisdiction text, required_approach int DEFAULT 0);
CREATE TABLE records(id bigserial PRIMARY KEY, property text REFERENCES properties, appraiser text REFERENCES appraisers, value bigint, approach int, inspected bigint, doc_hash text, score int, compliant bool, submitted bigint);
CREATE INDEX ON records(property);
CREATE TABLE accounts(id text PRIMARY KEY, balance numeric DEFAULT 0);
CREATE TABLE audit(seq bigserial PRIMARY KEY, prev text, entry text, hash text, sig text);`;
// Same integer arithmetic as ValuationDataLedger._calculateQualityScore
function score(value, approach, inspected, now, prior, count) {
  let s = 70; const age = now - inspected;
  if (age < 30 * DAY) s += 10; else if (age < 90 * DAY) s += 5;
  if (prior.length) {
    if (prior.some((p) => p.approach !== approach)) s += 5;
    const v = prior.map((p) => BigInt(p.value)).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)), n = v.length;
    const m = n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2n; const x = BigInt(value);
    const dev = ((x > m ? x - m : m - x) * 100n) / m;
    s += dev > 50n ? -20 : dev > 25n ? -10 : 10;
  } else s += 5;
  if (count > 50) s += 5;
  return Math.min(s, 100);
}
async function submit(q) {
  const now = q.now ?? Math.floor(Date.now() / 1000); const c = await pool.connect();
  try {
    await c.query("BEGIN");
    const a = (await c.query("SELECT pubkey, submissions FROM appraisers WHERE id=$1 FOR UPDATE", [q.appraiser])).rows[0];
    if (!a) throw new Error("not a certified appraiser");
    const { sig, ...body } = q;
    if (!crypto.verify(null, Buffer.from(JSON.stringify(body)), { key: Buffer.from(a.pubkey, "base64"), format: "der", type: "spki" }, Buffer.from(sig, "base64"))) throw new Error("bad signature");
    const p = (await c.query("SELECT required_approach FROM properties WHERE id=$1 FOR UPDATE", [q.property])).rows[0];
    if (!p) throw new Error("property not registered");
    if (!(q.value > 0) || q.value > 1e15 || ![1, 2, 3].includes(q.approach) || q.inspected > now || !q.docHash) throw new Error("invalid input");
    const prior = (await c.query("SELECT value, approach FROM records WHERE property=$1", [q.property])).rows;
    const s = score(q.value, q.approach, q.inspected, now, prior, a.submissions);
    if (s < 60) throw new Error("quality below threshold");
    const ok = p.required_approach === 0 || p.required_approach === q.approach;
    const r = await c.query("INSERT INTO records(property,appraiser,value,approach,inspected,doc_hash,score,compliant,submitted) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9) RETURNING id", [q.property, q.appraiser, q.value, q.approach, q.inspected, q.docHash, s, ok, now]);
    await c.query("UPDATE appraisers SET submissions=submissions+1 WHERE id=$1", [q.appraiser]);
    await c.query("INSERT INTO accounts(id,balance) VALUES($1,$2) ON CONFLICT(id) DO UPDATE SET balance=accounts.balance+$2", [q.appraiser, s / 10]);
    if (MODE === "audited") {
      await c.query("SELECT pg_advisory_xact_lock(1)");
      const prev = (await c.query("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1")).rows[0]?.hash ?? "0";
      const entry = JSON.stringify({ id: r.rows[0].id, body, clientSig: sig, score: s, compliant: ok, submitted: now }), h = sha(prev + entry);
      await c.query("INSERT INTO audit(prev,entry,hash,sig) VALUES($1,$2,$3,$4)", [prev, entry, h, crypto.sign(null, Buffer.from(h), opKey.privateKey).toString("base64")]);
    }
    await c.query("COMMIT"); return { id: r.rows[0].id, score: s, compliant: ok };
  } catch (e) { await c.query("ROLLBACK"); throw e; } finally { c.release(); }
}
module.exports = { score, submit, SCHEMA, pool, sha };
if (require.main === module) (async () => {
  await pool.query(SCHEMA);
  http.createServer((req, res) => { let d = ""; req.on("data", (x) => (d += x)); req.on("end", async () => {
    try { const j = JSON.parse(d); let r;
      if (req.url === "/submit") r = await submit(j);
      else if (req.url === "/setup") { for (const a of j.appraisers) await pool.query("INSERT INTO appraisers(id,pubkey) VALUES($1,$2)", [a.id, a.pubkey]); await pool.query("INSERT INTO properties(id,jurisdiction) SELECT unnest($1::text[]),'US-CA'", [j.properties]); r = "ok"; }
      res.end(JSON.stringify(r)); } catch (e) { res.statusCode = 400; res.end(JSON.stringify({ error: e.message })); } }); }).listen(9000, () => console.log("ready"));
})();
