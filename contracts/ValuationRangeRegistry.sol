// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "./ValuationDataLedger.sol";

interface IRangeVerifier {
    function verifyProof(
        uint256[2] calldata a,
        uint256[2][2] calldata b,
        uint256[2] calldata c,
        uint256[4] calldata pubSignals
    ) external view returns (bool);
}

/**
 * @title ValuationRangeRegistry
 * @notice Records zero-knowledge attestations that a committed valuation lies within
 *         a band around the median of the prior valuations of a property.
 * @dev The bounds are derived on-chain, and the proof is bound to the sender, the
 *      property and the band. The value itself is never sent to the chain. An
 *      attestation is separate from validateAndCommit: it creates no valuation
 *      record, receives no quality score and earns no reward.
 */
contract ValuationRangeRegistry {
    struct Attestation {
        address appraiser;
        bytes32 propertyId;
        uint256 commitment; // Poseidon(value, salt)
        uint256 lower;
        uint256 upper;
        uint256 attestedAt;
    }

    uint256 public constant MAX_BAND = 50;

    ValuationDataLedger public immutable ledger;
    IRangeVerifier public immutable verifier;

    uint256 public attestationCount;
    mapping(uint256 => Attestation) public attestations;
    mapping(uint256 => bool) public commitmentUsed;

    event RangeAttested(
        uint256 indexed attestationId, bytes32 indexed propertyId, address indexed appraiser, uint256 lower, uint256 upper
    );

    constructor(address _ledger, address _verifier) {
        require(_ledger != address(0) && _verifier != address(0), "Range: zero address");
        ledger = ValuationDataLedger(_ledger);
        verifier = IRangeVerifier(_verifier);
    }

    /// @notice Public bounds for a property: the prior median plus or minus `_bandPct` percent
    function bounds(bytes32 _propertyId, uint256 _bandPct) public view returns (uint256 lower, uint256 upper) {
        require(_bandPct >= 1 && _bandPct <= MAX_BAND, "Range: invalid band");
        uint256 median = ledger.getMedianValuation(_propertyId);
        lower = (median * (100 - _bandPct) + 99) / 100;
        upper = (median * (100 + _bandPct)) / 100;
        // The ledger caps valuations at 1e15, therefore upper <= 1.5e15 < 2^64 as the circuit requires.
    }

    /// @notice Public input that binds a proof to its sender, property, band, chain and registry
    function contextOf(address _appraiser, bytes32 _propertyId, uint256 _bandPct) public view returns (uint256) {
        return uint256(keccak256(abi.encode(_appraiser, _propertyId, _bandPct, block.chainid, address(this)))) >> 8;
    }

    function attestRange(
        bytes32 _propertyId,
        uint256 _bandPct,
        uint256 _commitment,
        uint256[2] calldata _a,
        uint256[2][2] calldata _b,
        uint256[2] calldata _c
    ) external returns (uint256) {
        require(ledger.certifiedAppraisers(msg.sender), "Range: not a certified appraiser");
        require(!commitmentUsed[_commitment], "Range: commitment already used");
        (uint256 lower, uint256 upper) = bounds(_propertyId, _bandPct);
        uint256[4] memory pub = [_commitment, lower, upper, contextOf(msg.sender, _propertyId, _bandPct)];
        require(verifier.verifyProof(_a, _b, _c, pub), "Range: invalid proof");

        commitmentUsed[_commitment] = true;
        uint256 id = attestationCount++;
        attestations[id] = Attestation(msg.sender, _propertyId, _commitment, lower, upper, block.timestamp);
        emit RangeAttested(id, _propertyId, msg.sender, lower, upper);
        return id;
    }
}
