const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-network-helpers");
const { deployAll, submit } = require("./helpers");
const { prove } = require("../scripts/prover");
const SALT = 123456789012345678901234567890n;

async function withRange() {
  const f = await deployAll();
  const verifier = await (await ethers.getContractFactory("Groth16Verifier")).deploy();
  const reg = await (await ethers.getContractFactory("ValuationRangeRegistry")).deploy(f.ledger.target, verifier.target);
  await submit(f.ledger, f.a1, f.pid, 40000000); // USD 400,000 in cents
  return { ...f, reg, verifier };
}
async function make(f, value, band = 10, who = f.a2, salt = SALT) {
  const [lower, upper] = await f.reg.bounds(f.pid, band);
  return prove({ value, salt, lower, upper, context: await f.reg.contextOf(who.address, f.pid, band) });
}

describe("ValuationRangeRegistry", () => {
  after(async () => { if (globalThis.curve_bn128) await globalThis.curve_bn128.terminate(); });
  it("accepts proofs inside the band, including both bounds", async () => {
    const f = await loadFixture(withRange);
    let i = 0n;
    for (const v of [36000000n, 41234567n, 44000000n]) {
      const p = await make(f, v, 10, f.a2, SALT + i++);
      await expect(f.reg.connect(f.a2).attestRange(f.pid, 10, p.commitment, p.a, p.b, p.c)).to.emit(f.reg, "RangeAttested");
    }
    const at = await f.reg.attestations(0);
    expect([at.lower, at.upper]).to.deep.equal([36000000n, 44000000n]);
  });
  it("cannot prove a value outside the band", async () => {
    const f = await loadFixture(withRange);
    for (const v of [35999999n, 44000001n]) {
      let failed = false;
      try { await make(f, v); } catch { failed = true; }
      expect(failed).to.equal(true);
    }
  });
  it("rejects replay by another appraiser, another band and a used commitment", async () => {
    const f = await loadFixture(withRange);
    const p = await make(f, 41000000n);
    const send = (w, b) => f.reg.connect(w).attestRange(f.pid, b, p.commitment, p.a, p.b, p.c);
    await expect(send(f.a3, 10)).to.be.revertedWith("Range: invalid proof");
    await expect(send(f.a2, 11)).to.be.revertedWith("Range: invalid proof");
    await send(f.a2, 10);
    await expect(send(f.a2, 10)).to.be.revertedWith("Range: commitment already used");
  });
  it("rejects a swapped commitment and a changed reference", async () => {
    const f = await loadFixture(withRange);
    const p = await make(f, 41000000n);
    await expect(f.reg.connect(f.a2).attestRange(f.pid, 10, p.commitment + 1n, p.a, p.b, p.c)).to.be.revertedWith("Range: invalid proof");
    await submit(f.ledger, f.a3, f.pid, 48000000);
    await expect(f.reg.connect(f.a2).attestRange(f.pid, 10, p.commitment, p.a, p.b, p.c)).to.be.revertedWith("Range: invalid proof");
  });
  it("validates callers, bands and addresses", async () => {
    const f = await loadFixture(withRange);
    const z = [0, 0], zz = [[0, 0], [0, 0]];
    await expect(f.reg.connect(f.outsider).attestRange(f.pid, 10, 1, z, zz, z)).to.be.revertedWith("Range: not a certified appraiser");
    await expect(f.reg.bounds(f.pid, 0)).to.be.revertedWith("Range: invalid band");
    await expect(f.reg.bounds(f.pid, 51)).to.be.revertedWith("Range: invalid band");
    const F = await ethers.getContractFactory("ValuationRangeRegistry");
    await expect(F.deploy(ethers.ZeroAddress, f.verifier.target)).to.be.revertedWith("Range: zero address");
    await expect(F.deploy(f.ledger.target, ethers.ZeroAddress)).to.be.revertedWith("Range: zero address");
    const max = await f.ledger.MAX_VALUATION();
    expect((max * 150n) / 100n).to.be.lessThan(2n ** 64n); // bounds always fit the 64-bit circuit
  });
});
