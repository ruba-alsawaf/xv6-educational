#ifndef CREDENTIALSTORE_H
#define CREDENTIALSTORE_H

#include <QObject>
#include <QString>
#include <QSettings>
#include <QtQml/qqmlregistration.h>

// ─────────────────────────────────────────────────────────────────────────
// CredentialStore
// ─────────────────────────────────────────────────────────────────────────
// Persists the student's login email/password locally via QSettings (which
// maps to the platform's native per-user settings store: a plist under
// ~/Library/Preferences on macOS, the registry on Windows, an INI file under
// ~/.config on Linux) so LoginPage.qml can prefill the form on the next
// launch instead of making the student retype their credentials every time.
//
// SECURITY NOTE: this stores the password in PLAIN TEXT via QSettings, which
// is NOT encrypted at rest on disk. That is a deliberate, explicit tradeoff
// for this student kiosk app, requested as-is - it is not suitable for
// anything handling sensitive adult data. If this ever needs hardening,
// swap the storage backend for the OS keychain (e.g. via QtKeychain)
// without changing any of the public API below - callers only ever see
// savedEmail()/savedPassword()/remember()/forget().
// ─────────────────────────────────────────────────────────────────────────
class CredentialStore : public QObject
{
    Q_OBJECT
    QML_ELEMENT

    Q_PROPERTY(QString savedEmail READ savedEmail NOTIFY credentialsChanged)
    Q_PROPERTY(QString savedPassword READ savedPassword NOTIFY credentialsChanged)
    Q_PROPERTY(bool hasSavedCredentials READ hasSavedCredentials NOTIFY credentialsChanged)

public:
    explicit CredentialStore(QObject *parent = nullptr);

    QString savedEmail() const { return m_email; }
    QString savedPassword() const { return m_password; }
    bool hasSavedCredentials() const { return !m_email.isEmpty() && !m_password.isEmpty(); }

    // Called after a successful login when the student ticked "Remember me".
    Q_INVOKABLE void remember(const QString &email, const QString &password);

    // Called when the student unticks "Remember me" (or you want to wipe it).
    Q_INVOKABLE void forget();

signals:
    void credentialsChanged();

private:
    QSettings m_settings;
    QString m_email;
    QString m_password;
};

#endif // CREDENTIALSTORE_H
