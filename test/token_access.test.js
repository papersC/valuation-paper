const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-network-helpers");
const { deployAll } = require("./helpers");

describe("VDLIncentiveToken", () => {
  it("restricts minting and configuration", async () => {
    const { token, outsider, ledger } = await loadFixture(deployAll);
    await expect(token.connect(outsider).mint(outsider.address, 1)).to.be.revertedWith("Token: not authorized to mint");
    await expect(token.connect(outsider).setVDLContract(ledger.target)).to.be.revertedWith("Token: not admin");
    await expect(token.setVDLContract(ethers.ZeroAddress)).to.be.revertedWith("Token: zero address");
  });
  it("enforces the supply cap", async () => {
    const { token, a1 } = await loadFixture(deployAll);
    const cap = await token.MAX_SUPPLY();
    await token.mint(a1.address, cap);
    await expect(token.mint(a1.address, 1)).to.be.revertedWith("Token: max supply exceeded");
  });
  it("transfers, approves and burns with balance checks", async () => {
    const { token, a1, a2, a3 } = await loadFixture(deployAll);
    await token.mint(a1.address, 100);
    await token.connect(a1).transfer(a2.address, 40);
    await expect(token.connect(a1).transfer(a2.address, 61)).to.be.revertedWith("Token: insufficient balance");
    await token.connect(a1).approve(a3.address, 1000);
    await token.connect(a3).transferFrom(a1.address, a3.address, 10);
    await expect(token.connect(a3).transferFrom(a1.address, a3.address, 51)).to.be.revertedWith("Token: insufficient balance");
    expect(await token.allowance(a1.address, a3.address)).to.equal(990);
    await token.connect(a1).burn(50);
    await expect(token.connect(a1).burn(1)).to.be.revertedWith("Token: insufficient balance");
    expect(await token.totalSupply()).to.equal(50);
    expect(await token.totalBurned()).to.equal(50);
  });
});

describe("VDLAccessControl", () => {
  const chk = async (access, who, id) => { const r = await access.checkAccess.staticCall(who, id); await access.checkAccess(who, id); return r; };
  it("restricts administration", async () => {
    const { access, outsider, lender } = await loadFixture(deployAll);
    const c = access.connect(outsider), e = "ABAC: caller is not admin";
    await expect(c.registerParticipant(outsider.address, 1, "x", [])).to.be.revertedWith(e);
    await expect(c.deactivateParticipant(lender.address)).to.be.revertedWith(e);
    await expect(c.updateRole(lender.address, 3)).to.be.revertedWith(e);
    await expect(c.addJurisdiction(lender.address, "x")).to.be.revertedWith(e);
    await expect(c.setAccessPolicy(0, 0, [], [], false)).to.be.revertedWith(e);
    await expect(access.registerParticipant(lender.address, 1, "x", [])).to.be.revertedWith("ABAC: already registered");
    await expect(access.updateRole(outsider.address, 3)).to.be.revertedWith("ABAC: not active");
    await expect(access.addJurisdiction(outsider.address, "x")).to.be.revertedWith("ABAC: not active");
  });
  it("evaluates role, jurisdiction, activity and regulator access", async () => {
    const { access, lender, analyst, regulator, outsider } = await loadFixture(deployAll);
    expect(await chk(access, lender.address, 1)).to.equal(true);      // no policy: active participant
    expect(await chk(access, outsider.address, 1)).to.equal(false);
    await access.setAccessPolicy(1, 2, [2, 4], ["US-CA", "US-TX"], true);
    expect(await chk(access, lender.address, 1)).to.equal(true);
    expect(await chk(access, analyst.address, 1)).to.equal(false);    // jurisdiction
    await access.addJurisdiction(analyst.address, "US-TX");
    expect(await chk(access, analyst.address, 1)).to.equal(true);
    await access.updateRole(lender.address, 5);
    expect(await chk(access, lender.address, 1)).to.equal(false);     // role
    expect(await chk(access, regulator.address, 1)).to.equal(true);
    await access.setAccessPolicy(2, 0, [4], [], false);
    expect(await chk(access, analyst.address, 2)).to.equal(true);     // role-only policy
    await access.deactivateParticipant(analyst.address);
    expect(await chk(access, analyst.address, 2)).to.equal(false);
    expect(await access.isParticipantActive(analyst.address)).to.equal(false);
    expect(await access.getParticipantRole(lender.address)).to.equal(5);
    expect(await access.hasAccessed(regulator.address, 1)).to.equal(true);
  });
});
