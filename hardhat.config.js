require("@nomicfoundation/hardhat-ethers");
require("@nomicfoundation/hardhat-chai-matchers");
require("solidity-coverage");
module.exports = {
  solidity: { version: "0.8.19", settings: { optimizer: { enabled: true, runs: 200 } } },
  networks: { besu: { url: "http://127.0.0.1:8545", accounts: { mnemonic: "test test test test test test test test test test test junk", count: 20 }, gasPrice: 0} },
  mocha: { timeout: 120000 },
};
