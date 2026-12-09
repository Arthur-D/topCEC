#include <QStringList>

#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>

namespace QmlDesigner {
class ProjectStorageUpdater
{
public:
    struct Update {
        QStringList qtDirectories;
        const QString propertyEditorResourcesPath;
        const QStringList typeAnnotationPaths;
        QString projectDirectory;
    };

    void update(Update update);
};

void ProjectStorageUpdater::update(Update update)
{
    using Function = void (*)(ProjectStorageUpdater *, Update);
    void *library = dlopen("/app/lib/qtcreator/libQmlDesignerCore.so.4.8.2",
                           RTLD_NOW | RTLD_NOLOAD);
    auto original = library ? reinterpret_cast<Function>(
        dlsym(library, "_ZN11QmlDesigner21ProjectStorageUpdater6updateENS0_6UpdateE")) : nullptr;
    const char *path = std::getenv("PALETTE_DIAGNOSTIC_ROOT");
    if (!original || !path || !*path) {
        std::fputs("Palette diagnostic: missing updater or annotation root\n", stderr);
        std::abort();
    }

    Update augmented{update.qtDirectories,
                     update.propertyEditorResourcesPath,
                     update.typeAnnotationPaths + QStringList{QString::fromLocal8Bit(path)},
                     update.projectDirectory};
    std::fprintf(stderr, "Palette diagnostic annotation root: %s\n", path);
    original(this, augmented);
}
}
