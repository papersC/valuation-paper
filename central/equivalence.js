// Sends one random submission stream to the Solidity contract and to the centralised
// scoring function, and compares acceptance and score record by record.
const { ethers } = require("hardhat"); const { score } = require("./server"); const fs = require("fs");
(async () => {
  const s = (await ethers.getSigners()).slice(0, 20);
  const D = async (n, ...a) => (await ethers.getContractFactory(n)).deploy(...a);
  const acc = await D("VDLAccessControl"), tok = await D("VDLIncentiveToken"), L = await D("ValuationDataLedger", acc.target, tok.target);
  await tok.setVDLContract(L.target); for (const w of s) await L.certifyAppraiser(w.address);
  let x = 20261222; const rnd = () => (x = (x * 48271) % 2147483647) / 2147483647;
  const P = []; for (let i = 0; i < 60; i++) { P.push({ id: await L.registerProperty.staticCall("Q" + i, "J", i, i), base: 1e7 + Math.floor(rnd() * 9e7), rec: [] }); await L.registerProperty("Q" + i, "J", i, i); }
  const cnt = new Map(); let same = 0, acceptedBoth = 0, rejectedBoth = 0, N = 2000;
  let t = (await ethers.provider.getBlock("latest")).timestamp;
  for (let i = 0; i < N; i++) {
    const w = s[Math.floor(rnd() * 20)], p = P[Math.floor(rnd() * 60)], v = Math.max(1, Math.floor(p.base * (0.3 + 1.6 * rnd()))), ap = 1 + Math.floor(rnd() * 3), age = Math.floor(rnd() * 150 * 86400);
    t += 60; await ethers.provider.send("evm_setNextBlockTimestamp", [t]);
    const c = score(v, ap, t - age, t, p.rec, cnt.get(w.address) || 0); let chain = null;
    try { const r = await (await L.connect(w).validateAndCommit(p.id, v, ap, t - age, "Qm")).wait(); chain = Number(r.logs.map((l) => { try { return L.interface.parseLog(l); } catch { return null; } }).find((e) => e && e.name === "QualityScoreAssigned").args.score); }
    catch (e) { if (!/quality below threshold/.test(e.message)) throw e; const b = await ethers.provider.getBlock("latest"); t = Math.max(t, b.timestamp); }
    const central = c >= 60 ? c : null; if (central === chain) same++; if (central !== null && chain !== null) acceptedBoth++; if (central === null && chain === null) rejectedBoth++;
    if (chain !== null) { p.rec.push({ value: v, approach: ap }); cnt.set(w.address, (cnt.get(w.address) || 0) + 1); }
  }
  const o = { submissions: N, identical: same, accepted_both: acceptedBoth, rejected_both: rejectedBoth }; console.log(o); fs.writeFileSync("results/equivalence.json", JSON.stringify(o, null, 1)); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
