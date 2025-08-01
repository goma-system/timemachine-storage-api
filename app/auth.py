import os
from typing import Dict
from fastapi import HTTPException, Header
from firebase_admin import auth, credentials
import firebase_admin

class FirebaseAuth:
    def __init__(self):
        if not firebase_admin._apps:
            cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "/app/secrets/firebase-key.json")
            if os.path.exists(cred_path):
                cred = credentials.Certificate(cred_path)
                firebase_admin.initialize_app(cred)
            else:
                raise RuntimeError(f"Firebase credentials not found at {cred_path}")
    
    async def verify_token(self, authorization: str) -> Dict[str, str]:
        try:
            if not authorization.startswith("Bearer "):
                raise HTTPException(401, "Invalid authorization header format")
            
            token = authorization.replace("Bearer ", "")
            decoded_token = auth.verify_id_token(token)
            
            return {
                "uid": decoded_token["uid"],
                "email": decoded_token.get("email", ""),
                "name": decoded_token.get("name", "")
            }
        except Exception as e:
            raise HTTPException(401, f"Invalid Firebase token: {str(e)}")

firebase_auth = FirebaseAuth()

async def get_current_user(
    authorization: str = Header(..., description="Firebase Bearer token")
) -> Dict[str, str]:
    return await firebase_auth.verify_token(authorization)