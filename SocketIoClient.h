#ifndef SOCKETIOCLIENT_H
#define SOCKETIOCLIENT_H

#include <QObject>
#include <QWebSocket>
#include <QTimer>
#include <QJsonObject>
#include <QJsonValue>
#include <QtQml/qqmlregistration.h>

// ─────────────────────────────────────────────────────────────────────────
// SocketIoClient
// ─────────────────────────────────────────────────────────────────────────
// A minimal, dependency-free Socket.io v4 client built directly on top of
// QWebSocket. Qt has no first-party Socket.io module, and pulling in the
// full socket.io-client-cpp (and its uWebSockets/rapidjson deps) is heavy
// for what this app needs, so this class speaks just enough of the
// Engine.IO v4 / Socket.io v4 wire protocol to connect to the default
// namespace over the "websocket" transport (no long-polling fallback):
//
//   Engine.IO packet types (first character of every WS frame):
//     '0' open   - server handshake, sent once right after the WS opens
//     '2' ping   - server -> client keepalive, must be answered with '3'
//     '3' pong   - (client -> server only, we never receive it)
//     '4' message- wraps a Socket.io packet (see below)
//
//   Socket.io packet types (first character after stripping the leading '4'):
//     '0' CONNECT    - "40" (+ optional json) - join the default namespace
//     '1' DISCONNECT
//     '2' EVENT      - "42[\"eventName\", ...args]"
//
// This matches NestJS's @nestjs/websockets + socket.io@4 server as implemented
// in backend-dashboard/src/lesson-control/lesson-control.gateway.ts (the
// top-level project - NOT the older nested backend-dashboard/
// school-dashboard-backend/src copy, which has a simpler unauthenticated
// gateway with a different contract; make sure you're editing/reading the
// right one if the two ever drift further apart).
//
// Known events wired up here:
//   - joinSchoolRoom  (emitted by us, ack'd server-side by the gateway)
//   - lessonStatusChanged (received - drives the exam lockdown state machine)
//   - quizTimeExpired     (received - server-authoritative "time is up")
//   - forceLogout         (received - kick a duplicate session)
//
// AUTH: the running LessonControlGateway.handleConnection() requires a JWT on
// the socket handshake itself (checked BEFORE any @SubscribeMessage handler
// runs) - it reads client.handshake.auth.authorization / .token, and calls
// client.disconnect(true) if it's missing or invalid. That auth payload is
// carried in the Socket.io CONNECT packet body, i.e. "40{"token":"..."}"
// instead of a bare "40". Call setAuthToken() with the JWT from ApiClient
// BEFORE calling connectToServer(), or the socket will connect, ACK, and then
// immediately get disconnected with no further explanation (Engine.IO/Socket.io
// handshake succeeds, but Nest's own async handleConnection() check kicks the
// client right after).
// ─────────────────────────────────────────────────────────────────────────
class SocketIoClient : public QObject
{
    Q_OBJECT
    QML_ELEMENT

    Q_PROPERTY(bool connected READ isConnected NOTIFY connectionChanged)

public:
    explicit SocketIoClient(QObject *parent = nullptr);

    // Must be called with the JWT from ApiClient::accessToken() before
    // connectToServer() - see the AUTH note above. Stored so the automatic
    // reconnect loop can re-send it without the caller having to remember.
    Q_INVOKABLE void setAuthToken(const QString &token);

    // httpBaseUrl example: "http://localhost:3001" (converted to ws:// internally)
    Q_INVOKABLE void connectToServer(const QString &httpBaseUrl);
    Q_INVOKABLE void disconnectFromServer();
    Q_INVOKABLE void joinSchoolRoom(const QString &schoolId);
    Q_INVOKABLE void leaveSchoolRoom(const QString &schoolId);
    Q_INVOKABLE void emitEvent(const QString &eventName, const QJsonObject &payload = QJsonObject());

    bool isConnected() const { return m_socketIoConnected; }

signals:
    void connectionChanged();
    void connected();       // Socket.io namespace handshake finished (ready to emit)
    void disconnected();
    void joinedRoom(const QString &room);

    // Business events forwarded from LessonControlGateway.
    // examStartedAtMs is 0 if the server payload does not include it yet
    // (see NOTE above) - callers must treat 0 as "use local receipt time".
    void lessonStatusChanged(const QString &lessonName, const QString &status,
                              const QString &activeQuizId, qint64 examStartedAtMs);
    void quizTimeExpired(const QString &quizId);
    void forceLogout(const QString &reason);

    // Anything else the server sends that isn't special-cased above.
    void rawEventReceived(const QString &eventName, const QJsonValue &data);

private slots:
    void onWsConnected();
    void onWsDisconnected();
    void onWsErrorOccurred(QAbstractSocket::SocketError error);
    void onTextMessageReceived(const QString &message);
    void onReconnectTimerFired();

private:
    void handleSocketIoEventPacket(const QString &jsonArrayPayload);
    void sendRaw(const QString &frame);

    QWebSocket m_webSocket;
    QString m_httpBaseUrl;
    QString m_authToken;
    bool m_engineIoOpen = false;
    bool m_socketIoConnected = false;
    bool m_intentionalDisconnect = false;

    QTimer m_reconnectTimer;
    QString m_pendingSchoolIdToJoin;
};

#endif // SOCKETIOCLIENT_H
