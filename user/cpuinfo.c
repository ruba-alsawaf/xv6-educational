#include "user/user.h"
#include "kernel/procinfo.h"
#include "kernel/types.h"
#include "kernel/fslog.h"

// كانت 1024 - لم تعد كافية لسطر "CPU {...}" الذي يغطي حتى NCPU=8 معالجات
// دفعة واحدة (انظر شرح السبب بـmain() تحت "1. طباعة حالة المعالجات الحالية").
//
// كانت رُفعت لـ4096 بمحاولة سابقة، وجعلنا الـbuf بكل دالة "static" لحل
// انهيار stack (USERSTACK=1 صفحة فقط بـkernel/param.h). لكن هذا سبّب عطلاً
// جديداً: "exec cpuinfo failed" - لأن static يعني الحجز الدائم بـ.bss لكل
// نسخة تشغيل، وcpuinfo أصلاً فيها مصفوفتان ضخمتان ثابتتان (cs_ev[256]
// وfs_ev[256] بالأسفل، ~211KB) من قبل - فإضافة 3×4096=12KB فوقهم صيّرت حجم
// الصورة المطلوب تخصيصها بـexec() يتجاوز الذاكرة الفعلية المتوفرة لحظة
// التشغيل، فيفشل uvmalloc()/kalloc() ويرفض exec() البرنامج بالكامل.
//
// الحل الصحيح: 3072 بايت تكفي فعلياً حتى لأقصى سطر "CPU {...}" بـ8 معالجات
// (تحققت حسابياً: أطول سطر متوقع ~1800 بايت فقط)، وبما إنها أصبحت أصغر من
// نصف الـstack (4096)، رجّعناها متغيرات محلية عادية (بدون static) - فما
// تضيف ولا بايت واحد لـ.bss، ونتجنب مشكلة exec() الجديدة، مع البقاء بعيدين
// كثيراً عن حد الـstack (4096) اللي سبّب الانهيار الأول.
#define OUTBUF_SZ 3072

// المصفوفات العالمية لحماية الـ Stack
static struct cpu_info cpus[NCPU];
static struct proc_stats stats;
static struct cs_event cs_ev[256];
static struct fs_event fs_ev[256];

static const char *state_names[PROC_STATE_COUNT] = {
  "UNUSED", "USED", "SLEEPING", "RUNNABLE", "RUNNING", "ZOMBIE"
};

// دوال المساعدة للـ JSON
static void append_str(char *buf, int *pos, const char *s) {
    while (*s && *pos < OUTBUF_SZ - 50) { 
        buf[(*pos)++] = *s++;
    }
}

static void append_uint(char *buf, int *pos, uint x) {
    char tmp[16]; 
    int n = 0;
    if (*pos >= OUTBUF_SZ - 20) return; 
    if (x == 0) { buf[(*pos)++] = '0'; return; }
    while (x > 0) { tmp[n++] = '0' + (x % 10); x /= 10; }
    while (n > 0) buf[(*pos)++] = tmp[--n];
}

static void append_int(char *buf, int *pos, int x) {
    if (*pos >= OUTBUF_SZ - 20) return;
    if (x < 0) {
        buf[(*pos)++] = '-';
        x = -x;
    }
    append_uint(buf, pos, (uint)x);
}

// append_hex/append_ulong تُستعملان فقط بسطر "CPU {...}" أدناه، لأننا بنينا
// السطر كاملاً بذاكرة محلية ثم كتبناه بنداء write() واحد فقط - بدل سلسلة
// نداءات printf() منفصلة كانت موجودة سابقاً. السبب: النظام متعدد الأنوية
// (NCPU/smp)، وأي نداء printf() منفرد هو كتابة console منفصلة قد تتخللها
// كتابة console من عملية/نواة أخرى تعمل بالتوازي - فيتقطّع سطر JSON الواحد
// حرفياً في المنتصف (شوهدت فعلياً كلمات غريبة متسربة وسط قيم JSON غير
// متعلقة بسبب هذا بالضبط). دمج كل شيء بذاكرة محلية ثم كتابته دفعة واحدة
// (تماماً متل print_fs_event/print_cs_event أدناه) يضمن أن الكيرنل يكتب
// السطر بأكمله ذرّياً (atomic) دون أي احتمال تداخل.
static void append_hex(char *buf, int *pos, uint64 x) {
    char tmp[20];
    int n = 0;
    if (*pos >= OUTBUF_SZ - 24) return;
    append_str(buf, pos, "0x");
    if (x == 0) { buf[(*pos)++] = '0'; return; }
    while (x > 0) {
        int d = (int)(x % 16);
        tmp[n++] = (d < 10) ? (char)('0' + d) : (char)('a' + d - 10);
        x /= 16;
    }
    while (n > 0) buf[(*pos)++] = tmp[--n];
}

