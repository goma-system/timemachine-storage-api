# Time Machine Storage API

Kubernetes-based API server for managing Time Machine storage allocations on CephFS with Samba.

## Architecture

```
Client App (Firebase Auth) → Storage API → Redis Queue → CLI Executors → CephFS + Samba
```

## Components

- **Storage API Server**: FastAPI with Firebase Auth integration
- **CLI Executors**: DaemonSet pods that execute system commands on each node
- **Redis**: Message queue for task distribution
- **CephFS**: Distributed storage backend
- **Samba**: SMB/CIFS server per node

## Prerequisites

1. k3s cluster
2. CephFS cluster and mount
3. Firebase project with service account
4. Samba servers running on storage nodes

## Quick Start

1. **Configure Firebase**:
   ```bash
   # Replace the base64 encoded Firebase key in k3s/secret.yaml
   base64 -w 0 firebase-service-account.json
   ```

2. **Configure CephFS**:
   ```bash
   # Update k3s/cephfs-volume.yaml with your Ceph cluster details
   # Update CephFS monitors, path, and auth key
   ```

3. **Deploy**:
   ```bash
   ./deploy.sh
   ```

## API Endpoints

### POST /api/v1/storage/allocate
Allocate Time Machine storage for a user.

**Headers:**
```
Authorization: Bearer <firebase-id-token>
```

**Request:**
```json
{
  "quota_gb": 250,
  "password": "samba-password"
}
```

**Response:**
```json
{
  "smb_endpoint": "smb://node1.storage.local/timetree",
  "username": "firebase-uid",
  "quota_gb": 250,
  "created_at": "2024-01-01T00:00:00Z",
  "task_id": "uuid"
}
```

**Error Responses:**
- `409 Conflict`: Storage already allocated for this user
- `503 Service Unavailable`: All storage nodes at maximum capacity

### GET /api/v1/storage/usage
Get current storage usage.

**Response:**
```json
{
  "used_gb": 45.2,
  "quota_gb": 250,
  "usage_percent": 18.08,
  "last_updated": "2024-01-01T00:00:00Z"
}
```

### GET /api/v1/storage/info
Get storage allocation info.

**Response:**
```json
{
  "smb_endpoint": "smb://node1.storage.local/timetree",
  "username": "firebase-uid",
  "node_id": "node1",
  "status": "active"
}
```

### DELETE /api/v1/storage/deallocate
Deallocate and cleanup user storage.

**Response:**
```json
{
  "status": "cleanup_initiated",
  "task_id": "uuid"
}
```

### GET /api/v1/tasks/{task_id}
Get task execution status.

**Response:**
```json
{
  "task_id": "uuid",
  "status": "completed",
  "created_at": "2024-01-01T00:00:00Z",
  "completed_at": "2024-01-01T00:01:00Z",
  "error": null
}
```

## Configuration

### Environment Variables

- `FIREBASE_CREDENTIALS_PATH`: Path to Firebase service account JSON
- `REDIS_URL`: Redis connection URL
- `CEPHFS_PATH`: CephFS mount path
- `STATIC_NODE_CONFIG`: JSON configuration for storage nodes (from ConfigMap)

### Node Configuration

Node configuration is managed via k3s ConfigMap (`node-config`):

```json
{
  "samba-node-1": {
    "hostname": "samba-node1.storage.local",
    "max_users": 1000,
    "static_id": "samba-node-1-2024"
  },
  "samba-node-2": {
    "hostname": "samba-node2.storage.local", 
    "max_users": 1500,
    "static_id": "samba-node-2-2024"
  }
}
```

#### Managing Node Configuration

```bash
# Update node configuration
./scripts/update-node-config.sh my-nodes.json

# Validate configuration
./scripts/validate-node-config.py my-nodes.json

# Apply changes (restart API pods)
kubectl rollout restart deployment/storage-api -n timemachine-storage
```

## Security

- Firebase ID token authentication
- Minimal sudo privileges for CLI executors
- User isolation with Linux users and directory permissions
- CephFS quotas for storage limits

## Monitoring

- Health endpoint: `GET /health`
- Node status: `GET /api/v1/admin/nodes`
- Structured logging with task tracking

## Development

```bash
# Run API server locally
cd timemachine-storage-api
pip install -r requirements.txt
python -m app.main

# Run CLI executor locally
cd cli-executor
pip install -r requirements.txt
NODE_ID=node1 python worker.py
```

## Deployment Notes

1. **CephFS Volume**: Update `k3s/cephfs-volume.yaml` with your Ceph cluster configuration
2. **Firebase Secret**: Replace the base64 encoded Firebase service account key
3. **Ingress**: Configure the ingress with your domain and TLS certificates
4. **Node Hostnames**: Update ConfigMap with actual Samba server hostnames
5. **Sudoers**: The CLI executor requires privileged access for system commands

## Troubleshooting

```bash
# Check pod status
kubectl get pods -n timemachine-storage

# View API logs
kubectl logs -f deployment/storage-api -n timemachine-storage

# View CLI executor logs
kubectl logs -f daemonset/cli-executor -n timemachine-storage

# Check Redis queue
kubectl exec -it deployment/redis -n timemachine-storage -- redis-cli
> LLEN tasks:node1
> LRANGE tasks:node1 0 -1
```