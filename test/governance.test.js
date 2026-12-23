const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time, mine } = require("@nomicfoundation/hardhat-network-helpers");
const WEEK = 7 * 86400;

async function board() {
  const [admin, m1, m2, m3, m4, out] = await ethers.getSigners();
  const gov = await (await ethers.getContractFactory("VDLGovernance")).deploy();
  await gov.addBoardMember(m1.address, 50, "Bank");
  await gov.addBoardMember(m2.address, 30, "AMC");
  await gov.addBoardMember(m3.address, 20, "Agency");
  return { gov, admin, m1, m2, m3, m4, out };
}
async function vote(gov, votes) {
  await gov.connect(votes[0][0]).createProposal(2, "fee", "0x");
  const id = (await gov.proposalCount()) - 1n;
  for (const [m, s] of votes) if (s !== null) await gov.connect(m).castVote(id, s);
  await time.increase(WEEK + 1);
  await gov.finalizeProposal(id);
  return Number(await gov.getProposalStatus(id)); // 0 ACTIVE, 1 PASSED, 2 REJECTED
}

describe("VDLGovernance", () => {
  it("maintains the running total through add, update, remove and re-add", async () => {
    const { gov, m1, m2 } = await loadFixture(board);
    expect(await gov.totalVotingWeight()).to.equal(100);
    await gov.updateVotingWeight(m1.address, 80);
    expect(await gov.totalVotingWeight()).to.equal(130);
    await gov.removeBoardMember(m2.address);
    expect(await gov.totalVotingWeight()).to.equal(100);
    await gov.addBoardMember(m2.address, 5, "AMC");
    expect(await gov.totalVotingWeight()).to.equal(105);
    expect(await gov.boardMemberCount()).to.equal(3);
  });
  it("invariant: total equals the sum of member weights over random operations", async () => {
    const { gov } = await loadFixture(board);
    const pool = (await ethers.getSigners()).slice(1, 12);
    let seed = 7; const rnd = (n) => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
    for (let i = 0; i < 150; i++) {
      const m = pool[rnd(pool.length)].address, w = 1 + rnd(1000);
      const active = (await gov.boardMembers(m)).isActive;
      if (!active) await gov.addBoardMember(m, w, "x");
      else if (rnd(2)) await gov.updateVotingWeight(m, w);
      else await gov.removeBoardMember(m);
      let sum = 0n;
      for (const p of pool) { const b = await gov.boardMembers(p.address); if (b.isActive) sum += b.votingWeight; }
      expect(await gov.totalVotingWeight()).to.equal(sum);
    }
  });
  it("validates membership operations", async () => {
    const { gov, m1, m4, out } = await loadFixture(board);
    await expect(gov.connect(out).addBoardMember(m4.address, 1, "x")).to.be.revertedWith("Gov: not admin");
    await expect(gov.connect(out).removeBoardMember(m1.address)).to.be.revertedWith("Gov: not admin");
    await expect(gov.connect(out).updateVotingWeight(m1.address, 2)).to.be.revertedWith("Gov: not admin");
    await expect(gov.addBoardMember(ethers.ZeroAddress, 1, "x")).to.be.revertedWith("Gov: zero address");
    await expect(gov.addBoardMember(m4.address, 0, "x")).to.be.revertedWith("Gov: zero weight");
    await expect(gov.addBoardMember(m1.address, 1, "x")).to.be.revertedWith("Gov: already a member");
    await expect(gov.addBoardMember(m4.address, 2n ** 96n, "x")).to.be.revertedWith("Gov: weight too large");
    await expect(gov.updateVotingWeight(m1.address, 0)).to.be.revertedWith("Gov: zero weight");
    await expect(gov.updateVotingWeight(m4.address, 1)).to.be.revertedWith("Gov: not active");
    await expect(gov.removeBoardMember(m4.address)).to.be.revertedWith("Gov: not active");
  });
  it("passes with quorum and supermajority", async () => {
    const { gov, m1, m2 } = await loadFixture(board);
    expect(await vote(gov, [[m1, true], [m2, true]])).to.equal(1);
    expect((await gov.getVoteResults(0)).yes).to.equal(80);
    expect((await gov.proposals(0)).totalEligibleWeight).to.equal(100);
  });
  it("rejects without quorum, without votes and without supermajority", async () => {
    const { gov, m1, m2, m3 } = await loadFixture(board);
    expect(await vote(gov, [[m1, true]])).to.equal(2);              // 50% turnout
    expect(await vote(gov, [[m1, null]])).to.equal(2);              // no votes
    expect(await vote(gov, [[m1, true], [m2, false]])).to.equal(2); // 62.5% support
    expect(await vote(gov, [[m1, true], [m2, false], [m3, true]])).to.equal(1); // 70%
  });
  it("applies the exact 60% quorum and 66% approval boundaries", async () => {
    const [, a, b, c] = await ethers.getSigners();
    const mk = async (wa, wb, wc) => {
      const g = await (await ethers.getContractFactory("VDLGovernance")).deploy();
      await g.addBoardMember(a.address, wa, "a"); await g.addBoardMember(b.address, wb, "b"); await g.addBoardMember(c.address, wc, "c");
      return g;
    };
    expect(await vote(await mk(60, 39, 1), [[a, true]])).to.equal(1);
    expect(await vote(await mk(59, 40, 1), [[a, true]])).to.equal(2);
    expect(await vote(await mk(66, 34, 1), [[a, true], [b, false]])).to.equal(1);
    expect(await vote(await mk(65, 34, 1), [[a, true], [b, false]])).to.equal(2);
  });
  it("freezes weights at the proposal snapshot", async () => {
    const { gov, m1, m2, m3, m4 } = await loadFixture(board);
    await gov.connect(m1).createProposal(0, "p", "0x");
    await gov.addBoardMember(m4.address, 1000, "late");
    await gov.updateVotingWeight(m3.address, 5000);
    await expect(gov.connect(m4).castVote(0, false)).to.be.revertedWith("Gov: no weight at snapshot");
    await expect(gov.connect(m3).castVote(0, false)).to.emit(gov, "VoteCast").withArgs(0, m3.address, false, 20);
    await gov.connect(m1).castVote(0, true); await gov.connect(m2).castVote(0, true);
    await time.increase(WEEK + 1); await gov.finalizeProposal(0);
    expect(await gov.getProposalStatus(0)).to.equal(1); // 80 of 100
  });
  it("keeps a removed member in the quorum base but bars the vote", async () => {
    const { gov, m1, m2 } = await loadFixture(board);
    await gov.connect(m2).createProposal(0, "p", "0x");
    await gov.removeBoardMember(m1.address);
    await expect(gov.connect(m1).castVote(0, true)).to.be.revertedWith("Gov: not a board member");
    expect((await gov.proposals(0)).totalEligibleWeight).to.equal(100);
  });
  it("answers historical weight queries", async () => {
    const { gov, m1 } = await loadFixture(board);
    const b = await ethers.provider.getBlockNumber();
    await gov.updateVotingWeight(m1.address, 10); await mine(3);
    expect(await gov.votingWeightAt(m1.address, b)).to.equal(50);
    expect(await gov.votingWeightAt(m1.address, b + 1)).to.equal(10);
    expect(await gov.totalVotingWeightAt(b + 1)).to.equal(60);
    expect(await gov.totalVotingWeightAt(0)).to.equal(0);
  });
  it("enforces the voting life cycle", async () => {
    const { gov, m1, out } = await loadFixture(board);
    await expect(gov.connect(out).createProposal(0, "p", "0x")).to.be.revertedWith("Gov: not a board member");
    await gov.connect(m1).createProposal(0, "p", "0x");
    await expect(gov.connect(out).castVote(0, true)).to.be.revertedWith("Gov: not a board member");
    await gov.connect(m1).castVote(0, true);
    await expect(gov.connect(m1).castVote(0, true)).to.be.revertedWith("Gov: already voted");
    await expect(gov.finalizeProposal(0)).to.be.revertedWith("Gov: voting ongoing");
    await gov.connect(m1).createProposal(0, "q", "0x");
    await time.increase(WEEK + 1);
    await expect(gov.connect(m1).castVote(1, true)).to.be.revertedWith("Gov: voting ended");
    await gov.finalizeProposal(0);
    await expect(gov.finalizeProposal(0)).to.be.revertedWith("Gov: not active");
    await expect(gov.connect(m1).castVote(0, true)).to.be.revertedWith("Gov: not active");
  });
  it("refuses a proposal when no weight existed at the snapshot", async () => {
    const [admin] = await ethers.getSigners();
    const gov = await (await ethers.getContractFactory("VDLGovernance")).deploy();
    await ethers.provider.send("evm_setAutomine", [false]);
    await gov.addBoardMember(admin.address, 1, "x", { gasLimit: 1000000 });
    const tx = await gov.createProposal(0, "p", "0x", { gasLimit: 1000000 });
    await mine(1); await ethers.provider.send("evm_setAutomine", [true]);
    expect((await ethers.provider.getTransactionReceipt(tx.hash)).status).to.equal(0);
  });
});
