from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..security import check_login, create_token

router = APIRouter(prefix="/api/auth", tags=["staff auth"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: LoginIn):
    if not check_login(body.username, body.password):
        raise HTTPException(401, "Incorrect username or password")
    return {"token": create_token(body.username)}
