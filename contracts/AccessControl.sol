// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * @title VDLAccessControl
 * @notice Attribute-Based Access Control (ABAC) for the Valuation Data Ledger
 * @dev Implements granular permissions based on role, organizational affiliation,
 *      jurisdictional authorization, and data element sensitivity levels.
 */
contract VDLAccessControl {
    // ============================================================
    //                        DATA STRUCTURES
    // ============================================================

    enum Role { NONE, APPRAISER, LENDER, REGULATOR, ANALYST, DATA_PROVIDER }
    enum SensitivityLevel { PUBLIC, RESTRICTED, CONFIDENTIAL }

    struct Participant {
        address account;
        Role role;
        string organization;
        string[] authorizedJurisdictions;
        bool isActive;
        uint256 registeredAt;
    }

    struct AccessPolicy {
        uint256 recordId;
        SensitivityLevel sensitivity;
        Role[] allowedRoles;
        string[] allowedJurisdictions;
        bool requiresTokenPayment;
    }

    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    address public immutable admin;
    mapping(address => Participant) public participants;
    mapping(uint256 => AccessPolicy) public policies;
    mapping(address => mapping(uint256 => bool)) public accessLog;

    uint256 public participantCount;

    // ============================================================
    //                           EVENTS
    // ============================================================

    event ParticipantRegistered(address indexed account, Role role, string organization);
    event ParticipantDeactivated(address indexed account);
    event AccessPolicySet(uint256 indexed recordId, SensitivityLevel sensitivity);
    event AccessChecked(address indexed requester, uint256 indexed recordId, bool granted);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "ABAC: caller is not admin");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor() {
        admin = msg.sender;
    }

    // ============================================================
    //                  PARTICIPANT MANAGEMENT
    // ============================================================

    function registerParticipant(
        address _account,
        Role _role,
        string calldata _organization,
        string[] calldata _jurisdictions
    ) external onlyAdmin {
        require(!participants[_account].isActive, "ABAC: already registered");

        participants[_account] = Participant({
            account: _account,
            role: _role,
            organization: _organization,
            authorizedJurisdictions: _jurisdictions,
            isActive: true,
            registeredAt: block.timestamp
        });

        participantCount++;
        emit ParticipantRegistered(_account, _role, _organization);
    }

    function deactivateParticipant(address _account) external onlyAdmin {
        participants[_account].isActive = false;
        emit ParticipantDeactivated(_account);
    }

    function updateRole(address _account, Role _role) external onlyAdmin {
        require(participants[_account].isActive, "ABAC: not active");
        participants[_account].role = _role;
    }

    function addJurisdiction(address _account, string calldata _jurisdiction) external onlyAdmin {
        require(participants[_account].isActive, "ABAC: not active");
        participants[_account].authorizedJurisdictions.push(_jurisdiction);
    }

    // ============================================================
    //                     POLICY MANAGEMENT
    // ============================================================

    function setAccessPolicy(
        uint256 _recordId,
        SensitivityLevel _sensitivity,
        Role[] calldata _allowedRoles,
        string[] calldata _allowedJurisdictions,
        bool _requiresToken
    ) external onlyAdmin {
        policies[_recordId] = AccessPolicy({
            recordId: _recordId,
            sensitivity: _sensitivity,
            allowedRoles: _allowedRoles,
            allowedJurisdictions: _allowedJurisdictions,
            requiresTokenPayment: _requiresToken
        });

        emit AccessPolicySet(_recordId, _sensitivity);
    }

    // ============================================================
    //                     ACCESS VERIFICATION
    // ============================================================

    /**
     * @notice Check if a requester has access to a specific record
     * @dev Evaluates role, jurisdiction, and activity status
     */
    function checkAccess(address _requester, uint256 _recordId) external returns (bool) {
        Participant memory p = participants[_requester];

        // Must be active participant
        if (!p.isActive) {
            emit AccessChecked(_requester, _recordId, false);
            return false;
        }

        // Regulators have universal access
        if (p.role == Role.REGULATOR) {
            accessLog[_requester][_recordId] = true;
            emit AccessChecked(_requester, _recordId, true);
            return true;
        }

        AccessPolicy memory policy = policies[_recordId];

        // If no policy set, default to requiring active participant status only
        if (policy.allowedRoles.length == 0) {
            accessLog[_requester][_recordId] = true;
            emit AccessChecked(_requester, _recordId, true);
            return true;
        }

        // Check role authorization
        bool roleAuthorized = false;
        for (uint256 i = 0; i < policy.allowedRoles.length; i++) {
            if (policy.allowedRoles[i] == p.role) {
                roleAuthorized = true;
                break;
            }
        }

        if (!roleAuthorized) {
            emit AccessChecked(_requester, _recordId, false);
            return false;
        }

        // Check jurisdiction authorization (if policy specifies jurisdictions)
        if (policy.allowedJurisdictions.length > 0) {
            bool jurisdictionAuthorized = false;
            for (uint256 i = 0; i < policy.allowedJurisdictions.length; i++) {
                for (uint256 j = 0; j < p.authorizedJurisdictions.length; j++) {
                    if (keccak256(bytes(policy.allowedJurisdictions[i])) ==
                        keccak256(bytes(p.authorizedJurisdictions[j]))) {
                        jurisdictionAuthorized = true;
                        break;
                    }
                }
                if (jurisdictionAuthorized) break;
            }

            if (!jurisdictionAuthorized) {
                emit AccessChecked(_requester, _recordId, false);
                return false;
            }
        }

        accessLog[_requester][_recordId] = true;
        emit AccessChecked(_requester, _recordId, true);
        return true;
    }

    // ============================================================
    //                      VIEW FUNCTIONS
    // ============================================================

    function getParticipantRole(address _account) external view returns (Role) {
        return participants[_account].role;
    }

    function isParticipantActive(address _account) external view returns (bool) {
        return participants[_account].isActive;
    }

    function hasAccessed(address _account, uint256 _recordId) external view returns (bool) {
        return accessLog[_account][_recordId];
    }
}
