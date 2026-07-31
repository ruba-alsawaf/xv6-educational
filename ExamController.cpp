#include "ExamController.h"
#include "ApiClient.h"
#include "SocketIoClient.h"

#include <QDateTime>
#include <QDebug>

ExamController::ExamController(QObject *parent)
    : QObject(parent)
{
    m_ticker.setInterval(1000);
    connect(&m_ticker, &QTimer::timeout, this, &ExamController::onTick);
}

void ExamController::attach(ApiClient *apiClient, SocketIoClient *socketClient)
{
    m_api = apiClient;
    m_socket = socketClient;

    connect(m_socket, &SocketIoClient::lessonStatusChanged,
            this, &ExamController::onLessonStatusChanged);
    connect(m_socket, &SocketIoClient::quizTimeExpired,
            this, &ExamController::onQuizTimeExpired);

    connect(m_api, &ApiClient::quizLoaded, this, &ExamController::onQuizLoaded);
    connect(m_api, &ApiClient::quizLoadFailed, this, &ExamController::onQuizLoadFailed);
    connect(m_api, &ApiClient::quizSubmitted, this, &ExamController::onQuizSubmitted);
    connect(m_api, &ApiClient::quizSubmitFailed, this, &ExamController::onQuizSubmitFailed);
}

QString ExamController::formattedRemaining() const
{
    const int m = m_remainingSeconds / 60;
    const int s = m_remainingSeconds % 60;
    return QStringLiteral("%1:%2")
        .arg(m, 2, 10, QChar('0'))
        .arg(s, 2, 10, QChar('0'));
}

// ─────────────────────────────────────────────────────────────────────────
// Socket-driven state transitions
// ─────────────────────────────────────────────────────────────────────────
void ExamController::onLessonStatusChanged(const QString &lessonName, const QString &status,
                                            const QString &activeQuizId, qint64 examStartedAtMs)
{
    qDebug() << "[ExamController] lessonStatusChanged - lesson:" << lessonName
             << "status:" << status << "activeQuizId:" << activeQuizId
             << "examStartedAtMs:" << examStartedAtMs;

    if (status == QStringLiteral("QUIZ_OPEN") && !activeQuizId.isEmpty()) {
        if (m_examActive && m_activeQuizId == activeQuizId)
            return; // already locked into this exact quiz, ignore duplicate broadcast
        beginLockdown(lessonName, activeQuizId, examStartedAtMs);
        return;
    }

    // The School Admin moved the lesson away from QUIZ_OPEN (e.g. back to
    // LESSON_OPEN or LOCKED) while we were mid-exam - end the lockdown
    // WITHOUT showing a results screen, since nothing was submitted.
    if (m_examActive && lessonName == m_activeLessonName)
        cancelLockdown();
}

void ExamController::onQuizTimeExpired(const QString &quizId)
{
    // Server-authoritative override: if it names our quiz (or omits the id
    // entirely), force an immediate submission regardless of what the local
    // ticker currently reads.
    if (m_examActive && (quizId.isEmpty() || quizId == m_activeQuizId))
        submitNow();
}

// ─────────────────────────────────────────────────────────────────────────
// Lockdown lifecycle
// ─────────────────────────────────────────────────────────────────────────
void ExamController::beginLockdown(const QString &lessonName, const QString &quizId,
                                    qint64 examStartedAtMs)
{
    qDebug() << "[ExamController] beginLockdown - lesson:" << lessonName << "quizId:" << quizId;

    m_activeLessonName = lessonName;
    emit activeLessonNameChanged();

    m_activeQuizId = quizId;
    emit activeQuizIdChanged();

    // See the class-level comment: fall back to local receipt time if the
    // server hasn't sent examStartedAt yet.
    m_examStartedAtMs = examStartedAtMs > 0 ? examStartedAtMs : QDateTime::currentMSecsSinceEpoch();

    m_answers.clear();
    m_questions.clear();
    emit questionsChanged();

    m_loadError.clear();
    emit loadErrorChanged();

    m_lastResultSummary.clear();
    emit lastResultSummaryChanged();

    m_examFinished = false;
    emit examFinishedChanged();

    m_examActive = true;
    emit examActiveChanged();

    m_loadingQuestions = true;
    emit loadingQuestionsChanged();
    m_api->fetchQuizForLesson(lessonName);

    onTick();          // paint the correct remaining time immediately, don't wait 1s
    m_ticker.start();
}

void ExamController::cancelLockdown()
{
    m_ticker.stop();
    m_examActive = false;
    emit examActiveChanged();
    m_examFinished = false;
    emit examFinishedChanged();
}

