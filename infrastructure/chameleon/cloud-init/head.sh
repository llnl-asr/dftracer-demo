#!/bin/bash
# cloud-init user_data for the hub's head node. chihub fills in the @@...@@ values.
#
# Installs a k3s server and installs JupyterHub on it with Helm. The notebook image comes
# straight from Docker Hub; every node pulls it itself.
# Progress:  cat /var/lib/dftracer-hub/status      Log:  /var/log/dftracer-hub-setup.log
set -euxo pipefail
exec > >(tee -a /var/log/dftracer-hub-setup.log) 2>&1

K3S_TOKEN='@@K3S_TOKEN@@'
K3S_VERSION='@@K3S_VERSION@@'
Z2JH_VERSION='@@Z2JH_VERSION@@'
# jupyterhub/values.yaml with the image and passwords filled in, base64-encoded.
HUB_VALUES_B64='@@HUB_VALUES_B64@@'
# <a-b-c-d>.sslip.io for HTTPS (empty: plain HTTP), and the optional Let's Encrypt contact.
HTTPS_HOST='@@HTTPS_HOST@@'
LETSENCRYPT_EMAIL='@@LETSENCRYPT_EMAIL@@'
# From `up --users`: at most this many users per node (0: the values' own CPU guarantee).
USERS_PER_NODE='@@USERS_PER_NODE@@'
SYSTEM_CPUS='@@SYSTEM_CPUS@@'
CPU_LIMIT='@@CPU_LIMIT@@'

STATE=/var/lib/dftracer-hub
mkdir -p "$STATE"
status() { echo "$(date -u +%H:%M:%SZ) $*" > "$STATE/status"; }
trap 'status "FAILED at line $LINENO: see /var/log/dftracer-hub-setup.log"' ERR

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

# The values hold the hub passwords: readable by root only.
umask 077
echo "$HUB_VALUES_B64" | base64 -d > /root/hub-values.yaml
umask 022
if [ "$USERS_PER_NODE" -gt 0 ]; then
  # Guarantee each user enough CPU that the scheduler puts at most USERS_PER_NODE on a node.
  read -r GUAR LIM < <(python3 -c "import math,os; g=max(0.5, math.floor((os.cpu_count()-$SYSTEM_CPUS)/$USERS_PER_NODE*10)/10); print(g, max($CPU_LIMIT, g))")
  sed -i "s/CPU_GUARANTEE_AT_BOOT/$GUAR/; s/CPU_LIMIT_AT_BOOT/$LIM/" /root/hub-values.yaml
  echo "users per node: $USERS_PER_NODE, CPU guarantee $GUAR, limit $LIM ($(nproc) CPUs)"
fi

status "installing k3s server"
# Traefik is disabled: JupyterHub's proxy takes port 80 through k3s's service load balancer.
for attempt in 1 2 3; do
  curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="$K3S_VERSION" K3S_TOKEN="$K3S_TOKEN" sh -s - server \
    --disable traefik --node-ip "$NODE_IP" --flannel-iface "$IFACE" --write-kubeconfig-mode 644 && break
  [ "$attempt" = 3 ] && exit 1
  sleep 30
done
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
echo 'export KUBECONFIG=/etc/rancher/k3s/k3s.yaml' >> /home/cc/.bashrc
until kubectl get nodes >/dev/null 2>&1; do sleep 5; done

kubectl create namespace jhub --dry-run=client -o yaml | kubectl apply -f -

