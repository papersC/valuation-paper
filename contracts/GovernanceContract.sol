// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * @title VDLGovernance
 * @notice Consortium governance contract for the Valuation Data Ledger.
 * @dev Implements voting-based governance for smart contract upgrades,
 *      membership policies, fee structures, and dispute resolution.
 */
contract VDLGovernance {
    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    enum ProposalType { MEMBERSHIP, CONTRACT_UPGRADE, FEE_CHANGE, POLICY_CHANGE, DISPUTE }
    enum ProposalStatus { PENDING, ACTIVE, PASSED, REJECTED, EXECUTED }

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
        uint256 yesVotes;
        uint256 noVotes;
        uint256 totalEligibleWeight;
        ProposalStatus status;
        bytes executionData; // encoded function call for execution
    }

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public admin;
    uint256 public proposalCount;
    uint256 public boardMemberCount;
    uint256 public constant VOTING_PERIOD = 7 days;
    uint256 public constant QUORUM_PERCENTAGE = 60; // 60% of total weight
    uint256 public constant APPROVAL_THRESHOLD = 66; // 66% supermajority

    mapping(address => BoardMember) public boardMembers;
    mapping(uint256 => Proposal) public proposals;
    mapping(uint256 => mapping(address => bool)) public hasVoted;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event BoardMemberAdded(address indexed member, uint256 weight, string organization);
    event BoardMemberRemoved(address indexed member);
    event ProposalCreated(uint256 indexed proposalId, ProposalType pType, address indexed proposer);
    event VoteCast(uint256 indexed proposalId, address indexed voter, bool support, uint256 weight);
    event ProposalExecuted(uint256 indexed proposalId);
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
        require(!boardMembers[_member].isActive, "Gov: already a member");

        boardMembers[_member] = BoardMember({
            account: _member,
            votingWeight: _weight,
            organization: _organization,
            isActive: true,
            joinedAt: block.timestamp
        });

        boardMemberCount++;
        emit BoardMemberAdded(_member, _weight, _organization);
    }

    function removeBoardMember(address _member) external onlyAdmin {
        require(boardMembers[_member].isActive, "Gov: not active");
        boardMembers[_member].isActive = false;
        boardMemberCount--;
        emit BoardMemberRemoved(_member);
    }

    function updateVotingWeight(address _member, uint256 _newWeight) external onlyAdmin {
        require(boardMembers[_member].isActive, "Gov: not active");
        boardMembers[_member].votingWeight = _newWeight;
    }

    // ============================================================
    //                   PROPOSAL LIFECYCLE
    // ============================================================

    function createProposal(
        ProposalType _type,
        string calldata _description,
        bytes calldata _executionData
    ) external onlyBoardMember returns (uint256) {
        uint256 proposalId = proposalCount++;

        proposals[proposalId] = Proposal({
            proposalId: proposalId,
            proposalType: _type,
            description: _description,
            proposer: msg.sender,
            createdAt: block.timestamp,
            votingDeadline: block.timestamp + VOTING_PERIOD,
            yesVotes: 0,
            noVotes: 0,
            totalEligibleWeight: _getTotalVotingWeight(),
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

        uint256 weight = boardMembers[msg.sender].votingWeight;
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
        uint256 quorum = (proposal.totalEligibleWeight * QUORUM_PERCENTAGE) / 100;

        if (totalVotes >= quorum &&
            (proposal.yesVotes * 100) / totalVotes >= APPROVAL_THRESHOLD) {
            proposal.status = ProposalStatus.PASSED;
            emit ProposalExecuted(_proposalId);
        } else {
            proposal.status = ProposalStatus.REJECTED;
            emit ProposalRejected(_proposalId);
        }
    }

    // ============================================================
    //                    INTERNAL FUNCTIONS
    // ============================================================

    function _getTotalVotingWeight() internal view returns (uint256) {
        // In production, maintain a running total; simplified here
        return 1000; // placeholder
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    function getProposalStatus(uint256 _proposalId) external view returns (ProposalStatus) {
        return proposals[_proposalId].status;
    }

    function getVoteResults(uint256 _proposalId) external view returns (uint256 yes, uint256 no) {
        return (proposals[_proposalId].yesVotes, proposals[_proposalId].noVotes);
    }
}
