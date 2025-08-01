import hashlib
import redis
import json
import os
import time
from typing import Dict, List, Optional, Set
from datetime import datetime, timedelta
import structlog
from .firestore_client import firestore_client
from .exceptions import StorageCapacityException, NodeUnavailableException

logger = structlog.get_logger()

class StaticNodeSelector:
    """
    Static, consistent user-node mapping that survives node failures.
    Uses Firestore for persistent storage and consistent hashing for stable mapping.
    Redis only used for task queue and temporary heartbeats.
    """
    
    def __init__(self):
        self.redis_client = redis.Redis.from_url(
            os.getenv("REDIS_URL")
        )
        self.ring_size = 4096  # Consistent hash ring size
        self.node_replicas = 100  # Virtual nodes per physical node
        
        # Static node configuration - NEVER changes during runtime
        self.static_nodes = self._load_static_node_config()
        self.hash_ring = self._build_consistent_hash_ring()
        
        logger.info("Static node selector initialized with Firestore persistence", 
                   nodes=list(self.static_nodes.keys()))
    
    def _load_static_node_config(self) -> Dict[str, Dict]:
        """Load static node configuration from environment variables"""
        config_str = os.getenv("STATIC_NODE_CONFIG")
        
        if not config_str:
            logger.error("STATIC_NODE_CONFIG environment variable is required")
            raise RuntimeError("STATIC_NODE_CONFIG environment variable not found")
        
        try:
            config = json.loads(config_str)
            
            # Validate configuration
            if not isinstance(config, dict) or len(config) == 0:
                raise ValueError("Node configuration must be a non-empty dictionary")
            
            for node_id, node_config in config.items():
                required_fields = ["hostname", "max_users"]
                for field in required_fields:
                    if field not in node_config:
                        raise ValueError(f"Node {node_id} missing required field: {field}")
                
                if not isinstance(node_config["max_users"], int) or node_config["max_users"] <= 0:
                    raise ValueError(f"Node {node_id} max_users must be a positive integer")
            
            logger.info("Loaded node configuration", 
                       nodes=list(config.keys()),
                       total_capacity=sum(n["max_users"] for n in config.values()))
            
            return config
            
        except json.JSONDecodeError as e:
            logger.error("Invalid JSON in STATIC_NODE_CONFIG", error=str(e))
            raise RuntimeError(f"Invalid JSON in STATIC_NODE_CONFIG: {e}")
        except ValueError as e:
            logger.error("Invalid node configuration", error=str(e))
            raise RuntimeError(f"Invalid node configuration: {e}")
    
    def _build_consistent_hash_ring(self) -> Dict[int, str]:
        """Build consistent hash ring with virtual nodes"""
        ring = {}
        
        for node_id in self.static_nodes.keys():
            for i in range(self.node_replicas):
                virtual_key = f"{node_id}:{i}"
                hash_val = int(hashlib.md5(virtual_key.encode()).hexdigest(), 16)
                ring_pos = hash_val % self.ring_size
                ring[ring_pos] = node_id
        
        return dict(sorted(ring.items()))
    
    def get_assigned_node_for_user(self, user_id: str) -> Optional[str]:
        """Get the already assigned node for a user (from Firestore)"""
        try:
            assigned_node = firestore_client.get_user_node_mapping(user_id)
            if assigned_node:
                # Verify node still exists in static config
                if assigned_node in self.static_nodes:
                    return assigned_node
                else:
                    logger.warning("User assigned to non-existent node", 
                                 user_id=user_id, node_id=assigned_node)
            return None
        except Exception as e:
            logger.error("Failed to get user node mapping", user_id=user_id, error=str(e))
            return None
    
    def assign_node_to_user(self, user_id: str) -> str:
        """
        Assign a node to user using consistent hashing.
        This mapping is PERMANENT and stored in Redis.
        """
        # Check if user already has an assigned node
        existing_node = self.get_assigned_node_for_user(user_id)
        if existing_node:
            logger.info("User already has assigned node", 
                       user_id=user_id, node_id=existing_node)
            return existing_node
        
        # Use consistent hashing to find the node
        user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
        ring_pos = user_hash % self.ring_size
        
        # Find the next node in the ring
        assigned_node = None
        for pos in sorted(self.hash_ring.keys()):
            if pos >= ring_pos:
                assigned_node = self.hash_ring[pos]
                break
        
        # Wrap around if no node found
        if not assigned_node:
            assigned_node = self.hash_ring[min(self.hash_ring.keys())]
        
        # Check if assigned node is healthy and has capacity
        if not self._can_accept_user(assigned_node):
            # Find alternative node with capacity
            assigned_node = self._find_alternative_node(user_id, assigned_node)
        
        # Store the permanent mapping in Firestore
        firestore_client.store_user_node_mapping(user_id, assigned_node)
        
        logger.info("Assigned user to node", 
                   user_id=user_id, node_id=assigned_node)
        return assigned_node
    
    def _can_accept_user(self, node_id: str) -> bool:
        """Check if node can accept new user"""
        if node_id not in self.static_nodes:
            return False
        
        # Check if node is healthy
        if not self._is_node_healthy(node_id):
            return False
        
        # Check capacity (from Firestore)
        current_users = firestore_client.get_user_count_for_node(node_id)
        max_users = self.static_nodes[node_id]["max_users"]
        
        return current_users < max_users
    
    def _find_alternative_node(self, user_id: str, primary_node: str) -> str:
        """Find alternative node when primary is unavailable"""
        # Try other nodes in deterministic order based on user_id
        user_hash = int(hashlib.md5(user_id.encode()).hexdigest(), 16)
        ordered_nodes = sorted(self.static_nodes.keys())
        
        for i, node_id in enumerate(ordered_nodes):
            if node_id == primary_node:
                continue
            
            # Use secondary hash to maintain determinism
            secondary_hash = (user_hash + i) % len(ordered_nodes)
            candidate_node = ordered_nodes[secondary_hash]
            
            if self._can_accept_user(candidate_node):
                logger.info("Using alternative node", 
                           user_id=user_id, 
                           primary=primary_node, 
                           alternative=candidate_node)
                return candidate_node
        
        # If no node has capacity, fail with detailed info
        node_capacities = {n: firestore_client.get_user_count_for_node(n) 
                          for n in self.static_nodes.keys()}
        
        logger.error("All nodes at capacity, cannot assign user", 
                    user_id=user_id, 
                    node_capacities=node_capacities,
                    max_capacities={n: self.static_nodes[n]["max_users"] 
                                  for n in self.static_nodes.keys()})
        
        raise StorageCapacityException(
            f"All storage nodes at maximum capacity. "
            f"Current usage: {node_capacities}"
        )
    
    def remove_user_node_mapping(self, user_id: str):
        """Remove user-node mapping when user is deleted"""
        firestore_client.remove_user_node_mapping(user_id)
        logger.info("Removed user node mapping from Firestore", user_id=user_id)
    
    def get_node_hostname(self, node_id: str) -> str:
        """Get hostname for a node"""
        if node_id in self.static_nodes:
            return self.static_nodes[node_id]["hostname"]
        return f"{node_id}.storage.local"
    
    def _is_node_healthy(self, node_id: str) -> bool:
        """Check if node is healthy based on last heartbeat (Redis for fast access)"""
        try:
            heartbeat_key = f"node_heartbeat:{node_id}"
            last_heartbeat = self.redis_client.get(heartbeat_key)
            
            if not last_heartbeat:
                return False
            
            last_time = int(last_heartbeat.decode('utf-8'))
            current_time = int(time.time())
            
            # Node is healthy if heartbeat within last 5 minutes
            return (current_time - last_time) < 300
        except:
            return False
    
    def update_node_heartbeat(self, node_id: str):
        """Update node heartbeat timestamp (Redis for fast writes)"""
        heartbeat_key = f"node_heartbeat:{node_id}"
        self.redis_client.set(heartbeat_key, int(time.time()), ex=600)  # 10min TTL
        
        # Also update in Firestore (less frequently)
        firestore_client.update_node_heartbeat(node_id)
    
    def get_node_status(self) -> Dict[str, Dict]:
        """Get status of all static nodes (from Firestore)"""
        return firestore_client.get_all_node_health_status(self.static_nodes)
    
    def get_users_for_node(self, node_id: str) -> Set[str]:
        """Get all users assigned to a specific node (from Firestore)"""
        return firestore_client.get_users_for_node(node_id)
    
    def verify_user_node_consistency(self) -> Dict[str, List[str]]:
        """Verify consistency of user-node mappings (in Firestore)"""
        return firestore_client.verify_user_node_consistency()
    
    def cleanup_orphaned_mappings(self) -> int:
        """Clean up orphaned or inconsistent mappings"""
        return firestore_client.cleanup_orphaned_mappings()

# Global instance
node_selector = StaticNodeSelector()