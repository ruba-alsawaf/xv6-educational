#!/usr/bin/env python3
import json
import sqlite3
import sys
import time
import uuid
import re
from pathlib import Path

# مشكلة خطيرة كانت تسبب موت هذا السكربت فوراً في كل مرة يُشغَّل فيها من
# Xv6Controller (QProcess على Windows): طباعة الرموز التعبيرية (📡/✓/🛑) كانت
# تفشل بـ"UnicodeEncodeError: 'charmap' codec can't encode..." لأن مخرجات
# العملية الفرعية على Windows لا تستخدم UTF-8 افتراضياً بل ترميز الجهاز
# المحلي (عادة cp1252)، وهذا لا يدعم هذه الرموز. النتيجة: كان هذا السكربت
# ينهار عند أول سطر print تقريباً (قبل حتى فتح qemu.log)، فبيانات lock
# Monitor لم تكن تُحدَّث إطلاقاً طوال الجلسة. الحل: نفرض UTF-8 على المخرجات
# صراحة، مع errors="replace" كطبقة حماية إضافية ضد أي رمز غير متوقع مستقبلاً.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# محسوبة دائماً بالنسبة لمكان هذا الملف حتى تعمل بغض النظر عن مجلد العمل
# الحالي (CWD) أو الجهاز الذي يتم تشغيل السكربت عليه.
_BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = str(_BASE_DIR / "qemu.log")
DB_PATH = str(_BASE_DIR / "events.db")
SESSION_ID = str(uuid.uuid4())

def extract_json(line: str, marker: str) -> dict | None:
    """Extract JSON object from line starting with marker"""
    if marker not in line or '{' not in line:
        return None
    
    pos = line.find(marker)
    brace_start = line.find('{', pos)
    if brace_start == -1:
        return None
    
    depth = 0
    for i in range(brace_start, len(line)):
        if line[i] == '{': depth += 1
        elif line[i] == '}': 
            depth -= 1
            if depth == 0:
                try:
                    payload = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', line[brace_start:i+1])
                    return json.loads(payload)
                except:
                    return None
    return None

def ensure_schema(con: sqlite3.Connection) -> None:
    """Create database schema for locks if not exists"""
    con.execute("""CREATE TABLE IF NOT EXISTS lock_metrics(
        id INTEGER PRIMARY KEY AUTOINCREMENT, 
        session_id TEXT, 
        lock_name TEXT, 
        last_pid INTEGER, 
        proc_name TEXT, 
        cpu_id INTEGER, 
        last_hold_time INTEGER, 
        acq_count INTEGER, 
        contention INTEGER, 
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    
    con.execute("CREATE INDEX IF NOT EXISTS idx_lock_metrics_session ON lock_metrics(session_id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_lock_metrics_name ON lock_metrics(lock_name)")
    con.commit()

def insert_lock_info(cur: sqlite3.Cursor, event: dict) -> None:
    """Insert parsed lock JSON into database"""
    cur.execute("""INSERT INTO lock_metrics
    (session_id, lock_name, last_pid, proc_name, cpu_id, last_hold_time, acq_count, contention)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (
        SESSION_ID, 
        event.get("name", "unknown"),
        event.get("last_pid", -1),
        event.get("proc_name", ""),
        event.get("cpu_id", -1),
        event.get("last_hold_time", 0),
        event.get("acq_count", 0),
        event.get("contention", 0)
    ))

def wait_for_log_file(path: Path) -> None:
    while not path.exists():
        print(f"[WAIT] Waiting for {path} to appear...")
        time.sleep(1)

def main():
    # ملاحظة مهمة: هذا السكربت لم يعد يشغّل QEMU بنفسه. نظام xv6 الوحيد
    # يُشغَّل الآن من مكان واحد فقط (Xv6Controller في تطبيق الـQt، أو
    # run_xv6_monitor.py عند التشغيل اليدوي)، وهذا السكربت يكتفي بمتابعة نفس
    # ملف qemu.log المشترك وتحويل أسطر LOCK_EV إلى قاعدة البيانات. تشغيل
    # "make qemu" من هنا أيضاً كان يفتح نسخة xv6 ثانية منفصلة ويكتب على نفس
    # ملف qemu.log في نفس الوقت، فيتعارض مع أي نسخة أخرى شغّالة أصلاً.
    wait_for_log_file(Path(LOG_PATH))

    con = sqlite3.connect(DB_PATH, timeout=30.0, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    cur = con.cursor()
    ensure_schema(con)

    last_pos = 0
    lock_count = 0

    print("[LOCK] Listening for LOCK_EV data...")
    try:
        while True:
            try:
                with open(LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(last_pos)
                    for line in f:
                        # البحث عن كلمة LOCK_EV التي أضفناها بدالة الطباعة بالكيرنل
                        lock_event = extract_json(line, "LOCK_EV")
                        if lock_event:
                            insert_lock_info(cur, lock_event)
                            lock_count += 1

                    last_pos = f.tell()

                    if lock_count > 0:
                        con.commit()
                        print(f"[OK] Saved: {lock_count} new lock records to Database")
                        lock_count = 0
            except IOError:
                pass

            time.sleep(1) # تحقق من الملف كل ثانية

    except KeyboardInterrupt:
        print("\n[STOP] Stopping... saving database.")
        con.commit()
        con.close()

if __name__ == "__main__":
    main()
