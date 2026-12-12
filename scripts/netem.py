"""Cross-platform helper to apply/clear/inspect tc netem on cross-AZ backbone links (172.28.10.0/24)."""

import subprocess
import sys

CONTAINERS = [
    "saga-checkout-cep-orchestrator-1",
    "saga-checkout-cep-inventory-1",
    "saga-checkout-cep-payment-1",
    "saga-checkout-cep-shipping-1",
]


def _get_backbone_iface(container: str) -> str:
    cmd = [
        "docker",
        "exec",
        container,
        "sh",
        "-c",
        "ip -o -4 addr show | awk '$4 ~ /^172\\.28\\.10\\./ {print $2; exit}'",
    ]
    return subprocess.check_output(cmd, text=True).strip()


def main() -> None:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    delay_ms = int(sys.argv[2]) if len(sys.argv) > 2 else 55   # 55ms each way => ~110ms RTT
    jitter_ms = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    loss_pct = float(sys.argv[4]) if len(sys.argv) > 4 else 0.0

    for c in CONTAINERS:
        iface = _get_backbone_iface(c)
        if not iface:
            raise RuntimeError(f"[{c}] cross-AZ interface (172.28.10.x) not found")

        if action == "apply":
            netem_args = ["delay", f"{delay_ms}ms", f"{jitter_ms}ms"]
            if loss_pct > 0:
                netem_args.extend(["loss", f"{loss_pct}%"])
            subprocess.run(
                ["docker", "exec", c, "tc", "qdisc", "replace", "dev", iface, "root", "netem", *netem_args],
                check=True,
            )
            print(f"[{c}] applied on {iface}: delay={delay_ms}ms±{jitter_ms}ms loss={loss_pct}%")
        elif action == "clear":
            subprocess.run(
                ["docker", "exec", c, "tc", "qdisc", "del", "dev", iface, "root"],
                check=False,
                stderr=subprocess.DEVNULL,
            )
            print(f"[{c}] cleared netem on {iface}")
        elif action == "status":
            out = subprocess.check_output(
                ["docker", "exec", c, "tc", "qdisc", "show", "dev", iface],
                text=True,
            ).strip()
            print(f"[{c}] ({iface}): {out}")
        else:
            raise SystemExit("Usage: python scripts/netem.py [apply|clear|status] [delay_ms] [jitter_ms] [loss_pct]")


if __name__ == "__main__":
    main()
