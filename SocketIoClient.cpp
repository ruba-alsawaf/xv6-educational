#include "SocketIoClient.h"

#include <QJsonDocument>
#include <QJsonArray>
#include <QUrl>
#include <QUrlQuery>
#include <QDateTime>
#include <QDebug>

namespace {
constexpr int kReconnectIntervalMs = 3000;
}

SocketIoClient::SocketIoClient(QObject *parent)
    : QObject(parent)
{
    connect(&m_webSocket, &QWebSocket::connected, this, &SocketIoClient::onWsConnected);
    connect(&m_webSocket, &QWebSocket::disconnected, this, &SocketIoClient::onWsDisconnected);
    connect(&m_webSocket, &QWebSocket::textMessageReceived,
            this, &SocketIoClient::onTextMessageReceived);
    connect(&m_webSocket, &QWebSocket::errorOccurred,
            this, &SocketIoClient::onWsErrorOccurred);

    m_reconnectTimer.setInterval(kReconnectIntervalMs);
    connect(&m_reconnectTimer, &QTimer::timeout, this, &SocketIoClient::onReconnectTimerFired);
}

void SocketIoClient::setAuthToken(const QString &token)
{
    m_authToken = token;
}

void SocketIoClient::connectToServer(const QString &httpBaseUrl)
{
    m_httpBaseUrl = httpBaseUrl;
    m_intentionalDisconnect = false;

    QUrl url(httpBaseUrl);
    url.setScheme(url.scheme() == "https" ? "wss" : "ws");
    url.setPath("/socket.io/");

    QUrlQuery query;
    query.addQueryItem("EIO", "4");             // Engine.IO protocol version 4 (Socket.io v4 client)
    query.addQueryItem("transport", "websocket"); // skip HTTP long-polling entirely
    url.setQuery(query);

    m_engineIoOpen = false;
    m_socketIoConnected = false;

    qDebug() << "[SocketIoClient] opening" << url.toString();
    m_webSocket.open(url);
}

void SocketIoClient::disconnectFromServer()
{
    m_intentionalDisconnect = true;
    m_reconnectTimer.stop();
    m_webSocket.close();
    m_authToken.clear(); // this is always an end-of-session call (logout/forceLogout)
}

void SocketIoClient::joinSchoolRoom(const QString &schoolId)
{
    if (!m_socketIoConnected) {
        // Handshake still in progress - remember and flush once CONNECT completes.
        qDebug() << "[SocketIoClient] joinSchoolRoom(" << schoolId << ") queued - not connected yet";
        m_pendingSchoolIdToJoin = schoolId;
        return;
    }

    if (schoolId.isEmpty())
        qWarning() << "[SocketIoClient] joinSchoolRoom called with an EMPTY schoolId - "
                       "this account's schoolId is probably null on the backend, the room "
                       "will be \"school_\" and will never match a real broadcast.";

    qDebug() << "[SocketIoClient] emitting joinSchoolRoom for schoolId:" << schoolId;
    QJsonObject payload;
    payload["schoolId"] = schoolId;
    emitEvent("joinSchoolRoom", payload);
}

void SocketIoClient::leaveSchoolRoom(const QString &schoolId)
{
    if (!m_socketIoConnected)
        return;

    QJsonObject payload;
    payload["schoolId"] = schoolId;
    emitEvent("leaveSchoolRoom", payload);
}

void SocketIoClient::emitEvent(const QString &eventName, const QJsonObject &payload)
{
    if (!m_socketIoConnected) {
        qWarning() << "[SocketIoClient] emitEvent(" << eventName << ") dropped - not connected";
        return;
    }

    QJsonArray packet;
    packet.append(eventName);
    if (!payload.isEmpty())
        packet.append(payload);

    const QString json = QString::fromUtf8(QJsonDocument(packet).toJson(QJsonDocument::Compact));
    // Socket.io EVENT packet ('2') wrapped in an Engine.IO message packet ('4').
    qDebug() << "[SocketIoClient] >>> send:" << ("42" + json);
    sendRaw("42" + json);
}

void SocketIoClient::sendRaw(const QString &frame)
{
    m_webSocket.sendTextMessage(frame);
}

// ─────────────────────────────────────────────────────────────────────────
// WebSocket transport lifecycle
// ─────────────────────────────────────────────────────────────────────────
void SocketIoClient::onWsConnected()
{
    // The raw WS pipe is up, but Socket.io isn't "connected" yet - we still
    // need the Engine.IO open handshake ('0...') followed by our CONNECT
    // packet ('40'), both handled in onTextMessageReceived().
    qDebug() << "[SocketIoClient] raw WebSocket connected, awaiting Engine.IO handshake…";
    m_reconnectTimer.stop();
}

void SocketIoClient::onWsDisconnected()
{
    qWarning() << "[SocketIoClient] disconnected - closeCode:" << m_webSocket.closeCode()
               << "closeReason:" << m_webSocket.closeReason()
               << "intentional:" << m_intentionalDisconnect;

    const bool wasConnected = m_socketIoConnected;
    m_engineIoOpen = false;
    m_socketIoConnected = false;
    emit connectionChanged();
    if (wasConnected)
        emit disconnected();

    if (!m_intentionalDisconnect)
        m_reconnectTimer.start();
}

void SocketIoClient::onWsErrorOccurred(QAbstractSocket::SocketError error)
{
    // Swallow - onWsDisconnected() will fire right after and drive the
    // reconnect timer. Logged via qWarning for diagnostics in Qt Creator's
    // Application Output pane.
    qWarning() << "[SocketIoClient] websocket error:" << error << m_webSocket.errorString();
}

