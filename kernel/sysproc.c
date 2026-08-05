#include "types.h"
#include "riscv.h"
#include "defs.h"
#include "param.h"
#include "memlayout.h"
#include "spinlock.h"
#include "proc.h"
#include "vm.h"
#include "procinfo.h"

uint64
sys_exit(void)
{
  int n;
  argint(0, &n);
  kexit(n);
  return 0;  // not reached
}

uint64
sys_getpid(void)
{
  return myproc()->pid;
}

uint64
sys_fork(void)
{
  return kfork();
}

uint64
sys_wait(void)
{
  uint64 p;
  argaddr(0, &p);
  return kwait(p);
}

uint64
sys_sbrk(void)
{
  uint64 addr;
  int t;
  int n;

  argint(0, &n);
  argint(1, &t);
  addr = myproc()->sz;

  if(t == SBRK_EAGER || n < 0) {
    if(growproc(n) < 0) {
      return -1;
    }
  } else {
    // Lazily allocate memory for this process: increase its memory
    // size but don't allocate memory. If the processes uses the
    // memory, vmfault() will allocate it.
    if(addr + n < addr)
      return -1;
    if(addr + n > TRAPFRAME)
      return -1;
    myproc()->sz += n;
  }
  return addr;
}

uint64
sys_pause(void)
{
  int n;
  uint ticks0;

  argint(0, &n);
  if(n < 0)
    n = 0;
  acquire(&tickslock);
  ticks0 = ticks;
  while(ticks - ticks0 < n){
    if(killed(myproc())){
      release(&tickslock);
      return -1;
    }
    sleep(&ticks, &tickslock);
  }
  release(&tickslock);
  return 0;
}

uint64
sys_kill(void)
{
  int pid;

  argint(0, &pid);
  return kkill(pid);
}

// return how many clock tick interrupts have occurred
// since start.
uint64
sys_uptime(void)
{
  uint xticks;

  acquire(&tickslock);
  xticks = ticks;
  release(&tickslock);
  return xticks;
}
uint64
sys_schedread(void)
{
  // الكود الخاص بكِ هنا
  return 0; 
}

// ---------------------------------------------------------------------------
// إحصائيات عمر النظام (proc.c) - عدّادات لعدد العمليات المُنشأة/المنتهية،
// تُحدَّث فعلياً بـallocproc()/kexit() (راجع proc.c). لا يوجد extern مشترك
// جاهز لهما بـproc.h، فأُعلنا محلياً هنا بنفس أسلوب الملف نفسه (extern
// forkret بأعلى proc.c مثلاً).
extern struct spinlock stats_lock;
extern uint64 total_procs_created;
extern uint64 total_procs_exited;

// سجل الأقفال العالمي (spinlock.c) - يملأه initlock() تلقائياً لكل قفل
// بالنظام لحظة إنشائه، وacquire()/release() (بنفس الملف) يحدّثان كل حقول
// pid/proc_name/acq_count/contention/last_hold_time/cpu_id لحظة كل حجز/تحرير.
// كل هذا كان جاهزاً ومُنفَّذاً فعلاً بـspinlock.c - الحلقة المفقودة الوحيدة
// كانت تعريض هذه البيانات لبرنامج المستخدم (lockinfo.c) عبر سيستم كول حقيقي.
extern struct spinlock *all_locks[];
extern int num_locks;

// اكتُشف بعد فحص مباشر لقاعدة البيانات (events.db): cpu_metrics عمرها شهرين
// كاملين، proc_stats/lock_metrics بالمثل - رغم كل تصحيحات بايثون/الكونسول
// بهذه الجلسة. السبب الحقيقي والنهائي: sys_getcpuinfo/sys_getprocstats/
// sys_getlockinfo كانت الثلاثة "return 0;" فقط (تعليق "الكود الخاص بكِ هنا" -
// تمبلت تمرين لسا ما تعبى) - لا تلمس بافر المستخدم إطلاقاً، فبرامج
// cpuinfo.c/lockinfo.c كانت تستقبل دايماً n=0 (وليس خطأ سالب، فلا يدخلوا
// حتى فرع الخطأ) وتطبع "cpus":[] وstats صفرية بالكامل بصمت تام. تحت، تنفيذ
// حقيقي لكل واحدة من الثلاثة.

