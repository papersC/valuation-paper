// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import "./ValuationDataLedger.sol";

/**
 * @title CappedIncentiveToken
 * @notice Reward policy with the two mitigations that need no external data feed.
 * @dev Drop-in replacement for VDLIncentiveToken on the OpenZeppelin ERC-20. The ledger code is unchanged: it calls
 *      mint() at the end of validateAndCommit, and this contract reads the new record back.
 *        M1b  at most one minted reward per property in REWARD_WINDOW
 *        M4   no minted reward for a value within DUPLICATE_BPS of the median of the prior
 *             records when the property has a record from the last REWARD_WINDOW
 *      Access fees are not affected, because the ledger does not pass the record to
 *      transferFrom. The accuracy escrow (M2) and the trend-adjusted reference need
 *      trusted sale and index feeds and are therefore only simulated.
 */
contract CappedIncentiveToken is ERC20 {
    uint256 public constant MAX_SUPPLY = 1_000_000_000 * 1e18;
    uint256 public constant REWARD_WINDOW = 90 days;
    uint256 public constant DUPLICATE_BPS = 100; // 1% of the prior median

    address public immutable admin;
    address public vdlContract; // set once
    mapping(bytes32 => uint256) public lastRewardAt; // propertyId => time of the last minted reward

    event VDLContractSet(address indexed vdlContract);
    event RewardWithheld(uint256 indexed recordId, bytes32 indexed propertyId, bool duplicate);

    constructor() ERC20("VDL Utility Token", "VDLT") {
        admin = msg.sender;
    }

    function setVDLContract(address _vdl) external {
        require(msg.sender == admin, "Token: not admin");
        require(_vdl != address(0), "Token: zero address");
        require(vdlContract == address(0), "Token: ledger already set");
        vdlContract = _vdl;
        emit VDLContractSet(_vdl);
    }

    function mint(address _to, uint256 _amount) external {
        require(msg.sender == vdlContract || msg.sender == admin, "Token: not authorized to mint");
        if (msg.sender == vdlContract) {
            ValuationDataLedger ledger = ValuationDataLedger(msg.sender);
            uint256 recordId = ledger.recordCount() - 1;
            (, bytes32 propertyId, , uint256 value, , , , , , , ) = ledger.valuationRecords(recordId);
            bool duplicate = _isDuplicate(ledger, propertyId, value);
            uint256 last = lastRewardAt[propertyId];
            if (duplicate || (last != 0 && block.timestamp - last < REWARD_WINDOW)) {
                emit RewardWithheld(recordId, propertyId, duplicate);
                return;
            }
            lastRewardAt[propertyId] = block.timestamp;
        }
        require(totalSupply() + _amount <= MAX_SUPPLY, "Token: max supply exceeded");
        _mint(_to, _amount);
    }

    /// @dev The new record is the last entry of the property and is excluded from the median.
    function _isDuplicate(ValuationDataLedger _ledger, bytes32 _propertyId, uint256 _value) internal view returns (bool) {
        uint256[] memory ids = _ledger.getPropertyValuationIds(_propertyId);
        uint256 n = ids.length - 1;
        if (n == 0) return false;
        uint256[] memory v = new uint256[](n);
        uint256 latest = 0;
        for (uint256 i = 0; i < n; i++) {
            uint256 amount;
            (, , , amount, , , , , , latest, ) = _ledger.valuationRecords(ids[i]);
            uint256 j = i; // insertion sort
            while (j > 0 && v[j - 1] > amount) {
                v[j] = v[j - 1];
                j--;
            }
            v[j] = amount;
        }
        if (block.timestamp - latest >= REWARD_WINDOW) return false;
        uint256 median = n % 2 == 1 ? v[n / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
        uint256 diff = _value > median ? _value - median : median - _value;
        return diff * 10_000 < DUPLICATE_BPS * median;
    }
}
