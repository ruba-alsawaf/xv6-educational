#!/usr/bin/env python3
"""
fix_events_schema_once.py
==========================
سكربت لمرة واحدة فقط - شغّله وتطبيق الـQt **مسكّر تماماً** (مهم جداً، اقرأ
السبب أدناه)، ثم لا داعي لتشغيله مرة ثانية بعدها.

المشكلة يلي بيحلها:
  جدول events بقاعدة البيانات events.db لسا بالمخطط القديم جداً (أعمدة زي
  fs_event_type/inum/block/size/payload) وناقصو 4 أعمدة جديدة صار الكود
  يعتمد عليها: reason, scheduler, cpus, time_slice. عادةً xv6_system_service.py
  بيضيفهم أوتوماتيكياً أول ما يشتغل (ensure_schema)، بس هاض العملية
  (ALTER TABLE) بتحتاج قفل حصري على الجدول، وتطبيق الـQt (CoreEngineBackend)
  عم يستعلم نفس قاعدة البيانات باستمرار تقريباً بدون توقف - فما بيصير في أي
  لحظة "هادئة" كافية لإتمام الـALTER TABLE، فتضل عملية الإضافة عالقة/فاشلة
  بصمت لعدة دقائق بكل مرة تفتح فيها التطبيق، وهيك تبقى كل الأحداث الجديدة
  (csexport/إلخ) تفشل بالإدراج بجدول events لأن الأعمدة الأربعة مش موجودة.

  هاد السكربت بيعمل نفس الإضافة **لمرة وحيدة، وتطبيق الـQt مسكّر بالكامل**
  (يعني ولا اتصال ثاني مفتوح على events.db بنفس اللحظة) - فبتصير فورية
  ومضمونة 100%، وبعدها ما رح تحتاج تصير من جديد أبداً (لأن ensure_schema
  بيفحص أول إذا الأعمدة موجودة قبل ما يحاول يضيفها).

طريقة الاستخدام:
  1) سكّر تطبيق appxv6ui.exe بالكامل (تأكد إنه مو شغال إطلاقاً، من Task
     Manager إذا لزم الأمر).
  2) بـPowerShell:
       cd "C:\\Users\\rubaa\\Desktop\\XV6_System\\xv6-educational-main"
       .\\.venv\\Scripts\\python.exe fix_events_schema_once.py
  3) لازم تشوف رسالة "DONE - all 4 columns now present." بأقل من ثانية.
  4) افتح تطبيق appxv6ui.exe بشكل طبيعي بعدها.
"""

import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "events.db"

REQUIRED_COLUMNS = {
    "reason": "INTEGER",
    "scheduler": "TEXT",
    "cpus": "INTEGER",
    "time_slice": "INTEGER",
}


def _exec_with_retry(cur, sql, *, max_attempts=30, delay=0.5):
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            return cur.execute(sql)
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "locked" not in msg and "busy" not in msg:
                raise
            last_err = exc
            if attempt % 5 == 0:
                print(f"[retry {attempt}/{max_attempts}] database still busy, waiting for a free moment...")
            time.sleep(delay)
    raise last_err


def main():
    print(f"connecting to {DB_PATH} (timeout=30s - should be instant if the Qt app is really closed)...")
    con = sqlite3.connect(str(DB_PATH), timeout=30.0)
    con.execute("PRAGMA busy_timeout = 30000")
    cur = con.cursor()

    existing = {row[1] for row in cur.execute("PRAGMA table_info(events)").fetchall()}
    print("existing columns on 'events':", sorted(existing))

    added = []
    for col_name, col_type in REQUIRED_COLUMNS.items():
        if col_name not in existing:
            print(f"adding missing column '{col_name}' {col_type} ...")
            _exec_with_retry(cur, f"ALTER TABLE events ADD COLUMN {col_name} {col_type}")
            added.append(col_name)
        else:
            print(f"column '{col_name}' already present - skipping")

    con.commit()

    final_columns = {row[1] for row in cur.execute("PRAGMA table_info(events)").fetchall()}
    missing_after = set(REQUIRED_COLUMNS) - final_columns
    con.close()

    if missing_after:
        print(f"[FAILED] still missing after attempt: {sorted(missing_after)}")
        print("Make sure appxv6ui.exe is FULLY closed (check Task Manager) and try again.")
    else:
        print(f"DONE - all 4 columns now present. Added this run: {added or '(none needed)'}")


if __name__ == "__main__":
    main()
