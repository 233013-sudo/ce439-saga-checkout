#!/usr/bin/env bash
set -euo pipefail

# One-command AWS Ubuntu EC2 bootstrap for CE-439 Saga Checkout CEP
echo "=== 1. Installing Docker Engine & Compose plugin (if missing) ==="
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y ca-certificates curl gnupg python3
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
  sudo usermod -aG docker "$USER"
  echo "Docker installed. If permission denied below, log out and SSH back in, then re-run this script."
fi

echo "=== 2. Starting all 10 containers (4 services + 4 Postgres DBs + Jaeger + Prometheus) ==="
docker compose up -d --build
sleep 5

echo "=== 3. Applying tc netem 110ms cross-AZ latency ==="
python3 scripts/netem.py apply 55 10 0

echo "=== 4. Running live verification & invariant check ==="
python3 scripts/verify_phase2.py
python3 scripts/check_invariants.py

echo "=== AWS DEPLOYMENT READY ==="
echo "Orchestrator API : http://$(curl -s http://checkip.amazonaws.com):8000/health"
echo "Prometheus UI    : http://$(curl -s http://checkip.amazonaws.com):9090"
echo "Jaeger UI        : http://$(curl -s http://checkip.amazonaws.com):16686"
