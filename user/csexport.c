#include "kernel/types.h"
#include "user/user.h"

// نحن نحتاج فقط لهيكل أحداث المعالج هنا
static struct cs_event cs_ev[8];

static void print_cs_event(const struct cs_event *e) {
    // نستخدم printf العادية هنا لأن أحداث المعالج ليست بكثافة أحداث الـ FS
    printf("EV {\"seq\":%ld,\"tick\":%d,\"cpu\":%d,\"pid\":%d,\"name\":\"%s\",\"state\":%d,\"type\":\"ON_CPU\"}\n",
           e->seq, e->ticks, e->cpu, e->pid, e->name, e->state);
}

int main(void) {
    // تنبيه لبدء البرنامج
    printf("CS Export (Context Switch) starting...\n");

    // ملاحظة مهمة: هذا البرنامج صار "one-shot" (يفرّغ كل الأحداث المتوفرة
    // حالياً ثم يخرج) بدل حلقة "while(1)" خلفية دائمة كان لازم تُشغَّل بـ"&".
    // السبب: تشغيله بالخلفية بالتوازي مع أوامر أخرى (memcat/lockinfo) على
    // نفس console الوحيد بxv6 كان يسبب تشابك/تلف حاد بالمخرجات (سطور JSON
    // متداخلة ببعضها)، ومحاولة "kill" ه لاحقاً ما كانت تضمن توقفه دائماً،
    // فكانت عمليات خلفية تتراكم وتستنزف جدول العمليات. نفس نمط memcat.c
    // بالضبط: استدعاء متكرر خفيف من الخارج (Xv6Controller) كل بضع ثوانٍ.
    for (;;) {
        // قراءة أحداث المعالج فقط
        int n_cs = csread(cs_ev, 8);
        if (n_cs <= 0)
            break;

        for (int i = 0; i < n_cs; i++) {
            // نوع الحدث 1 عادة ما يرمز لتغيير السياق (Context Switch)
            if (cs_ev[i].type == 1)
                print_cs_event(&cs_ev[i]);
        }
    }

    exit(0);
}