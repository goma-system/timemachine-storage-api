from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime

class StorageAllocationRequest(BaseModel):
    quota_gb: int = Field(default=250, ge=50, le=1000, description="Storage quota in GB")
    password: str = Field(..., min_length=8, max_length=128, description="SMB password")

class StorageAllocationResponse(BaseModel):
    smb_endpoint: str
    username: str
    quota_gb: int
    created_at: str
    task_id: str

class StorageUsageResponse(BaseModel):
    used_gb: float
    quota_gb: int
    usage_percent: float
    last_updated: str

class StorageInfoResponse(BaseModel):
    smb_endpoint: str
    username: str
    node_id: str
    status: str
    allocated_at: Optional[str] = None

class TaskStatusResponse(BaseModel):
    task_id: str
    status: str  # pending, running, completed, failed
    created_at: str
    completed_at: Optional[str] = None
    error: Optional[str] = None

class AllocationTask(BaseModel):
    task_id: str
    type: str = "allocate_user"
    node_id: str
    user_id: str
    quota_gb: int
    password: str
    timestamp: str

class CleanupTask(BaseModel):
    task_id: str
    type: str = "cleanup_user"
    node_id: str
    user_id: str
    timestamp: str