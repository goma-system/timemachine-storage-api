# k3s Deployment Guide

## Directory Structure

```
k3s/
├── namespace.yaml          # Namespace definition
├── configmap.yaml         # Main config + Node config
├── secret.yaml           # Firebase credentials
├── redis.yaml            # Redis for task queue
├── api-server.yaml       # Main API server
├── cli-executor.yaml     # CLI executor DaemonSet
├── cephfs-volume.yaml    # CephFS storage
├── node-config-examples.yaml # Example configurations
└── k3s-notes.yaml        # k3s specific notes
```

## Quick Deploy

```bash
# From project root
./deploy.sh
```

## Manual Deploy

```bash
# Apply manifests in order
kubectl apply -f k3s/namespace.yaml
kubectl apply -f k3s/configmap.yaml
kubectl apply -f k3s/secret.yaml
kubectl apply -f k3s/cephfs-volume.yaml
kubectl apply -f k3s/redis.yaml
kubectl apply -f k3s/api-server.yaml
kubectl apply -f k3s/cli-executor.yaml
```

## Configuration

### 1. Firebase Credentials
Update `k3s/secret.yaml` with your Firebase service account JSON:
```bash
base64 -w 0 firebase-service-account.json
```

### 2. Node Configuration  
Update `k3s/configmap.yaml` with your actual Samba server hostnames:
```json
{
  "samba-node-1": {
    "hostname": "your-actual-server1.com",
    "max_users": 1000
  }
}
```

### 3. CephFS Storage
Update `k3s/cephfs-volume.yaml` with your Ceph cluster details:
- Monitor addresses
- Ceph admin key
- Path configuration

## k3s Specific Features

- **Traefik Ingress**: Built-in ingress controller
- **Local Storage**: Can use local-path-provisioner
- **Image Loading**: Direct image import via `k3s ctr`
- **Lightweight**: Lower resource requirements

## Monitoring

```bash
# Check pod status
kubectl get pods -n timemachine-storage

# View logs
kubectl logs -f deployment/storage-api -n timemachine-storage
kubectl logs -f daemonset/cli-executor -n timemachine-storage

# Check ingress
kubectl get ingress -n timemachine-storage
```