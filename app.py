from functools import wraps
import os
import shutil
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect
from scheduler import generate_timetable, detect_conflicts, build_grid

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-secret")
# SQLite runs immediately for beginners. Set DATABASE_URL to a MySQL URL when ready.
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///timetable.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
PERIODS = [1, 2, 3, 4, 5, 6, 7]


# ----------------------------------------------------------------- models
class Department(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)   # e.g. CSE, ECE
    name = db.Column(db.String(120), nullable=False)               # e.g. Computer Science & Engineering
    sections = db.relationship("Section", backref="department", cascade="all, delete-orphan",
                               order_by="Section.name")


class Section(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(20), nullable=False)                # e.g. 1-A
    department_id = db.Column(db.Integer, db.ForeignKey("department.id"), nullable=False)
    subjects = db.relationship("Subject", backref="section", cascade="all, delete-orphan")
    entries = db.relationship("Entry", backref="section", cascade="all, delete-orphan")
    __table_args__ = (db.UniqueConstraint("department_id", "name", name="uq_section_dept_name"),)

    @property
    def label(self):
        return f"{self.department.code}-{self.name}"


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # admin, faculty, student
    section_id = db.Column(db.Integer, db.ForeignKey("section.id"), nullable=True)  # students only
    section = db.relationship("Section")


class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    faculty = db.Column(db.String(100), nullable=False)
    room = db.Column(db.String(30), nullable=False)
    section_id = db.Column(db.Integer, db.ForeignKey("section.id"), nullable=False)
    kind = db.Column(db.String(10), default="Theory")             # Theory or Lab
    periods_per_week = db.Column(db.Integer, default=4)           # Lab: number of 2-period sessions


class Entry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.String(20), nullable=False)
    period = db.Column(db.Integer, nullable=False)
    subject = db.Column(db.String(100), nullable=False)
    faculty = db.Column(db.String(100), nullable=False)
    room = db.Column(db.String(30), nullable=False)
    kind = db.Column(db.String(10), default="Theory")
    section_id = db.Column(db.Integer, db.ForeignKey("section.id"), nullable=False)


