import uvicorn
from fastapi import FastAPI, Request, UploadFile, File, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlmodel import SQLModel, Session, create_engine, select
from models import Professor, ClassRoom, Student, Attendance
import os
import requests
import pandas as pd
from datetime import datetime
from contextlib import asynccontextmanager
import calendar
import io

# --- PATHS ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STUDENT_DB = os.path.join(BASE_DIR, "student_db")
PROF_DB = os.path.join(BASE_DIR, "prof_db")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATABASE_URL = f"sqlite:///./main_app.db"
GPU_URL = "http://127.0.0.1:8001"

def get_student_url(request: Request = None):
    if request:
        return f"http://{request.client.host}:8002" if request.client.host != "127.0.0.1" else "http://localhost:8002"
    return "http://localhost:8002"

engine = create_engine(DATABASE_URL)
templates = Jinja2Templates(directory="templates")

@asynccontextmanager
async def lifespan(app: FastAPI):
    os.makedirs(STUDENT_DB, exist_ok=True)
    os.makedirs(PROF_DB, exist_ok=True)
    if not os.path.exists(STATIC_DIR):
        os.makedirs(STATIC_DIR)
    SQLModel.metadata.create_all(engine)
    yield

app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# --- AUTH HELPER ---
def get_session():
    with Session(engine) as session:
        yield session

def get_current_prof(request: Request, session: Session = Depends(get_session)):
    prof_id = request.cookies.get("prof_id")
    if not prof_id: return None
    return session.get(Professor, int(prof_id))

def require_auth(request: Request, prof: Professor = Depends(get_current_prof)):
    if not prof:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return prof

def verify_prof(prof):
    if not prof:
        return RedirectResponse("/login", status_code=303)
    return None

# --- LOGIN / REGISTER ---
@app.get("/", response_class=RedirectResponse)
def root():
    return RedirectResponse("/login")

@app.get("/login")
def login_page(request: Request, success: str = None):
    msg = "Registration Successful! Please Login." if success else None
    return templates.TemplateResponse(request, name="login.html", context={"success_msg": msg})

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), session: Session = Depends(get_session)):
    prof = session.exec(select(Professor).where(Professor.username == username)).first()
    if not prof:
        return templates.TemplateResponse(request, name="login.html", context={"error": "User does not exist."})
    if prof.password != password:
        return templates.TemplateResponse(request, name="login.html", context={"error": "Incorrect Password"})
    
    resp = RedirectResponse("/home", status_code=303)
    resp.set_cookie("prof_id", str(prof.id))
    return resp

@app.get("/register")
def reg_page(request: Request, error: str = None):
    msg = "Username already taken" if error == "Exists" else None
    return templates.TemplateResponse(request, name="register.html", context={"error": msg})

@app.post("/register")
def register(username: str = Form(...), password: str = Form(...), session: Session = Depends(get_session)):
    existing = session.exec(select(Professor).where(Professor.username == username)).first()
    if existing: return RedirectResponse("/register?error=Exists", status_code=303)
    
    try:
        session.add(Professor(username=username, password=password))
        session.commit()
        return RedirectResponse("/login?success=1", status_code=303)
    except Exception as e:
        return RedirectResponse(f"/register?error={str(e)}", status_code=303)

@app.get("/logout")
def logout():
    resp = RedirectResponse("/login")
    resp.delete_cookie("prof_id")
    return resp

# --- MULTI-PAGE DESKTOP APP VIEWS ---

