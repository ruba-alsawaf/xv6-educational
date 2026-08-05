#!/usr/bin/env python3
"""
xv6_system_service.py  (إعادة بناء كاملة - راجع الخطوات أدناه)
======================
هذا هو "الملف الجديد" الذي طلبه المستخدم، الذي يشتغل وحده فور فتح واجهة الـQt
(Xv6Controller.cpp يشغّله تلقائياً - لا حاجة لأي تعديل C++ إضافي). الملفات
الأربعة القديمة (ingest_from_stream.py، run_lockinfo_periodic.py،
run_cpuinfo_periodic.py، run_memcat_periodic.py) **لا تُلمس إطلاقاً** ولا
تُشغَّل من هذا الملف - بقيت كما هي كمرجع/احتياط فقط.

خطوات التشغيل بالترتيب الفعلي (كل خطوة تطبع سطراً باسمها بالضبط - "[STEP n]" -
حتى لو صار خطأ بأي مكان، آخر سطر مطبوع بالسجل يخبرك بالضبط أي خطوة وصلها
قبل التوقف):

  [STEP 1] تشغيل نظام xv6 عبر الأمر الحرفي:
               make qemu | tee qemu.log
           بالضبط متل ما اختبره المستخدم يدوياً ونجح. "tee" (أمر يونيكس
           قياسي وموثوق جداً) هو المسؤول الوحيد عن كتابة qemu.log - نحن
           كبايثون لا نكتب هذا الملف إطلاقاً، فقط نقرأه لاحقاً. هذا يلغي
           باگ سابق كان يمكن يصير فيه انقسام بروبمت الكونسول "$ " بين قراءتين
           منفصلتين من أنبوب بايثون (كنا نكتب اللوغ يدوياً وقتها).

  [STEP 2] ينتظر ظهور بروبمت الكونسول "$ " داخل محتوى qemu.log (يعني xv6
           قد أقلع وجاهز يستقبل أوامر). طالما ما ظهر، ما نرسل أي تعليمة حتى
           لو كانت واجهة مفتوحة (إرسالها قبل الجهوزية بيروح بالفراغ).

  [STEP 3] بالتوازي (وبدون ما توقف الخطوة 1/2 أبداً): يتصل بـevents.db،
           يفعّل WAL إن أمكن، ويجهّز/يرحّل كل الجداول. أي مشكلة هون (قفل من
           تطبيق الـQt، أو حتى خطأ قرص) ما توقف تشغيل xv6 - فقط تُعاد المحاولة
           كل 3 ثوانٍ بالخلفية.

  [STEP 4] حلقة دائمة كل 0.3 ثانية:
             - تقرأ current_page.txt (يكتبه Xv6Controller.cpp عند فتح/إغلاق
               أي من الصفحات الأربع) وترسل/توقف التعليمة المرتبطة
               (csexport/memcat/fsexport/lockinfo) عبر stdin لعملية
               "make qemu | tee".
             - تقرأ فقط البايتات الجديدة المضافة لـqemu.log منذ آخر قراءة
               (نفس فكرة "tail -f")، وتحوّل كل سطر جديد لصفوف بجداول
               events.db.

  الواجهات (QML) تستمر تستعلم events.db دورياً كالمعتاد (لا تغيير هناك) -
  فتظهر البيانات محدّثة تلقائياً بمجرد ما تُخزَّن.

  [STEP 5 - إضافة بعد فحص مباشر لقاعدة البيانات] الكتابة الفعلية بقاعدة
           البيانات (dispatch_line لكل سطر) انتقلت لـthread ثالث مستقل
           ("db-writer") يقرأ من طابور داخلي (LINE_QUEUE) تعبّئه حلقة STEP 4
           فقط - لا تكتب بنفسها إطلاقاً. السبب: تحقّقت مباشرة من events.db
           ووجدت آخر صف مُدخل بعمر ساعات رغم أن qemu.log كان فيه بيانات طازة
           باستمرار - يعني كل عمليات الإدخال كانت تصطدم بـ"database is locked"
           (تطبيق الـQt يستعلم كل 100-300ms، وWAL غير مفعّل) وتُسقط بصمت بدون
           إعادة محاولة حقيقية. الآن كل إدخال يُعاد محاولته تلقائياً عند القفل
           (RetryCursor)، وحتى لو تأخرت الكتابة ثوانٍ بلحظة تزاحم شديد، هذا لا
           يؤخر أبداً قراءة qemu.log ولا إرسال تعليمة الصفحة المفتوحة.
"""

import json
import platform
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

# طبقة حماية: نفس مشكلة UnicodeEncodeError التي أصابت السكربتات القديمة على
# Windows (مخرجات القرص الفرعي على Windows تستخدم cp1252 افتراضياً لا UTF-8).
#
# طبقة حماية ثانية أهم: لما يشغّل QProcess هذا السكربت، مخرجات stdout ما
# عادت متصلة بطرفية (tty) - فبايثون يحوّلها تلقائياً لـ"block buffering"
# بدل "line buffering"، يعني كل print() يضل بذاكرة داخلية ولا يوصل لأي مكان
# (لا لملف ولا لواجهة Qt) لحد ما يمتلئ البفر أو تنتهي العملية! هذا بالضبط
# سبب "ما في ولا سطر ظهر إطلاقاً حتى ونحن ننتظر" - السكربت ممكن يكون شغّال
# فعلاً (أو عالق بإعادة محاولة) لكن ما في أي دليل مرئي على ذلك. نفرض
# line_buffering=True هنا كطبقة حماية، والأهم أن Xv6Controller.cpp يشغّل
# بايثون بخيار "-u" (unbuffered) صراحة - هذا الأخير هو الضمان الحقيقي لأنه
# يفرض عدم التخزين المؤقت من مستوى المفسّر نفسه بغض النظر عن أي كود هنا.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

# ---------------------------------------------------------------------------
# المسارات - محسوبة دائماً بالنسبة لمكان هذا الملف، فتعمل تلقائياً على أي
# جهاز/مسار جديد بدون أي تعديل يدوي.
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = BASE_DIR / "qemu.log"
DB_PATH = BASE_DIR / "events.db"
STATE_FILE = BASE_DIR / "current_page.txt"

# اسم ملف QML -> التعليمة المرتبطة فيه. نفس الربط المطلوب أصلاً.

# ملاحظة مهمة جداً (اكتُشفت لاحقاً بعد فحص QML/dbmanager.cpp مباشرة):
# CpuSchedulingPage.qml أصلاً **لا يستعلم جدول events إطلاقاً** - كل بياناته
# (dbManager.getLatestCpuMetrics/getTimelineMetrics/getAverageCpuUsage/
# getProcessStatesCount) تُقرأ حصراً من جدولي cpu_metrics/proc_stats، وهذان
# الجدولان لا يُملآن إلا ببرنامج "cpuinfo" (انظر user/cpuinfo.c: يطبع
# "CPU {...}" التي يلتقطها dispatch_line -> insert_cpu_info/
# insert_proc_stats_from_cpu). أما "csexport" فيكتب فقط لجدول events (أحداث
# ON_CPU الخام لتبديل السياق) الذي **لا تعرضه هذه الصفحة إطلاقاً**. هذا كان
# سبب عدم تحديث صفحة CPU Scheduling رغم أن كل شيء آخر بالخط كان يعمل صح.
PAGE_COMMANDS = {
    "CpuSchedulingPage.qml": "cpuinfo",
    "MemoryManagementPage.qml": "memcat",
    "FileSystem.qml": "fsexport",
    "LockMonitorPage.qml": "lockinfo",
}

RESEND_INTERVAL = 3.0      # كل كم ثانية نعيد إرسال تعليمة الصفحة المفتوحة
PAGE_POLL_INTERVAL = 1.0   # كل كم ثانية نقرأ current_page.txt
MAX_RESTART_ATTEMPTS = 10  # حد أقصى لمحاولات إعادة تشغيل QEMU عند انهياره
STOP = threading.Event()


