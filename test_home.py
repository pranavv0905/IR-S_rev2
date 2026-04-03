from sqlmodel import Session, create_engine, select
import sys
import traceback
from models import Professor, ClassRoom, Student, Attendance
from datetime import datetime

DATABASE_URL = f"sqlite:///./main_app.db"
engine = create_engine(DATABASE_URL)

try:
    with Session(engine) as session:
        prof = session.get(Professor, 1)
        print("Prof:", prof)
        if not prof:
            sys.exit(0)
            
        classes = prof.classes
        total_classes = len(classes)
        print("Total classes:", total_classes)
        total_students = sum([len(c.students) for c in classes])
        
        today_str = datetime.now().strftime("%Y-%m-%d")
        
        class_ids = [c.id for c in classes]
        print("Class ids:", class_ids)
        if class_ids:
            today_recs = session.exec(
                select(Attendance.student_id).where(Attendance.classroom_id.in_(class_ids), Attendance.date == today_str)
            ).all()
            present_today = len(set(today_recs))
            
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
            
        print("Success!")

except Exception as e:
    traceback.print_exc()
