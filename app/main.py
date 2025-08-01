from fastapi import FastAPI, Depends, HTTPException
from datetime import datetime
import structlog
import os

from .auth import get_current_user
from .models import (
    StorageAllocationRequest, StorageAllocationResponse,
    StorageUsageResponse, StorageInfoResponse, TaskStatusResponse
)
from .node_selector import node_selector
from .tasks import task_queue
from .storage import storage_manager
from .exceptions import StorageCapacityException, NodeUnavailableException, UserAlreadyExistsException

logger = structlog.get_logger()

app = FastAPI(
    title="Time Machine Storage API",
    description="Kubernetes-based Time Machine storage allocation API",
    version="1.0.0"
)

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "timemachine-storage-api"}

@app.post("/api/v1/storage/allocate", response_model=StorageAllocationResponse)
async def allocate_storage(
    request: StorageAllocationRequest,
    user: dict = Depends(get_current_user)
):
    user_id = user["uid"]
    
    try:
        existing_info = await get_storage_info_internal(user_id)
        if existing_info:
            raise HTTPException(409, "Storage already allocated for this user")
    except HTTPException as e:
        if e.status_code != 404:
            raise
    
    try:
        node_id = node_selector.assign_node_to_user(user_id)
        
        task_id = await task_queue.send_allocation_task(
            node_id=node_id,
            user_id=user_id,
            quota_gb=request.quota_gb,
            password=request.password
        )
        
        smb_endpoint = f"smb://{node_selector.get_node_hostname(node_id)}/timetree"
        
        logger.info("Storage allocation initiated", 
                   user_id=user_id, node_id=node_id, task_id=task_id)
        
        return StorageAllocationResponse(
            smb_endpoint=smb_endpoint,
            username=user_id,
            quota_gb=request.quota_gb,
            created_at=datetime.now().isoformat(),
            task_id=task_id
        )
    
    except StorageCapacityException as e:
        logger.error("Storage allocation failed - capacity full", user_id=user_id, error=str(e))
        raise HTTPException(503, "All storage nodes at maximum capacity. Please try again later.")
    
    except UserAlreadyExistsException as e:
        logger.warning("Storage allocation failed - user exists", user_id=user_id)
        raise HTTPException(409, "Storage already allocated for this user")
    
    except Exception as e:
        error_msg = str(e)
        logger.error("Storage allocation failed", user_id=user_id, error=error_msg)
        raise HTTPException(500, f"Allocation failed: {error_msg}")

@app.get("/api/v1/storage/usage", response_model=StorageUsageResponse)
async def get_storage_usage(user: dict = Depends(get_current_user)):
    user_id = user["uid"]
    
    try:
        usage_info = await storage_manager.get_user_usage(user_id)
        
        return StorageUsageResponse(
            used_gb=usage_info["used_bytes"] / (1024**3),
            quota_gb=usage_info["quota_bytes"] / (1024**3),
            usage_percent=usage_info["usage_percent"],
            last_updated=datetime.now().isoformat()
        )
    
    except Exception as e:
        logger.error("Failed to get storage usage", user_id=user_id, error=str(e))
        raise HTTPException(500, f"Failed to get usage: {str(e)}")

@app.delete("/api/v1/storage/deallocate")
async def deallocate_storage(user: dict = Depends(get_current_user)):
    user_id = user["uid"]
    
    try:
        info = await get_storage_info_internal(user_id)
        if not info:
            raise HTTPException(404, "No storage allocation found")
        
        node_id = info["node_id"]
        task_id = await task_queue.send_cleanup_task(node_id, user_id)
        
        # Note: Don't remove mapping here - wait for task completion
        
        logger.info("Storage cleanup initiated", 
                   user_id=user_id, node_id=node_id, task_id=task_id)
        
        return {"status": "cleanup_initiated", "task_id": task_id}
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Storage cleanup failed", user_id=user_id, error=str(e))
        raise HTTPException(500, f"Cleanup failed: {str(e)}")

@app.get("/api/v1/storage/info", response_model=StorageInfoResponse)
async def get_storage_info(user: dict = Depends(get_current_user)):
    user_id = user["uid"]
    info = await get_storage_info_internal(user_id)
    
    if not info:
        raise HTTPException(404, "No storage allocation found")
    
    return info

async def get_storage_info_internal(user_id: str) -> StorageInfoResponse:
    try:
        # Get assigned node from persistent mapping
        node_id = node_selector.get_assigned_node_for_user(user_id)
        if not node_id:
            return None
        
        hostname = node_selector.get_node_hostname(node_id)
        
        usage_info = await storage_manager.get_user_usage(user_id)
        if usage_info["quota_bytes"] == 0:
            return None
        
        return StorageInfoResponse(
            smb_endpoint=f"smb://{hostname}/timetree",
            username=user_id,
            node_id=node_id,
            status="active"
        )
    
    except Exception:
        return None

@app.get("/api/v1/tasks/{task_id}", response_model=TaskStatusResponse)
async def get_task_status(
    task_id: str,
    user: dict = Depends(get_current_user)
):
    task_data = task_queue.get_task_status(task_id)
    
    if not task_data:
        raise HTTPException(404, "Task not found")
    
    if task_data.get("user_id") != user["uid"]:
        raise HTTPException(403, "Access denied")
    
    return TaskStatusResponse(
        task_id=task_id,
        status=task_data["status"],
        created_at=task_data["created_at"],
        completed_at=task_data.get("completed_at"),
        error=task_data.get("error")
    )

@app.get("/api/v1/admin/nodes")
async def get_node_status():
    return node_selector.get_node_status()

@app.get("/api/v1/admin/consistency")
async def check_consistency():
    """Check user-node mapping consistency"""
    return node_selector.verify_user_node_consistency()

@app.get("/api/v1/admin/node/{node_id}/users")
async def get_node_users(node_id: str):
    """Get all users assigned to a specific node"""
    users = node_selector.get_users_for_node(node_id)
    return {"node_id": node_id, "users": list(users), "count": len(users)}

@app.post("/api/v1/admin/cleanup")
async def cleanup_orphaned_mappings():
    """Clean up orphaned or inconsistent user-node mappings"""
    cleaned_count = node_selector.cleanup_orphaned_mappings()
    return {"cleaned_count": cleaned_count, "status": "completed"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("ENV") == "development"
    )