# Standby styling investigation

Evidence below is from Qt Design Studio 4.8.2 and its KDE SDK 6.10 runtime,
with isolated Designer configuration, data, cache and projects. It is not a
claim about other versions or every desktop configuration.

## Controls versus platform integration

An isolated trace with `QT_QUICK_CONTROLS_STYLE=org.kde.desktop` and
`QT_QUICK_CONTROLS_FALLBACK_STYLE=Basic` showed those exact variables in
Designer and its editor, render and preview Puppets. Puppet's QML import trace
resolved `Controls.CheckBox`, `Controls.Button` and `Controls.ComboBox` in
`Standby.ui.qml` to `qrc:/qt/qml/org/kde/desktop/*.qml`. With `Basic`, the
same types resolved to the Basic resource instead. This establishes actual
type resolution, not merely a requested environment value. The user also
observed different control styling interactively with the KDE variables.

The matching
[style selector](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/components/componentcore/changestyleaction.cpp)
has a fixed list without KDE. It looks for a project source file named by
the project's `QT_QUICK_CONTROLS_CONF`; if absent, it disables the selector
and displays Basic. If present, it edits that file and resets Puppet. This
project has no such configuration. The selector does not report the effective
environment-selected style, so its label is not evidence that Basic is
rendered. A config file also risks being edited by the selector and does not
reliably supersede an explicit style environment variable. The launcher
therefore uses the verified environment mechanism instead.

The
[Puppet environment builder](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/puppetenvironmentbuilder.cpp)
can override the style with a nonempty Designer Controls setting and has
separate handling for project config files and device pixel ratio. No
`QQuickStyle::setStyle()` call was found in the inspected Puppet startup
files; that is not an exhaustive search of all linked code. A user setting or
future version can change the outcome.

KDE Controls is separate from the Qt platform theme, Kirigami's platform
plugin and the Qt Widgets style. In the automatic **headless isolated** run,
Qt loaded `libqxdgdesktopportal.so`, while all three live Puppets mapped the
KDE Controls and Kirigami desktop platform libraries. With
`--kde-platform`, all three mapped `KDEPlasmaPlatformTheme6.so` instead.
Both choices are available in the installed runtime; an opened plugin metadata
file alone is not evidence that the plugin was loaded.

The matching
[Puppet startup](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/tools/qmlpuppet/qmlpuppet/qmlpuppet.cpp)
normally selects `QGuiApplication` for a non-`Desktop` Controls style.
In isolated comparisons, the three Puppets did **not** map
`/usr/lib/plugins/styles/breeze6.so` in that mode. A disposable project with
`widgetApp: true` caused the environment builder to request `QApplication`;
all three then mapped Breeze. Setting `QMLDESIGNER_FORCE_QAPPLICATION=true`
in the launch environment had the same observed effect. The opt-in
`--widget-app` uses that latter mechanism without editing the project.
Together with `--kde-platform`, it mapped KDE Controls, Kirigami desktop,
KDE platform and Breeze libraries in all three modes. Library mapping does
not prove pixel-perfect widget rendering or interactive stability.

An ordinary QML-engine probe at scale 1 measured grid unit 18, small spacing
4, large spacing 8 and DPR 1 under both automatic and forced KDE platform
themes. Its default label font changed from Sans Serif 9 pt to Noto Sans 10 pt
when forcing KDE. These are isolated headless values, not verified interactive
Puppet metrics or a promise about system settings. In the controlled preview,
actual window/card Kirigami roles matched the selected Breeze light and dark
schemes. A temporary Puppet/renderer completion probe saw initial black roles
before a window context was established, so it is not evidence of final
canvas colors. The true interactive font, final attached theme roles, icon
theme, DPI and canvas scaling still need inspection. No missing platform
library was established. An explicit application `QT_SCALE_FACTOR` and
Designer form-editor DPR are distinct; offscreen scale 1 is not desktop DPI.

The launcher isolates settings and does not force the host theme. `--kde-platform`
and `--widget-app` are optional until visually checked. Explicit light/dark
Designer selection is not implemented: isolated settings and portal behavior
have not been shown to reproduce the host scheme. The separate capture tool
uses the native runtime color schemes in temporary configuration and verifies
actual color roles.

## Comparison and icons

At 1060 x 700 logical pixels and scale 1, the isolated production preview and
prototype runtime shell use the same installed runtime, `org.kde.desktop`
Controls, KDE platform theme and explicit Breeze scheme. Light and dark
top/bottom PNGs and JSON role evidence can be regenerated with the commands in
the README. Under those conditions headings, cards, control styling and major
alignment are close, but not identical: sample app data, row heights and the
window icon differ. These captures do not establish that the Designer canvas
uses the same font, window context or platform style. Its editable root is the
content item; the runtime shell supplies the page, navigation and outer
`Kirigami.Units` margins. Missing shell context can therefore look like
missing margins on the canvas. Do not add arbitrary padding to compensate
without an equivalent-context comparison. Offscreen shadows, navigation
selection and outlines can differ from desktop rendering; see the production
preview README.

