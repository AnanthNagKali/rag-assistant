#!/bin/bash
# EC2 "User data" script for Amazon Linux 2023.
# Paste this into Advanced details -> User data when launching the instance.
# It runs once, as root, on the first boot, and prepares the server to run Docker containers.
set -euxo pipefail

dnf update -y
dnf install -y docker
systemctl enable --now docker
usermod -aG docker ec2-user        # lets ec2-user (and Jenkins over SSH) run docker without sudo

# Free-tier instances have 1-2 GB of RAM. A 1 GB swap file stops docker pulls
# and Python start-up from running out of memory.
if [ ! -f /swapfile ]; then
    dd if=/dev/zero of=/swapfile bs=1M count=1024
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
