

# --- Moduli operativi: corsi, edizioni, allievi e iscrizioni (v1.0.2) ---
from datetime import date


def module_context(request, db, title, **extra):
    user = current_user(request, db)
    if not user:
        return None
    if user.role == "lettura" and request.method == "POST":
        raise HTTPException(status_code=403, detail="Profilo in sola lettura")
    return {"request": request, "user": user, "csrf": csrf_token(request),
            "app_name": APP_NAME, "version": APP_VERSION, "page_title": title, **extra}


def parse_date(value):
    value = (value or "").strip()
    return date.fromisoformat(value) if value else None


@app.get("/courses", response_class=HTMLResponse)
def courses_page(request: Request, q: str = ""):
    db = SessionLocal()
    try:
        ctx = module_context(request, db, "Corsi ed edizioni")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        stmt = select(models.Course).order_by(models.Course.title)
        if q.strip(): stmt = stmt.where(models.Course.title.ilike(f"%{q.strip()}%") | models.Course.code.ilike(f"%{q.strip()}%"))
        courses = db.scalars(stmt).all()
        editions = {c.id: db.scalars(select(models.CourseEdition).where(models.CourseEdition.course_id == c.id).order_by(models.CourseEdition.start_date.desc())).all() for c in courses}
        ctx.update({"courses": courses, "editions": editions, "q": q})
        return templates.TemplateResponse("courses.html", ctx)
    finally: db.close()


@app.post("/courses")
def create_course(request: Request, code: str = Form(...), title: str = Form(...), category: str = Form(""),
                  funding_type: str = Form(""), total_hours: str = Form("0"), status: str = Form("bozza"),
                  description: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(status_code=403)
        if status not in {"bozza", "attivo", "concluso", "sospeso"}: raise HTTPException(400, "Stato corso non valido")
        db.add(models.Course(code=code.strip().upper(), title=title.strip(), category=category.strip() or None,
            funding_type=funding_type.strip() or None, total_hours=float(total_hours or 0), status=status, description=description.strip() or None))
        db.commit()
        return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice corso già utilizzato")
    finally: db.close()


@app.post("/courses/{course_id}/edit")
def edit_course(request: Request, course_id: int, code: str = Form(...), title: str = Form(...), category: str = Form(""),
                funding_type: str = Form(""), total_hours: str = Form("0"), status: str = Form("bozza"),
                description: str = Form(""), csrf: str = Form(...)):
    check_csrf(request, csrf); db = SessionLocal()
    try:
        user = require_user(request, db)
        if user.role == "lettura": raise HTTPException(status_code=403)
        obj = db.get(models.Course, course_id)
        if not obj: raise HTTPException(404)
        if status not in {"bozza", "attivo", "concluso", "sospeso"}: raise HTTPException(400)
        obj.code=code.strip().upper(); obj.title=title.strip(); obj.category=category.strip() or None
        obj.funding_type=funding_type.strip() or None; obj.total_hours=float(total_hours or 0); obj.status=status; obj.description=description.strip() or None
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice corso già utilizzato")
    finally: db.close()


@app.post("/courses/{course_id}/editions")
def create_edition(request: Request, course_id: int, code: str = Form(...), name: str = Form(""),
                    start_date: str = Form(""), end_date: str = Form(""), location: str = Form(""),
                    planned_hours: str = Form("0"), status: str = Form("programmata"), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        course=db.get(models.Course, course_id)
        if not course: raise HTTPException(404)
        start=parse_date(start_date); end=parse_date(end_date)
        if start and end and end < start: raise HTTPException(400, "La data di fine precede quella di inizio")
        if status not in {"programmata", "attiva", "conclusa", "sospesa"}: raise HTTPException(400)
        db.add(models.CourseEdition(course_id=course_id, code=code.strip().upper(), name=name.strip() or None,
            start_date=start, end_date=end, location=location.strip() or None, planned_hours=float(planned_hours or 0), status=status))
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice edizione già utilizzato")
    finally: db.close()


@app.post("/editions/{edition_id}/edit")
def edit_edition(request: Request, edition_id: int, code: str = Form(...), name: str = Form(""),
                 start_date: str = Form(""), end_date: str = Form(""), location: str = Form(""),
                 planned_hours: str = Form("0"), status: str = Form("programmata"), csrf: str = Form(...)):
    check_csrf(request, csrf); db=SessionLocal()
    try:
        user=require_user(request, db)
        if user.role == "lettura": raise HTTPException(403)
        obj=db.get(models.CourseEdition, edition_id)
        if not obj: raise HTTPException(404)
        start=parse_date(start_date); end=parse_date(end_date)
        if start and end and end < start: raise HTTPException(400, "La data di fine precede quella di inizio")
        if status not in {"programmata", "attiva", "conclusa", "sospesa"}: raise HTTPException(400)
        obj.code=code.strip().upper(); obj.name=name.strip() or None; obj.start_date=start; obj.end_date=end
        obj.location=location.strip() or None; obj.planned_hours=float(planned_hours or 0); obj.status=status
        db.commit(); return RedirectResponse("/courses", status_code=303)
    except IntegrityError:
        db.rollback(); raise HTTPException(400, "Codice edizione già utilizzato")
    finally: db.close()


@app.get("/students", response_class=HTMLResponse)
def students_page(request: Request, q: str = ""):
    db=SessionLocal()
    try:
        ctx=module_context(request, db, "Allievi")
        if ctx is None: return RedirectResponse("/login", status_code=303)
        stmt=select(models.Student).order_by(models.Student.last_name, models.Student.first_name)
        if q.strip():
            term=f"%{q.strip()}%"
            stmt=stmt.where(models.Student.first_name.ilike(term) | models.Student.last_name.ilike(term) | models.Student.tax_code.ilike(term))
        students=db.scalars(stmt).all()
        ctx.update({"students":students,"q":q})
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
def enrollments_page(request: Request, edition_id: int):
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
        ctx.update({"edition":edition,"course":course,"enrollments":enrollments,"students":[s for s in students if s.id not in enrolled_ids]})
        return templates.TemplateResponse("enrollments.html", ctx)
    finally: db.close()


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
        db.add(models.Enrollment(edition_id=edition_id, student_id=student_id, enrollment_date=parse_date(enrollment_date), status=status))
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
