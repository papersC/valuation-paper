// Measures gas for deployment and for every state-changing entry point.
// Works on the in-process Hardhat network and on a live Besu network (--network besu).
const { ethers, network } = require("hardhat");
const fs = require("fs");
const LIVE = network.name !== "hardhat";
async function main() {
  const s = await ethers.getSigners();
  // On a live chain an estimate is made for the current block and can miss a checkpoint write.
  if (LIVE) for (const x of s) { const send = x.sendTransaction.bind(x); x.sendTransaction = (t) => send({ ...t, gasLimit: 5000000 }); }
  const [admin, a1, a2, a3, lender, m1, m2] = s;
  const out = { network: network.name, deployment: {}, calls: {} };
  const dep = async (n, ...args) => {
    const c = await (await ethers.getContractFactory(n, admin)).deploy(...args);
    const r = await c.deploymentTransaction().wait();
    out.deployment[n] = { gas: Number(r.gasUsed), bytes: ((await ethers.provider.getCode(c.target)).length - 2) / 2 };
    return c;
  };
  const g = async (k, p) => { const r = await (await p).wait(); out.calls[k] = Number(r.gasUsed); return r; };
  const access = await dep("VDLAccessControl"), token = await dep("VDLIncentiveToken");
  const ledger = await dep("ValuationDataLedger", access.target, token.target);
  const gov = await dep("VDLGovernance");
  const now = async () => (await ethers.provider.getBlock("latest")).timestamp;
  const CID = process.env.SHORT_HASH ? "QmShortPlaceholderHash" : "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG", PARCEL = "APN-0001-234-567";
  await (await token.setVDLContract(ledger.target)).wait();
  await g("certifyAppraiser", ledger.certifyAppraiser(a1.address));
  await (await ledger.certifyAppraiser(a2.address)).wait(); await (await ledger.certifyAppraiser(a3.address)).wait();
  await g("registerParticipant", access.registerParticipant(lender.address, 2, "First National Bank", ["US-CA"]));
  const pid = await ledger.registerProperty.staticCall(PARCEL, "US-CA", 34052200, -118243700);
  await g("registerProperty", ledger.registerProperty(PARCEL, "US-CA", 34052200, -118243700));
  await g("validateAndCommit_first", ledger.connect(a1).validateAndCommit(pid, 45000000, 1, (await now()) - 86400, CID));
  // later submissions: new appraiser each time, up to 20 prior records
  await g("validateAndCommit_prior1", ledger.connect(a2).validateAndCommit(pid, 45500000, 1, (await now()) - 86400, CID));
  for (let k = 2; k <= 20; k++)
    await g("validateAndCommit_prior" + k, ledger.connect(a1).validateAndCommit(pid, 45000000 + ((k * 7919) % 97) * 10000, 1 + (k % 3), (await now()) - 86400, CID));
  await g("setAccessPolicy", access.setAccessPolicy(0, 1, [2], ["US-CA"], true));
  await g("mint", token.mint(lender.address, ethers.parseEther("1000")));
  await (await token.connect(lender).approve(ledger.target, ethers.parseEther("1000"))).wait();
  await g("grantAccess", ledger.connect(lender).grantAccess(0));
  await g("checkAccess", access.checkAccess(lender.address, 1));
  await g("transfer", token.connect(lender).transfer(a3.address, 1000));
  await g("anchorAIPrediction", ledger.anchorAIPrediction(pid, 45000000, 43000000, 47000000, "xgb-v1.0", [0, 1]));
  await g("addBoardMember", gov.addBoardMember(m1.address, 600, "First National Bank"));
  await (await gov.addBoardMember(m2.address, 400, "County Assessor")).wait();
  await g("createProposal", gov.connect(m1).createProposal(2, "Raise base access fee", "0x"));
  await g("castVote", gov.connect(m1).castVote(0, true));
  try {
    if (!LIVE) {
      await (await gov.connect(m2).castVote(0, true)).wait();
      await ethers.provider.send("evm_increaseTime", [7 * 86400 + 1]); await ethers.provider.send("evm_mine", []);
      await g("finalizeProposal", gov.finalizeProposal(0));
    }
    const { prove } = require("./prover");
    const verifier = await dep("Groth16Verifier");
    const reg = await dep("ValuationRangeRegistry", ledger.target, verifier.target);
    const [lower, upper] = await reg.bounds(pid, 10);
    const pf = async (salt) => prove({ value: 45100000n, salt, lower, upper, context: await reg.contextOf(a1.address, pid, 10) });
    let p = await pf(987654321n);
    await g("attestRange", reg.connect(a1).attestRange(pid, 10, p.commitment, p.a, p.b, p.c));
    const pub = [p.commitment, lower, upper, await reg.contextOf(a1.address, pid, 10)];
    out.calls.verifyProof_estimate = Number(await verifier.verifyProof.estimateGas(p.a, p.b, p.c, pub));
    if (!LIVE) {
      const t = []; for (let i = 0; i < 30; i++) { const t0 = performance.now(); await pf(BigInt(i + 1)); t.push(performance.now() - t0); }
      t.sort((x, y) => x - y); out.prover_ms = { n: 30, median: (t[14] + t[15]) / 2, min: t[0], max: t[29] };
      out.proof_bytes = 256; // 8 field elements of 32 bytes
    }
  } catch (e) { out.note = String(e.message).slice(0, 200); }
  const core = ["ValuationDataLedger", "VDLAccessControl", "VDLIncentiveToken", "VDLGovernance"];
  out.core_deploy_gas = core.reduce((x, k) => x + out.deployment[k].gas, 0);
  out.core_bytes = core.reduce((x, k) => x + out.deployment[k].bytes, 0);
  const f = process.env.GAS_OUT || "results/gas.json"; fs.mkdirSync(require("path").dirname(f), { recursive: true });
  fs.writeFileSync(f, JSON.stringify(out, null, 2)); console.log(JSON.stringify(out, null, 1));
}
main().then(() => process.exit(0)).catch((e) => { console.error(e); process.exit(1); });
