import os
import math
import secrets
import hashlib
import hmac
from pathlib import Path
from datetime import datetime, date
import sqlite3
import tempfile
import csv
import io
import re
import json
import urllib.request
import urllib.parse
import urllib.error
import unicodedata
from fastapi import FastAPI, Request, Form, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, Response
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select, func, inspect, text
from sqlalchemy.exc import IntegrityError
from .database import Base, engine, SessionLocal
from . import models
from .validation import parse_finite_number
from .logging import startup_log, shutdown_log, log_info, log_error, get_daily_logger, verify_database_integrity

APP_NAME = os.getenv("APP_NAME", "ExemplaLabEdu")
VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
try:
    APP_VERSION = VERSION_FILE.read_text(encoding="utf-8").strip()
except OSError:
    APP_VERSION = "0.0.0"
if not APP_VERSION:
    APP_VERSION = "0.0.0"
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
secret_file = DATA_DIR / "session.secret"
if not secret_file.exists():
    fd = os.open(secret_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(secrets.token_urlsafe(48))
SESSION_SECRET = secret_file.read_text().strip()

# Verifica integrità database prima di creare tabelle
verify_database_integrity()
startup_log()

Base.metadata.create_all(bind=engine)
edition_columns = {column['name'] for column in inspect(engine).get_columns('course_editions')}
with engine.begin() as connection:
    if 'budget' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN budget NUMERIC(12, 2) NOT NULL DEFAULT 0'))
    if 'public_price' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN public_price NUMERIC(10, 2) NOT NULL DEFAULT 0'))
    if 'classroom_hourly_cost' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN classroom_hourly_cost NUMERIC(10, 2) NOT NULL DEFAULT 0'))
    if 'laboratory_hourly_cost' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN laboratory_hourly_cost NUMERIC(10, 2) NOT NULL DEFAULT 0'))
    if 'reporting_method' not in edition_columns:
        connection.execute(text("ALTER TABLE course_editions ADD COLUMN reporting_method VARCHAR(30) NOT NULL DEFAULT 'costi_reali'"))
    if 'ucs_unit_label' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN ucs_unit_label VARCHAR(120)'))
    if 'ucs_unit_cost' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN ucs_unit_cost NUMERIC(12, 2) NOT NULL DEFAULT 0'))
    if 'ucs_quantity' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN ucs_quantity NUMERIC(12, 2) NOT NULL DEFAULT 0'))
    if 'flat_rate_percent' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN flat_rate_percent NUMERIC(6, 2) NOT NULL DEFAULT 0'))
    if 'flat_rate_base' not in edition_columns:
        connection.execute(text('ALTER TABLE course_editions ADD COLUMN flat_rate_base NUMERIC(12, 2) NOT NULL DEFAULT 0'))
expense_columns = {column['name'] for column in inspect(engine).get_columns('expenses')}
if 'is_annual' not in expense_columns:
    with engine.begin() as connection:
        connection.execute(text('ALTER TABLE expenses ADD COLUMN is_annual BOOLEAN NOT NULL DEFAULT 0'))
admin_staff_columns = {column['name'] for column in inspect(engine).get_columns('edition_administrative_staff')}
if 'staff_member_id' not in admin_staff_columns:
    with engine.begin() as connection:
        connection.execute(text('ALTER TABLE edition_administrative_staff ADD COLUMN staff_member_id INTEGER REFERENCES staff_members(id)'))
course_columns = {column['name'] for column in inspect(engine).get_columns('courses')}
if 'cup' not in course_columns or 'local_code' not in course_columns:
    with engine.begin() as connection:
        if 'cup' not in course_columns:
            connection.execute(text('ALTER TABLE courses ADD COLUMN cup VARCHAR(15)'))
        if 'local_code' not in course_columns:
            connection.execute(text('ALTER TABLE courses ADD COLUMN local_code VARCHAR(80)'))
course_columns = {column['name'] for column in inspect(engine).get_columns('courses')}
if 'regional_profile_id' not in course_columns:
    with engine.begin() as connection:
        connection.execute(text('ALTER TABLE courses ADD COLUMN regional_profile_id INTEGER REFERENCES regional_profiles(id)'))
course_columns = {column['name'] for column in inspect(engine).get_columns('courses')}
if 'tutor_staff_id' not in course_columns:
    with engine.begin() as connection:
        connection.execute(text('ALTER TABLE courses ADD COLUMN tutor_staff_id INTEGER REFERENCES staff_members(id)'))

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

# Matrice centralizzata: autorizzazioni applicate alle pagine e alle API.
MODULE_ROLE_ACCESS = {
    "courses": {"admin", "coordinatore", "segreteria", "lettura"},
    "students": {"admin", "coordinatore", "segreteria", "lettura"},
    "teachers": {"admin", "coordinatore", "segreteria", "lettura"},
    "lessons": {"admin", "coordinatore", "segreteria", "docente", "lettura"},
    "documents": {"admin", "coordinatore", "segreteria", "docente", "amministrazione", "lettura"},
    "exams": {"admin", "coordinatore", "segreteria", "lettura"},
    "administration": {"admin", "amministrazione", "lettura"},
    "reporting": {"admin", "coordinatore", "amministrazione", "lettura"},
    "personnel": {"admin", "coordinatore", "segreteria", "lettura"},
}
MODULE_WRITE_ACCESS = {
    "courses": {"admin", "coordinatore", "segreteria"},
    "students": {"admin", "coordinatore", "segreteria"},
    "teachers": {"admin", "coordinatore", "segreteria"},
    "lessons": {"admin", "coordinatore", "segreteria"},
    "documents": {"admin", "coordinatore", "segreteria"},
    "exams": {"admin", "coordinatore", "segreteria"},
    "administration": {"admin", "amministrazione"},
    "reporting": {"admin", "coordinatore", "amministrazione"},
    "personnel": {"admin", "coordinatore", "segreteria"},
}
def module_for_path(path):
    if path.startswith(("/courses", "/editions", "/enrollments", "/regional-repertory")): return "courses"
    if path.startswith("/students"): return "students"
    if path.startswith("/teachers"): return "teachers"
    if path.startswith("/lessons"): return "lessons"
    if path.startswith("/documents"): return "documents"
    if path.startswith(("/exams", "/exam-candidates")): return "exams"
    if path.startswith(("/administration", "/expenses")): return "administration"
    if path.startswith("/reporting"): return "reporting"
    if path.startswith("/personnel"): return "personnel"
    return None

def can_access_module(user, module):
    return user.role == "admin" or user.role in MODULE_ROLE_ACCESS.get(module, set())

def accessible_modules(user):
    return {name for name in MODULE_ROLE_ACCESS if can_access_module(user, name)}

def authorize_request(request, user):
    path = request.url.path
    if path.startswith(("/admin/users", "/settings")) and user.role != "admin":
        raise HTTPException(status_code=403, detail="Funzione riservata all'amministratore")
    module = module_for_path(path)
    if module and not can_access_module(user, module):
        raise HTTPException(status_code=403, detail="Non disponi dei permessi per questo modulo")
    if request.method == "POST":
        allowed_writers = MODULE_WRITE_ACCESS.get(module, set()) if module else set()
        # I docenti possono compilare il registro presenze, ma non modificare la pianificazione.
        if module == "lessons" and path.endswith("/attendance"):
            allowed_writers = {"admin", "coordinatore", "segreteria", "docente"}
        if module and user.role not in allowed_writers:
            raise HTTPException(status_code=403, detail="Non disponi dei permessi per modificare questo modulo")
        if not module and user.role == "lettura":
            raise HTTPException(status_code=403, detail="Il profilo è in sola lettura")
    return user

def require_user(request: Request, db):
    user = current_user(request, db)
    if not user:
        raise HTTPException(status_code=401)
    return authorize_request(request, user)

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
def dashboard(request: Request, course_q: str = "", student_q: str = ""):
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
        course_results, student_results = [], []
        if course_q.strip() and "courses" in accessible_modules(user):
            term = f"%{course_q.strip()}%"
            found = db.scalars(select(models.Course).where(
                (models.Course.title.ilike(term)) | (models.Course.code.ilike(term)) |
                (models.Course.category.ilike(term))
            ).order_by(models.Course.title).limit(10)).all()
            for course in found:
                editions = db.scalars(select(models.CourseEdition).where(
                    models.CourseEdition.course_id == course.id
                ).order_by(models.CourseEdition.start_date.desc(), models.CourseEdition.id.desc())).all()
                rows = []
                for edition in editions:
                    count = db.scalar(select(func.count()).select_from(models.Enrollment).where(
                        models.Enrollment.edition_id == edition.id
                    )) or 0
                    rows.append({"edition": edition, "enrolled": count})
                course_results.append({"course": course, "editions": rows})
        if student_q.strip() and "students" in accessible_modules(user):
            term = f"%{student_q.strip()}%"
            found = db.scalars(select(models.Student).where(
                (models.Student.first_name.ilike(term)) | (models.Student.last_name.ilike(term)) |
                (models.Student.tax_code.ilike(term)) | (models.Student.email.ilike(term))
            ).order_by(models.Student.last_name, models.Student.first_name).limit(10)).all()
            for student in found:
                enrollments = db.scalars(select(models.Enrollment).where(
                    models.Enrollment.student_id == student.id
                ).order_by(models.Enrollment.enrollment_date.desc(), models.Enrollment.id.desc())).all()
                history = []
                for enrollment in enrollments:
                    edition = db.get(models.CourseEdition, enrollment.edition_id)
                    if edition:
                        history.append({"course": db.get(models.Course, edition.course_id),
                                        "edition": edition, "enrollment": enrollment})
                student_results.append({"student": student, "history": history})
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "app_name": APP_NAME, "version": APP_VERSION, "stats": stats,
            "user": user, "csrf": csrf_token(request), "accessible_modules": accessible_modules(user),
            "course_q": course_q, "student_q": student_q,
            "course_results": course_results, "student_results": student_results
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
            "roles": ROLES, "csrf": csrf_token(request), "error": "", "version": APP_VERSION})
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

@app.post("/admin/users/{user_id}/edit")
def edit_user(request: Request, user_id: int, full_name: str = Form(...),
              email: str = Form(""), role: str = Form(...), new_password: str = Form(""),
              csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        admin = require_admin(request, db)
        target = db.get(models.User, user_id)
        if not target:
            raise HTTPException(status_code=404, detail="Utente non trovato.")
        if role not in ROLES:
            raise HTTPException(status_code=400, detail="Ruolo non valido.")
        clean_name = full_name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Il nome è obbligatorio.")
        if target.role == "admin" and role != "admin":
            active_admins = db.scalar(select(func.count()).select_from(models.User).where(
                models.User.role == "admin", models.User.is_active.is_(True)
            )) or 0
            if target.is_active and active_admins <= 1:
                raise HTTPException(status_code=400, detail="Non puoi rimuovere l'ultimo amministratore attivo.")
        if new_password and len(new_password) < 12:
            raise HTTPException(status_code=400, detail="La nuova password deve contenere almeno 12 caratteri.")
        target.full_name = clean_name[:160]
        target.email = email.strip().lower() or None
        target.role = role
        if new_password:
            target.password_hash = hash_password(new_password)
        db.commit()
        if target.id == admin.id and target.role != "admin":
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/admin/users", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Email già utilizzata da un altro account.")
    finally:
        db.close()


# --- Moduli operativi: corsi, edizioni, allievi e iscrizioni (v1.0.2) ---
from datetime import date


def module_context(request, db, title, **extra):
    user = current_user(request, db)
    if not user:
        return None
    authorize_request(request, user)
    return {"request": request, "user": user, "csrf": csrf_token(request),
            "app_name": APP_NAME, "version": APP_VERSION, "page_title": title, **extra}


def parse_date(value):
    value = (value or "").strip()
    return date.fromisoformat(value) if value else None


def normalize_header(value):
    raw = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()

def read_regional_profiles_file(raw, filename):
    filename = (filename or "").lower()
    try:
        if filename.endswith(".xlsx"):
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            rows = list(workbook.active.iter_rows(values_only=True))
        elif filename.endswith(".xls"):
            import xlrd
            workbook = xlrd.open_workbook(file_contents=raw)
            sheet = workbook.sheet_by_index(0)
            rows = [sheet.row_values(index) for index in range(sheet.nrows)]
        else:
            raise HTTPException(status_code=400, detail="File Excel non valido.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Impossibile leggere il file Excel INAPP.")
    header_index = None
    headers = []
    for index, row in enumerate(rows[:30]):
        normalized = [normalize_header(value) for value in row]
        if any("titolo" in value for value in normalized) and any("id" in value and "profil" in value for value in normalized):
            header_index, headers = index, normalized
            break
    if header_index is None:
        raise HTTPException(status_code=400, detail="Intestazioni profili INAPP non riconosciute.")
    def find_column(predicate):
        return next((i for i, value in enumerate(headers) if predicate(value)), None)
    id_col = find_column(lambda x: "id" in x and "profil" in x)
    title_col = find_column(lambda x: "titolo" in x)
    description_col = find_column(lambda x: "descrizione" in x)
    eqf_col = find_column(lambda x: "eqf" in x)
    sep_col = find_column(lambda x: "sep" in x)
    region_col = find_column(lambda x: "repertorio" in x or "regione" in x)
    ada_pattern = re.compile(r"ADA[.]?([0-9]{2})[.]([0-9]{2})[.]([0-9]{2})", re.I)
    parsed = []
    for row in rows[header_index + 1:]:
        values = list(row)
        if not any(str(value or "").strip() for value in values):
            continue
        def cell(index):
            return values[index] if index is not None and index < len(values) else ""
        region_value = str(cell(region_col) or "").strip()
        if region_value and "sardegna" not in region_value.lower():
            continue
        raw_id = cell(id_col)
        profile_id = str(raw_id or "").strip()
        if isinstance(raw_id, float) and raw_id.is_integer():
            profile_id = str(int(raw_id))
        title = str(cell(title_col) or "").strip()
        if not profile_id or not title:
            continue
        ada_codes = set()
        for value in values:
            for match in ada_pattern.finditer(str(value or "")):
                ada_codes.add("ADA." + ".".join(match.groups()))
        parsed.append({"external_id": profile_id[:100], "title": title[:250],
                       "description": str(cell(description_col) or "").strip() or None,
                       "eqf": str(cell(eqf_col) or "").strip()[:30] or None,
                       "sep_code": str(cell(sep_col) or "").strip()[:40] or None,
                       "ada_codes": sorted(ada_codes)})
    if not parsed or len(parsed) > 10000:
        raise HTTPException(status_code=400, detail="Il file non contiene profili validi o supera 10.000 righe.")
    return parsed



def _pdf_clean(value):
    return re.sub(r"\s+", " ", (value or "")).strip(" \t\r\n-")

