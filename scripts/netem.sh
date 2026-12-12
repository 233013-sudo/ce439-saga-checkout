#!/usr/bin/env bash
set -euo pipefail

# Inject or clear tc netem delay/loss on the cross-AZ backbone interface (172.28.10.0/24).
# Usage:
#   ./scripts/netem.sh apply [delay_ms_one_way] [jitter_ms] [loss_pct]
#   ./scripts/netem.sh clear
#   ./scripts/netem.sh status

ACTION="${1:-status}"
DELAY_MS="${2:-55}"   # 55ms one-way on both ends => ~110ms RTT (within 80-150ms target)
JITTER_MS="${3:-10}"
LOSS_PCT="${4:-0}"

CONTAINERS=(
  "saga-checkout-cep-orchestrator-1"
  "saga-checkout-cep-payment-1"
  "saga-checkout-cep-shipping-1"
)

for c in "${CONTAINERS[@]}"; do
  iface=$(docker exec "$c" sh -c "ip -o -4 addr show | awk '\$4 ~ /^172\.28\.10\./ {print \$2; exit}'")
  if [ -z "$iface" ]; then
    echo "[$c] backbone interface (172.28.10.x) not found!"
    exit 1
  fi

  case "$ACTION" in
    apply)
      if [ "$LOSS_PCT" = "0" ]; then
        docker exec "$c" tc qdisc replace dev "$iface" root netem delay "${DELAY_MS}ms" "${JITTER_MS}ms"
      else
        docker exec "$c" tc qdisc replace dev "$iface" root netem delay "${DELAY_MS}ms" "${JITTER_MS}ms" loss "${LOSS_PCT}%"
      fi
      echo "[$c] applied netem on $iface: delay=${DELAY_MS}ms±${JITTER_MS}ms loss=${LOSS_PCT}%"
      ;;
    clear)
      docker exec "$c" tc qdisc del dev "$iface" root 2>/dev/null || true
      echo "[$c] cleared netem on $iface"
      ;;
    status)
      echo "[$c] ($iface):"
      docker exec "$c" tc qdisc show dev "$iface"
      ;;
    *)
      echo "Unknown action: $ACTION"
      exit 1
      ;;
  esac
done
