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

## Step 2: Set a $1 AWS Budget Alarm (Protect Your Credits)
1. Sign in to **AWS Console** → search **Billing and Cost Management** → **Budgets** → **Create budget**.
2. Choose **Zero spend budget** (notifies you immediately if even **$0.01** is charged) OR **Monthly cost budget = $2.00** with your email alert.

---

## Step 3: Launch a Free-Tier EC2 Instance ($0.00 / No Credits Cut)
1. Open **EC2** → **Launch Instance**:
   - **Name:** `ce439-saga-cep`
   - **AMI:** `Ubuntu Server 24.04 LTS` (64-bit x86, **Free tier eligible**)
   - **Instance type:** Look specifically for the **`Free tier eligible`** badge:
     - Pick **`t2.micro`** or **`t3.micro`** (1 GB RAM — **750 hours/month FREE** in AWS Free Tier; `scripts/aws_setup.sh` automatically creates a 2 GB swapfile so all 10 containers run without running out of memory).
     - *(Do **not** pick `t3.medium` if you want $0 spend—`t3.medium` costs ~$0.0416/hr and cuts credits!)*
   - **Key pair:** Create a new key pair (RSA, `.pem`), click **Create key pair**, and save it to your PC (e.g., `Downloads\ce439-key.pem`).
   - **Network / Security Group (Firewall):**
     - Allow `SSH (22)` from **My IP**
     - Click **Add security group rule** → `Custom TCP`, Port **`8000`**, Source **`My IP`** *(for your live Saga Web Dashboard!)*
     - *(Optional for Jaeger & Prometheus UIs)* Add `Custom TCP` Ports **`9090`** and **`16686`** from **My IP**.
   - **Storage:** `20 GB` `gp3` (Free Tier includes up to **30 GB** EBS storage for $0!).
   - **Important:** Do **not** enable Elastic IP, NAT Gateway, or RDS (those cut credits!). Keep the default **Auto-assign public IP: Enable**.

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

### Cost Summary & How to Guarantee $0.00 Spend
- **Free Tier Rules (`$0.00`):**
  - Use **`t2.micro` or `t3.micro` (`Free tier eligible`)** — 750 hours/month free during your first 12 months on AWS (or covered by your AWS Free Tier credit).
  - Keep EBS disk `<= 30 GB` (`20 GB gp3` is free).
  - **Stop or Terminate** the EC2 instance when you finish your demo/viva (`Instance State → Terminate`) so nothing runs idle after your Free Tier window.
  - Never create NAT Gateways, Application Load Balancers, RDS, or unattached Elastic IPs (those cost money!).
- **Cost per 1 Million Requests (Mandatory Requirement #8):**
  - At single-node measured Choreography throughput (`22.1 req/s`), 1,000,000 requests take $1{,}000{,}000 / 22.1 \approx 12.57\text{ hours}$ ($\mathbf{\$0.00}$ on Free Tier, or $\mathbf{\$0.13}$ on pay-as-you-go `t3.micro` @ `$0.0104/hr`, or $\mathbf{\$0.52}$ on `t3.medium` @ `$0.0416/hr`).