uint64
sys_getcpuinfo(void)
{
  uint64 uaddr = 0;
  int max = 0;

  argaddr(0, &uaddr);
  argint(1, &max);

  if (max <= 0)
    return 0;
  if (max > NCPU)
    max = NCPU;

  int n = 0;
  for (int i = 0; i < max; i++) {
    // بنية واحدة صغيرة فقط (~70 بايت) على الـstack بكل دورة - وليس مصفوفة
    // كاملة NCPU مرة واحدة. نفس درس انهيار stack اللي صار بـuser/cpuinfo.c
    // (OUTBUF_SZ=4096 محلي) بهذه الجلسة، لكن هون أخطر إذا تكرر: هذا الـstack
    // كيرنلي (صفحة واحدة فقط لكل عملية - انظر proc_mapstacks بأعلى proc.c)
    // ومشترك بمسار تنفيذ حساس. بنية صغيرة + copyout فوري لكل عنصر = أأمن حل.
    struct cpu_info ci;
    memset(&ci, 0, sizeof(ci));
    ci.cpu = i;

    // قراءة لحظية best-effort لمؤشر العملية الحالية على هذا المعالج، بدون أي
    // قفل إضافي على مستوى cpus[i] نفسها (لا يوجد أصلاً بهذا الكيرنل) - مقبول
    // تماماً لسيستم كول مراقبة/إحصاء فقط، وليس مساراً حرجاً لصحة الجدولة.
    struct proc *p = cpus[i].proc;
    if (p != 0) {
      acquire(&p->lock);
      ci.active = (p->state == RUNNING) ? 1 : 0;
      ci.current_pid = p->pid;
      safestrcpy(ci.proc_name, p->name, sizeof(ci.proc_name));
      ci.current_state = (int)p->state;
      ci.last_pid = p->pid;
      ci.last_state = (int)p->state;
      // RISC-V ما فيها eip/esp حرفياً (تسميات x86) - أقرب مكافئ حقيقي متوفر
      // فعلاً هو سياق العملية المحفوظ (ra/sp) اللي بترجع تنفذ منه لما تُجدول
      // من جديد؛ هذا بالضبط قصد وجود هذين الحقلين أصلاً جنب current_pid.
      ci.context_eip = p->context.ra;
      ci.context_esp = p->context.sp;
      release(&p->lock);
      ci.busy_percent = ci.active ? 100 : 0;
    } else {
      ci.current_pid = -1;
      ci.last_pid = -1;
    }

    if (copyout(myproc()->pagetable, uaddr + (uint64)n * sizeof(ci), (char *)&ci, sizeof(ci)) < 0)
      return -1;
    n++;
  }

  return n;
}

uint64
sys_getprocstats(void)
{
  uint64 uaddr = 0;
  argaddr(0, &uaddr);

  // proc[] (جدول العمليات الكامل) معرّف بـproc.c بدون أي extern مشترك جاهز
  // بـproc.h لهذا الاسم بالذات - أضفناه هنا محلياً (نفس أسلوب extern forkret
  // المحلية أصلاً بأعلى proc.c).
  extern struct proc proc[NPROC];

  struct proc_stats st;
  memset(&st, 0, sizeof(st));

  acquire(&stats_lock);
  st.total_created = total_procs_created;
  st.total_exited = total_procs_exited;
  release(&stats_lock);

  for (struct proc *p = proc; p < &proc[NPROC]; p++) {
    acquire(&p->lock);
    int s = (int)p->state;
    if (s >= 0 && s < PROC_STATE_COUNT) {
      st.current_count[s]++;
      // unique_count = current_count هون عمداً (تبسيط مُوثَّق): تتبّع "كل PID
      // مرّ فعلياً بهذه الحالة عبر عمر النظام" الحقيقي يحتاج hook إضافي بكل
      // نقطة تغيير حالة بعدة دوال متفرقة (sleep/wakeup/scheduler/kexit) -
      // بينما الحقل الوحيد يلي فعلياً يستهلك unique_count حالياً هو
      // system.ever_running/ever_sleeping/ever_zombie بجدول cpu_metrics
      // (عرض ثانوي إضافي، ليس أي قيمة حرجة معروضة). لو احتجت لاحقاً دقة
      // تاريخية حقيقية هون، هاي أول نقطة تعديل.
      st.unique_count[s]++;
    }
    release(&p->lock);
  }

  if (copyout(myproc()->pagetable, uaddr, (char *)&st, sizeof(st)) < 0)
    return -1;

  return 0;
}

uint64
sys_getlockinfo(void)
{
  uint64 uaddr = 0;
  int max = 0;

  argaddr(0, &uaddr);
  argint(1, &max);

  if (max <= 0)
    return 0;

  int n = num_locks;
  if (n > max)
    n = max;

  int written = 0;
  for (int i = 0; i < n; i++) {
    struct spinlock *lk = all_locks[i];
    if (lk == 0 || lk->name == 0)
      continue;

    // بنية واحدة صغيرة فقط بالـstack، نفس منطق sys_getcpuinfo أعلاه.
    struct lock_info li;
    memset(&li, 0, sizeof(li));

    // قراءة لحظية بدون acquire(lk) عمداً: حجز كل قفل بالنظام فقط لقراءة
    // حقوله التوصيفية (موسومة "For debugging" أصلاً بـspinlock.h) قد يزاحم
    // أو - بأسوأ حال - يجمّد كود كيرنل آخر شغّال فعلياً بلحظة الفحص على ذاك
    // القفل بالضبط. مقبول 100% هون لأنها بيانات مراقبة فقط.
    safestrcpy(li.lock_name, lk->name, sizeof(li.lock_name));
    li.pid = lk->pid;
    li.hold_time = lk->last_hold_time;
    li.acq_count = lk->acq_count;
    safestrcpy(li.proc_name, lk->proc_name, sizeof(li.proc_name));
    li.cpu_id = lk->cpu_id;
    li.contention = lk->contention;

    if (copyout(myproc()->pagetable, uaddr + (uint64)written * sizeof(li), (char *)&li, sizeof(li)) < 0)
      return -1;
    written++;
  }

  return written;
}