#include <QByteArray>
#include <QAnyStringView>
#include <QList>
#include <QSharedPointer>
#include <QString>

#include <dlfcn.h>
#include <time.h>
#include <unistd.h>

namespace QmlJS {
class Context;
class Document;
struct DiagnosticMessage {
    QString message;
    int kind;
    quint32 offset, length, line, column;
};
}
Q_DECLARE_TYPEINFO(QmlJS::DiagnosticMessage, Q_RELOCATABLE_TYPE);

using ContextPtr = QSharedPointer<const QmlJS::Context>;
using DocumentPtr = QSharedPointer<const QmlJS::Document>;
using Messages = QList<QmlJS::DiagnosticMessage>;

extern "C" void *observeLibraryInfo(void *, const void *, const void *)
    asm("_ZNK5QmlJS8Snapshot11libraryInfoERKN5Utils8FilePathE");

void *observeLibraryInfo(void *result, const void *snapshot, const void *path)
{
    using Lookup = void *(*)(void *, const void *, const void *);
    using PathString = QString (*)(const void *);
    static void *library = dlopen("/app/lib/qtcreator/libQmlJS.so.4.8.2", RTLD_LAZY | RTLD_NOLOAD);
    static void *utils = dlopen("/app/lib/qtcreator/libUtils.so.4.8.2", RTLD_LAZY | RTLD_NOLOAD);
    static auto original = library ? reinterpret_cast<Lookup>(
        dlsym(library, "_ZNK5QmlJS8Snapshot11libraryInfoERKN5Utils8FilePathE")) : nullptr;
    static auto pathString = utils ? reinterpret_cast<PathString>(
        dlsym(utils, "_ZNK5Utils8FilePath14toUrlishStringEv")) : nullptr;
    if (!original || !pathString) {
        const char message[] = "Cannot find original QMLJS snapshot lookup\n";
        write(STDERR_FILENO, message, sizeof(message) - 1);
        _exit(125);
    }
    void *returned = original(result, snapshot, path);
    const QString name = pathString(path);
    if (name.endsWith(QLatin1String("/org/kde/kirigami/platform"))
        || name.endsWith(QLatin1String("/org/kde/kirigami/forms"))
        || name.endsWith(QLatin1String("/org/kde/kirigami/controls"))) {
        QByteArray line = "QMLJS_LOOKUP " + name.toUtf8() + " status="
                          + QByteArray::number(*static_cast<const int *>(result)) + '\n';
        write(STDERR_FILENO, line.constData(), line.size());
    }
    return returned;
}

extern "C" ContextPtr observeLink(void *, const DocumentPtr &, Messages *)
    asm("_ZN5QmlJS4LinkclERK14QSharedPointerIKNS_8DocumentEEP5QListINS_17DiagnosticMessageEE");

ContextPtr observeLink(void *link, const DocumentPtr &document, Messages *messages)
{
    using Link = ContextPtr (*)(void *, const DocumentPtr &, Messages *);
    using ComponentName = QString (*)(const QmlJS::Document *);
    static void *library = dlopen("/app/lib/qtcreator/libQmlJS.so.4.8.2", RTLD_LAZY | RTLD_NOLOAD);
    static auto original = library ? reinterpret_cast<Link>(
        dlsym(library, "_ZN5QmlJS4LinkclERK14QSharedPointerIKNS_8DocumentEEP5QListINS_17DiagnosticMessageEE")) : nullptr;
    static auto componentName = library ? reinterpret_cast<ComponentName>(
        dlsym(library, "_ZNK5QmlJS8Document13componentNameEv")) : nullptr;
    if (!original || !componentName) {
        const char message[] = "Cannot find original QMLJS linker\n";
        write(STDERR_FILENO, message, sizeof(message) - 1);
        _exit(125);
    }
    ContextPtr result = original(link, document, messages);
    if (document && messages) {
        timespec now{};
        clock_gettime(CLOCK_MONOTONIC, &now);
        QByteArray line = "QMLJS_LINK " + QByteArray::number(now.tv_sec) + " "
                          + componentName(document.data()).toUtf8() + " count="
                          + QByteArray::number(messages->size()) + ":";
        for (const auto &message : *messages)
            line += " [" + message.message.section(QLatin1Char('\n'), 0, 0).toUtf8() + "]";
        line += '\n';
        write(STDERR_FILENO, line.constData(), line.size());
    }
    return result;
}

QString QtPrivate::argToQString(QAnyStringView pattern, size_t count, const ArgBase **args)
{
    using Format = QString (*)(QAnyStringView, size_t, const ArgBase **);
    static auto original = reinterpret_cast<Format>(
        dlsym(RTLD_NEXT, "_ZN9QtPrivate12argToQStringE14QAnyStringViewmPPKNS_7ArgBaseE"));
    if (!original) {
        const char message[] = "Cannot find original Qt formatting function\n";
        write(STDERR_FILENO, message, sizeof(message) - 1);
        _exit(125);
    }
    QString result = original(pattern, count, args);
    if (result.startsWith(QLatin1String("Implicit import '"))) {
        timespec now{};
        clock_gettime(CLOCK_MONOTONIC, &now);
        QByteArray message = "QMLJS_DIAGNOSTIC " + QByteArray::number(now.tv_sec) + ": "
                             + result.toUtf8() + '\n';
        write(STDERR_FILENO, message.constData(), message.size());
    }
    return result;
}
