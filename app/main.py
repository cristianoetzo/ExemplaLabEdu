import os
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func
from .database import Base, engine, SessionLocal
from . import models

APP_NAME = os.getenv("APP_NAME", "ExemplaLabEdu")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
Path("/app/data").mkdir(parents=True, exist_ok=True)
Base.metadata.create_all(bind=engine)

app = FastAPI(title=APP_NAME, version=APP_VERSION)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

@app.get("/health")
def health():
    return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    db = SessionLocal()
    try:
        stats = {
            "courses": db.scalar(select(func.count()).select_from(models.Course)) or 0,
            "students": db.scalar(select(func.count()).select_from(models.Student)) or 0,
            "teachers": db.scalar(select(func.count()).select_from(models.Teacher)) or 0,
            "editions": db.scalar(select(func.count()).select_from(models.CourseEdition)) or 0,
        }
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "app_name": APP_NAME, "version": APP_VERSION, "stats": stats
        })
    finally:
        db.close()