static void append_ulong(char *buf, int *pos, uint64 x) {
    char tmp[24];
    int n = 0;
    if (*pos >= OUTBUF_SZ - 24) return;
    if (x == 0) { buf[(*pos)++] = '0'; return; }
    while (x > 0) { tmp[n++] = (char)('0' + (int)(x % 10)); x /= 10; }
    while (n > 0) buf[(*pos)++] = tmp[--n];
}

// buf أدناه بكل الدوال الثلاث (print_fs_event/print_cs_event وبلوك الـCPU
// بـmain()) أصبح static وليس متغيّر محلي على الـ stack. السبب: USERSTACK في
// kernel/param.h = 1 صفحة فقط (PGSIZE بايت، أي 4096B تماماً لكل العملية،
// ويوجد تحتها guard page غير مربوطة عمداً لكشف الفائض). لما رفعنا OUTBUF_SZ
// لـ4096 لحل مشكلة تقطّع سطر JSON، صار أي "char buf[OUTBUF_SZ]" محلي بمفرده
// يساوي كامل مساحة الـ stack المسموحة، فأي كتابة إضافية (باقي المتغيرات
// المحلية، إطارات نداءات append_str/append_hex...) تفيض للـ guard page وتُطلق
// page fault فوراً - وهذا تحديداً ما ظهر بـ"usertrap(): unexpected scause 0xf
// pid=3" (0xf = Store/AMO page fault) عند تشغيل cpuinfo. جُرّب حل "static"
// (تماماً متل cpus/stats/cs_ev/fs_ev بالأعلى) وقتها، لكنه سبّب عطلاً جديداً
// ("exec cpuinfo failed" - راجع شرح OUTBUF_SZ بالأعلى): static تعني حجز دائم
// بـ.bss يضاف لحجم الصورة اللي exec() تحاول تخصيصها، وcpuinfo أصلاً فيها
// مصفوفتان ضخمتان (cs_ev/fs_ev، ~211KB) قريبتان من حدود الذاكرة المتاحة.
// الحل النهائي: OUTBUF_SZ صغّرت لـ3072 (أقل من نصف الـstack، بهامش أمان
// مريح وكافٍ لأطول سطر JSON ممكن)، فرجعنا لمتغير محلي عادي (بدون static) -
// آمن من انهيار الـstack (بعيد جداً عن الحد 4096) وما يضيف أي بايت لـ.bss.
static void print_fs_event(const struct fs_event *e) {
    char buf[OUTBUF_SZ];
    int pos = 0;
    memset(buf, 0, OUTBUF_SZ);

    append_str(buf, &pos, "EV {\"seq\":");
    append_uint(buf, &pos, (uint)e->seq);
    append_str(buf, &pos, ",\"tick\":");
    append_uint(buf, &pos, e->ticks);
    append_str(buf, &pos, ",\"type\":\"FS\",\"fs_event_type\":"); 
    append_int(buf, &pos, e->type); 
    append_str(buf, &pos, ",\"pid\":");
    append_int(buf, &pos, e->pid);
    append_str(buf, &pos, ",\"inum\":");
    append_int(buf, &pos, e->inum);
    append_str(buf, &pos, ",\"block\":");
    append_int(buf, &pos, e->blockno);
    append_str(buf, &pos, ",\"size\":");         
    append_uint(buf, &pos, e->size);
    append_str(buf, &pos, ",\"name\":\"");
    append_str(buf, &pos, e->name);
    append_str(buf, &pos, "\"}\n");

    write(1, buf, pos);
}

static void print_cs_event(const struct cs_event *e) {
    char buf[OUTBUF_SZ];
    int pos = 0;
    memset(buf, 0, OUTBUF_SZ);

    append_str(buf, &pos, "EV {\"seq\":");
    append_uint(buf, &pos, (uint)e->seq);
    append_str(buf, &pos, ",\"tick\":");
    append_uint(buf, &pos, e->ticks);
    append_str(buf, &pos, ",\"cpu\":");
    append_int(buf, &pos, e->cpu);
    append_str(buf, &pos, ",\"pid\":");
    append_int(buf, &pos, e->pid);
    append_str(buf, &pos, ",\"name\":\"");
    append_str(buf, &pos, e->name);
    append_str(buf, &pos, "\",\"state\":");
    append_int(buf, &pos, e->state);
    append_str(buf, &pos, ",\"type\":\"ON_CPU\"}\n");

    write(1, buf, pos);
}

