#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."; mkdir -p data
P=http://prod.publicdata.landregistry.gov.uk.s3-website-eu-west-1.amazonaws.com
for y in $(seq 1995 2024); do curl -sSfL "$P/pp-$y.csv" | grep '"GREATER MANCHESTER"' | gzip > "data/ppd_gm_$y.csv.gz"; done
curl -sSfL -o data/ukhpi.csv http://publicdata.landregistry.gov.uk/market-trend-data/house-price-index-data/UK-HPI-full-file-2025-01.csv
curl -sSfL -o data/kc.arff https://openml.org/data/v1/download/22044765/house_sales.arff