# ---------------------------------------------------------------------------
# تشغيل QEMU (عبر WSL على ويندوز، أو مباشرة إذا كان السكربت نفسه شغّال جوا
# لينكس/WSL أصلاً) - نفس منطق Xv6Controller::toWslPath سابقاً.
# ---------------------------------------------------------------------------
def to_wsl_path(windows_path: str) -> str:
    p = windows_path.replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        rest = p[2:]
        return f"/mnt/{drive}{rest}"
    return p


def build_launch_command():
    """يرجع (argv, shell_description) لتشغيل حرفياً: make qemu | tee qemu.log
    (هذا بالضبط الأمر الذي طلبه المستخدم واختبره يدوياً بنجاح - لا نعيد
    اختراع آلية كتابة اللوغ ببايثون، "tee" يتكفل بذلك بشكل موثوق)."""
    if platform.system() == "Windows":
        wsl_dir = to_wsl_path(str(BASE_DIR))
        inner = f"cd '{wsl_dir}' && make qemu | tee qemu.log"
        return ["wsl.exe", "bash", "-lc", inner], inner
    else:
        # السكربت نفسه شغّال جوا بيئة لينكس/WSL - نشغّل نفس الخط مباشرة
        inner = f"cd '{BASE_DIR}' && make qemu | tee qemu.log"
        return ["bash", "-lc", inner], inner


class LogTailer:
    """يقرأ qemu.log تدريجياً من حيث توقف آخر مرة (بنفس فكرة 'tail -f') -
    مستقل تماماً عن كيفية كتابة الملف. الآن "tee" (وليس بايثون) هو من يكتب
    qemu.log مباشرة كجزء من خط الأنابيب make qemu | tee qemu.log، فهذا الصف
    وظيفته الوحيدة "القراءة" - لا علاقة له بالكتابة إطلاقاً."""

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0

    def reset(self):
        """يُستدعى مع كل إقلاع جديد لـxv6 (tee يفرّغ qemu.log تلقائياً وقتها
        لأنه بدون -a)، حتى لا نحاول القراءة من مواضع تخص جلسة سابقة منتهية."""
        self.offset = 0

    def read_new(self) -> bytes:
        try:
            if not self.path.exists():
                return b""
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
                self.offset = f.tell()
                return data
        except Exception:
            return b""


class Xv6Process:
    """يدير عملية 'make qemu | tee qemu.log' الواحدة: تشغيل عبر WSL/bash،
    إرسال أوامر لها عبر stdin (تصل فعلياً لـmake qemu ثم QEMU ثم صدفة xv6
    الداخلية - خط الأنابيب لا يغيّر تمرير stdin، فقط يعيد توجيه stdout)،
    وإعادة تشغيل تلقائي عند الانهيار.

    مهم جداً: هذا الصف لم يعد يكتب qemu.log بنفسه إطلاقاً (خلافاً للنسخة
    السابقة). "tee" يكتبه، ونحن (عبر LogTailer بمكان آخر) نقرأه فقط لاحقاً.
    هذا يزيل فئة كاملة من الأخطاء المحتملة المرتبطة بتقطّع البايتات بين
    قراءتين متتاليتين من أنبوب بايثون."""

    def __init__(self):
        self.proc = None
        self.session_id = None
        self.booted = False
        self.restart_attempts = 0
        self.stop_requested = False
        self._debug_thread = None

    def start(self):
        argv, desc = build_launch_command()
        print(f"[STEP 1] launching xv6: {desc}")

        # كل إقلاع جديد (أول مرة أو بعد انهيار) يحصل بجلسة seq/tick جديدة من
        # صفر بالكيرنل، فنولّد session_id جديد ليتوافق مع قيد UNIQUE(session_id, seq)
        # بجدول events (نفس الإصلاح السابق).
        self.session_id = str(uuid.uuid4())
        self.booted = False

        self.proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
            cwd=str(BASE_DIR),
        )

        # Thread تفريغ فقط: يجب قراءة stdout باستمرار وإلا يمتلئ أنبوب
        # النظام (عادة 64KB) فيعلّق "tee"/QEMU نفسه عند الكتابة! لا نستخدم
        # محتوى هذا الأنبوب لأي تحليل أو كتابة لوغ - فقط نمرره لمخرجاتنا نحن
        # (stdout) ليبقى مرئياً مباشرة بـ"Application Output" بتطبيق الـQt
        # للمراقبة الحية، بينما المصدر الحقيقي للأحداث المخزَّنة بقاعدة
        # البيانات هو ملف qemu.log نفسه (عبر LogTailer، مستقل تماماً).
        self._debug_thread = threading.Thread(target=self._drain_stdout, daemon=True)
        self._debug_thread.start()

    def _drain_stdout(self):
        try:
            while True:
                chunk = self.proc.stdout.read(4096)
                if not chunk:
                    break
                try:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.flush()
                except Exception:
                    pass
        except Exception:
            pass

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def send_command(self, cmd: str):
        if not self.is_running():
            print(f"[SERVICE] xv6 not running, command dropped: {cmd}")
            return
        try:
            self.proc.stdin.write((cmd + "\n").encode("utf-8", errors="replace"))
            self.proc.stdin.flush()
        except Exception as e:
            print("[SERVICE] failed to write command:", e)

    def stop(self):
        self.stop_requested = True
        if self.proc is not None:
            try:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    self.proc.kill()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# قراءة/استخراج JSON من الأسطر - نفس منطق السكربتات الأربعة القديمة.
