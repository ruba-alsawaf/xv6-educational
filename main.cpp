#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QQmlContext>  // موديول مهم للربط بين C++ و QML
#include "dbmanager.h"
#include "chatbotclient.h" // 💡 استدعاء هيدر الشات بوت الجديد من فرع chat-bot-ui
#include "CoreEngineBackend.h"
#include "ApiClient.h"
#include "SocketIoClient.h"
#include "ExamController.h"
#include "CredentialStore.h"
#include <QDebug>

// Backend base URL. Change this in one place if the NestJS server's port
// changes again (it currently listens on 3001, not the NestJS default 3000 -
// check school-dashboard-backend's startup log / PORT env var if this ever
// stops matching).
static const QString kBackendBaseUrl = QStringLiteral("http://localhost:3001");

int main(int argc, char *argv[])
{
    QGuiApplication app(argc, argv);

    QQmlApplicationEngine engine;

    // 1. إنشاء الكائنات البرمجية وإعداد الاتصال بالداتابيز
    DbManager dbManager;
    ChatBotClient chatBotClient; // 💡 كائن الشات بوت الجديد
    CoreEngineBackend coreEngineBackend;

    // 1b. Live backend integration: REST auth/quizzes + Socket.io lockdown.
    ApiClient apiClient;
    SocketIoClient socketClient;
    ExamController examController;
    CredentialStore credentialStore;
    apiClient.setBaseUrl(kBackendBaseUrl);
    examController.attach(&apiClient, &socketClient);

    // As soon as the database-backed login succeeds, open the Socket.io
    // connection so the student can immediately receive lessonStatusChanged
    // broadcasts (quiz opening) and forceLogout notices.
    QObject::connect(&apiClient, &ApiClient::loginSucceeded, [&]() {
        qDebug() << "[main] loginSucceeded -> connecting Socket.io to" << kBackendBaseUrl;
        // The gateway requires this JWT on the handshake itself (see
        // SocketIoClient's AUTH note) - must be set before connectToServer().
        socketClient.setAuthToken(apiClient.accessToken());
        socketClient.connectToServer(kBackendBaseUrl);
    });

    // Once the Socket.io handshake completes, place the student in their
    // school's isolated room so lessonStatusChanged only reaches their school.
    QObject::connect(&socketClient, &SocketIoClient::connected, [&]() {
        qDebug() << "[main] socket connected -> joining school room for schoolId:" << apiClient.schoolId();
        socketClient.joinSchoolRoom(apiClient.schoolId());
    });

    // If the backend reports this account logged in elsewhere, drop the
    // in-memory session immediately. QML (Main.qml) separately listens to
    // SocketIoClient::forceLogout to show the message and return to LoginPage.
    QObject::connect(&socketClient, &SocketIoClient::forceLogout, [&](const QString &) {
        socketClient.disconnectFromServer();
        apiClient.logout();
    });

    // 2. تمرير الكائنات إلى الـ QML بأسماء مستعارة (Context Properties)
    engine.rootContext()->setContextProperty("dbManager", &dbManager);
    engine.rootContext()->setContextProperty("chatBotClient", &chatBotClient); // 💡 ربط الشات بوت بالواجهات
    engine.rootContext()->setContextProperty("backend", &coreEngineBackend);
    engine.rootContext()->setContextProperty("apiClient", &apiClient);
    engine.rootContext()->setContextProperty("socketClient", &socketClient);
    engine.rootContext()->setContextProperty("examController", &examController);
    engine.rootContext()->setContextProperty("credentialStore", &credentialStore);

    // 3. إعدادات محرك الـ QML والتحقق من سلامة تحميل الملفات
    QObject::connect(
        &engine,
        &QQmlApplicationEngine::objectCreationFailed,
        &app,
        []() { QCoreApplication::exit(-1); },
        Qt::QueuedConnection);

    // 4. تحميل التطبيق الأساسي (اسم الموديول مسجل في CMake بـ xv6ui)
    engine.loadFromModule("xv6ui", "Main");

    return app.exec();
}
