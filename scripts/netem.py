"""Cross-platform helper to apply/clear/inspect tc netem on cross-AZ backbone links (172.28.10.0/24)."""

import subprocess
import sys

SERVICES = ["orchestrator", "inventory", "payment", "shipping"]


def _get_backbone_iface(service: str) -> str:
    cmd = [
        "docker",
        "compose",
        "exec",
        "-T",
        service,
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

    for svc in SERVICES:
        iface = _get_backbone_iface(svc)
        if not iface:
            raise RuntimeError(f"[{svc}] cross-AZ interface (172.28.10.x) not found")

        if action == "apply":
            netem_args = ["delay", f"{delay_ms}ms", f"{jitter_ms}ms"]
            if loss_pct > 0:
                netem_args.extend(["loss", f"{loss_pct}%"])
            subprocess.run(
                ["docker", "compose", "exec", "-T", svc, "tc", "qdisc", "replace", "dev", iface, "root", "netem", *netem_args],
                check=True,
            )
            print(f"[{svc}] applied on {iface}: delay={delay_ms}ms±{jitter_ms}ms loss={loss_pct}%")
        elif action == "clear":
            subprocess.run(
                ["docker", "compose", "exec", "-T", svc, "tc", "qdisc", "del", "dev", iface, "root"],
                check=False,
                stderr=subprocess.DEVNULL,
            )
            print(f"[{svc}] cleared netem on {iface}")
        elif action == "status":
            out = subprocess.check_output(
                ["docker", "compose", "exec", "-T", svc, "tc", "qdisc", "show", "dev", iface],
                text=True,
            ).strip()
            print(f"[{svc}] ({iface}): {out}")
        else:
            raise SystemExit("Usage: python scripts/netem.py [apply|clear|status] [delay_ms] [jitter_ms] [loss_pct]")


if __name__ == "__main__":
    main()