void ExamController::finishExam(const QString &summary)
{
    m_ticker.stop();
    m_examActive = false;
    emit examActiveChanged();

    m_lastResultSummary = summary;
    emit lastResultSummaryChanged();

    m_examFinished = true;
    emit examFinishedChanged();
}

void ExamController::dismissFinishedScreen()
{
    m_examFinished = false;
    emit examFinishedChanged();
}

// ─────────────────────────────────────────────────────────────────────────
// Question loading
// ─────────────────────────────────────────────────────────────────────────
void ExamController::onQuizLoaded(const QVariantMap &quiz)
{
    // Guard against a stale response landing after the lockdown moved on
    // (e.g. two QUIZ_OPEN broadcasts arrived in quick succession).
    if (quiz.value("id").toString() != m_activeQuizId)
        return;

    m_loadingQuestions = false;
    emit loadingQuestionsChanged();

    // Backend now reports whether this student already has a graded submission
    // for this quiz (see QuizService.getQuizByLesson). If so, they get locked
    // straight to the results screen with their existing score instead of being
    // allowed to answer again - the server still rejects a second POST /submit
    // outright either way, but this avoids making them sit through a pointless
    // 60-minute exam only to be refused at the very end.
    const QVariantMap mySubmission = quiz.value("mySubmission").toMap();
    if (!mySubmission.isEmpty()) {
        const int score = mySubmission.value("score").toInt();
        qDebug() << "[ExamController] quiz already submitted by this student - score:" << score;
        finishExam(tr("You already completed this quiz. Your score: %1%.").arg(score));
        return;
    }

    m_questions = quiz.value("questions").toList();
    emit questionsChanged();
}

void ExamController::onQuizLoadFailed(const QString &message)
{
    m_loadingQuestions = false;
    emit loadingQuestionsChanged();

    m_loadError = message;
    emit loadErrorChanged();
}

// ─────────────────────────────────────────────────────────────────────────
// Answers + submission
// ─────────────────────────────────────────────────────────────────────────
void ExamController::setAnswer(const QString &questionId, const QString &answer)
{
    if (!m_examActive)
        return;
    m_answers[questionId] = answer;
}

void ExamController::submitNow()
{
    if (!m_examActive || m_submitting) {
        qDebug() << "[ExamController] submitNow() ignored - examActive:" << m_examActive
                 << "submitting:" << m_submitting;
        return;
    }

    qDebug() << "[ExamController] submitNow() - quizId:" << m_activeQuizId
             << "answers collected:" << m_answers.size();

    m_submitting = true;
    emit submittingChanged();
    m_ticker.stop(); // freeze the displayed clock at the moment of submission

    QVariantList answers;
    for (auto it = m_answers.constBegin(); it != m_answers.constEnd(); ++it) {
        QVariantMap entry;
        entry["questionId"] = it.key();
        entry["answer"] = it.value();
        answers.append(entry);
    }

    m_api->submitQuiz(m_activeQuizId, answers);
}

void ExamController::onQuizSubmitted(const QVariantMap &result)
{
    qDebug() << "[ExamController] onQuizSubmitted:" << result;

    m_submitting = false;
    emit submittingChanged();

    const int score = result.value("score").toInt();
    const int correct = result.value("correctCount").toInt();
    const int total = result.value("totalQuestions").toInt();

    finishExam(tr("Quiz submitted. Score: %1%% (%2 / %3 correct).")
                   .arg(score)
                   .arg(correct)
                   .arg(total));
}

void ExamController::onQuizSubmitFailed(const QString &message)
{
    qWarning() << "[ExamController] onQuizSubmitFailed:" << message;

    m_submitting = false;
    emit submittingChanged();

    // Per spec: even on failure, the interface must still return to a
    // locked/finished screen rather than silently reopening the exam.
    finishExam(tr("Submission failed: %1").arg(message));
}

// ─────────────────────────────────────────────────────────────────────────
// Clock tick - the actual anti-cheat timer
// ─────────────────────────────────────────────────────────────────────────
void ExamController::onTick()
{
    const qint64 elapsedMs = QDateTime::currentMSecsSinceEpoch() - m_examStartedAtMs;
    const int elapsedSeconds = static_cast<int>(elapsedMs / 1000);
    int remaining = kExamDurationSeconds - elapsedSeconds;
    if (remaining < 0)
        remaining = 0;

    if (remaining != m_remainingSeconds) {
        m_remainingSeconds = remaining;
        emit remainingSecondsChanged();
    }

    if (remaining <= 0)
        submitNow();
}
