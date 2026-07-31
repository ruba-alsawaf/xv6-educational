#ifndef EXAMCONTROLLER_H
#define EXAMCONTROLLER_H

#include <QObject>
#include <QTimer>
#include <QVariantList>
#include <QVariantMap>
#include <QMap>
#include <QtQml/qqmlregistration.h>

class ApiClient;
class SocketIoClient;

// ─────────────────────────────────────────────────────────────────────────
// ExamController
// ─────────────────────────────────────────────────────────────────────────
// The state machine behind the "Live Exam Lockdown & 1-Hour Strict Timer"
// feature. Bridges SocketIoClient (receives lessonStatusChanged /
// quizTimeExpired) and ApiClient (fetches/submits quiz data), and exposes a
// small, QML-friendly surface:
//
//   examActive        - true the instant QUIZ_OPEN arrives -> QML must show
//                        the full-screen lockdown view and hide everything else.
//   examFinished       - true after a submission (auto or manual) completes ->
//                        QML shows a locked "results" screen.
//   remainingSeconds   - ticks down every second, computed from examStartedAt
//                        (server timestamp when available) so a student can't
//                        just wind their system clock back to cheat.
//   questions          - the sanitized question list for the active quiz.
//
// Anti-cheat timing note: the current LessonControlGateway payload does not
// yet include an examStartedAt timestamp (verified against
// lesson-control.gateway.ts / schema.prisma - LessonControl has no such
// column today). This controller is written defensively: if the server ever
// adds `examStartedAt` to the lessonStatusChanged payload, SocketIoClient
// already forwards it and this class uses it as the anti-cheat baseline
// automatically. Until then it falls back to "the moment this client
// received the QUIZ_OPEN event", which is still resistant to a student
// changing their OWN clock (it's a local receive timestamp, not something
// they typed in), it just isn't synced across students who join at
// slightly different times.
// ─────────────────────────────────────────────────────────────────────────
class ExamController : public QObject
{
    Q_OBJECT
    QML_ELEMENT

    Q_PROPERTY(bool examActive READ examActive NOTIFY examActiveChanged)
    Q_PROPERTY(bool examFinished READ examFinished NOTIFY examFinishedChanged)
    Q_PROPERTY(int remainingSeconds READ remainingSeconds NOTIFY remainingSecondsChanged)
    Q_PROPERTY(QString formattedRemaining READ formattedRemaining NOTIFY remainingSecondsChanged)
    Q_PROPERTY(QVariantList questions READ questions NOTIFY questionsChanged)
    Q_PROPERTY(QString activeQuizId READ activeQuizId NOTIFY activeQuizIdChanged)
    Q_PROPERTY(QString activeLessonName READ activeLessonName NOTIFY activeLessonNameChanged)
    Q_PROPERTY(QString lastResultSummary READ lastResultSummary NOTIFY lastResultSummaryChanged)
    Q_PROPERTY(QString loadError READ loadError NOTIFY loadErrorChanged)
    Q_PROPERTY(bool submitting READ submitting NOTIFY submittingChanged)
    Q_PROPERTY(bool loadingQuestions READ loadingQuestions NOTIFY loadingQuestionsChanged)

public:
    explicit ExamController(QObject *parent = nullptr);

    // Must be called once from main.cpp after both collaborators exist.
    void attach(ApiClient *apiClient, SocketIoClient *socketClient);

    bool examActive() const { return m_examActive; }
    bool examFinished() const { return m_examFinished; }
    int remainingSeconds() const { return m_remainingSeconds; }
    QString formattedRemaining() const;
    QVariantList questions() const { return m_questions; }
    QString activeQuizId() const { return m_activeQuizId; }
    QString activeLessonName() const { return m_activeLessonName; }
    QString lastResultSummary() const { return m_lastResultSummary; }
    QString loadError() const { return m_loadError; }
    bool submitting() const { return m_submitting; }
    bool loadingQuestions() const { return m_loadingQuestions; }

public slots:
    // Called from QML each time the student picks/changes an answer.
    void setAnswer(const QString &questionId, const QString &answer);

    // "Finish exam" button - also invoked automatically on timeout/expiry.
    void submitNow();

    // Dismiss the post-exam results screen and return to the normal dashboard.
    void dismissFinishedScreen();

signals:
    void examActiveChanged();
    void examFinishedChanged();
    void remainingSecondsChanged();
    void questionsChanged();
    void activeQuizIdChanged();
    void activeLessonNameChanged();
    void lastResultSummaryChanged();
    void loadErrorChanged();
    void submittingChanged();
    void loadingQuestionsChanged();

private slots:
    void onLessonStatusChanged(const QString &lessonName, const QString &status,
                                const QString &activeQuizId, qint64 examStartedAtMs);
    void onQuizTimeExpired(const QString &quizId);
    void onQuizLoaded(const QVariantMap &quiz);
    void onQuizLoadFailed(const QString &message);
    void onQuizSubmitted(const QVariantMap &result);
    void onQuizSubmitFailed(const QString &message);
    void onTick();

private:
    void beginLockdown(const QString &lessonName, const QString &quizId, qint64 examStartedAtMs);
    void cancelLockdown();   // admin closed the quiz early - no results screen
    void finishExam(const QString &summary); // normal end - shows results screen

    ApiClient *m_api = nullptr;
    SocketIoClient *m_socket = nullptr;

    QTimer m_ticker;
    qint64 m_examStartedAtMs = 0;
    static constexpr int kExamDurationSeconds = 3600; // 60 minutes - per spec, fixed.

    bool m_examActive = false;
    bool m_examFinished = false;
    bool m_submitting = false;
    bool m_loadingQuestions = false;
    int m_remainingSeconds = kExamDurationSeconds;
    QVariantList m_questions;
    QString m_activeQuizId;
    QString m_activeLessonName;
    QString m_lastResultSummary;
    QString m_loadError;
    QMap<QString, QString> m_answers; // questionId -> selected answer text
};

#endif // EXAMCONTROLLER_H
