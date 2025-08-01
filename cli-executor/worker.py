import redis
import json
import asyncio
import subprocess
import os
import sys
import time
import structlog
from typing import Dict, Any
from datetime import datetime

logger = structlog.get_logger()

class CLIExecutor:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.redis_client = redis.Redis.from_url(
            os.getenv("REDIS_URL")
        )
        self.queue_name = f"tasks:{node_id}"
        self.cephfs_path = os.getenv("CEPHFS_PATH", "/mnt/cephfs")
        
        logger.info("CLI Executor initialized", node_id=node_id)
        
        # Start heartbeat in background
        asyncio.create_task(self.heartbeat_loop())
    
    async def run(self):
        logger.info("Starting task processing", node_id=self.node_id)
        
        while True:
            try:
                task_data = self.redis_client.brpop(self.queue_name, timeout=5)
                if task_data:
                    task_json = task_data[1].decode('utf-8')
                    task = json.loads(task_json)
                    await self.process_task(task)
            except Exception as e:
                logger.error("Error in main loop", error=str(e))
                await asyncio.sleep(1)
    
    async def process_task(self, task: Dict[str, Any]):
        task_id = task.get("task_id", "unknown")
        task_type = task.get("type", "unknown")
        
        logger.info("Processing task", task_id=task_id, task_type=task_type)
        
        self.update_task_status(task_id, "running")
        
        try:
            if task_type == "allocate_user":
                await self.allocate_user_storage(task)
            elif task_type == "cleanup_user":
                await self.cleanup_user_storage(task)
            else:
                raise Exception(f"Unknown task type: {task_type}")
            
            self.update_task_status(task_id, "completed")
            logger.info("Task completed successfully", task_id=task_id)
        
        except Exception as e:
            error_msg = str(e)
            self.update_task_status(task_id, "failed", error_msg)
            logger.error("Task failed", task_id=task_id, error=error_msg)
    
    async def allocate_user_storage(self, task: Dict[str, Any]):
        user_id = task["user_id"]
        quota_gb = task["quota_gb"]
        password = task["password"]
        
        logger.info("Allocating storage", user_id=user_id, quota_gb=quota_gb)
        
        try:
            await self.create_linux_user(user_id)
            await self.create_user_directory(user_id)
            await self.set_cephfs_quota(user_id, quota_gb)
            await self.create_samba_user(user_id, password)
            
            logger.info("Storage allocation completed", user_id=user_id)
        
        except Exception as e:
            logger.error("Storage allocation failed", user_id=user_id, error=str(e))
            await self.cleanup_partial_allocation(user_id)
            raise
    
    async def cleanup_user_storage(self, task: Dict[str, Any]):
        user_id = task["user_id"]
        
        logger.info("Cleaning up storage", user_id=user_id)
        
        try:
            await self.remove_samba_user(user_id)
            await self.remove_user_directory(user_id)
            await self.remove_linux_user(user_id)
            
            logger.info("Storage cleanup completed", user_id=user_id)
            
            # Note: User-node mapping removal is now handled by Firestore
            # The main API will handle this through firestore_client.remove_user_node_mapping()
        
        except Exception as e:
            logger.error("Storage cleanup failed", user_id=user_id, error=str(e))
            raise
    
    async def create_linux_user(self, user_id: str):
        user_path = f"{self.cephfs_path}/{user_id}"
        cmd = f"sudo useradd -M -d {user_path} -s /bin/false {user_id}"
        await self.run_command(cmd, f"Create Linux user {user_id}")
    
    async def create_user_directory(self, user_id: str):
        user_path = f"{self.cephfs_path}/{user_id}"
        
        await self.run_command(
            f"sudo mkdir -p {user_path}",
            f"Create directory {user_path}"
        )
        
        await self.run_command(
            f"sudo chown {user_id}:{user_id} {user_path}",
            f"Set ownership of {user_path}"
        )
        
        await self.run_command(
            f"sudo chmod 700 {user_path}",
            f"Set permissions on {user_path}"
        )
    
    async def set_cephfs_quota(self, user_id: str, quota_gb: int):
        user_path = f"{self.cephfs_path}/{user_id}"
        quota_bytes = quota_gb * 1024 * 1024 * 1024
        
        cmd = f"sudo setfattr -n ceph.quota.max_bytes -v {quota_bytes} {user_path}"
        await self.run_command(cmd, f"Set CephFS quota for {user_id}")
    
    async def create_samba_user(self, user_id: str, password: str):
        # smbpasswd requires password to be entered twice (confirmation)
        cmd = f"(echo '{password}'; echo '{password}') | sudo smbpasswd -s -a {user_id}"
        await self.run_command(cmd, f"Create Samba user {user_id}", sensitive=True)
    
    async def remove_samba_user(self, user_id: str):
        try:
            cmd = f"sudo smbpasswd -x {user_id}"
            await self.run_command(cmd, f"Remove Samba user {user_id}")
        except Exception as e:
            logger.warning("Failed to remove Samba user", user_id=user_id, error=str(e))
    
    async def remove_user_directory(self, user_id: str):
        user_path = f"{self.cephfs_path}/{user_id}"
        try:
            cmd = f"sudo rm -rf {user_path}"
            await self.run_command(cmd, f"Remove directory {user_path}")
        except Exception as e:
            logger.warning("Failed to remove user directory", user_id=user_id, error=str(e))
    
    async def remove_linux_user(self, user_id: str):
        try:
            cmd = f"sudo userdel {user_id}"
            await self.run_command(cmd, f"Remove Linux user {user_id}")
        except Exception as e:
            logger.warning("Failed to remove Linux user", user_id=user_id, error=str(e))
    
    async def cleanup_partial_allocation(self, user_id: str):
        logger.info("Cleaning up partial allocation", user_id=user_id)
        try:
            await self.remove_samba_user(user_id)
            await self.remove_user_directory(user_id)
            await self.remove_linux_user(user_id)
        except Exception as e:
            logger.error("Partial cleanup failed", user_id=user_id, error=str(e))
    
    async def run_command(self, command: str, description: str, sensitive: bool = False):
        log_cmd = "***SENSITIVE***" if sensitive else command
        logger.info("Executing command", description=description, command=log_cmd)
        
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            stdout, stderr = await process.communicate()
            
            if process.returncode != 0:
                error_msg = stderr.decode().strip()
                raise Exception(f"Command failed: {error_msg}")
            
            output = stdout.decode().strip()
            if output and not sensitive:
                logger.debug("Command output", output=output)
            
        except Exception as e:
            logger.error("Command execution failed", 
                        description=description, 
                        command=log_cmd, 
                        error=str(e))
            raise
    
    def update_task_status(self, task_id: str, status: str, error: str = None):
        update_data = {
            "status": status,
            "updated_at": datetime.now().isoformat()
        }
        
        if error:
            update_data["error"] = error
        
        if status in ["completed", "failed"]:
            update_data["completed_at"] = datetime.now().isoformat()
        
        self.redis_client.hset(f"task:{task_id}", mapping=update_data)
    
    async def heartbeat_loop(self):
        """Send periodic heartbeat to indicate node health"""
        while True:
            try:
                heartbeat_key = f"node_heartbeat:{self.node_id}"
                self.redis_client.set(heartbeat_key, int(time.time()), ex=600)
                logger.debug("Heartbeat sent", node_id=self.node_id)
            except Exception as e:
                logger.error("Heartbeat failed", node_id=self.node_id, error=str(e))
            
            await asyncio.sleep(60)  # Heartbeat every minute

async def main():
    node_id = os.getenv("NODE_ID")
    if not node_id:
        logger.error("NODE_ID environment variable is required")
        sys.exit(1)
    
    executor = CLIExecutor(node_id)
    await executor.run()

if __name__ == "__main__":
    asyncio.run(main())