#!/bin/bash
# Runs on the hub's head node (as root). For each user count K, starts K pods at once on one
# node, each a participant running the whole tutorial notebook with the participants' CPU and
# memory limits, and records per-cell times and the node's CPU and memory use.
#
#   sudo bash bench.sh [IMAGE] [NODE] [K ...]
#   sudo NODE_TYPE=compute_cascadelake bash bench.sh docker.io/hdevarajan92/dftracer-tutorial:latest "" 1 8 16 24 32
#
# The code is cloned from DFTRACER_DEMO_REPO at DFTRACER_DEMO_REF (default develop) in each pod.
# Results: ./results/<node type>/k<K>/ (pod logs, node samples). Analyse with analyze.py.
set -euo pipefail
export KUBECONFIG=${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=${1:-docker.io/hdevarajan92/dftracer-tutorial:latest}
NODE=${2:-}
shift 2 2>/dev/null || shift $#
LEVELS=${*:-1 4 8 16 24 32 40 48}
NS=dftracer-bench
# Same limits as singleuser in jupyterhub/values.yaml.
CPU_REQ=${CPU_REQ:-1}; CPU_LIM=${CPU_LIM:-4}; MEM_REQ=${MEM_REQ:-2G}; MEM_LIM=${MEM_LIM:-8G}
TIMEOUT_S=${TIMEOUT_S:-3600}

[ -n "$NODE" ] || NODE=$(kubectl get nodes -o jsonpath='{.items[0].metadata.name}')
TYPE=${NODE_TYPE:-$(kubectl get node "$NODE" -o jsonpath='{.metadata.labels.node\.kubernetes\.io/instance-type}')}
[ -n "$TYPE" ] || TYPE=$NODE
OUT=$HERE/results/$TYPE
mkdir -p "$OUT"
{
  echo "node=$NODE image=$IMAGE cpu=$CPU_REQ/$CPU_LIM mem=$MEM_REQ/$MEM_LIM"
  echo "threads=$(nproc) mem_gb=$(free -g | awk '/Mem:/{print $2}')"
  lscpu | grep -m1 'Model name'
} > "$OUT/node.txt"

kubectl create namespace $NS --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n $NS create configmap bench-user --from-file=user.sh="$HERE/user.sh" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

pod() {  # name
  cat <<EOF
apiVersion: v1
kind: Pod
metadata: {name: $1, labels: {app: dftracer-bench}}
spec:
  nodeName: $NODE
  restartPolicy: Never
  containers:
  - name: user
    image: $IMAGE
    imagePullPolicy: IfNotPresent
    command: ["bash", "/bench/user.sh"]
    env: [{name: HOME, value: /home/jovyan}, {name: DFTRACER_DEMO_REPO, value: "${DFTRACER_DEMO_REPO:-https://github.com/llnl-asr/dftracer-demo.git}"}, {name: DFTRACER_DEMO_REF, value: "${DFTRACER_DEMO_REF:-develop}"}]
    resources:
      requests: {cpu: "$CPU_REQ", memory: "$MEM_REQ"}
      limits: {cpu: "$CPU_LIM", memory: "$MEM_LIM"}
    volumeMounts:
    - {name: bench, mountPath: /bench}
    - {name: home, mountPath: /home/jovyan}
    - {name: shm, mountPath: /dev/shm}
  volumes:
  - {name: bench, configMap: {name: bench-user}}
  - {name: home, emptyDir: {}}
  - {name: shm, emptyDir: {medium: Memory, sizeLimit: 2Gi}}
---
EOF
}

for K in $LEVELS; do
  D=$OUT/k$K; rm -rf "${D:?}"; mkdir -p "$D"
  echo "== K=$K users on $NODE"
  kubectl -n $NS delete pod -l app=dftracer-bench --wait=true >/dev/null 2>&1 || true
  for i in $(seq 1 "$K"); do pod "u$i"; done | kubectl -n $NS apply -f - >/dev/null
  START=$(date +%s)
  while :; do
    kubectl top node "$NODE" --no-headers 2>/dev/null | awk -v t=$(( $(date +%s) - START )) '{print t, $2, $3, $4, $5}' >> "$D/node-usage.txt" || true
    PHASES=$(kubectl -n $NS get pods -l app=dftracer-bench -o jsonpath='{range .items[*]}{.status.phase}{"\n"}{end}')
    DONE=$(printf '%s\n' "$PHASES" | grep -cE '^(Succeeded|Failed)$' || true)
    [ "$DONE" -ge "$K" ] && break
    if [ $(( $(date +%s) - START )) -gt "$TIMEOUT_S" ]; then echo "   timeout"; break; fi
    sleep 15
  done
  echo "   done in $(( $(date +%s) - START ))s"
  for i in $(seq 1 "$K"); do
    kubectl -n $NS logs "u$i" > "$D/u$i.log" 2>&1 || true
    kubectl -n $NS get pod "u$i" -o jsonpath='{.status.phase} {.status.containerStatuses[0].state.terminated.reason}{"\n"}' > "$D/u$i.status" 2>/dev/null || true
  done
  kubectl -n $NS delete pod -l app=dftracer-bench --wait=true >/dev/null
done
kubectl delete namespace $NS --wait=false >/dev/null
echo "results in $OUT"
