import os
import subprocess
import asyncio
from typing import Dict, Optional

class CephFSStorageManager:
    def __init__(self):
        self.cephfs_path = os.getenv("CEPHFS_PATH", "/mnt/cephfs")
    
    async def get_user_usage(self, user_id: str) -> Dict[str, float]:
        user_path = f"{self.cephfs_path}/{user_id}"
        
        if not os.path.exists(user_path):
            return {
                "used_bytes": 0,
                "quota_bytes": 0,
                "usage_percent": 0
            }
        
        try:
            quota_result = await self._run_command(
                f"getfattr -n ceph.quota.max_bytes {user_path} 2>/dev/null || echo 'N/A'"
            )
            
            quota_bytes = 0
            if "ceph.quota.max_bytes=" in quota_result:
                quota_str = quota_result.split("ceph.quota.max_bytes=")[1].strip().strip('"')
                quota_bytes = int(quota_str)
            
            du_result = await self._run_command(f"du -sb {user_path}")
            used_bytes = int(du_result.split()[0])
            
            usage_percent = (used_bytes / quota_bytes * 100) if quota_bytes > 0 else 0
            
            return {
                "used_bytes": used_bytes,
                "quota_bytes": quota_bytes,
                "usage_percent": min(usage_percent, 100)
            }
        except Exception as e:
            return {
                "used_bytes": 0,
                "quota_bytes": 0,
                "usage_percent": 0,
                "error": str(e)
            }
    
    async def _run_command(self, command: str) -> str:
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await process.communicate()
            
            if process.returncode != 0:
                raise Exception(f"Command failed: {stderr.decode()}")
            
            return stdout.decode().strip()
        except Exception as e:
            raise Exception(f"Command execution failed: {str(e)}")

storage_manager = CephFSStorageManager()