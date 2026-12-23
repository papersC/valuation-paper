const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");
const { deployAll, submit, scoreOf, DAY } = require("./helpers");
const E18 = 10n ** 18n;

describe("ValuationDataLedger", () => {
  describe("administration and registration", () => {
    it("rejects zero addresses at construction", async () => {
      const F = await ethers.getContractFactory("ValuationDataLedger");
      const { access, token } = await loadFixture(deployAll);
      await expect(F.deploy(ethers.ZeroAddress, token.target)).to.be.revertedWith("VDL: zero address");
      await expect(F.deploy(access.target, ethers.ZeroAddress)).to.be.revertedWith("VDL: zero address");
    });
    it("restricts certification and revocation to the administrator", async () => {
      const { ledger, a1, outsider, pid } = await loadFixture(deployAll);
      await expect(ledger.connect(outsider).certifyAppraiser(outsider.address)).to.be.revertedWith("VDL: caller is not admin");
      await expect(ledger.connect(outsider).revokeAppraiser(a1.address)).to.be.revertedWith("VDL: caller is not admin");
      await expect(ledger.revokeAppraiser(a1.address)).to.emit(ledger, "AppraiserRevoked");
      await expect(submit(ledger, a1, pid, 100)).to.be.revertedWith("VDL: not a certified appraiser");
    });
    it("rejects duplicate properties and separates ambiguous identifiers", async () => {
      const { ledger } = await loadFixture(deployAll);
      await expect(ledger.registerProperty("P-1", "US-CA", 34000000, -118000000)).to.be.revertedWith("VDL: property already registered");
      const x = await ledger.registerProperty.staticCall("AB", "C", 1, 1);
      const y = await ledger.registerProperty.staticCall("A", "BC", 1, 1);
      expect(x).to.not.equal(y); // abi.encode removes the packed-encoding collision
      expect(await ledger.propertyCount()).to.equal(1);
    });
    it("validates and restricts the jurisdiction rule", async () => {
      const { ledger, outsider } = await loadFixture(deployAll);
      await expect(ledger.connect(outsider).setJurisdictionRequirement("US-CA", 1)).to.be.revertedWith("VDL: caller is not admin");
      await expect(ledger.setJurisdictionRequirement("US-CA", 4)).to.be.revertedWith("VDL: invalid approach");
      await expect(ledger.setJurisdictionRequirement("US-CA", 1)).to.emit(ledger, "JurisdictionRequirementSet");
    });
  });

  describe("validity checks", () => {
    it("reverts on each invalid input", async () => {
      const { ledger, a1, outsider, pid } = await loadFixture(deployAll);
      const now = await time.latest();
      const c = ledger.connect(a1);
      await expect(submit(ledger, outsider, pid, 100)).to.be.revertedWith("VDL: not a certified appraiser");
      await expect(c.validateAndCommit(ethers.ZeroHash, 1, 1, now, "x")).to.be.revertedWith("VDL: property not registered");
      await expect(c.validateAndCommit(pid, 0, 1, now, "x")).to.be.revertedWith("VDL: valuation must be positive");
      await expect(c.validateAndCommit(pid, 1, 0, now, "x")).to.be.revertedWith("VDL: invalid approach");
      await expect(c.validateAndCommit(pid, 1, 4, now, "x")).to.be.revertedWith("VDL: invalid approach");
      await expect(c.validateAndCommit(pid, 1, 1, now + DAY, "x")).to.be.revertedWith("VDL: future inspection date");
      await expect(c.validateAndCommit(pid, 1, 1, now, "")).to.be.revertedWith("VDL: off-chain hash required");
    });
    it("bounds the valuation, so that one record cannot block a property", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      const max = await ledger.MAX_VALUATION();
      await expect(submit(ledger, a1, pid, 2n ** 255n)).to.be.revertedWith("VDL: valuation too large");
      await expect(submit(ledger, a1, pid, max + 1n)).to.be.revertedWith("VDL: valuation too large");
      await submit(ledger, a1, pid, max);
      await submit(ledger, a2, pid, 40000000); // still possible after the largest value
      await submit(ledger, a2, pid, max);
      expect(await ledger.recordCount()).to.equal(3);
    });
  });

  describe("quality score", () => {
    it("scores a first valuation by inspection recency", async () => {
      for (const [age, want] of [[0, 85], [45, 80], [120, 75]]) {
        const { ledger, a1, pid } = await loadFixture(deployAll);
        await submit(ledger, a1, pid, 100000, 1, age);
        expect(await scoreOf(ledger, 0)).to.equal(want);
      }
    });
    it("applies the deviation bands on both sides of the median", async () => {
      // recent inspection, same approach: 70 + 10 + {10, -10, -20}
      for (const [v, want] of [[125000, 90], [75000, 90], [126000, 70], [74000, 70], [151000, 60], [49000, 60]]) {
        const { ledger, a1, a2, pid } = await loadFixture(deployAll);
        await submit(ledger, a1, pid, 100000);
        await submit(ledger, a2, pid, v);
        expect(await scoreOf(ledger, 1)).to.equal(want, `value ${v}`);
      }
    });
    it("adds the diversity bonus", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      await submit(ledger, a1, pid, 100000, 1);
      await submit(ledger, a2, pid, 100000, 2);
      expect(await scoreOf(ledger, 1)).to.equal(95);
    });
    it("adds the track-record bonus after 50 submissions and caps at 100", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      for (let i = 0; i < 51; i++) {
        const id = await ledger.registerProperty.staticCall("T" + i, "US-CA", i, i);
        await ledger.registerProperty("T" + i, "US-CA", i, i);
        await submit(ledger, a1, id, 100000);
      }
      await submit(ledger, a2, pid, 100000, 1);
      await submit(ledger, a1, pid, 100000, 2);
      expect(await scoreOf(ledger, 52)).to.equal(100);
    });
    it("floor rejects only a stale and strongly deviating submission", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      await submit(ledger, a1, pid, 100000);
      await expect(submit(ledger, a2, pid, 160000, 1, 120)).to.be.revertedWith("VDL: quality below threshold");
      await submit(ledger, a2, pid, 140000, 1, 120); // 40% deviation and stale: accepted at 60
      expect(await scoreOf(ledger, 1)).to.equal(60);
    });
    it("KNOWN LIMITATION: accepts an inflated value with a claimed recent inspection", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      await submit(ledger, a1, pid, 100000, 1, 100);
      await submit(ledger, a2, pid, 124000, 1, 0); // +24%, earns the consistency bonus
      expect(await scoreOf(ledger, 1)).to.be.greaterThan(await scoreOf(ledger, 0));
    });
    it("computes odd and even medians and reverts without records", async () => {
      const { ledger, a1, a2, a3, pid } = await loadFixture(deployAll);
      await expect(ledger.getMedianValuation(pid)).to.be.revertedWith("VDL: no valuations");
      await submit(ledger, a1, pid, 120000);
      await submit(ledger, a2, pid, 100000);
      expect(await ledger.getMedianValuation(pid)).to.equal(110000);
      await submit(ledger, a3, pid, 104000);
      expect(await ledger.getMedianValuation(pid)).to.equal(104000);
      expect(await ledger.getPropertyValuationCount(pid)).to.equal(3);
      expect((await ledger.getPropertyValuationIds(pid)).map(Number)).to.deep.equal([0, 1, 2]);
    });
  });

  describe("compliance and reward", () => {
    it("flags, but does not reject, a violating approach", async () => {
      const { ledger, a1, a2, pid } = await loadFixture(deployAll);
      await ledger.setJurisdictionRequirement("US-CA", 1);
      await expect(submit(ledger, a1, pid, 100, 2)).to.emit(ledger, "ComplianceVerified").withArgs(0, false);
      await expect(submit(ledger, a2, pid, 100, 1)).to.emit(ledger, "ComplianceVerified").withArgs(1, true);
    });
    it("mints 10 x score / 100 tokens", async () => {
      const { ledger, token, a1, pid } = await loadFixture(deployAll);
      await submit(ledger, a1, pid, 100000);
      expect(await token.balanceOf(a1.address)).to.equal((85n * E18) / 10n);
    });
  });

  describe("paid access", () => {
    async function withRecord() {
      const f = await deployAll();
      await submit(f.ledger, f.a1, f.pid, 100000);
      for (const p of [f.lender, f.regulator, f.analyst]) {
        await f.token.mint(p.address, 100n * E18);
        await f.token.connect(p).approve(f.ledger.target, 100n * E18);
      }
      return f;
    }
    it("prices access by age and score", async () => {
      const { ledger, lender, a2, pid } = await loadFixture(withRecord);
      await submit(ledger, a2, pid, 100000, 2); // score 95
      const want = [[0, 7.5, 9], [40, 6.25, 7.5], [100, 5, 6]];
      const t0 = await time.latest();
      for (const [d, lo, hi] of want) {
        if (d) await time.increaseTo(t0 + d * DAY);
        await expect(ledger.connect(lender).grantAccess(0)).to.emit(ledger, "ValuationAccessGranted").withArgs(0, lender.address, ethers.parseEther(String(lo)));
        await expect(ledger.connect(lender).grantAccess(1)).to.emit(ledger, "ValuationAccessGranted").withArgs(1, lender.address, ethers.parseEther(String(hi)));
      }
    });
    it("pays the contributor", async () => {
      const { ledger, token, lender, a1 } = await loadFixture(withRecord);
      const fee = ethers.parseEther("7.5");
      await expect(ledger.connect(lender).grantAccess(0)).to.changeTokenBalances(token, [lender, a1], [-fee, fee]);
    });
    it("rejects unknown records, outsiders and unfunded requesters", async () => {
      const { ledger, lender, outsider, token } = await loadFixture(withRecord);
      await expect(ledger.connect(lender).grantAccess(9)).to.be.revertedWith("VDL: record not found");
      await expect(ledger.connect(outsider).grantAccess(0)).to.be.revertedWith("VDL: access denied by ABAC policy");
      await token.connect(lender).approve(ledger.target, 0);
      await expect(ledger.connect(lender).grantAccess(0)).to.be.revertedWith("Token: insufficient allowance");
    });
    it("enforces the record policy", async () => {
      const { ledger, access, lender, analyst, regulator } = await loadFixture(withRecord);
      await access.setAccessPolicy(0, 1, [2], ["US-CA"], true);
      await expect(ledger.connect(analyst).grantAccess(0)).to.be.revertedWith("VDL: access denied by ABAC policy");
      await ledger.connect(lender).grantAccess(0);
      await ledger.connect(regulator).grantAccess(0);
    });
  });

  describe("prediction provenance", () => {
    it("anchors a valid prediction and rejects invalid ones", async () => {
      const { ledger, pid, outsider } = await loadFixture(deployAll);
      await expect(ledger.anchorAIPrediction(pid, 100, 90, 110, "v1", [0, 1])).to.emit(ledger, "AIPredictionAnchored");
      const p = await ledger.aiPredictions(0);
      expect(p.inputDataHash).to.equal(ethers.solidityPackedKeccak256(["uint256[]"], [[0, 1]]));
      await expect(ledger.anchorAIPrediction(ethers.ZeroHash, 1, 1, 1, "v", [])).to.be.revertedWith("VDL: property not registered");
      await expect(ledger.anchorAIPrediction(pid, 80, 90, 110, "v1", [])).to.be.revertedWith("VDL: invalid confidence interval");
      await expect(ledger.anchorAIPrediction(pid, 120, 90, 110, "v1", [])).to.be.revertedWith("VDL: invalid confidence interval");
      await expect(ledger.connect(outsider).anchorAIPrediction(pid, 100, 90, 110, "v1", [])).to.be.revertedWith("VDL: caller is not admin");
    });
  });

  describe("reentrancy guard", () => {
    async function attacked() {
      const [admin] = await ethers.getSigners();
      const access = await (await ethers.getContractFactory("VDLAccessControl")).deploy();
      const evil = await (await ethers.getContractFactory("ReentrantToken")).deploy();
      const ledger = await (await ethers.getContractFactory("ValuationDataLedger")).deploy(access.target, evil.target);
      const pid = await ledger.registerProperty.staticCall("P", "J", 1, 1);
      await ledger.registerProperty("P", "J", 1, 1);
      await ledger.certifyAppraiser(admin.address);
      await ledger.certifyAppraiser(evil.target); // worst case: the token is itself certified
      await access.registerParticipant(admin.address, 2, "B", []);
      await access.registerParticipant(evil.target, 2, "E", []);
      return { admin, evil, ledger, pid };
    }
    it("blocks re-entry through mint during validateAndCommit", async () => {
      const { admin, evil, ledger, pid } = await loadFixture(attacked);
      await evil.configure(ledger.target, pid, 1);
      await expect(submit(ledger, admin, pid, 100)).to.be.revertedWith("ReentrancyGuard: reentrant call");
      expect(await ledger.recordCount()).to.equal(0);
    });
    it("blocks re-entry through transferFrom during grantAccess", async () => {
      const { admin, evil, ledger, pid } = await loadFixture(attacked);
      await submit(ledger, admin, pid, 100);
      await evil.configure(ledger.target, pid, 2);
      await expect(ledger.grantAccess(0)).to.be.revertedWith("ReentrancyGuard: reentrant call");
    });
    it("reverts when the token reports a failed transfer", async () => {
      const { admin, evil, ledger, pid } = await loadFixture(attacked);
      await submit(ledger, admin, pid, 100);
      await evil.configure(ledger.target, pid, 3);
      await expect(ledger.grantAccess(0)).to.be.revertedWith("VDL: token transfer failed");
    });
  });
});
