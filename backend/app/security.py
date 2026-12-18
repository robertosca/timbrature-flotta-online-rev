from datetime import datetime, timedelta
import os
import secrets
from jose import jwt, JWTError
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from .database import get_db, DATABASE_URL
from .models import User

SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not SECRET_KEY:
    if not DATABASE_URL.startswith("sqlite") or os.getenv("RENDER"):
        raise RuntimeError("Impostare JWT_SECRET_KEY prima di avviare il backend online")
    # Solo per le prove locali: le sessioni scadono al riavvio del processo.
    SECRET_KEY = secrets.token_urlsafe(48)
if len(SECRET_KEY) < 32 or SECRET_KEY == "CAMBIA_QUESTA_CHIAVE_IN_PRODUZIONE_2026":
    raise RuntimeError("JWT_SECRET_KEY deve essere una nuova chiave casuale di almeno 32 caratteri")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 12

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(password: str, hashed: str) -> bool:
    return pwd_context.verify(password, hashed)

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub"))
    except (JWTError, TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token non valido")
    user = db.query(User).filter(User.id == user_id, User.attivo == True).first()
    if not user:
        raise HTTPException(status_code=401, detail="Utente non trovato")
    return user

def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.ruolo != "admin":
        raise HTTPException(status_code=403, detail="Accesso riservato amministratore")
    return user

