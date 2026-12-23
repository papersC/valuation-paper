const { ethers } = require("hardhat");
const { time } = require("@nomicfoundation/hardhat-network-helpers");
const DAY = 86400;

async function deployAll() {
  const [admin, a1, a2, a3, lender, regulator, analyst, outsider, ...rest] = await ethers.getSigners();
  const access = await (await ethers.getContractFactory("VDLAccessControl")).deploy();
  const token = await (await ethers.getContractFactory("VDLIncentiveToken")).deploy();
  const ledger = await (await ethers.getContractFactory("ValuationDataLedger")).deploy(access.target, token.target);
  const gov = await (await ethers.getContractFactory("VDLGovernance")).deploy();
  await token.setVDLContract(ledger.target);
  for (const a of [a1, a2, a3]) await ledger.certifyAppraiser(a.address);
  await access.registerParticipant(lender.address, 2, "Bank", ["US-CA"]);
  await access.registerParticipant(regulator.address, 3, "Agency", []);
  await access.registerParticipant(analyst.address, 4, "Proptech", ["US-NY"]);
  const pid = await ledger.registerProperty.staticCall("P-1", "US-CA", 34000000, -118000000);
  await ledger.registerProperty("P-1", "US-CA", 34000000, -118000000);
  return { admin, a1, a2, a3, lender, regulator, analyst, outsider, rest, access, token, ledger, gov, pid };
}
// submit a valuation with an inspection `ageDays` old
async function submit(ledger, who, pid, value, approach = 1, ageDays = 0, hash = "QmHash") {
  const now = await time.latest();
  return ledger.connect(who).validateAndCommit(pid, value, approach, now - Math.floor(ageDays * DAY), hash);
}
const scoreOf = async (ledger, id) => Number((await ledger.valuationRecords(id)).qualityScore);
module.exports = { deployAll, submit, scoreOf, DAY };
