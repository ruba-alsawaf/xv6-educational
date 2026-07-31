#ifndef APICLIENT_H
#define APICLIENT_H

#include <QObject>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QString>
#include <QVariantList>
#include <QVariantMap>
#include <QtQml/qqmlregistration.h>

// ─────────────────────────────────────────────────────────────────────────
// ApiClient
// ─────────────────────────────────────────────────────────────────────────
// Talks to the NestJS backend (school-dashboard-backend) over plain HTTP.
// Responsible for:
//   1. POST /auth/login              -> access_token + user (id/schoolId/...)
//   2. GET  /quizzes/lesson/:name    -> quiz + questions (no correct answers)
//   3. POST /quizzes/:id/submit      -> grading result
//
// The access token, studentId and schoolId are kept ONLY in memory (never
// written to disk), matching the "secure in-memory session" requirement.
// They are cleared as soon as logout() is called or the process exits.
//
// NOTE ON BACKEND CONTRACT (verified against
// school-dashboard-backend/src/auth/auth.service.ts):
//   The backend's /auth/login endpoint authenticates by EMAIL, not a
//   separate username field, and its response shape is:
//     { access_token: string, user: { id, username, email, name, role, schoolId } }
//   There is no separate top-level "studentId"/"schoolId" field - this class
//   maps user.id -> studentId and user.schoolId -> schoolId for you, so the
//   rest of the app can just read apiClient.studentId / apiClient.schoolId.
// ─────────────────────────────────────────────────────────────────────────
class ApiClient : public QObject
{
    Q_OBJECT
    QML_ELEMENT

    Q_PROPERTY(QString accessToken   READ accessToken   NOTIFY sessionChanged)
    Q_PROPERTY(QString studentId     READ studentId     NOTIFY sessionChanged)
    Q_PROPERTY(QString schoolId      READ schoolId      NOTIFY sessionChanged)
    Q_PROPERTY(QString username      READ username      NOTIFY sessionChanged)
    Q_PROPERTY(QString displayName   READ displayName   NOTIFY sessionChanged)
    Q_PROPERTY(QString role          READ role          NOTIFY sessionChanged)
    Q_PROPERTY(bool    isAuthenticated READ isAuthenticated NOTIFY sessionChanged)
    Q_PROPERTY(bool    isBusy        READ isBusy        NOTIFY busyChanged)

public:
    explicit ApiClient(QObject *parent = nullptr);

    // Change if the backend isn't running on the default localhost:3000.
    Q_INVOKABLE void setBaseUrl(const QString &url);
    QString baseUrl() const { return m_baseUrl; }

    QString accessToken() const   { return m_accessToken; }
    QString studentId() const     { return m_studentId; }
    QString schoolId() const      { return m_schoolId; }
    QString username() const      { return m_username; }
    QString displayName() const   { return m_displayName; }
    QString role() const          { return m_role; }
    bool isAuthenticated() const  { return !m_accessToken.isEmpty(); }
    bool isBusy() const           { return m_busyCount > 0; }

    // ── REST calls (all async - results delivered via signals below) ──────
    Q_INVOKABLE void login(const QString &email, const QString &password);
    Q_INVOKABLE void fetchQuizForLesson(const QString &lessonName);
    Q_INVOKABLE void submitQuiz(const QString &quizId, const QVariantList &answers);

    // Clears the in-memory session. Does NOT hit the network - the backend
    // has no /auth/logout endpoint at the time of writing, this simply
    // forgets the token client-side so subsequent requests are rejected
    // locally instead of leaking a stale Authorization header.
    Q_INVOKABLE void logout();

signals:
    void sessionChanged();
    void busyChanged();

    void loginSucceeded();
    void loginFailed(const QString &message);

    void quizLoaded(const QVariantMap &quiz);
    void quizLoadFailed(const QString &message);

    void quizSubmitted(const QVariantMap &result);
    void quizSubmitFailed(const QString &message);

private:
    QNetworkRequest jsonRequest(const QString &path) const;
    QNetworkRequest authorizedJsonRequest(const QString &path) const;
    void beginBusy();
    void endBusy();
    static QString extractErrorMessage(QNetworkReply *reply, const QByteArray &body);

    QNetworkAccessManager *m_manager;
    QString m_baseUrl = QStringLiteral("http://localhost:3001");

    QString m_accessToken;
    QString m_studentId;
    QString m_schoolId;
    QString m_username;
    QString m_displayName;
    QString m_role;

    int m_busyCount = 0;
};

#endif // APICLIENT_H
