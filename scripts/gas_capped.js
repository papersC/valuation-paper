// Gas of validateAndCommit with the standard and with the capped token (same ledger code, Hardhat only).
// rewarded: the last record is 91 days old, both tokens mint. withheld: the parcel cap is active.
const { ethers } = require("hardhat");
const fs = require("fs");
const CID = "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG", DAY = 86400;
const now = async () => (await ethers.provider.getBlock("latest")).timestamp;
async function run(name) {
  const [, a1, a2] = await ethers.getSigners(); const out = {};
  const access = await (await ethers.getContractFactory("VDLAccessControl")).deploy();
  const token = await (await ethers.getContractFactory(name)).deploy(); const dep = await token.deploymentTransaction().wait();
  const ledger = await (await ethers.getContractFactory("ValuationDataLedger")).deploy(access.target, token.target);
  await token.setVDLContract(ledger.target); for (const a of [a1, a2]) await ledger.certifyAppraiser(a.address);
  for (const n of [1, 20]) {                 // number of prior records
    const args = ["APN-" + n, "US-CA", 34052200, -118243700];
    const pid = await ledger.registerProperty.staticCall(...args); await ledger.registerProperty(...args);
    const send = async (k, who) => (await (await ledger.connect(who).validateAndCommit(pid, 45000000 + ((k * 7919) % 97) * 10000, 1 + (k % 3), (await now()) - DAY, CID)).wait()).gasUsed;
    for (let k = 0; k < n; k++) await send(k, a1);
    const snap = await ethers.provider.send("evm_snapshot", []);
    for (const wait of [0, 91]) {
      if (wait) { await ethers.provider.send("evm_revert", [snap]); await ethers.provider.send("evm_increaseTime", [wait * DAY]); await ethers.provider.send("evm_mine", []); }
      const b = await token.balanceOf(a2.address), g = Number(await send(n, a2)), minted = (await token.balanceOf(a2.address)) > b;
      out[`prior${n}_${wait ? "after_91_days" : "same_day"}`] = { gas: g, minted };
    }
  }
  return { deployment: Number(dep.gasUsed), calls: out };
}
(async () => {
  const r = { standard: await run("VDLIncentiveToken"), capped: await run("CappedIncentiveToken") };
  fs.writeFileSync("results/gas_capped.json", JSON.stringify(r, null, 2)); console.log(JSON.stringify(r, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
