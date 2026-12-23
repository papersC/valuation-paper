pragma circom 2.1.6;

include "circomlib/circuits/bitify.circom";
include "circomlib/circuits/comparators.circom";
include "circomlib/circuits/poseidon.circom";

// Proves knowledge of (value, salt) such that
//   commitment = Poseidon(value, salt)   and   lower <= value <= upper.
// `context` binds the proof to one appraiser, property and band (anti-replay).
// The verifying contract guarantees that lower and upper are below 2^n.
template ValuationRange(n) {
    signal input value;
    signal input salt;
    signal input commitment;
    signal input lower;
    signal input upper;
    signal input context;

    component bits = Num2Bits(n);
    bits.in <== value;

    component h = Poseidon(2);
    h.inputs[0] <== value;
    h.inputs[1] <== salt;
    commitment === h.out;

    component ge = GreaterEqThan(n);
    ge.in[0] <== value;
    ge.in[1] <== lower;
    ge.out === 1;

    component le = LessEqThan(n);
    le.in[0] <== value;
    le.in[1] <== upper;
    le.out === 1;

    signal contextSquare;
    contextSquare <== context * context;
}

component main {public [commitment, lower, upper, context]} = ValuationRange(64);