def _pdf_field(text, label, stop_labels):
    lines = text.splitlines()
    label_re = re.compile(r"^\s*" + re.escape(label) + r"\s*(.*?)\s*$", re.I)
    stops = [re.compile(r"^\s*" + re.escape(x) + r"(?:\s|$)", re.I) for x in stop_labels]
    for i in range(len(lines) - 1, -1, -1):
        match = label_re.match(lines[i])
        if not match:
            continue
        parts = [match.group(1)] if match.group(1) else []
        for candidate in lines[i + 1:]:
            if label_re.match(candidate) or any(rx.match(candidate) for rx in stops):
                break
            if re.match(r"^\s*(?:Pagina \d+ di \d+|Data \d{2}/\d{2}/\d{4})", candidate, re.I):
                break
            if candidate.strip():
                parts.append(candidate.strip())
        return "\n".join(parts).strip()
    return ""

def _pdf_numbered_items(value):
    chunks = re.split(r"(?m)^\s*(\d+)\.\s*", value or "")
    result = []
    for i in range(1, len(chunks), 2):
        item = _pdf_clean(chunks[i + 1] if i + 1 < len(chunks) else "")
        if item:
            result.append(item)
    return result

def parse_qualification_pdf(raw):
    try:
        import fitz
        document = fitz.open(stream=raw, filetype="pdf")
    except Exception:
        raise HTTPException(status_code=400, detail="Il PDF non è valido o non può essere aperto.")
    if document.page_count < 1 or document.page_count > 80:
        raise HTTPException(status_code=400, detail="Il PDF deve contenere da 1 a 80 pagine.")
    pages = [page.get_text("text", sort=True) for page in document]
    if not any(text.strip() for text in pages):
        raise HTTPException(status_code=400, detail="Il PDF non contiene testo estraibile. Carica un PDF testuale, non una scansione immagine.")
    first = pages[0]
    profile_line = re.search(r"(?m)^\s*Profilo\s+(\d{3,})\s*[-–]\s*(.+?)\s*$", first)
    if not profile_line:
        raise HTTPException(status_code=400, detail="Scheda non riconosciuta: codice e titolo del profilo non trovati.")
    stops = ["Descrizione", "Settore", "Ambito di attività", "Livello di complessità",
             "Contesto di esercizio", "Standard Formativi", "Sistemi di classificazione a fini statistici"]
    description = _pdf_clean(_pdf_field(first, "Descrizione", stops[1:]))
    context = _pdf_clean(_pdf_field(first, "Contesto di esercizio", ["Livello EQF", "Raccordo Quadro Nazionale", "Standard Formativi"]))
    sector = _pdf_clean(_pdf_field(first, "Settore", stops[2:]))
    activity_scope = _pdf_clean(_pdf_field(first, "Ambito di attività", stops[3:]))
    complexity = _pdf_clean(_pdf_field(first, "Livello di complessità", stops[4:]))
    eqf = _pdf_clean(_pdf_field(first, "Livello EQF", ["Raccordo Quadro Nazionale", "Standard Formativi"]))
    classifications = {}
    for label in ["ISTAT Professioni (CP2011)", "ISTAT professioni CP2021", "ATECO 2007-2022",
                  "Repertorio nazionale delle figure per i percorsi IFTS", "Repertorio IeFP",
                  "Raccordo Quadro Nazionale", "Documento Standard Formativi", "Note",
                  "Data e ora ultimo caricamento"]:
        classifications[label] = _pdf_clean(_pdf_field(first, label, [
            "ISTAT Professioni (CP2011)", "ISTAT professioni CP2021", "ATECO 2007-2022",
            "Repertorio nazionale delle figure per i percorsi IFTS", "Repertorio IeFP",
            "Raccordo Quadro Nazionale", "Documento Standard Formativi", "Note",
            "Data e ora ultimo caricamento", "Altri Repertori di descrizione",
            "Sistemi di classificazione a fini statistici"
        ]))
    areas = []
    for page_text in pages[1:]:
        area_match = re.search(r"Area di attività\s+n[°º]\s*(\d+)", page_text, re.I)
        if not area_match:
            continue
        number = int(area_match.group(1))
        area = {
            "number": number,
            "code": _pdf_clean(_pdf_field(page_text, "Codice AdA", ["Denominazione AdA", "Descrizione della performance", "Unità di competenza"])),
            "title": _pdf_clean(_pdf_field(page_text, "Denominazione AdA", ["Descrizione della performance", "Unità di competenza"])),
            "performance": _pdf_clean(_pdf_field(page_text, "Descrizione della performance", ["Unità di competenza"])),
            "competence_code": _pdf_clean(_pdf_field(page_text, "Codice unità di competenza", ["Abilità", "Conoscenze", "Livello EQF"])),
            "skills": _pdf_numbered_items(_pdf_field(page_text, "Abilità", ["Conoscenze", "Livello EQF"])),
            "knowledge": _pdf_numbered_items(_pdf_field(page_text, "Conoscenze", ["Livello EQF"])),
            "eqf": _pdf_clean(_pdf_field(page_text, "Livello EQF", ["Codice AdA", "Pagina"]))
        }
        if area["code"] and area["title"]:
            areas.append(area)
    if not areas:
        raise HTTPException(status_code=400, detail="Non sono state riconosciute le Aree di attività. Nessun dato è stato importato.")
    if len(areas) > 40 or any(len(x["skills"]) > 100 or len(x["knowledge"]) > 100 for x in areas):
        raise HTTPException(status_code=400, detail="La scheda supera i limiti di sicurezza previsti.")
    return {
        "external_id": profile_line.group(1),
        "title": _pdf_clean(profile_line.group(2)),
        "description": description,
        "sector": sector,
        "activity_scope": activity_scope,
        "complexity": complexity,
        "context": context,
        "eqf": eqf,
        "classifications": classifications,
        "areas": areas
    }


INAPP_PUBLIC_REPERTORY_URL = "https://www.inapp.gov.it/atlantelavoro/repertorio-nazionale-qualificazioni/"

def inapp_public_page():
    request = urllib.request.Request(
        INAPP_PUBLIC_REPERTORY_URL,
        headers={"Accept": "text/html,application/xhtml+xml", "User-Agent": "ExemplaLabEdu/1.0 (+public repertory import)"}
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            if response.status != 200:
                raise ValueError("Il portale pubblico INAPP ha restituito HTTP " + str(response.status))
            raw = response.read(12 * 1024 * 1024 + 1)
            if len(raw) > 12 * 1024 * 1024:
                raise ValueError("La pagina pubblica INAPP supera il limite di 12 MB.")
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        raise ValueError("Portale pubblico INAPP non disponibile (HTTP " + str(exc.code) + ").") from exc
    except urllib.error.URLError as exc:
        raise ValueError("Portale pubblico INAPP non raggiungibile: " + str(exc.reason)) from exc

def inapp_public_sardinia_profiles(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    sector_names = {
        "01":"Agricoltura, silvicoltura e pesca", "02":"Produzioni alimentari",
        "03":"Legno e arredo", "04":"Carta e cartotecnica",
        "05":"Tessile, abbigliamento, calzaturiero e sistema moda", "06":"Chimica",
        "07":"Estrazione gas, petrolio, carbone, minerali e lavorazione pietre",
        "08":"Vetro, ceramica e materiali da costruzione", "09":"Edilizia",
        "10":"Meccanica, produzione e manutenzione di macchine, impiantistica",
        "11":"Trasporti e logistica", "12":"Servizi di distribuzione commerciale",
        "13":"Servizi finanziari e assicurativi", "14":"Servizi digitali",
        "15":"Servizi di telecomunicazione e poste", "16":"Servizi di public utilities",
        "17":"Stampa ed editoria", "18":"Servizi di educazione, formazione e lavoro",
        "19":"Servizi socio-sanitari", "20":"Servizi alla persona",
        "21":"Servizi di attività ricreative e sportive", "22":"Servizi culturali e di spettacolo",
        "23":"Servizi turistici", "24":"Area comune"
    }
    region_node = soup.find(string=lambda value: value and value.strip().casefold() == "sardegna")
    if region_node is None:
        raise ValueError("La sezione Sardegna non è stata individuata nella pagina pubblica INAPP.")
    profiles = []
    current_sep = None
    seen_sectors = set()
    seen_titles = set()
    # Il portale rende i nomi dei profili come nodi testuali separati:
    # si percorre il documento in ordine e ci si ferma all'inizio della regione successiva.
    for node in region_node.find_all_next(string=True):
        value = re.sub(r"\s+", " ", str(node)).strip()
        if not value:
            continue
        normalized = value.casefold()
        if normalized in {"sicilia", "toscana", "umbria", "valle d'aosta", "veneto"}:
            break
        if re.fullmatch(r"(0[1-9]|1[0-9]|2[0-4])", value):
            current_sep = value
            seen_sectors.add(current_sep)
            continue
        if current_sep is None:
            continue
        if normalized in {name.casefold() for name in sector_names.values()}:
            continue
        if normalized.startswith(("processo ", "sequenza ", "ada.", "qnqr")):
            continue
        # Esclude elementi di navigazione e testi non riconducibili a una qualifica.
        if len(value) < 4 or len(value) > 250:
            continue
        if node.parent and node.parent.name in {"script", "style", "noscript", "svg"}:
            continue
        if normalized in seen_titles:
            continue
        # I testi dei profili della sezione regionale sono distinti dai codici SEP
        # e dai titoli dei settori; non si deducono associazioni ADA.
        seen_titles.add(normalized)
        profiles.append({
            "external_id": "public-sardegna-" + current_sep + "-" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16],
            "title": value[:250], "description": None, "sep_code": current_sep
        })
    distinct_sectors = {item["sep_code"] for item in profiles}
    if len(profiles) < 100 or len(profiles) > 1000 or len(distinct_sectors) < 15:
        raise ValueError(
            "La struttura della pagina INAPP è cambiata o la sezione Sardegna è incompleta "
            f"(profili riconosciuti: {len(profiles)}, settori: {len(distinct_sectors)}). Archivio invariato."
        )
    return profiles

def inapp_public_adas(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    pattern = re.compile(r"^(ADA[.]?\d{2}[.]\d{2}[.]\d{2})\s+(.+)$", re.I)
    found = {}
    for anchor in soup.find_all("a"):
        label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True))
        match = pattern.match(label)
        if match:
            code = "ADA." + re.sub(r"^ADA[.]?", "", match.group(1), flags=re.I)
            found[code] = match.group(2).strip()[:250]
    if not found:
        raise ValueError("Il catalogo pubblico delle ADA non è stato riconosciuto. Archivio invariato.")
    if len(found) > 10000:
        raise ValueError("Numero di ADA superiore al limite di sicurezza.")
    return found

def inapp_sync_sardinia_public():
    html = inapp_public_page()
    profiles = inapp_public_sardinia_profiles(html)
    ada_catalog = inapp_public_adas(html)
    imported = updated = 0
    db = SessionLocal()
    try:
        for item in profiles:
            profile = db.scalar(select(models.RegionalProfile).where(
                models.RegionalProfile.external_id == item["external_id"]))
            if profile is None:
                # Riutilizza un profilo preesistente con lo stesso titolo e SEP:
                # i corsi collegati puntano all'ID interno, che resta invariato.
                candidates = db.scalars(select(models.RegionalProfile).where(
                    models.RegionalProfile.source_region == "Sardegna",
                    func.lower(models.RegionalProfile.title) == item["title"].lower()
                )).all()
                profile = next((p for p in candidates if (p.sep_code or "") == item["sep_code"]), None)
            if profile is None:
                profile = models.RegionalProfile(external_id=item["external_id"], title=item["title"])
                db.add(profile)
                imported += 1
            else:
                profile.external_id = item["external_id"]
                updated += 1
            profile.title = item["title"]
            profile.sep_code = item["sep_code"]
            profile.source_region = "Sardegna"
            profile.updated_at = datetime.utcnow()
        for code, title in ada_catalog.items():
            ada_record = db.get(models.RegionalADA, code)
            if ada_record is None:
                db.add(models.RegionalADA(code=code, title=title))
            else:
                ada_record.title = title
        db.commit()
        return imported, updated, len(profiles), len(ada_catalog)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.post("/regional-repertory/import-pdf")
