import os
from google.cloud import firestore
from firebase_admin import firestore as admin_firestore
import firebase_admin
from typing import Dict, List, Optional, Set
import structlog
import time
from datetime import datetime

logger = structlog.get_logger()

class FirestoreClient:
    """
    Firestore client for persistent storage of user-node mappings.
    Uses Firebase Admin SDK for server-side access.
    """
    
    def __init__(self):
        # Firebase Admin SDK should already be initialized in auth.py
        self.db = admin_firestore.client()
        
        # Collection names
        self.USER_NODE_MAPPINGS = "user_node_mappings"
        self.NODE_USERS = "node_users"
        self.NODE_HEARTBEATS = "node_heartbeats"
        
        logger.info("Firestore client initialized")
    
    def store_user_node_mapping(self, user_id: str, node_id: str):
        """Store permanent user-node mapping in Firestore"""
        try:
            # Store user → node mapping
            user_mapping_ref = self.db.collection(self.USER_NODE_MAPPINGS).document(user_id)
            user_mapping_ref.set({
                "node_id": node_id,
                "created_at": firestore.SERVER_TIMESTAMP,
                "updated_at": firestore.SERVER_TIMESTAMP
            })
            
            # Add user to node's user collection
            node_user_ref = self.db.collection(self.NODE_USERS).document(node_id).collection("users").document(user_id)
            node_user_ref.set({
                "user_id": user_id,
                "assigned_at": firestore.SERVER_TIMESTAMP
            })
            
            logger.info("Stored user-node mapping in Firestore", 
                       user_id=user_id, node_id=node_id)
        
        except Exception as e:
            logger.error("Failed to store user-node mapping", 
                        user_id=user_id, node_id=node_id, error=str(e))
            raise
    
    def get_user_node_mapping(self, user_id: str) -> Optional[str]:
        """Get assigned node for user from Firestore"""
        try:
            user_mapping_ref = self.db.collection(self.USER_NODE_MAPPINGS).document(user_id)
            doc = user_mapping_ref.get()
            
            if doc.exists:
                data = doc.to_dict()
                return data.get("node_id")
            
            return None
        
        except Exception as e:
            logger.error("Failed to get user-node mapping", 
                        user_id=user_id, error=str(e))
            return None
    
    def remove_user_node_mapping(self, user_id: str):
        """Remove user-node mapping from Firestore"""
        try:
            # Get the assigned node first
            assigned_node = self.get_user_node_mapping(user_id)
            if not assigned_node:
                return
            
            # Remove user → node mapping
            user_mapping_ref = self.db.collection(self.USER_NODE_MAPPINGS).document(user_id)
            user_mapping_ref.delete()
            
            # Remove user from node's user collection
            node_user_ref = self.db.collection(self.NODE_USERS).document(assigned_node).collection("users").document(user_id)
            node_user_ref.delete()
            
            logger.info("Removed user-node mapping from Firestore", 
                       user_id=user_id, node_id=assigned_node)
        
        except Exception as e:
            logger.error("Failed to remove user-node mapping", 
                        user_id=user_id, error=str(e))
            raise
    
    def get_users_for_node(self, node_id: str) -> Set[str]:
        """Get all users assigned to a specific node"""
        try:
            users_ref = self.db.collection(self.NODE_USERS).document(node_id).collection("users")
            docs = users_ref.stream()
            
            users = set()
            for doc in docs:
                users.add(doc.id)
            
            return users
        
        except Exception as e:
            logger.error("Failed to get users for node", 
                        node_id=node_id, error=str(e))
            return set()
    
    def get_user_count_for_node(self, node_id: str) -> int:
        """Get current user count for a node"""
        return len(self.get_users_for_node(node_id))
    
    def update_node_heartbeat(self, node_id: str):
        """Update node heartbeat timestamp in Firestore"""
        try:
            heartbeat_ref = self.db.collection(self.NODE_HEARTBEATS).document(node_id)
            heartbeat_ref.set({
                "timestamp": firestore.SERVER_TIMESTAMP,
                "unix_timestamp": int(time.time())
            }, merge=True)
            
            logger.debug("Updated node heartbeat in Firestore", node_id=node_id)
        
        except Exception as e:
            logger.error("Failed to update node heartbeat", 
                        node_id=node_id, error=str(e))
    
    def is_node_healthy(self, node_id: str, timeout_seconds: int = 300) -> bool:
        """Check if node is healthy based on last heartbeat"""
        try:
            heartbeat_ref = self.db.collection(self.NODE_HEARTBEATS).document(node_id)
            doc = heartbeat_ref.get()
            
            if not doc.exists:
                return False
            
            data = doc.to_dict()
            last_timestamp = data.get("unix_timestamp")
            
            if not last_timestamp:
                return False
            
            current_time = int(time.time())
            return (current_time - last_timestamp) < timeout_seconds
        
        except Exception as e:
            logger.error("Failed to check node health", 
                        node_id=node_id, error=str(e))
            return False
    
    def get_all_node_health_status(self, static_nodes: Dict[str, Dict]) -> Dict[str, Dict]:
        """Get health status for all static nodes"""
        status = {}
        
        for node_id, config in static_nodes.items():
            user_count = self.get_user_count_for_node(node_id)
            is_healthy = self.is_node_healthy(node_id)
            
            status[node_id] = {
                "hostname": config["hostname"],
                "max_users": config["max_users"],
                "current_users": user_count,
                "usage_percent": (user_count / config["max_users"]) * 100,
                "healthy": is_healthy,
            }
        
        return status
    
    def verify_user_node_consistency(self) -> Dict[str, List[str]]:
        """Verify consistency of user-node mappings"""
        issues = {"orphaned_users": [], "inconsistent_mappings": []}
        
        try:
            # Get all user mappings
            user_mappings_ref = self.db.collection(self.USER_NODE_MAPPINGS)
            user_docs = user_mappings_ref.stream()
            
            for user_doc in user_docs:
                user_id = user_doc.id
                data = user_doc.to_dict()
                assigned_node = data.get("node_id")
                
                if not assigned_node:
                    issues["orphaned_users"].append(user_id)
                    continue
                
                # Check if user exists in node's user collection
                node_user_ref = self.db.collection(self.NODE_USERS).document(assigned_node).collection("users").document(user_id)
                node_user_doc = node_user_ref.get()
                
                if not node_user_doc.exists:
                    issues["inconsistent_mappings"].append(user_id)
        
        except Exception as e:
            logger.error("Failed to verify consistency", error=str(e))
        
        return issues
    
    def cleanup_orphaned_mappings(self) -> int:
        """Clean up orphaned or inconsistent mappings"""
        issues = self.verify_user_node_consistency()
        cleaned_count = 0
        
        # Clean up orphaned users
        for user_id in issues["orphaned_users"]:
            try:
                self.remove_user_node_mapping(user_id)
                cleaned_count += 1
            except Exception as e:
                logger.error("Failed to clean orphaned user", user_id=user_id, error=str(e))
        
        # Fix inconsistent mappings
        for user_id in issues["inconsistent_mappings"]:
            try:
                assigned_node = self.get_user_node_mapping(user_id)
                if assigned_node:
                    # Re-add user to node's collection
                    node_user_ref = self.db.collection(self.NODE_USERS).document(assigned_node).collection("users").document(user_id)
                    node_user_ref.set({
                        "user_id": user_id,
                        "assigned_at": firestore.SERVER_TIMESTAMP,
                        "fixed_at": firestore.SERVER_TIMESTAMP
                    })
                    cleaned_count += 1
            except Exception as e:
                logger.error("Failed to fix inconsistent mapping", user_id=user_id, error=str(e))
        
        logger.info("Cleaned up mappings", cleaned_count=cleaned_count)
        return cleaned_count

# Global instance
firestore_client = FirestoreClient()