// usage: node central/bench.js <label> <target|0> <n>
const http = require("http"), crypto = require("crypto"), fs = require("fs");
const [label, target, n] = [process.argv[2], +process.argv[3], +process.argv[4]]; const agent = new http.Agent({ keepAlive: true, maxSockets: 64 });
const post = (u, o) => new Promise((ok, no) => { const b = JSON.stringify(o); const r = http.request({ port: 9000, host: "127.0.0.1", path: u, method: "POST", agent, headers: { "content-length": Buffer.byteLength(b) } }, (s) => { let d = ""; s.on("data", (x) => (d += x)); s.on("end", () => ok({ code: s.statusCode, body: JSON.parse(d) })); }); r.on("error", no); r.end(b); });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const A = Array.from({ length: 250 }, (_, i) => { const k = crypto.generateKeyPairSync("ed25519"); return { id: `${label}-a${i}`, k, pubkey: k.publicKey.export({ format: "der", type: "spki" }).toString("base64") }; });
  const P = Array.from({ length: n }, (_, i) => `${label}-p${i}`);
  await post("/setup", { appraisers: A.map(({ id, pubkey }) => ({ id, pubkey })), properties: P });
  const now = Math.floor(Date.now() / 1000);
  const Q = P.map((p, i) => { const a = A[i % 250]; const b = { appraiser: a.id, property: p, value: 45000000 + i, approach: 1, inspected: now - 86400, docHash: "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG" }; return { ...b, sig: crypto.sign(null, Buffer.from(JSON.stringify(b)), a.k.privateKey).toString("base64") }; });
  const lat = []; let ok = 0; const one = async (q) => { const t = performance.now(); const r = await post("/submit", q); lat.push(performance.now() - t); if (r.code === 200) ok++; };
  const t0 = performance.now();
  if (target) await Promise.all(Q.map(async (q, i) => { await sleep((i * 1000) / target); await one(q); }));
  else { let i = 0; await Promise.all(Array.from({ length: 32 }, async () => { while (i < Q.length) await one(Q[i++]); })); }
  const dt = (performance.now() - t0) / 1000; lat.sort((a, b) => a - b); const q = (p) => lat[Math.floor(p * (lat.length - 1))];
  const out = { label, mode: process.env.MODE, target, n, ok, tps: ok / dt, latency_ms: { p50: q(0.5), p95: q(0.95), mean: lat.reduce((a, b) => a + b, 0) / lat.length } };
  console.log(JSON.stringify(out)); const f = "results/bench_central.json"; const all = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f)) : []; all.push(out); fs.writeFileSync(f, JSON.stringify(all, null, 1)); process.exit(0);
})();
