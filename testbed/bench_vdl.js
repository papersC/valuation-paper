// Open-loop benchmark of validateAndCommit on the live four-validator network.
// usage: node testbed/bench_vdl.js <label> <targetTps|0=saturate> <nTx>
const { ethers } = require("ethers"); const fs = require("fs"); const http = require("http");
const [label, target, nTx] = [process.argv[2], Number(process.argv[3]), Number(process.argv[4])];
const PORTS = [8545, 8546, 8547, 8548]; const agent = new http.Agent({ keepAlive: true, maxSockets: 64 });
let rid = 0;
const rpc = (port, method, params) => new Promise((ok, no) => {
  const body = JSON.stringify({ jsonrpc: "2.0", id: ++rid, method, params });
  const r = http.request({ port, host: "127.0.0.1", method: "POST", agent, headers: { "content-type": "application/json", "content-length": Buffer.byteLength(body) } }, (s) => {
    let d = ""; s.on("data", (x) => (d += x)); s.on("end", () => { const j = JSON.parse(d); j.error ? no(new Error(j.error.message)) : ok(j.result); }); });
  r.on("error", no); r.end(body); });
const art = (n) => { const f = { ValuationDataLedger: "ValuationDataLedger", VDLAccessControl: "AccessControl", VDLIncentiveToken: "IncentiveToken", VDLGovernance: "GovernanceContract" }[n]; return JSON.parse(fs.readFileSync(`artifacts/contracts/${f}.sol/${n}.json`)); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const raw = (w, to, data, nonce, gasLimit) => w.signTransaction({ to, data, nonce, gasLimit, gasPrice: 0, chainId: 1337, type: 0 });
async function waitAll(hashes) { for (const h of hashes) { let r; while (!(r = await rpc(8545, "eth_getTransactionReceipt", [h]))) await sleep(100); if (r.status !== "0x1") throw new Error("setup tx failed " + h); } }
async function pool(items, k, fn) { let i = 0; await Promise.all(Array.from({ length: k }, async () => { while (i < items.length) { const j = i++; await fn(items[j], j); } })); }
(async () => {
  const admin = ethers.Wallet.createRandom(); let n = 0;
  const deploy = async (name, args = []) => { const a = art(name); const f = new ethers.ContractFactory(a.abi, a.bytecode); const t = await f.getDeployTransaction(...args); const h = await rpc(8545, "eth_sendRawTransaction", [await raw(admin, null, t.data, n, 6000000)]); await waitAll([h]); return ethers.getCreateAddress({ from: admin.address, nonce: n++ }); };
  const acc = await deploy("VDLAccessControl"), tok = await deploy("VDLIncentiveToken"), led = await deploy("ValuationDataLedger", [acc, tok]);
  await deploy("VDLGovernance");
  const L = new ethers.Interface(art("ValuationDataLedger").abi), T = new ethers.Interface(art("VDLIncentiveToken").abi);
  const W = Array.from({ length: 250 }, () => ethers.Wallet.createRandom());
  let hs = [await rpc(8545, "eth_sendRawTransaction", [await raw(admin, tok, T.encodeFunctionData("setVDLContract", [led]), n++, 100000)])];
  for (const w of W) { hs.push(await rpc(8545, "eth_sendRawTransaction", [await raw(admin, led, L.encodeFunctionData("certifyAppraiser", [w.address]), n++, 100000)])); if (hs.length % 100 === 0) await waitAll(hs.slice(-1)); }
  await waitAll(hs);
  const nonce = W.map(() => 0); const ids = []; const reg = [];
  for (let i = 0; i < nTx; i++) { const k = i % W.length; ids.push(ethers.keccak256(ethers.AbiCoder.defaultAbiCoder().encode(["int256", "int256", "string", "string"], [i, -i, "APN-" + i, "US-CA"]))); reg.push([k, await raw(W[k], led, L.encodeFunctionData("registerProperty", ["APN-" + i, "US-CA", i, -i]), nonce[k]++, 300000)]); }
  const rh = []; await pool(reg, 16, async ([k, tx], j) => { rh[j] = await rpc(PORTS[k % 4], "eth_sendRawTransaction", [tx]); }); await waitAll(rh);
  const ts = Number((await rpc(8545, "eth_getBlockByNumber", ["latest", false])).timestamp) - 86400;
  const CID = "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG"; const txs = [];
  for (let i = 0; i < nTx; i++) { const k = i % W.length; const t = await raw(W[k], led, L.encodeFunctionData("validateAndCommit", [ids[i], 45000000 + i, 1, ts, CID]), nonce[k]++, 460000); txs.push({ k, t, h: ethers.keccak256(t) }); }
  const sent = new Map(), done = new Map(), blocks = []; let last = Number(await rpc(8545, "eth_blockNumber", [])), stop = false;
  const watcher = (async () => { while (!stop) { const b = await rpc(8545, "eth_getBlockByNumber", ["0x" + (last + 1).toString(16), false]); if (!b) { await sleep(20); continue; } last++; const now = performance.now(); let c = 0; for (const h of b.transactions) if (sent.has(h) && !done.has(h)) { done.set(h, now); c++; } blocks.push({ ts: Number(b.timestamp), n: c, gas: Number(b.gasUsed), limit: Number(b.gasLimit) }); } })();
  const t0 = performance.now(); let err = 0;
  if (target) await Promise.all(txs.map(async (x, i) => { await sleep((i * 1000) / target); sent.set(x.h, performance.now()); try { await rpc(PORTS[x.k % 4], "eth_sendRawTransaction", [x.t]); } catch { err++; } }));
  else await pool(txs, 32, async (x) => { sent.set(x.h, performance.now()); try { await rpc(PORTS[x.k % 4], "eth_sendRawTransaction", [x.t]); } catch { err++; } });
  while (done.size < nTx - err && performance.now() - t0 < 600000) await sleep(50); stop = true; await watcher;
  let ok = 0; await pool(txs, 16, async (x) => { const r = await rpc(8545, "eth_getTransactionReceipt", [x.h]); if (r && r.status === "0x1") ok++; });
  const act = blocks.filter((b) => b.n > 0), full = act.slice(1, -1); // drop ramp-up and drain blocks
  const lat = [...done].map(([h, t]) => t - sent.get(h)).sort((a, b) => a - b); const q = (p) => lat[Math.floor(p * (lat.length - 1))];
  const dur = full.length > 1 ? full[full.length - 1].ts - act[0].ts : 0;
  const out = { label, target, nTx, ok, rpc_errors: err, gas_limit: act[0].limit, blocks: act.length, tps_steady: full.reduce((s, b) => s + b.n, 0) / dur, mean_block_fill: full.reduce((s, b) => s + b.gas / b.limit, 0) / full.length, mean_gas_per_tx: act.reduce((s, b) => s + b.gas, 0) / act.reduce((s, b) => s + b.n, 0), max_tx_per_block: Math.max(...act.map((b) => b.n)), latency_ms: { p50: q(0.5), p95: q(0.95), mean: lat.reduce((a, b) => a + b, 0) / lat.length } };
  console.log(JSON.stringify(out)); const f = "results/bench_vdl.json"; const all = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f)) : []; all.push(out); fs.writeFileSync(f, JSON.stringify(all, null, 1)); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
