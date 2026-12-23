#!/usr/bin/env bash
# Starts four IBFT 2.0 validators on one host. Usage: run_besu.sh <besu-binary> <workdir> [gas-limit]
set -euo pipefail
B=$1; W=$2; GL=${3:-30000000}; H=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$W"; HEX=$(printf '0x%X' "$GL"); sed "s/0x1C9C380/$HEX/" "$H/ibft.json" > "$W/ibft.json"
[ -d "$W/net" ] || $B operator generate-blockchain-config --config-file="$W/ibft.json" --to="$W/net" --private-key-file-name=key
i=0; BOOT=""
for k in "$W"/net/keys/*; do
  i=$((i+1)); D="$W/node$i"; mkdir -p "$D"; cp "$k/key" "$k/key.pub" "$D/"
  [ $i = 1 ] && BOOT="enode://$(sed 's/^0x//' "$k/key.pub")@127.0.0.1:30303"
  BA=""; [ $i != 1 ] && BA="--bootnodes=$BOOT"
  JAVA_OPTS="-Xmx2g -XX:+UseSerialGC" nohup $B --data-path="$D" --genesis-file="$W/net/genesis.json" $BA \
    --p2p-port=$((30302+i)) --rpc-http-enabled --rpc-http-port=$((8544+i)) --rpc-http-api=ETH,NET,WEB3,IBFT,TXPOOL \
    --data-storage-format=FOREST --logging=WARN --host-allowlist="*" --min-gas-price=0 --target-gas-limit=$GL \
    > "$W/node$i.log" 2>&1 & echo $! > "$W/node$i.pid"
done
