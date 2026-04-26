// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * @title VDLFederatedLearning
 * @notice On-chain coordination contract for federated learning across VDL consortium nodes.
 * @dev Implements the Federated Averaging (FedAvg) protocol described in Section 3.6:
 *      - Global model is initialized and distributed to participating nodes
 *      - Each node trains locally on proprietary data for a fixed number of epochs
 *      - Only encrypted gradient hashes are submitted on-chain
 *      - Aggregation is verified on-chain; actual computation occurs off-chain
 *      - Updated global model hash is committed after aggregation round completes
 *
 *      This contract handles coordination, round management, and incentivization.
 *      Gradient encryption and aggregation occur off-chain via the Python module.
 */
contract VDLFederatedLearning {
    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    enum RoundStatus { COLLECTING, AGGREGATING, COMPLETED, FAILED }
    enum ModelType { VALUATION_ENGINE, ANOMALY_DETECTION, MARKET_ANALYTICS }

    /// @notice A single federated learning training round
    struct TrainingRound {
        uint256 roundId;
        ModelType modelType;
        bytes32 globalModelHash;        // Hash of current global model weights
        bytes32 aggregatedModelHash;    // Hash of model after aggregation
        string hyperparameters;         // JSON string: learning rate, epochs, batch size
        uint256 minParticipants;        // Minimum nodes required for valid round
        uint256 maxParticipants;        // Maximum allowed participants
        uint256 submissionDeadline;     // Block timestamp deadline for gradient submission
        uint256 participantCount;       // Number of nodes that submitted gradients
        RoundStatus status;
        uint256 createdAt;
        uint256 completedAt;
    }

    /// @notice A gradient submission from a consortium node
    struct GradientSubmission {
        address participant;
        uint256 roundId;
        bytes32 gradientHash;           // Hash of encrypted gradient update
        string encryptedGradientCID;    // IPFS CID of encrypted gradient data
        uint256 dataPointCount;         // Number of local training samples used
        uint256 localLoss;              // Local training loss (scaled by 1e6)
        uint256 submittedAt;
        bool validated;                 // Set after aggregation verifies integrity
    }

    /// @notice Performance metrics for a completed model
    struct ModelMetrics {
        uint256 roundId;
        uint256 globalMAPE;             // Mean Absolute Percentage Error (scaled by 1e4)
        uint256 globalR2;               // R-squared (scaled by 1e4)
        uint256 totalDataPoints;        // Sum of all participants' data points
        bytes32 modelHash;
        uint256 evaluatedAt;
    }

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public admin;
    address public aggregator;          // Trusted aggregation node (can be rotated)

    uint256 public roundCount;
    uint256 public constant MIN_DATA_POINTS = 100;       // Minimum local dataset size
    uint256 public constant ROUND_DURATION = 24 hours;   // Default submission window
    uint256 public constant GRADIENT_REWARD = 50 * 1e18; // 50 VDLT tokens per valid submission

    mapping(uint256 => TrainingRound) public rounds;
    mapping(uint256 => GradientSubmission[]) public roundSubmissions;
    mapping(uint256 => ModelMetrics) public roundMetrics;
    mapping(address => uint256) public participantRoundCount;    // Track contribution history
    mapping(address => bool) public registeredNodes;             // Authorized FL participants

    // Model version tracking
    mapping(ModelType => bytes32) public latestModelHash;
    mapping(ModelType => uint256) public latestModelRound;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event RoundCreated(uint256 indexed roundId, ModelType modelType, bytes32 globalModelHash);
    event GradientSubmitted(uint256 indexed roundId, address indexed participant, bytes32 gradientHash);
    event RoundAggregated(uint256 indexed roundId, bytes32 aggregatedModelHash, uint256 participantCount);
    event RoundFailed(uint256 indexed roundId, string reason);
    event ModelMetricsRecorded(uint256 indexed roundId, uint256 mape, uint256 r2);
    event NodeRegistered(address indexed node);
    event NodeRemoved(address indexed node);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "FL: caller is not admin");
        _;
    }

    modifier onlyAggregator() {
        require(msg.sender == aggregator, "FL: caller is not aggregator");
        _;
    }

    modifier onlyRegisteredNode() {
        require(registeredNodes[msg.sender], "FL: not a registered node");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor(address _aggregator) {
        admin = msg.sender;
        aggregator = _aggregator;
    }

    // ============================================================
    //                    NODE MANAGEMENT
    // ============================================================

    function registerNode(address _node) external onlyAdmin {
        registeredNodes[_node] = true;
        emit NodeRegistered(_node);
    }

    function removeNode(address _node) external onlyAdmin {
        registeredNodes[_node] = false;
        emit NodeRemoved(_node);
    }

    function setAggregator(address _newAggregator) external onlyAdmin {
        aggregator = _newAggregator;
    }

    // ============================================================
    //                    ROUND MANAGEMENT
    // ============================================================

    /**
     * @notice Initialize a new federated learning round
     * @param _modelType Which AI component to train
     * @param _globalModelHash Hash of the current global model weights
     * @param _hyperparameters JSON config: {"lr": 0.01, "epochs": 5, "batch_size": 32}
     * @param _minParticipants Minimum nodes required for valid aggregation
     * @param _maxParticipants Maximum allowed participants
     * @param _duration Submission window in seconds
     */
    function createRound(
        ModelType _modelType,
        bytes32 _globalModelHash,
        string calldata _hyperparameters,
        uint256 _minParticipants,
        uint256 _maxParticipants,
        uint256 _duration
    ) external onlyAdmin returns (uint256) {
        require(_minParticipants >= 2, "FL: need at least 2 participants");
        require(_maxParticipants >= _minParticipants, "FL: invalid participant range");

        uint256 roundId = roundCount++;
        rounds[roundId] = TrainingRound({
            roundId: roundId,
            modelType: _modelType,
            globalModelHash: _globalModelHash,
            aggregatedModelHash: bytes32(0),
            hyperparameters: _hyperparameters,
            minParticipants: _minParticipants,
            maxParticipants: _maxParticipants,
            submissionDeadline: block.timestamp + _duration,
            participantCount: 0,
            status: RoundStatus.COLLECTING,
            createdAt: block.timestamp,
            completedAt: 0
        });

        emit RoundCreated(roundId, _modelType, _globalModelHash);
        return roundId;
    }

    /**
     * @notice Submit encrypted gradient update for a training round
     * @param _roundId The active training round
     * @param _gradientHash Hash of the encrypted gradient tensor
     * @param _encryptedGradientCID IPFS CID where encrypted gradients are stored
     * @param _dataPointCount Number of local training samples used
     * @param _localLoss Local training loss (scaled by 1e6)
     */
    function submitGradient(
        uint256 _roundId,
        bytes32 _gradientHash,
        string calldata _encryptedGradientCID,
        uint256 _dataPointCount,
        uint256 _localLoss
    ) external onlyRegisteredNode {
        TrainingRound storage round = rounds[_roundId];

        require(round.status == RoundStatus.COLLECTING, "FL: round not collecting");
        require(block.timestamp <= round.submissionDeadline, "FL: deadline passed");
        require(round.participantCount < round.maxParticipants, "FL: round full");
        require(_dataPointCount >= MIN_DATA_POINTS, "FL: insufficient local data");

        // Check participant hasn't already submitted
        GradientSubmission[] storage subs = roundSubmissions[_roundId];
        for (uint256 i = 0; i < subs.length; i++) {
            require(subs[i].participant != msg.sender, "FL: already submitted");
        }

        subs.push(GradientSubmission({
            participant: msg.sender,
            roundId: _roundId,
            gradientHash: _gradientHash,
            encryptedGradientCID: _encryptedGradientCID,
            dataPointCount: _dataPointCount,
            localLoss: _localLoss,
            submittedAt: block.timestamp,
            validated: false
        }));

        round.participantCount++;
        participantRoundCount[msg.sender]++;

        emit GradientSubmitted(_roundId, msg.sender, _gradientHash);
    }

    /**
     * @notice Finalize a round by recording the aggregated model hash
     * @dev Called by the aggregator after off-chain FedAvg computation
     * @param _roundId The round to finalize
     * @param _aggregatedModelHash Hash of the new global model after aggregation
     * @param _validParticipants Addresses of participants whose gradients were valid
     */
    function finalizeRound(
        uint256 _roundId,
        bytes32 _aggregatedModelHash,
        address[] calldata _validParticipants
    ) external onlyAggregator {
        TrainingRound storage round = rounds[_roundId];

        require(
            round.status == RoundStatus.COLLECTING || round.status == RoundStatus.AGGREGATING,
            "FL: round not active"
        );
        require(round.participantCount >= round.minParticipants, "FL: insufficient participants");

        // Mark valid submissions
        GradientSubmission[] storage subs = roundSubmissions[_roundId];
        for (uint256 i = 0; i < _validParticipants.length; i++) {
            for (uint256 j = 0; j < subs.length; j++) {
                if (subs[j].participant == _validParticipants[i]) {
                    subs[j].validated = true;
                    break;
                }
            }
        }

        round.aggregatedModelHash = _aggregatedModelHash;
        round.status = RoundStatus.COMPLETED;
        round.completedAt = block.timestamp;

        // Update latest model reference
        latestModelHash[round.modelType] = _aggregatedModelHash;
        latestModelRound[round.modelType] = _roundId;

        emit RoundAggregated(_roundId, _aggregatedModelHash, _validParticipants.length);
    }

    /**
     * @notice Record evaluation metrics for a completed round's model
     * @param _roundId The completed training round
     * @param _mape Mean Absolute Percentage Error (scaled by 1e4, e.g., 187 = 1.87%)
     * @param _r2 R-squared (scaled by 1e4, e.g., 9674 = 0.9674)
     * @param _totalDataPoints Total training samples across all participants
     */
    function recordMetrics(
        uint256 _roundId,
        uint256 _mape,
        uint256 _r2,
        uint256 _totalDataPoints
    ) external onlyAggregator {
        require(rounds[_roundId].status == RoundStatus.COMPLETED, "FL: round not completed");

        roundMetrics[_roundId] = ModelMetrics({
            roundId: _roundId,
            globalMAPE: _mape,
            globalR2: _r2,
            totalDataPoints: _totalDataPoints,
            modelHash: rounds[_roundId].aggregatedModelHash,
            evaluatedAt: block.timestamp
        });

        emit ModelMetricsRecorded(_roundId, _mape, _r2);
    }

    /**
     * @notice Mark a round as failed (deadline passed with insufficient participants)
     */
    function failRound(uint256 _roundId, string calldata _reason) external onlyAdmin {
        TrainingRound storage round = rounds[_roundId];
        require(round.status == RoundStatus.COLLECTING, "FL: not in collecting state");
        require(
            block.timestamp > round.submissionDeadline || round.participantCount < round.minParticipants,
            "FL: round still active"
        );

        round.status = RoundStatus.FAILED;
        emit RoundFailed(_roundId, _reason);
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    function getRoundSubmissions(uint256 _roundId) external view returns (GradientSubmission[] memory) {
        return roundSubmissions[_roundId];
    }

    function getRoundInfo(uint256 _roundId) external view returns (TrainingRound memory) {
        return rounds[_roundId];
    }

    function getLatestModel(ModelType _modelType) external view returns (bytes32 modelHash, uint256 roundId) {
        return (latestModelHash[_modelType], latestModelRound[_modelType]);
    }

    function getNodeContributionCount(address _node) external view returns (uint256) {
        return participantRoundCount[_node];
    }
}
