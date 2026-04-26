# Valuation Data Ledger (VDL) — Reproducibility Package

This repository contains the source code, smart contracts, and experimental
harness that reproduce every quantitative result reported in the paper:

> Khaled Almiani, *Secure Data Sharing for Real Estate Valuation Using
> Blockchain Technology*, submitted to *Blockchain: Research and
> Applications*, 2026.

The paper is in the companion `paper/` directory or available at the journal
upon publication.

## Repository contents

```
vdl-code/
├── README.md                   This file
├── LICENSE                     MIT
├── requirements.txt            Pinned Python dependencies
├── experiments.py              Single-script harness for all paper experiments
├── contracts/                  Solidity 0.8.19 smart contracts
│   ├── ValuationDataLedger.sol
│   ├── AccessControl.sol
│   ├── IncentiveToken.sol
│   ├── GovernanceContract.sol
│   ├── FederatedLearning.sol
│   └── ZKPValuationVerifier.sol
└── results/
    └── expected_results.json   Reference output (must match a fresh run)
```

## Quick start

### Prerequisites

- Python 3.10, 3.11, or 3.12 (tested on all three)
- pip 23.0+

### Reproduce all paper experiments

```bash
git clone https://github.com/papersC/valuation-paper.git
cd valuation-paper

# Optional but recommended: isolated environment
python3 -m venv .venv
source .venv/bin/activate         # on Windows: .venv\Scripts\activate

# Install pinned dependencies
pip install -r requirements.txt

# Run every experiment from the paper. Takes ~15 seconds on a modern laptop.
python3 experiments.py
```

This reproduces the contents of Tables 4, 5, and 6 of the paper. The script
writes a fresh `results.json`; compare against `results/expected_results.json`
to verify a bit-identical reproduction.

```bash
diff <(python3 -m json.tool results.json) \
     <(python3 -m json.tool results/expected_results.json)
# Should print nothing.
```

## What each experiment does

`experiments.py` runs three experiments end-to-end with a single random seed
(`SEED=42`):

1. **AVM accuracy (Table 4 in the paper).** Trains an XGBoost regressor on the
   raw dataset (which contains injected fraud) and on the VDL-verified subset,
   plus a gradient-boosting baseline on verified data, then reports MAPE, MAE,
   and R² on a held-out test set, plus 5-fold CV stability.

2. **Anomaly detection (Table 5).** Builds residual features from the verified
   AVM, evaluates five detection methods (two thresholds, isolation forest,
   random forest, hybrid), and reports precision, recall, F1, and AUC. A
   five-fold CV pass is included as a stability check.

3. **Federated learning (Table 6, new in this revision).** Partitions the
   verified training set non-IID across three simulated consortium nodes
   (longitudinal bands as a jurisdiction proxy), runs 50 rounds of FedAvg on
   Ridge regression, and compares to centralised and local-only baselines.

## Expected output

After a clean run on Python 3.11 with the pinned dependencies, the relevant
metrics from `results.json` are:

| Metric                              | Expected value |
|------------------------------------|---------------:|
| XGBoost unverified MAPE            | 3.6995%        |
| XGBoost VDL-verified MAPE          | 3.5664%        |
| Gradient Boosting VDL-verified MAPE| 3.5922%        |
| 5-fold CV mean MAPE (unverified)   | 3.7239%        |
| Random Forest fraud-detection AUC  | 0.9525         |
| Hybrid fraud-detection AUC         | 0.9462         |
| 5-fold CV mean AUC (RF)            | 0.9496         |
| Centralised Ridge MAPE             | 2.6298%        |
| FedAvg final MAPE                  | 2.6283%        |

If your numbers differ, check that the dependency versions match
`requirements.txt` exactly. XGBoost in particular changed default behaviour
across major versions; pin **xgboost==3.2.0** for bit-identical results.

## Smart contracts

The `contracts/` folder contains the four core VDL contracts plus a
zero-knowledge verifier scaffold and a federated-learning coordinator:

| File                          | Purpose                                            |
|-------------------------------|----------------------------------------------------|
| `ValuationDataLedger.sol`     | Submission, validation, quality scoring            |
| `AccessControl.sol`           | Attribute-based access control (ABAC)              |
| `IncentiveToken.sol`          | ERC-20 utility token with dynamic pricing          |
| `GovernanceContract.sol`      | Consortium voting and dispute resolution           |
| `FederatedLearning.sol`       | On-chain coordination of FL rounds                 |
| `ZKPValuationVerifier.sol`    | Groth16 verifier scaffold for valuation range proofs |

Compile with the Solidity compiler 0.8.19 and 200 optimisation runs:

```bash
solc --optimize --optimize-runs 200 --bin --abi -o build contracts/*.sol
```

Deployment was performed on a four-node Hyperledger Besu testbed running
IBFT 2.0 consensus with a 30M gas block limit and 1-second block finality.
See Section 5 of the paper for the deployment metrics and gas measurements.

## Citing

If you use this code or build on the framework, please cite:

```bibtex
@article{almiani2026vdl,
  title   = {Secure Data Sharing for Real Estate Valuation Using Blockchain Technology},
  author  = {Almiani, Khaled},
  journal = {Blockchain: Research and Applications},
  year    = {2026}
}
```

## Contact

Khaled Almiani  ·  kalmiani@hct.ac.ae

Faculty of Computer Information Science, Higher Colleges of Technology,
Fujairah, United Arab Emirates.
