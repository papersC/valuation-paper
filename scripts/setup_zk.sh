#!/usr/bin/env bash
# Compiles the range circuit and runs a LOCAL, single-party Groth16 setup.
# This setup is for the prototype only. Production needs a multi-party ceremony.
set -euo pipefail
cd "$(dirname "$0")/.."; mkdir -p build/zk; Z=build/zk
CIRCOM="${CIRCOM:-circom}"; S="node node_modules/snarkjs/build/cli.cjs"
rnd() { head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
"$CIRCOM" circuits/valuation_range.circom --r1cs --wasm -l node_modules -o $Z
$S powersoftau new bn128 11 $Z/p0.ptau
$S powersoftau contribute $Z/p0.ptau $Z/p1.ptau --name=local -e="$(rnd)"
$S powersoftau prepare phase2 $Z/p1.ptau $Z/pf.ptau
$S groth16 setup $Z/valuation_range.r1cs $Z/pf.ptau $Z/z0.zkey
$S zkey contribute $Z/z0.zkey $Z/final.zkey --name=local -e="$(rnd)"
$S zkey verify $Z/valuation_range.r1cs $Z/pf.ptau $Z/final.zkey
$S zkey export verificationkey $Z/final.zkey $Z/vkey.json
$S zkey export solidityverifier $Z/final.zkey contracts/RangeVerifier.sol
sed -i 's/pragma solidity .*/pragma solidity ^0.8.19;/' contracts/RangeVerifier.sol
