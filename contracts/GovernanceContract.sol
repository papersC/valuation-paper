// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/utils/Checkpoints.sol";

/**
 * @title VDLGovernance
 * @notice Consortium governance contract for the Valuation Data Ledger.
 * @dev Implements voting-based governance for smart contract upgrades,
 *      membership policies, fee structures, and dispute resolution.
 *
 *      Voting weight is checkpointed per member and in total. A proposal takes its
 *      eligible weight from the block before its creation, and every vote uses the
 *      weight of the voter at that same block. Weight added or changed after a
 *      proposal is created therefore cannot affect its quorum or its outcome.
 */
contract VDLGovernance {
    using Checkpoints for Checkpoints.Trace224;

    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    enum ProposalType { MEMBERSHIP, CONTRACT_UPGRADE, FEE_CHANGE, POLICY_CHANGE, DISPUTE }
    enum ProposalStatus { ACTIVE, PASSED, REJECTED }

    struct BoardMember {
        address account;
        uint256 votingWeight; // proportional to network contribution
        string organization;
        bool isActive;
        uint256 joinedAt;
    }

    struct Proposal {
        uint256 proposalId;
        ProposalType proposalType;
        string description;
        address proposer;
        uint256 createdAt;
        uint256 votingDeadline;
        uint256 snapshotBlock;
        uint256 yesVotes;
        uint256 noVotes;
        uint256 totalEligibleWeight;
        ProposalStatus status;
        bytes executionData; // encoded call recorded for off-chain execution
    }

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public immutable admin;
    uint256 public totalVotingWeight; // running total of active member weight
    uint256 public proposalCount;
    uint256 public boardMemberCount;
    uint256 public constant VOTING_PERIOD = 7 days;
    uint256 public constant QUORUM_PERCENTAGE = 60; // 60% of total weight
    uint256 public constant APPROVAL_THRESHOLD = 66; // 66% supermajority

    mapping(address => BoardMember) public boardMembers;
    mapping(uint256 => Proposal) public proposals;
    mapping(uint256 => mapping(address => bool)) public hasVoted;

    Checkpoints.Trace224 private _totalWeightHistory;
    mapping(address => Checkpoints.Trace224) private _weightHistory;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event BoardMemberAdded(address indexed member, uint256 weight, string organization);
    event BoardMemberRemoved(address indexed member);
    event ProposalCreated(uint256 indexed proposalId, ProposalType pType, address indexed proposer);
    event VoteCast(uint256 indexed proposalId, address indexed voter, bool support, uint256 weight);
    event VotingWeightUpdated(address indexed member, uint256 previousWeight, uint256 newWeight, uint256 totalWeight);
    event ProposalPassed(uint256 indexed proposalId);
    event ProposalRejected(uint256 indexed proposalId);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "Gov: not admin");
        _;
    }

    modifier onlyBoardMember() {
        require(boardMembers[msg.sender].isActive, "Gov: not a board member");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor() {
        admin = msg.sender;
    }

    // ============================================================
    //                   BOARD MANAGEMENT
    // ============================================================

    function addBoardMember(
        address _member,
        uint256 _weight,
        string calldata _organization
    ) external onlyAdmin {
        require(_member != address(0), "Gov: zero address");
        require(_weight > 0, "Gov: zero weight");
        require(!boardMembers[_member].isActive, "Gov: already a member");

        boardMembers[_member] = BoardMember({
            account: _member,
            votingWeight: 0,
            organization: _organization,
            isActive: true,
            joinedAt: block.timestamp
        });

        boardMemberCount++;
        _setWeight(_member, _weight);
        emit BoardMemberAdded(_member, _weight, _organization);
    }

    function removeBoardMember(address _member) external onlyAdmin {
        require(boardMembers[_member].isActive, "Gov: not active");
        _setWeight(_member, 0);
        boardMembers[_member].isActive = false;
        boardMemberCount--;
        emit BoardMemberRemoved(_member);
    }

    function updateVotingWeight(address _member, uint256 _newWeight) external onlyAdmin {
        require(boardMembers[_member].isActive, "Gov: not active");
        require(_newWeight > 0, "Gov: zero weight");
        _setWeight(_member, _newWeight);
    }

    // ============================================================
    //                   PROPOSAL LIFECYCLE
    // ============================================================

    function createProposal(
        ProposalType _type,
        string calldata _description,
        bytes calldata _executionData
    ) external onlyBoardMember returns (uint256) {
        uint256 snapshotBlock = block.number - 1;
        uint256 eligibleWeight = totalVotingWeightAt(snapshotBlock);
        require(eligibleWeight > 0, "Gov: no eligible weight");

        uint256 proposalId = proposalCount++;

        proposals[proposalId] = Proposal({
            proposalId: proposalId,
            proposalType: _type,
            description: _description,
            proposer: msg.sender,
            createdAt: block.timestamp,
            votingDeadline: block.timestamp + VOTING_PERIOD,
            snapshotBlock: snapshotBlock,
            yesVotes: 0,
            noVotes: 0,
            totalEligibleWeight: eligibleWeight,
            status: ProposalStatus.ACTIVE,
            executionData: _executionData
        });

        emit ProposalCreated(proposalId, _type, msg.sender);
        return proposalId;
    }

    function castVote(uint256 _proposalId, bool _support) external onlyBoardMember {
        Proposal storage proposal = proposals[_proposalId];
        require(proposal.status == ProposalStatus.ACTIVE, "Gov: not active");
        require(block.timestamp <= proposal.votingDeadline, "Gov: voting ended");
        require(!hasVoted[_proposalId][msg.sender], "Gov: already voted");

        uint256 weight = votingWeightAt(msg.sender, proposal.snapshotBlock);
        require(weight > 0, "Gov: no weight at snapshot");
        hasVoted[_proposalId][msg.sender] = true;

        if (_support) {
            proposal.yesVotes += weight;
        } else {
            proposal.noVotes += weight;
        }

        emit VoteCast(_proposalId, msg.sender, _support, weight);
    }

    function finalizeProposal(uint256 _proposalId) external {
        Proposal storage proposal = proposals[_proposalId];
        require(proposal.status == ProposalStatus.ACTIVE, "Gov: not active");
        require(block.timestamp > proposal.votingDeadline, "Gov: voting ongoing");

        uint256 totalVotes = proposal.yesVotes + proposal.noVotes;
        bool quorumMet = totalVotes * 100 >= proposal.totalEligibleWeight * QUORUM_PERCENTAGE;
        bool approved = proposal.yesVotes * 100 >= totalVotes * APPROVAL_THRESHOLD;

        if (quorumMet && approved) {
            proposal.status = ProposalStatus.PASSED;
            emit ProposalPassed(_proposalId);
        } else {
            proposal.status = ProposalStatus.REJECTED;
            emit ProposalRejected(_proposalId);
        }
    }

    // ============================================================
    //                    INTERNAL FUNCTIONS
    // ============================================================

    /// @dev Updates a member weight and the running total, and checkpoints both.
    function _setWeight(address _member, uint256 _newWeight) internal {
        require(_newWeight <= type(uint96).max, "Gov: weight too large");
        uint256 previous = boardMembers[_member].votingWeight;
        boardMembers[_member].votingWeight = _newWeight;
        totalVotingWeight = totalVotingWeight - previous + _newWeight;
        uint32 key = uint32(block.number);
        _weightHistory[_member].push(key, uint224(_newWeight));
        _totalWeightHistory.push(key, uint224(totalVotingWeight));
        emit VotingWeightUpdated(_member, previous, _newWeight, totalVotingWeight);
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    /// @notice Weight of a member at the end of a past block
    function votingWeightAt(address _member, uint256 _block) public view returns (uint256) {
        return _weightHistory[_member].upperLookup(uint32(_block));
    }

    /// @notice Total eligible weight at the end of a past block
    function totalVotingWeightAt(uint256 _block) public view returns (uint256) {
        return _totalWeightHistory.upperLookup(uint32(_block));
    }

    function getProposalStatus(uint256 _proposalId) external view returns (ProposalStatus) {
        return proposals[_proposalId].status;
    }

    function getVoteResults(uint256 _proposalId) external view returns (uint256 yes, uint256 no) {
        return (proposals[_proposalId].yesVotes, proposals[_proposalId].noVotes);
    }
}