# ---------------------------------------------------------------------------
def clean_payload(payload: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", "", payload)


def extract_event_payloads(line: str) -> list:
    """يستخرج كل الكائنات {...} من سطر واحد (لأحداث csexport/fsexport)."""
    found = []
    depth = 0
    start = -1
    for i, ch in enumerate(line):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start != -1:
                found.append(line[start:i + 1])
                start = -1
    return found


def extract_marked_json(line: str, marker: str):
    """يستخرج أول كائن JSON بعد ظهور marker بسطر واحد (لـLOCK_EV/CPU)."""
    if marker not in line or "{" not in line:
        return None
    pos = line.find(marker)
    brace_start = line.find("{", pos)
    if brace_start == -1:
        return None
    depth = 0
    for i in range(brace_start, len(line)):
        if line[i] == "{":
            depth += 1
        elif line[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    payload = clean_payload(line[brace_start:i + 1])
                    return json.loads(payload)
                except Exception:
                    return None
    return None


MEMCAT_RE = re.compile(
    r"#\d+\s+seq=(?P<seq>\d+)\s+tick=(?P<tick>\d+)\s+cpu=(?P<cpu>-?\d+)\s+pid=(?P<pid>-?\d+)"
    r"\s+type=(?P<type>\S+)\s+src=(?P<src>\S+)\s+va=(?P<va>[\da-fA-Fx]+)\s+pa=(?P<pa>[\da-fA-Fx]+)"
    r"\s+perm=(?P<perm>[^\s]*)\s+kind=(?P<kind>\S+)\s+name=(?P<name>\S+)\s+old=(?P<old>[\da-fA-Fx]+)\s+new=(?P<new>[\da-fA-Fx]+)"
)


def parse_int(value):
    try:
        return int(value, 0)
    except (ValueError, TypeError):
        return None


def parse_mem_event(line: str):
    m = MEMCAT_RE.search(line)
    if not m:
        return None
    return {
        "seq": int(m.group("seq")), "tick": int(m.group("tick")),
        "cpu": int(m.group("cpu")), "pid": int(m.group("pid")),
        "type": m.group("type"), "src": m.group("src"),
        "va": parse_int(m.group("va")) or 0, "pa": parse_int(m.group("pa")) or 0,
        "perm": m.group("perm") or None, "kind": m.group("kind"), "name": m.group("name"),
        "old": parse_int(m.group("old")) or 0, "new": parse_int(m.group("new")) or 0,
    }


# ---------------------------------------------------------------------------
# قاعدة البيانات: إنشاء/ترحيل الجداول (نفس منطق السكربتات القديمة الأربعة
# مجموعاً بمكان واحد)، مع حماية إعادة المحاولة عند "database is locked" (لأن
# تطبيق الـQt يبقي اتصاله مفتوحاً باستمرار على نفس الملف).
#
# ملاحظة مهمة جداً: أول نسخة من هذا الملف كانت تعيد محاولة ensure_schema()
# بأكملها من الصفر عند أي قفل - يعني لو نجحت أول 10 جمل CREATE TABLE ثم
# اصطدمت الجملة الحادية عشرة بقفل، كانت تُعاد كل الجمل العشر الناجحة من جديد
# بالمحاولة التالية (بطيء جداً وغير ضروري، ويزيد فرص الاصطدام بقفل آخر أثناء
# إعادة تنفيذها). الحل: كل جملة DDL منفردة الآن تُعاد محاولتها بمفردها فقط
# (عبر _exec_retry)، فتقدّم ensure_schema يتراكم بثبات ولا يضيع أي عمل ناجح.
# ---------------------------------------------------------------------------
def _exec_retry(cur, sql, params=None, max_attempts=200, delay=0.1):
    """ينفّذ جملة SQL واحدة، ويعيد المحاولة لهذه الجملة فقط عند تصادم قفل
    عابر مع اتصال الـQt المفتوح باستمرار على نفس events.db."""
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            if params is not None:
                return cur.execute(sql, params)
            return cur.execute(sql)
        except sqlite3.OperationalError as e:
            msg = str(e).lower()
            if "locked" in msg or "busy" in msg:
                last_err = e
                if attempt % 20 == 0:  # لا نُغرق السجل - نطبع كل 20 محاولة فقط (~2 ثانية)
                    print(f"[MIGRATE] still waiting for a free moment to update schema (attempt {attempt})...")
                time.sleep(delay)
                continue
            raise
    raise last_err


# ---------------------------------------------------------------------------
# اكتُشف بفحص مباشر لقاعدة البيانات (events.db) بعد تصحيح انهيار cpuinfo:
# qemu.log كان فيه بيانات fs_events طازة تماماً (seq يزيد لحظة الفحص) لكن آخر
# صف فعلي بجدول fs_events بقاعدة البيانات كان عمره **ساعات** - يعني الإدخال
# توقف تماماً بصمت لساعات رغم أن xv6 يولّد بيانات صحيحة 100% باستمرار.
#
# السبب: كل دوال handle_fs_event/handle_scheduling_event/insert_lock_info/
# insert_cpu_info/insert_proc_stats_from_cpu/insert_mem_event أدناه كانت
# تستخدم cur.execute(...) العادي مباشرة - وهذا له فقط الحماية الداخلية لـ
# sqlite نفسها (معامل timeout=0.3 بـsqlite3.connect، أي 300 مللي ثانية إعادة
# محاولة صامتة بمستوى C قبل رفع استثناء)، بدون أي إعادة محاولة إضافية من
# جانبنا. ولأن journal_mode بقي "delete" (WAL فشل تفعيله - انظر _ensure_db_once)،
# كل كتابة تحجب كل قراءة والعكس، وتطبيق الـQt نفسه يستعلم قاعدة البيانات كل
# 100-300 مللي ثانية (أزمنة refreshData/refreshTimeline بالسجلات). فكانت نسبة
# كبيرة من عمليات INSERT تصطدم بـ"database is locked"، وdispatch_line كانت
# فقط تطبع [DB-ERROR] وتنتقل للسطر التالي - **تُسقط الحدث للأبد** بدون أي
# إعادة محاولة حقيقية.
#
# الحل: RetryCursor يغلّف الـcursor الحقيقي ويعيد توجيه execute() فقط عبر
# _exec_retry (نفس دالة إعادة المحاولة المستخدمة أصلاً لجمل DDL) - بدون تعديل
# ولا سطر واحد بمنطق handle_fs_event وبقية الدوال، لأنها تستدعي cur.execute(...)
# بشكل عادي تماماً وما محتاجة تعرف أنها الآن تُعاد محاولتها عند القفل.
class RetryCursor:
    def __init__(self, cur, max_attempts=100, delay=0.05):
        self._cur = cur
        self._max_attempts = max_attempts
        self._delay = delay

    def execute(self, sql, params=None):
        if params is not None:
            return _exec_retry(self._cur, sql, params, max_attempts=self._max_attempts, delay=self._delay)
        return _exec_retry(self._cur, sql, max_attempts=self._max_attempts, delay=self._delay)

    def __getattr__(self, name):
        return getattr(self._cur, name)


# طابور بين حلقة التحكم الرئيسية (تقرأ qemu.log وترسل التعليمات) وthread
# منفصل تماماً مسؤول فقط عن الكتابة بقاعدة البيانات. هذا يفصل مصيرياً "قراءة
# اللوغ وإرسال الأوامر" (يجب أن يبقى فورياً دوماً) عن "الكتابة بقاعدة البيانات"
# (ممكن تتأخر ثوانٍ بسبب إعادة المحاولة أعلاه بدون أي أثر على الباقي) - نفس
# مبدأ فصل STEP 3 (إعداد قاعدة البيانات) عن STEP 1/2/4 المطبّق أصلاً أعلاه،
# مُطبّق الآن أيضاً على كل إدخال بيانات مستمر طوال عمر الخدمة، لا فقط الإعداد
# مرة واحدة بالبداية.
LINE_QUEUE: "queue.Queue" = queue.Queue()


def _ensure_columns(cur, table, columns):
    row = _exec_retry(cur, "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if row is None:
        return
    existing = {r[1] for r in _exec_retry(cur, f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_type in columns.items():
        if col_name not in existing:
            print(f"[MIGRATE] adding missing column '{col_name}' to '{table}'")
            _exec_retry(cur, f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")


def _migrate_global_unique_seq(cur, table, create_columns_sql, insertable_columns):
    row = _exec_retry(cur, "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if row is None or row[0] is None:
        return
    sql = row[0]
    if "UNIQUE(session_id, seq)" in sql or "UNIQUE (session_id, seq)" in sql:
        return
    if "seq INTEGER UNIQUE" not in sql and "seq INTEGER  UNIQUE" not in sql:
        return
    print(f"[MIGRATE] fixing global UNIQUE(seq) on '{table}' -> UNIQUE(session_id, seq)")
    old_table = f"{table}_old_migrate"
    _exec_retry(cur, f"ALTER TABLE {table} RENAME TO {old_table}")
    _exec_retry(cur, f"CREATE TABLE {table}({create_columns_sql})")
    _exec_retry(cur, f"INSERT INTO {table} ({insertable_columns}) SELECT {insertable_columns} FROM {old_table}")
    _exec_retry(cur, f"DROP TABLE {old_table}")


def ensure_schema(cur):
    _ensure_columns(cur, "events", {
        "reason": "INTEGER", "scheduler": "TEXT", "cpus": "INTEGER", "time_slice": "INTEGER",
    })
    _migrate_global_unique_seq(
        cur, "events",
        """
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL, seq INTEGER, tick INTEGER, cpu INTEGER, pid INTEGER,
        name TEXT, state INTEGER, type TEXT NOT NULL, reason INTEGER, scheduler TEXT,
        cpus INTEGER, time_slice INTEGER, UNIQUE(session_id, seq)
        """,
        "session_id, seq, tick, cpu, pid, name, state, type, reason, scheduler, cpus, time_slice",
    )

    _exec_retry(cur, """
    CREATE TABLE IF NOT EXISTS events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, seq INTEGER,
        tick INTEGER, cpu INTEGER, pid INTEGER, name TEXT, state INTEGER, type TEXT NOT NULL,
        reason INTEGER, scheduler TEXT, cpus INTEGER, time_slice INTEGER,
        UNIQUE(session_id, seq)
    )""")

    _exec_retry(cur, """
    CREATE TABLE IF NOT EXISTS fs_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, seq INTEGER, session_id TEXT NOT NULL,
        tick INTEGER, pid INTEGER, layer TEXT, op_name TEXT,
        buf_id INTEGER, blockno INTEGER, ref INTEGER, old_ref INTEGER, valid INTEGER, old_valid INTEGER,
        log_n INTEGER, old_log_n INTEGER, outstanding INTEGER, old_outstanding INTEGER,
        committing INTEGER, old_committing INTEGER,
        inum INTEGER, inode_type INTEGER, old_inode_type INTEGER, inode_size INTEGER, old_inode_size INTEGER,
        locked INTEGER, old_locked INTEGER,
        syscall TEXT, cwd TEXT, fd INTEGER, file_type TEXT, path TEXT, elem TEXT,
        parent_inum INTEGER, target_inum INTEGER, offset INTEGER,
        file_ref INTEGER, old_file_ref INTEGER, file_off INTEGER, old_file_off INTEGER,
        readable INTEGER, writable INTEGER, details TEXT,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP, file_object_id INTEGER, open_mode INTEGER
    )""")

    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS buffer_cache_state(
        buf_id INTEGER PRIMARY KEY, blockno INTEGER, refcnt INTEGER, is_valid INTEGER,
        is_dirty INTEGER, is_busy INTEGER, last_update_tick INTEGER
    )""")
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS inode_state(
        inum INTEGER PRIMARY KEY, refcnt INTEGER, is_valid INTEGER, inode_type INTEGER,
        inode_size INTEGER, is_locked INTEGER, last_update_tick INTEGER
    )""")
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS log_state(
        id INTEGER PRIMARY KEY CHECK(id=1), log_n INTEGER, outstanding INTEGER,
        committing INTEGER, last_update_tick INTEGER
    )""")
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS process_fd_state(
        pid INTEGER, fd_number INTEGER, file_type TEXT, path TEXT, inum INTEGER,
        file_off INTEGER, readable INTEGER, writable INTEGER, file_ref INTEGER,
        file_object_id INTEGER, last_update_tick INTEGER, PRIMARY KEY(pid, fd_number)
    )""")
    _ensure_columns(cur, "process_fd_state", {"file_object_id": "INTEGER"})

    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS directory_state(
        parent_inum INTEGER, child_inum INTEGER, name TEXT, path TEXT, inode_type INTEGER,
        last_update_tick INTEGER, PRIMARY KEY(parent_inum, name)
    )""")
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS file_objects_state(
        object_id INTEGER PRIMARY KEY, refcnt INTEGER, file_off INTEGER, inum INTEGER,
        inode_type INTEGER, readable INTEGER, writable INTEGER, path TEXT, last_update_tick INTEGER
    )""")

    for i in range(30):
        _exec_retry(cur, """INSERT OR IGNORE INTO buffer_cache_state
            (buf_id, blockno, refcnt, is_valid, is_dirty, is_busy, last_update_tick)
            VALUES (?, -1, 0, 0, 0, 0, 0)""", (i,))

    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_fs_tick ON fs_events(tick)")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_sched_tick ON events(tick)")

    # lock_metrics (من run_lockinfo_periodic.py سابقاً)
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS lock_metrics(
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, lock_name TEXT,
        last_pid INTEGER, proc_name TEXT, cpu_id INTEGER, last_hold_time INTEGER,
        acq_count INTEGER, contention INTEGER, timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_lock_metrics_session ON lock_metrics(session_id)")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_lock_metrics_name ON lock_metrics(lock_name)")

    # cpu_metrics / proc_stats (من run_cpuinfo_periodic.py سابقاً)
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS cpu_metrics(
        id INTEGER PRIMARY KEY, session_id TEXT, cpu_id TEXT, active INTEGER,
        current_pid INTEGER, proc_name TEXT, current_state TEXT, context_eip TEXT,
        context_esp TEXT, busy_percent INTEGER, total_created INTEGER, total_exited INTEGER,
        ever_running INTEGER, ever_sleeping INTEGER, ever_zombie INTEGER,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS proc_stats(
        id INTEGER PRIMARY KEY, session_id TEXT, total_created INTEGER, total_exited INTEGER,
        current_unused INTEGER, current_used INTEGER, current_sleeping INTEGER,
        current_runnable INTEGER, current_running INTEGER, current_zombie INTEGER,
        unique_unused INTEGER, unique_used INTEGER, unique_sleeping INTEGER,
        unique_runnable INTEGER, unique_running INTEGER, unique_zombie INTEGER,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_cpu_metrics_session ON cpu_metrics(session_id)")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_proc_stats_session ON proc_stats(session_id)")

    # mem_events (من run_memcat_periodic.py سابقاً)
    _exec_retry(cur, """CREATE TABLE IF NOT EXISTS mem_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, seq INTEGER,
        tick INTEGER, cpu INTEGER, pid INTEGER, type TEXT, src TEXT, va INTEGER, pa INTEGER,
        perm TEXT, kind TEXT, name TEXT, old INTEGER, new INTEGER,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )""")
    _exec_retry(cur, "CREATE INDEX IF NOT EXISTS idx_mem_events_session_timestamp ON mem_events(session_id, timestamp)")


def ensure_schema_with_retry(cur, max_attempts=None, delay=None):
    """كل جملة داخل ensure_schema تُعاد محاولتها بمفردها الآن عبر _exec_retry،
    لذلك هذه الدالة أصبحت مجرد غلاف رقيق يحافظ على نفس نقطة الاستدعاء
    بـ_run() (بدون الحاجة لتمرير max_attempts/delay بعد الآن - أُبقيا هنا فقط
    توافقاً مع أي استدعاء قديم يمرّرهما)."""
    ensure_schema(cur)


# ---------------------------------------------------------------------------
# إدخال الأحداث بقاعدة البيانات (نفس منطق handle_fs_event/handle_scheduling_event
# القديم بـingest_from_stream.py، بدون تغيير بالبنية).
# ---------------------------------------------------------------------------
def parse_change(change_str):
    if not change_str or "->" not in str(change_str):
        return None, None
    try:
        old, new = str(change_str).split("->")
        return int(old), int(new)
    except Exception:
        return None, None


def normalize_path(path):
    parts = []
    for p in path.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if parts:
                parts.pop()
        else:
            parts.append(p)
    return "/" + "/".join(parts)


def handle_scheduling_event(cur, session_id, data):
    try:
        cur.execute("""INSERT OR IGNORE INTO events
        (session_id, seq, tick, cpu, pid, name, state, type, reason, scheduler, cpus, time_slice)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            session_id, data.get("seq"), data.get("tick"), data.get("cpu"),
            data.get("pid"), data.get("name", ""), data.get("state"),
            data.get("type", ""), data.get("reason"), data.get("scheduler"),
            data.get("cpus"), data.get("time_slice"),
        ))
    except sqlite3.Error as e:
        print("[DB-ERROR] failed to insert scheduling event:", e)


def handle_fs_event(cur, session_id, data):
    def get_inode_path(inum):
        row = cur.execute("""SELECT path FROM directory_state
            WHERE child_inum = ? AND name NOT IN ('.', '..')
            ORDER BY LENGTH(path) ASC LIMIT 1""", (inum,)).fetchone()
        if row:
            return row[0]
        return "/" if inum == 1 else None

    layer = str(data.get("layer", "")).upper()
    seq_num = data.get("seq")

    if layer in ("BCACHE", "1"):
        state = data.get("state", {})
        changes = data.get("changes", {})
        buf = data.get("buf", {})
        old_ref, new_ref = parse_change(changes.get("ref"))
        old_valid, new_valid = parse_change(changes.get("valid"))
        cur.execute("""INSERT INTO fs_events
            (seq, session_id, tick, pid, layer, op_name, buf_id, blockno, ref, old_ref, valid, old_valid, details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "BCACHE", data.get("op"),
            buf.get("id"), buf.get("block"),
            new_ref if new_ref is not None else state.get("ref"), old_ref,
            new_valid if new_valid is not None else state.get("valid"), old_valid,
            data.get("desc"),
        ))
        current_ref = new_ref if new_ref is not None else state.get("ref", 0)
        current_valid = new_valid if new_valid is not None else state.get("valid", 0)
        cur.execute("""INSERT INTO buffer_cache_state (buf_id, blockno, refcnt, is_valid, is_busy, last_update_tick)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(buf_id) DO UPDATE SET blockno=excluded.blockno, refcnt=excluded.refcnt,
                is_valid=excluded.is_valid, is_busy=excluded.is_busy, last_update_tick=excluded.last_update_tick
            """, (buf.get("id"), buf.get("block"), current_ref, current_valid,
                  1 if current_ref > 0 else 0, data.get("tick")))

    elif layer == "LOG":
        state = data.get("state", {})
        changes = data.get("changes", {})
        old_n, new_n = parse_change(changes.get("log_n"))
        old_out, new_out = parse_change(changes.get("outstanding"))
        old_c, new_c = parse_change(changes.get("committing"))
        cur.execute("""INSERT INTO fs_events
            (seq, session_id, tick, pid, layer, op_name, log_n, old_log_n, outstanding, old_outstanding,
             committing, old_committing, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "LOG", data.get("op"),
            new_n if new_n is not None else state.get("log_n"), old_n,
            new_out if new_out is not None else state.get("outstanding"), old_out,
            new_c if new_c is not None else state.get("committing"), old_c,
            data.get("desc"),
        ))
        current_n = new_n if new_n is not None else state.get("log_n", 0)
        current_out = new_out if new_out is not None else state.get("outstanding", 0)
        current_commit = new_c if new_c is not None else state.get("committing", 0)
        cur.execute("""INSERT INTO log_state(id, log_n, outstanding, committing, last_update_tick)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET log_n=excluded.log_n, outstanding=excluded.outstanding,
                committing=excluded.committing, last_update_tick=excluded.last_update_tick
            """, (current_n, current_out, current_commit, data.get("tick")))

    elif layer == "BALLOC":
        changes = data.get("changes", {})
        old_bit, new_bit = parse_change(changes.get("bit"))
        cur.execute("""INSERT INTO fs_events (seq, session_id, tick, pid, layer, op_name, blockno, details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "BALLOC", data.get("op"),
            data.get("block"), f"{data.get('desc')} | bit {old_bit}->{new_bit}",
        ))

    elif layer == "INODE":
        inode = data.get("inode", {})
        state = data.get("state", {})
        changes = data.get("changes", {})
        old_ref, new_ref = parse_change(changes.get("ref"))
        old_valid, new_valid = parse_change(changes.get("valid"))
        old_type, new_type = parse_change(changes.get("type"))
        old_size, new_size = parse_change(changes.get("size"))
        old_locked, new_locked = parse_change(changes.get("locked"))
        cur.execute("""INSERT INTO fs_events (seq, session_id, tick, pid, layer, op_name, inum, ref, old_ref,
            valid, old_valid, inode_type, old_inode_type, inode_size, old_inode_size, locked, old_locked, details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "INODE", data.get("op"), inode.get("inum"),
            new_ref if new_ref is not None else state.get("ref"), old_ref,
            new_valid if new_valid is not None else state.get("valid"), old_valid,
            new_type if new_type is not None else state.get("type"), old_type,
            new_size if new_size is not None else state.get("size"), old_size,
            new_locked if new_locked is not None else state.get("locked"), old_locked,
            data.get("desc"),
        ))
        current_ref = new_ref if new_ref is not None else state.get("ref", 0)
        current_valid = new_valid if new_valid is not None else state.get("valid", 0)
        current_type = new_type if new_type is not None else state.get("type", 0)
        current_size = new_size if new_size is not None else state.get("size", 0)
        current_locked = new_locked if new_locked is not None else state.get("locked", 0)
        cur.execute("""INSERT INTO inode_state(inum, refcnt, is_valid, inode_type, inode_size, is_locked, last_update_tick)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(inum) DO UPDATE SET refcnt=excluded.refcnt, is_valid=excluded.is_valid,
                inode_type=excluded.inode_type, inode_size=excluded.inode_size, is_locked=excluded.is_locked,
                last_update_tick=excluded.last_update_tick
            """, (inode.get("inum"), current_ref, current_valid, current_type, current_size, current_locked, data.get("tick")))

    elif layer == "DIR":
        dirinfo = data.get("dir", {})
        parent = dirinfo.get("parent")
        child = dirinfo.get("target")
        name = dirinfo.get("name")
        cur.execute("""INSERT INTO fs_events (seq, session_id, tick, pid, layer, op_name, parent_inum,
            target_inum, offset, elem, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "DIR", data.get("op"),
            parent, child, dirinfo.get("offset"), name, data.get("desc"),
        ))
        if data.get("op") in ("DIRLINK_DONE", "CREATE"):
            parent_path = get_inode_path(parent) or "/"
            if name == ".":
                full_path = parent_path
            elif name == "..":
                full_path = get_inode_path(child) or "/"
            else:
                full_path = normalize_path(parent_path + "/" + name)
            cur.execute("""INSERT INTO directory_state(parent_inum, child_inum, name, path, last_update_tick)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(parent_inum, name) DO UPDATE SET child_inum=excluded.child_inum,
                    path=excluded.path, last_update_tick=excluded.last_update_tick
                """, (parent, child, name, full_path, data.get("tick")))

    elif layer == "PATH":
        cur.execute("""INSERT INTO fs_events (seq, session_id, tick, pid, layer, op_name, syscall, cwd, path,
            elem, parent_inum, details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            seq_num, session_id, data.get("tick"), data.get("pid"), "PATH", data.get("op"),
            data.get("syscall"), data.get("cwd"), data.get("path"), data.get("elem"),
            data.get("inode"), data.get("desc"),
        ))

    elif layer == "FILE":
        changes = data.get("changes", {})
        old_ref, new_ref = parse_change(changes.get("ref"))
        old_off, new_off = parse_change(changes.get("offset"))
        current_ref = new_ref if new_ref is not None else data.get("file_ref", 0)
        current_off = new_off if new_off is not None else data.get("file_off", 0)
        op_name = data.get("op", "")
        cur.execute("""INSERT INTO fs_events (session_id, tick, pid, layer, op_name, seq, fd, file_type, path,
            inum, file_ref, old_file_ref, file_off, old_file_off, readable, writable, details)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            session_id, data.get("tick"), data.get("pid"), "FILE", op_name, seq_num, data.get("fd"),
            data.get("file_type"), data.get("path"), data.get("inum"), current_ref, old_ref,
            current_off, old_off, data.get("readable"), data.get("writable"), data.get("desc"),
        ))
        object_id = data.get("file_object_id")
        if object_id:
            cur.execute("""INSERT INTO file_objects_state(object_id, refcnt, file_off, inum, readable, writable,
                path, last_update_tick) VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(object_id) DO UPDATE SET refcnt=excluded.refcnt, file_off=excluded.file_off,
                    inum=excluded.inum, readable=excluded.readable, writable=excluded.writable,
                    path=excluded.path, last_update_tick=excluded.last_update_tick
                """, (object_id, current_ref, current_off, data.get("inum"), data.get("readable"),
                      data.get("writable"), data.get("path"), data.get("tick")))
        fd = data.get("fd")
        pid = data.get("pid")
        op = data.get("op")
        if op == "OPEN":
            cur.execute("""INSERT INTO process_fd_state(pid, fd_number, file_type, path, inum, file_off,
                readable, writable, file_ref, file_object_id, last_update_tick) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(pid,fd_number) DO UPDATE SET file_type=excluded.file_type, path=excluded.path,
                    inum=excluded.inum, file_off=excluded.file_off, readable=excluded.readable,
                    writable=excluded.writable, file_ref=excluded.file_ref,
                    file_object_id=excluded.file_object_id, last_update_tick=excluded.last_update_tick
                """, (pid, fd, data.get("file_type"), data.get("path"), data.get("inum"), current_off,
                      data.get("readable"), data.get("writable"), current_ref, data.get("file_object_id"), data.get("tick")))
        elif op == "DUP":
            row = cur.execute("""SELECT file_type, path, inum, file_off, readable, writable, file_ref, file_object_id
                FROM process_fd_state WHERE pid=? AND fd_number=?""", (pid, data.get("old_fd"))).fetchone()
            if row:
                cur.execute("INSERT OR REPLACE INTO process_fd_state VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (pid, fd, row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], data.get("tick")))
        elif op == "FILECLOSE":
            cur.execute("DELETE FROM process_fd_state WHERE pid=? AND fd_number=?", (pid, fd))


def insert_lock_info(cur, session_id, event):
    cur.execute("""INSERT INTO lock_metrics
        (session_id, lock_name, last_pid, proc_name, cpu_id, last_hold_time, acq_count, contention)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (
        session_id, event.get("name", "unknown"), event.get("last_pid", -1),
        event.get("proc_name", ""), event.get("cpu_id", -1), event.get("last_hold_time", 0),
        event.get("acq_count", 0), event.get("contention", 0),
    ))


def insert_cpu_info(cur, session_id, event):
    system = event.get("system", {})
    for cpu_data in event.get("cpus", []):
        cur.execute("""INSERT INTO cpu_metrics (session_id, cpu_id, active, current_pid, proc_name,
            current_state, context_eip, context_esp, busy_percent, total_created, total_exited,
            ever_running, ever_sleeping, ever_zombie) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
            session_id, cpu_data.get("cpu_id"), cpu_data.get("active", 0),
            cpu_data.get("current_pid", 0), cpu_data.get("proc_name", ""),
            cpu_data.get("current_state", ""), cpu_data.get("context_eip", ""),
            cpu_data.get("context_esp", ""), cpu_data.get("busy_percent", 0),
            system.get("total_created", 0), system.get("total_exited", 0),
            system.get("ever_running", 0), system.get("ever_sleeping", 0), system.get("ever_zombie", 0),
        ))


def insert_proc_stats_from_cpu(cur, session_id, event):
    system = event.get("system", {})
    cpus = event.get("cpus", [])
    running = sleeping = zombie = used = unused = 0
    seen_pids = set()
    for cpu_data in cpus:
        state = cpu_data.get("current_state", "").upper()
        pid = cpu_data.get("current_pid", 0)
        if state == "RUNNING":
            running += 1
            if pid > 0:
                seen_pids.add(pid); used += 1
        elif state == "SLEEPING":
            sleeping += 1
            if pid > 0:
                seen_pids.add(pid); used += 1
        elif state == "ZOMBIE":
            zombie += 1
            if pid > 0:
                seen_pids.add(pid); used += 1
        elif state == "UNUSED":
            unused += 1
    cur.execute("""INSERT INTO proc_stats (session_id, total_created, total_exited, current_unused,
        current_used, current_sleeping, current_runnable, current_running, current_zombie,
        unique_unused, unique_used, unique_sleeping, unique_runnable, unique_running, unique_zombie)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
        session_id, system.get("total_created", 0), system.get("total_exited", 0),
        unused, used, 0, 0, running, zombie, 0, len(seen_pids), sleeping, 0, running, zombie,
    ))


def insert_mem_event(cur, session_id, event):
    cur.execute("""INSERT INTO mem_events (session_id, seq, tick, cpu, pid, type, src, va, pa, perm, kind,
        name, old, new) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
        session_id, event["seq"], event["tick"], event["cpu"], event["pid"], event["type"],
        event["src"], event["va"], event["pa"], event["perm"], event["kind"], event["name"],
        event["old"], event["new"],
    ))


def dispatch_line(cur, session_id, line: str):
    """يجرّب كل أنواع التحليل الأربعة على السطر - كل واحد يرجع بسرعة None إذا
    ما انطبق (فحص marker أول شي)، فلا كلفة إضافية تُذكر."""
    try:
        for payload in extract_event_payloads(line):
            try:
                data = json.loads(clean_payload(payload))
            except Exception:
                continue
            if "op" in data or "layer" in data:
                handle_fs_event(cur, session_id, data)
            elif "seq" in data and "type" in data:
                handle_scheduling_event(cur, session_id, data)

        lock_event = extract_marked_json(line, "LOCK_EV")
        if lock_event:
            insert_lock_info(cur, session_id, lock_event)

        cpu_event = extract_marked_json(line, "CPU")
        if cpu_event and ("system" in cpu_event or "cpus" in cpu_event):
            insert_cpu_info(cur, session_id, cpu_event)
            insert_proc_stats_from_cpu(cur, session_id, cpu_event)

        mem_event = parse_mem_event(line)
        if mem_event:
            insert_mem_event(cur, session_id, mem_event)
    except sqlite3.Error as e:
        print("[DB-ERROR]", e)
    except Exception as e:
        print("[ERROR] failed to process line:", e)


# ---------------------------------------------------------------------------
# متابعة الصفحة المفتوحة حالياً (current_page.txt) وإرسال تعليمتها دورياً.
# ---------------------------------------------------------------------------
def read_current_page() -> str:
    try:
        return STATE_FILE.read_text(encoding="utf-8", errors="replace").strip()
    except FileNotFoundError:
        return ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# الحلقة الرئيسية
# ---------------------------------------------------------------------------
LOG_POLL_INTERVAL = 0.3  # كل كم ثانية نقرأ الزيادة الجديدة من qemu.log


def _run():
    """الجسم الفعلي للخدمة - أربع خطوات مرقّمة بالطباعة (انظر تعليق أعلى
    الملف). كل خطوة مستقلة عن التي بعدها قدر الإمكان، وأهم قاعدة: **أي عطل أو
    بطء بإعداد قاعدة البيانات لا يوقف ولا يؤخر حلقة التحكم بـxv6 إطلاقاً (لا
    مراقبة current_page.txt، ولا إرسال الأوامر، ولا قراءة qemu.log).

    باگ حقيقي انكشف هون: بالنسخة السابقة كان _ensure_db() يُستدعى مرة وحيدة
    بشكل **متزامن (synchronous)** مباشرة قبل حلقة while الرئيسية. ensure_schema
    فيها ~20 جملة DDL، كل وحدة منها تعيد المحاولة عبر _exec_retry حتى 200 مرة
    (يعني حتى 20 ثانية لكل جملة!) كل ما تصطدم بقفل من اتصال تطبيق الـQt (الذي
    يستعلم قاعدة البيانات كل 100-300 مللي ثانية تقريباً حسب سجلات المستخدم).
    فكانت الخدمة تجمد بالكامل *قبل أي طباعة [STEP 4]* لدقائق أو أكثر - أثناء
    هذا الوقت xv6 كان يقلع فعلياً (نشوفه عبر صدى stdout) لكن ما في أي مراقبة
    لـcurrent_page.txt ولا إرسال أي تعليمة إطلاقاً، لأن الكود لسا عالق داخل
    _ensure_db() نفسها! هذا بالضبط سبب "الصفحة انفتحت وما انكتبت ولا تعليمة".

    الحل: إعداد قاعدة البيانات الآن يعمل بـthread خلفية منفصلة تماماً منذ
    البداية. حلقة while الرئيسية (STEP 4) تبلش فوراً بدون انتظار، وتتجاهل فقط
    تخزين الأحداث بقاعدة البيانات (cur is None) لحد ما الـthread يخلّص - لكن
    مراقبة الصفحة وإرسال الأوامر وقراءة qemu.log تستمر طول الوقت بغض النظر."""
    xv6 = Xv6Process()
    xv6.start()  # [STEP 1] تُطبع من داخل Xv6Process.start() نفسها

    tailer = LogTailer(LOG_PATH)
    tailer.reset()

    con = None
    cur = None

    def _ensure_db_once() -> bool:
        nonlocal con, cur
        try:
            print(f"[STEP 3] connecting to database: {DB_PATH}")
            # مهم جداً: timeout هون هو مهلة *sqlite نفسها* الداخلية لكل استدعاء
            # execute() - قبل ما ترجع لنا استثناء "database is locked" أصلاً.
            # كانت مضبوطة سابقاً على 30.0 ثانية، يعني كل جملة DDL وحدة ممكن
            # تتجمد لغاية 30 ثانية *بصمت تام* (بدون أي طباعة) قبل ما تدخل حتى
            # لحلقة إعادة المحاولة تبعتنا (_exec_retry) - وهذا بالضبط سبب توقف
            # الطباعة فجأة بعد "adding missing column 'reason'" لدقائق طويلة
            # بدون أي رسالة أخرى: كنا عالقين داخل استدعاء sqlite الداخلي نفسه،
            # مش داخل حلقتنا. نخليها قصيرة جداً هون (0.3 ثانية) عشان نرجع
            # بسرعة لحلقة _exec_retry تبعتنا، يلي هي فعلياً تطبع تقدمها بوضوح
            # كل 20 محاولة (~بضع ثوانٍ) وتتحكم بعدد المحاولات الكلي بنفسها.
            new_con = sqlite3.connect(str(DB_PATH), timeout=0.3, isolation_level=None, check_same_thread=False)
            new_cur = new_con.cursor()
            try:
                new_cur.execute("PRAGMA journal_mode=WAL;")
            except sqlite3.OperationalError as e:
                # ليس قاتلاً: منطق إعادة المحاولة عند القفل موجود أصلاً بكل
                # مكان آخر (ensure_schema/_exec_retry)، فحتى بدون WAL يبقى
                # النظام يعمل (بأداء أبطأ قليلاً عند التزاحم فقط).
                print(f"[STEP 3][WARN] could not enable WAL journal mode ({e}); "
                      f"continuing without it (this can happen when the project "
                      f"folder is inside a synced folder like OneDrive/Google Drive).")
            print("[STEP 3] ensuring schema (this runs in the background - xv6 and command-sending "
                  "already work regardless of how long this takes)...")
            ensure_schema_with_retry(new_cur)
            print("[STEP 3] schema ready.")
            # ننشر الاتصال الجاهز فقط بعد اكتمال ensure_schema بالكامل - هيك
            # حلقة التحكم الرئيسية (thread تاني) ما تشوف cur إلا وهو جاهز
            # 100% للاستخدام، فلا حاجة لأي قفل مشاركة إضافي بين الـthreadين.
            con = new_con
            cur = new_cur
            return True
        except Exception as e:
            print(f"[STEP 3][WARN] database setup attempt failed ({e}); will retry in background.")
            return False

    def _db_setup_worker():
        while not STOP.is_set() and cur is None:
            if _ensure_db_once():
                return
            time.sleep(3.0)

    threading.Thread(target=_db_setup_worker, daemon=True, name="db-setup").start()

    # thread الكتابة الفعلية بقاعدة البيانات - يستهلك LINE_QUEUE ويستدعي
    # dispatch_line عبر RetryCursor (إعادة محاولة حقيقية عند القفل، بدل
    # إسقاط الحدث بصمت للأبد كما كان يحصل سابقاً - راجع شرح RetryCursor
    # أعلاه). منفصل تماماً عن حلقة while الرئيسية، فلا يؤخرها إطلاقاً.
    def _db_writer_worker():
        while not STOP.is_set():
            if cur is None:
                time.sleep(0.2)
                continue
            try:
                session_id, line = LINE_QUEUE.get(timeout=0.5)
            except queue.Empty:
                continue
            wrapped = RetryCursor(cur)
            dispatch_line(wrapped, session_id, line)
            drained = 1
            # نفرّغ كل ما تراكم بالطابور دفعة واحدة قبل commit وحيد - أسرع
            # بكثير من commit لكل سطر منفرد أثناء انفجارات مثل cpuinfo/fsexport
            # (يطبعون حتى 256 سطراً دفعة واحدة).
            while drained < 500:
                try:
                    session_id, line = LINE_QUEUE.get_nowait()
                except queue.Empty:
                    break
                dispatch_line(wrapped, session_id, line)
                drained += 1
            try:
                con.commit()
            except Exception as e:
                print("[DB-WRITER][WARN] commit failed:", e)

    threading.Thread(target=_db_writer_worker, daemon=True, name="db-writer").start()

    pending = b""
    # نافذة صغيرة (بايت واحد فقط من آخر قراءة) لكشف بروبمت "$ " تحسباً
    # لانقسامها بين قراءتين متتاليتين - منفصلة تماماً عن pending نفسها (راجع
    # شرح كامل تحت "قراءة الزيادة الجديدة" أدناه لماذا هذا الفصل ضروري جداً).
    prompt_carry = b""
    last_sent_command = None
    last_sent_time = 0.0
    last_page_check = 0.0
    last_log_poll = 0.0
    # نبضة تشخيصية فقط (طباعة كل 5 ثوانٍ، صفر تأثير على المنطق) - أُضيفت
    # للتحقيق بحالة "طبعت مرة وحدة وماعد طبعت": الحلقة الرئيسية أصلاً ما
    # تطبع شي بالتشغيل العادي (فقط بأحداث نادرة كإقلاع/انهيار)، فصمت طويل
    # بـApplication Output ممكن يعني "كل شي شغال بهدوء" أو "الحلقة تجمّدت" -
    # ومن غير دليل مباشر ما فيه طريقة نميّز. هاي الطباعة تحسم الموضوع بالمرة
    # الجاية اللي تصير فيها المشكلة: لو توقفت حتى هاي الطباعة كل 5 ثوانٍ،
    # يبقى تجمّد حقيقي بمكان محدد (على الأغلب داخل tailer.read_new() نفسها،
    # أو write/flush على stdin القيمة الوحيدة الأخرى اللي ممكن تحجب).
    last_heartbeat = 0.0

    # مهم جداً: لا يكفي إرسال التعليمة كل RESEND_INTERVAL بشكل أعمى. بعض
    # التعليمات (خصوصاً cpuinfo، اللي بيسحب csread+fsread كاملين - مئات
    # الأسطر) بتاخد أكثر من 3 ثوانٍ لتخلّص طباعتها بالكامل. لو أرسلنا
    # التعليمة التالية عبر stdin *قبل* ما تخلص السابقة، كونسول xv6 (اللي
    # على الأغلب بيصدى/يعكس الحروف المكتوبة على stdin بحرف رجوع للمخرجات
    # نفسها) بيخلط نص التعليمة الجديدة *وسط* سطور JSON للتعليمة القديمة
    # اللي لسا عم تُطبع - وهذا بالضبط سبب "size":c0puinfo أو "cpuinfo\ncpuinfo"
    # يلي ظهرت بمنتصف حقول JSON غير متعلقة إطلاقاً! فتفشل قراءة/تحليل تلك
    # الأسطر بصمت، وما توصل بيانات cpu_metrics إطلاقاً رغم أن الأمر نفسه
    # ينفّذ فعلياً.
    #
    # الحل: console_ready - لا نرسل تعليمة جديدة إلا إذا شفنا بروبمت الكونسول
    # "$ " قد ظهر من جديد (يعني الكونسول فرغ وجاهز) منذ آخر تعليمة أرسلناها.
    # هيك بغض النظر كم تاخد التعليمة وقت، ما منرسل التالية غير لما تخلص فعلياً.
    console_ready = False

    print("[STEP 4] entering main loop (watching current_page.txt + tailing qemu.log)...")

    try:
        while not STOP.is_set():
            now = time.time()

            if now - last_heartbeat >= 5.0:
                last_heartbeat = now
                print(f"[HEARTBEAT] loop alive | xv6_running={xv6.is_running()} "
                      f"booted={xv6.booted} console_ready={console_ready} "
                      f"last_sent_command={last_sent_command!r} "
                      f"since_last_send={now - last_sent_time:.1f}s "
                      f"page={read_current_page()!r} pending_bytes={len(pending)} "
                      f"queue_size={LINE_QUEUE.qsize()}")

            # --- إعادة تشغيل xv6 تلقائياً إذا انهار (وما كان إيقافاً مقصوداً) ---
            if not xv6.is_running() and not xv6.stop_requested:
                xv6.restart_attempts += 1
                if xv6.restart_attempts > MAX_RESTART_ATTEMPTS:
                    print("[STEP 1][FATAL] giving up restarting xv6 after too many crashes.")
                    break
                print(f"[STEP 1] xv6 exited unexpectedly, restarting (attempt {xv6.restart_attempts})...")
                time.sleep(2)
                xv6.start()
                # "tee" (بدون -a) يفرّغ qemu.log من جديد بكل إقلاع - نصفّر
                # موضع قراءتنا معه، وإلا نظن أن الملف "لم يتغيّر" رغم أنه صار
                # ملفاً جديداً أقصر من موضعنا القديم.
                tailer.reset()
                pending = b""
                prompt_carry = b""
                last_sent_command = None
                console_ready = False

            # --- قراءة الزيادة الجديدة من qemu.log فقط (يكتبه tee، نحن فقط نقرأه) ---
            got_any = False
            if now - last_log_poll >= LOG_POLL_INTERVAL:
                last_log_poll = now
                new_data = tailer.read_new()
                if new_data:
                    got_any = True

                    # باگ حقيقي انكشف هون بعد فحص مباشر لقاعدة البيانات: cpuinfo
                    # بيطبع دفعة واحدة ضخمة (سطر CPU + حتى 256 سطر ON_CPU + حتى
                    # 256 سطر FS - عشرات آلاف البايتات). لو "tee"/الملف سلّم كل
                    # هذي الدفعة دفعة واحدة بين قراءتين (كل 0.3 ثانية)، كانت
                    # النسخة القديمة تعمل: idx = pending.find(b"$ ") فتلاقي
                    # الـ"$ " الوحيدة أصلاً بنهاية الدفعة تماماً (بعد كل الـJSON)،
                    # وبعدين pending = pending[idx+2:] كانت تمحي كل شي *قبل*
                    # الـ"$ " - يعني كل سطور CPU/EV يلي وصلت فعلياً تُحذف قبل ما
                    # توصل حتى لحلقة "if pending:" تحت يلي بتضعها بالطابور! هذا
                    # بالضبط سبب "cpu_metrics تحدثت مرة واحدة بس" رغم إن cpuinfo
                    # اترسلت عدة مرات بعدها (كل الدفعات اللاحقة كانت تُمحى بصمت).
                    #
                    # الحل: نفصل كشف "$ " تماماً عن pending نفسها. نستخدم نافذة
                    # صغيرة (prompt_carry + new_data) فقط للكشف (تحسباً لانقسام
                    # "$ " بين قراءتين)، وما نلمس pending إطلاقاً هون - تبقى
                    # سليمة 100% لحلقة "if pending:" تحت لتوضع بالطابور كاملة.
                    detect_window = prompt_carry + new_data
                    if not xv6.booted and b"$ " in detect_window:
                        xv6.booted = True
                        xv6.restart_attempts = 0
                        print("[STEP 2] xv6 booted successfully (console prompt detected in qemu.log).")
                    if b"$ " in detect_window:
                        console_ready = True
                    prompt_carry = new_data[-1:]  # بايت واحد يكفي (طول "$ " = 2)

                    pending += new_data

            if pending:
                text = pending.decode("utf-8", errors="replace")
                lines = text.split("\n")
                pending = lines[-1].encode("utf-8", errors="replace")
                # لا نكتب بقاعدة البيانات هنا مباشرة إطلاقاً - فقط نضع كل سطر
                # جاهز بالطابور (LINE_QUEUE) ونتابع فوراً. thread الكتابة
                # المنفصل (db-writer أدناه) هو من يستدعي dispatch_line فعلياً
                # مع إعادة محاولة كاملة عند القفل (RetryCursor). هيك، حتى لو
                # صارت الكتابة بطيئة جداً بلحظة تزاحم شديد مع تطبيق الـQt، هذه
                # الحلقة (قراءة qemu.log + إرسال تعليمة الصفحة المفتوحة) ما
                # تتأخر ولا مللي ثانية واحدة بسببها.
                for line in lines[:-1]:
                    line = line.strip()
                    if line:
                        LINE_QUEUE.put((xv6.session_id, line))

            # --- متابعة الصفحة المفتوحة وإرسال تعليمتها كل RESEND_INTERVAL ---
            # (فقط لما يكون الكونسول فعلاً جاهز - انظر شرح console_ready أعلاه)
            if now - last_page_check >= PAGE_POLL_INTERVAL:
                last_page_check = now
                page = read_current_page()
                cmd = PAGE_COMMANDS.get(page)
                if cmd is None:
                    last_sent_command = None  # ولا صفحة مرتبطة مفتوحة - لا نرسل شيء
                else:
                    if cmd != last_sent_command or (now - last_sent_time) >= RESEND_INTERVAL:
                        if xv6.booted and console_ready:
                            xv6.send_command(cmd)
                            last_sent_time = now
                            console_ready = False  # استهلكناها - ننتظر بروبمت جديد قبل أي إرسال تالٍ
                            last_sent_command = cmd
                        elif cmd != last_sent_command:
                            # الصفحة تغيّرت لكن الكونسول لسا مشغول بتعليمة سابقة -
                            # لا نغيّر last_sent_command حتى نعيد المحاولة بأقرب
                            # فرصة (الدورة التالية) بمجرد ما يصير الكونسول جاهز.
                            pass

            if not got_any:
                time.sleep(0.1)

        print("[SERVICE] shutting down...")
    finally:
        xv6.stop()
        if con is not None:
            try:
                con.commit()
            except Exception:
                pass
            con.close()


def main():
    def _handle_signal(signum, frame):
        STOP.set()

    signal.signal(signal.SIGINT, _handle_signal)
    try:
        signal.signal(signal.SIGTERM, _handle_signal)
    except Exception:
        pass

    # طبقة حماية أخيرة: أي خطأ غير متوقع (حتى بإعداد قاعدة البيانات نفسها،
    # كتكرار "database is locked" لحد استنفاد كل محاولات ensure_schema_with_retry)
    # كان سابقاً يُسقط العملية كلها بصمت (traceback بدون أي إعادة تشغيل ولا
    # حتى قدرة Xv6Controller على معرفة السبب بسرعة). الآن نطبع الخطأ صراحة
    # ونعيد المحاولة من الصفر بدل ما تختفي الخدمة كلها بدون أثر.
    while not STOP.is_set():
        try:
            _run()
            break  # عودة طبيعية فقط عند إيقاف مقصود (STOP)
        except Exception as e:
            print("[FATAL] service crashed unexpectedly, restarting in 2s:", e)
            traceback.print_exc()
            time.sleep(2)


if __name__ == "__main__":
    main()