# ---------------------------------------------------------------- helpers
def login_required(role=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("You do not have permission to open that page.", "error")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def all_sections():
    return (Section.query.join(Department).order_by(Department.code, Section.name).all())


def section_grid(section):
    entries = Entry.query.filter_by(section_id=section.id).all()
    return {"section": section, "grid": build_grid(entries, DAYS, PERIODS), "has_entries": bool(entries)}


# ----------------------------------------------------------------- routes
@app.route("/")
def home():
    return redirect(url_for("dashboard") if "user_id" in session else url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(username=request.form["username"].strip()).first()
        if user and check_password_hash(user.password, request.form["password"]):
            session.update(user_id=user.id, username=user.username, role=user.role, section_id=user.section_id)
            return redirect(url_for("dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required()
def dashboard():
    departments = Department.query.order_by(Department.code).all()
    selected = request.args.get("dept", type=int)
    dept = db.session.get(Department, selected) if selected else (departments[0] if departments else None)
    blocks = [section_grid(s) for s in dept.sections] if dept else []
    return render_template("dashboard.html", departments=departments, dept=dept, blocks=blocks,
                           periods=PERIODS, days=DAYS, entry_count=Entry.query.count())


@app.route("/my-timetable")
@login_required()
def my_timetable():
    role = session["role"]
    if role == "student":
        section = db.session.get(Section, session.get("section_id")) if session.get("section_id") else None
        if not section:
            return render_template("my_timetable.html", blocks=[], mode="section", periods=PERIODS,
                                   title="My Timetable", note="Your account is not assigned to a section yet.")
        return render_template("my_timetable.html", blocks=[section_grid(section)], mode="section",
                               periods=PERIODS, title=f"My Timetable — {section.label}")
    if role == "faculty":
        entries = Entry.query.filter_by(faculty=session["username"]).all()
        block = {"section": None, "grid": build_grid(entries, DAYS, PERIODS), "has_entries": bool(entries)}
        return render_template("my_timetable.html", blocks=[block], mode="faculty", periods=PERIODS,
                               title=f"Teaching Timetable — {session['username']}")
    flash("Admins can browse every department's timetable from the Dashboard.", "success")
    return redirect(url_for("dashboard"))


# ------------------------------------------------------------ departments
@app.route("/departments", methods=["GET", "POST"])
@login_required("admin")
def departments():
    if request.method == "POST":
        code = request.form["code"].strip().upper()
        name = request.form["name"].strip()
        if not code or not name:
            flash("Department code and name are required.", "error")
        elif Department.query.filter_by(code=code).first():
            flash(f"Department {code} already exists.", "error")
        else:
            dept = Department(code=code, name=name)
            dept.sections.append(Section(name="1-A"))   # every new department starts with one section
            db.session.add(dept)
            db.session.commit()
            flash(f"Department {code} created with section 1-A. Add more sections below.", "success")
        return redirect(url_for("departments"))
    return render_template("departments.html", departments=Department.query.order_by(Department.code).all())


@app.route("/departments/<int:dept_id>/delete", methods=["POST"])
@login_required("admin")
def delete_department(dept_id):
    dept = db.get_or_404(Department, dept_id)
    for s in dept.sections:
        User.query.filter_by(section_id=s.id).update({"section_id": None})
    code = dept.code
    db.session.delete(dept)
    db.session.commit()
    flash(f"Department {code} and all its sections, subjects and timetable were deleted.", "success")
    return redirect(url_for("departments"))


@app.route("/departments/<int:dept_id>/sections", methods=["POST"])
@login_required("admin")
def add_section(dept_id):
    dept = db.get_or_404(Department, dept_id)
    name = request.form["name"].strip().upper()
    if not name:
        flash("Section name is required.", "error")
    elif Section.query.filter_by(department_id=dept.id, name=name).first():
        flash(f"Section {name} already exists in {dept.code}.", "error")
    else:
        db.session.add(Section(name=name, department_id=dept.id))
        db.session.commit()
        flash(f"Section {dept.code}-{name} added.", "success")
    return redirect(url_for("departments"))


@app.route("/sections/<int:section_id>/delete", methods=["POST"])
@login_required("admin")
def delete_section(section_id):
    section = db.get_or_404(Section, section_id)
    User.query.filter_by(section_id=section.id).update({"section_id": None})
    label = section.label
    db.session.delete(section)
    db.session.commit()
    flash(f"Section {label} deleted.", "success")
    return redirect(url_for("departments"))


# --------------------------------------------------------------- subjects
@app.route("/subjects", methods=["GET", "POST"])
@login_required("admin")
def subjects():
    if request.method == "POST":
        section = db.session.get(Section, request.form.get("section_id", type=int) or 0)
        if not section:
            flash("Create a department/section first, then pick it for the subject.", "error")
            return redirect(url_for("subjects"))
        kind = request.form["kind"]
        count = max(1, min(request.form.get("periods_per_week", 4, type=int), 10))
        db.session.add(Subject(name=request.form["name"].strip(), faculty=request.form["faculty"].strip(),
                               room=request.form["room"].strip(), section_id=section.id,
                               kind=kind, periods_per_week=count))
        db.session.commit()
        flash("Subject added.", "success")
        return redirect(url_for("subjects"))
    items = Subject.query.join(Section).join(Department).order_by(Department.code, Section.name, Subject.name).all()
    faculty_users = User.query.filter_by(role="faculty").order_by(User.username).all()
    return render_template("subjects.html", subjects=items, sections=all_sections(), faculty_users=faculty_users)


@app.route("/subjects/<int:subject_id>/delete", methods=["POST"])
@login_required("admin")
def delete_subject(subject_id):
    db.session.delete(db.get_or_404(Subject, subject_id))
    db.session.commit()
    flash("Subject deleted. Regenerate the timetable to update it.", "success")
    return redirect(url_for("subjects"))


# ------------------------------------------------------------------ users
@app.route("/users", methods=["GET", "POST"])
@login_required("admin")
def users():
    if request.method == "POST":
        username = request.form["username"].strip()
        role = request.form["role"]
        if not username or not request.form["password"]:
            flash("Username and password are required.", "error")
        elif User.query.filter_by(username=username).first():
            flash(f"Username {username} is already taken.", "error")
        else:
            section_id = request.form.get("section_id", type=int) if role == "student" else None
            db.session.add(User(username=username, password=generate_password_hash(request.form["password"]),
                                role=role, section_id=section_id))
            db.session.commit()
            flash(f"{role.title()} account '{username}' created.", "success")
        return redirect(url_for("users"))
    return render_template("users.html", users=User.query.order_by(User.role, User.username).all(),
                           sections=all_sections())


# --------------------------------------------------------------- generate
@app.route("/generate", methods=["POST"])
@login_required("admin")
def generate():
    scope = request.form.get("department_id", "all")
    if scope == "all":
        dept, target_sections = None, Section.query.all()
    else:
        dept = db.get_or_404(Department, int(scope))
        target_sections = list(dept.sections)
    target_ids = [s.id for s in target_sections]
    subjects_ = Subject.query.filter(Subject.section_id.in_(target_ids)).all() if target_ids else []
    if not subjects_:
        flash("Add at least one subject to the selected department before generating.", "error")
        return redirect(url_for("subjects"))

    # Other departments keep their timetable; their faculty/rooms stay blocked.
    existing = Entry.query.filter(~Entry.section_id.in_(target_ids)).all() if target_ids else []
    rows, unplaced = generate_timetable(subjects_, DAYS, PERIODS, existing)

    Entry.query.filter(Entry.section_id.in_(target_ids)).delete(synchronize_session=False)
    for row in rows:
        db.session.add(Entry(**row))
    db.session.commit()

    clashes = detect_conflicts(rows + [dict(day=e.day, period=e.period, faculty=e.faculty, room=e.room,
                                            section_id=e.section_id) for e in existing])
    where = dept.code if dept else "all departments"
    if unplaced:
        flash(f"Timetable for {where} generated, but {len(unplaced)} session(s) did not fit: "
              + ", ".join(unplaced[:6]) + ("…" if len(unplaced) > 6 else "")
              + ". Add rooms/faculty or reduce periods per week.", "error")
    else:
        flash(f"Timetable for {where} generated (Monday–Saturday, 7 periods). Conflicts found: {len(clashes)}.",
              "success")
    return redirect(url_for("dashboard", dept=dept.id) if dept else url_for("dashboard"))


# ------------------------------------------------------------------- seed
SEED_DATA = {
    "CSE": ("Computer Science & Engineering", [
        ("Data Structures", "faculty1", "CSE-101", "Theory", 4),
        ("Mathematics", "faculty2", "CSE-102", "Theory", 4),
        ("Operating Systems", "faculty3", "CSE-103", "Theory", 4),
        ("DBMS", "faculty4", "CSE-104", "Theory", 4),
        ("English", "faculty5", "CSE-105", "Theory", 3),
        ("DS Lab", "faculty1", "LAB-CSE", "Lab", 1)]),
    "CSA-AI": ("Computer Science & AI", [
        ("Python", "faculty6", "AI-101", "Theory", 4),
        ("Mathematics", "faculty2", "AI-102", "Theory", 4),
        ("Computer Networks", "faculty3", "AI-103", "Theory", 4),
        ("Machine Learning", "faculty7", "AI-104", "Theory", 4),
        ("English", "faculty5", "AI-105", "Theory", 3),
        ("Python Lab", "faculty6", "LAB-AI", "Lab", 1)]),
    "ECE": ("Electronics & Communication Engineering", [
        ("Signals & Systems", "faculty8", "ECE-101", "Theory", 4),
        ("Mathematics", "faculty2", "ECE-102", "Theory", 4),
        ("Digital Electronics", "faculty9", "ECE-103", "Theory", 4),
        ("Analog Circuits", "faculty10", "ECE-104", "Theory", 4),
        ("English", "faculty5", "ECE-105", "Theory", 3),
        ("Electronics Lab", "faculty9", "LAB-ECE", "Lab", 1)]),
    "EEE": ("Electrical & Electronics Engineering", [
        ("Circuit Theory", "faculty11", "EEE-101", "Theory", 4),
        ("Mathematics", "faculty2", "EEE-102", "Theory", 4),
        ("Electrical Machines", "faculty12", "EEE-103", "Theory", 4),
        ("Power Systems", "faculty11", "EEE-104", "Theory", 4),
        ("English", "faculty5", "EEE-105", "Theory", 3),
        ("Machines Lab", "faculty12", "LAB-EEE", "Lab", 1)]),
}

def seed():
    if User.query.count() == 0:
        admin_password = os.getenv("ADMIN_PASSWORD", "admin123")

        db.session.add(User(
            username="admin",
            password=generate_password_hash(admin_password),
            role="admin"
        ))

        for i in range(1, 13):
            db.session.add(User(
                username=f"faculty{i}",
                password=generate_password_hash("faculty123"),
                role="faculty"
            ))

    if Department.query.count() == 0:
        for code, (name, subs) in SEED_DATA.items():
            dept = Department(code=code, name=name)
            sec = Section(name="1-A")
            dept.sections.append(sec)
            db.session.add(dept)
            db.session.flush()

            for n, f, r, k, c in subs:
                db.session.add(Subject(
                    name=n,
                    faculty=f,
                    room=r,
                    section_id=sec.id,
                    kind=k,
                    periods_per_week=c
                ))

            if code == "CSA-AI":
                db.session.add(User(
                    username="student1",
                    password=generate_password_hash("student123"),
                    role="student",
                    section_id=sec.id
                ))

    db.session.commit()


def ensure_schema():
    """Create tables. An old single-section database (from the previous version) is backed up and rebuilt."""
    insp = inspect(db.engine)
    if insp.has_table("subject") and "section_id" not in {c["name"] for c in insp.get_columns("subject")}:
        if db.engine.url.get_backend_name() == "sqlite" and db.engine.url.database \
                and os.path.exists(db.engine.url.database):
            shutil.copy(db.engine.url.database, db.engine.url.database + ".old-version.bak")
        db.drop_all()
        print("Old database layout detected - rebuilt for departments (SQLite file was backed up).")
    db.create_all()


with app.app_context():
    ensure_schema()
    seed()

if __name__ == "__main__":
    app.run(debug=True)
