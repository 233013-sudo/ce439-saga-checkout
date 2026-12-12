# AWS Deployment Guide (Budget Ceiling: < $40 Total)

This guide deploys the exact same 10-container system onto **AWS EC2** for under **$1–$3 total** (well below the $40 mandatory ceiling).

---

## Step 1: Push Your Local Project to GitHub
1. Create a new empty repository on **GitHub** (e.g., `ce439-saga-checkout`).
2. In your VS Code terminal on Windows, run:
   ```powershell
   cd "C:\Users\Hp\.gemini\antigravity\scratch\saga-checkout-cep"
   git add .
   git commit -m "Complete CE-439 Saga CEP ready for AWS"
   git remote add origin https://github.com/<YOUR-USERNAME>/ce439-saga-checkout.git
   git branch -M main
   git push -u origin main
   ```

---

## Step 2: Set a $10 AWS Billing Alarm (Safety Guard)
1. Sign in to **AWS Console** → search **Billing and Cost Management** → **Budgets** → **Create budget**.
2. Choose **Zero spend budget** or **Monthly cost budget = $10.00** with your email alert.

---

## Step 3: Launch an AWS EC2 Instance
1. Open **EC2** → **Launch Instance**:
   - **Name:** `ce439-saga-cep`
   - **AMI:** `Ubuntu Server 24.04 LTS` (64-bit x86)
   - **Instance type:** `t3.medium` (2 vCPU, 4 GB RAM — **$0.0416/hr**, so 10 hours = **$0.42**!)
     *(Optional multi-AZ setup: launch a 2nd `t3.small` in a second AZ `us-east-1b` if your examiner wants real multi-EC2 IPs, or run the 2-AZ simulated Docker topology on `t3.medium` + `tc netem`.)*
   - **Key pair:** Create/select a `.pem` key pair and save it to your PC.
   - **Storage:** `20 GB` `gp3`
   - **Security Group (Firewall):**
     - Allow `SSH (22)` from **My IP**
     - Allow `Custom TCP (8000, 9090, 16686)` from **My IP** *(for API, Prometheus, and Jaeger UI during your viva!)*

---

## Step 4: Deploy on EC2 with One Script
1. Connect via SSH from PowerShell (replace `<KEY.pem>` and `<EC2-PUBLIC-IP>`):
   ```powershell
   ssh -i path\to\KEY.pem ubuntu@<EC2-PUBLIC-IP>
   ```
2. Clone your repo and run the setup script:
   ```bash
   git clone https://github.com/<YOUR-USERNAME>/ce439-saga-checkout.git
   cd ce439-saga-checkout
   bash scripts/aws_setup.sh
   ```
   *(If `docker` says permission denied on the very first run, run `newgrp docker` and re-run `bash scripts/aws_setup.sh`.)*
3. *(Optional)* Run the full 45-run fault campaign and 10,120-case Hypothesis proof directly on AWS:
   ```bash
   python3 scripts/run_campaign.py
   docker run --rm --entrypoint pytest saga-checkout-cep-orchestrator:latest -v --hypothesis-show-statistics
   ```

---

## Step 5: Stop/Terminate After Your Demo (Keep Spend < $3)
- When finished testing or after your viva, go to **AWS EC2 Console → Instances → Instance State → Terminate (or Stop)** so you stop paying the $0.0416/hr charge!

### Cost Summary & Cost per 1 Million Requests (Mandatory Requirement #8)
- **Local Development & Testing Spend:** **$0.00**
- **AWS EC2 (`t3.medium` @ $0.0416/hr for ~12 hrs + 20 GB EBS pro-rated):** **~$0.60 total** (under $40 ceiling by 98%!)
- **Cost per 1 Million Requests:**
  - At single-node measured Choreography throughput (`22.1 req/s`), 1,000,000 requests take $1{,}000{,}000 / 22.1 \approx 12.57\text{ hours}$ on `t3.medium` ($0.0416/hr) $\Rightarrow \mathbf{\$0.52\text{ per 1M requests}}$ (and ~$1.02 per 1M requests in durable Orchestration mode at `11.3 req/s` — or ~$0.25–$0.40 per 1M when horizontally scaled across stateless API workers with sharded SKUs).
