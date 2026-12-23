// Fault and tamper tests. Assumes run_besu.sh has started a fresh network in <workdir>.
// usage: node testbed/faults.js <workdir>
const { ethers } = require("ethers"); const fs = require("fs"); const { RLP } = require("@ethereumjs/rlp"); const W = process.argv[2];
const P = [1, 2, 3, 4].map((i) => new ethers.JsonRpcProvider("http://127.0.0.1:" + (8544 + i), 1337, { staticNetwork: true, polling: true, pollingInterval: 200, batchMaxCount: 1 }));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms)); const art = (f, n) => JSON.parse(fs.readFileSync(`artifacts/contracts/${f}.sol/${n}.json`)); const kill = (i) => process.kill(+fs.readFileSync(`${W}/node${i}.pid`, "utf8"));
const rate = async (sec) => { const a = await P[0].getBlockNumber(); await sleep(sec * 1000); return ((await P[0].getBlockNumber()) - a) / sec; };
// Merkle-Patricia verification against a state root (EIP-1186)
const nib = (h) => [...h.slice(2)].map((c) => parseInt(c, 16));
function verify(root, key, proof) {
  let want = root, k = nib(ethers.keccak256(key)); 
  for (const p of proof) {
    if (ethers.keccak256(p) !== want) return null; const n = RLP.decode(ethers.getBytes(p));
    if (n.length === 17) { if (!k.length) return ethers.hexlify(n[16]); want = ethers.hexlify(n[k[0]]); k = k.slice(1); }
    else { const e = nib(ethers.hexlify(n[0])); const pre = e.slice(e[0] % 2 ? 1 : 2); if (pre.some((x, i) => x !== k[i])) return null; k = k.slice(pre.length); if (e[0] >= 2) return k.length ? null : ethers.hexlify(n[1]); want = ethers.hexlify(n[1]); }
  } return null; }
(async () => {
  const w = new ethers.NonceManager(ethers.Wallet.createRandom().connect(P[0])), o = { gasPrice: 0 }; const D = async (f, n, ...a) => { const x = art(f, n); const c = await new ethers.ContractFactory(x.abi, x.bytecode, w).deploy(...a, { ...o, gasLimit: 6000000 }); await c.waitForDeployment(); return c; };
  const acc = await D("AccessControl", "VDLAccessControl"), tok = await D("IncentiveToken", "VDLIncentiveToken"), L = await D("ValuationDataLedger", "ValuationDataLedger", acc.target, tok.target); await D("GovernanceContract", "VDLGovernance");
  await (await tok.setVDLContract(L.target, o)).wait(); await (await L.certifyAppraiser(await w.getAddress(), o)).wait(); const pid = await L.registerProperty.staticCall("P", "J", 1, 1); await (await L.registerProperty("P", "J", 1, 1, o)).wait();
  const now = async () => (await P[0].getBlock("latest")).timestamp; const rc = await (await L.validateAndCommit(pid, 45000000, 1, (await now()) - 10, "Qm", o)).wait(); await sleep(2500);
  const out = {};
  // locate the storage slot of valuationRecords[0].valuationAmount by search over the mapping base slot
  let slot; for (let b = 0; b < 30 && !slot; b++) { const s = ethers.toBeHex(BigInt(ethers.keccak256(ethers.AbiCoder.defaultAbiCoder().encode(["uint256", "uint256"], [0, b]))) + 3n, 32); if (BigInt(await P[0].getStorage(L.target, s)) === 45000000n) slot = s; }
  const bn = "0x" + rc.blockNumber.toString(16), roots = await Promise.all(P.map(async (p) => (await p.send("eth_getBlockByNumber", [bn, false])).stateRoot)); out.same_state_root_on_all_validators = new Set(roots).size === 1;
  const pr = await P[1].send("eth_getProof", [L.target, [slot], bn]); const accLeaf = RLP.decode(ethers.getBytes(verify(roots[0], L.target, pr.accountProof))); const sRoot = ethers.hexlify(accLeaf[2]);
  const dec = (h) => h && BigInt(ethers.hexlify(RLP.decode(ethers.getBytes(h)))); out.proof_value = String(dec(verify(sRoot, slot, pr.storageProof[0].proof)));
  const bad = [...pr.storageProof[0].proof]; const last = bad.length - 1; bad[last] = bad[last].replace((45000000).toString(16).padStart(8, "0"), (54000000).toString(16).padStart(8, "0")); out.altered_proof_differs = bad[last] !== pr.storageProof[0].proof[last]; out.altered_value_verifies = verify(sRoot, slot, bad) !== null;
  out.blocks_per_s = { all4: await rate(20) }; kill(4); await sleep(15000); out.blocks_per_s.three = await rate(40);
  const r3 = await (await L.validateAndCommit(pid, 45100000, 1, (await now()) - 10, "Qm", o)).wait(); out.commit_with_three = r3.status === 1; await sleep(4000);
  kill(3); await sleep(12000); out.blocks_per_s.two = await rate(40);
  const h0 = await P[0].getBlockNumber(), h1 = await P[1].getBlockNumber(); const m = Math.min(h0, h1); out.survivors_agree = (await P[0].getBlock(m)).hash === (await P[1].getBlock(m)).hash;
  console.log(JSON.stringify(out, null, 1)); fs.writeFileSync("results/faults.json", JSON.stringify(out, null, 1)); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