def import_regional_qualification_pdf(request: Request, file: UploadFile = File(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role not in {"admin", "coordinatore", "segreteria"}:
            raise HTTPException(status_code=403, detail="Permessi insufficienti.")
        filename = (file.filename or "").strip()
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Seleziona un file PDF.")
        raw = file.file.read(15 * 1024 * 1024 + 1)
        if len(raw) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Il PDF supera il limite di 15 MB.")
        item = parse_qualification_pdf(raw)
        profile = db.scalar(select(models.RegionalProfile).where(
            models.RegionalProfile.external_id == item["external_id"]))
        if profile is None:
            candidates = db.scalars(select(models.RegionalProfile).where(
                func.lower(models.RegionalProfile.title) == item["title"].lower())).all()
            profile = next((p for p in candidates if p.source_region == "Sardegna"), None)
        if profile is None:
            profile = models.RegionalProfile(external_id=item["external_id"], title=item["title"])
            db.add(profile)
            db.flush()
        profile.external_id = item["external_id"]
        profile.title = item["title"]
        profile.description = item["description"] or None
        profile.eqf = item["eqf"] or None
        profile.source_region = "Sardegna"
        profile.updated_at = datetime.utcnow()
        for area in item["areas"]:
            code = str(area["code"]).strip()
            ada = db.get(models.RegionalADA, code)
            if ada is None:
                db.add(models.RegionalADA(code=code, title=area["title"][:250]))
            else:
                ada.title = area["title"][:250]
            exists = db.scalar(select(models.RegionalProfileADA).where(
                models.RegionalProfileADA.profile_id == profile.id,
                models.RegionalProfileADA.ada_code == code))
            if not exists:
                db.add(models.RegionalProfileADA(profile_id=profile.id, ada_code=code))
        detail = db.get(models.RegionalProfileDetail, profile.id)
        payload = json.dumps(item, ensure_ascii=False)
        if detail is None:
            detail = models.RegionalProfileDetail(profile_id=profile.id, data_json=payload,
                                                   source_filename=filename[:250])
            db.add(detail)
        else:
            detail.data_json = payload
            detail.source_filename = filename[:250]
            detail.imported_at = datetime.utcnow()
        db.commit()
        return RedirectResponse("/regional-repertory?pdf=ok&title=" +
            urllib.parse.quote(item["title"][:100]) + "&areas=" + str(len(item["areas"])), status_code=303)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=400, detail="Importazione PDF non riuscita. Il profilo esistente è rimasto invariato.")
    finally:
        db.close()


@app.post("/regional-repertory/sync")
def sync_regional_repertory(request: Request, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role not in {"admin", "coordinatore", "segreteria"}:
            raise HTTPException(status_code=403, detail="Permessi insufficienti.")
    finally:
        db.close()
    try:
        imported, updated_count, total, ada_total = inapp_sync_sardinia_public()
        return RedirectResponse("/regional-repertory?sync=ok&updated=" + str(imported) +
            "&modified=" + str(updated_count) + "&linked=0&total=" + str(total) + "&adas=" + str(ada_total), status_code=303)
    except ValueError as exc:
        return RedirectResponse("/regional-repertory?sync=error&message=" +
            urllib.parse.quote(str(exc)[:240]), status_code=303)
    except Exception:
        return RedirectResponse("/regional-repertory?sync=error&message=" +
            urllib.parse.quote("Errore imprevisto durante la lettura del repertorio pubblico INAPP. Archivio invariato."), status_code=303)

@app.get("/regional-repertory", response_class=HTMLResponse)
def regional_repertory_page(request: Request, q: str = "", updated: int = -1, linked: int = 0, skipped: int = 0):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Repertorio regionale")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        stmt = select(models.RegionalProfile).order_by(models.RegionalProfile.title)
        if q.strip():
            term = "%" + q.strip() + "%"
            stmt = stmt.where(models.RegionalProfile.title.ilike(term) | models.RegionalProfile.external_id.ilike(term))
        profiles = db.scalars(stmt.limit(1000)).all()
        profile_rows = []
        for profile in profiles:
            links = db.scalars(select(models.RegionalProfileADA).where(models.RegionalProfileADA.profile_id == profile.id)).all()
            detail = db.get(models.RegionalProfileDetail, profile.id)
            detail_data = json.loads(detail.data_json) if detail else None
            profile_rows.append({"profile": profile, "adas": links, "detail": detail_data})
        total_profiles = db.scalar(select(func.count()).select_from(models.RegionalProfile)) or 0
        total_adas = db.scalar(select(func.count()).select_from(models.RegionalADA)) or 0
        ctx.update({"profiles": profile_rows, "q": q, "total_profiles": total_profiles,
                    "total_adas": total_adas, "updated": updated, "linked": linked, "skipped": skipped})
        return templates.TemplateResponse("regional_repertory.html", ctx)
    finally:
        db.close()

@app.post("/regional-repertory/import")
def import_regional_repertory(request: Request, file: UploadFile = File(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role not in {"admin", "coordinatore", "segreteria"}:
            raise HTTPException(status_code=403, detail="Permessi insufficienti.")
        filename = (file.filename or "").lower()
        if not filename.endswith((".xls", ".xlsx")):
            raise HTTPException(status_code=400, detail="Seleziona il file Excel ufficiale INAPP.")
        raw = file.file.read(20 * 1024 * 1024 + 1)
        if len(raw) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File superiore a 20 MB.")
        parsed = read_regional_profiles_file(raw, filename)
        imported = linked = updated_count = 0
        for item in parsed:
            profile = db.scalar(select(models.RegionalProfile).where(models.RegionalProfile.external_id == item["external_id"]))
            if profile is None:
                profile = models.RegionalProfile(external_id=item["external_id"])
                db.add(profile)
                imported += 1
            else:
                updated_count += 1
            profile.title = item["title"]
            profile.description = item["description"]
            profile.eqf = item["eqf"]
            profile.sep_code = item["sep_code"]
            profile.source_region = "Sardegna"
            profile.updated_at = datetime.utcnow()
            db.flush()
            if item["ada_codes"]:
                incoming = set(item["ada_codes"])
                old_links = db.scalars(select(models.RegionalProfileADA).where(models.RegionalProfileADA.profile_id == profile.id)).all()
                old_codes = {link.ada_code for link in old_links}
                for link in old_links:
                    if link.ada_code not in incoming:
                        db.delete(link)
                for code in incoming:
                    if db.get(models.RegionalADA, code) is None:
                        db.add(models.RegionalADA(code=code, title=code))
                    if code not in old_codes:
                        db.add(models.RegionalProfileADA(profile_id=profile.id, ada_code=code))
                        linked += 1
        db.commit()
        return RedirectResponse("/regional-repertory?updated=" + str(imported) + "&linked=" + str(linked) + "&skipped=" + str(updated_count), status_code=303)
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Aggiornamento non completato: identificativi duplicati.")
    finally:
        db.close()

@app.get("/courses", response_class=HTMLResponse)
def courses_page(request: Request, q: str = ""):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Corsi ed edizioni")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        stmt = select(models.Course).order_by(models.Course.title)
        if q.strip(): stmt = stmt.where(models.Course.title.ilike(f"%{q.strip()}%") | models.Course.code.ilike(f"%{q.strip()}%"))
        courses = db.scalars(stmt).all()
        regional_profiles = db.scalars(select(models.RegionalProfile).order_by(models.RegionalProfile.title)).all()
        editions = {c.id: db.scalars(select(models.CourseEdition).where(models.CourseEdition.course_id == c.id).order_by(models.CourseEdition.start_date.desc())).all() for c in courses}
        modules = {c.id: db.scalars(select(models.CourseModule).where(models.CourseModule.course_id == c.id).order_by(models.CourseModule.position, models.CourseModule.id)).all() for c in courses}
        teachers = db.scalars(select(models.Teacher).order_by(models.Teacher.last_name, models.Teacher.first_name)).all()
        staff_members = db.scalars(select(models.StaffMember).order_by(models.StaffMember.last_name, models.StaffMember.first_name)).all()
        tutors = [person for person in staff_members if person.role_primary == "Tutor" or person.role_secondary == "Tutor"]
        profile_adas = {}
        for profile in regional_profiles:
            links = db.scalars(select(models.RegionalProfileADA).where(models.RegionalProfileADA.profile_id == profile.id)).all()
            profile_adas[profile.id] = [(link.ada_code, link.ada.title if link.ada else link.ada_code) for link in links]
        ctx.update({"courses": courses, "editions": editions, "modules": modules, "teachers": teachers,
                    "profile_adas": profile_adas, "regional_profiles": regional_profiles, "staff_members": staff_members, "tutors": tutors, "q": q})
        return templates.TemplateResponse("courses.html", ctx)
    finally: db.close()


@app.post("/courses")
def create_course(request: Request, code: str = Form(...), title: str = Form(...), category: str = Form(""),
                  funding_type: str = Form(""), cup: str = Form(""), local_code: str = Form(""),
                  regional_profile_id: int = Form(0), total_hours: str = Form("0"), status: str = Form("bozza"),
                  description: str = Form(""), tutor_staff_id: int = Form(0), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(status_code=403)
        if status not in {"bozza", "attivo", "concluso", "sospeso"}: raise HTTPException(400, "Stato corso non valido")
        tutor = db.get(models.StaffMember, tutor_staff_id) if tutor_staff_id else None
        if not tutor or not (tutor.role_primary == "Tutor" or tutor.role_secondary == "Tutor"):
            raise HTTPException(400, "Per ogni corso è obbligatorio nominare una persona con mansione Tutor.")
        profile_id = regional_profile_id or None
        if profile_id and not db.get(models.RegionalProfile, profile_id):
            raise HTTPException(400, "Profilo di qualificazione non valido.")
        if category.strip().lower() == "corsi regione sardegna":
            if funding_type.strip().lower() not in {"autofinanziato", "finanziato"}:
                raise HTTPException(400, "Per i corsi Regione Sardegna seleziona autofinanziato o finanziato.")
        regional_funded = category.strip().lower() == "corsi regione sardegna" and funding_type.strip().lower() == "finanziato"
        clean_cup = (cup or "").strip().upper() if regional_funded else None
        if clean_cup and (len(clean_cup) != 15 or not clean_cup.isalnum()):
            raise HTTPException(400, "Il CUP deve contenere 15 caratteri alfanumerici.")
        clean_local_code = (local_code or "").strip()[:80] if regional_funded else None
        try:
            parsed_total_hours = parse_finite_number(total_hours, "Ore totali del corso", minimum=0, maximum=100000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        db.add(models.Course(code=code.strip().upper(), title=title.strip(), category=category.strip() or None,
            funding_type=funding_type.strip() or None, cup=clean_cup or None, local_code=clean_local_code or None,
            regional_profile_id=profile_id, total_hours=parsed_total_hours, status=status,
            description=description.strip() or None, tutor_staff_id=tutor.id))
        db.commit()
        return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice corso già utilizzato")
    finally: db.close()


@app.post("/courses/{course_id}/edit")
def edit_course(request: Request, course_id: int, code: str = Form(...), title: str = Form(...), category: str = Form(""),
                funding_type: str = Form(""), cup: str = Form(""), local_code: str = Form(""),
                regional_profile_id: int = Form(0), total_hours: str = Form("0"), status: str = Form("bozza"),
                description: str = Form(""), tutor_staff_id: int = Form(0), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(status_code=403)
        obj = db.get(models.Course, course_id)
        if not obj: raise HTTPException(404)
        if status not in {"bozza", "attivo", "concluso", "sospeso"}: raise HTTPException(400)
        tutor = db.get(models.StaffMember, tutor_staff_id) if tutor_staff_id else None
        if not tutor or not (tutor.role_primary == "Tutor" or tutor.role_secondary == "Tutor"):
            raise HTTPException(400, "Per ogni corso è obbligatorio nominare una persona con mansione Tutor.")
        profile_id = regional_profile_id or None
        if profile_id and not db.get(models.RegionalProfile, profile_id):
            raise HTTPException(400, "Profilo di qualificazione non valido.")
        if category.strip().lower() == "corsi regione sardegna":
            if funding_type.strip().lower() not in {"autofinanziato", "finanziato"}:
                raise HTTPException(400, "Per i corsi Regione Sardegna seleziona autofinanziato o finanziato.")
        regional_funded = category.strip().lower() == "corsi regione sardegna" and funding_type.strip().lower() == "finanziato"
        clean_cup = (cup or "").strip().upper() if regional_funded else None
        if clean_cup and (len(clean_cup) != 15 or not clean_cup.isalnum()):
            raise HTTPException(400, "Il CUP deve contenere 15 caratteri alfanumerici.")
        clean_local_code = (local_code or "").strip()[:80] if regional_funded else None
        obj.code=code.strip().upper(); obj.title=title.strip(); obj.category=category.strip() or None
        obj.funding_type=funding_type.strip() or None; obj.cup=clean_cup or None; obj.local_code=clean_local_code or None
        try:
            parsed_total_hours = parse_finite_number(total_hours, "Ore totali del corso", minimum=0, maximum=100000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        obj.regional_profile_id=profile_id
        obj.total_hours=parsed_total_hours; obj.status=status; obj.description=description.strip() or None; obj.tutor_staff_id=tutor.id
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice corso già utilizzato")
    finally: db.close()



@app.post("/courses/{course_id}/modules")
def create_course_module(request: Request, course_id: int, title: str = Form(...),
                         description: str = Form(""), duration_hours: str = Form("0"),
                         ada_code: str = Form(""), teacher_ids: list[int] = Form([]),
                         csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        course = db.get(models.Course, course_id)
        if not course: raise HTTPException(404)
        try:
            hours = parse_finite_number(duration_hours, "Durata del modulo", minimum=0.01, maximum=10000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        regional = bool(course.regional_profile_id) or (course.category or "").strip().lower() == "corsi regione sardegna"
        ada = ada_code.strip() or None
        if regional:
            if not course.regional_profile_id:
                raise HTTPException(400, "Collega prima un profilo regionale al corso.")
            if not ada:
                raise HTTPException(400, "Per i corsi regionali è obbligatorio selezionare un'AdA per ogni modulo.")
            valid = db.scalar(select(models.RegionalProfileADA.id).where(
                models.RegionalProfileADA.profile_id == course.regional_profile_id,
                models.RegionalProfileADA.ada_code == ada))
            if not valid: raise HTTPException(400, "L'AdA selezionata non appartiene al profilo collegato al corso.")
        else:
            ada = None
        selected = db.scalars(select(models.Teacher).where(models.Teacher.id.in_(set(teacher_ids)))).all() if teacher_ids else []
        if len(selected) != len(set(teacher_ids)): raise HTTPException(400, "Uno o più docenti selezionati non sono validi.")
        position = db.scalar(select(func.max(models.CourseModule.position)).where(models.CourseModule.course_id == course_id)) or 0
        module = models.CourseModule(course_id=course_id, title=title.strip(), description=description.strip() or None,
                                     duration_hours=hours, ada_code=ada, position=position + 1, teachers=selected)
        db.add(module); db.commit()
        return RedirectResponse("/courses", status_code=303)
    finally: db.close()


@app.post("/courses/{course_id}/modules/{module_id}/edit")
def edit_course_module(request: Request, course_id: int, module_id: int, title: str = Form(...),
                       description: str = Form(""), duration_hours: str = Form("0"),
                       ada_code: str = Form(""), teacher_ids: list[int] = Form([]),
                       csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        course = db.get(models.Course, course_id); module = db.get(models.CourseModule, module_id)
        if not course or not module or module.course_id != course_id: raise HTTPException(404)
        try:
            hours = parse_finite_number(duration_hours, "Durata del modulo", minimum=0.01, maximum=10000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        regional = bool(course.regional_profile_id) or (course.category or "").strip().lower() == "corsi regione sardegna"
        ada = ada_code.strip() or None
        if regional:
            if not course.regional_profile_id or not ada:
                raise HTTPException(400, "Per i corsi regionali seleziona un'AdA del profilo collegato.")
            valid = db.scalar(select(models.RegionalProfileADA.id).where(
                models.RegionalProfileADA.profile_id == course.regional_profile_id,
                models.RegionalProfileADA.ada_code == ada))
            if not valid: raise HTTPException(400, "L'AdA selezionata non appartiene al profilo collegato al corso.")
        else: ada = None
        selected = db.scalars(select(models.Teacher).where(models.Teacher.id.in_(set(teacher_ids)))).all() if teacher_ids else []
        if len(selected) != len(set(teacher_ids)): raise HTTPException(400, "Uno o più docenti selezionati non sono validi.")
        module.title=title.strip(); module.description=description.strip() or None
        module.duration_hours=hours; module.ada_code=ada; module.teachers=selected
        db.commit()
        return RedirectResponse("/courses", status_code=303)
    finally: db.close()


@app.post("/courses/{course_id}/modules/{module_id}/delete")
def delete_course_module(request: Request, course_id: int, module_id: int, csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        module = db.get(models.CourseModule, module_id)
        if not module or module.course_id != course_id: raise HTTPException(404)
        db.delete(module); db.commit()
        return RedirectResponse("/courses", status_code=303)
    finally: db.close()


@app.post("/courses/{course_id}/editions")
def create_edition(request: Request, course_id: int, code: str = Form(...), name: str = Form(""),
                    start_date: str = Form(""), end_date: str = Form(""), location: str = Form(""),
                    planned_hours: str = Form("0"), status: str = Form("programmata"),
                    teacher_ids: list[int] = Form([]), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        course=db.get(models.Course, course_id)
        if not course: raise HTTPException(404)
        start=parse_date(start_date); end=parse_date(end_date)
        if start and end and end < start: raise HTTPException(400, "La data di fine precede quella di inizio")
        if status not in {"programmata", "attiva", "conclusa", "sospesa"}: raise HTTPException(400)
        selected_teachers = db.scalars(select(models.Teacher).where(models.Teacher.id.in_(set(teacher_ids)))).all() if teacher_ids else []
        if len(selected_teachers) != len(set(teacher_ids)):
            raise HTTPException(400, "Uno o più docenti selezionati non sono validi.")
        try:
            parsed_planned_hours = parse_finite_number(planned_hours, "Ore previste dell'edizione", minimum=0, maximum=100000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        edition = models.CourseEdition(course_id=course_id, code=code.strip().upper(), name=name.strip() or None,
            start_date=start, end_date=end, location=location.strip() or None, planned_hours=parsed_planned_hours,
            status=status, teachers=selected_teachers)
        db.add(edition)
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice edizione già utilizzato")
    finally: db.close()


@app.post("/editions/{edition_id}/edit")
def edit_edition(request: Request, edition_id: int, code: str = Form(...), name: str = Form(""),
                 start_date: str = Form(""), end_date: str = Form(""), location: str = Form(""),
                 planned_hours: str = Form("0"), status: str = Form("programmata"),
                 teacher_ids: list[int] = Form([]), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        obj=db.get(models.CourseEdition, edition_id)
        if not obj: raise HTTPException(404)
        start=parse_date(start_date); end=parse_date(end_date)
        if start and end and end < start: raise HTTPException(400, "La data di fine precede quella di inizio")
        if status not in {"programmata", "attiva", "conclusa", "sospesa"}: raise HTTPException(400)
        selected_teachers = db.scalars(select(models.Teacher).where(models.Teacher.id.in_(set(teacher_ids)))).all() if teacher_ids else []
        if len(selected_teachers) != len(set(teacher_ids)):
            raise HTTPException(400, "Uno o più docenti selezionati non sono validi.")
        obj.code=code.strip().upper(); obj.name=name.strip() or None; obj.start_date=start; obj.end_date=end
        try:
            parsed_planned_hours = parse_finite_number(planned_hours, "Ore previste dell'edizione", minimum=0, maximum=100000)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        obj.location=location.strip() or None; obj.planned_hours=parsed_planned_hours; obj.status=status
        obj.teachers = selected_teachers
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice edizione già utilizzato")
    finally: db.close()


@app.post("/editions/{edition_id}/delete")
def delete_edition(request: Request, edition_id: int, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(403)
        edition = db.get(models.CourseEdition, edition_id)
        if not edition:
            raise HTTPException(404, "Edizione non trovata.")
        lesson_ids = db.scalars(select(models.Lesson.id).where(models.Lesson.edition_id == edition_id)).all()
        if lesson_ids:
            db.query(models.Attendance).filter(models.Attendance.lesson_id.in_(lesson_ids)).delete(synchronize_session=False)
        exam_ids = db.scalars(select(models.ExamSession.id).where(models.ExamSession.edition_id == edition_id)).all()
        if exam_ids:
            db.query(models.ExamCandidate).filter(models.ExamCandidate.exam_session_id.in_(exam_ids)).delete(synchronize_session=False)
        db.query(models.ExamSession).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.query(models.Enrollment).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.query(models.Expense).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.query(models.EditionTeacherCost).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.query(models.EditionAdministrativeStaff).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.execute(models.edition_teachers.delete().where(models.edition_teachers.c.edition_id == edition_id))
        db.delete(edition)
        db.commit()
        return RedirectResponse("/courses", status_code=303)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.get("/students/export.csv")
def export_students_csv(request: Request):
    db = SessionLocal()
    try:
        require_user(request, db)
        students = db.scalars(select(models.Student).order_by(
            models.Student.last_name, models.Student.first_name
        )).all()
        output = io.StringIO(newline="")
        writer = csv.writer(output, delimiter=";")
        writer.writerow(["nome", "cognome", "codice_fiscale", "data_nascita", "email", "telefono", "note"])
        for student in students:
            writer.writerow([
                student.first_name, student.last_name, student.tax_code or "",
                student.birth_date.isoformat() if student.birth_date else "",
                student.email or "", student.phone or "", student.notes or ""
            ])
        content = "\\ufeff" + output.getvalue()
        filename = "exemplalabedu-allievi-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".csv"
        return Response(content=content, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    finally:
        db.close()


@app.post("/students/import.csv")
def import_students_csv(request: Request, file: UploadFile = File(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_user(request, db)
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Seleziona un file CSV.")
        raw = file.file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Il file CSV supera il limite di 5 MB.")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Il file deve essere codificato in UTF-8.")
        try:
            dialect = csv.Sniffer().sniff(content[:4096], delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ";"
        reader = csv.DictReader(io.StringIO(content), dialect=dialect)
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="Il CSV è vuoto o non contiene intestazioni.")
        normalized = {str(name or "").strip().lower(): name for name in reader.fieldnames}
        aliases = {
            "nome": ("nome", "first_name"),
            "cognome": ("cognome", "last_name"),
            "codice_fiscale": ("codice_fiscale", "codice fiscale", "tax_code"),
            "data_nascita": ("data_nascita", "data di nascita", "birth_date"),
            "email": ("email",),
            "telefono": ("telefono", "phone"),
            "note": ("note", "notes"),
        }
        columns = {key: next((normalized[a] for a in names if a in normalized), None)
                   for key, names in aliases.items()}
        if not columns["nome"] or not columns["cognome"]:
            raise HTTPException(status_code=400, detail="Il CSV deve contenere almeno le colonne nome e cognome.")
        existing_codes = {str(code).upper() for code in db.scalars(
            select(models.Student.tax_code).where(models.Student.tax_code.is_not(None))
        ).all()}
        imported = skipped = 0
        for row_number, row in enumerate(reader, start=2):
            if row_number > 5001:
                raise HTTPException(status_code=400, detail="Il CSV supera il limite di 5.000 righe.")
            first_name = str(row.get(columns["nome"]) or "").strip()
            last_name = str(row.get(columns["cognome"]) or "").strip()
            tax_code = str(row.get(columns["codice_fiscale"]) or "").strip().upper() if columns["codice_fiscale"] else ""
            if not first_name or not last_name or len(first_name) > 100 or len(last_name) > 100:
                skipped += 1
                continue
            if tax_code and (len(tax_code) != 16 or tax_code in existing_codes):
                skipped += 1
                continue
            birth_value = str(row.get(columns["data_nascita"]) or "").strip() if columns["data_nascita"] else ""
            try:
                birth_date = parse_date(birth_value) if birth_value else None
            except ValueError:
                try:
                    birth_date = datetime.strptime(birth_value, "%d/%m/%Y").date()
                except ValueError:
                    skipped += 1
                    continue
            email = str(row.get(columns["email"]) or "").strip() if columns["email"] else ""
            phone = str(row.get(columns["telefono"]) or "").strip() if columns["telefono"] else ""
            notes = str(row.get(columns["note"]) or "").strip() if columns["note"] else ""
            if len(email) > 200 or len(phone) > 40:
                skipped += 1
                continue
            db.add(models.Student(
                first_name=first_name, last_name=last_name, tax_code=tax_code or None,
                birth_date=birth_date, email=email or None, phone=phone or None, notes=notes or None
            ))
            if tax_code:
                existing_codes.add(tax_code)
            imported += 1
        db.commit()
        return RedirectResponse(f"/students?imported={imported}&skipped={skipped}", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Importazione annullata: è stato rilevato un codice fiscale duplicato.")
    finally:
        db.close()


@app.get("/students", response_class=HTMLResponse)
def students_page(request: Request, q: str = "", imported: int = -1, skipped: int = 0):
    db=SessionLocal()
    try:
        ctx=module_context(request, db, "Allievi")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        stmt=select(models.Student).order_by(models.Student.last_name, models.Student.first_name)
        if q.strip():
            term=f"%{q.strip()}%"
            stmt=stmt.where(models.Student.first_name.ilike(term) | models.Student.last_name.ilike(term) | models.Student.tax_code.ilike(term))
        students=db.scalars(stmt).all()
        ctx.update({"students":students,"q":q,"imported":imported,"skipped":skipped})
        return templates.TemplateResponse("students.html", ctx)
    finally: db.close()


@app.post("/students")
def create_student(request: Request, first_name: str = Form(...), last_name: str = Form(...), tax_code: str = Form(""),
                   email: str = Form(""), phone: str = Form(""), birth_date: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        db.add(models.Student(first_name=first_name.strip(), last_name=last_name.strip(), tax_code=tax_code.strip().upper() or None,
            email=email.strip() or None, phone=phone.strip() or None, birth_date=parse_date(birth_date), notes=notes.strip() or None))
        db.commit(); return RedirectResponse("/students", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice fiscale già presente in anagrafica")
    finally: db.close()


@app.post("/students/{student_id}/edit")
def edit_student(request: Request, student_id: int, first_name: str = Form(...), last_name: str = Form(...), tax_code: str = Form(""),
                 email: str = Form(""), phone: str = Form(""), birth_date: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        obj=db.get(models.Student, student_id)
        if not obj: raise HTTPException(404)
        obj.first_name=first_name.strip(); obj.last_name=last_name.strip(); obj.tax_code=tax_code.strip().upper() or None
        obj.email=email.strip() or None; obj.phone=phone.strip() or None; obj.birth_date=parse_date(birth_date); obj.notes=notes.strip() or None
        db.commit(); return RedirectResponse("/students", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice fiscale già presente in anagrafica")
    finally: db.close()


@app.get("/editions/{edition_id}/enrollments", response_class=HTMLResponse)
def enrollments_page(request: Request, edition_id: int, imported: int = -1, skipped: int = 0):
    db=SessionLocal()
    try:
        ctx=module_context(request, db, "Iscritti all'edizione")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        edition=db.get(models.CourseEdition, edition_id)
        if not edition: raise HTTPException(404)
        course=db.get(models.Course, edition.course_id)
        enrollments=db.scalars(select(models.Enrollment).where(models.Enrollment.edition_id==edition_id).order_by(models.Enrollment.enrollment_date.desc())).all()
        enrolled_ids={e.student_id for e in enrollments}
        students=db.scalars(select(models.Student).order_by(models.Student.last_name, models.Student.first_name)).all()
        ctx.update({"edition":edition,"course":course,"enrollments":enrollments,"students":[s for s in students if s.id not in enrolled_ids],
                    "imported": imported, "skipped": skipped})
        return templates.TemplateResponse("enrollments.html", ctx)
    finally: db.close()


@app.get("/editions/{edition_id}/enrollments/export.csv")
def export_edition_enrollments_csv(request: Request, edition_id: int):
    db=SessionLocal()
    try:
        require_user(request, db)
        edition=db.get(models.CourseEdition, edition_id)
        if not edition: raise HTTPException(404)
        course=db.get(models.Course, edition.course_id)
        enrollments=db.scalars(select(models.Enrollment).where(models.Enrollment.edition_id==edition_id).order_by(models.Enrollment.id)).all()
        output=io.StringIO()
        writer=csv.writer(output, delimiter=";")
        writer.writerow(["codice_edizione","codice_corso","codice_fiscale","nome","cognome","data_iscrizione","stato"])
        for enrollment in enrollments:
            student=db.get(models.Student, enrollment.student_id)
            if not student: continue
            writer.writerow([edition.code, course.code if course else "", student.tax_code or "",
                             student.first_name, student.last_name,
                             enrollment.enrollment_date.isoformat() if enrollment.enrollment_date else "",
                             enrollment.status or "iscritto"])
        content="\ufeff"+output.getvalue()
        filename="exemplalabedu-iscrizioni-"+edition.code.replace(" ","-")+"-"+datetime.now().strftime("%Y%m%d-%H%M%S")+".csv"
        return Response(content=content, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    finally: db.close()


@app.post("/editions/{edition_id}/enrollments/import.csv")
async def import_edition_enrollments_csv(request: Request, edition_id: int,
                                         file: UploadFile = File(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db=SessionLocal()
    try:
        require_user(request, db)
        edition=db.get(models.CourseEdition, edition_id)
        if not edition: raise HTTPException(404)
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise HTTPException(400, "Seleziona un file CSV")
        raw=await file.read(5*1024*1024+1)
        if len(raw)>5*1024*1024:
            raise HTTPException(413, "Il file supera il limite di 5 MB")
        try:
            content=raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(400, "Il file deve essere codificato in UTF-8")
        if not content.strip():
            raise HTTPException(400, "Il file CSV è vuoto")
        try:
            delimiter=csv.Sniffer().sniff(content[:8192], delimiters=";,\\t").delimiter
        except csv.Error:
            delimiter=";"
        reader=csv.DictReader(io.StringIO(content), delimiter=delimiter)
        if not reader.fieldnames:
            raise HTTPException(400, "Intestazioni CSV mancanti")
        aliases={
            "codice_fiscale":"tax_code","cf":"tax_code","tax_code":"tax_code",
            "nome":"first_name","first_name":"first_name",
            "cognome":"last_name","last_name":"last_name",
            "data_iscrizione":"enrollment_date","enrollment_date":"enrollment_date",
            "stato":"status","status":"status","codice_edizione":"edition_code",
            "edition_code":"edition_code"
        }
        normalized={}
        for header in reader.fieldnames:
            key=(header or "").strip().lower().replace(" ","_")
            if key in aliases: normalized[aliases[key]]=header
        if not ("tax_code" in normalized or {"first_name","last_name"}.issubset(normalized)):
            raise HTTPException(400, "Il CSV deve contenere codice_fiscale oppure nome e cognome")
        rows=list(reader)
        if len(rows)>5000:
            raise HTTPException(413, "Il CSV supera il limite di 5.000 righe")
        imported_count=0
        skipped_count=0
        existing_ids={x.student_id for x in db.scalars(select(models.Enrollment).where(models.Enrollment.edition_id==edition_id)).all()}
        status_values={"iscritto","ammesso","ritirato","completato","escluso"}
        for row in rows:
            def value(field):
                header=normalized.get(field)
                return (row.get(header) or "").strip() if header else ""
            row_edition=value("edition_code")
            if row_edition and row_edition.casefold()!=edition.code.casefold():
                skipped_count+=1
                continue
            tax_code=value("tax_code").upper()
            student=None
            if tax_code:
                if len(tax_code)!=16 or not tax_code.isalnum():
                    skipped_count+=1
                    continue
                student=db.scalar(select(models.Student).where(func.upper(models.Student.tax_code)==tax_code))
            else:
                first=value("first_name")
                last=value("last_name")
                if not first or not last:
                    skipped_count+=1
                    continue
                matches=db.scalars(select(models.Student).where(
                    func.lower(models.Student.first_name)==first.lower(),
                    func.lower(models.Student.last_name)==last.lower()
                )).all()
                if len(matches)==1:
                    student=matches[0]
            if not student or student.id in existing_ids:
                skipped_count+=1
                continue
            raw_date=value("enrollment_date")
            try:
                enrollment_date=parse_date(raw_date) if raw_date else date.today()
                if raw_date and enrollment_date is None: raise ValueError()
            except (ValueError, TypeError):
                try:
                    enrollment_date=datetime.strptime(raw_date,"%d/%m/%Y").date() if raw_date else None
                except ValueError:
                    skipped_count+=1
                    continue
            status=value("status").lower() or "iscritto"
            if status not in status_values:
                skipped_count+=1
                continue
            db.add(models.Enrollment(edition_id=edition_id, student_id=student.id,
                                     enrollment_date=enrollment_date, status=status))
            existing_ids.add(student.id)
            imported_count+=1
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(400, "Importazione non riuscita: verifica le iscrizioni duplicate")
        return RedirectResponse(f"/editions/{edition_id}/enrollments?imported={imported_count}&skipped={skipped_count}", status_code=303)
    finally:
        await file.close()
        db.close()


@app.post("/editions/{edition_id}/enrollments")
def create_enrollment(request: Request, edition_id: int, student_id: int = Form(...), enrollment_date: str = Form(""),
                      status: str = Form("iscritto"), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        if not db.get(models.CourseEdition, edition_id) or not db.get(models.Student, student_id): raise HTTPException(404)
        if status not in {"iscritto", "ammesso", "ritirato", "completato", "escluso"}: raise HTTPException(400)
        existing=db.scalar(select(models.Enrollment).where(models.Enrollment.edition_id==edition_id, models.Enrollment.student_id==student_id))
        if existing: raise HTTPException(400, "Allievo già iscritto a questa edizione")
        db.add(models.Enrollment(edition_id=edition_id, student_id=student_id, enrollment_date=parse_date(enrollment_date) or date.today(), status=status))
        db.commit(); return RedirectResponse(f"/editions/{edition_id}/enrollments", status_code=303)
    finally: db.close()


@app.post("/enrollments/{enrollment_id}/status")
def update_enrollment_status(request: Request, enrollment_id: int, status: str = Form(...), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        obj=db.get(models.Enrollment, enrollment_id)
        if not obj: raise HTTPException(404)
        if status not in {"iscritto", "ammesso", "ritirato", "completato", "escluso"}: raise HTTPException(400)
        edition_id=obj.edition_id; obj.status=status; db.commit()
        return RedirectResponse(f"/editions/{edition_id}/enrollments", status_code=303)
    finally: db.close()




# --- Gestione del personale professionale e amministrativo ---
PERSONNEL_ROLES = ["Direttore amministrativo", "Coordinatore delle azioni di tutoring e di docenza", "Progettista", "Tutor", "Responsabile monitoraggio e della valutazione"]

def validate_personnel_roles(primary, secondary):
    if primary not in PERSONNEL_ROLES or (secondary and secondary not in PERSONNEL_ROLES):
        raise HTTPException(status_code=400, detail="Mansione non valida.")
    if secondary and secondary == primary:
        raise HTTPException(status_code=400, detail="Seleziona due mansioni diverse.")
    return primary, (secondary or None)

@app.get("/personnel", response_class=HTMLResponse)
def personnel_page(request: Request, q: str = ""):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Gestione del personale")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        stmt = select(models.StaffMember).order_by(models.StaffMember.last_name, models.StaffMember.first_name)
        if q.strip():
            term = f"%{q.strip()}%"
            stmt = stmt.where(models.StaffMember.first_name.ilike(term) | models.StaffMember.last_name.ilike(term) | models.StaffMember.tax_code.ilike(term))
        people = db.scalars(stmt).all()
        ctx.update({"people": people, "q": q, "personnel_roles": PERSONNEL_ROLES})
        return templates.TemplateResponse("personnel.html", ctx)
    finally: db.close()

@app.post("/personnel")
def create_personnel(request: Request, first_name: str = Form(...), last_name: str = Form(...), tax_code: str = Form(""), email: str = Form(""), phone: str = Form(""), role_primary: str = Form(...), role_secondary: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        require_user(request, db)
        primary, secondary = validate_personnel_roles(role_primary, role_secondary)
        db.add(models.StaffMember(first_name=first_name.strip(), last_name=last_name.strip(), tax_code=tax_code.strip().upper() or None, email=email.strip() or None, phone=phone.strip() or None, role_primary=primary, role_secondary=secondary))
        db.commit()
        return RedirectResponse("/personnel", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(status_code=400, detail="Codice fiscale già presente nel personale.")
    finally: db.close()

@app.post("/personnel/{person_id}/edit")
def edit_personnel(request: Request, person_id: int, first_name: str = Form(...), last_name: str = Form(...), tax_code: str = Form(""), email: str = Form(""), phone: str = Form(""), role_primary: str = Form(...), role_secondary: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        require_user(request, db)
        person = db.get(models.StaffMember, person_id)
        if not person: raise HTTPException(status_code=404, detail="Persona non trovata.")
        primary, secondary = validate_personnel_roles(role_primary, role_secondary)
        person.first_name=first_name.strip(); person.last_name=last_name.strip()
        person.tax_code=tax_code.strip().upper() or None; person.email=email.strip() or None; person.phone=phone.strip() or None
        person.role_primary=primary; person.role_secondary=secondary
        db.commit()
        return RedirectResponse("/personnel", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(status_code=400, detail="Codice fiscale già presente nel personale.")
    finally: db.close()

# --- Modulo anagrafica docenti (v1.0.4) ---

@app.get("/teachers", response_class=HTMLResponse)
def teachers_page(request: Request, q: str = ""):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Docenti")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        stmt = select(models.Teacher).order_by(models.Teacher.last_name, models.Teacher.first_name)
        if q.strip():
            term = f"%{q.strip()}%"
            stmt = stmt.where(models.Teacher.first_name.ilike(term) | models.Teacher.last_name.ilike(term) | models.Teacher.tax_code.ilike(term))
        teachers = db.scalars(stmt).all()
        ctx.update({"teachers": teachers, "q": q})
        return templates.TemplateResponse("teachers.html", ctx)
    finally:
        db.close()


@app.post("/teachers")
def create_teacher(request: Request, first_name: str = Form(...), last_name: str = Form(...),
                   tax_code: str = Form(""), email: str = Form(""), phone: str = Form(""),
                   qualifications: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        db.add(models.Teacher(first_name=first_name.strip(), last_name=last_name.strip(),
            tax_code=tax_code.strip().upper() or None, email=email.strip() or None,
            phone=phone.strip() or None, qualifications=qualifications.strip() or None,
            notes=notes.strip() or None))
        db.commit()
        return RedirectResponse("/teachers", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Codice fiscale già presente nell'anagrafica docenti")
    finally:
        db.close()


@app.post("/teachers/{teacher_id}/edit")
def edit_teacher(request: Request, teacher_id: int, first_name: str = Form(...), last_name: str = Form(...),
                 tax_code: str = Form(""), email: str = Form(""), phone: str = Form(""),
                 qualifications: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        teacher = db.get(models.Teacher, teacher_id)
        if not teacher:
            raise HTTPException(status_code=404)
        teacher.first_name = first_name.strip()
        teacher.last_name = last_name.strip()
        teacher.tax_code = tax_code.strip().upper() or None
        teacher.email = email.strip() or None
        teacher.phone = phone.strip() or None
        teacher.qualifications = qualifications.strip() or None
        teacher.notes = notes.strip() or None
        db.commit()
        return RedirectResponse("/teachers", status_code=303)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Codice fiscale già presente nell'anagrafica docenti")
    finally:
        db.close()


# --- Impostazioni e backup database (v1.0.5) ---

def database_file_path():
    if engine.dialect.name != "sqlite":
        raise HTTPException(status_code=400, detail="Export e import sono attualmente disponibili per database SQLite.")
    db_path = engine.url.database
    if not db_path:
        raise HTTPException(status_code=500, detail="Percorso database non configurato.")
    return Path(db_path)


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    db = SessionLocal()
    try:
        user = current_user(request, db)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Accesso riservato all'amministratore")
        return templates.TemplateResponse("settings.html", {
            "request": request, "user": user, "csrf": csrf_token(request),
            "version": APP_VERSION, "app_name": APP_NAME
        })
    finally:
        db.close()


@app.get("/settings/database/export")
def export_database(request: Request):
    db = SessionLocal()
    try:
        require_admin(request, db)
        source_path = database_file_path()
        if not source_path.exists():
            raise HTTPException(status_code=404, detail="Database non trovato.")
        fd, export_path = tempfile.mkstemp(prefix="exemplalabedu-export-", suffix=".db", dir=str(DATA_DIR))
        os.close(fd)
        try:
            with sqlite3.connect(str(source_path)) as source, sqlite3.connect(export_path) as target:
                source.backup(target)
            filename = "exemplalabedu-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".db"
            return FileResponse(export_path, media_type="application/vnd.sqlite3", filename=filename,
                                background=BackgroundTask(lambda: os.path.exists(export_path) and os.unlink(export_path)))
        except Exception:
            if os.path.exists(export_path):
                os.unlink(export_path)
            raise
    finally:
        db.close()


@app.post("/settings/database/import")
async def import_database(request: Request, csrf: str = Form(...), backup_file: UploadFile = File(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    candidate_path = None
    try:
        require_admin(request, db)
        source_path = database_file_path()
        filename = (backup_file.filename or "").lower()
        if not filename.endswith((".db", ".sqlite", ".sqlite3")):
            raise HTTPException(status_code=400, detail="Seleziona un file .db, .sqlite o .sqlite3.")
        content = await backup_file.read(100 * 1024 * 1024 + 1)
        if len(content) > 100 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Il backup supera il limite di 100 MB.")
        if not content.startswith(b"SQLite format 3\x00"):
            raise HTTPException(status_code=400, detail="Il file selezionato non è un database SQLite valido.")
        fd, candidate_path = tempfile.mkstemp(prefix="exemplalabedu-import-", suffix=".db", dir=str(DATA_DIR))
        os.close(fd)
        with open(candidate_path, "wb") as target:
            target.write(content)
        check_db = sqlite3.connect(candidate_path)
        try:
            integrity = check_db.execute("PRAGMA integrity_check").fetchone()
            tables = {row[0] for row in check_db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"users", "courses", "course_editions", "students", "teachers", "enrollments", "lessons", "attendance"}
            if not integrity or integrity[0] != "ok" or not required.issubset(tables):
                raise HTTPException(status_code=400, detail="Backup non valido o non compatibile con ExemplaLabEdu.")
        finally:
            check_db.close()
        db.close()
        engine.dispose()
        source_path.parent.mkdir(parents=True, exist_ok=True)
        backup_dir = DATA_DIR / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        safety_path = backup_dir / ("prima-del-ripristino-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".db")
        if source_path.exists():
            with sqlite3.connect(str(source_path)) as current_db, sqlite3.connect(str(safety_path)) as safety_db:
                current_db.backup(safety_db)
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(source_path) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        os.replace(candidate_path, source_path)
        candidate_path = None
        return RedirectResponse("/settings?import=ok", status_code=303)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Importazione non riuscita: " + str(exc))
    finally:
        db.close()
        await backup_file.close()
        if candidate_path and os.path.exists(candidate_path):
            os.unlink(candidate_path)


# --- Logo aziendale personalizzabile (v1.0.6) ---

LOGO_FILES = {
    ".png": ("company-logo.png", "image/png", lambda b: b.startswith(bytes.fromhex("89504e470d0a1a0a"))),
    ".jpg": ("company-logo.jpg", "image/jpeg", lambda b: b.startswith(bytes.fromhex("ffd8ff"))),
    ".jpeg": ("company-logo.jpg", "image/jpeg", lambda b: b.startswith(bytes.fromhex("ffd8ff"))),
    ".webp": ("company-logo.webp", "image/webp", lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}


def current_logo():
    for ext in (".png", ".jpg", ".webp"):
        path = DATA_DIR / ("company-logo" + ext)
        if path.is_file():
            return path
    return None


@app.get("/branding/logo")
def company_logo():
    path = current_logo()
    if not path:
        raise HTTPException(status_code=404, detail="Logo aziendale non configurato.")
    media = "image/png" if path.suffix == ".png" else ("image/webp" if path.suffix == ".webp" else "image/jpeg")
    return FileResponse(path, media_type=media, headers={"Cache-Control": "no-store"})


@app.post("/settings/logo")
async def upload_company_logo(request: Request, csrf: str = Form(...), logo_file: UploadFile = File(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_admin(request, db)
        suffix = Path(logo_file.filename or "").suffix.lower()
        if suffix not in LOGO_FILES:
            raise HTTPException(status_code=400, detail="Formato non supportato. Usa PNG, JPG o WEBP.")
        content = await logo_file.read(3 * 1024 * 1024 + 1)
        if not content or len(content) > 3 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Il logo deve avere dimensione massima di 3 MB.")
        target_name, media_type, validator = LOGO_FILES[suffix]
        if not validator(content):
            raise HTTPException(status_code=400, detail="Il file non corrisponde a un'immagine valida nel formato selezionato.")
        temp_path = DATA_DIR / ("." + target_name + ".upload")
        final_path = DATA_DIR / target_name
        with open(temp_path, "wb") as stream:
            stream.write(content)
        os.replace(temp_path, final_path)
        for other in ("company-logo.png", "company-logo.jpg", "company-logo.webp"):
            other_path = DATA_DIR / other
            if other_path != final_path and other_path.exists():
                other_path.unlink()
        return RedirectResponse("/settings?logo=ok", status_code=303)
    finally:
        db.close()
        await logo_file.close()


@app.post("/settings/logo/delete")
def delete_company_logo(request: Request, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_admin(request, db)
        path = current_logo()
        if path and path.exists():
            path.unlink()
        return RedirectResponse("/settings?logo=deleted", status_code=303)
    finally:
        db.close()


# --- Calendario e gestione lezioni (v1.0.7) ---

def validate_lesson_times(start_time, end_time):
    from datetime import datetime as _datetime
    start_time = (start_time or "").strip()
    end_time = (end_time or "").strip()
    try:
        start = _datetime.strptime(start_time, "%H:%M")
        end = _datetime.strptime(end_time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Inserisci orari validi nel formato HH:MM.")
    if end <= start:
        raise HTTPException(status_code=400, detail="L'orario di fine deve essere successivo all'orario di inizio.")
    return start, end


def lesson_hours(start, end):
    return round((end - start).total_seconds() / 3600, 2)


@app.get("/lessons", response_class=HTMLResponse)
def lessons_page(request: Request, edition_id: int = 0):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Calendario e lezioni")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        editions = db.scalars(
            select(models.CourseEdition).order_by(models.CourseEdition.start_date, models.CourseEdition.code)
        ).all()
        teachers = db.scalars(
            select(models.Teacher).order_by(models.Teacher.last_name, models.Teacher.first_name)
        ).all()
        stmt = select(models.Lesson).order_by(models.Lesson.lesson_date, models.Lesson.start_time)
        if edition_id:
            stmt = stmt.where(models.Lesson.edition_id == edition_id)
        lessons = db.scalars(stmt).all()
        edition_map = {e.id: e for e in editions}
        course_map = {c.id: c for c in db.scalars(select(models.Course)).all()}
        teacher_map = {t.id: t for t in teachers}
        ctx.update({
            "editions": editions, "teachers": teachers, "lessons": lessons,
            "edition_map": edition_map, "course_map": course_map,
            "teacher_map": teacher_map, "selected_edition_id": edition_id
        })
        return templates.TemplateResponse("lessons.html", ctx)
    finally:
        db.close()


@app.post("/lessons")
def create_lesson(request: Request, edition_id: int = Form(...), lesson_date: str = Form(...),
                  start_time: str = Form(...), end_time: str = Form(...), subject: str = Form(""),
                  classroom: str = Form(""), teacher_id: str = Form(""),
                  planned_hours: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        if not db.get(models.CourseEdition, edition_id):
            raise HTTPException(status_code=404, detail="Edizione non trovata.")
        start, end = validate_lesson_times(start_time, end_time)
        parsed_date = parse_date(lesson_date)
        if not parsed_date:
            raise HTTPException(status_code=400, detail="La data della lezione è obbligatoria.")
        selected_teacher = int(teacher_id) if teacher_id.strip() else None
        if selected_teacher and not db.get(models.Teacher, selected_teacher):
            raise HTTPException(status_code=400, detail="Docente selezionato non valido.")
        try:
            hours = parse_finite_number(planned_hours, "Ore previste", minimum=0.01, maximum=24) if planned_hours.strip() else lesson_hours(start, end)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        db.add(models.Lesson(
            edition_id=edition_id, lesson_date=parsed_date, start_time=start_time.strip(),
            end_time=end_time.strip(), subject=subject.strip() or None,
            classroom=classroom.strip() or None, teacher_id=selected_teacher,
            planned_hours=hours, notes=notes.strip() or None
        ))
        db.commit()
        return RedirectResponse(f"/lessons?edition_id={edition_id}", status_code=303)
    finally:
        db.close()


@app.post("/lessons/{lesson_id}/edit")
def edit_lesson(request: Request, lesson_id: int, lesson_date: str = Form(...),
                start_time: str = Form(...), end_time: str = Form(...), subject: str = Form(""),
                classroom: str = Form(""), teacher_id: str = Form(""),
                planned_hours: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        lesson = db.get(models.Lesson, lesson_id)
        if not lesson:
            raise HTTPException(status_code=404)
        start, end = validate_lesson_times(start_time, end_time)
        parsed_date = parse_date(lesson_date)
        if not parsed_date:
            raise HTTPException(status_code=400, detail="La data della lezione è obbligatoria.")
        selected_teacher = int(teacher_id) if teacher_id.strip() else None
        if selected_teacher and not db.get(models.Teacher, selected_teacher):
            raise HTTPException(status_code=400, detail="Docente selezionato non valido.")
        try:
            hours = parse_finite_number(planned_hours, "Ore previste", minimum=0.01, maximum=24) if planned_hours.strip() else lesson_hours(start, end)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        edition_id = lesson.edition_id
        lesson.lesson_date = parsed_date
        lesson.start_time = start_time.strip()
        lesson.end_time = end_time.strip()
        lesson.subject = subject.strip() or None
        lesson.classroom = classroom.strip() or None
        lesson.teacher_id = selected_teacher
        lesson.planned_hours = hours
        lesson.notes = notes.strip() or None
        db.commit()
        return RedirectResponse(f"/lessons?edition_id={edition_id}", status_code=303)
    finally:
        db.close()


# --- Registro presenze per lezione (v1.0.8) ---

ATTENDANCE_STATUSES = {
    "presente": "Presente",
    "assente": "Assente",
    "ritardo": "In ritardo",
    "uscita_anticipata": "Uscita anticipata",
}


@app.get("/lessons/{lesson_id}/attendance", response_class=HTMLResponse)
def lesson_attendance_page(request: Request, lesson_id: int):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Registro presenze")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        lesson = db.get(models.Lesson, lesson_id)
        if not lesson:
            raise HTTPException(status_code=404, detail="Lezione non trovata.")
        edition = db.get(models.CourseEdition, lesson.edition_id)
        course = db.get(models.Course, edition.course_id) if edition else None
        enrollments = db.scalars(
            select(models.Enrollment)
            .where(models.Enrollment.edition_id == lesson.edition_id)
            .order_by(models.Enrollment.id)
        ).all()
        active_enrollments = [e for e in enrollments if e.status not in {"ritirato", "escluso"}]
        students = [e.student for e in active_enrollments if e.student]
        existing = db.scalars(
            select(models.Attendance).where(models.Attendance.lesson_id == lesson_id)
        ).all()
        attendance_map = {a.student_id: a for a in existing}
        ctx.update({
            "lesson": lesson, "edition": edition, "course": course,
            "teacher": db.get(models.Teacher, lesson.teacher_id) if lesson.teacher_id else None,
            "students": students, "attendance_map": attendance_map,
            "attendance_statuses": ATTENDANCE_STATUSES
        })
        return templates.TemplateResponse("attendance.html", ctx)
    finally:
        db.close()


@app.get("/lessons/{lesson_id}/attendance/print", response_class=HTMLResponse)
def print_lesson_attendance(request: Request, lesson_id: int):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Stampa registro presenze")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        lesson = db.get(models.Lesson, lesson_id)
        if not lesson:
            raise HTTPException(status_code=404, detail="Lezione non trovata.")
        edition = db.get(models.CourseEdition, lesson.edition_id)
        course = db.get(models.Course, edition.course_id) if edition else None
        enrollments = db.scalars(
            select(models.Enrollment)
            .where(models.Enrollment.edition_id == lesson.edition_id)
            .order_by(models.Enrollment.id)
        ).all()
        students = [e.student for e in enrollments
                    if e.status not in {"ritirato", "escluso"} and e.student]
        existing = db.scalars(
            select(models.Attendance).where(models.Attendance.lesson_id == lesson_id)
        ).all()
        attendance_map = {a.student_id: a for a in existing}
        ctx.update({
            "lesson": lesson, "edition": edition, "course": course,
            "teacher": db.get(models.Teacher, lesson.teacher_id) if lesson.teacher_id else None,
            "students": students, "attendance_map": attendance_map,
            "attendance_statuses": ATTENDANCE_STATUSES
        })
        return templates.TemplateResponse("attendance_print.html", ctx)
    finally:
        db.close()


@app.post("/lessons/{lesson_id}/attendance")
def save_lesson_attendance(request: Request, lesson_id: int,
                           student_ids: list[int] = Form([]),
                           statuses: list[str] = Form([]),
                           hours_attended: list[str] = Form([]),
                           attendance_notes: list[str] = Form([]),
                           csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        lesson = db.get(models.Lesson, lesson_id)
        if not lesson:
            raise HTTPException(status_code=404, detail="Lezione non trovata.")
        count = len(student_ids)
        if not (len(statuses) == len(hours_attended) == len(attendance_notes) == count):
            raise HTTPException(status_code=400, detail="Dati del registro incompleti. Ricarica la pagina e riprova.")
        if len(set(student_ids)) != count:
            raise HTTPException(status_code=400, detail="Sono presenti allievi duplicati nel registro.")
        enrollments = db.scalars(
            select(models.Enrollment).where(models.Enrollment.edition_id == lesson.edition_id)
        ).all()
        eligible_ids = {e.student_id for e in enrollments if e.status not in {"ritirato", "escluso"}}
        if set(student_ids) != eligible_ids:
            raise HTTPException(status_code=400, detail="L'elenco degli allievi iscritti è cambiato. Ricarica il registro.")
        existing = {
            a.student_id: a for a in db.scalars(
                select(models.Attendance).where(models.Attendance.lesson_id == lesson_id)
            ).all()
        }
        max_hours = float(lesson.planned_hours or 0)
        for index, student_id in enumerate(student_ids):
            status = statuses[index]
            if status not in ATTENDANCE_STATUSES:
                raise HTTPException(status_code=400, detail="Stato presenza non valido.")
            try:
                hours = parse_finite_number(hours_attended[index], "Ore di presenza", minimum=0, maximum=max_hours)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"{exc} (massimo {max_hours:g} ore).")
            if status == "assente":
                hours = 0
            elif status == "presente" and hours == 0:
                hours = max_hours
            record = existing.get(student_id)
            if record is None:
                record = models.Attendance(lesson_id=lesson_id, student_id=student_id)
                db.add(record)
            record.status = status
            record.hours_attended = hours
            record.notes = attendance_notes[index].strip() or None
        db.commit()
        return RedirectResponse(f"/lessons/{lesson_id}/attendance?saved=1", status_code=303)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# --- Archivio documentale (v1.0.9) ---

DOCUMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv"}
DOCUMENT_MAX_BYTES = 15 * 1024 * 1024


def validate_document_file(filename, content):
    suffix = Path(filename or "").suffix.lower()
    if suffix not in DOCUMENT_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Formato non supportato. Usa PDF, immagini, Office, TXT o CSV.")
    if not content or len(content) > DOCUMENT_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Il documento deve avere dimensione massima di 15 MB.")
    valid = True
    if suffix == ".pdf":
        valid = content.startswith(b"%PDF-")
    elif suffix == ".png":
        valid = content.startswith(bytes.fromhex("89504e470d0a1a0a"))
    elif suffix in {".jpg", ".jpeg"}:
        valid = content.startswith(bytes.fromhex("ffd8ff"))
    elif suffix == ".webp":
        valid = len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    elif suffix in {".doc", ".xls", ".ppt"}:
        valid = content.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
    elif suffix in {".docx", ".xlsx", ".pptx"}:
        valid = content.startswith(bytes.fromhex("504b0304"))
    elif suffix in {".txt", ".csv"}:
        valid = b"\x00" not in content[:4096]
    if not valid:
        raise HTTPException(status_code=400, detail="Il contenuto del file non corrisponde al formato dichiarato.")
    return suffix


def document_storage_path(stored_name):
    if not stored_name or Path(stored_name).name != stored_name:
        raise HTTPException(status_code=404, detail="File non trovato.")
    root = (DATA_DIR / "documents").resolve()
    target = (root / stored_name).resolve()
    if target.parent != root:
        raise HTTPException(status_code=404, detail="File non trovato.")
    return target


def document_related_options(db):
    return {
        "courses": db.scalars(select(models.Course).order_by(models.Course.title)).all(),
        "editions": db.scalars(select(models.CourseEdition).order_by(models.CourseEdition.code)).all(),
        "students": db.scalars(select(models.Student).order_by(models.Student.last_name, models.Student.first_name)).all(),
        "teachers": db.scalars(select(models.Teacher).order_by(models.Teacher.last_name, models.Teacher.first_name)).all(),
        "exams": db.scalars(select(models.ExamSession).order_by(models.ExamSession.exam_date.desc())).all(),
    }


@app.get("/documents", response_class=HTMLResponse)
def documents_page(request: Request, q: str = "", category: str = ""):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Documenti")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        stmt = select(models.Document).order_by(models.Document.id.desc())
        if q.strip():
            term = f"%{q.strip()}%"
            stmt = stmt.where(models.Document.title.ilike(term) | models.Document.notes.ilike(term))
        if category.strip():
            stmt = stmt.where(models.Document.category == category.strip())
        documents = db.scalars(stmt).all()
        categories = db.scalars(select(models.Document.category).where(models.Document.category.is_not(None)).distinct().order_by(models.Document.category)).all()
        ctx.update({
            "documents": documents, "categories": categories, "q": q, "selected_category": category,
            "related_options": document_related_options(db),
            "saved": request.query_params.get("saved") == "1"
        })
        return templates.TemplateResponse("documents.html", ctx)
    finally:
        db.close()


@app.post("/documents")
async def upload_document(request: Request, title: str = Form(...), category: str = Form(...),
                          related_type: str = Form(""), related_id: str = Form(""),
                          expiry_date: str = Form(""), notes: str = Form(""),
                          document_file: UploadFile = File(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        clean_title = title.strip()
        clean_category = category.strip()
        if not clean_title or not clean_category:
            raise HTTPException(status_code=400, detail="Titolo e categoria sono obbligatori.")
        allowed_relations = {
            "corso": models.Course, "edizione": models.CourseEdition,
            "allievo": models.Student, "docente": models.Teacher, "esame": models.ExamSession
        }
        relation_id = None
        if related_type:
            relation_model = allowed_relations.get(related_type)
            if not relation_model:
                raise HTTPException(status_code=400, detail="Collegamento non valido.")
            try:
                relation_id = int(related_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Seleziona un elemento valido da collegare.")
            if not db.get(relation_model, relation_id):
                raise HTTPException(status_code=400, detail="L'elemento selezionato non esiste.")
        elif related_id.strip():
            raise HTTPException(status_code=400, detail="Seleziona prima il tipo di collegamento.")
        expiry = parse_date(expiry_date)
        content = await document_file.read(DOCUMENT_MAX_BYTES + 1)
        suffix = validate_document_file(document_file.filename, content)
        folder = DATA_DIR / "documents"
        folder.mkdir(parents=True, exist_ok=True)
        stored_name = secrets.token_hex(24) + suffix
        target = document_storage_path(stored_name)
        with open(target, "xb") as stream:
            stream.write(content)
        db.add(models.Document(
            title=clean_title, category=clean_category, related_type=related_type or None,
            related_id=relation_id, file_path=stored_name, expiry_date=expiry,
            notes=notes.strip() or None
        ))
        db.commit()
        return RedirectResponse("/documents?saved=1", status_code=303)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
        await document_file.close()


@app.get("/documents/{document_id}/download")
def download_document(request: Request, document_id: int):
    db = SessionLocal()
    try:
        require_user(request, db)
        document = db.get(models.Document, document_id)
        if not document or not document.file_path:
            raise HTTPException(status_code=404, detail="Documento non trovato.")
        path = document_storage_path(document.file_path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="File non disponibile sul server.")
        suffix = path.suffix.lower()
        safe_title = "".join(ch for ch in document.title if ch.isalnum() or ch in " -_").strip() or "documento"
        return FileResponse(path, filename=safe_title[:100] + suffix, headers={"X-Content-Type-Options": "nosniff"})
    finally:
        db.close()


@app.post("/documents/{document_id}/delete")
def delete_document(request: Request, document_id: int, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        document = db.get(models.Document, document_id)
        if not document:
            raise HTTPException(status_code=404, detail="Documento non trovato.")
        stored_path = document_storage_path(document.file_path) if document.file_path else None
        db.delete(document)
        db.commit()
        if stored_path and stored_path.is_file():
            stored_path.unlink()
        return RedirectResponse("/documents", status_code=303)
    finally:
        db.close()


# --- Sessioni d'esame e candidati (v1.0.10) ---

EXAM_SESSION_STATUSES = {
    "programmato": "Programmato",
    "in_svolgimento": "In svolgimento",
    "concluso": "Concluso",
    "annullato": "Annullato",
}
EXAM_OUTCOMES = {
    "da_valutare": "Da valutare",
    "idoneo": "Idoneo",
    "non_idoneo": "Non idoneo",
    "assente": "Assente",
    "rinviato": "Rinviato",
}


@app.get("/exams", response_class=HTMLResponse)
def exams_page(request: Request, session_id: int = 0):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Esami")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        editions = db.scalars(
            select(models.CourseEdition).order_by(models.CourseEdition.start_date, models.CourseEdition.code)
        ).all()
        courses = {c.id: c for c in db.scalars(select(models.Course)).all()}
        sessions = db.scalars(
            select(models.ExamSession).order_by(models.ExamSession.exam_date.desc(), models.ExamSession.id.desc())
        ).all()
        session_map = {x.id: x for x in sessions}
        selected_session = session_map.get(session_id) if session_id else None
        candidates = []
        available_enrollments = []
        if selected_session:
            candidates = db.scalars(
                select(models.ExamCandidate)
                .where(models.ExamCandidate.exam_session_id == selected_session.id)
                .order_by(models.ExamCandidate.id)
            ).all()
            existing_student_ids = {c.student_id for c in candidates}
            enrollments = db.scalars(
                select(models.Enrollment)
                .where(models.Enrollment.edition_id == selected_session.edition_id)
                .order_by(models.Enrollment.id)
            ).all()
            available_enrollments = [
                e for e in enrollments
                if e.status not in {"ritirato", "escluso"} and e.student_id not in existing_student_ids
            ]
        ctx.update({
            "editions": editions, "courses": courses, "sessions": sessions,
            "selected_session": selected_session, "candidates": candidates,
            "available_enrollments": available_enrollments,
            "session_statuses": EXAM_SESSION_STATUSES, "outcomes": EXAM_OUTCOMES,
        })
        return templates.TemplateResponse("exams.html", ctx)
    finally:
        db.close()


@app.post("/exams")
def create_exam_session(request: Request, edition_id: int = Form(...), exam_date: str = Form(...),
                        exam_type: str = Form("Esame finale"), location: str = Form(""),
                        commission: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        if not db.get(models.CourseEdition, edition_id):
            raise HTTPException(status_code=404, detail="Edizione non trovata.")
        parsed_date = parse_date(exam_date)
        if not parsed_date:
            raise HTTPException(status_code=400, detail="La data dell'esame è obbligatoria.")
        clean_type = exam_type.strip() or "Esame finale"
        exam = models.ExamSession(
            edition_id=edition_id, exam_date=parsed_date, exam_type=clean_type[:120],
            location=location.strip() or None, commission=commission.strip() or None,
            notes=notes.strip() or None, status="programmato"
        )
        db.add(exam)
        db.commit()
        return RedirectResponse(f"/exams?session_id={exam.id}", status_code=303)
    finally:
        db.close()


@app.post("/exams/{session_id}/status")
def update_exam_session_status(request: Request, session_id: int, status: str = Form(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        exam = db.get(models.ExamSession, session_id)
        if not exam:
            raise HTTPException(status_code=404, detail="Sessione d'esame non trovata.")
        if status not in EXAM_SESSION_STATUSES:
            raise HTTPException(status_code=400, detail="Stato della sessione non valido.")
        exam.status = status
        db.commit()
        return RedirectResponse(f"/exams?session_id={session_id}", status_code=303)
    finally:
        db.close()


@app.post("/exams/{session_id}/candidates")
def add_exam_candidate(request: Request, session_id: int, enrollment_id: int = Form(...), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        exam = db.get(models.ExamSession, session_id)
        if not exam:
            raise HTTPException(status_code=404, detail="Sessione d'esame non trovata.")
        enrollment = db.get(models.Enrollment, enrollment_id)
        if not enrollment or enrollment.edition_id != exam.edition_id or enrollment.status in {"ritirato", "escluso"}:
            raise HTTPException(status_code=400, detail="L'allievo non risulta iscritto all'edizione selezionata.")
        existing = db.scalar(
            select(models.ExamCandidate).where(
                models.ExamCandidate.exam_session_id == session_id,
                models.ExamCandidate.student_id == enrollment.student_id
            )
        )
        if existing:
            raise HTTPException(status_code=400, detail="Allievo già presente tra i candidati.")
        db.add(models.ExamCandidate(exam_session_id=session_id, student_id=enrollment.student_id))
        db.commit()
        return RedirectResponse(f"/exams?session_id={session_id}", status_code=303)
    finally:
        db.close()


@app.post("/exam-candidates/{candidate_id}/edit")
def update_exam_candidate(request: Request, candidate_id: int, outcome: str = Form(...),
                          grade: str = Form(""), notes: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura":
            raise HTTPException(status_code=403, detail="Profilo in sola lettura")
        candidate = db.get(models.ExamCandidate, candidate_id)
        if not candidate:
            raise HTTPException(status_code=404, detail="Candidato non trovato.")
        if outcome not in EXAM_OUTCOMES:
            raise HTTPException(status_code=400, detail="Esito non valido.")
        candidate.outcome = outcome
        candidate.grade = grade.strip()[:40] or None
        candidate.notes = notes.strip() or None
        session_id = candidate.exam_session_id
        db.commit()
        return RedirectResponse(f"/exams?session_id={session_id}", status_code=303)
    finally:
        db.close()


# --- Amministrazione: registro costi per edizione (v1.0.11) ---

def require_accounting_user(request, db):
    user = require_user(request, db)
    if user.role not in {"admin", "amministrazione"}:
        raise HTTPException(status_code=403, detail="Funzione riservata ad amministrazione e amministratore.")
    return user


@app.get("/administration", response_class=HTMLResponse)
def administration_page(request: Request, q: str = "", edition_id: int = 0):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Amministrazione")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        editions = db.scalars(
            select(models.CourseEdition).order_by(models.CourseEdition.code)
        ).all()
        courses = {c.id: c for c in db.scalars(select(models.Course)).all()}
        stmt = select(models.Expense).order_by(
            models.Expense.expense_date.desc(), models.Expense.id.desc()
        )
        if edition_id:
            stmt = stmt.where(models.Expense.edition_id == edition_id)
        if q.strip():
            term = f"%{q.strip()}%"
            stmt = stmt.where(
                models.Expense.description.ilike(term)
                | models.Expense.supplier.ilike(term)
                | models.Expense.category.ilike(term)
            )
        expenses = db.scalars(stmt).all()
        total = sum((float(item.amount or 0) for item in expenses), 0.0)
        category_totals = {}
        for item in expenses:
            key = item.category or "Non categorizzata"
            category_totals[key] = category_totals.get(key, 0.0) + float(item.amount or 0)
        ctx.update({
            "editions": editions, "courses": courses, "expenses": expenses,
            "total": total, "category_totals": sorted(category_totals.items(), key=lambda x: x[0].lower()),
            "q": q, "selected_edition_id": edition_id,
            "can_manage": ctx["user"].role in {"admin", "amministrazione"},
        })
        return templates.TemplateResponse("administration.html", ctx)
    finally:
        db.close()


@app.post("/expenses")
def create_expense(request: Request, description: str = Form(...), category: str = Form(""),
                   amount: str = Form(...), expense_date: str = Form(""), supplier: str = Form(""),
                   edition_id: str = Form(""), notes: str = Form(""), is_annual: bool = Form(False), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_accounting_user(request, db)
        clean_description = description.strip()
        try:
            value = parse_finite_number(amount, "Importo", minimum=0.01, maximum=1000000000)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not clean_description:
            raise HTTPException(status_code=400, detail="Inserisci una descrizione valida.")
        parsed_date = parse_date(expense_date)
        selected_edition = int(edition_id) if edition_id.strip() else None
        if selected_edition and not db.get(models.CourseEdition, selected_edition):
            raise HTTPException(status_code=400, detail="Edizione selezionata non valida.")
        if is_annual and (not selected_edition or not parsed_date):
            raise HTTPException(status_code=400, detail="Annual cost requires a date and a course edition.")
        db.add(models.Expense(
            edition_id=selected_edition, description=clean_description[:250],
            category=category.strip()[:100] or None, amount=value, is_annual=is_annual, expense_date=parsed_date,
            supplier=supplier.strip()[:200] or None, notes=notes.strip() or None
        ))
        db.commit()
        return RedirectResponse("/administration", status_code=303)
    finally:
        db.close()


@app.post("/expenses/{expense_id}/edit")
def edit_expense(request: Request, expense_id: int, description: str = Form(...),
                 category: str = Form(""), amount: str = Form(...), expense_date: str = Form(""),
                 supplier: str = Form(""), edition_id: str = Form(""), notes: str = Form(""),
                 is_annual: bool = Form(False), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_accounting_user(request, db)
        expense = db.get(models.Expense, expense_id)
        if not expense:
            raise HTTPException(status_code=404, detail="Costo non trovato.")
        try:
            value = parse_finite_number(amount, "Importo", minimum=0.01, maximum=1000000000)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        clean_description = description.strip()
        if not clean_description:
            raise HTTPException(status_code=400, detail="Inserisci una descrizione valida.")
        selected_edition = int(edition_id) if edition_id.strip() else None
        if selected_edition and not db.get(models.CourseEdition, selected_edition):
            raise HTTPException(status_code=400, detail="Edizione selezionata non valida.")
        parsed_date = parse_date(expense_date)
        if is_annual and (not selected_edition or not parsed_date):
            raise HTTPException(status_code=400, detail="Annual cost requires a date and a course edition.")
        expense.is_annual = is_annual
        expense.edition_id = selected_edition
        expense.description = clean_description[:250]
        expense.category = category.strip()[:100] or None
        expense.amount = value
        expense.expense_date = parsed_date
        expense.supplier = supplier.strip()[:200] or None
        expense.notes = notes.strip() or None
        db.commit()
        return RedirectResponse("/administration", status_code=303)
    finally:
        db.close()


@app.post("/expenses/{expense_id}/delete")
def delete_expense(request: Request, expense_id: int, csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_accounting_user(request, db)
        expense = db.get(models.Expense, expense_id)
        if not expense:
            raise HTTPException(status_code=404, detail="Costo non trovato.")
        db.delete(expense)
        db.commit()
        return RedirectResponse("/administration", status_code=303)
    finally:
        db.close()


# --- Rendicontazione didattica e finanziaria (v1.0.12) ---

def build_reporting_data(db):
    editions = db.scalars(
        select(models.CourseEdition).order_by(models.CourseEdition.start_date, models.CourseEdition.code)
    ).all()
    courses = {item.id: item for item in db.scalars(select(models.Course)).all()}
    students = {item.id: item for item in db.scalars(select(models.Student)).all()}
    edition_rows = []
    all_expenses = db.scalars(select(models.Expense)).all()
    for edition in editions:
        lessons = db.scalars(
            select(models.Lesson).where(models.Lesson.edition_id == edition.id)
        ).all()
        enrollments = db.scalars(
            select(models.Enrollment).where(models.Enrollment.edition_id == edition.id)
        ).all()
        active_enrollments = [e for e in enrollments if e.status not in {"ritirato", "escluso"}]
        lesson_ids = [lesson.id for lesson in lessons]
        attendance = db.scalars(
            select(models.Attendance).where(models.Attendance.lesson_id.in_(lesson_ids))
        ).all() if lesson_ids else []
        exam_sessions = db.scalars(
            select(models.ExamSession).where(models.ExamSession.edition_id == edition.id)
        ).all()
        session_ids = [session.id for session in exam_sessions]
        candidates = db.scalars(
            select(models.ExamCandidate).where(models.ExamCandidate.exam_session_id.in_(session_ids))
        ).all() if session_ids else []
        expense_total = 0.0
        for expense in all_expenses:
            if not expense.is_annual:
                if expense.edition_id == edition.id:
                    expense_total += float(expense.amount or 0)
                continue
            anchor = db.get(models.CourseEdition, expense.edition_id) if expense.edition_id else None
            if not anchor or anchor.course_id != edition.course_id or not expense.expense_date:
                continue
            purchase_date = expense.expense_date
            try:
                annual_end = purchase_date.replace(year=purchase_date.year + 1)
            except ValueError:
                annual_end = purchase_date.replace(year=purchase_date.year + 1, day=28)
            if edition.start_date and edition.start_date <= annual_end and (edition.end_date is None or edition.end_date >= purchase_date):
                peers = [candidate for candidate in editions if candidate.course_id == anchor.course_id
                    and candidate.start_date and candidate.start_date <= annual_end
                    and (candidate.end_date is None or candidate.end_date >= purchase_date)]
                if peers:
                    amount_cents = int(round(float(expense.amount or 0) * 100))
                    base_cents, extra_cents = divmod(amount_cents, len(peers))
                    share_cents = base_cents + (1 if peers.index(edition) < extra_cents else 0)
                    expense_total += share_cents / 100
        teacher_hours = {}
        for lesson in lessons:
            if lesson.teacher_id:
                teacher_hours[lesson.teacher_id] = teacher_hours.get(lesson.teacher_id, 0.0) + float(lesson.planned_hours or 0)
        teacher_costs = db.scalars(select(models.EditionTeacherCost).where(
            models.EditionTeacherCost.edition_id == edition.id
        )).all()
        teacher_rates = {item.teacher_id: float(item.hourly_gross_cost or 0) for item in teacher_costs}
        teacher_cost_total = sum(hours * teacher_rates.get(teacher_id, 0.0) for teacher_id, hours in teacher_hours.items())
        admin_staff = db.scalars(select(models.EditionAdministrativeStaff).where(
            models.EditionAdministrativeStaff.edition_id == edition.id
        )).all()
        admin_cost_total = sum(float(item.hours_committed or 0) * float(item.hourly_gross_cost or 0) for item in admin_staff)
        planned_hours_total = sum(float(item.planned_hours or 0) for item in lessons)
        facility_cost_total = planned_hours_total * (
            float(edition.classroom_hourly_cost or 0) + float(edition.laboratory_hourly_cost or 0)
        )
        actual_cost_total = expense_total + teacher_cost_total + admin_cost_total + facility_cost_total
        edition_rows.append({
            "edition": edition,
            "course": courses.get(edition.course_id),
            "active_students": len(active_enrollments),
            "lessons_count": len(lessons),
            "planned_hours": sum(float(x.planned_hours or 0) for x in lessons),
            "attended_hours": sum(float(x.hours_attended or 0) for x in attendance),
            "expenses_total": expense_total,
            "teacher_cost_total": teacher_cost_total,
            "admin_cost_total": admin_cost_total,
            "facility_cost_total": facility_cost_total,
            "actual_cost_total": actual_cost_total,
            "budget": float(edition.budget or 0),
            "exam_sessions": len(exam_sessions),
            "candidates": len(candidates),
            "eligible": sum(1 for x in candidates if x.outcome == "idoneo"),
            "not_eligible": sum(1 for x in candidates if x.outcome == "non_idoneo"),
            "absent_candidates": sum(1 for x in candidates if x.outcome == "assente"),
            "pending_candidates": sum(1 for x in candidates if x.outcome in {"da_valutare", "rinviato"}),
        })
    return editions, courses, students, edition_rows


@app.get("/reporting", response_class=HTMLResponse)
def reporting_page(request: Request, edition_id: int = 0):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Rendicontazione")
        if ctx is None:
            return RedirectResponse("/login", status_code=303)
        editions, courses, students, rows = build_reporting_data(db)
        selected = next((x for x in editions if x.id == edition_id), None) if edition_id else None
        detail = None
        student_rows = []
        if selected:
            lessons = db.scalars(
                select(models.Lesson).where(models.Lesson.edition_id == selected.id)
                .order_by(models.Lesson.lesson_date, models.Lesson.start_time)
            ).all()
            lesson_ids = [x.id for x in lessons]
            attendance = db.scalars(
                select(models.Attendance).where(models.Attendance.lesson_id.in_(lesson_ids))
            ).all() if lesson_ids else []
            attendance_by_student = {}
            for item in attendance:
                info = attendance_by_student.setdefault(item.student_id, {"hours": 0.0, "present": 0, "absent": 0, "late": 0})
                info["hours"] += float(item.hours_attended or 0)
                if item.status == "assente":
                    info["absent"] += 1
                elif item.status == "ritardo" or item.status == "uscita_anticipata":
                    info["late"] += 1
                else:
                    info["present"] += 1
            enrollments = db.scalars(
                select(models.Enrollment).where(models.Enrollment.edition_id == selected.id)
                .order_by(models.Enrollment.id)
            ).all()
            for enrollment in enrollments:
                if enrollment.status in {"ritirato", "escluso"}:
                    continue
                student = students.get(enrollment.student_id)
                if student:
                    metrics = attendance_by_student.get(student.id, {})
                    student_rows.append({
                        "student": student,
                        "hours": metrics.get("hours", 0.0),
                        "present": metrics.get("present", 0),
                        "absent": metrics.get("absent", 0),
                        "late": metrics.get("late", 0),
                    })
            detail = next((x for x in rows if x["edition"].id == selected.id), None)
            teacher_hours = {}
            for lesson in lessons:
                if lesson.teacher_id:
                    teacher_hours[lesson.teacher_id] = teacher_hours.get(lesson.teacher_id, 0.0) + float(lesson.planned_hours or 0)
            course_modules = db.scalars(
                select(models.CourseModule).where(models.CourseModule.course_id == selected.course_id)
            ).all()
            module_teacher_ids = {
                teacher.id
                for module in course_modules
                for teacher in module.teachers
            }
            teacher_ids = sorted(
                set(teacher_hours)
                | {teacher.id for teacher in selected.teachers}
                | module_teacher_ids
            )
            teachers = db.scalars(
                select(models.Teacher)
                .where(models.Teacher.id.in_(teacher_ids))
                .order_by(models.Teacher.last_name, models.Teacher.first_name)
            ).all() if teacher_ids else []
            teacher_costs = {item.teacher_id: item for item in db.scalars(select(models.EditionTeacherCost).where(models.EditionTeacherCost.edition_id == selected.id)).all()}
            teacher_cost_rows = []
            for teacher in teachers:
                saved = teacher_costs.get(teacher.id)
                hours = teacher_hours.get(teacher.id, 0.0)
                rate = float(saved.hourly_gross_cost or 0) if saved else 0.0
                teacher_cost_rows.append({"teacher": teacher, "hours": hours, "rate": rate, "total": hours * rate})
            admin_staff = db.scalars(select(models.EditionAdministrativeStaff).where(models.EditionAdministrativeStaff.edition_id == selected.id).order_by(models.EditionAdministrativeStaff.id)).all()
            staff_members = db.scalars(select(models.StaffMember).order_by(models.StaffMember.last_name, models.StaffMember.first_name)).all()
            staff_by_name = {(f"{person.first_name} {person.last_name}").strip().casefold(): person.id for person in staff_members}
            for admin_item in admin_staff:
                if not admin_item.staff_member_id:
                    admin_item.staff_member_id = staff_by_name.get((admin_item.full_name or "").strip().casefold())
            planned_hours = float(detail["planned_hours"] or 0) if detail else 0.0
            classroom_hourly_cost = float(selected.classroom_hourly_cost or 0)
            laboratory_hourly_cost = float(selected.laboratory_hourly_cost or 0)
            classroom_cost_total = planned_hours * classroom_hourly_cost
            laboratory_cost_total = planned_hours * laboratory_hourly_cost
            public_price = float(selected.public_price or 0)
            funding_type = (selected.course.funding_type or "").strip().lower() if selected.course else ""
            is_self_funded = funding_type == "autofinanziato"
            is_funded = funding_type == "finanziato"
            reporting_method = (selected.reporting_method or "costi_reali").strip().lower()
            ucs_unit_label = selected.ucs_unit_label or "unità"
            ucs_unit_cost = float(selected.ucs_unit_cost or 0)
            ucs_quantity = float(selected.ucs_quantity or 0)
            ucs_total = round(ucs_unit_cost * ucs_quantity, 2)
            flat_rate_percent = float(selected.flat_rate_percent or 0)
            flat_rate_base = float(selected.flat_rate_base or 0)
            flat_rate_total = round(flat_rate_base * flat_rate_percent / 100, 2)
            revenue_total = public_price * (detail["active_students"] if detail else 0) if is_self_funded else 0.0
            teacher_cost_total = sum(item["total"] for item in teacher_cost_rows)
            admin_cost_total = sum(float(item.hours_committed or 0) * float(item.hourly_gross_cost or 0) for item in admin_staff)
            real_cost_total = (float(detail["expenses_total"] or 0) + teacher_cost_total + admin_cost_total + classroom_cost_total + laboratory_cost_total) if detail else 0.0
            funded_report_total = ucs_total if reporting_method == "ucs" else (flat_rate_base + flat_rate_total if reporting_method == "tassi_forfettari" else real_cost_total)
        totals = {
            "students": sum(x["active_students"] for x in rows),
            "lessons": sum(x["lessons_count"] for x in rows),
            "planned_hours": sum(x["planned_hours"] for x in rows),
            "attended_hours": sum(x["attended_hours"] for x in rows),
            "expenses": sum(x["expenses_total"] for x in rows),
            "budget": sum(x["budget"] for x in rows),
            "costs_total": sum(x["actual_cost_total"] for x in rows),
            "budget_remaining": sum(x["budget"] for x in rows) - sum(x["actual_cost_total"] for x in rows),
            "exams": sum(x["exam_sessions"] for x in rows),
        }
        ctx.update({
            "editions": editions, "rows": rows, "totals": totals,
            "selected_edition": selected, "detail": detail, "student_rows": student_rows,
            "teacher_cost_rows": teacher_cost_rows if selected else [], "admin_staff": admin_staff if selected else [], "staff_members": staff_members if selected else [],
            "teacher_cost_total": teacher_cost_total if selected else 0, "admin_cost_total": admin_cost_total if selected else 0,
            "personnel_cost_total": (teacher_cost_total + admin_cost_total) if selected else 0,
            "is_self_funded": is_self_funded if selected else False,
            "is_funded": is_funded if selected else False,
            "reporting_method": reporting_method if selected else "costi_reali",
            "ucs_unit_label": ucs_unit_label if selected else "unità",
            "ucs_unit_cost": ucs_unit_cost if selected else 0,
            "ucs_quantity": ucs_quantity if selected else 0,
            "ucs_total": ucs_total if selected else 0,
            "flat_rate_percent": flat_rate_percent if selected else 0,
            "flat_rate_base": flat_rate_base if selected else 0,
            "flat_rate_total": flat_rate_total if selected else 0,
            "real_cost_total": real_cost_total if selected else 0,
            "funded_report_total": funded_report_total if selected else 0,
            "public_price": public_price if selected else 0,
            "planned_hours_for_facilities": planned_hours if selected else 0,
            "classroom_hourly_cost": classroom_hourly_cost if selected else 0,
            "laboratory_hourly_cost": laboratory_hourly_cost if selected else 0,
            "classroom_cost_total": classroom_cost_total if selected else 0,
            "laboratory_cost_total": laboratory_cost_total if selected else 0,
            "facility_cost_total": (classroom_cost_total + laboratory_cost_total) if selected else 0,
            "revenue_total": revenue_total if selected else 0,
            "financial_cost_total": (float(detail["expenses_total"] or 0) + teacher_cost_total + admin_cost_total + classroom_cost_total + laboratory_cost_total) if selected and detail else 0,
            "financial_balance": (revenue_total - (float(detail["expenses_total"] or 0) + teacher_cost_total + admin_cost_total + classroom_cost_total + laboratory_cost_total)) if selected and detail and is_self_funded else 0,
        })
        return templates.TemplateResponse("reporting.html", ctx)
    finally:
        db.close()


@app.post("/reporting/{edition_id}/personnel-costs")
def save_reporting_personnel_costs(request: Request, edition_id: int,
        teacher_ids: list[int] = Form([]), teacher_rates: list[str] = Form([]),
        admin_staff_ids: list[str] = Form([]), admin_hours: list[str] = Form([]),
        admin_rates: list[str] = Form([]), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_user(request, db)
        if not db.get(models.CourseEdition, edition_id):
            raise HTTPException(status_code=404, detail="Edizione non trovata.")
        lessons = db.scalars(select(models.Lesson).where(models.Lesson.edition_id == edition_id)).all()
        edition = db.get(models.CourseEdition, edition_id)
        course_modules = db.scalars(
            select(models.CourseModule).where(models.CourseModule.course_id == edition.course_id)
        ).all()
        module_teacher_ids = {
            teacher.id
            for module in course_modules
            for teacher in module.teachers
        }
        allowed_teacher_ids = (
            {item.teacher_id for item in lessons if item.teacher_id}
            | {teacher.id for teacher in edition.teachers}
            | module_teacher_ids
        )
        if len(teacher_ids) != len(teacher_rates) or any(tid not in allowed_teacher_ids for tid in teacher_ids):
            raise HTTPException(status_code=400, detail="Elenco docenti non valido. Ricarica la pagina.")
        def parse_nonnegative(value, label):
            try:
                return parse_finite_number(value, label, minimum=0, maximum=1000000000)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        teacher_values = [(tid, parse_nonnegative(rate, "Costo orario docente")) for tid, rate in zip(teacher_ids, teacher_rates)]
        if not (len(admin_staff_ids) == len(admin_hours) == len(admin_rates)):
            raise HTTPException(status_code=400, detail="Dati del personale amministrativo incompleti.")
        staff_values = []
        selected_staff_ids = set()
        for staff_value, hours, rate in zip(admin_staff_ids, admin_hours, admin_rates):
            value = (staff_value or "").strip()
            if not value:
                continue
            if value.startswith("legacy:"):
                full_name = value[len("legacy:"):].strip()[:160]
                if not full_name:
                    continue
                staff_values.append((None, full_name, parse_nonnegative(hours, "Ore impegnate"), parse_nonnegative(rate, "Costo orario amministrativo")))
                continue
            try:
                staff_id = int(value)
            except ValueError:
                raise HTTPException(status_code=400, detail="Selezione del personale amministrativo non valida.")
            person = db.get(models.StaffMember, staff_id)
            if not person:
                raise HTTPException(status_code=400, detail="Una persona selezionata non esiste più nella Gestione del personale.")
            if staff_id in selected_staff_ids:
                raise HTTPException(status_code=400, detail="La stessa persona non può essere inserita più volte nella stessa edizione.")
            selected_staff_ids.add(staff_id)
            full_name = f"{person.first_name} {person.last_name}".strip()
            staff_values.append((staff_id, full_name, parse_nonnegative(hours, "Ore impegnate"), parse_nonnegative(rate, "Costo orario amministrativo")))
        db.query(models.EditionTeacherCost).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        db.query(models.EditionAdministrativeStaff).filter_by(edition_id=edition_id).delete(synchronize_session=False)
        for teacher_id, rate in teacher_values:
            db.add(models.EditionTeacherCost(edition_id=edition_id, teacher_id=teacher_id, hourly_gross_cost=rate))
        for staff_id, name, hours, rate in staff_values:
            db.add(models.EditionAdministrativeStaff(edition_id=edition_id, staff_member_id=staff_id, full_name=name, hours_committed=hours, hourly_gross_cost=rate))
        db.commit()
        return RedirectResponse(f"/reporting?edition_id={edition_id}#personale", status_code=303)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.post("/reporting/{edition_id}/economic-data")
def save_reporting_economic_data(request: Request, edition_id: int,
        budget: str = Form("0"), public_price: str = Form("0"), classroom_hourly_cost: str = Form("0"),
        laboratory_hourly_cost: str = Form("0"), reporting_method: str = Form("costi_reali"),
        ucs_unit_label: str = Form(""), ucs_unit_cost: str = Form("0"), ucs_quantity: str = Form("0"),
        flat_rate_percent: str = Form("0"), flat_rate_base: str = Form("0"), csrf: str = Form(...)):
    check_csrf(request, csrf)
    db = SessionLocal()
    try:
        require_user(request, db)
        edition = db.get(models.CourseEdition, edition_id)
        if not edition:
            raise HTTPException(status_code=404, detail="Edizione non trovata.")
        def parse_amount(value, label):
            try:
                return parse_finite_number(value, label, minimum=0, maximum=1000000000)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        course = db.get(models.Course, edition.course_id)
        edition.budget = parse_amount(budget, "Budget")
        if course and (course.funding_type or "").strip().lower() == "autofinanziato":
            edition.public_price = parse_amount(public_price, "Prezzo al pubblico")
        else:
            edition.public_price = 0
        edition.classroom_hourly_cost = parse_amount(classroom_hourly_cost, "Costo orario aula")
        edition.laboratory_hourly_cost = parse_amount(laboratory_hourly_cost, "Costo orario laboratorio")
        course_is_funded = bool(course and (course.funding_type or "").strip().lower() == "finanziato")
        if course_is_funded:
            if reporting_method not in {"costi_reali", "ucs", "tassi_forfettari"}:
                raise HTTPException(status_code=400, detail="Modalità di rendicontazione non valida.")
            edition.reporting_method = reporting_method
            edition.ucs_unit_label = (ucs_unit_label or "").strip()[:120] or "unità"
            edition.ucs_unit_cost = parse_amount(ucs_unit_cost, "Costo unitario UCS")
            edition.ucs_quantity = parse_amount(ucs_quantity, "Quantità UCS")
            edition.flat_rate_percent = parse_amount(flat_rate_percent, "Percentuale forfettaria")
            if edition.flat_rate_percent > 100:
                raise HTTPException(status_code=400, detail="La percentuale forfettaria non può superare il 100%.")
            edition.flat_rate_base = parse_amount(flat_rate_base, "Base di calcolo forfettaria")
        else:
            edition.reporting_method = "costi_reali"
        db.commit()
        return RedirectResponse(f"/reporting?edition_id={edition_id}#quadro-economico", status_code=303)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.get("/reporting/export.csv")
def export_reporting_csv(request: Request):
    db = SessionLocal()
    try:
        require_user(request, db)
        editions, courses, students, rows = build_reporting_data(db)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")
        writer.writerow([
            "Codice edizione", "Corso", "Stato", "Allievi attivi", "Lezioni",
            "Ore pianificate", "Ore frequentate", "Costi euro", "Sessioni esame",
            "Candidati", "Idonei", "Non idonei", "Assenti", "Da valutare o rinviati"
        ])
        for item in rows:
            writer.writerow([
                item["edition"].code,
                item["course"].title if item["course"] else "",
                item["edition"].status or "",
                item["active_students"], item["lessons_count"],
                f'{item["planned_hours"]:.2f}'.replace(".", ","),
                f'{item["attended_hours"]:.2f}'.replace(".", ","),
                f'{item["expenses_total"]:.2f}'.replace(".", ","),
                item["exam_sessions"], item["candidates"], item["eligible"],
                item["not_eligible"], item["absent_candidates"], item["pending_candidates"]
            ])
        content = "\ufeff" + output.getvalue()
        filename = "exemplalabedu-rendicontazione-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".csv"
        return Response(
            content=content, media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'}
        )
    finally:
        db.close()
