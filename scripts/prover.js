// Off-chain prover for circuits/valuation_range.circom
const path = require("path");
const snarkjs = require("snarkjs");
const Z = path.join(__dirname, "..", "build", "zk");
let poseidon;
async function commit(value, salt) {
  poseidon ??= await require("circomlibjs").buildPoseidon();
  return poseidon.F.toObject(poseidon([BigInt(value), BigInt(salt)]));
}
async function prove({ value, salt, lower, upper, context, commitment }) {
  commitment ??= await commit(value, salt);
  const { proof, publicSignals } = await snarkjs.groth16.fullProve(
    { value, salt, lower, upper, context, commitment }, path.join(Z, "valuation_range_js/valuation_range.wasm"), path.join(Z, "final.zkey"));
  const [a, b, c] = JSON.parse("[" + (await snarkjs.groth16.exportSolidityCallData(proof, publicSignals)) + "]");
  return { a, b, c, commitment, proof, publicSignals };
}
module.exports = { commit, prove };
