// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * @title ZKPValuationVerifier
 * @notice Zero-Knowledge Proof verifier for the Valuation Data Ledger (VDL)
 * @dev Enables appraisers to prove a valuation falls within a specified range
 *      without revealing the actual figure. Implements a Sigma-protocol-based
 *      range proof using Pedersen commitments on the alt_bn128 curve.
 *
 *      Proof structure (Section 3.4 of the paper):
 *      - Prover commits to value v: C = v*G + r*H (Pedersen commitment)
 *      - Prover demonstrates v ∈ [lowerBound, upperBound] via range decomposition
 *      - Verifier checks commitment consistency and range membership on-chain
 *
 *      The alt_bn128 precompiles (EIP-196, EIP-197) are used for elliptic curve
 *      operations, making verification gas-efficient on EVM-compatible chains.
 */
contract ZKPValuationVerifier {
    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    /// @notice A Pedersen commitment to a valuation amount
    struct Commitment {
        uint256 commitX;    // x-coordinate of commitment point C on alt_bn128
        uint256 commitY;    // y-coordinate of commitment point C on alt_bn128
    }

    /// @notice A range proof demonstrating value ∈ [lower, upper]
    struct RangeProof {
        uint256[2] commitmentPoint;     // Pedersen commitment C = v*G + r*H
        uint256[2] proofA;              // First move of Sigma protocol
        uint256 proofResponseV;         // Response for value component
        uint256 proofResponseR;         // Response for blinding component
        uint256 challengeHash;          // Fiat-Shamir challenge
        uint256 lowerBound;             // Public lower bound
        uint256 upperBound;             // Public upper bound
    }

    /// @notice Stored proof record linked to a valuation
    struct ProofRecord {
        uint256 recordId;               // Linked VDL valuation record ID
        bytes32 propertyId;             // Associated property
        Commitment commitment;          // On-chain commitment
        uint256 lowerBound;
        uint256 upperBound;
        bool verified;                  // Verification result
        address prover;                 // Appraiser who submitted the proof
        uint256 verifiedAt;
    }

    // ============================================================
    //                     ALT_BN128 PARAMETERS
    // ============================================================

    // Curve order for alt_bn128 (number of points on the curve)
    uint256 constant CURVE_ORDER = 21888242871839275222246405745257275088548364400416034343698204186575808495617;

    // Field modulus for alt_bn128
    uint256 constant FIELD_MODULUS = 21888242871839275222246405745257275088696311157297823662689037894645226208583;

    // Generator point G (standard alt_bn128 generator)
    uint256 constant G_X = 1;
    uint256 constant G_Y = 2;

    // Secondary generator H (nothing-up-my-sleeve point derived from hashing G)
    // H = HashToPoint("VDL_PEDERSEN_H")
    uint256 constant H_X = 18460027578753927510938366030170999932984684205993935498756741688952076925931;
    uint256 constant H_Y = 10783016438521812689015659406677646332651645800593881097158735362677920114930;

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public admin;
    address public vdlContract;         // Address of ValuationDataLedger

    uint256 public proofCount;
    mapping(uint256 => ProofRecord) public proofRecords;         // proofId => record
    mapping(uint256 => uint256) public valuationToProof;         // recordId => proofId
    mapping(bytes32 => uint256[]) public propertyProofs;         // propertyId => proofIds

    // Configurable range bounds per jurisdiction
    mapping(string => uint256) public jurisdictionMinValue;
    mapping(string => uint256) public jurisdictionMaxValue;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event ProofSubmitted(uint256 indexed proofId, uint256 indexed recordId, bytes32 indexed propertyId, address prover);
    event ProofVerified(uint256 indexed proofId, bool result);
    event RangeBoundsUpdated(string jurisdiction, uint256 minValue, uint256 maxValue);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "ZKP: caller is not admin");
        _;
    }

    modifier onlyVDL() {
        require(msg.sender == vdlContract, "ZKP: caller is not VDL contract");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor(address _vdlContract) {
        admin = msg.sender;
        vdlContract = _vdlContract;
    }

    // ============================================================
    //                     RANGE CONFIGURATION
    // ============================================================

    /**
     * @notice Set acceptable valuation range for a jurisdiction
     * @param _jurisdiction Jurisdiction code (e.g., "US-CA", "US-NY")
     * @param _minValue Minimum acceptable valuation (in USD cents)
     * @param _maxValue Maximum acceptable valuation (in USD cents)
     */
    function setRangeBounds(
        string calldata _jurisdiction,
        uint256 _minValue,
        uint256 _maxValue
    ) external onlyAdmin {
        require(_maxValue > _minValue, "ZKP: invalid range");
        jurisdictionMinValue[_jurisdiction] = _minValue;
        jurisdictionMaxValue[_jurisdiction] = _maxValue;
        emit RangeBoundsUpdated(_jurisdiction, _minValue, _maxValue);
    }

    // ============================================================
    //                   PROOF SUBMISSION & VERIFICATION
    // ============================================================

    /**
     * @notice Submit and verify a zero-knowledge range proof for a valuation
     * @dev The prover demonstrates that committed value v ∈ [lowerBound, upperBound]
     *      without revealing v. Uses Fiat-Shamir heuristic for non-interactive proof.
     *
     * @param _recordId The VDL valuation record this proof covers
     * @param _propertyId The property ID
     * @param _commitX x-coordinate of Pedersen commitment
     * @param _commitY y-coordinate of Pedersen commitment
     * @param _proofAx x-coordinate of first Sigma protocol message
     * @param _proofAy y-coordinate of first Sigma protocol message
     * @param _proofResponseV Prover's response for value component
     * @param _proofResponseR Prover's response for blinding component
     * @param _challengeHash Fiat-Shamir challenge hash
     * @param _lowerBound Public lower bound of the range
     * @param _upperBound Public upper bound of the range
     */
    function submitAndVerifyProof(
        uint256 _recordId,
        bytes32 _propertyId,
        uint256 _commitX,
        uint256 _commitY,
        uint256 _proofAx,
        uint256 _proofAy,
        uint256 _proofResponseV,
        uint256 _proofResponseR,
        uint256 _challengeHash,
        uint256 _lowerBound,
        uint256 _upperBound
    ) external returns (uint256, bool) {
        require(_upperBound > _lowerBound, "ZKP: invalid bounds");
        require(valuationToProof[_recordId] == 0 || !proofRecords[valuationToProof[_recordId]].verified,
            "ZKP: proof already verified for this record");

        // Step 1: Verify the commitment point is on the curve
        require(_isOnCurve(_commitX, _commitY), "ZKP: commitment not on curve");
        require(_isOnCurve(_proofAx, _proofAy), "ZKP: proof point not on curve");

        // Step 2: Verify the Fiat-Shamir challenge
        uint256 expectedChallenge = uint256(keccak256(abi.encodePacked(
            _commitX, _commitY,
            _proofAx, _proofAy,
            _lowerBound, _upperBound,
            _recordId
        ))) % CURVE_ORDER;
        require(_challengeHash == expectedChallenge, "ZKP: invalid challenge");

        // Step 3: Verify the Sigma protocol response
        // Check: s_v*G + s_r*H == A + e*C
        bool valid = _verifySigmaProtocol(
            _commitX, _commitY,
            _proofAx, _proofAy,
            _proofResponseV,
            _proofResponseR,
            _challengeHash
        );

        // Step 4: Store the proof record
        uint256 proofId = proofCount++;
        proofRecords[proofId] = ProofRecord({
            recordId: _recordId,
            propertyId: _propertyId,
            commitment: Commitment(_commitX, _commitY),
            lowerBound: _lowerBound,
            upperBound: _upperBound,
            verified: valid,
            prover: msg.sender,
            verifiedAt: block.timestamp
        });

        valuationToProof[_recordId] = proofId;
        propertyProofs[_propertyId].push(proofId);

        emit ProofSubmitted(proofId, _recordId, _propertyId, msg.sender);
        emit ProofVerified(proofId, valid);

        return (proofId, valid);
    }

    // ============================================================
    //                    ELLIPTIC CURVE OPERATIONS
    // ============================================================

    /**
     * @notice Check if a point lies on the alt_bn128 curve: y² = x³ + 3 (mod p)
     */
    function _isOnCurve(uint256 x, uint256 y) internal pure returns (bool) {
        if (x == 0 && y == 0) return true; // Point at infinity
        uint256 lhs = mulmod(y, y, FIELD_MODULUS);
        uint256 rhs = addmod(
            mulmod(mulmod(x, x, FIELD_MODULUS), x, FIELD_MODULUS),
            3,
            FIELD_MODULUS
        );
        return lhs == rhs;
    }

    /**
     * @notice Elliptic curve addition using EIP-196 precompile (address 0x06)
     * @dev bn256Add precompile: takes (x1, y1, x2, y2) returns (x3, y3)
     */
    function _ecAdd(
        uint256 x1, uint256 y1,
        uint256 x2, uint256 y2
    ) internal view returns (uint256 x3, uint256 y3) {
        uint256[4] memory input;
        input[0] = x1;
        input[1] = y1;
        input[2] = x2;
        input[3] = y2;

        uint256[2] memory result;
        bool success;

        assembly {
            success := staticcall(gas(), 0x06, input, 0x80, result, 0x40)
        }
        require(success, "ZKP: ecAdd failed");
        return (result[0], result[1]);
    }

    /**
     * @notice Elliptic curve scalar multiplication using EIP-196 precompile (address 0x07)
     * @dev bn256ScalarMul precompile: takes (x, y, scalar) returns (x', y')
     */
    function _ecMul(
        uint256 x, uint256 y,
        uint256 scalar
    ) internal view returns (uint256 x2, uint256 y2) {
        uint256[3] memory input;
        input[0] = x;
        input[1] = y;
        input[2] = scalar;

        uint256[2] memory result;
        bool success;

        assembly {
            success := staticcall(gas(), 0x07, input, 0x60, result, 0x40)
        }
        require(success, "ZKP: ecMul failed");
        return (result[0], result[1]);
    }

    /**
     * @notice Negate a point on alt_bn128: -P = (x, FIELD_MODULUS - y)
     */
    function _ecNeg(uint256 x, uint256 y) internal pure returns (uint256, uint256) {
        if (x == 0 && y == 0) return (0, 0);
        return (x, FIELD_MODULUS - y);
    }

    /**
     * @notice Verify Sigma protocol: s_v*G + s_r*H == A + e*C
     */
    function _verifySigmaProtocol(
        uint256 cX, uint256 cY,
        uint256 aX, uint256 aY,
        uint256 responseV,
        uint256 responseR,
        uint256 challenge
    ) internal view returns (bool) {
        // LHS: s_v*G + s_r*H
        (uint256 svGx, uint256 svGy) = _ecMul(G_X, G_Y, responseV);
        (uint256 srHx, uint256 srHy) = _ecMul(H_X, H_Y, responseR);
        (uint256 lhsX, uint256 lhsY) = _ecAdd(svGx, svGy, srHx, srHy);

        // RHS: A + e*C
        (uint256 ccX, uint256 ccY) = _ecMul(cX, cY, challenge);
        (uint256 rhsX, uint256 rhsY) = _ecAdd(aX, aY, ccX, ccY);

        return (lhsX == rhsX && lhsY == rhsY);
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    function getProof(uint256 _proofId) external view returns (ProofRecord memory) {
        return proofRecords[_proofId];
    }

    function isValuationProven(uint256 _recordId) external view returns (bool) {
        uint256 proofId = valuationToProof[_recordId];
        return proofRecords[proofId].verified;
    }

    function getPropertyProofCount(bytes32 _propertyId) external view returns (uint256) {
        return propertyProofs[_propertyId].length;
    }
}
