// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

/**
 * @title VDLIncentiveToken
 * @notice ERC-20 compatible utility token for the Valuation Data Ledger incentive mechanism.
 * @dev Non-speculative token pegged to platform utility. Data contributors earn tokens
 *      when submitting quality-validated valuations; data consumers spend tokens to access records.
 */
contract VDLIncentiveToken {
    // ============================================================
    //                        STATE VARIABLES
    // ============================================================

    string public constant name = "VDL Utility Token";
    string public constant symbol = "VDLT";
    uint8 public constant decimals = 18;

    uint256 public totalSupply;
    address public immutable admin;
    address public vdlContract; // Only the VDL core contract can mint

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    // Token economics
    uint256 public totalMinted;
    uint256 public totalBurned;
    uint256 public constant MAX_SUPPLY = 1_000_000_000 * 1e18; // 1 billion tokens cap

    // ============================================================
    //                           EVENTS
    // ============================================================

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event Mint(address indexed to, uint256 amount);
    event VDLContractSet(address indexed vdlContract);
    event Burn(address indexed from, uint256 amount);

    // ============================================================
    //                         MODIFIERS
    // ============================================================

    modifier onlyAdmin() {
        require(msg.sender == admin, "Token: not admin");
        _;
    }

    modifier onlyMinter() {
        require(msg.sender == vdlContract || msg.sender == admin, "Token: not authorized to mint");
        _;
    }

    // ============================================================
    //                        CONSTRUCTOR
    // ============================================================

    constructor() {
        admin = msg.sender;
    }

    // ============================================================
    //                     ADMIN FUNCTIONS
    // ============================================================

    function setVDLContract(address _vdl) external onlyAdmin {
        require(_vdl != address(0), "Token: zero address");
        vdlContract = _vdl;
        emit VDLContractSet(_vdl);
    }

    // ============================================================
    //                     MINTING & BURNING
    // ============================================================

    /**
     * @notice Mint tokens to reward data contributors
     * @dev Called by the VDL contract when quality-validated data is submitted
     */
    function mint(address _to, uint256 _amount) external onlyMinter {
        require(totalSupply + _amount <= MAX_SUPPLY, "Token: max supply exceeded");
        totalSupply += _amount;
        balanceOf[_to] += _amount;
        totalMinted += _amount;
        emit Mint(_to, _amount);
        emit Transfer(address(0), _to, _amount);
    }

    /**
     * @notice Burn tokens (deflationary mechanism for platform sustainability)
     */
    function burn(uint256 _amount) external {
        require(balanceOf[msg.sender] >= _amount, "Token: insufficient balance");
        balanceOf[msg.sender] -= _amount;
        totalSupply -= _amount;
        totalBurned += _amount;
        emit Burn(msg.sender, _amount);
        emit Transfer(msg.sender, address(0), _amount);
    }

    // ============================================================
    //                    ERC-20 FUNCTIONS
    // ============================================================

    function transfer(address _to, uint256 _amount) external returns (bool) {
        require(balanceOf[msg.sender] >= _amount, "Token: insufficient balance");
        balanceOf[msg.sender] -= _amount;
        balanceOf[_to] += _amount;
        emit Transfer(msg.sender, _to, _amount);
        return true;
    }

    function approve(address _spender, uint256 _amount) external returns (bool) {
        allowance[msg.sender][_spender] = _amount;
        emit Approval(msg.sender, _spender, _amount);
        return true;
    }

    function transferFrom(address _from, address _to, uint256 _amount) external returns (bool) {
        require(balanceOf[_from] >= _amount, "Token: insufficient balance");
        require(allowance[_from][msg.sender] >= _amount, "Token: insufficient allowance");
        allowance[_from][msg.sender] -= _amount;
        balanceOf[_from] -= _amount;
        balanceOf[_to] += _amount;
        emit Transfer(_from, _to, _amount);
        return true;
    }
}
