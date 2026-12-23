// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/security/ReentrancyGuard.sol";
import "./AccessControl.sol";
import "./IncentiveToken.sol";

/**
 * @title ValuationDataLedger (VDL)
 * @notice Core contract for the blockchain-based property valuation data sharing framework.
 * @dev Implements data submission with quality validation, compliance verification,
 *      attribute-based access control, and token-based incentive distribution.
 *
 *      Role of the quality score: the score RANKS accepted records. It does not
 *      decide whether a valuation is accurate. Acceptance is decided by the
 *      validity checks and by a plausibility floor (MIN_QUALITY_SCORE), which
 *      only rejects a submission that deviates by more than 50% from the prior
 *      median and carries no recent inspection. The floor is not a fraud filter.
 */
contract ValuationDataLedger is ReentrancyGuard {
    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    /// @notice Represents a unique property on the ledger
    struct Property {
        bytes32 propertyId;          // keccak256(abi.encode(lat, lon, parcelId, jurisdictionCode))
        string parcelIdentifier;
        string jurisdictionCode;
        int256 latitude;             // scaled by 1e6
        int256 longitude;            // scaled by 1e6
        address registeredBy;
        uint256 registeredAt;
        bool exists;
    }

    /// @notice A single valuation record linked to a property
    struct ValuationRecord {
        uint256 recordId;
        bytes32 propertyId;
        address appraiser;
        uint256 valuationAmount;     // in wei-equivalent (USD cents)
        uint8 valuationApproach;     // 1=Sales Comparison, 2=Cost, 3=Income
        uint256 inspectionDate;
        string offChainHash;         // IPFS CID of full appraisal document
        uint8 qualityScore;          // 0-100, assigned by validation logic
        bool complianceVerified;
        uint256 submittedAt;
        bool exists;
    }

    /// @notice Metadata for AI-generated valuations anchored on-chain
    struct AIPrediction {
        uint256 predictionId;
        bytes32 propertyId;
        uint256 estimatedValue;
        uint256 confidenceLower;
        uint256 confidenceUpper;
        string modelVersion;
        bytes32 inputDataHash;       // hash of input record IDs
        uint256 timestamp;
    }

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public immutable admin;
    VDLAccessControl public immutable accessControl;
    VDLIncentiveToken public immutable incentiveToken;

    uint256 public recordCount;
    uint256 public predictionCount;
    uint256 public propertyCount;

    // Plausibility floor and deviation band (see the contract-level note)
    uint8 public constant MIN_QUALITY_SCORE = 60;
    // Upper bound on a valuation (10 trillion USD in cents). Without it, one absurd first
    // record would make the deviation arithmetic of every later submission overflow.
    uint256 public constant MAX_VALUATION = 1e15;
    uint256 public constant MAX_VALUATION_DEVIATION = 50; // 50% max deviation from median

    mapping(bytes32 => Property) public properties;
    mapping(uint256 => ValuationRecord) public valuationRecords;
    mapping(bytes32 => uint256[]) public propertyValuations; // propertyId => recordIds
    mapping(uint256 => AIPrediction) public aiPredictions;
    mapping(address => bool) public certifiedAppraisers;
    mapping(address => uint256) public appraiserSubmissionCount;

    // Compliance: jurisdiction => required valuation approach
    mapping(string => uint8) public jurisdictionRequirements;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event PropertyRegistered(bytes32 indexed propertyId, address indexed registeredBy);
    event ValuationSubmitted(uint256 indexed recordId, bytes32 indexed propertyId, address indexed appraiser, uint256 valuationAmount);
    event ValuationAccessGranted(uint256 indexed recordId, address indexed requester, uint256 tokenCost);
    event ComplianceVerified(uint256 indexed recordId, bool passed);
    event AIPredictionAnchored(uint256 indexed predictionId, bytes32 indexed propertyId, uint256 estimatedValue);
    event AppraiserCertified(address indexed appraiser);
    event AppraiserRevoked(address indexed appraiser);
    event JurisdictionRequirementSet(string jurisdiction, uint8 requiredApproach);
    event QualityScoreAssigned(uint256 indexed recordId, uint8 score);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "VDL: caller is not admin");
        _;
    }

    modifier onlyCertifiedAppraiser() {
        require(certifiedAppraisers[msg.sender], "VDL: not a certified appraiser");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor(address _accessControl, address _incentiveToken) {
        require(_accessControl != address(0) && _incentiveToken != address(0), "VDL: zero address");
        admin = msg.sender;
        accessControl = VDLAccessControl(_accessControl);
        incentiveToken = VDLIncentiveToken(_incentiveToken);
    }

    // ============================================================
    //                   APPRAISER MANAGEMENT
    // ============================================================

    function certifyAppraiser(address _appraiser) external onlyAdmin {
        certifiedAppraisers[_appraiser] = true;
        emit AppraiserCertified(_appraiser);
    }

    function revokeAppraiser(address _appraiser) external onlyAdmin {
        certifiedAppraisers[_appraiser] = false;
        emit AppraiserRevoked(_appraiser);
    }

    // ============================================================
    //                   PROPERTY REGISTRATION
    // ============================================================

    function registerProperty(
        string calldata _parcelId,
        string calldata _jurisdictionCode,
        int256 _latitude,
        int256 _longitude
    ) external returns (bytes32) {
        bytes32 propertyId = keccak256(abi.encode(_latitude, _longitude, _parcelId, _jurisdictionCode));
        require(!properties[propertyId].exists, "VDL: property already registered");

        properties[propertyId] = Property({
            propertyId: propertyId,
            parcelIdentifier: _parcelId,
            jurisdictionCode: _jurisdictionCode,
            latitude: _latitude,
            longitude: _longitude,
            registeredBy: msg.sender,
            registeredAt: block.timestamp,
            exists: true
        });

        propertyCount++;
        emit PropertyRegistered(propertyId, msg.sender);
        return propertyId;
    }

    // ============================================================
    //              DATA SUBMISSION WITH VALIDATION
    // ============================================================

    /**
     * @notice Submit a valuation record with automatic quality validation
     * @dev Implements the Data Submission Contract functionality from the VDL framework
     */
    function validateAndCommit(
        bytes32 _propertyId,
        uint256 _valuationAmount,
        uint8 _valuationApproach,
        uint256 _inspectionDate,
        string calldata _offChainHash
    ) external onlyCertifiedAppraiser nonReentrant returns (uint256) {
        require(properties[_propertyId].exists, "VDL: property not registered");
        require(_valuationAmount > 0, "VDL: valuation must be positive");
        require(_valuationAmount <= MAX_VALUATION, "VDL: valuation too large");
        require(_valuationApproach >= 1 && _valuationApproach <= 3, "VDL: invalid approach");
        require(_inspectionDate <= block.timestamp, "VDL: future inspection date");
        require(bytes(_offChainHash).length > 0, "VDL: off-chain hash required");

        // Quality scoring based on completeness and consistency
        uint8 qualityScore = _calculateQualityScore(
            _propertyId, _valuationAmount, _valuationApproach, _inspectionDate
        );
        require(qualityScore >= MIN_QUALITY_SCORE, "VDL: quality below threshold");

        // Compliance verification
        bool compliant = _verifyCompliance(_propertyId, _valuationApproach);

        uint256 recordId = recordCount++;
        valuationRecords[recordId] = ValuationRecord({
            recordId: recordId,
            propertyId: _propertyId,
            appraiser: msg.sender,
            valuationAmount: _valuationAmount,
            valuationApproach: _valuationApproach,
            inspectionDate: _inspectionDate,
            offChainHash: _offChainHash,
            qualityScore: qualityScore,
            complianceVerified: compliant,
            submittedAt: block.timestamp,
            exists: true
        });

        propertyValuations[_propertyId].push(recordId);
        appraiserSubmissionCount[msg.sender]++;

        // Reward contributor with tokens
        uint256 reward = _calculateReward(qualityScore);
        incentiveToken.mint(msg.sender, reward);

        emit ValuationSubmitted(recordId, _propertyId, msg.sender, _valuationAmount);
        emit QualityScoreAssigned(recordId, qualityScore);
        emit ComplianceVerified(recordId, compliant);

        return recordId;
    }

    // ============================================================
    //                      ACCESS CONTROL
    // ============================================================

    /**
     * @notice Request access to a valuation record (ABAC-based)
     * @dev Implements the Access Control Contract with token payment
     */
    function grantAccess(uint256 _recordId) external nonReentrant returns (bool) {
        require(valuationRecords[_recordId].exists, "VDL: record not found");

        // Check ABAC permissions
        require(
            accessControl.checkAccess(msg.sender, _recordId),
            "VDL: access denied by ABAC policy"
        );

        // Calculate access cost based on data recency and quality
        uint256 cost = _calculateAccessCost(_recordId);

        // Transfer tokens from requester to data contributor
        address contributor = valuationRecords[_recordId].appraiser;
        require(
            incentiveToken.transferFrom(msg.sender, contributor, cost),
            "VDL: token transfer failed"
        );

        emit ValuationAccessGranted(_recordId, msg.sender, cost);
        return true;
    }

    // ============================================================
    //                   AI PREDICTION PROVENANCE
    // ============================================================

    /**
     * @notice Anchor an AI-generated valuation prediction on-chain
     * @dev Creates an auditable link between AI output and input data
     */
    function anchorAIPrediction(
        bytes32 _propertyId,
        uint256 _estimatedValue,
        uint256 _confidenceLower,
        uint256 _confidenceUpper,
        string calldata _modelVersion,
        uint256[] calldata _inputRecordIds
    ) external onlyAdmin returns (uint256) {
        require(properties[_propertyId].exists, "VDL: property not registered");
        require(_confidenceLower <= _estimatedValue, "VDL: invalid confidence interval");
        require(_estimatedValue <= _confidenceUpper, "VDL: invalid confidence interval");

        bytes32 inputHash = keccak256(abi.encodePacked(_inputRecordIds));

        uint256 predId = predictionCount++;
        aiPredictions[predId] = AIPrediction({
            predictionId: predId,
            propertyId: _propertyId,
            estimatedValue: _estimatedValue,
            confidenceLower: _confidenceLower,
            confidenceUpper: _confidenceUpper,
            modelVersion: _modelVersion,
            inputDataHash: inputHash,
            timestamp: block.timestamp
        });

        emit AIPredictionAnchored(predId, _propertyId, _estimatedValue);
        return predId;
    }

    // ============================================================
    //                    COMPLIANCE VERIFICATION
    // ============================================================

    function setJurisdictionRequirement(
        string calldata _jurisdiction,
        uint8 _requiredApproach
    ) external onlyAdmin {
        require(_requiredApproach <= 3, "VDL: invalid approach");
        jurisdictionRequirements[_jurisdiction] = _requiredApproach;
        emit JurisdictionRequirementSet(_jurisdiction, _requiredApproach);
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    function getPropertyValuationCount(bytes32 _propertyId) external view returns (uint256) {
        return propertyValuations[_propertyId].length;
    }

    function getPropertyValuationIds(bytes32 _propertyId) external view returns (uint256[] memory) {
        return propertyValuations[_propertyId];
    }

    function getMedianValuation(bytes32 _propertyId) external view returns (uint256) {
        uint256[] memory ids = propertyValuations[_propertyId];
        require(ids.length > 0, "VDL: no valuations");

        uint256[] memory values = new uint256[](ids.length);
        for (uint256 i = 0; i < ids.length; i++) {
            values[i] = valuationRecords[ids[i]].valuationAmount;
        }

        // Simple sort for median calculation
        for (uint256 i = 0; i < values.length; i++) {
            for (uint256 j = i + 1; j < values.length; j++) {
                if (values[j] < values[i]) {
                    (values[i], values[j]) = (values[j], values[i]);
                }
            }
        }

        if (values.length % 2 == 1) {
            return values[values.length / 2];
        } else {
            return (values[values.length / 2 - 1] + values[values.length / 2]) / 2;
        }
    }

    // ============================================================
    //                    INTERNAL FUNCTIONS
    // ============================================================

    function _calculateQualityScore(
        bytes32 _propertyId,
        uint256 _valuationAmount,
        uint8 _valuationApproach,
        uint256 _inspectionDate
    ) internal view returns (uint8) {
        uint8 score = 70; // Base score for valid submission

        // Bonus for recent inspection
        if (block.timestamp - _inspectionDate < 30 days) {
            score += 10;
        } else if (block.timestamp - _inspectionDate < 90 days) {
            score += 5;
        }

        // Bonus for using multiple approaches (if property has prior records)
        uint256[] memory priorIds = propertyValuations[_propertyId];
        if (priorIds.length > 0) {
            bool differentApproach = false;
            for (uint256 i = 0; i < priorIds.length; i++) {
                if (valuationRecords[priorIds[i]].valuationApproach != _valuationApproach) {
                    differentApproach = true;
                    break;
                }
            }
            if (differentApproach) score += 5;

            // Consistency check: penalize extreme deviations from median
            uint256 median = this.getMedianValuation(_propertyId);
            uint256 deviation;
            if (_valuationAmount > median) {
                deviation = ((_valuationAmount - median) * 100) / median;
            } else {
                deviation = ((median - _valuationAmount) * 100) / median;
            }

            if (deviation > MAX_VALUATION_DEVIATION) {
                score -= 20;
            } else if (deviation > 25) {
                score -= 10;
            } else {
                score += 10;
            }
        } else {
            score += 5; // First valuation for property
        }

        // Appraiser track record bonus
        if (appraiserSubmissionCount[msg.sender] > 50) {
            score += 5;
        }

        return score > 100 ? 100 : score;
    }

    function _verifyCompliance(
        bytes32 _propertyId,
        uint8 _valuationApproach
    ) internal view returns (bool) {
        string memory jurisdiction = properties[_propertyId].jurisdictionCode;
        uint8 required = jurisdictionRequirements[jurisdiction];

        // If no specific requirement, all approaches are compliant
        if (required == 0) return true;

        return _valuationApproach == required;
    }

    function _calculateReward(uint8 _qualityScore) internal pure returns (uint256) {
        // Base reward: 10 tokens, scaled by quality score
        return (uint256(_qualityScore) * 10 * 1e18) / 100;
    }

    function _calculateAccessCost(uint256 _recordId) internal view returns (uint256) {
        ValuationRecord memory record = valuationRecords[_recordId];

        // Premiums in percent. They are multiplied first and divided once.
        uint256 recencyPct = 100;
        uint256 age = block.timestamp - record.submittedAt;
        if (age < 30 days) {
            recencyPct = 150; // 50% premium
        } else if (age < 90 days) {
            recencyPct = 125; // 25% premium
        }
        uint256 qualityPct = record.qualityScore > 85 ? 120 : 100; // 20% premium

        return (5 * 1e18 * recencyPct * qualityPct) / 10_000; // 5 tokens base
    }
}
