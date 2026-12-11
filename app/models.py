from sqlalchemy import Column, Integer, String, Date, DateTime, ForeignKey, Text, Numeric, Boolean, UniqueConstraint, Table
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from .database import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    full_name = Column(String(160), nullable=False)
    email = Column(String(200), unique=True, index=True)
    password_hash = Column(String(300), nullable=False)
    role = Column(String(30), nullable=False, default="segreteria")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class StaffMember(Base):
    __tablename__ = "staff_members"
    id = Column(Integer, primary_key=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False, index=True)
    tax_code = Column(String(16), unique=True, index=True)
    email = Column(String(200))
    phone = Column(String(40))
    role_primary = Column(String(100), nullable=False)
    role_secondary = Column(String(100))


class Course(Base):
    __tablename__ = "courses"
    id = Column(Integer, primary_key=True)
    code = Column(String(40), unique=True, nullable=False, index=True)
    title = Column(String(200), nullable=False, index=True)
    category = Column(String(120))
    funding_type = Column(String(120))
    cup = Column(String(15))
    local_code = Column(String(80))
    total_hours = Column(Numeric(8, 2), default=0)
    status = Column(String(30), default="bozza", nullable=False)
    description = Column(Text)
    regional_profile_id = Column(Integer, ForeignKey("regional_profiles.id"))
    tutor_staff_id = Column(Integer, ForeignKey("staff_members.id"))
    regional_profile = relationship("RegionalProfile")
    tutor = relationship("StaffMember", foreign_keys=[tutor_staff_id])
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    editions = relationship("CourseEdition", back_populates="course", cascade="all, delete-orphan")
    modules = relationship("CourseModule", back_populates="course", cascade="all, delete-orphan", order_by="CourseModule.position, CourseModule.id")

edition_teachers = Table(
    "edition_teachers", Base.metadata,
    Column("edition_id", Integer, ForeignKey("course_editions.id", ondelete="CASCADE"), primary_key=True),
    Column("teacher_id", Integer, ForeignKey("teachers.id", ondelete="CASCADE"), primary_key=True),
)

class CourseEdition(Base):
    __tablename__ = "course_editions"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=False)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(200))
    start_date = Column(Date)
    end_date = Column(Date)
    location = Column(String(200))
    planned_hours = Column(Numeric(8, 2), default=0)
    budget = Column(Numeric(12, 2), nullable=False, default=0)
    public_price = Column(Numeric(10, 2), nullable=False, default=0)
    classroom_hourly_cost = Column(Numeric(10, 2), nullable=False, default=0)
    laboratory_hourly_cost = Column(Numeric(10, 2), nullable=False, default=0)
    reporting_method = Column(String(30), nullable=False, default="costi_reali")
    ucs_unit_label = Column(String(120))
    ucs_unit_cost = Column(Numeric(12, 2), nullable=False, default=0)
    ucs_quantity = Column(Numeric(12, 2), nullable=False, default=0)
    flat_rate_percent = Column(Numeric(6, 2), nullable=False, default=0)
    flat_rate_base = Column(Numeric(12, 2), nullable=False, default=0)
    status = Column(String(30), default="programmata")
    course = relationship("Course", back_populates="editions")
    lessons = relationship("Lesson", back_populates="edition", cascade="all, delete-orphan")
    teachers = relationship("Teacher", secondary=edition_teachers, order_by="Teacher.last_name, Teacher.first_name")

class Student(Base):
    __tablename__ = "students"
    id = Column(Integer, primary_key=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False, index=True)
    tax_code = Column(String(16), unique=True, index=True)
    email = Column(String(200))
    phone = Column(String(40))
    birth_date = Column(Date)
    notes = Column(Text)

class Teacher(Base):
    __tablename__ = "teachers"
    id = Column(Integer, primary_key=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False, index=True)
    tax_code = Column(String(16), unique=True, index=True)
    email = Column(String(200))
    phone = Column(String(40))
    qualifications = Column(Text)
    notes = Column(Text)


class Lesson(Base):
    __tablename__ = "lessons"
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id"), nullable=False)
    lesson_date = Column(Date, nullable=False, index=True)
    start_time = Column(String(5))
    end_time = Column(String(5))
    subject = Column(String(250))
    classroom = Column(String(150))
    teacher_id = Column(Integer, ForeignKey("teachers.id"))
    planned_hours = Column(Numeric(6, 2), default=0)
    notes = Column(Text)
    edition = relationship("CourseEdition", back_populates="lessons")

class Enrollment(Base):
    __tablename__ = "enrollments"
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    enrollment_date = Column(Date)
    status = Column(String(30), default="iscritto")
    student = relationship("Student")
    edition = relationship("CourseEdition")

class Attendance(Base):
    __tablename__ = "attendance"
    id = Column(Integer, primary_key=True)
    lesson_id = Column(Integer, ForeignKey("lessons.id"), nullable=False)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    status = Column(String(20), default="presente")
    hours_attended = Column(Numeric(6, 2), default=0)
    notes = Column(Text)

