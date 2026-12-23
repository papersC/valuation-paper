const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { submit, DAY } = require("./helpers");

// The ledger contract is the unmodified ValuationDataLedger. Only the token differs.
async function deployCapped() {
  const [admin, a1, a2, a3, lender] = await ethers.getSigners();
  const access = await (await ethers.getContractFactory("VDLAccessControl")).deploy();
  const token = await (await ethers.getContractFactory("CappedIncentiveToken")).deploy();
  const ledger = await (await ethers.getContractFactory("ValuationDataLedger")).deploy(access.target, token.target);
  await token.setVDLContract(ledger.target);
  for (const a of [a1, a2, a3]) await ledger.certifyAppraiser(a.address);
  await access.registerParticipant(lender.address, 2, "Bank", ["US-CA"]);
  const args = ["P-1", "US-CA", 34000000, -118000000];
  const pid = await ledger.registerProperty.staticCall(...args); await ledger.registerProperty(...args);
  return { admin, a1, a2, a3, lender, access, token, ledger, pid };
}
const VDLT = (x) => ethers.parseEther(String(x));

describe("CappedIncentiveToken (on-chain rules M1b and M4)", () => {
  it("restricts configuration and minting and enforces the supply cap", async () => {
    const { token, ledger, a1 } = await loadFixture(deployCapped);
    await expect(token.connect(a1).setVDLContract(ledger.target)).to.be.revertedWith("Token: not admin");
    await expect(token.setVDLContract(ethers.ZeroAddress)).to.be.revertedWith("Token: zero address");
    await expect(token.setVDLContract(ledger.target)).to.be.revertedWith("Token: ledger already set");
    await expect(token.connect(a1).mint(a1.address, 1)).to.be.revertedWith("Token: not authorized to mint");
    await token.mint(a1.address, await token.MAX_SUPPLY());
    await expect(token.mint(a1.address, 1)).to.be.revertedWith("Token: max supply exceeded");
  });
  it("mints one reward per property in 90 days, also across identities", async () => {
    const { token, ledger, a1, a2, a3, pid } = await loadFixture(deployCapped);
    await submit(ledger, a1, pid, 1000000);
    expect(await token.balanceOf(a1.address)).to.equal(VDLT(8.5));
    await expect(submit(ledger, a2, pid, 1100000)).to.emit(token, "RewardWithheld").withArgs(1, pid, false);
    await submit(ledger, a3, pid, 1200000);
    expect(await token.balanceOf(a2.address)).to.equal(0);
    expect(await token.balanceOf(a3.address)).to.equal(0);
    expect(await ledger.getPropertyValuationCount(pid)).to.equal(3); // the records are kept
    await time.increase(90 * DAY);
    await submit(ledger, a2, pid, 1100000); // equals the median, but no record in the last 90 days
    expect(await token.balanceOf(a2.address)).to.be.gt(0);
  });
  it("withholds the reward of a near duplicate without starting the cap", async () => {
    const { token, ledger, a1, a2, a3, pid } = await loadFixture(deployCapped);
    await submit(ledger, a1, pid, 1000000);
    await time.increase(60 * DAY);
    await submit(ledger, a2, pid, 1200000); // capped. The median is 1,100,000 afterwards.
    await time.increase(31 * DAY);
    await expect(submit(ledger, a3, pid, 1110999)).to.emit(token, "RewardWithheld").withArgs(2, pid, true);
    await submit(ledger, a3, pid, 1000000); // more than 1% away from the median
    expect(await token.balanceOf(a3.address)).to.be.gt(0);
  });
  it("uses a strict limit of one per cent for even and odd numbers of records", async () => {
    const { token, ledger, a1, a2, a3, pid } = await loadFixture(deployCapped);
    await submit(ledger, a1, pid, 1000000);
    await time.increase(60 * DAY);
    await submit(ledger, a2, pid, 980000);
    await time.increase(31 * DAY);
    await submit(ledger, a3, pid, 980100); // exactly 1% below the median of 990,000
    expect(await token.balanceOf(a3.address)).to.be.gt(0);
    await time.increase(89 * DAY);
    await expect(submit(ledger, a2, pid, 980100)).to.emit(token, "RewardWithheld").withArgs(3, pid, true);
  });
  it("leaves access fees unchanged", async () => {
    const { token, ledger, a1, a2, lender, pid } = await loadFixture(deployCapped);
    await submit(ledger, a1, pid, 1000000);
    await submit(ledger, a2, pid, 1000000);
    await token.mint(lender.address, VDLT(100));
    await token.connect(lender).approve(ledger.target, VDLT(100));
    await ledger.connect(lender).grantAccess(1);
    expect(await token.balanceOf(a2.address)).to.equal(VDLT(9)); // the copy earns the fee but no reward
  });
});
