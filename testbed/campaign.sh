#!/usr/bin/env bash
# Runs the VDL benchmark, each run on a fresh network. Usage: campaign.sh <besu> <gas-limit> <prefix> <target:ntx>...
B=$1; GL=$2; P=$3; shift 3
for spec in "$@"; do
  W=$(mktemp -d /tmp/vdlnet.XXXX); "$(dirname "$0")/run_besu.sh" "$B" "$W" "$GL" >/dev/null 2>&1; sleep 45
  timeout 1200 node testbed/bench_vdl.js "$P-$spec" "${spec%%:*}" "${spec#*:}" || echo "FAILED $spec"
  for i in 1 2 3 4; do kill "$(cat "$W/node$i.pid")"; done; sleep 8
done
