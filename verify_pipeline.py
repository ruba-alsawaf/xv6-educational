#!/usr/bin/env python3
"""
verify_pipeline.py
===================
أداة فحص مباشرة ومستقلة تماماً عن الواجهة (QML/C++) للجواب على سؤال واحد
بدقة: "هل قاعدة البيانات (events.db) لسا عم تتحدث فعلياً الآن، أم توقفت؟"

بدل التخمين من شكل السجل بتطبيق الـQt (يلي فيه فوضى بصرية بسبب طباعة حرف-حرف)،
هذا السكربت يفتح events.db مباشرة (بوضع immutable=1 - قراءة فقط، ما بيتعارض
أبداً مع أي اتصال آخر مفتوح عليها من xv6_system_service.py أو تطبيق الـQt)
ويطبع "عمر" آخر صف بكل جدول - أي كم ثانية مرّت منذ آخر إدخال فعلي فيه.

طريقة الاستخدام:
    شغّل التطبيق (appxv6ui.exe) وافتح أي صفحة، وبعدها بأي وقت شغّل:
        .\\.venv\\Scripts\\python.exe verify_pipeline.py

كيف تقرأ النتيجة:
  - "عمر" قريب من 0-5 ثوانٍ ⇒ هذا الجدول يتحدث الآن فعلاً بشكل صحي. لو
    الواجهة رغم ذلك ما عم تعرض شي جديد، فالمشكلة مش بخدمة بايثون ولا بقاعدة
    البيانات - المشكلة بمنطق العرض بالواجهة نفسها (QML/dbmanager.cpp/
    CoreEngineBackend.cpp).
  - "عمر" كبير (دقائق/ساعات) أو ما بيتغيّر لو شغّلت السكربت مرتين بفرق ٥
    ثوانٍ ⇒ هذا الجدول توقف عن التحديث فعلياً - المشكلة قبل الواجهة، بخدمة
    بايثون (xv6_system_service.py) أو بالبرنامج المصدر بـxv6 نفسه (cpuinfo/
    memcat/lockinfo/fsexport/csexport).

شغّله مرتين بفرق كم ثانية وقارن: لو "آخر id" زاد و"العمر" رجع لقيمة صغيرة من
جديد بكل مرة ⇒ صحي 100%. لو "آخر id" ثابت مهما انتظرت ⇒ فعلاً متوقف.
"""

import sqlite3
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "events.db"
LOG_PATH = BASE_DIR / "qemu.log"

# (اسم الجدول, عمود التاريخ إذا موجود, وصف مختصر لمصدره)
TABLES = [
    ("events", "timestamp" if False else None, "fsexport/csexport/cpuinfo (ملخص FS/ON_CPU)"),
    ("fs_events", "timestamp", "fsexport + أحداث الكيرنل الخام (BCACHE/INODE/LOG)"),
    ("cpu_metrics", "timestamp", "cpuinfo (تُستعملها CpuSchedulingPage.qml)"),
    ("proc_stats", "timestamp", "cpuinfo (إحصائيات العمليات)"),
    ("lock_metrics", "timestamp", "lockinfo (تُستعملها LockMonitorPage.qml)"),
    ("mem_events", "timestamp", "memcat (تُستعملها MemoryManagementPage.qml)"),
]


def fmt_age(seconds):
    if seconds is None:
        return "-"
    if seconds < 60:
        return f"{seconds:.1f} ثانية"
    if seconds < 3600:
        return f"{seconds/60:.1f} دقيقة"
    return f"{seconds/3600:.1f} ساعة"


def main():
    print(f"=== فحص لحظة: {time.strftime('%Y-%m-%d %H:%M:%S (%Z)')} ===")

    if not DB_PATH.exists():
        print(f"[!] events.db غير موجود: {DB_PATH}")
        return

    if LOG_PATH.exists():
        age_log = time.time() - LOG_PATH.stat().st_mtime
        print(f"qemu.log آخر تعديل: منذ {fmt_age(age_log)}")
    else:
        print("[!] qemu.log غير موجود (xv6 شغّال؟)")

    print()
    con = sqlite3.connect(f"file:{DB_PATH}?immutable=1", uri=True)
    cur = con.cursor()
    now_utc = time.time()  # CURRENT_TIMESTAMP بـsqlite هو UTC دائماً

    for table, ts_col, source in TABLES:
        try:
            row = cur.execute(f"SELECT COUNT(*), MAX(id) FROM {table}").fetchone()
            total, last_id = row
        except sqlite3.Error as e:
            print(f"{table:15s} [!] خطأ بالقراءة: {e}")
            continue

        if not total:
            print(f"{table:15s} فاضي كلياً (لا يوجد ولا صف واحد) - المصدر: {source}")
            continue

        age_str = "-"
        if ts_col:
            trow = cur.execute(f"SELECT {ts_col} FROM {table} ORDER BY id DESC LIMIT 1").fetchone()
            if trow and trow[0]:
                try:
                    last_ts = time.mktime(time.strptime(trow[0][:19], "%Y-%m-%d %H:%M:%S")) - time.timezone
                    # trow[0] بصيغة UTC (CURRENT_TIMESTAMP) - نحسب الفرق مقابل UTC الآن
                    age_str = fmt_age(now_utc - last_ts)
                except Exception:
                    age_str = f"(خام: {trow[0]})"

        print(f"{table:15s} صفوف={total:<7} آخر id={last_id:<7} عمر آخر صف={age_str:<12} [{source}]")

    print()
    print("تلميح: شغّل هذا السكربت مرتين بفرق 5-10 ثوانٍ. لو 'آخر id' زاد بين")
    print("المرتين والعمر رجع صغير ⇒ الجدول يتحدث بشكل صحي الآن. لو 'آخر id'")
    print("ثابت بالمرتين ⇒ هذا الجدول متوقف فعلياً عن الاستقبال.")


if __name__ == "__main__":
    main()