class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    category = Column(String(100))
    related_type = Column(String(40))
    related_id = Column(Integer)
    file_path = Column(String(500))
    expiry_date = Column(Date)
    notes = Column(Text)

class Expense(Base):
    __tablename__ = "expenses"
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id"))
    description = Column(String(250), nullable=False)
    category = Column(String(100))
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    is_annual = Column(Boolean, nullable=False, default=False)
    expense_date = Column(Date)
    supplier = Column(String(200))
    notes = Column(Text)


class ExamSession(Base):
    __tablename__ = "exam_sessions"
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id"), nullable=False, index=True)
    exam_date = Column(Date, nullable=False, index=True)
    exam_type = Column(String(120), nullable=False, default="Esame finale")
    location = Column(String(200))
    commission = Column(Text)
    status = Column(String(30), nullable=False, default="programmato")
    notes = Column(Text)
    edition = relationship("CourseEdition")
    candidates = relationship("ExamCandidate", back_populates="session", cascade="all, delete-orphan")


class ExamCandidate(Base):
    __tablename__ = "exam_candidates"
    __table_args__ = (UniqueConstraint("exam_session_id", "student_id", name="uq_exam_candidate_session_student"),)
    id = Column(Integer, primary_key=True)
    exam_session_id = Column(Integer, ForeignKey("exam_sessions.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False, index=True)
    outcome = Column(String(30), nullable=False, default="da_valutare")
    grade = Column(String(40))
    notes = Column(Text)
    session = relationship("ExamSession", back_populates="candidates")
    student = relationship("Student")


class RegionalProfile(Base):
    __tablename__ = "regional_profiles"
    id = Column(Integer, primary_key=True)
    external_id = Column(String(100), unique=True, nullable=False, index=True)
    title = Column(String(250), nullable=False, index=True)
    description = Column(Text)
    eqf = Column(String(30))
    sep_code = Column(String(40))
    source_region = Column(String(80), nullable=False, default="Sardegna")
    updated_at = Column(DateTime(timezone=True), server_default=func.now())

class RegionalADA(Base):
    __tablename__ = "regional_adas"
    code = Column(String(30), primary_key=True)
    title = Column(String(250), nullable=False)

class RegionalProfileADA(Base):
    __tablename__ = "regional_profile_adas"
    __table_args__ = (UniqueConstraint("profile_id", "ada_code", name="uq_regional_profile_ada"),)
    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("regional_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    ada_code = Column(String(30), ForeignKey("regional_adas.code"), nullable=False, index=True)
    profile = relationship("RegionalProfile")
    ada = relationship("RegionalADA")


class RegionalProfileDetail(Base):
    __tablename__ = "regional_profile_details"
    profile_id = Column(Integer, ForeignKey("regional_profiles.id", ondelete="CASCADE"), primary_key=True)
    data_json = Column(Text, nullable=False)
    source_filename = Column(String(250))
    imported_at = Column(DateTime(timezone=True), server_default=func.now())
    profile = relationship("RegionalProfile")


course_module_teachers = Table(
    "course_module_teachers", Base.metadata,
    Column("module_id", Integer, ForeignKey("course_modules.id", ondelete="CASCADE"), primary_key=True),
    Column("teacher_id", Integer, ForeignKey("teachers.id", ondelete="CASCADE"), primary_key=True),
)

class CourseModule(Base):
    __tablename__ = "course_modules"
    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text)
    duration_hours = Column(Numeric(8, 2), nullable=False, default=0)
    ada_code = Column(String(30), ForeignKey("regional_adas.code"))
    position = Column(Integer, nullable=False, default=0)
    course = relationship("Course", back_populates="modules")
    teachers = relationship("Teacher", secondary=course_module_teachers, order_by="Teacher.last_name, Teacher.first_name")
    ada = relationship("RegionalADA")


class EditionTeacherCost(Base):
    __tablename__ = "edition_teacher_costs"
    __table_args__ = (UniqueConstraint("edition_id", "teacher_id", name="uq_edition_teacher_cost"),)
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id = Column(Integer, ForeignKey("teachers.id"), nullable=False, index=True)
    hourly_gross_cost = Column(Numeric(10, 2), nullable=False, default=0)
    edition = relationship("CourseEdition")
    teacher = relationship("Teacher")


class EditionAdministrativeStaff(Base):
    __tablename__ = "edition_administrative_staff"
    id = Column(Integer, primary_key=True)
    edition_id = Column(Integer, ForeignKey("course_editions.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name = Column(String(160), nullable=False)
    staff_member_id = Column(Integer, ForeignKey("staff_members.id"))
    staff_member = relationship("StaffMember")
    hours_committed = Column(Numeric(8, 2), nullable=False, default=0)
    hourly_gross_cost = Column(Numeric(10, 2), nullable=False, default=0)
    edition = relationship("CourseEdition")
