# Gemini Prompt — IR!S Multi-Page Dashboard Upgrade

Paste everything below this line into Gemini.

---

## Context

I have a FastAPI + Jinja2 + SQLite attendance system called **IR!S**. The repo is at:
`https://github.com/aaauuugggghhhh/IR-S_rev2`

The relevant existing files are:

### `models.py`
```python
from sqlmodel import SQLModel, Field, Relationship
from typing import List, Optional

class Professor(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password: str
    classes: List["ClassRoom"] = Relationship(back_populates="professor")

class ClassRoom(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    batch: str
    professor_id: int = Field(foreign_key="professor.id")
    professor: Professor = Relationship(back_populates="classes")
    students: List["Student"] = Relationship(back_populates="classroom")
    attendance_records: List["Attendance"] = Relationship(back_populates="classroom")

class Student(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    roll_number: str
    name: str
    classroom_id: int = Field(foreign_key="classroom.id")
    folder_path: str
    classroom: ClassRoom = Relationship(back_populates="students")
    attendance_records: List["Attendance"] = Relationship(back_populates="student")

class Attendance(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    date: str        # "YYYY-MM-DD"
    time: str
    method: str      # "Selfie" | "ClassPhoto" | "Manual"
    status: str
    student_id: int = Field(foreign_key="student.id")
    classroom_id: int = Field(foreign_key="classroom.id")
    student: Student = Relationship(back_populates="attendance_records")
    classroom: ClassRoom = Relationship(back_populates="attendance_records")
```

