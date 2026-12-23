from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.dependencies import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models import User
from app.schemas.auth import Credentials, UserOut
from app.services.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])
COOKIE_NAME = "mini_mind_session"


def set_session_cookie(response: Response, user: User):
    settings = get_settings()
    response.set_cookie(COOKIE_NAME, create_access_token(user.id), httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=7 * 24 * 60 * 60, path="/api")


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    email = str(payload.email).lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = User(email=email, password_hash=hash_password(payload.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    set_session_cookie(response, user)
    return {"user": UserOut.model_validate(user)}


@router.post("/login")
def login(payload: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(payload.email).lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    set_session_cookie(response, user)
    return {"user": UserOut.model_validate(user)}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/api", httponly=True, secure=get_settings().cookie_secure, samesite="lax")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.delete("/account", status_code=204)
def delete_account(response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.delete(user)
    db.commit()
    response.delete_cookie(COOKIE_NAME, path="/api", httponly=True, secure=get_settings().cookie_secure, samesite="lax")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
