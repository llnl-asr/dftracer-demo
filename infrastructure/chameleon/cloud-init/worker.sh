#!/bin/bash
# cloud-init user_data for a hub worker node. chihub fills in the @@...@@ values.
# Joins the head's k3s cluster as an agent, so user notebook pods can run here.
set -euxo pipefail
exec > >(tee -a /var/log/dftracer-hub-setup.log) 2>&1

HEAD_IP='@@HEAD_IP@@'
K3S_TOKEN='@@K3S_TOKEN@@'
K3S_VERSION='@@K3S_VERSION@@'

IFACE=$(ip -4 route show default | awk '{print $5; exit}')
NODE_IP=$(ip -4 -o addr show dev "$IFACE" | awk '{split($4, a, "/"); print a[1]; exit}')

# Chameleon's Ubuntu images run firewalld, which rejects traffic between pods ("No route to
# host"). Trust the pod and service networks and the node subnet, as k3s's docs advise, and let
# the web ports in. Done before k3s starts: a firewalld reload wipes k3s's own rules.
if systemctl is-active --quiet firewalld; then
  NODE_NET=$(ip -4 route show dev "$IFACE" scope link | awk '{print $1; exit}')
  for src in 10.42.0.0/16 10.43.0.0/16 "$NODE_NET"; do
    firewall-cmd -q --permanent --zone=trusted --add-source="$src"
  done
  firewall-cmd -q --permanent --zone=public --add-service=http --add-service=https
  firewall-cmd -q --reload
fi

# The head boots at about the same time: wait for its k3s server before joining.
until curl -sk --max-time 5 "https://${HEAD_IP}:6443/ping" | grep -q pong; do sleep 15; done

curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$K3S_VERSION" K3S_URL="https://${HEAD_IP}:6443" \
  K3S_TOKEN="$K3S_TOKEN" sh -s - agent --node-ip "$NODE_IP" --flannel-iface "$IFACE"
