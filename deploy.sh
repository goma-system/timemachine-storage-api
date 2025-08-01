#!/bin/bash

set -e

echo "Building Docker images..."

# Build API server image
docker build -t timemachine-storage-api:latest .

# Build CLI executor image
docker build -t timemachine-cli-executor:latest ./cli-executor/

# k3s인 경우 이미지를 직접 로드
if command -v k3s &> /dev/null; then
    echo "Loading images into k3s..."
    docker save timemachine-storage-api:latest | sudo k3s ctr images import -
    docker save timemachine-cli-executor:latest | sudo k3s ctr images import -
fi

echo "Applying k3s manifests..."

# Apply in order
kubectl apply -f k3s/namespace.yaml
kubectl apply -f k3s/configmap.yaml
kubectl apply -f k3s/secret.yaml
kubectl apply -f k3s/cephfs-volume.yaml
kubectl apply -f k3s/redis.yaml
kubectl apply -f k3s/api-server.yaml
kubectl apply -f k3s/cli-executor.yaml

echo "Waiting for deployments to be ready..."
kubectl wait --for=condition=available --timeout=300s deployment/redis -n timemachine-storage
kubectl wait --for=condition=available --timeout=300s deployment/storage-api -n timemachine-storage

echo "Deployment completed!"
echo ""
echo "Check status with:"
echo "  kubectl get pods -n timemachine-storage"
echo ""
echo "View logs with:"
echo "  kubectl logs -f deployment/storage-api -n timemachine-storage"
echo "  kubectl logs -f daemonset/cli-executor -n timemachine-storage"
echo ""
echo "API endpoint:"
echo "  kubectl get ingress -n timemachine-storage"