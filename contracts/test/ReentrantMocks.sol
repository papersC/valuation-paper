// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "../ValuationDataLedger.sol";

/// @dev Test double for the incentive token. Its mint and transferFrom call back
///      into the ledger, which emulates a malicious or upgraded token contract.
contract ReentrantToken {
    ValuationDataLedger public ledger;
    bytes32 public propertyId;
    uint8 public mode; // 0 off, 1 re-enter validateAndCommit, 2 re-enter grantAccess

    function configure(address _ledger, bytes32 _propertyId, uint8 _mode) external {
        ledger = ValuationDataLedger(_ledger);
        propertyId = _propertyId;
        mode = _mode;
    }

    function mint(address, uint256) external {
        if (mode == 1) ledger.validateAndCommit(propertyId, 1, 1, block.timestamp, "x");
    }

    function transferFrom(address, address, uint256) external returns (bool) {
        if (mode == 2) ledger.grantAccess(0);
        return mode != 3;
    }
}