void SocketIoClient::onReconnectTimerFired()
{
    if (!m_httpBaseUrl.isEmpty()) {
        qDebug() << "[SocketIoClient] reconnecting…";
        connectToServer(m_httpBaseUrl);
    }
}

// ─────────────────────────────────────────────────────────────────────────
// Protocol parsing
// ─────────────────────────────────────────────────────────────────────────
void SocketIoClient::onTextMessageReceived(const QString &message)
{
    if (message.isEmpty())
        return;

    qDebug() << "[SocketIoClient] <<< recv:" << message;

    const QChar engineIoType = message.at(0);
    const QString rest = message.mid(1);

    switch (engineIoType.toLatin1()) {
    case '0': { // Engine.IO "open" - handshake payload (sid, pingInterval, ...)
        m_engineIoOpen = true;

        // The running LessonControlGateway.handleConnection() requires a JWT
        // in the Socket.io CONNECT packet's auth payload (client.handshake.auth),
        // or it disconnects us right after this ACKs - see the header note.
        QString connectFrame = "40";
        if (!m_authToken.isEmpty()) {
            QJsonObject auth;
            auth["token"] = m_authToken;
            connectFrame += QString::fromUtf8(QJsonDocument(auth).toJson(QJsonDocument::Compact));
        } else {
            qWarning() << "[SocketIoClient] connecting WITHOUT an auth token - the server will "
                          "disconnect us immediately after the handshake ACK. Call setAuthToken() first.";
        }

        qDebug() << "[SocketIoClient] Engine.IO open received, sending Socket.io CONNECT:" << connectFrame;
        sendRaw(connectFrame);
        break;
    }

    case '2': // Engine.IO "ping" - must be answered immediately or the
              // server closes the connection after its pingTimeout elapses.
        sendRaw("3");
        break;

    case '4': { // Engine.IO "message" - wraps a Socket.io packet.
        if (rest.isEmpty())
            break;

        const QChar socketIoType = rest.at(0);
        const QString socketIoBody = rest.mid(1);

        switch (socketIoType.toLatin1()) {
        case '0': // Socket.io CONNECT ack - namespace handshake complete.
            qDebug() << "[SocketIoClient] Socket.io CONNECT ack received - handshake complete.";
            m_socketIoConnected = true;
            emit connectionChanged();
            emit connected();
            if (!m_pendingSchoolIdToJoin.isEmpty()) {
                joinSchoolRoom(m_pendingSchoolIdToJoin);
                m_pendingSchoolIdToJoin.clear();
            }
            break;
        case '1': // Socket.io DISCONNECT
            qWarning() << "[SocketIoClient] Socket.io DISCONNECT packet received.";
            m_socketIoConnected = false;
            emit connectionChanged();
            emit disconnected();
            break;
        case '2': // Socket.io EVENT - socketIoBody is a JSON array: ["name", ...args]
            handleSocketIoEventPacket(socketIoBody);
            break;
        case '4': // Socket.io ERROR (e.g. namespace connect refused)
            qWarning() << "[SocketIoClient] Socket.io ERROR packet:" << socketIoBody;
            break;
        default:
            qDebug() << "[SocketIoClient] unhandled Socket.io packet type:" << socketIoType << socketIoBody;
            break;
        }
        break;
    }

    default:
        // '1' (close), '3' (pong - never sent to us), '5'/'6' (upgrade/noop):
        // nothing to do for a websocket-only client.
        break;
    }
}

void SocketIoClient::handleSocketIoEventPacket(const QString &jsonArrayPayload)
{
    const QJsonDocument doc = QJsonDocument::fromJson(jsonArrayPayload.toUtf8());
    if (!doc.isArray() || doc.array().isEmpty()) {
        qWarning() << "[SocketIoClient] EVENT packet was not a non-empty JSON array:" << jsonArrayPayload;
        return;
    }

    const QJsonArray arr = doc.array();
    const QString eventName = arr.at(0).toString();
    const QJsonValue data = arr.size() > 1 ? arr.at(1) : QJsonValue();
    const QJsonObject obj = data.toObject();

    qDebug() << "[SocketIoClient] EVENT received:" << eventName << "data:" << data;

    if (eventName == "lessonStatusChanged") {
        const QString lessonName = obj.value("lessonName").toString();
        const QString status = obj.value("status").toString();
        const QString activeQuizId = obj.value("activeQuizId").toString();

        // examStartedAt is not part of the current backend payload (see the
        // header note) - accept it defensively in whatever shape the server
        // eventually sends it: an epoch-ms number, or an ISO-8601 string.
        qint64 examStartedAtMs = 0;
        const QJsonValue startedAt = obj.value("examStartedAt");
        if (startedAt.isDouble()) {
            examStartedAtMs = static_cast<qint64>(startedAt.toDouble());
        } else if (startedAt.isString()) {
            const QDateTime dt = QDateTime::fromString(startedAt.toString(), Qt::ISODateWithMs);
            if (dt.isValid())
                examStartedAtMs = dt.toMSecsSinceEpoch();
        }

        emit lessonStatusChanged(lessonName, status, activeQuizId, examStartedAtMs);
        return;
    }

    if (eventName == "quizTimeExpired") {
        emit quizTimeExpired(obj.value("quizId").toString());
        return;
    }

    if (eventName == "forceLogout") {
        const QString reason = obj.contains("reason")
            ? obj.value("reason").toString()
            : tr("Your account was signed in on another device.");
        emit forceLogout(reason);
        return;
    }

    emit rawEventReceived(eventName, data);
}