@app.get("/home", response_class=HTMLResponse)
def home(request: Request, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    if not prof: return RedirectResponse("/login")
    
    classes = prof.classes
    total_classes = len(classes)
    total_students = sum([len(c.students) for c in classes])
    
    today_str = datetime.now().strftime("%Y-%m-%d")
    
    # Get uniquely present today
    class_ids = [c.id for c in classes]
    if class_ids:
        today_recs = session.exec(
            select(Attendance.student_id).where(Attendance.classroom_id.in_(class_ids), Attendance.date == today_str)
        ).all()
        present_today = len(set(today_recs))
        
        # Recent sessions
        stmt = select(Attendance.classroom_id, Attendance.date).where(Attendance.classroom_id.in_(class_ids)).distinct()
        distinct_sessions = session.exec(stmt).all()
        
        sessions_info = []
        for cid, dt in distinct_sessions:
            cls = next((c for c in classes if c.id == cid), None)
            if not cls: continue
            
            recs = session.exec(select(Attendance).where(Attendance.classroom_id == cid, Attendance.date == dt)).all()
            present_count = len({r.student_id for r in recs if r.status == "Present"})
            total_count = len(cls.students)
            pct = int((present_count / total_count * 100) if total_count > 0 else 0)
            
            sessions_info.append({
                "class_id": cid,
                "class_name": cls.name,
                "batch": cls.batch,
                "date": dt,
                "present": present_count,
                "total": total_count,
                "pct": pct
            })
            
        sessions_info.sort(key=lambda x: x["date"], reverse=True)
        recent_sessions = sessions_info[:6]
    else:
        present_today = 0
        recent_sessions = []
        
    return templates.TemplateResponse(request, name="home.html", context={
        "prof": prof, "classes": classes,
        "total_classes": total_classes,
        "total_students": total_students,
        "present_today": present_today,
        "recent_sessions": recent_sessions,
        "active_page": "home"
    })

@app.get("/calendar", response_class=HTMLResponse)
def calendar_view(request: Request, class_id: int = None, year: int = None, month: int = None, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    if not prof: return RedirectResponse("/login")
    
    classes = prof.classes
    if not classes:
        return templates.TemplateResponse(request, name="calendar.html", context={"prof": prof, "classes": [], "active_page": "calendar"})
        
    selected_class = session.get(ClassRoom, class_id) if class_id else classes[0]
    if selected_class and selected_class.professor_id != prof.id:
        return RedirectResponse("/calendar")

    now = datetime.now()
    year = year or now.year
    month = month or now.month
    
    cal = calendar.monthcalendar(year, month)
    month_name = calendar.month_name[month]
    
    def get_prev_next(y, m):
        py = y if m > 1 else y - 1
        pm = m - 1 if m > 1 else 12
        ny = y if m < 12 else y + 1
        nm = m + 1 if m < 12 else 1
        return py, pm, ny, nm
        
    prev_y, prev_m, next_y, next_m = get_prev_next(year, month)
    
    attended_dates = set()
    if selected_class:
        dates = session.exec(select(Attendance.date).where(Attendance.classroom_id == selected_class.id)).all()
        attended_dates = set(dates)
        
    today_str = now.strftime("%Y-%m-%d")
    
    return templates.TemplateResponse(request, name="calendar.html", context={
        "prof": prof, "classes": classes,
        "selected_class": selected_class,
        "year": year, "month": month,
        "cal": cal, "month_name": month_name,
        "prev_y": prev_y, "prev_m": prev_m,
        "next_y": next_y, "next_m": next_m,
        "attended_dates": attended_dates,
        "today_str": today_str,
        "active_page": "calendar"
    })

@app.get("/attendance-session", response_class=HTMLResponse)
def attendance_session(request: Request, class_id: int, date_str: str = None, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    if not prof: return RedirectResponse("/login")
    
    cls = session.get(ClassRoom, class_id)
    if not cls or cls.professor_id != prof.id:
        return RedirectResponse("/home")
        
    today = datetime.now().strftime("%Y-%m-%d")
    target_date = date_str if date_str else today
    is_today = (target_date == today)
    
    recs = session.exec(select(Attendance).where(Attendance.classroom_id == class_id, Attendance.date == target_date)).all()
    selfie_ids = {r.student_id for r in recs if r.method == "Selfie"}
    photo_ids = {r.student_id for r in recs if r.method == "ClassPhoto"}
    manual_ids = {r.student_id for r in recs if r.method == "Manual"}
    
    attendance = []
    present_count = 0
    for s in cls.students:
        status = "Absent"
        method = "-"
        alert = ""
        if s.id in selfie_ids: status, method = "Present", "Selfie"
        elif s.id in photo_ids: status, method = "Present", "ClassPhoto"
        elif s.id in manual_ids: status, method = "Present", "Manual"
        
        if s.id in selfie_ids and s.id not in photo_ids: alert = "⚠ Not in group photo"
        if s.id in photo_ids and s.id not in selfie_ids: status, method, alert = "Present", "ClassPhoto", "⚠ No QR scan"
        
        if status == "Present": present_count += 1
            
        attendance.append({
            "id": s.id, "roll": s.roll_number, "name": s.name,
            "status": status, "method": method, "alert": alert
        })
        
    host = request.url.hostname or "localhost"
    student_url = f"http://{host}:8002"
    
    return templates.TemplateResponse(request, name="attendance_session.html", context={
        "prof": prof, "classes": prof.classes, "cls": cls,
        "target_date": target_date, "is_today": is_today,
        "attendance": attendance,
        "present_count": present_count,
        "total_count": len(cls.students),
        "student_url": student_url,
        "active_page": "calendar"
    })

@app.get("/manage", response_class=HTMLResponse)
def manage(request: Request, class_id: int = None, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    if not prof: return RedirectResponse("/login")
    
    classes = prof.classes
    selected_class = session.get(ClassRoom, class_id) if class_id else None
    
    return templates.TemplateResponse(request, name="manage.html", context={
        "prof": prof, "classes": classes,
        "selected_class": selected_class,
        "active_page": "manage"
    })

@app.get("/reports", response_class=HTMLResponse)
def reports(request: Request, class_id: int = None, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    if not prof: return RedirectResponse("/login")
    
    classes = prof.classes
    selected_class = session.get(ClassRoom, class_id) if class_id else None
    session_summary = []
    
    if selected_class and selected_class.professor_id == prof.id:
        # Group attendance by date
        stmt = select(Attendance.date).where(Attendance.classroom_id == selected_class.id).distinct()
        dates = session.exec(stmt).all()
        dates.sort(reverse=True)
        
        for dt in dates:
            recs = session.exec(select(Attendance).where(Attendance.classroom_id == selected_class.id, Attendance.date == dt)).all()
            total = len(selected_class.students)
            present = len({r.student_id for r in recs if r.status == "Present"})
            absent = total - present
            pct = int((present / total * 100) if total > 0 else 0)
            
            session_summary.append({
                "date": dt,
                "present": present,
                "absent": absent,
                "total": total,
                "pct": pct
            })
            
    return templates.TemplateResponse(request, name="reports.html", context={
        "prof": prof, "classes": classes,
        "selected_class": selected_class,
        "session_summary": session_summary,
        "active_page": "reports"
    })


# --- API / ACTIONS ---

@app.post("/add-class")
def add_class(name: str = Form(...), batch: str = Form(...), prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    new_class = ClassRoom(name=name, batch=batch, professor_id=prof.id)
    session.add(new_class)
    session.commit()
    
    cls_folder = f"{name}_{batch}".replace(" ", "_")
    os.makedirs(os.path.join(STUDENT_DB, cls_folder), exist_ok=True)
    os.makedirs(os.path.join(PROF_DB, f"prof_{prof.id}", cls_folder), exist_ok=True)
    
    return RedirectResponse("/manage", status_code=303)

@app.post("/add-student")
async def add_student(class_id: int = Form(...), name: str = Form(...), roll: str = Form(...), files: list[UploadFile] = File(...), session: Session = Depends(get_session)):
    cls = session.get(ClassRoom, class_id)
    cls_folder_name = f"{cls.name}_{cls.batch}".replace(" ", "_")
    stu_folder_name = f"stu_{roll}"
    save_path = os.path.join(STUDENT_DB, cls_folder_name, stu_folder_name)
    os.makedirs(save_path, exist_ok=True)
    
    for file in files:
        with open(os.path.join(save_path, file.filename), "wb") as f:
            f.write(await file.read())
            
    session.add(Student(roll_number=roll, name=name, classroom_id=class_id, folder_path=save_path))
    session.commit()
    return RedirectResponse(f"/manage?class_id={class_id}", status_code=303)


@app.post("/process-class-photo")
async def process_photo(class_id: int = Form(...), file: UploadFile = File(...), prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    cls = session.get(ClassRoom, class_id)
    temp_path = "temp_class_photo.jpg"
    with open(temp_path, "wb") as f:
        f.write(await file.read())
        
    cls_folder = f"{cls.name}_{cls.batch}".replace(" ", "_")
    target_dir = os.path.join(STUDENT_DB, cls_folder)
    
    try:
        resp = requests.post(f"{GPU_URL}/process-class-photo", files={'file': open(temp_path, 'rb')}, data={'class_folder_path': target_dir})
        found_rolls = resp.json().get("found", [])
        
        today = datetime.now().strftime("%Y-%m-%d")
        for roll in found_rolls:
            stu = session.exec(select(Student).where(Student.classroom_id == class_id, Student.roll_number == roll)).first()
            if stu:
                session.add(Attendance(date=today, time="--", method="ClassPhoto", status="Present", student_id=stu.id, classroom_id=class_id))
        session.commit()
    except Exception as e:
        print(f"GPU Error: {e}")
        
    return RedirectResponse(f"/attendance-session?class_id={class_id}", status_code=303)

@app.post("/toggle-attendance")
async def toggle_attendance(class_id: int = Form(...), roll: str = Form(...), date_str: str = Form(None), session: Session = Depends(get_session)):
    stu = session.exec(select(Student).where(Student.classroom_id == class_id, Student.roll_number == roll)).first()
    if not stu: return {"status": "error"}
    
    target_date = date_str if date_str else datetime.now().strftime("%Y-%m-%d")
    existing = session.exec(select(Attendance).where(Attendance.student_id == stu.id, Attendance.date == target_date)).first()
    
    if existing:
        session.delete(existing)
        session.commit()
        return {"status": "Absent"}
    else:
        session.add(Attendance(date=target_date, time="--", method="Manual", status="Present", student_id=stu.id, classroom_id=class_id))
        session.commit()
        return {"status": "Present"}


@app.get("/api/live-attendance/{class_id}")
def get_live_attendance(class_id: int, date_str: str = None, session: Session = Depends(get_session)):
    target_date = date_str if date_str else datetime.now().strftime("%Y-%m-%d")
    recs = session.exec(select(Attendance).where(Attendance.classroom_id == class_id, Attendance.date == target_date)).all()
    students = session.exec(select(Student).where(Student.classroom_id == class_id)).all()
    
    present_ids = {r.student_id for r in recs}
    selfie_ids = {r.student_id for r in recs if r.method == "Selfie"}
    photo_ids = {r.student_id for r in recs if r.method == "ClassPhoto"}
    
    data = []
    for s in students:
        status, method, alert, color, is_present = "Absent", "-", "", "#c62828", False
        if s.id in present_ids:
            status, color, is_present = "Present", "#2e7d32", True
            rec = next(r for r in recs if r.student_id == s.id)
            method = rec.method
            
        if s.id in selfie_ids and s.id not in photo_ids: alert = "⚠ Not in group photo"
        if s.id in photo_ids and s.id not in selfie_ids: status, method, alert, color, is_present = "Present", "ClassPhoto", "⚠ No QR scan", "#2e7d32", True
            
        data.append({
            "roll": s.roll_number, "name": s.name,
            "status": status, "method": method, "alert": alert,
            "is_present": is_present
        })
    return data

@app.get("/api/calendar-data/{class_id}")
def get_calendar_data(class_id: int, session: Session = Depends(get_session)):
    dates = session.exec(select(Attendance.date).where(Attendance.classroom_id == class_id)).all()
    unique_dates = list(set(dates))
    return {"dates": unique_dates}


@app.get("/download-csv/{class_id}")
def download_csv(class_id: int, date_str: str = None, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    cls = session.get(ClassRoom, class_id)
    target_date = date_str if date_str else datetime.now().strftime("%Y-%m-%d")
    
    recs = session.exec(select(Attendance).where(Attendance.classroom_id == class_id, Attendance.date == target_date)).all()
    students = session.exec(select(Student).where(Student.classroom_id == class_id)).all()
    
    selfie_ids = {r.student_id for r in recs if r.method == "Selfie"}
    photo_ids = {r.student_id for r in recs if r.method == "ClassPhoto"}
    manual_ids = {r.student_id for r in recs if r.method == "Manual"}
    
    data = []
    for s in students:
        status, check = "Absent", "OK"
        if s.id in selfie_ids or s.id in photo_ids or s.id in manual_ids: status = "Present"
        if s.id in selfie_ids and s.id not in photo_ids: check = "SUSPECT (No Face in Photo)"
        data.append([s.roll_number, s.name, status, check])
        
    df = pd.DataFrame(data, columns=["Roll", "Name", "Status", "Verification"])
    
    output = io.StringIO()
    df.to_csv(output, index=False)
    output.seek(0)
    
    headers = {
        'Content-Disposition': f'attachment; filename="attendance_{cls.name}_{cls.batch}_{target_date}.csv"'
    }
    return StreamingResponse(output, media_type="text/csv", headers=headers)


@app.get("/download-all-csv/{class_id}")
def download_all_csv(class_id: int, prof: Professor = Depends(get_current_prof), session: Session = Depends(get_session)):
    cls = session.get(ClassRoom, class_id)
    
    # Get all unique dates
    dates_stmt = select(Attendance.date).where(Attendance.classroom_id == class_id).distinct()
    dates = session.exec(dates_stmt).all()
    dates.sort()
    
    students = session.exec(select(Student).where(Student.classroom_id == class_id)).all()
    
    data = []
    for s in students:
        row = {"Roll": s.roll_number, "Name": s.name}
        for d in dates:
            rec = session.exec(select(Attendance).where(Attendance.student_id == s.id, Attendance.date == d)).first()
            row[d] = "Present" if rec and rec.status == "Present" else "Absent"
        data.append(row)
        
    df = pd.DataFrame(data)
    
    output = io.StringIO()
    df.to_csv(output, index=False)
    output.seek(0)
    
    headers = {
        'Content-Disposition': f'attachment; filename="full_attendance_{cls.name}_{cls.batch}.csv"'
    }
    return StreamingResponse(output, media_type="text/csv", headers=headers)


@app.post("/verify-student-proxy")
async def verify_proxy(file: UploadFile = File(...), class_id: int = Form(...), roll_number: str = Form(...)):
    with Session(engine) as session:
        stu = session.exec(select(Student).where(Student.classroom_id == class_id, Student.roll_number == roll_number)).first()
        if not stu: return {"match": False, "error": "Student not found"}
        try:
            files = {'file': (file.filename, file.file, file.content_type)}
            resp = requests.post(f"{GPU_URL}/verify-selfie", files=files, data={'student_folder_path': stu.folder_path})
            if resp.json().get("match"):
                session.add(Attendance(date=datetime.now().strftime("%Y-%m-%d"), time=datetime.now().strftime("%H:%M"), method="Selfie", status="Present", student_id=stu.id, classroom_id=class_id))
                session.commit()
                return {"match": True}
        except:
            pass
        return {"match": False}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)