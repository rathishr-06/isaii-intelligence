# Deploying on an Oracle Cloud Always Free VM (24/7, free)

This runs the whole app (FastAPI, Ollama with `qwen2.5:3b` and `nomic-embed-text`, and ChromaDB)
on one free Oracle Cloud VM, with a free HTTPS address like
`https://203-0-113-10.sslip.io`. The code is unchanged. A single script does the
server setup: [`deploy/oracle/setup.sh`](../deploy/oracle/setup.sh).

```
Browser ──https──▶ Caddy (:443, Let's Encrypt) ──▶ uvicorn 127.0.0.1:8000 (isaii service) ──▶ Ollama 127.0.0.1:11434
                                                                     └──▶ ChromaDB /var/lib/isaii/chroma_db
```

## Things to know first

- **Free, but it needs a card.** Oracle asks for a credit or debit card to verify sign-up. Always Free
  resources are not charged. Stay on the free account; do not upgrade to "Pay As You Go".
- **Home region cannot be changed later.** Pick one close to you, e.g. *India South (Hyderabad)* or
  *India West (Mumbai)*.
- **"Out of capacity"** is common for the free ARM VM. See [Troubleshooting](#troubleshooting).
- **Idle VMs can be reclaimed.** Oracle may stop Always Free VMs that stay almost completely idle
  for 7 days. Use the app now and then, or check the console if it stops answering.
- **Fully open.** Anyone with the address can ask questions, upload documents and crawl websites.
  To add a password, see [Optional: add a password](#optional-add-a-password).
- **Speed.** Answers run on CPU (4 ARM cores). Expect roughly 10–40 seconds per answer. The
  first question after a restart is slower while the model loads.

## Fastest path (no SSH, no commands)

1. Create the account (Step 1).
2. In the *Create instance* form (Step 2), also open **Show advanced options → Management →
   Initialization script → Paste cloud-init script** and paste the whole of
   [`deploy/oracle/cloud-init.sh`](../deploy/oracle/cloud-init.sh).
3. Open ports 80/443 (Step 3).
4. Wait 20–25 minutes after the VM shows *Running*, then open
   `https://<public-ip-with-dashes>.sslip.io` (for IP `203.0.113.10` that is
   `https://203-0-113-10.sslip.io`).

Steps 4–5 below are only needed if you skipped the initialization script, or to look at logs
(`sudo tail -f /var/log/isaii-setup.log`).

## Step 1: Create the account

1. Go to <https://www.oracle.com/cloud/free/> → **Start for free**.
2. Fill in the form, choose your **home region**, and verify your card and phone.
3. Wait for the "account ready" email (it can take a few minutes), then sign in to the console.

## Step 2: Create the VM

Console → ☰ menu → **Compute → Instances → Create instance**.

| Setting | Value |
|---|---|
| Name | `isaii` |
| Image | **Change image** → **Canonical Ubuntu** → **24.04** (not "Minimal") |
| Shape | **Change shape** → **Ampere** → `VM.Standard.A1.Flex` → **4 OCPUs, 24 GB memory** (shows "Always Free-eligible") |
| Networking | Keep "Create new virtual cloud network" and "public subnet"; **Assign a public IPv4 address: Yes** |
| SSH keys | **Generate a key pair for me** → **Download private key** (keep this file safe; you cannot download it again) |
| Boot volume | Default (≈47 GB) is enough |

Click **Create**. When the state turns **Running**, copy the **Public IP address**
from the instance page (e.g. `203.0.113.10`).

## Step 3: Open ports 80 and 443

The VM is behind Oracle's network firewall ("Security List"). Allow web traffic:

1. On the instance page, click the **Subnet** link (under *Primary VNIC*).
2. Open **Security** (or **Security Lists**) → click the **Default Security List**.
3. **Add Ingress Rules**:
   - Source CIDR: `0.0.0.0/0`
   - IP Protocol: `TCP`
   - Destination Port Range: `80,443`
4. **Add Ingress Rules** (save).

The script opens the same ports in the VM's own firewall.

## Step 4: Connect with SSH (Windows PowerShell)

Windows refuses keys that other users can read, so first make the key private
(change the file name to yours):

```powershell
$key = "$HOME\Downloads\ssh-key-2026-12-16.key"
```
```powershell
icacls $key /inheritance:r
```
```powershell
icacls $key /grant:r "$($env:USERNAME):(R)"
```

Connect (use your public IP):

```powershell
ssh -i $key ubuntu@203.0.113.10
```

Type `yes` the first time. The prompt changes to `ubuntu@isaii:~$`, which means you are on the server.

## Step 5: Run the setup script (on the server)

```bash
curl -fsSL https://raw.githubusercontent.com/rathishr-06/isaii-intelligence/main/deploy/oracle/setup.sh -o setup.sh
```
```bash
sudo bash setup.sh
```

It takes about 10–20 minutes, mostly for downloading the models (≈3 GB). At the end it prints:

```
 Done. Open:  https://203-0-113-10.sslip.io
```

Open that address. The first load can take up to a minute while the HTTPS certificate is
issued. You can now close PowerShell: the app keeps running, and it restarts by itself after a reboot.

## Updating to the latest code

After pushing changes to GitHub, SSH in and run:

```bash
sudo bash /opt/isaii/deploy/oracle/setup.sh
```

It pulls `main`, reinstalls requirements if needed, and restarts the app. Your indexed
documents in `/var/lib/isaii/chroma_db` are kept.

## Useful commands (on the server)

| What | Command |
|---|---|
| App status | `sudo systemctl status isaii` |
| App logs (live) | `sudo journalctl -u isaii -f` |
| Restart app | `sudo systemctl restart isaii` |
| HTTPS / certificate logs | `sudo journalctl -u caddy -n 50` |
| Ollama logs | `sudo journalctl -u ollama -n 50` |
| Models present | `ollama list` |
| Health check | `curl -s http://127.0.0.1:8000/health` |

## Optional: add a password

Caddy can ask for a username and password before showing the app. On the server:

```bash
caddy hash-password
```

Type a password twice and copy the hash it prints. Then edit the Caddyfile:

```bash
sudo nano /etc/caddy/Caddyfile
```

so it looks like this (your address, your username, the hash you copied):

```
203-0-113-10.sslip.io {
	basic_auth {
		demo PASTE_THE_HASH_HERE
	}
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
```

```bash
sudo systemctl reload caddy
```

Note: re-running `setup.sh` rewrites the Caddyfile, so add the block again after updating.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Out of capacity for shape VM.Standard.A1.Flex" | Try another **Availability domain** in the create form, use **2 OCPUs / 12 GB** (still enough), or retry later (often works at night) |
| SSH: `UNPROTECTED PRIVATE KEY FILE` / `bad permissions` | Run the two `icacls` commands in Step 4 |
| SSH: `Connection timed out` | Wrong IP, or the instance is not *Running* yet |
| Browser: site can't be reached / times out | Port 80/443 rule missing in the Security List (Step 3) |
| Browser: certificate / "not secure" error right after setup | Wait a minute and reload; check `sudo journalctl -u caddy -n 50` |
| `502 Bad Gateway` | The app is not running: `sudo systemctl status isaii`, then `sudo journalctl -u isaii -n 50` |
| Chat says the model is unavailable | `ollama list`; if a model is missing: `sudo ollama pull qwen2.5:3b` |
| Script says it could not detect the public IP | `sudo bash setup.sh <your-public-ip>` |

## What was and was not tested

- The script passes `bash -n` and `shellcheck`.
- The app's behaviour behind a reverse proxy (different host name, HTTPS in front) was
  checked locally.
- The full script has **not** been run on a real Oracle VM from the development
  environment, because ollama.com and Oracle are not reachable from there. The first real run
  is yours. If a step fails, the script stops and prints which step it was.
