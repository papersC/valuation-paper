# Valuation Data Ledger (VDL) — Reproducibility Package

This repository contains the source code, smart contracts, and experimental
harness that reproduce every quantitative result reported in the paper:

> Khaled Almi'ani, Nedal Ababneh, Tawfiq Alrawashdeh and Nur Siyam,
> *Secure Data Sharing for Real Estate Valuation Using Blockchain Technology*,
> submitted to *Scientific Reports* (under review).

## Repository contents

```
.
├── README.md                   This file
├── LICENSE                     MIT
├── requirements.txt            Pinned Python dependencies
├── experiments.py              Harness for the original-protocol experiments
├── experiments_revision.py     Harness for the revision experiments
├── results_revision.json       Reference output of experiments_revision.py
├── contracts/                  Solidity 0.8.19 smart contracts
│   ├── ValuationDataLedger.sol
│   ├── AccessControl.sol
│   ├── IncentiveToken.sol
│   ├── GovernanceContract.sol
│   ├── FederatedLearning.sol
│   └── ZKPValuationVerifier.sol
└── results/
    └── expected_results.json   Reference output of experiments.py
```

## Quick start

### Prerequisites

- Python 3.10, 3.11, or 3.12 (tested on all three)
- pip 23.0+

### Install

```bash
git clone https://github.com/papersC/valuation-paper.git
cd valuation-paper

# Optional but recommended: isolated environment
python3 -m venv .venv
source .venv/bin/activate         # on Windows: .venv\Scripts\activate

# Install pinned dependencies
pip install -r requirements.txt
```

Pinned versions required for bit-identical numerical results include
**xgboost==3.2.0** and **scikit-learn==1.7.2**. XGBoost in particular changed
default behaviour across major versions. `matplotlib==3.10.9` is used only to
render the revision figures; the JSON metrics do not depend on it.

### Reproduce the original-protocol experiments

```bash
# Run every original-protocol experiment. Takes ~15 seconds on a modern laptop.
python3 experiments.py
```

This reproduces the original-protocol rows of the valuation-accuracy, anomaly
detection and federated-learning results in the paper. The script writes a
fresh `results.json`; compare against `results/expected_results.json` to verify
a bit-identical reproduction.

```bash
diff <(python3 -m json.tool results.json) \
     <(python3 -m json.tool results/expected_results.json)
# Should print nothing.
```

### Reproduce the revision experiments

```bash
# Scoring robustness, incentive compatibility, parameter sensitivity,
# and the seven-model comparison. A complete run takes a few minutes.
python3 experiments_revision.py
```

This writes `results_revision.json` and figures under `figures/revision/`
(PDF and PNG). It reproduces the revised-protocol accuracy rows, the
model-comparison and incentive-compatibility tables, the quality-score
robustness figure, and the parameter-sensitivity results in the paper.
Compare a fresh run against the committed `results_revision.json`.

Optional: run a subset of stages, for example

```bash
python3 experiments_revision.py scoring models
python3 experiments_revision.py figures    # regenerate figures from an existing results file
```

Stages are: `scoring`, `scoring_sensitivity`, `incentives`,
`pricing_sensitivity`, and `models`. Passing `figures` alone is not a
computational stage; figures are always written at the end of a run
from the current results file.

## What each experiment does

`experiments.py` runs three experiments end-to-end with a single random seed
(`SEED=42`):

1. **AVM accuracy.** Trains an XGBoost regressor on the raw dataset (which
   contains injected fraud) and on the VDL-verified subset, plus a
   gradient-boosting baseline on verified data, then reports MAPE, MAE,
   and R² on a held-out test set, plus 5-fold CV stability.

2. **Anomaly detection.** Builds residual features from the verified AVM,
   evaluates five detection methods (two thresholds, isolation forest,
   random forest, hybrid), and reports precision, recall, F1, and AUC. A
   five-fold CV pass is included as a stability check.

3. **Federated learning.** Partitions the verified training set non-IID
   across three simulated consortium nodes (longitudinal bands as a
   jurisdiction proxy), runs 50 rounds of FedAvg on Ridge regression, and
   compares to centralised and local-only baselines.

`experiments_revision.py` runs the additional analyses prepared for the
revision, with seeds `42–46` except where noted in the script:

1. **Quality-score robustness.** Tests the implemented on-chain scoring rule
   (and alternative reference values) against inaccurate, strategically
   inflated and colluding submissions, including rapidly shifting markets.

2. **Incentive compatibility.** Compares honest appraisal with copying,
   Sybil and colluding behaviour under the deployed token rules and under
   simulated mitigations that are not implemented in the Solidity contracts.

3. **Parameter sensitivity.** Sweeps scoring bands and minimum-score
   thresholds, and the token-pricing parameters.

4. **Model comparison.** Compares XGBoost with six alternatives, including a
   non-linear data-generating process and a 20% missing-feature setting, and
   a label-free verification filter that does not use an oracle fraud label.

## Expected output

After a clean run of `experiments.py` on Python 3.11 with the pinned
dependencies, the relevant metrics from `results.json` are:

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
`requirements.txt` exactly. Pin **xgboost==3.2.0** and
**scikit-learn==1.7.2** for bit-identical results.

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
See the paper for the deployment metrics and gas measurements. The gas and
throughput figures are not regenerated by the Python scripts.

## Citing

If you use this code or build on the framework, please cite:

```bibtex
@article{almiani2026vdl,
  title   = {Secure Data Sharing for Real Estate Valuation Using Blockchain Technology},
  author  = {Almi'ani, Khaled and Ababneh, Nedal and Alrawashdeh, Tawfiq and Siyam, Nur},
  journal = {Scientific Reports},
  year    = {2026},
  note    = {Under review}
}
```

## Contact

Khaled Almi'ani  ·  kalmiani@hct.ac.ae

Faculty of Computer Information Science, Higher Colleges of Technology,
Fujairah, United Arab Emirates.