# HTTPS: get a Let's Encrypt certificate for <a-b-c-d>.sslip.io with certbot while port 80 is
# still free (the hub's proxy takes it once installed), and hand it to the hub as hub-tls.
# The floating IP is attached only after this node is up, so keep retrying for a while.
# No certificate after 30 minutes: serve plain HTTP rather than no hub at all.
EXTRA=()
if [ -n "$HTTPS_HOST" ]; then
  status "getting an HTTPS certificate for $HTTPS_HOST"
  { apt-get -o DPkg::Lock::Timeout=600 update -qq &&
    DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y -qq certbot; } || true
  if [ -n "$LETSENCRYPT_EMAIL" ]; then WHO=(-m "$LETSENCRYPT_EMAIL"); else WHO=(--register-unsafely-without-email); fi
  CERT=/etc/letsencrypt/live/$HTTPS_HOST
  for attempt in $(seq 1 30); do
    command -v certbot >/dev/null || break
    certbot certonly --standalone -d "$HTTPS_HOST" "${WHO[@]}" --agree-tos --non-interactive && break
    sleep 60
  done
  if [ -s "$CERT/fullchain.pem" ]; then
    kubectl -n jhub create secret tls hub-tls --cert="$CERT/fullchain.pem" --key="$CERT/privkey.pem" \
      --dry-run=client -o yaml | kubectl apply -f -
  else
    echo "no certificate for $HTTPS_HOST: serving plain HTTP"
    EXTRA=(--set proxy.https.enabled=false)
  fi
fi

status "installing helm and JupyterHub (pulls the notebook image on every node)"
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
helm repo add jupyterhub https://hub.jupyter.org/helm-chart/
helm repo update
helm upgrade --install dftracer-hub jupyterhub/jupyterhub \
  --namespace jhub --version "$Z2JH_VERSION" \
  --values /root/hub-values.yaml "${EXTRA[@]}" --timeout 45m --wait

# Extending a lease can give it a different floating IP, and so a new sslip.io name. After
# `chihub extend` attaches the new IP, `sudo dftracer-hub-rehost <a-b-c-d>.sslip.io` gets a
# certificate for the new name and points the hub at it.
cat > /usr/local/sbin/dftracer-hub-rehost <<'REHOST'
#!/bin/bash
set -euo pipefail
HOST=${1:?usage: dftracer-hub-rehost <a-b-c-d>.sslip.io}
export KUBECONFIG=/etc/rancher/k3s/k3s.yaml
command -v certbot >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq certbot
if [ ! -s "/etc/letsencrypt/live/$HOST/fullchain.pem" ]; then
  # certbot answers on port 80, which the hub's proxy holds while its service is a LoadBalancer
  kubectl -n jhub patch svc proxy-public -p '{"spec":{"type":"ClusterIP"}}'
  for i in $(seq 1 30); do ss -ltn | grep -q ':80 ' || break; sleep 2; done
  certbot certonly --standalone -d "$HOST" --register-unsafely-without-email --agree-tos --non-interactive \
    || { kubectl -n jhub patch svc proxy-public -p '{"spec":{"type":"LoadBalancer"}}'; exit 1; }
fi
kubectl -n jhub create secret tls hub-tls --cert="/etc/letsencrypt/live/$HOST/fullchain.pem" \
  --key="/etc/letsencrypt/live/$HOST/privkey.pem" --dry-run=client -o yaml | kubectl apply -f -
helm upgrade dftracer-hub jupyterhub --repo https://hub.jupyter.org/helm-chart/ -n jhub \
  --version "$(helm -n jhub list -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["chart"].split("-")[-1])')" \
  --reuse-values --set proxy.service.type=LoadBalancer --set proxy.https.enabled=true \
  --set proxy.https.type=secret --set "proxy.https.hosts={$HOST}" --set proxy.https.secret.name=hub-tls --wait
kubectl -n jhub rollout restart deploy/proxy && kubectl -n jhub rollout status deploy/proxy --timeout=180s
kubectl -n jhub rollout restart deploy/hub && kubectl -n jhub rollout status deploy/hub --timeout=300s
echo "hub now at https://$HOST"
REHOST
chmod 755 /usr/local/sbin/dftracer-hub-rehost

if [ ${#EXTRA[@]} -gt 0 ]; then status "ready (plain HTTP: no certificate)"; else status "ready"; fi
