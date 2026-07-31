#include "ApiClient.h"

#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonArray>
#include <QJsonValue>
#include <QUrl>
#include <QDebug>

ApiClient::ApiClient(QObject *parent)
    : QObject(parent), m_manager(new QNetworkAccessManager(this))
{
}

void ApiClient::setBaseUrl(const QString &url)
{
    // Strip a trailing slash so path concatenation below stays simple.
    m_baseUrl = url.endsWith('/') ? url.chopped(1) : url;
}

QNetworkRequest ApiClient::jsonRequest(const QString &path) const
{
    QNetworkRequest request{ QUrl(m_baseUrl + path) };
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");
    return request;
}

QNetworkRequest ApiClient::authorizedJsonRequest(const QString &path) const
{
    QNetworkRequest request = jsonRequest(path);
    // JwtStrategy on the backend uses ExtractJwt.fromAuthHeaderAsBearerToken(),
    // so this exact header format is required.
    request.setRawHeader("Authorization", "Bearer " + m_accessToken.toUtf8());
    return request;
}

void ApiClient::beginBusy()
{
    if (m_busyCount++ == 0)
        emit busyChanged();
}

void ApiClient::endBusy()
{
    if (--m_busyCount <= 0) {
        m_busyCount = 0;
        emit busyChanged();
    }
}

QString ApiClient::extractErrorMessage(QNetworkReply *reply, const QByteArray &body)
{
    // Nest's default HttpExceptionFilter returns { statusCode, message, error }.
    // "message" can be a string OR an array of validation errors - handle both.
    const QJsonDocument doc = QJsonDocument::fromJson(body);
    if (doc.isObject()) {
        const QJsonValue msg = doc.object().value("message");
        if (msg.isString())
            return msg.toString();
        if (msg.isArray()) {
            QStringList parts;
            for (const QJsonValue &v : msg.toArray())
                parts << v.toString();
            return parts.join(", ");
        }
    }
    return reply->errorString();
}

// ─────────────────────────────────────────────────────────────────────────
// 1. Authentication
// ─────────────────────────────────────────────────────────────────────────
void ApiClient::login(const QString &email, const QString &password)
{
    QJsonObject body;
    body["email"] = email;
    body["password"] = password;

    const QUrl url = jsonRequest("/auth/login").url();
    qDebug() << "[ApiClient] POST" << url.toString();

    beginBusy();
    QNetworkReply *reply = m_manager->post(jsonRequest("/auth/login"),
                                            QJsonDocument(body).toJson(QJsonDocument::Compact));

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        endBusy();
        reply->deleteLater();

        const QByteArray raw = reply->readAll();
        const int httpStatus = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();

        qDebug() << "[ApiClient] /auth/login reply - networkError:" << reply->error()
                  << "httpStatus:" << httpStatus << "body:" << raw;

        if (reply->error() != QNetworkReply::NoError) {
            const QString msg = extractErrorMessage(reply, raw);
            qWarning() << "[ApiClient] login failed:" << msg;
            emit loginFailed(msg);
            return;
        }

        const QJsonDocument doc = QJsonDocument::fromJson(raw);
        if (!doc.isObject() || !doc.object().contains("access_token")) {
            qWarning() << "[ApiClient] login: unexpected response shape:" << raw;
            emit loginFailed(tr("Unexpected response from server."));
            return;
        }

        const QJsonObject root = doc.object();
        const QJsonObject user = root.value("user").toObject();

        m_accessToken = root.value("access_token").toString();
        m_studentId   = user.value("id").toString();
        m_schoolId    = user.value("schoolId").toString();
        m_username    = user.value("username").toString();
        m_displayName = user.value("name").toString();
        m_role        = user.value("role").toString();

        qDebug() << "[ApiClient] login succeeded - studentId:" << m_studentId
                  << "schoolId:" << m_schoolId << "role:" << m_role;

        emit sessionChanged();
        emit loginSucceeded();
    });
}

void ApiClient::logout()
{
    m_accessToken.clear();
    m_studentId.clear();
    m_schoolId.clear();
    m_username.clear();
    m_displayName.clear();
    m_role.clear();
    emit sessionChanged();
}

// ─────────────────────────────────────────────────────────────────────────
// 2. Fetch quiz questions (correct answers are never sent by the backend)
// ─────────────────────────────────────────────────────────────────────────
void ApiClient::fetchQuizForLesson(const QString &lessonName)
{
    if (!isAuthenticated()) {
        emit quizLoadFailed(tr("Not authenticated."));
        return;
    }

    qDebug() << "[ApiClient] GET /quizzes/lesson/" + lessonName;

    beginBusy();
    QNetworkReply *reply = m_manager->get(authorizedJsonRequest("/quizzes/lesson/" + lessonName));

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        endBusy();
        reply->deleteLater();

        const QByteArray raw = reply->readAll();
        qDebug() << "[ApiClient] quiz fetch reply - networkError:" << reply->error() << "body:" << raw;

        if (reply->error() != QNetworkReply::NoError) {
            emit quizLoadFailed(extractErrorMessage(reply, raw));
            return;
        }

        const QJsonDocument doc = QJsonDocument::fromJson(raw);
        if (!doc.isObject()) {
            emit quizLoadFailed(tr("Unexpected quiz response."));
            return;
        }

        emit quizLoaded(doc.object().toVariantMap());
    });
}

// ─────────────────────────────────────────────────────────────────────────
// 3. Submit answers for grading
// ─────────────────────────────────────────────────────────────────────────
void ApiClient::submitQuiz(const QString &quizId, const QVariantList &answers)
{
    if (!isAuthenticated()) {
        emit quizSubmitFailed(tr("Not authenticated."));
        return;
    }

    // Matches SubmitQuizDto: { answers: [{ questionId, answer }] }
    QJsonArray answersArray;
    for (const QVariant &v : answers) {
        const QVariantMap m = v.toMap();
        QJsonObject entry;
        entry["questionId"] = m.value("questionId").toString();
        entry["answer"] = m.value("answer").toString();
        answersArray.append(entry);
    }

    QJsonObject body;
    body["answers"] = answersArray;

    qDebug() << "[ApiClient] POST /quizzes/" + quizId + "/submit body:"
             << QJsonDocument(body).toJson(QJsonDocument::Compact);

    beginBusy();
    QNetworkReply *reply = m_manager->post(
        authorizedJsonRequest("/quizzes/" + quizId + "/submit"),
        QJsonDocument(body).toJson(QJsonDocument::Compact));

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        endBusy();
        reply->deleteLater();

        const QByteArray raw = reply->readAll();
        const int httpStatus = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();

        qDebug() << "[ApiClient] submit reply - networkError:" << reply->error()
                  << "httpStatus:" << httpStatus << "body:" << raw;

        if (reply->error() != QNetworkReply::NoError) {
            const QString msg = extractErrorMessage(reply, raw);
            qWarning() << "[ApiClient] submit failed:" << msg;
            emit quizSubmitFailed(msg);
            return;
        }

        const QJsonDocument doc = QJsonDocument::fromJson(raw);
        if (!doc.isObject()) {
            qWarning() << "[ApiClient] submit: unexpected response shape:" << raw;
            emit quizSubmitFailed(tr("Unexpected submit response."));
            return;
        }

        emit quizSubmitted(doc.object().toVariantMap());
    });
}
