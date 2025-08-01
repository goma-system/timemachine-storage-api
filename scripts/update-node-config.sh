#!/bin/bash

# Script to update node configuration in Kubernetes
# Usage: ./update-node-config.sh [config-file]

set -e

NAMESPACE="timemachine-storage"
CONFIG_NAME="node-config"

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <config-file>"
    echo ""
    echo "Available example configs:"
    echo "  k3s/node-config-examples.yaml (contains multiple examples)"
    echo ""
    echo "Or create custom config file with format:"
    echo '{'
    echo '  "node-id": {'
    echo '    "hostname": "hostname.example.com",'
    echo '    "max_users": 1000,'
    echo '  }'
    echo '}'
    exit 1
fi

CONFIG_FILE="$1"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "Error: Config file '$CONFIG_FILE' not found"
    exit 1
fi

echo "Validating JSON configuration..."
if ! jq empty "$CONFIG_FILE" 2>/dev/null; then
    echo "Error: Invalid JSON in config file"
    exit 1
fi

echo "Validating required fields..."
REQUIRED_FIELDS=("hostname" "max_users")
for node in $(jq -r 'keys[]' "$CONFIG_FILE"); do
    for field in "${REQUIRED_FIELDS[@]}"; do
        if ! jq -e ".\"$node\".\"$field\"" "$CONFIG_FILE" >/dev/null; then
            echo "Error: Node '$node' missing required field '$field'"
            exit 1
        fi
    done
    
    # Validate max_users is positive integer
    max_users=$(jq -r ".\"$node\".max_users" "$CONFIG_FILE")
    if ! [[ "$max_users" =~ ^[1-9][0-9]*$ ]]; then
        echo "Error: Node '$node' max_users must be a positive integer"
        exit 1
    fi
done

echo "Configuration valid. Updating ConfigMap..."

# Create temporary ConfigMap YAML
cat > /tmp/node-config.yaml <<EOF
apiVersion: v1
kind: ConfigMap
metadata:
  name: $CONFIG_NAME
  namespace: $NAMESPACE
data:
  STATIC_NODE_CONFIG: |
$(cat "$CONFIG_FILE" | sed 's/^/    /')
EOF

# Apply the configuration
kubectl apply -f /tmp/node-config.yaml

# Clean up
rm /tmp/node-config.yaml

echo "Node configuration updated successfully!"
echo ""
echo "To apply changes, restart the API server pods:"
echo "  kubectl rollout restart deployment/storage-api -n $NAMESPACE"
echo ""
echo "Check current configuration:"
echo "  kubectl get configmap $CONFIG_NAME -n $NAMESPACE -o yaml"