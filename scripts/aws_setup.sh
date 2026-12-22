#!/usr/bin/env bash
set -euo pipefail

# One-command AWS Ubuntu EC2 bootstrap for CE-439 Saga Checkout CEP
echo "=== 0. Ensuring swap space on Free-Tier 1GB RAM instances (t2.micro / t3.micro) ==="
TOTAL_RAM_MB=$(free -m | awk '/^Mem:/ {print $2}')
if [ "$TOTAL_RAM_MB" -lt 2000 ] && [ ! -f /swapfile ]; then
  echo "Detected ${TOTAL_RAM_MB}MB RAM; creating 2GB swapfile so all 10 containers run smoothly..."
  sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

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
fi

if ! docker info >/dev/null 2>&1; then
  echo "Re-launching inside docker group so no re-login is needed..."
  exec sg docker -c "bash $0"
fi

echo "=== 2. Starting all 10 containers (4 services + 4 Postgres DBs + Jaeger + Prometheus) ==="
docker compose up -d --build
sleep 6

echo "=== 3. Applying tc netem 110ms cross-AZ latency ==="
python3 scripts/netem.py apply 55 10 0

echo "=== 4. Running live verification & invariant check ==="
python3 scripts/verify_phase2.py
python3 scripts/netem.py apply 55 10 0
python3 scripts/check_invariants.py

PUBLIC_IP=$(curl -s http://checkip.amazonaws.com || echo "<EC2-PUBLIC-IP>")
echo "=== AWS DEPLOYMENT READY ==="
echo "Web Dashboard    : http://${PUBLIC_IP}:8000/"
echo "Prometheus UI    : http://${PUBLIC_IP}:9090"
echo "Jaeger UI        : http://${PUBLIC_IP}:16686"
