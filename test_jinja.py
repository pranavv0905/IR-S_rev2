from fastapi.templating import Jinja2Templates
from sqlmodel import Session, create_engine
from models import Professor, ClassRoom, Student, Attendance
from datetime import datetime
import traceback

templates = Jinja2Templates(directory="templates")
DATABASE_URL = f"sqlite:///./main_app.db"
engine = create_engine(DATABASE_URL)

try:
    with Session(engine) as session:
        prof = session.get(Professor, 1)
        classes = prof.classes
        total_classes = len(classes)
        total_students = sum([len(c.students) for c in classes])
        today_str = datetime.now().strftime("%Y-%m-%d")
        class_ids = [c.id for c in classes]
        present_today = 0
        recent_sessions = []
        
        class DummyRequest:
            url = type('obj', (object,), {'hostname': 'localhost'})()
            
        context={
            "request": DummyRequest(),
            "prof": prof, "classes": classes,
            "total_classes": total_classes,
            "total_students": total_students,
            "present_today": present_today,
            "recent_sessions": recent_sessions,
            "active_page": "home"
        }
        
        # Render
        res = templates.get_template("home.html").render(context)
        print("Render Success!")
        
except Exception as e:
    traceback.print_exc()