### Existing `1_prof_dash.py` routes (summary)
- `GET /` → redirect to `/login`
- `GET/POST /login` → renders `login.html`
- `GET/POST /register` → renders `register.html`
- `GET /dashboard` → renders `attendance.html` (today's live attendance for a class)
- `GET /manage` → renders `manage.html` (class + student management)
- `POST /add-class` → creates a ClassRoom, redirects to `/manage`
- `POST /add-student` → saves student + photos, redirects to `/manage`
- `POST /process-class-photo` → calls GPU server at port 8001, marks faces present, redirects to `/dashboard`
- `POST /toggle-attendance` → toggles a student present/absent for today, returns JSON
- `GET /download-csv/{class_id}` → downloads today's attendance as CSV
- `GET /api/live-attendance/{class_id}` → returns JSON list of all students + today's status
- `POST /verify-student-proxy` → proxies selfie verification to the GPU server

The GPU server runs on `http://127.0.0.1:8001` and exposes:
- `POST /verify-selfie` — face match for a student folder
- `POST /process-class-photo` — returns `{"found": [list_of_roll_numbers]}`

The student app runs on port 8002. The QR code points to `http://{host}:8002/attend/{class_id}`.

---

## Task

Rewrite `1_prof_dash.py` and create a complete new set of Jinja2 HTML templates to turn this into a **production-grade multi-page application**. Do NOT change `models.py`, `2_gpu_server.py`, or `3_student_app.py`.

---

## Pages to Build

### 1. Login — `GET/POST /login` → `login.html`
Standalone page (no sidebar). Two-panel layout: left decorative panel with the IR!S brand and a bullet list of features, right panel with username + password form. Show error/success flash messages.

### 2. Register — `GET/POST /register` → `register.html`
Standalone centered card. Username + password fields. Link back to login.

### 3. Overview / Home — `GET /home` → `home.html`
Requires auth (check `prof_id` cookie). Redirects to `/login` if not authenticated.

Pass to template:
- `total_classes` — count of prof's classes
- `total_students` — sum of students across all classes
- `present_today` — count of unique student_ids with an Attendance record dated today across all classes
- `recent_sessions` — last 6 distinct (classroom_id, date) combos that have Attendance records, sorted newest-first, each containing: `class_name`, `class_id`, `date`, `present` count, `total` student count, `pct` (present/total * 100, rounded int)

Display: three stat tiles at the top, quick-action buttons (Calendar, Manage Classes, Reports), then a grid of recent session cards. Each card links to `/attendance-session?class_id=X&date_str=YYYY-MM-DD` and shows a progress bar with the attendance percentage.

### 4. Calendar — `GET /calendar` → `calendar.html`
Requires auth.

Query params: `class_id` (int, defaults to first class), `year` (int, defaults to now), `month` (int, defaults to now).

Pass to template:
- `classes` — prof's classes
- `selected_class` — the active ClassRoom object
- `cal` — `calendar.monthcalendar(year, month)` — a list of weeks, each a list of 7 ints (0 = padding)
- `year`, `month`, `month_name` — `calendar.month_name[month]`
- `prev_y`, `prev_m`, `next_y`, `next_m` — adjacent month values for navigation links
- `attended_dates` — a Python `set` of date strings ("YYYY-MM-DD") that have at least one Attendance record for the selected class
- `today_str` — `datetime.now().strftime("%Y-%m-%d")`

Display:
- Class selector dropdown in the top bar that submits on change (preserves year/month via hidden inputs)
- Month name + year heading with prev/next navigation arrows
- 7-column grid of day boxes. Day box rules:
  - If the day integer is 0 → empty invisible placeholder
  - If `date_key > today_str` → "future" class, greyed out, `pointer-events: none`
  - If `date_key in attended_dates` → "has-data" class, show a green dot, green-tinted background
  - If `date_key == today_str` → "today" class, gold border, show "Today" sub-label
  - All non-future, non-zero days are `<a>` tags linking to `/attendance-session?class_id=X&date_str=YYYY-MM-DD`
- A "Start Today's Session" button in the top bar
- A legend: green dot = attendance recorded, gold = today, faded = future

### 5. Attendance Session — `GET /attendance-session` → `attendance_session.html`
Requires auth.

Query params: `class_id` (int, required), `date_str` (str, optional — defaults to today).

Pass to template:
- `cls` — the ClassRoom object (verify `cls.professor_id == prof.id`, else redirect to `/home`)
- `target_date` — the resolved date string
- `is_today` — bool: `target_date == today`
- `attendance` — list of dicts per student: `{id, roll, name, status ("Present"/"Absent"), method ("-"/"Selfie"/"ClassPhoto"/"Manual"), alert ("")}`
  - Build by querying all Attendance rows for (classroom_id, target_date), collecting selfie_ids, photo_ids, manual_ids sets, then iterating cls.students
  - Alert: "⚠ Not in group photo" if in selfie_ids but not photo_ids; "⚠ No QR scan" if in photo_ids but not selfie_ids
- `present_count` — count of students with status "Present"
- `total_count` — len(cls.students)
- `student_url` — `http://{request.url.hostname}:8002`

Display:

**If `is_today` is true (live mode):**
- A QR code panel: `<img>` using `https://api.qrserver.com/v1/create-qr-code/?data={student_url}/attend/{cls.id}&size=200x200`. Clicking the thumbnail opens a fullscreen modal with a 600×600 version.
- A group photo upload form: `POST /process-class-photo` with `class_id` hidden field and a file input.
- Toggle buttons on each student row that call `POST /toggle-attendance` via `fetch()` and update the row's status + badge live without a page reload.
- A JavaScript `setInterval` every 4 seconds that calls `GET /api/live-attendance/{class_id}?date_str={target_date}` and updates every row's status, badge, and method badge.

**If `is_today` is false (historical/read-only mode):**
- No QR panel, no group photo form, no toggle buttons.
- Status is read-only.

**Common to both modes:**
- Summary pills at the top: Class name + batch, Present count, Absent count, Total count, Attendance % with a thin progress bar.
- Filter buttons (All / Present / Absent) that show/hide rows by `data-status` attribute using JavaScript.
- A table with columns: Roll No., Name, Status (badge), Method (monospace badge), Action (toggle — today only), Flags (alert text).
- Top bar actions: "← Calendar" link, "↓ Download CSV" link to `/download-csv/{cls.id}?date_str={target_date}`.

**Update `POST /toggle-attendance`** to accept an optional `date_str: str = Form(None)` and default to today if absent.

**Update `GET /api/live-attendance/{class_id}`** to accept an optional `date_str: str = None` query param and default to today if absent.

### 6. Manage Classes — `GET /manage` → `manage.html`
Requires auth. Query param: `class_id` (optional int).

Pass to template: `prof`, `classes`, `selected_class`.

Display:
- Left column: list of class cards (link to `/manage?class_id=X`), active class highlighted. A "+ New Class" button that opens a modal.
- "New Class" modal form: `POST /add-class` with `name` and `batch` fields.
- Right column (shown when `selected_class` is set): three tabs:
  - **Students tab** — list all enrolled students with avatar initial, name, roll number.
  - **Add Student tab** — form `POST /add-student` with `class_id` hidden, `roll`, `name`, and a multi-file `files` input for reference photos.
  - **Group Photo tab** — form `POST /process-class-photo` with `class_id` hidden and a single file input. Brief explanation of the AI scanning feature.
- Tab switching via JavaScript (no page reload).
- If no class selected, show a placeholder "Select a class" message on the right.

### 7. Reports — `GET /reports` → `reports.html`
Requires auth. Query param: `class_id` (optional int).

Pass to template:
- `classes`, `selected_class`
- `session_summary` — if `selected_class` is set: sorted list (newest-first) of unique dates for that class, each dict: `{date, present, absent, total, pct}`

Display:
- Class selector dropdown (submits on change).
- If class selected:
  - Three summary tiles: Total Sessions, Average Attendance %, Best Session %.
  - A highlighted "Download Full History" banner with a button linking to `GET /download-all-csv/{class_id}`.
  - A session table with columns: Date, Attendance progress bar + "X/Y" count, Present count badge, Absent count badge, Rate %, and two action links per row: "View" → `/attendance-session?class_id=X&date_str=Y` and "CSV" → `/download-csv/{class_id}?date_str=Y`.

---

## New Backend Routes to Add

### `GET /home`
See Page 3 spec above.

### `GET /calendar`
See Page 4 spec above.

### `GET /attendance-session`
See Page 5 spec above.

### `GET /reports`
See Page 7 spec above.

### `GET /api/calendar-data/{class_id}`
Returns `{"dates": [list of unique date strings with attendance records for this class]}`. Used optionally by frontend.

### `GET /download-csv/{class_id}`
Updated from original. Accept optional `date_str: str = None` query param (defaults to today). Saves and streams a CSV with columns: Roll, Name, Status, Verification.

### `GET /download-all-csv/{class_id}`
New. Query all Attendance records for the class. Build a pivot: rows = students, columns = Roll, Name, then one column per unique date (sorted ascending). Each cell is "Present" or "Absent". Stream as CSV using `io.StringIO` + `StreamingResponse`. Filename: `full_attendance_{cls.name}_{cls.batch}.csv`.

---

## Shared Layout (`base.html`)

All authenticated pages must extend `base.html` using Jinja2 block inheritance.

`base.html` must provide:
- A fixed left sidebar (240px wide) containing:
  - Brand block: "IR!S" in a display serif font + "Attendance System" subtitle in a monospace font
  - Professor avatar (first letter of username in a circle) + username + "Professor" role label
  - Navigation links: Overview (`/home`), Calendar (`/calendar`), Manage Classes (`/manage`), Reports (`/reports`)
  - Each nav item has an `active` CSS class when `active_page` matches. Pass `active_page` as a string from every route.
  - Sign Out link at the bottom (`GET /logout`)
- A top bar (60px, sticky) with:
  - `{% block page_title %}` for the page heading
  - `{% block topbar_actions %}` for contextual buttons (right-aligned)
  - Today's date shown using a small inline `<script>` (JavaScript `new Date().toLocaleDateString(...)`) so no Jinja2 `now()` global is needed
- A `{% block content %}` main area with `padding: 32px` and `max-width: 1200px`
- A `{% block scripts %}` at the bottom of `<body>` for page-specific JS
- A complete CSS design system defined in `<style>` in `base.html`:
  - CSS custom properties for all colors, border-radius, sidebar width
  - Utility classes: `.card`, `.card-title`, `.btn`, `.btn-primary`, `.btn-gold`, `.btn-ghost`, `.btn-danger`, `.btn-sm`, `.badge`, `.badge-green`, `.badge-red`, `.badge-gold`, `.badge-blue`, `.form-group`, `.form-label`, `.form-input`, `.form-select`, `.stat-val`, `.stat-label`, `.mono`, `.grid`, `.grid-2`, `.grid-3`, `.grid-4`, `.alert`, `.alert-success`, `.alert-error`

---

## Design Requirements

- **Theme**: Dark. Deep navy/charcoal background. Not pure black.
- **Accent colors**: Amber/gold for brand elements and today-highlights. Blue for interactive elements and active states. Green for present/success. Red for absent/error.
- **Typography**: Load from Google Fonts. Use three fonts:
  - A display serif (e.g. Playfair Display) for the brand logo and calendar month heading only
  - A clean geometric sans-serif (NOT Inter, NOT Roboto) for all body text, labels, and UI
  - A monospace font (e.g. IBM Plex Mono) for roll numbers, dates, percentages, stat values, and method badges
- **Cards**: Subtle border, slightly lighter than the page background, rounded corners (~10px)
- **Inputs**: Dark fill, subtle border, blue glow on focus
- **Badges**: Small pill with colored background and matching text color (dark-tinted, not bright)
- **Tables**: No outer border; alternating-or-hover row highlight; colored left border on present/absent rows
- **Buttons**: Solid for primary actions; ghost (border only) for secondary; danger uses red-tinted background
- **No external CSS frameworks** (no Tailwind, no Bootstrap). All CSS must be hand-written inside `<style>` tags.
- **Responsive**: The sidebar collapses (translate off-screen) below 600px. Grid columns collapse to 1 on mobile.
- All pages must look polished and consistent — this is a production university tool, not a prototype.

---

## Constraints & Notes

- Do NOT modify `models.py`, `2_gpu_server.py`, or `3_student_app.py`.
- Do NOT change the database schema.
- Do NOT use any CSS framework or external JS library.
- All Jinja2 templates must work with FastAPI's `Jinja2Templates` (standard Jinja2 syntax: `{% %}`, `{{ }}`, `{% extends %}`, `{% block %}`).
- `login.html` and `register.html` do NOT extend `base.html` — they are standalone pages.
- The `toggle-attendance` endpoint must return JSON `{"status": "Present"}` or `{"status": "Absent"}` so the frontend JS can update the row without a page reload.
- The `api/live-attendance` endpoint must return a JSON array of objects with keys: `roll`, `name`, `status`, `method`, `alert`, `is_present`.
- All CSV downloads must set the correct `Content-Disposition` header with a descriptive filename.
- The `calendar.monthcalendar()` Python function returns weeks where Monday=index 0 and Sunday=index 6. Day value 0 means that cell is padding (outside the month). The Jinja2 template must handle this — render a blank placeholder div when day == 0.
- When building `attended_dates`, query only the `Attendance.date` column (not full records) for efficiency, then call `set()` on the result.
- For `recent_sessions` on the home page, iterate prof's classes, collect all unique dates per class, take the 3 most recent per class, then sort the combined list descending and slice to 6.

---

## Deliverables

Generate the following files completely, with no placeholders or TODOs:

1. `1_prof_dash.py` — full updated FastAPI app
2. `templates/base.html`
3. `templates/login.html`
4. `templates/register.html`
5. `templates/home.html`
6. `templates/calendar.html`
7. `templates/attendance_session.html`
8. `templates/manage.html`
9. `templates/reports.html`

Each file must be complete and immediately usable by copying into the repo.
