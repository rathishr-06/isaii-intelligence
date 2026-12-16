#!/bin/bash
# Paste this whole file into Oracle "Create instance" → Show advanced options →
# Management → Initialization script → "Paste cloud-init script".
# The VM then installs Isaii Intelligence by itself on first boot (≈15–25 min).
# Progress log on the VM: /var/log/isaii-setup.log
curl -fsSL https://raw.githubusercontent.com/rathishr-06/isaii-intelligence/main/deploy/oracle/setup.sh -o /root/isaii-setup.sh
bash /root/isaii-setup.sh > /var/log/isaii-setup.log 2>&1