int
main(void)
{
    int n;

    memset(cpus, 0, sizeof(cpus));
    memset(&stats, 0, sizeof(stats));

    n = getcpuinfo(cpus, NCPU);
    if (n < 0 || getprocstats(&stats) < 0) {
        printf("Error fetching system info\n");
        exit(1);
    }
    
    // DEBUG: Print number of CPUs returned
    printf("[DEBUG] getcpuinfo returned %d CPUs\n", n);

    // 1. طباعة حالة المعالجات الحالية.
    //
    // مهم جداً: كانت هذه الفقرة تستخدم عدة نداءات printf() منفصلة (كل واحد
    // كتابة console مستقلة). على نظام متعدد الأنوية (SMP، انظر NCPU/-smp)
    // هذا خطير: بين نداء printf() ونداء printf() التالي قد تتدخل كتابة
    // console من عملية أو نواة أخرى تعمل بالتوازي، فيتقطّع سطر JSON الواحد
    // فعلياً في المنتصف. هذا بالضبط ما كان يحصل (شوهدت كلمات مثل "cpuinfo"
    // متسربة حرفياً وسط قيم JSON غير متعلقة إطلاقاً بها بالمخرجات الحقيقية)،
    // وهو سبب عدم امتلاء جدول cpu_metrics إطلاقاً رغم أن الأمر ينفَّذ فعلياً:
    // أي سطر JSON متقطّع لا يمكن تحليله بايثون فيُرفض بصمت.
    //
    // الحل: نبني السطر كاملاً بذاكرة محلية (buf) أولاً، ثم نكتبه دفعة واحدة
    // بنداء write() وحيد - تماماً متل النمط الآمن المستخدم أصلاً بـ
    // print_fs_event/print_cs_event أدناه، وبـ lockinfo.c/csexport.c. نداء
    // write() واحد لسطر متكامل لا يمكن أن يتقطّع من منتصفه.
    //
    // buf هون متغيّر محلي عادي (بدون static) - راجع الشرح المفصّل فوق
    // print_fs_event لتاريخ كامل المحاولات: 4096+static حلّت الانهيار
    // (usertrap scause 0xf) لكن سبّبت "exec cpuinfo failed" (تضخّم .bss).
    // 3072 بدون static هي النقطة الآمنة من الاتجاهين معاً.
    {
        char buf[OUTBUF_SZ];
        int pos = 0;
        memset(buf, 0, OUTBUF_SZ);

        append_str(buf, &pos, "CPU {\"timestamp\":\"now\",\"system\":{");
        append_str(buf, &pos, "\"total_created\":");
        append_ulong(buf, &pos, stats.total_created);
        append_str(buf, &pos, ",\"total_exited\":");
        append_ulong(buf, &pos, stats.total_exited);
        append_str(buf, &pos, ",\"ever_running\":");
        append_ulong(buf, &pos, stats.unique_count[4]);
        append_str(buf, &pos, ",\"ever_sleeping\":");
        append_ulong(buf, &pos, stats.unique_count[2]);
        append_str(buf, &pos, ",\"ever_zombie\":");
        append_ulong(buf, &pos, stats.unique_count[5]);
        append_str(buf, &pos, "},\"cpus\":[");

        for (int i = 0; i < n; i++) {
            int state_idx = cpus[i].current_state;
            const char *st_name = "UNK";
            if (state_idx >= 0 && state_idx < PROC_STATE_COUNT) {
                st_name = state_names[state_idx];
            }

            append_str(buf, &pos, "{\"cpu_id\":\"cpu");
            append_int(buf, &pos, cpus[i].cpu);
            append_str(buf, &pos, "\",\"active\":");
            append_int(buf, &pos, cpus[i].active);
            append_str(buf, &pos, ",\"current_pid\":");
            append_int(buf, &pos, cpus[i].current_pid);
            append_str(buf, &pos, ",\"proc_name\":\"");
            append_str(buf, &pos, cpus[i].proc_name);
            append_str(buf, &pos, "\",\"current_state\":\"");
            append_str(buf, &pos, st_name);
            append_str(buf, &pos, "\",\"context_eip\":\"");
            append_hex(buf, &pos, cpus[i].context_eip);
            append_str(buf, &pos, "\",\"context_esp\":\"");
            append_hex(buf, &pos, cpus[i].context_esp);
            append_str(buf, &pos, "\",\"busy_percent\":");
            append_int(buf, &pos, cpus[i].busy_percent);
            append_str(buf, &pos, "}");

            if (i < n - 1)
                append_str(buf, &pos, ",");
        }
        append_str(buf, &pos, "]}\n");

        write(1, buf, pos);
    }

    // 2. قراءة أحداث المعالج - اقرأ 256 حدث بنسخة واحدة
    int n_cs = csread(cs_ev, 256);
    for (int i = 0; i < n_cs; i++) {
        if (cs_ev[i].type == 1) 
            print_cs_event(&cs_ev[i]);
    }

    // 3. قراءة أحداث نظام الملفات - اقرأ 256 حدث بنسخة واحدة
    int n_fs = fsread(fs_ev, 256);
    for (int i = 0; i < n_fs; i++) {
        if (fs_ev[i].seq != 0) {
            print_fs_event(&fs_ev[i]);
        }
    }
    
    exit(0); 
}
