#include "CredentialStore.h"

CredentialStore::CredentialStore(QObject *parent)
    : QObject(parent)
    , m_settings(QStringLiteral("XV6EduTools"), QStringLiteral("XV6OSExplorer"))
{
    m_email = m_settings.value(QStringLiteral("auth/email")).toString();
    m_password = m_settings.value(QStringLiteral("auth/password")).toString();
}

void CredentialStore::remember(const QString &email, const QString &password)
{
    m_email = email;
    m_password = password;
    m_settings.setValue(QStringLiteral("auth/email"), email);
    m_settings.setValue(QStringLiteral("auth/password"), password);
    m_settings.sync();
    emit credentialsChanged();
}

void CredentialStore::forget()
{
    m_email.clear();
    m_password.clear();
    m_settings.remove(QStringLiteral("auth/email"));
    m_settings.remove(QStringLiteral("auth/password"));
    m_settings.sync();
    emit credentialsChanged();
}
