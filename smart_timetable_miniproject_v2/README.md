# Smart Time Table — Mini Project

A beginner-friendly Flask timetable generator based on the Smart Time Table proposal.

## Features
- Admin, faculty and student login roles
- **Departments tab**: create departments (CSE, CSA-AI, ECE, EEE, or any new one) and add sections (1-A, 1-B…) to each
- Admin can add subjects (with department/section, faculty, room, periods per week), and create users
- Rule-based timetable generation for **Monday–Saturday, Periods 1–7**, for one department or all at once
- Prevents faculty, room and section clashes, **including across departments** (a teacher/room is never double-booked)
- Places a lab in two consecutive periods; spreads theory periods across different days
- Timetable shown as a grid: **days down the left, Period 1…Period 7 across the top**
- Faculty (all their classes) and student (their section) timetable views

## Run locally (Windows PowerShell)
1. Install Python 3.11+.
2. Open this folder in VS Code.
3. Create and activate a virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
4. Install packages:
   ```powershell
   pip install -r requirements.txt
   ```
5. Start:
   ```powershell
   python app.py
   ```
6. Open http://127.0.0.1:5000

## Using departments
1. **Departments** tab -> create a department (code + full name). It starts with section 1-A; add more sections.
2. **Subjects** tab -> pick the department/section, faculty, room, type and periods per week
   (for a Lab, "periods per week" = number of 2-period sessions).
3. **Users** tab -> create student accounts (assigned to a section) and faculty accounts.
4. **Dashboard** -> choose *All departments* or one department and click **Generate timetable**.

Upgrading from the old single-section version: the first run detects the old database,
saves a copy (`timetable.db.old-version.bak`) and rebuilds it with the new layout.

## Demo accounts
- Admin: `admin` / `admin123`
- Faculty: `faculty1` ... `faculty12` / `faculty123`
- Student: `student1` / `student123`

Change demo passwords and SECRET_KEY before real use. This is a mini-project prototype, not a production college scheduling system.

## MySQL (optional local upgrade)
Create a database named `smart_timetable`, install MySQL, then set `DATABASE_URL` before running:
```powershell
$env:DATABASE_URL="mysql+pymysql://root:YOUR_PASSWORD@localhost:3306/smart_timetable"
python app.py
```
For hosted deployment, use a hosted MySQL provider and put its connection URL in the host's environment variables. Do not commit credentials.

## Deploy
GitHub stores your source code; it does not run Flask apps as a static GitHub Pages site. Push this repository to GitHub, then connect it to a Python web host such as Render and set the build command to `pip install -r requirements.txt` and start command to `gunicorn app:app`. Set `SECRET_KEY` and `DATABASE_URL` in the host dashboard. Use a persistent hosted database for data that must survive redeployments.
