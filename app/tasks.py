import redis
import json
import uuid
import os
from datetime import datetime
from typing import Optional
from .models import AllocationTask, CleanupTask

class TaskQueue:
    def __init__(self):
        self.redis_client = redis.Redis.from_url(
            os.getenv("REDIS_URL")
        )
    
    async def send_allocation_task(
        self, 
        node_id: str, 
        user_id: str, 
        quota_gb: int, 
        password: str
    ) -> str:
        task_id = str(uuid.uuid4())
        task = AllocationTask(
            task_id=task_id,
            node_id=node_id,
            user_id=user_id,
            quota_gb=quota_gb,
            password=password,
            timestamp=datetime.now().isoformat()
        )
        
        queue_name = f"tasks:{node_id}"
        self.redis_client.lpush(queue_name, task.model_dump_json())
        
        self.redis_client.hset(
            f"task:{task_id}",
            mapping={
                "status": "pending",
                "created_at": task.timestamp,
                "node_id": node_id,
                "user_id": user_id
            }
        )
        self.redis_client.expire(f"task:{task_id}", 86400)  # 24시간 TTL
        
        return task_id
    
    async def send_cleanup_task(self, node_id: str, user_id: str) -> str:
        task_id = str(uuid.uuid4())
        task = CleanupTask(
            task_id=task_id,
            node_id=node_id,
            user_id=user_id,
            timestamp=datetime.now().isoformat()
        )
        
        queue_name = f"tasks:{node_id}"
        self.redis_client.lpush(queue_name, task.model_dump_json())
        
        self.redis_client.hset(
            f"task:{task_id}",
            mapping={
                "status": "pending",
                "created_at": task.timestamp,
                "node_id": node_id,
                "user_id": user_id
            }
        )
        self.redis_client.expire(f"task:{task_id}", 86400)
        
        return task_id
    
    def get_task_status(self, task_id: str) -> Optional[dict]:
        task_data = self.redis_client.hgetall(f"task:{task_id}")
        if not task_data:
            return None
        
        return {k.decode(): v.decode() for k, v in task_data.items()}
    
    def update_task_status(
        self, 
        task_id: str, 
        status: str, 
        error: Optional[str] = None
    ):
        update_data = {
            "status": status,
            "updated_at": datetime.now().isoformat()
        }
        if error:
            update_data["error"] = error
        if status in ["completed", "failed"]:
            update_data["completed_at"] = datetime.now().isoformat()
        
        self.redis_client.hset(f"task:{task_id}", mapping=update_data)

task_queue = TaskQueue()