Production passes a backend-provided exported icon file or named theme icon
to `Kirigami.Icon`, falling back to `application-x-executable`. The preview
fixture resolves named icons through `QIcon.fromTheme`; it has no live exported
files. The prototype supplies the names `firefox` and `haruna` directly.
Neither corresponding application icon was found in the checked runtime/host
icon locations, and both appeared as generic files in the isolated captures.
This does not prove they are absent from every host icon theme or that a
particular Flatpak permission caused the absence. The prototype now uses
Kirigami's native `fallback` property with the theme's browser and multimedia
icons; the captured fallbacks are representative, not the apps' actual logos.
No live backend, copied application artwork or additional filesystem access
is required. The prototype window still uses a generic power icon.

## The 17 reported Designer warnings

The user supplied the following Issues-panel entries; none names prototype
QML. The matching
[notifier](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/project/projectstorageerrornotifier.cpp#L49-L56)
emits this wording when project storage cannot resolve a type name.
[Storage](https://github.com/qt-creator/qt-creator/blob/6a7efe3cb350ece7c6498d252350c09d50f1ecd8/src/plugins/qmldesigner/libs/designercore/projectstorage/projectstorage.cpp)
uses it for unresolved base, property and alias types. It is a static model
warning, not itself a Puppet runtime error. Exact failed resolution paths and
whether individual warnings persist after indexing have not been established.

| Reported file and missing name | Evidence / classification |
|---|---|
| AboutPage.qml: ScrollablePage | QML base resolution: `ScrollablePage` is exported by installed Kirigami controls; this file imports QtQuick and relies on its module context. |
| statefulappprivateplugin.qmltypes: AbstractKirigamiApplication | Metadata base resolution: the public stateful-app qmltypes exports that class. |
| FormAction.qml: FormEntry | QML base resolution: templates refer to `Forms.FormEntry`; the forms qmldir imports style-specific private modules which export it. |
| formcardplugin.qmltypes: KAboutComponent | C++ metadata property type; coreaddons metadata mentions the type. |
| KirigamiAddonsStatefulApp.qmltypes: QSortFilterProxyModel | C++ metadata property type; itemmodels metadata also describes it. |
| KirigamiLayouts.qmltypes: QList | C++ container metadata (`QList<QQuickItem*>`), not a missing QML file. |
| KirigamiPlatform.qmltypes: QPalette | C++ metadata property type on the platform theme. |
| componentsplugin.qmltypes: KConfig | C++ metadata property type. |
| OverlayDrawer.qml: Internal | QML/private-name resolution; the precise declaration and failed lookup remain unverified. |
| KirigamiControls.qmltypes: QList | C++ container metadata (`QList<QQuickItem*>`). |
| SonnetConfigPage.qml: Settings | Imported `org.kde.sonnet` type; the module and qmltypes are installed. |
| TreeViewDecoration.qml: KDescendantsProxyModel, twice | Imported `org.kde.kitemmodels` type; installed qmltypes exports it. |
| AboutItem.qml: Form, twice | QML forms resolution; the installed style-specific forms qmldirs export `Form`. |
| ShortcutsEditor.qml: KSortFilterProxyModel | Imported itemmodels type; installed qmltypes exports it. |
| StatefulWindow.qml: WindowStateSaver | Imported `org.kde.config` type; the module and qmltypes are installed. |

These are dependency-indexing/type-metadata or QML module-resolution
categories, not demonstrated defects in the prototype, missing mock backend
objects, or `.ui.qml` violations. Installed exports and QML references support
those classifications, but do not by themselves prove each warning is a
Designer bug rather than incomplete metadata or a missing transitive import.
A separate isolated copy with symlink overlays for `coreaddons`, `config`,
`sonnet` and `kitemmodels` was launched; the attempted automatic Issues
observer did not capture the panel warnings, so this is **inconclusive**
about whether extra overlays reduce them. No additional links are recommended
without a measured benefit.

The prototype loads and renders with native controls, and the earlier
interactive test confirmed Heading properties and native palette drops.
That does not exercise every warned module or property. In particular a
missing property/base type can limit Designer property editing or ancestry
and palette analysis even when the runtime works. No warning has been shown
to break Standby's layout, theme or insertion; neither is universal absence of
an effect proven. Do not suppress the diagnostics or modify installed metadata.
