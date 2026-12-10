import os
import secrets
import hashlib
import hmac
from pathlib import Path
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from .database import Base, engine, SessionLocal
from . import models

APP_NAME = os.getenv("APP_NAME", "ExemplaLabEdu")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
secret_file = DATA_DIR / "session.secret"
if not secret_file.exists():
    fd = os.open(secret_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(secrets.token_urlsafe(48))
SESSION_SECRET = secret_file.read_text().strip()
Base.metadata.create_all(bind=engine)

app = FastAPI(title=APP_NAME, version=APP_VERSION)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, session_cookie="exemplalabedu_session",
                   max_age=60 * 60 * 8, same_site="lax", https_only=os.getenv("COOKIE_SECURE", "0") == "1")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
ROLES = {"admin": "Amministratore", "coordinatore": "Coordinatore", "segreteria": "Segreteria",
         "docente": "Docente", "amministrazione": "Amministrazione", "lettura": "Sola lettura"}

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return "pbkdf2_sha256$310000$" + salt.hex() + "$" + digest.hex()

def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, rounds, salt_hex, digest_hex = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False

def user_count(db):
    return db.scalar(select(func.count()).select_from(models.User)) or 0

def current_user(request: Request, db):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = db.get(models.User, user_id)
    if not user or not user.is_active:
        request.session.clear()
        return None
    return user

def require_user(request: Request, db):
    user = current_user(request, db)
    if not user:
        raise HTTPException(status_code=401)
    return user

def require_admin(request: Request, db):
    user = require_user(request, db)
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Accesso riservato all'amministratore")
    return user

def csrf_token(request: Request):
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf"] = token
    return token

def check_csrf(request: Request, submitted: str):
    expected = request.session.get("csrf", "")
    if not expected or not hmac.compare_digest(expected, submitted or ""):
        raise HTTPException(status_code=403, detail="Sessione scaduta. Ricarica la pagina.")

@app.get("/health")
def health():
    return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}

@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    db = SessionLocal()
    try:
        if user_count(db):
            return RedirectResponse("/login", status_code=303)
        return templates.TemplateResponse("setup.html", {"request": request, "csrf": csrf_token(request), "error": None})
    finally:
        db.close()

@app.post("/setup")
def setup_admin(request: Request, full_name: str = Form(...), username: str = Form(...),
                email: str = Form(""), password: str = Form(...), confirm_password: str = Form(...),
                csrf: str = Form(...)):
    check_csrf(request, csrf)
    if len(password) < 12:
        raise HTTPException(status_code=400, detail="La password deve contenere almeno 12 caratteri.")
    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Le password non coincidono.")
    db = SessionLocal()
    try:
        if user_count(db):
            return RedirectResponse("/login", status_code=303)
        user = models.User(username=username.strip().lower(), full_name=full_name.strip(),
                           email=email.strip().lower() or None, password_hash=hash_password(password),
                           role="admin", is_active=True)
        db.add(user)
        db.commit()
        request.session.clear()
        request.session["user_id"] = user.id
        return RedirectResponse("/", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Nome utente o email già utilizzati.")
    finally:
        db.close()

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    db = SessionLocal()
    try:
        if not user_count(db):
            return RedirectResponse("/setup", status_code=303)
        if current_user(request, db):
            return RedirectResponse("/", status_code=303)
        return templates.TemplateResponse("login.html", {"request": request, "csrf": csrf_token(request), "error": error})
    finally:
        db.close()

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = db.scalar(select(models.User).where(models.User.username == username.strip().lower()))
        if not user or not user.is_active or not verify_password(password, user.password_hash):
            return RedirectResponse("/login?error=Credenziali%20non%20valide", status_code=303)
        request.session.clear()
        request.session["user_id"] = user.id
        request.session["csrf"] = secrets.token_urlsafe(32)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()

@app.post("/logout")
def logout(request: Request, csrf: str = Form(...)):
    check_csrf(request, csrf)
    request.session.clear()
    return RedirectResponse("/login", status_code=303)

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    db = SessionLocal()
    try:
        user = current_user(request, db)
        if not user:
            return RedirectResponse("/setup" if not user_count(db) else "/login", status_code=303)
        stats = {
            "courses": db.scalar(select(func.count()).select_from(models.Course)) or 0,
            "students": db.scalar(select(func.count()).select_from(models.Student)) or 0,
            "teachers": db.scalar(select(func.count()).select_from(models.Teacher)) or 0,
            "editions": db.scalar(select(func.count()).select_from(models.CourseEdition)) or 0,
        }
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "app_name": APP_NAME, "version": APP_VERSION, "stats": stats,
            "user": user, "csrf": csrf_token(request)
        })
    finally:
        db.close()

@app.get("/admin/users", response_class=HTMLResponse)
def users_page(request: Request):
    db = SessionLocal()
    try:
        admin = current_user(request, db)
        if not admin:
            return RedirectResponse("/login", status_code=303)
        if admin.role != "admin":
            raise HTTPException(status_code=403)
        users = db.scalars(select(models.User).order_by(models.User.full_name)).all()
        return templates.TemplateResponse("users.html", {"request": request, "user": admin, "users": users,
            "roles": ROLES, "csrf": csrf_token(request), "error": ""})
    finally:
        db.close()

@app.post("/admin/users")
def create_user(request: Request, full_name: str = Form(...), username: str = Form(...),
                email: str = Form(""), role: str = Form(...), password: str = Form(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_admin(request, db)
        if role not in ROLES or role == "admin":
            raise HTTPException(status_code=400, detail="Ruolo non valido.")
        if len(password) < 12:
            raise HTTPException(status_code=400, detail="La password deve contenere almeno 12 caratteri.")
        db.add(models.User(username=username.strip().lower(), full_name=full_name.strip(),
            email=email.strip().lower() or None, password_hash=hash_password(password), role=role, is_active=True))
        db.commit()
        return RedirectResponse("/admin/users", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Nome utente o email già utilizzati.")
    finally:
        db.close()

@app.post("/admin/users/{user_id}/toggle")
def toggle_user(request: Request, user_id: int, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        admin = require_admin(request, db)
        target = db.get(models.User, user_id)
        if not target:
            raise HTTPException(status_code=404)
        if target.id == admin.id:
            raise HTTPException(status_code=400, detail="Non puoi disattivare il tuo account.")
        target.is_active = not target.is_active
        db.commit()
        return RedirectResponse("/admin/users", status_code=303)
    finally:
        db.close()
