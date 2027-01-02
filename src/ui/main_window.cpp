#include "ui/main_window.h"

#include "ui/map_view.h"
#include "ui/tile_palette.h"
#include "ui/mini_map.h"
#include "io/eud.h"

#include "ui/eud_build_dialog.h"
#include "ui/eud_calculator.h"
#include "ui/object_tree.h"
#include "ui/log_panel.h"
#include "ui/sound_player.h"
#include "ui/briefing_editor.h"
#include "ui/brush_palette.h"
#include "ui/code_editor_pane.h"
#include "ui/location_editor.h"
#include "ui/preset_editor.h"
#include "ui/settings_dialogs.h"
#include "ui/sound_editor.h"
#include "ui/string_editor.h"
#include "ui/switch_editor.h"
#include "ui/trigger_editor.h"
#include "ui/unit_palette.h"

#include <QAction>
#include <QActionGroup>
#include <QKeySequence>
#include <QApplication>
#include <QGridLayout>
#include <QInputDialog>
#include <QHeaderView>
#include <QTableWidget>
#include <QGroupBox>
#include <QTimer>
#include <QStandardPaths>
#include <QDesktopServices>
#include <QDateTime>
#include <QDir>
#include <QUrl>
#include <QListWidget>
#include <QSettings>

#include <algorithm>
#include <cmath>
#include <QSplitter>
#include <QApplication>
#include <QCloseEvent>
#include <QFile>
#include <QFileDialog>
#include <QFileInfo>
#include <QTabBar>
#include <QCheckBox>
#include <QColorDialog>
#include <QComboBox>
#include <QLineEdit>
#include <QSpinBox>
#include <QFormLayout>
#include <QLabel>
#include <QMenu>
#include <QMenuBar>
#include <QDialog>
#include <QDockWidget>
#include <QDialogButtonBox>
#include <QPushButton>
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QStatusBar>
#include <QTreeWidget>
#include <QVBoxLayout>
#include <QWidget>

namespace splash::ui {
namespace {

constexpr const char * kAppName = "Splash Editor";

/// StarCraft 설치 경로를 기억해 두는 설정 키.
constexpr const char * kInstallPathKey = "installPath";

/// 지난번에 불러온 EUD 오프셋 표. 그 파일은 라이선스 표기가 없어 함께
/// 배포하지 않으므로, 어디에 두었는지만 기억해 둔다.
constexpr const char * kEudOffsetDatabaseKey = "eudOffsetDatabase";

/// 열기/저장 대화상자에서 쓸 필터.
QString mapFilter()
{
    return QObject::tr(
        "StarCraft 맵 (*.scm *.scx *.chk);;"
        "StarCraft 맵 (*.scm);;"
        "Brood War 맵 (*.scx);;"
        "시나리오 청크 (*.chk);;"
        "모든 파일 (*)");
}

QString orDash(const std::string & value)
{
    return value.empty() ? QStringLiteral("—") : QString::fromStdString(value);
}

} // namespace

MainWindow::MainWindow(QWidget * parent) : QMainWindow(parent)
{
    // 맵이 하나도 없는 상태를 만들지 않는다 — 빈 문서로 시작한다.
    documents_.push_back(std::make_unique<chk::MapDocument>());

    buildCentralWidget();
    buildMenus();
    refreshFromDocument();
    resize(960, 640);

    // 하단 로그가 맵을 너무 많이 먹지 않게, 처음 높이는 짧게 둔다.
    if (logPanel_ != nullptr)
        resizeDocks({logPanel_}, {140}, Qt::Vertical);

    // 지난번에 지정한 설치 폴더가 있으면 조용히 읽는다.
    loadTilesetFrom(QSettings().value(kInstallPathKey).toString(), /*announce*/ false);

    // EUD 오프셋 표도 마찬가지다. 파일이 없어졌으면 설정을 지우고 넘어간다 —
    // 시작할 때마다 경고를 내밀 일은 아니다.
    if (const QString path = QSettings().value(kEudOffsetDatabaseKey).toString();
        !path.isEmpty())
    {
        if (!io::eud::loadOffsetDatabase(path.toStdString()))
            QSettings().remove(kEudOffsetDatabaseKey);
    }
    else
    {
        io::eud::loadOffsetDatabaseFromEnvironment();
    }
}

MainWindow::~MainWindow() = default;

chk::MapDocument & MainWindow::document()
{
    return *documents_[static_cast<std::size_t>(currentDocument_)];
}

const chk::MapDocument & MainWindow::document() const
{
    return *documents_[static_cast<std::size_t>(currentDocument_)];
}

int MainWindow::addDocumentTab()
{
    documents_.push_back(std::make_unique<chk::MapDocument>());
    const int index = static_cast<int>(documents_.size()) - 1;

    if (tabs_ != nullptr)
        tabs_->addTab(tr("새 맵"));

    return index;
}

void MainWindow::switchToDocument(int index)
{
    if (index < 0 || index >= static_cast<int>(documents_.size()))
        return;

    currentDocument_ = index;

    if (tabs_ != nullptr && tabs_->currentIndex() != index)
        tabs_->setCurrentIndex(index);

    mapView_->setDocument(&document());
    mapView_->refresh();
    miniMap_->setDocument(&document());
    refreshFromDocument();
    refreshProblemList();
}

void MainWindow::closeDocumentTab(int index)
{
    if (index < 0 || index >= static_cast<int>(documents_.size()))
        return;

    // 마지막 하나는 닫는 대신 비운다 — 맵 없는 상태를 따로 다루지 않는다.
    if (documents_.size() == 1)
    {
        documents_[0] = std::make_unique<chk::MapDocument>();
        currentDocument_ = 0;
        if (tabs_ != nullptr)
            tabs_->setTabText(0, tr("새 맵"));
        switchToDocument(0);
        return;
    }

    documents_.erase(documents_.begin() + index);
    if (tabs_ != nullptr)
        tabs_->removeTab(index);

    currentDocument_ = std::min(currentDocument_, static_cast<int>(documents_.size()) - 1);
    switchToDocument(currentDocument_);
}

void MainWindow::refreshTabText(int index)
{
    if (tabs_ == nullptr || index < 0 || index >= tabs_->count())
        return;

    const auto & doc = *documents_[static_cast<std::size_t>(index)];

    QString label = doc.isOpen()
        ? QFileInfo(QString::fromStdString(doc.filePath())).fileName()
        : tr("새 맵");
    if (label.isEmpty())
        label = tr("새 맵");
    if (doc.isModified())
        label += QStringLiteral(" *");

    tabs_->setTabText(index, label);
}

void MainWindow::buildCentralWidget()
{
    mapView_ = new MapView(this);
    mapView_->setDocument(&document());
    mapView_->setTileset(&tileset_);

    connect(mapView_, &MapView::documentEdited, this, &MainWindow::onDocumentEdited);
    connect(mapView_, &MapView::selectionChanged, this, &MainWindow::onSelectionChanged);
    connect(mapView_, &MapView::unitActivated, this,
            [this](int) { onUnitProperties(); });

    soundPlayer_ = new SoundPlayer(this);
    connect(mapView_, &MapView::unitPlaced, this, [this](std::uint16_t unitType) {
        if (tileset_.hasUnitGraphics())
            soundPlayer_->play(tileset_.unitSound(unitType));
    });
    connect(mapView_, &MapView::brushTileChanged, this, [this](std::uint16_t tileId) {
        // 맵에서 스포이드로 집으면 팔레트 선택도 따라간다.
        if (tilePalette_ != nullptr)
            tilePalette_->setSelectedTile(tileId);
        statusBar()->showMessage(tr("브러시 타일: %1").arg(tileId), 3000);
    });

    auto * side = new QWidget(this);
    auto * outer = new QVBoxLayout(side);

    // 미니맵은 정보 패널 맨 위에 둔다 — 맵 전체를 보며 옮겨 다니는 용도다.
    miniMap_ = new MiniMap(side);
    miniMap_->setDocument(&document());
    miniMap_->setTileset(&tileset_);
    outer->addWidget(miniMap_);

    connect(miniMap_, &MiniMap::navigationRequested, this, [this](const QPointF & at) {
        mapView_->centerOnMap(at);
    });
    connect(mapView_, &MapView::viewportMoved, this, [this] {
        miniMap_->setViewportRect(mapView_->visibleMapRect());
    });

    auto * form = new QFormLayout();
    form->setLabelAlignment(Qt::AlignRight);

    nameValue_    = new QLabel(side);
    sizeValue_    = new QLabel(side);
    tilesetValue_ = new QLabel(side);
    versionValue_ = new QLabel(side);
    countsValue_  = new QLabel(side);
    pathValue_    = new QLabel(side);

    // 긴 경로/이름이 창을 늘리지 않도록.
    for (QLabel * label : {nameValue_, tilesetValue_, versionValue_, countsValue_, pathValue_})
    {
        label->setTextInteractionFlags(Qt::TextSelectableByMouse);
        label->setWordWrap(true);
    }

    form->addRow(tr("이름"),      nameValue_);
    form->addRow(tr("크기"),      sizeValue_);
    form->addRow(tr("타일셋"),    tilesetValue_);
    form->addRow(tr("버전"),      versionValue_);
    form->addRow(tr("내용"),      countsValue_);
    form->addRow(tr("경로"),      pathValue_);

    outer->addLayout(form);
    outer->addStretch();

    auto * splitter = new QSplitter(Qt::Horizontal, this);
    splitter->addWidget(mapView_);
    splitter->addWidget(side);
    splitter->setStretchFactor(0, 1); // 맵이 주인공이다
    splitter->setStretchFactor(1, 0);
    splitter->setSizes({640, 280});

    // 여러 맵을 함께 열어 두고 탭으로 오간다.
    tabs_ = new QTabBar(this);
    tabs_->setTabsClosable(true);
    tabs_->setMovable(false);
    tabs_->setExpanding(false);
    tabs_->setDocumentMode(true);
    tabs_->addTab(tr("새 맵"));

    connect(tabs_, &QTabBar::currentChanged, this, [this](int index) {
        if (index >= 0 && index != currentDocument_)
            switchToDocument(index);
    });
    connect(tabs_, &QTabBar::tabCloseRequested, this, [this](int index) {
        // 닫기 전에 저장을 물어야 하므로 그 탭으로 옮겨 놓고 확인한다.
        switchToDocument(index);
        if (!confirmDiscardChanges())
            return;
        closeDocumentTab(index);
    });

    auto * central = new QWidget(this);
    auto * centralLayout = new QVBoxLayout(central);
    centralLayout->setContentsMargins(0, 0, 0, 0);
    centralLayout->setSpacing(0);
    centralLayout->addWidget(tabs_);
    centralLayout->addWidget(splitter, 1);

    setCentralWidget(central);

    // 지형 타일 팔레트는 도크로 둔다 — 지형 작업을 할 때만 열어 두면 된다.
    auto * terrainPanel = new QWidget(this);
    auto * terrainLayout = new QVBoxLayout(terrainPanel);
    terrainLayout->setContentsMargins(4, 4, 4, 4);

    // 지형을 놓는 방식. SCMDraft 와 같은 세 가지다.
    auto * modeBox = new QComboBox(terrainPanel);
    modeBox->addItem(tr("Isometric — 절벽·해안 자동 연결"),
                     int(MapView::TerrainMode::Isometric));
    modeBox->addItem(tr("Rectangular — 브러시 크기로 칠하기"),
                     int(MapView::TerrainMode::Rectangular));
    modeBox->addItem(tr("Subtile — 한 칸씩 정밀하게"),
                     int(MapView::TerrainMode::Subtile));
    // 두대드는 지형 모드가 아니라 따로 놓는 물체라 -1 로 구분한다.
    modeBox->addItem(tr("두대드 — 나무·바위 같은 지형 장식"), -1);
    modeBox->setCurrentIndex(1); // Rectangular

    tilePalette_ = new TilePalette(terrainPanel);
    tilePalette_->setTileset(&tileset_);

    terrainLayout->addWidget(modeBox);
    terrainLayout->addWidget(tilePalette_, 1);

    connect(modeBox, &QComboBox::currentIndexChanged, this, [this, modeBox](int) {
        const int value = modeBox->currentData().toInt();

        if (value < 0)
        {
            tilePalette_->setDoodadMode(true);
            mapView_->setTool(MapView::Tool::PlaceDoodad);
            statusBar()->showMessage(tr("두대드 — 팔레트에서 고르고 맵을 클릭하세요"), 4000);
            return;
        }

        tilePalette_->setDoodadMode(false);

        const auto mode = static_cast<MapView::TerrainMode>(value);
        mapView_->setTerrainMode(mode);
        mapView_->setTool(MapView::Tool::Terrain);

        // ISOM 은 지형 종류를 고르고, 나머지는 타일을 고른다.
        tilePalette_->setTerrainTypeMode(mode == MapView::TerrainMode::Isometric);
    });

    connect(tilePalette_, &TilePalette::doodadSelected, this, [this](std::uint16_t doodadId) {
        mapView_->setPlacementDoodad(doodadId);
        mapView_->setTool(MapView::Tool::PlaceDoodad);
        statusBar()->showMessage(tr("두대드를 골랐습니다 — 맵을 클릭하세요"), 3000);
    });

    connect(tilePalette_, &TilePalette::terrainTypeSelected, this,
            [this](std::size_t brushIndex) {
        mapView_->setIsomTerrainType(brushIndex);
        mapView_->setTool(MapView::Tool::Terrain);
        statusBar()->showMessage(tr("ISOM 지형을 골랐습니다 — 맵을 클릭하세요"), 3000);
    });

    // 브러시 팔레트 — 담아 둔 지형 덩어리를 이름 붙여 두고 다시 꺼내 쓴다.
    brushPalette_ = new BrushPalette(this);

    auto * brushCapture = new QPushButton(tr("복사한 지형을 브러시로 담기"), terrainPanel);
    connect(brushCapture, &QPushButton::clicked, this, [this] {
        brushPalette_->addFromClipboard(mapView_->terrainClipboardBrush());
    });

    connect(brushPalette_, &BrushPalette::brushChosen, this,
            [this](const MapView::TerrainBrush & brush) {
        mapView_->useTerrainBrush(brush);
        statusBar()->showMessage(tr("브러시를 골랐습니다 — 맵을 누르면 찍힙니다"), 4000);
    });

    terrainLayout->addWidget(brushCapture);
    terrainLayout->addWidget(brushPalette_, 1);

    paletteDock_ = new QDockWidget(tr("지형 팔레트"), this);
    paletteDock_->setWidget(terrainPanel);
    paletteDock_->setAllowedAreas(Qt::LeftDockWidgetArea | Qt::RightDockWidgetArea);
    addDockWidget(Qt::LeftDockWidgetArea, paletteDock_);
    paletteDock_->show(); // 타일을 고르는 곳이라 열어 둔다

    // 팔레트에서 타일을 고르면 브러시가 되고, 지형 도구로 넘어간다.
    connect(tilePalette_, &TilePalette::tileSelected, this, [this](std::uint16_t tileId) {
        mapView_->setBrushTile(tileId);
        mapView_->setTool(MapView::Tool::Terrain);
        statusBar()->showMessage(tr("브러시 타일: %1").arg(tileId), 2000);
    });

    // 유닛 팔레트 — 놓을 유닛과 소유자를 고른다.
    auto * unitPanel = new QWidget(this);
    auto * unitLayout = new QVBoxLayout(unitPanel);
    unitLayout->setContentsMargins(4, 4, 4, 4);

    auto * categoryBox = new QComboBox(unitPanel);
    for (auto category : {UnitPalette::Category::All,
                          UnitPalette::Category::TerranUnits,
                          UnitPalette::Category::TerranBuildings,
                          UnitPalette::Category::ZergUnits,
                          UnitPalette::Category::ZergBuildings,
                          UnitPalette::Category::ProtossUnits,
                          UnitPalette::Category::ProtossBuildings,
                          UnitPalette::Category::Neutral,
                          UnitPalette::Category::Sprites})
    {
        categoryBox->addItem(UnitPalette::categoryName(category), static_cast<int>(category));
    }

    ownerBox_ = new QComboBox(unitPanel);
    QComboBox * ownerBox = ownerBox_;
    for (int player = 1; player <= 12; ++player)
        ownerBox->addItem(tr("플레이어 %1").arg(player), player - 1);
    ownerBox->setCurrentIndex(0);

    unitPalette_ = new UnitPalette(unitPanel);
    unitPalette_->setTileset(&tileset_);

    // 이름으로 찾기 — 맵 리빌러처럼 그림이 없는 항목은 눈으로 훑어서는
    // 찾기 어렵다. 번호로도 찾을 수 있다.
    auto * searchBox = new QLineEdit(unitPanel);
    searchBox->setPlaceholderText(tr("이름이나 번호로 찾기"));
    searchBox->setClearButtonEnabled(true);

    unitLayout->addWidget(categoryBox);
    unitLayout->addWidget(ownerBox);
    unitLayout->addWidget(searchBox);
    unitLayout->addWidget(unitPalette_, 1);

    connect(searchBox, &QLineEdit::textChanged, this, [this](const QString & text) {
        unitPalette_->setFilter(text);
    });

    connect(categoryBox, &QComboBox::currentIndexChanged, this, [this, categoryBox](int) {
        unitPalette_->setCategory(
            static_cast<UnitPalette::Category>(categoryBox->currentData().toInt()));
    });

    // 오브젝트 나무 — 맵에 놓인 것을 종류별로 짚어 간다.
    objectTree_ = new ObjectTree(this);
    objectTree_->setTileset(&tileset_);
    objectTree_->setAllowedAreas(Qt::LeftDockWidgetArea | Qt::RightDockWidgetArea);
    addDockWidget(Qt::RightDockWidgetArea, objectTree_);
    objectTree_->hide(); // 자리를 많이 차지하므로 필요할 때 연다

    connect(objectTree_, &ObjectTree::unitPicked, this, [this](std::size_t index) {
        mapView_->focusUnit(index);
    });
    connect(objectTree_, &ObjectTree::spritePicked, this, [this](std::size_t index) {
        mapView_->focusSprite(index);
    });
    connect(objectTree_, &ObjectTree::doodadPicked, this, [this](std::size_t index) {
        mapView_->focusDoodad(index);
    });
    connect(objectTree_, &ObjectTree::locationPicked, this, [this](std::size_t index) {
        mapView_->focusLocation(index);
    });

    // 아래쪽은 로그가 가로로 길게 앉게 — 좌우 팔레트가 모서리를 먹이지 않는다.
    setCorner(Qt::BottomLeftCorner, Qt::BottomDockWidgetArea);
    setCorner(Qt::BottomRightCorner, Qt::BottomDockWidgetArea);

    logPanel_ = new LogPanel(this);
    addDockWidget(Qt::BottomDockWidgetArea, logPanel_);
    logPanel_->show();

    connect(logPanel_, &LogPanel::inspectRequested, this, [this] {
        refreshProblemList();
        if (logPanel_ == nullptr)
            return;
        if (logPanel_->problemCount() == 0)
            recordInfo(tr("어긋난 두대드가 없습니다"));
        else
            recordWarning(tr("어긋난 두대드 %1개").arg(logPanel_->problemCount()),
                          /*alsoStatus*/ true);
        logPanel_->focusProblems();
    });
    connect(logPanel_, &LogPanel::problemActivated, this, [this](int doodadIndex) {
        if (doodadIndex >= 0 && mapView_ != nullptr)
            mapView_->focusDoodad(static_cast<std::size_t>(doodadIndex));
    });

    unitDock_ = new QDockWidget(tr("유닛 팔레트"), this);
    unitDock_->setWidget(unitPanel);
    unitDock_->setAllowedAreas(Qt::LeftDockWidgetArea | Qt::RightDockWidgetArea);
    addDockWidget(Qt::LeftDockWidgetArea, unitDock_);
    // 팔레트는 열어 둔다 — 놓을 것을 고르는 곳이라 늘 쓰인다.
    unitDock_->show();

    connect(ownerBox, &QComboBox::currentIndexChanged, this, [this, ownerBox](int) {
        const auto owner = static_cast<std::uint8_t>(ownerBox->currentData().toInt());
        unitPalette_->setOwner(owner);
        refreshPaletteColor();
        mapView_->setPlacementUnit(unitPalette_->selectedUnit(), owner);
    });

    connect(mapView_, &MapView::ownerRequested, this, [this](std::uint8_t owner) {
        if (ownerBox_ == nullptr)
            return;
        const int index = ownerBox_->findData(static_cast<int>(owner));
        if (index < 0)
            return;
        ownerBox_->setCurrentIndex(index); // 나머지는 콤보의 신호가 처리한다
        statusBar()->showMessage(tr("플레이어 %1").arg(owner + 1), 2000);
    });

    connect(mapView_, &MapView::contextMenuRequested, this,
            [this](const QPoint & globalPos, int unitIndex, int locationIndex) {
        QMenu menu(this);

        if (unitIndex >= 0)
        {
            QAction * properties = menu.addAction(tr("유닛 속성…"));
            connect(properties, &QAction::triggered, this, &MainWindow::onUnitProperties);

            QAction * copy = menu.addAction(tr("복사"));
            connect(copy, &QAction::triggered, this, [this] {
                if (mapView_->copySelection())
                    statusBar()->showMessage(tr("유닛을 복사했습니다"), 2000);
            });

            QAction * unlink = menu.addAction(tr("연결 끊기"));
            unlink->setToolTip(tr("애드온·나이더스 연결을 끊습니다."));
            connect(unlink, &QAction::triggered, this, [this, unitIndex] {
                if (document().unlinkUnit(static_cast<std::size_t>(unitIndex)))
                {
                    mapView_->refreshUnits();
                    onDocumentEdited();
                    statusBar()->showMessage(tr("연결을 끊었습니다"), 2000);
                }
            });

            menu.addSeparator();

            QAction * remove = menu.addAction(tr("삭제"));
            connect(remove, &QAction::triggered, this, &MainWindow::onDeleteSelection);
        }
        else if (mapView_->selectedSprite() >= 0)
        {
            QAction * properties = menu.addAction(tr("스프라이트 속성…"));
            connect(properties, &QAction::triggered, this, &MainWindow::onSpriteProperties);

            QAction * remove = menu.addAction(tr("삭제"));
            connect(remove, &QAction::triggered, this, [this] {
                const int index = mapView_->selectedSprite();
                if (index >= 0 && document().removeSprite(static_cast<std::size_t>(index)))
                {
                    mapView_->refreshUnits();
                    onDocumentEdited();
                    statusBar()->showMessage(tr("스프라이트를 지웠습니다"), 2000);
                }
            });
        }
        else if (locationIndex >= 0)
        {
            QAction * locations = menu.addAction(tr("로케이션 편집…"));
            connect(locations, &QAction::triggered, this, [this] {
                auto * editor = new LocationEditor(document(), this);
                editor->setAttribute(Qt::WA_DeleteOnClose);
                connect(editor, &LocationEditor::documentEdited, this, [this] {
                    mapView_->refresh();
                    onDocumentEdited();
                });
                editor->show();
            });
        }
        else
        {
            QAction * paste = menu.addAction(tr("붙여넣기"));
            connect(paste, &QAction::triggered, this, [this] {
                if (mapView_->pasteAtCentre())
                    statusBar()->showMessage(tr("유닛을 붙였습니다"), 2000);
                else
                    statusBar()->showMessage(tr("붙일 유닛이 없습니다"), 2000);
            });
        }

        if (!menu.isEmpty())
            menu.exec(globalPos);
    });

    connect(mapView_, &MapView::toolChanged, this, [this](MapView::Tool tool) {
        if (tool == MapView::Tool::Select && selectToolAction_ != nullptr)
        {
            selectToolAction_->setChecked(true);
            statusBar()->showMessage(tr("배치를 그만두고 선택 도구로 돌아갑니다"), 2000);
        }
    });

    connect(mapView_, &MapView::placementRejected, this, [this](const QString & reason) {
        statusBar()->showMessage(reason, 3000);
    });

    connect(unitPalette_, &UnitPalette::spriteSelected, this, [this](std::uint16_t spriteType) {
        mapView_->setPlacementSprite(spriteType, unitPalette_->owner());
        mapView_->setTool(MapView::Tool::PlaceSprite);
        statusBar()->showMessage(
            tr("놓을 스프라이트: %1 — 맵을 클릭하세요").arg(spriteType), 4000);
    });

    connect(unitPalette_, &UnitPalette::unitSelected, this, [this](std::uint16_t unitType) {
        mapView_->setPlacementUnit(unitType, unitPalette_->owner());
        mapView_->setTool(MapView::Tool::PlaceUnit);
        statusBar()->showMessage(
            tr("놓을 유닛: %1 — 맵을 클릭하세요")
                .arg(QString::fromStdString(splash::io::unitTypeName(unitType))), 4000);
    });

    statusBar();
}

void MainWindow::buildMenus()
{
#if defined(Q_OS_MACOS)
    menuBar()->setNativeMenuBar(true);
#endif

    QMenu * fileMenu = menuBar()->addMenu(tr("파일(&F)"));

    QAction * newAction = fileMenu->addAction(tr("새 맵(&N)…"));
    newAction->setShortcut(QKeySequence::New);
    connect(newAction, &QAction::triggered, this, &MainWindow::onNewMap);

    QAction * openAction = fileMenu->addAction(tr("열기(&O)…"));
    openAction->setShortcut(QKeySequence::Open);
    connect(openAction, &QAction::triggered, this, &MainWindow::onOpen);

    recentMenu_ = fileMenu->addMenu(tr("최근 파일(&R)"));
    rebuildRecentMenu();

    saveAction_ = fileMenu->addAction(tr("저장(&S)"));
    saveAction_->setShortcut(QKeySequence::Save);
    connect(saveAction_, &QAction::triggered, this, &MainWindow::onSave);

    saveAsAction_ = fileMenu->addAction(tr("다른 이름으로 저장(&A)…"));
    saveAsAction_->setShortcut(QKeySequence::SaveAs);
    connect(saveAsAction_, &QAction::triggered, this, &MainWindow::onSaveAs);

    fileMenu->addSeparator();

    closeAction_ = fileMenu->addAction(tr("닫기(&C)"));
    closeAction_->setShortcut(QKeySequence::Close);
    connect(closeAction_, &QAction::triggered, this, &MainWindow::onClose);

    fileMenu->addSeparator();

    QAction * stringsAction = fileMenu->addAction(tr("문자열 편집기(&T)…"));
    stringsAction->setShortcut(QKeySequence(Qt::CTRL | Qt::SHIFT | Qt::Key_S));
    connect(stringsAction, &QAction::triggered, this, &MainWindow::onStringEditor);

    QAction * playersAction = fileMenu->addAction(tr("플레이어 설정(&L)…"));
    playersAction->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_P));
    connect(playersAction, &QAction::triggered, this, &MainWindow::onPlayerSettings);

    QAction * propertiesAction = fileMenu->addAction(tr("맵 속성(&P)…"));
    propertiesAction->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_I));
    connect(propertiesAction, &QAction::triggered, this, &MainWindow::onMapProperties);

    fileMenu->addSeparator();

    // 자동 저장 — 고친 맵의 사본을 주기적으로 따로 쌓는다. 지금 열어 둔
    // 파일은 건드리지 않으므로, 잘못 고쳐도 원본은 그대로다.
    QMenu * autosaveMenu = fileMenu->addMenu(tr("자동 저장(&U)"));
    autosaveMenu->setToolTip(
        tr("고친 맵의 사본을 따로 쌓습니다. 열어 둔 파일은 건드리지 않습니다."));

    auto * autosaveGroup = new QActionGroup(this);
    autosaveGroup->setExclusive(true);

    const int savedMinutes =
        QSettings().value(QStringLiteral("autosaveMinutes"), 0).toInt();

    for (const int minutes : {0, 3, 5, 10, 30})
    {
        QAction * choice = autosaveMenu->addAction(
            minutes == 0 ? tr("끄기") : tr("%1분마다").arg(minutes));
        choice->setCheckable(true);
        choice->setChecked(minutes == savedMinutes);
        choice->setData(minutes);
        autosaveGroup->addAction(choice);

        connect(choice, &QAction::triggered, this, [this, minutes] {
            QSettings().setValue(QStringLiteral("autosaveMinutes"), minutes);
            applyAutosaveInterval(minutes);
            statusBar()->showMessage(
                minutes == 0 ? tr("자동 저장을 껐습니다")
                             : tr("%1분마다 사본을 쌓습니다").arg(minutes), 3000);
        });
    }

    autosaveMenu->addSeparator();

    QAction * openBackups = autosaveMenu->addAction(tr("쌓아 둔 사본 열기…"));
    connect(openBackups, &QAction::triggered, this, [this] {
        const QString folder = backupFolder();
        QDir().mkpath(folder);
        QDesktopServices::openUrl(QUrl::fromLocalFile(folder));
    });

    applyAutosaveInterval(savedMinutes);

    fileMenu->addSeparator();

    QAction * installAction = fileMenu->addAction(tr("StarCraft 설치 폴더 지정(&I)…"));
    connect(installAction, &QAction::triggered, this, &MainWindow::onChooseInstallPath);

    // 맵을 열 때 자동으로 손볼 것. 맵을 바꾸는 일이라 모두 기본 꺼짐이다.
    QMenu * onLoadMenu = fileMenu->addMenu(tr("맵 열 때 자동으로"));
    onLoadMenu->setToolTip(
        tr("맵을 열자마자 손봅니다. 맵을 바꾸는 일이라 기본은 꺼져 있습니다."));

    QAction * autoBounds = onLoadMenu->addAction(tr("맵 밖으로 나간 것 치우기"));
    autoBounds->setCheckable(true);
    autoBounds->setChecked(
        QSettings().value(QStringLiteral("onLoadRemoveOutOfBounds"), false).toBool());
    connect(autoBounds, &QAction::toggled, this, [](bool on) {
        QSettings().setValue(QStringLiteral("onLoadRemoveOutOfBounds"), on);
    });

    QAction * autoDoodads = onLoadMenu->addAction(tr("어긋난 두대드 고치기"));
    autoDoodads->setCheckable(true);
    autoDoodads->setChecked(
        QSettings().value(QStringLiteral("onLoadRepairDoodads"), false).toBool());
    autoDoodads->setToolTip(
        tr("일부러 겹쳐 놓은 두대드도 되돌아갑니다. 무엇이 고쳐졌는지 알려 주지만 "
           "되돌리려면 실행 취소를 눌러야 합니다."));
    connect(autoDoodads, &QAction::toggled, this, [](bool on) {
        QSettings().setValue(QStringLiteral("onLoadRepairDoodads"), on);
    });

    // 프로필 — 설치 폴더와 모드 자료 묶음에 이름을 붙여 오간다.
    profileMenu_ = fileMenu->addMenu(tr("프로필(&F)"));
    profileMenu_->setToolTip(
        tr("설치 폴더와 모드 자료 묶음에 이름을 붙여 두고 오갑니다."));
    rebuildProfileMenu();

    QAction * modAction = fileMenu->addAction(tr("모드 자료(MPQ) 관리(&M)…"));
    modAction->setToolTip(
        tr("유닛이나 지형을 갈아 끼운 MPQ 를 얹습니다. 위에 있는 것이 먼저 "
           "쓰이며, 모드 맵을 원래 모습대로 보는 데 씁니다."));
    connect(modAction, &QAction::triggered, this, &MainWindow::onManageModArchives);

    fileMenu->addSeparator();

    QAction * quitAction = fileMenu->addAction(tr("종료(&Q)"));
    quitAction->setShortcut(QKeySequence::Quit);
    // 한글 제목이라 Qt 가 Quit 역할을 짐작하지 못한다. 붙이지 않으면
    // macOS 상단바 앱 메뉴가 아니라 파일 메뉴에 남는다.
    quitAction->setMenuRole(QAction::QuitRole);
    connect(quitAction, &QAction::triggered, this, &QWidget::close);

    QMenu * editMenu = menuBar()->addMenu(tr("편집(&E)"));

    undoAction_ = editMenu->addAction(tr("실행 취소(&U)"));
    undoAction_->setShortcut(QKeySequence::Undo);
    connect(undoAction_, &QAction::triggered, this, &MainWindow::onUndo);

    redoAction_ = editMenu->addAction(tr("다시 실행(&R)"));
    redoAction_->setShortcut(QKeySequence::Redo);
    connect(redoAction_, &QAction::triggered, this, &MainWindow::onRedo);

    editMenu->addSeparator();

    QAction * copyAction = editMenu->addAction(tr("복사(&C)"));
    copyAction->setShortcut(QKeySequence::Copy);
    connect(copyAction, &QAction::triggered, this, [this] {
        // 지형 도구에서는 고른 지형을, 아니면 고른 유닛을 담는다.
        if (mapView_->tool() == MapView::Tool::SelectTerrain)
        {
            if (mapView_->copyTerrainSelection())
                statusBar()->showMessage(
                    tr("지형을 복사했습니다 — 누르면 찍힙니다"), 3000);
            else
                statusBar()->showMessage(tr("복사할 지형을 먼저 고르세요"), 2000);
            return;
        }

        // 스프라이트를 골랐으면 그것을 담는다.
        if (mapView_->selectedSprite() >= 0)
        {
            if (mapView_->copySelectedSprite())
                statusBar()->showMessage(tr("스프라이트를 복사했습니다"), 2000);
            return;
        }

        // 가리개 도구에서는 고른 네모의 가리개를 담는다.
        if (mapView_->tool() == MapView::Tool::Fog)
        {
            if (mapView_->copyFogSelection())
                statusBar()->showMessage(
                    tr("가리개를 복사했습니다 — 지형 고르기로 네모를 먼저 정하세요"), 3000);
            else
                statusBar()->showMessage(
                    tr("복사할 네모를 지형 고르기로 먼저 정하세요"), 3000);
            return;
        }

        // 두대드 도구에서는 고른 두대드를 담는다.
        if (mapView_->tool() == MapView::Tool::PlaceDoodad)
        {
            if (mapView_->copySelectedDoodad())
                statusBar()->showMessage(tr("두대드를 복사했습니다"), 2000);
            else
                statusBar()->showMessage(tr("복사할 두대드를 먼저 고르세요"), 2000);
            return;
        }

        // 로케이션 도구에서는 고른 로케이션을 담는다.
        if (mapView_->tool() == MapView::Tool::Location)
        {
            if (mapView_->copySelectedLocation())
                statusBar()->showMessage(
                    tr("로케이션을 복사했습니다 — 붙여넣으면 같은 크기로 만듭니다"), 3000);
            else
                statusBar()->showMessage(tr("복사할 로케이션을 먼저 고르세요"), 2000);
            return;
        }

        if (mapView_->copySelection())
            statusBar()->showMessage(tr("유닛을 복사했습니다"), 2000);
        else
            statusBar()->showMessage(tr("복사할 유닛을 먼저 고르세요"), 2000);
    });

    QAction * selectAllAction = editMenu->addAction(tr("모두 고르기(&A)"));
    selectAllAction->setShortcut(QKeySequence::SelectAll);
    connect(selectAllAction, &QAction::triggered, this, [this] {
        mapView_->selectAllUnits();
        statusBar()->showMessage(
            tr("유닛 %1개를 골랐습니다").arg(document().units().size()), 2500);
    });

    QAction * stackUnitsAction = editMenu->addAction(tr("고른 유닛 겹쳐 쌓기…"));
    stackUnitsAction->setToolTip(
        tr("고른 유닛을 같은 자리에 여러 개 놓습니다. 트리거로 한꺼번에 주는 "
           "유닛 더미를 만들 때 씁니다."));
    connect(stackUnitsAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        bool accepted = false;
        const int copies = QInputDialog::getInt(this, tr("겹쳐 쌓기"),
            tr("몇 개를 더 놓을까요?"), 1, 1, 100, 1, &accepted);
        if (!accepted)
            return;

        const std::size_t placed = mapView_->stackSelectedUnits(copies);
        if (placed == 0)
        {
            statusBar()->showMessage(tr("쌓을 유닛을 먼저 고르세요"), 2500);
            return;
        }

        onDocumentEdited();
        statusBar()->showMessage(tr("유닛 %1개를 더 놓았습니다").arg(placed), 3000);
    });

    QAction * cutAction = editMenu->addAction(tr("잘라내기(&X)"));
    cutAction->setShortcut(QKeySequence::Cut);
    connect(cutAction, &QAction::triggered, this, [this] {
        if (mapView_->tool() == MapView::Tool::SelectTerrain)
        {
            if (mapView_->cutTerrainSelection())
                statusBar()->showMessage(tr("지형을 잘라냈습니다"), 3000);
            else
                statusBar()->showMessage(tr("잘라낼 지형을 먼저 고르세요"), 2000);
            return;
        }

        if (mapView_->tool() == MapView::Tool::PlaceDoodad)
        {
            if (mapView_->copySelectedDoodad() && mapView_->deleteSelectedDoodad())
                statusBar()->showMessage(tr("두대드를 잘라냈습니다"), 2000);
            else
                statusBar()->showMessage(tr("잘라낼 두대드를 먼저 고르세요"), 2000);
            return;
        }

        // 유닛은 복사한 뒤 지운다.
        if (mapView_->copySelection() && mapView_->deleteSelectedUnit())
            statusBar()->showMessage(tr("유닛을 잘라냈습니다"), 2000);
        else
            statusBar()->showMessage(tr("잘라낼 것을 먼저 고르세요"), 2000);
    });

    QAction * pasteAction = editMenu->addAction(tr("붙여넣기(&V)"));
    pasteAction->setShortcut(QKeySequence::Paste);
    connect(pasteAction, &QAction::triggered, this, [this] {
        if (mapView_->tool() == MapView::Tool::PlaceSprite && mapView_->hasSpriteClipboard())
        {
            if (mapView_->pasteSpriteAtCentre())
                statusBar()->showMessage(tr("스프라이트를 붙였습니다"), 2000);
            return;
        }

        if (mapView_->tool() == MapView::Tool::PlaceDoodad && mapView_->hasDoodadClipboard())
        {
            if (mapView_->pasteDoodadAtCentre())
                statusBar()->showMessage(tr("두대드를 붙였습니다"), 2000);
            else
                statusBar()->showMessage(
                    QString::fromStdString(document().lastError()), 3000);
            return;
        }

        if (mapView_->tool() == MapView::Tool::Fog && mapView_->hasFogClipboard())
        {
            if (mapView_->pasteFogAtCentre())
                statusBar()->showMessage(tr("가리개를 붙였습니다"), 2000);
            return;
        }

        if (mapView_->tool() == MapView::Tool::Location && mapView_->hasLocationClipboard())
        {
            if (mapView_->pasteLocationAtCentre())
                statusBar()->showMessage(tr("로케이션을 붙였습니다"), 2000);
            return;
        }

        if (mapView_->pasteAtCentre())
            statusBar()->showMessage(tr("유닛을 붙였습니다"), 2000);
        else
            statusBar()->showMessage(tr("붙일 유닛이 없습니다"), 2000);
    });

    editMenu->addSeparator();

    QAction * unitPropsAction = editMenu->addAction(tr("유닛 속성(&P)…"));
    unitPropsAction->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_E));
    connect(unitPropsAction, &QAction::triggered, this, &MainWindow::onUnitProperties);

    deleteAction_ = editMenu->addAction(tr("선택 삭제(&D)"));
    deleteAction_->setShortcut(QKeySequence::Delete);
    connect(deleteAction_, &QAction::triggered, this, &MainWindow::onDeleteSelection);

    QMenu * toolMenu = menuBar()->addMenu(tr("도구(&T)"));

    auto * toolGroup = new QActionGroup(this);
    toolGroup->setExclusive(true);

    selectToolAction_ = toolMenu->addAction(tr("선택(&S)"));
    QAction * selectTool = selectToolAction_;
    selectTool->setCheckable(true);
    selectTool->setChecked(true);
    selectTool->setShortcut(QKeySequence(Qt::Key_S));
    toolGroup->addAction(selectTool);
    connect(selectTool, &QAction::triggered, this,
            [this] { mapView_->setTool(MapView::Tool::Select);
                     statusBar()->showMessage(tr("선택 도구"), 2000); });

    QAction * placeTool = toolMenu->addAction(tr("유닛 놓기(&U)"));
    placeTool->setCheckable(true);
    placeTool->setShortcut(QKeySequence(Qt::Key_U));
    toolGroup->addAction(placeTool);
    connect(placeTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::PlaceUnit);
        if (unitDock_ != nullptr)
            unitDock_->show();
        statusBar()->showMessage(tr("유닛 놓기 — 팔레트에서 유닛을 고르세요"), 4000);
    });

    QAction * locationTool = toolMenu->addAction(tr("로케이션(&L)"));
    locationTool->setCheckable(true);
    locationTool->setShortcut(QKeySequence(Qt::Key_L));
    locationTool->setToolTip(
        tr("빈 곳을 끌면 로케이션을 새로 그리고, 모서리를 잡으면 크기를 "
           "바꿉니다. 안쪽을 잡으면 옮깁니다."));
    toolGroup->addAction(locationTool);
    connect(locationTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::Location);
        mapView_->setLocationsVisible(true);
        statusBar()->showMessage(
            tr("로케이션 — 끌어서 그리고, 모서리를 잡아 크기를 바꿉니다"), 5000);
    });

    QAction * terrainSelectTool = toolMenu->addAction(tr("지형 고르기(&E)"));
    terrainSelectTool->setCheckable(true);
    terrainSelectTool->setShortcut(QKeySequence(Qt::Key_E));
    terrainSelectTool->setToolTip(
        tr("지형을 네모로 골라 복사합니다. 복사한 지형은 브러시가 되어 "
           "커서를 따라다니고, 누르면 그 자리에 찍힙니다."));
    toolGroup->addAction(terrainSelectTool);
    connect(terrainSelectTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::SelectTerrain);
        statusBar()->showMessage(
            tr("지형 고르기 — 끌어서 고르고 Ctrl+C 로 복사, 누르면 찍습니다"), 5000);
    });

    QAction * spriteTool = toolMenu->addAction(tr("스프라이트 놓기(&R)"));
    spriteTool->setCheckable(true);
    spriteTool->setShortcut(QKeySequence(Qt::Key_R));
    toolGroup->addAction(spriteTool);
    connect(spriteTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::PlaceSprite);
        if (unitDock_ != nullptr)
            unitDock_->show();
        statusBar()->showMessage(
            tr("스프라이트 놓기 — 팔레트의 '스프라이트' 분류에서 고르세요"), 4000);
    });

    QAction * doodadTool = toolMenu->addAction(tr("두대드 놓기(&D)"));
    doodadTool->setCheckable(true);
    doodadTool->setShortcut(QKeySequence(Qt::Key_D));
    toolGroup->addAction(doodadTool);
    connect(doodadTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::PlaceDoodad);
        if (paletteDock_ != nullptr)
            paletteDock_->show();
        if (tilePalette_ != nullptr)
            tilePalette_->setDoodadMode(true);
        statusBar()->showMessage(tr("두대드 놓기 — 팔레트에서 고르세요"), 4000);
    });

    QAction * terrainTool = toolMenu->addAction(tr("지형 칠하기(&T)"));
    terrainTool->setCheckable(true);
    terrainTool->setShortcut(QKeySequence(Qt::Key_T));
    toolGroup->addAction(terrainTool);
    connect(terrainTool, &QAction::triggered, this,
            [this] { mapView_->setTool(MapView::Tool::Terrain);
                     if (paletteDock_ != nullptr)
                         paletteDock_->show(); // 칠하려면 타일을 골라야 한다
                     statusBar()->showMessage(
                         tr("지형 도구 — 팔레트에서 타일을 고르거나 Alt+클릭으로 집기"), 5000); });

    QAction * fogTool = toolMenu->addAction(tr("시야 가리개(&F)"));
    fogTool->setCheckable(true);
    fogTool->setShortcut(QKeySequence(Qt::Key_F));
    toolGroup->addAction(fogTool);
    connect(fogTool, &QAction::triggered, this, [this] {
        mapView_->setTool(MapView::Tool::Fog);
        mapView_->setFogVisible(true);
        statusBar()->showMessage(
            tr("시야 가리개 — 끌어서 가리고, 걷기를 켜면 지웁니다"), 4000);
    });

    // 어느 플레이어의 가리개를 칠할지.
    QMenu * fogMenu = toolMenu->addMenu(tr("가리개 플레이어"));
    auto * fogGroup = new QActionGroup(this);
    fogGroup->setExclusive(true);
    for (int player = 0; player < 8; ++player)
    {
        QAction * action = fogMenu->addAction(tr("플레이어 %1").arg(player + 1));
        action->setCheckable(true);
        action->setChecked(player == 0);
        fogGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, player] {
            mapView_->setFogPlayers(static_cast<std::uint8_t>(1u << player));
            statusBar()->showMessage(tr("가리개: 플레이어 %1").arg(player + 1), 2000);
        });
    }
    QAction * fogAll = fogMenu->addAction(tr("모든 플레이어"));
    fogAll->setCheckable(true);
    fogGroup->addAction(fogAll);
    connect(fogAll, &QAction::triggered, this, [this] {
        mapView_->setFogPlayers(0xFF);
        statusBar()->showMessage(tr("가리개: 모든 플레이어"), 2000);
    });

    QAction * fogErase = toolMenu->addAction(tr("가리개 걷기"));
    fogErase->setCheckable(true);
    connect(fogErase, &QAction::toggled, this, [this](bool on) {
        mapView_->setFogErasing(on);
        statusBar()->showMessage(on ? tr("칠하면 가리개를 걷습니다")
                                    : tr("칠하면 가립니다"), 2000);
    });

    toolMenu->addSeparator();

    for (int size : {1, 2, 4, 8})
    {
        QAction * action = toolMenu->addAction(tr("브러시 %1x%1").arg(size));
        action->setCheckable(true);
        action->setChecked(size == 1);
        connect(action, &QAction::triggered, this, [this, size, toolMenu] {
            mapView_->setBrushSize(size);
            statusBar()->showMessage(tr("브러시 %1x%1").arg(size), 2000);
            // 같은 그룹의 다른 크기는 해제한다
            for (QAction * other : toolMenu->actions())
            {
                if (other->isCheckable() && other->text().startsWith(tr("브러시")))
                    other->setChecked(other->text() == tr("브러시 %1x%1").arg(size));
            }
        });
    }

    toolMenu->addSeparator();

    // 유닛을 어디에 놓을지 — 격자에 맞출지, 겹쳐 놓을 수 있을지.
    QMenu * snapMenu = toolMenu->addMenu(tr("유닛 배치 격자"));
    auto * snapGroup = new QActionGroup(this);
    snapGroup->setExclusive(true);
    const struct { MapView::UnitSnap snap; const char * label; } kSnapChoices[] {
        { MapView::UnitSnap::Tile,     QT_TR_NOOP("한 타일 (32px)") },
        { MapView::UnitSnap::HalfTile, QT_TR_NOOP("반 타일 (16px)") },
        { MapView::UnitSnap::Quarter,  QT_TR_NOOP("1/4 타일 (8px)") },
        { MapView::UnitSnap::Free,     QT_TR_NOOP("자유 배치") },
    };
    for (const auto & choice : kSnapChoices)
    {
        QAction * action = snapMenu->addAction(tr(choice.label));
        action->setCheckable(true);
        action->setChecked(choice.snap == mapView_->unitSnap());
        snapGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, choice] {
            mapView_->setUnitSnap(choice.snap);
            statusBar()->showMessage(tr("유닛 배치 격자: %1").arg(tr(choice.label)), 2000);
        });
    }

    // 대칭 맵을 만들 때 한쪽만 그리면 되도록.
    QMenu * symmetryMenu = toolMenu->addMenu(tr("지형 대칭"));
    auto * symmetryGroup = new QActionGroup(this);
    symmetryGroup->setExclusive(true);
    const struct { MapView::Symmetry value; const char * label; } kSymmetries[] {
        { MapView::Symmetry::None,       QT_TR_NOOP("없음") },
        { MapView::Symmetry::Horizontal, QT_TR_NOOP("좌우") },
        { MapView::Symmetry::Vertical,   QT_TR_NOOP("위아래") },
        { MapView::Symmetry::Both,       QT_TR_NOOP("네 곳") },
        { MapView::Symmetry::Rotate180,  QT_TR_NOOP("180도 돌리기") },
        { MapView::Symmetry::Rotate90,   QT_TR_NOOP("90도 돌리기 (정사각 맵)") },
    };
    for (const auto & choice : kSymmetries)
    {
        QAction * action = symmetryMenu->addAction(tr(choice.label));
        action->setCheckable(true);
        action->setChecked(choice.value == mapView_->terrainSymmetry());
        symmetryGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, choice] {
            mapView_->setTerrainSymmetry(choice.value);
            statusBar()->showMessage(tr("지형 대칭: %1").arg(tr(choice.label)), 2500);
        });
    }

    QAction * terrainCheckAction = toolMenu->addAction(tr("건물 지형 검사"));
    terrainCheckAction->setCheckable(true);
    terrainCheckAction->setChecked(mapView_->terrainCheckEnabled());
    terrainCheckAction->setToolTip(
        tr("켜면 건물을 지을 수 있는 평지에만 놓습니다. 유즈맵처럼 일부러 "
           "물이나 절벽에 올릴 때는 끄세요."));
    connect(terrainCheckAction, &QAction::toggled, this, [this](bool on) {
        mapView_->setTerrainCheckEnabled(on);
        statusBar()->showMessage(on ? tr("건물은 지을 수 있는 땅에만 놓습니다")
                                    : tr("지형을 따지지 않고 놓습니다"), 2500);
    });

    QAction * groundCheckAction = toolMenu->addAction(tr("지상 유닛 지형 검사"));
    groundCheckAction->setCheckable(true);
    groundCheckAction->setChecked(mapView_->groundUnitCheckEnabled());
    groundCheckAction->setToolTip(
        tr("켜면 지상 유닛을 걸을 수 있는 땅에만 놓습니다. 공중 유닛은 "
           "어디든 놓입니다."));
    connect(groundCheckAction, &QAction::toggled, this, [this](bool on) {
        mapView_->setGroundUnitCheckEnabled(on);
        statusBar()->showMessage(on ? tr("지상 유닛은 갈 수 있는 땅에만 놓습니다")
                                    : tr("지상 유닛은 지형을 따지지 않습니다"), 2500);
    });

    QAction * stackAction = toolMenu->addAction(tr("유닛 겹쳐 놓기 허용"));
    stackAction->setCheckable(true);
    stackAction->setChecked(mapView_->unitStackingAllowed());
    connect(stackAction, &QAction::toggled, this, [this](bool on) {
        mapView_->setUnitStackingAllowed(on);
        statusBar()->showMessage(on ? tr("겹쳐 놓기를 허용합니다")
                                    : tr("겹치는 자리에는 놓지 않습니다"), 2500);
    });

    // 시나리오가 게임 규칙을 어떻게 바꾸는지 — 유닛 능력치, 업그레이드,
    // 기술. StarEdit 의 Scenario 메뉴에 해당한다.
    QMenu * scenarioMenu = menuBar()->addMenu(tr("시나리오(&C)"));

    QAction * unitSettingsAction = scenarioMenu->addAction(tr("유닛 설정(&U)…"));
    connect(unitSettingsAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        UnitSettingsDialog dialog(document(), tileset_, this);
        connect(&dialog, &UnitSettingsDialog::documentEdited, this, [this] { onDocumentEdited(); });
        dialog.exec();
    });

    QAction * upgradeSettingsAction = scenarioMenu->addAction(tr("업그레이드 설정(&G)…"));
    connect(upgradeSettingsAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        UpgradeSettingsDialog dialog(document(), tileset_, this);
        connect(&dialog, &UpgradeSettingsDialog::documentEdited, this, [this] { onDocumentEdited(); });
        dialog.exec();
    });

    QAction * techSettingsAction = scenarioMenu->addAction(tr("기술 설정(&T)…"));
    connect(techSettingsAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        TechSettingsDialog dialog(document(), tileset_, this);
        connect(&dialog, &TechSettingsDialog::documentEdited, this, [this] { onDocumentEdited(); });
        dialog.exec();
    });

    QAction * locationAction = scenarioMenu->addAction(tr("로케이션(&L)…"));
    connect(locationAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        auto * editor = new LocationEditor(document(), this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &LocationEditor::documentEdited, this, [this] {
            mapView_->refresh();
            onDocumentEdited();
        });
        connect(editor, &LocationEditor::locationFocused, this, [this](std::size_t index) {
            // 고른 로케이션이 보이도록 화면을 옮기고 표시를 켠다.
            mapView_->setLocationsVisible(true);
            mapView_->focusLocation(index);
        });
        editor->show();
    });

    QAction * soundSettingsAction = scenarioMenu->addAction(tr("소리 설정(&S)…"));
    connect(soundSettingsAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        auto * editor = new SoundEditor(document(), soundPlayer_, this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &SoundEditor::documentEdited, this, [this] { onDocumentEdited(); });
        editor->show();
    });

    QAction * briefingAction = scenarioMenu->addAction(tr("미션 브리핑(&B)…"));
    connect(briefingAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        if (!tileset_.isLoaded())
        {
            statusBar()->showMessage(tr("브리핑을 읽으려면 StarCraft 설치 폴더가 필요합니다"), 4000);
            return;
        }
        auto * editor = new BriefingEditor(document(), tileset_, this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &BriefingEditor::documentEdited, this, [this] { onDocumentEdited(); });
        editor->show();
    });

    QAction * presetAction = scenarioMenu->addAction(tr("유닛 속성 프리셋(&R)…"));
    connect(presetAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        auto * editor = new PresetEditor(document(), this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &PresetEditor::documentEdited, this, [this] { onDocumentEdited(); });
        editor->show();
    });

    scenarioMenu->addSeparator();

    QMenu * batchMenu = scenarioMenu->addMenu(tr("한꺼번에 손보기"));

    QAction * saveImageAction = batchMenu->addAction(tr("맵을 그림으로 저장…"));
    connect(saveImageAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        const QString path = QFileDialog::getSaveFileName(
            this, tr("맵 그림 저장"), QStringLiteral("map.png"),
            tr("PNG 그림 (*.png);;JPEG 그림 (*.jpg)"));
        if (path.isEmpty())
            return;

        QApplication::setOverrideCursor(Qt::WaitCursor);
        const QImage image = mapView_->renderToImage();
        const bool ok = !image.isNull() && image.save(path);
        QApplication::restoreOverrideCursor();

        if (!ok)
        {
            QMessageBox::warning(this, tr("저장 실패"), tr("그림을 쓰지 못했습니다."));
            return;
        }

        statusBar()->showMessage(tr("맵 그림을 썼습니다: %1").arg(path), 4000);
    });

    batchMenu->addSeparator();

    QAction * placeRevealers = batchMenu->addAction(tr("맵 리빌러 깔기"));
    connect(placeRevealers, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        std::size_t placed = 0;
        if (!document().placeMapRevealers(
                static_cast<std::uint8_t>(ownerBox_ != nullptr
                                              ? ownerBox_->currentData().toInt() : 0),
                /*spacingTiles*/ 8, &placed))
        {
            statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
            return;
        }

        mapView_->refreshUnits();
        onDocumentEdited();
        statusBar()->showMessage(tr("리빌러 %1개를 깔았습니다").arg(placed), 3000);
    });

    QAction * removeRevealers = batchMenu->addAction(tr("맵 리빌러 모두 지우기"));
    connect(removeRevealers, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        std::size_t removed = 0;
        if (!document().removeMapRevealers(&removed))
        {
            statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
            return;
        }

        mapView_->refreshUnits();
        onDocumentEdited();
        statusBar()->showMessage(tr("리빌러 %1개를 지웠습니다").arg(removed), 3000);
    });

    batchMenu->addSeparator();

    QAction * coverFog = batchMenu->addAction(tr("가리개 모두 씌우기"));
    connect(coverFog, &QAction::triggered, this, [this] {
        if (document().isOpen() && document().setFogEverywhere(0xFF, /*covered*/ true))
        {
            mapView_->refresh();
            onDocumentEdited();
            statusBar()->showMessage(tr("맵 전체를 가렸습니다"), 3000);
        }
    });

    QAction * clearFog = batchMenu->addAction(tr("가리개 모두 걷기"));
    connect(clearFog, &QAction::triggered, this, [this] {
        if (document().isOpen() && document().setFogEverywhere(0xFF, /*covered*/ false))
        {
            mapView_->refresh();
            onDocumentEdited();
            statusBar()->showMessage(tr("가리개를 모두 걷었습니다"), 3000);
        }
    });

    batchMenu->addSeparator();

    QAction * repairDoodads = batchMenu->addAction(tr("어긋난 두대드 고치기"));
    repairDoodads->setToolTip(
        tr("지형을 고치다 타일이 지워진 두대드를 찾아 다시 깝니다. 일부러 겹쳐 "
           "놓은 두대드도 되돌려지니 미리 살펴보세요."));
    connect(repairDoodads, &QAction::triggered, this, [this] {
        if (!document().isOpen() || !tileset_.isLoaded())
        {
            statusBar()->showMessage(tr("StarCraft 설치 폴더가 필요합니다"), 3000);
            return;
        }

        refreshProblemList();
        const auto broken = document().findBrokenDoodads(tileset_);
        if (broken.empty())
        {
            recordInfo(tr("어긋난 두대드가 없습니다"));
            return;
        }

        if (logPanel_ != nullptr)
            logPanel_->focusProblems();
        recordWarning(tr("두대드 %1개가 자리와 맞지 않습니다").arg(broken.size()));

        const auto answer = QMessageBox::question(this, tr("어긋난 두대드"),
            tr("두대드 %1개가 자리와 맞지 않습니다. 타일을 다시 깔까요?\n\n"
               "두대드를 일부러 겹쳐 놓았거나 위에 지형을 덧그렸다면 그것도 "
               "되돌아갑니다. 마음에 안 들면 실행 취소로 되돌릴 수 있습니다.")
                .arg(broken.size()),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
        if (answer != QMessageBox::Yes)
            return;

        std::size_t repaired = 0;
        if (!document().repairDoodads(tileset_, &repaired))
        {
            recordError(QString::fromStdString(document().lastError()));
            return;
        }

        mapView_->refresh();
        onDocumentEdited();
        refreshProblemList();
        recordInfo(tr("두대드 %1개를 고쳤습니다").arg(repaired));
    });

    QAction * cleanBounds = batchMenu->addAction(tr("맵 밖으로 나간 것 치우기"));
    cleanBounds->setToolTip(
        tr("경계 밖에 놓인 유닛·두대드를 지우고 로케이션을 안으로 들입니다. "
           "맵을 줄이거나 남의 맵에서 베껴 붙인 뒤에 씁니다."));
    connect(cleanBounds, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        std::size_t removed = 0;
        document().removeOutOfBounds(&removed);
        if (removed == 0)
        {
            statusBar()->showMessage(tr("맵 밖으로 나간 것이 없습니다"), 2500);
            return;
        }

        onDocumentEdited();
        statusBar()->showMessage(tr("%1개를 치웠습니다").arg(removed), 3000);
    });

    QAction * convertDoodads = batchMenu->addAction(tr("두대드를 지형으로 풀기"));
    convertDoodads->setToolTip(
        tr("두대드 항목을 지우고 지형 타일만 남깁니다. 게임에서 보이는 모습은 "
           "그대로이고, 편집기가 보통 지형처럼 고칠 수 있게 됩니다."));
    connect(convertDoodads, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        std::size_t converted = 0;
        if (!document().convertDoodadsToTerrain(tileset_, &converted))
        {
            statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
            return;
        }

        mapView_->refresh();
        onDocumentEdited();
        statusBar()->showMessage(tr("두대드 %1개를 지형으로 풀었습니다").arg(converted), 3000);
    });

    QAction * randomizeResources = batchMenu->addAction(tr("자원량 섞기…"));
    connect(randomizeResources, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;

        bool accepted = false;
        const int least = QInputDialog::getInt(this, tr("자원량 섞기"),
            tr("가장 적은 양"), 1000, 0, 999999, 100, &accepted);
        if (!accepted)
            return;

        const int most = QInputDialog::getInt(this, tr("자원량 섞기"),
            tr("가장 많은 양"), 1500, 0, 999999, 100, &accepted);
        if (!accepted)
            return;

        std::size_t changed = 0;
        if (!document().randomizeResources(static_cast<std::uint32_t>(least),
                                           static_cast<std::uint32_t>(most), &changed))
        {
            statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
            return;
        }

        mapView_->refreshUnits();
        onDocumentEdited();
        statusBar()->showMessage(tr("자원 유닛 %1개의 양을 섞었습니다").arg(changed), 3000);
    });

    QAction * unprotectAction = scenarioMenu->addAction(tr("보호 해제(&P)…"));
    unprotectAction->setToolTip(
        tr("규격을 벗어나게 만들어 둔 맵을 고쳐 편집·저장할 수 있게 합니다."));
    connect(unprotectAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }

        // 보호 표시가 없어도 문자열 칸을 한계 너머로 부풀려 둔 맵은 그대로
        // 저장되지 않는다. 그런 맵도 고칠 수 있어야 한다.
        constexpr std::size_t kMaxStrings = 32766;
        const bool oversizedStrings = document().info().stringCount > kMaxStrings;

        if (!document().isProtected() && !document().hasPassword() && !oversizedStrings)
        {
            QMessageBox::information(this, tr("보호 해제"),
                                     tr("이 맵은 보호되어 있지 않습니다."));
            return;
        }

        const auto answer = QMessageBox::question(this, tr("보호 해제"),
            tr("맵의 보호를 풉니다. 문자열 표를 줄이고 빠진 구역을 채우며, "
               "저장할 때 아카이브를 새로 씁니다.\n\n계속할까요?"),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
        if (answer != QMessageBox::Yes)
            return;

        std::string report;
        if (!document().unprotect(&report))
        {
            QMessageBox::warning(this, tr("보호 해제 실패"),
                                 QString::fromStdString(document().lastError()));
            return;
        }

        refreshFromDocument();
        QMessageBox::information(this, tr("보호 해제"),
            tr("보호를 풀었습니다.\n\n%1").arg(QString::fromStdString(report)));
    });

    QMenu * triggerMenu = menuBar()->addMenu(tr("트리거(&R)"));

    QAction * switchAction = triggerMenu->addAction(tr("스위치 이름(&W)…"));
    connect(switchAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        auto * editor = new SwitchEditor(document(), this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &SwitchEditor::documentEdited, this, [this] { onDocumentEdited(); });
        editor->show();
    });
    QAction * eudAction = triggerMenu->addAction(tr("EUD 주소 계산기(&U)…"));
    eudAction->setToolTip(
        tr("EUD 트리거의 메모리 주소·EPD·Deaths 자리를 서로 바꾸고, 이름 붙은 "
           "메모리 자리를 찾아봅니다."));
    connect(eudAction, &QAction::triggered, this, [this] {
        auto * calculator = new EudCalculator(this);
        calculator->setAttribute(Qt::WA_DeleteOnClose);
        calculator->show();
    });

    QAction * eudListAction = triggerMenu->addAction(tr("이 맵의 EUD 훑기(&D)…"));
    eudListAction->setToolTip(
        tr("맵 안에서 메모리를 건드리는 조건·동작을 모두 찾아, 리마스터에서 "
           "될 자리인지까지 봅니다."));
    connect(eudListAction, &QAction::triggered, this, &MainWindow::onShowEudUsages);

    QAction * eudBuildAction = triggerMenu->addAction(tr("EUD 빌드 (euddraft)(&B)…"));
    eudBuildAction->setToolTip(
        tr("epScript 를 euddraft 로 컴파일해 맵에 얹습니다. euddraft 는 따로 "
           "받아 두어야 합니다."));
    connect(eudBuildAction, &QAction::triggered, this, [this] {
        if (!document().isOpen())
        {
            statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
            return;
        }
        auto * dialog = new EudBuildDialog(document(), this);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->show();
    });

    QAction * editTriggers = triggerMenu->addAction(tr("트리거 편집기(&E)…"));
    editTriggers->setShortcut(QKeySequence(Qt::CTRL | Qt::SHIFT | Qt::Key_T));
    connect(editTriggers, &QAction::triggered, this, [this] {
        if (!document().isOpen())
            return;
        if (!tileset_.hasUnitGraphics())
        {
            QMessageBox::information(this, tr("트리거"),
                tr("트리거를 다루려면 StarCraft 설치 폴더가 필요합니다.\n"
                   "유닛과 업그레이드 이름표가 게임 데이터에 들어 있기 때문입니다."));
            return;
        }

        auto * editor = new TriggerEditor(document(), tileset_, this);
        editor->setAttribute(Qt::WA_DeleteOnClose);
        connect(editor, &TriggerEditor::documentEdited, this, [this] {
            mapView_->refresh();
            refreshFromDocument();
        });
        editor->show();
    });

    QAction * showTriggers = triggerMenu->addAction(tr("트리거 텍스트 보기(&V)…"));
    showTriggers->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_T));
    connect(showTriggers, &QAction::triggered, this, &MainWindow::onShowTriggers);

    toolMenu->addSeparator();
    QAction * soundAction = toolMenu->addAction(tr("배치 소리(&S)"));
    soundAction->setCheckable(true);
    soundAction->setChecked(true);
    connect(soundAction, &QAction::toggled, this, [this](bool on) {
        if (soundPlayer_ != nullptr)
            soundPlayer_->setEnabled(on);
    });

    QAction * showUnitPalette = toolMenu->addAction(tr("유닛 팔레트(&N)"));
    showUnitPalette->setCheckable(true);
    connect(showUnitPalette, &QAction::toggled, this, [this](bool on) {
        if (unitDock_ != nullptr)
            unitDock_->setVisible(on);
    });
    connect(unitDock_, &QDockWidget::visibilityChanged, showUnitPalette, &QAction::setChecked);

    QAction * showPalette = toolMenu->addAction(tr("타일 팔레트(&P)"));
    showPalette->setCheckable(true);
    connect(showPalette, &QAction::toggled, this, [this](bool on) {
        if (paletteDock_ != nullptr)
            paletteDock_->setVisible(on);
    });
    connect(paletteDock_, &QDockWidget::visibilityChanged, showPalette, &QAction::setChecked);

    QMenu * windowMenu = menuBar()->addMenu(tr("창(&W)"));

#if defined(Q_OS_MACOS)
    QAction * minimize = windowMenu->addAction(tr("최소화"));
    minimize->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_M));
    connect(minimize, &QAction::triggered, this, &QWidget::showMinimized);

    QAction * zoomWindow = windowMenu->addAction(tr("확대/축소"));
    zoomWindow->setToolTip(tr("창을 최대화하거나 원래 크기로 되돌립니다."));
    connect(zoomWindow, &QAction::triggered, this, [this] {
        if (isMaximized())
            showNormal();
        else
            showMaximized();
    });
    windowMenu->addSeparator();
#endif

    QMenu * startMenu = windowMenu->addMenu(tr("시작 위치로 가기"));
    for (int player = 0; player < 8; ++player)
    {
        QAction * action = startMenu->addAction(tr("플레이어 %1").arg(player + 1));
        connect(action, &QAction::triggered, this, [this, player] {
            if (mapView_->jumpToStartLocation(static_cast<std::uint8_t>(player)))
                statusBar()->showMessage(tr("플레이어 %1 시작 위치").arg(player + 1), 2500);
            else
                statusBar()->showMessage(
                    tr("플레이어 %1 의 시작 위치가 없습니다").arg(player + 1), 2500);
        });
    }

    windowMenu->addSeparator();

    QAction * newViewport = windowMenu->addAction(tr("새 보기 창(&N)"));
    newViewport->setToolTip(
        tr("같은 맵을 따로 봅니다. 큰 맵의 먼 두 곳을 나란히 놓고 고칠 때 씁니다."));
    connect(newViewport, &QAction::triggered, this, [this] {
        addViewport();
        statusBar()->showMessage(tr("보기 창을 열었습니다"), 2500);
    });

    QAction * tileViews = windowMenu->addAction(tr("보기 창 늘어놓기(&T)"));
    tileViews->setToolTip(tr("띄워 둔 보기 창을 화면에 겹치지 않게 늘어놓습니다."));
    connect(tileViews, &QAction::triggered, this, [this] {
        if (extraViews_.empty())
        {
            statusBar()->showMessage(tr("늘어놓을 보기 창이 없습니다"), 2500);
            return;
        }
        tileViewports();
    });

    windowMenu->addSeparator();

    QAction * nextTab = windowMenu->addAction(tr("다음 맵"));
    nextTab->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_Tab));
    connect(nextTab, &QAction::triggered, this, [this] {
        if (documents_.size() < 2)
            return;
        switchToDocument((currentDocument_ + 1) % static_cast<int>(documents_.size()));
    });

    QAction * previousTab = windowMenu->addAction(tr("이전 맵"));
    previousTab->setShortcut(QKeySequence(Qt::CTRL | Qt::SHIFT | Qt::Key_Tab));
    connect(previousTab, &QAction::triggered, this, [this] {
        const int count = static_cast<int>(documents_.size());
        if (count < 2)
            return;
        switchToDocument((currentDocument_ - 1 + count) % count);
    });

    QMenu * viewMenu = menuBar()->addMenu(tr("보기(&V)"));

    zoomInAction_ = viewMenu->addAction(tr("확대(&I)"));
    zoomInAction_->setShortcut(QKeySequence::ZoomIn);
    connect(zoomInAction_, &QAction::triggered, mapView_, &MapView::zoomIn);

    zoomOutAction_ = viewMenu->addAction(tr("축소(&O)"));
    zoomOutAction_->setShortcut(QKeySequence::ZoomOut);
    connect(zoomOutAction_, &QAction::triggered, mapView_, &MapView::zoomOut);

    zoomResetAction_ = viewMenu->addAction(tr("실제 크기(&A)"));
    zoomResetAction_->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_0));
    connect(zoomResetAction_, &QAction::triggered, mapView_, &MapView::zoomReset);

    // 배율을 바로 고른다 — 큰 맵을 훑을 때 두 배씩 오가면 단계가 성기다.
    QMenu * zoomMenu = viewMenu->addMenu(tr("배율"));
    {
        std::size_t count = 0;
        const double * steps = MapView::zoomSteps(&count);
        for (std::size_t i = count; i-- > 0;)
        {
            const double step = steps[i];
            QAction * choice = zoomMenu->addAction(
                tr("%1%").arg(QString::number(step * 100, 'g', 3)));
            connect(choice, &QAction::triggered, this, [this, step] {
                mapView_->setZoom(step);
                statusBar()->showMessage(
                    tr("배율 %1%").arg(QString::number(step * 100, 'g', 3)), 2000);
            });
        }
    }

    viewMenu->addSeparator();

    QAction * clearCaches = viewMenu->addAction(tr("그림 버퍼 비우기"));
    clearCaches->setToolTip(
        tr("지형·유닛 그림을 담아 둔 것을 버리고 다시 그립니다. 모드 자료를 "
           "바꿔 끼웠는데 옛 그림이 남아 있을 때 씁니다."));
    connect(clearCaches, &QAction::triggered, this, [this] {
        forEachView([](MapView * view) { view->refresh(); });
        if (tilePalette_ != nullptr)
            tilePalette_->clearCache();
        if (unitPalette_ != nullptr)
            unitPalette_->clearCache();
        if (miniMap_ != nullptr)
            miniMap_->refresh();
        statusBar()->showMessage(tr("그림을 다시 그렸습니다"), 2500);
    });

    if (objectTree_ != nullptr)
    {
        QAction * toggleTree = objectTree_->toggleViewAction();
        toggleTree->setText(tr("오브젝트 목록(&J)"));
        toggleTree->setToolTip(
            tr("맵에 놓인 유닛·스프라이트·두대드·로케이션을 목록에서 짚어 갑니다."));
        viewMenu->addAction(toggleTree);
    }

    if (logPanel_ != nullptr)
    {
        QAction * toggleLog = logPanel_->toggleViewAction();
        toggleLog->setText(tr("로그(&L)"));
        toggleLog->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_QuoteLeft));
        toggleLog->setToolTip(
            tr("열기·저장·검사에서 나온 글과 자리 있는 문제를 아래에 둡니다."));
        viewMenu->addAction(toggleLog);
    }

    viewMenu->addSeparator();

    // 보임 / 옅게 / 숨김. 숨기면 뒤를 보기 좋지만 거기 무엇이 있었는지
    // 잊게 되므로 그 사이 단계를 둔다.
    const auto addVisibilityMenu =
        [this, viewMenu](const QString & title, const QKeySequence & shortcut,
                         MapView::Visibility current,
                         void (MapView::*setter)(MapView::Visibility)) {
        QMenu * menu = viewMenu->addMenu(title);
        auto * group = new QActionGroup(this);
        group->setExclusive(true);

        const std::pair<QString, MapView::Visibility> choices[] {
            { tr("보임"),   MapView::Visibility::Shown },
            { tr("옅게"),   MapView::Visibility::Faded },
            { tr("숨김"),   MapView::Visibility::Hidden },
        };

        bool first = true;
        for (const auto & [label, value] : choices)
        {
            QAction * action = menu->addAction(label);
            action->setCheckable(true);
            action->setChecked(value == current);
            group->addAction(action);

            if (first && !shortcut.isEmpty())
            {
                // 단축키는 보임/숨김을 오가는 데 쓴다.
                first = false;
            }

            connect(action, &QAction::triggered, this, [this, value, setter] {
                (mapView_->*setter)(value);
            });
        }
        return menu;
    };

    addVisibilityMenu(tr("유닛 표시(&U)"), QKeySequence(Qt::CTRL | Qt::Key_1),
                      mapView_->unitVisibility(), &MapView::setUnitVisibility);
    addVisibilityMenu(tr("스프라이트 표시(&Z)"), QKeySequence(),
                      mapView_->spriteVisibility(), &MapView::setSpriteVisibility);

    QAction * toggleUnits = viewMenu->addAction(tr("유닛 보임·숨김 바꾸기"));
    toggleUnits->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_1));
    connect(toggleUnits, &QAction::triggered, this, [this] {
        mapView_->setUnitVisibility(
            mapView_->unitVisibility() == MapView::Visibility::Hidden
                ? MapView::Visibility::Shown : MapView::Visibility::Hidden);
    });

    QAction * showLocations = viewMenu->addAction(tr("로케이션 표시(&L)"));
    showLocations->setCheckable(true);
    showLocations->setChecked(mapView_->locationsVisible());
    showLocations->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_2));
    connect(showLocations, &QAction::toggled, mapView_, &MapView::setLocationsVisible);

    QAction * showGrid = viewMenu->addAction(tr("격자 표시(&G)"));
    showGrid->setCheckable(true);
    showGrid->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_G));
    connect(showGrid, &QAction::toggled, mapView_, &MapView::setGridVisible);

    QAction * animateUnits = viewMenu->addAction(tr("유닛 애니메이션"));
    animateUnits->setCheckable(true);
    animateUnits->setChecked(false);
    animateUnits->setToolTip(
        tr("맵 위의 유닛·스프라이트를 게임처럼 움직입니다. "
           "좌표를 찍기 불편해질 수 있어 기본은 꺼 둡니다."));
    animationTimer_ = new QTimer(this);
    // 게임 Fastest 속도. MappingCore GameClock 과 같다.
    animationTimer_->setInterval(42);
    connect(animationTimer_, &QTimer::timeout, this, [this] {
        tileset_.advanceAnimation();
        forEachView([](MapView * view) { view->refreshUnitGraphics(); });
    });
    connect(animateUnits, &QAction::toggled, this, [this](bool on) {
        forEachView([on](MapView * view) { view->setUnitAnimation(on); });
        if (on)
        {
            animationTimer_->start();
            statusBar()->showMessage(tr("유닛 애니메이션을 켰습니다"), 2500);
        }
        else
        {
            animationTimer_->stop();
            tileset_.clearAnimationActors();
            forEachView([](MapView * view) { view->refreshUnitGraphics(); });
            statusBar()->showMessage(tr("유닛 애니메이션을 껐습니다"), 2500);
        }
    });

    // 지형 성질을 색으로 겹쳐 본다 — 지형을 맞추거나 길목을 살필 때 쓴다.
    QMenu * overlayMenu = viewMenu->addMenu(tr("지형 겹쳐 보기"));
    auto * overlayGroup = new QActionGroup(this);
    overlayGroup->setExclusive(true);
    const struct { MapView::TerrainOverlay value; const char * label; } kOverlays[] {
        { MapView::TerrainOverlay::None,      QT_TR_NOOP("없음") },
        { MapView::TerrainOverlay::Elevation, QT_TR_NOOP("높이") },
        { MapView::TerrainOverlay::Walkable,  QT_TR_NOOP("지날 수 있는 곳") },
        { MapView::TerrainOverlay::Buildable, QT_TR_NOOP("지을 수 있는 곳") },
        { MapView::TerrainOverlay::Creep,     QT_TR_NOOP("크립 위에만 짓는 땅") },
    };
    for (const auto & choice : kOverlays)
    {
        QAction * action = overlayMenu->addAction(tr(choice.label));
        action->setCheckable(true);
        action->setChecked(choice.value == mapView_->terrainOverlay());
        overlayGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, choice] {
            mapView_->setTerrainOverlay(choice.value);
            statusBar()->showMessage(tr("지형 겹쳐 보기: %1").arg(tr(choice.label)), 2500);
        });
    }

    QAction * showAiTowns = viewMenu->addAction(tr("AI 타운 표시(&J)"));
    showAiTowns->setCheckable(true);
    showAiTowns->setToolTip(
        tr("트리거의 \"Run AI Script At Location\" 이 가리키는 로케이션입니다. "
           "컴퓨터가 어디를 거점으로 삼는지 보여 줍니다."));
    connect(showAiTowns, &QAction::toggled, mapView_, &MapView::setAiTownsVisible);

    QAction * showPathAreas = viewMenu->addAction(tr("길 영역 나눠 보기(&H)"));
    showPathAreas->setCheckable(true);
    showPathAreas->setToolTip(
        tr("지상 유닛이 오갈 수 있는 곳을 색으로 묶습니다. 같은 색이면 "
           "서로 갈 수 있습니다. 게임의 정확한 길찾기와는 다릅니다."));
    connect(showPathAreas, &QAction::toggled, mapView_, &MapView::setPathAreasVisible);

    QAction * translucentCreep = viewMenu->addAction(tr("크립 옅게(&E)"));
    translucentCreep->setCheckable(true);
    connect(translucentCreep, &QAction::toggled, mapView_, &MapView::setCreepTranslucent);

    QAction * hideRevealers = viewMenu->addAction(tr("맵 리빌러 감추기(&M)"));
    hideRevealers->setCheckable(true);
    connect(hideRevealers, &QAction::toggled, mapView_, &MapView::setRevealersHidden);

    QAction * showFogPreview = viewMenu->addAction(tr("안개 미리보기(&W)"));
    showFogPreview->setCheckable(true);
    showFogPreview->setToolTip(
        tr("놓인 유닛의 시야로 게임 시작 때 무엇이 보일지 그립니다. "
           "MASK 를 칠해 만든 가리개와는 다릅니다."));
    connect(showFogPreview, &QAction::toggled, mapView_, &MapView::setFogPreviewVisible);

    QMenu * fogPreviewMenu = viewMenu->addMenu(tr("안개 미리보기 플레이어"));
    auto * fogPreviewGroup = new QActionGroup(this);
    fogPreviewGroup->setExclusive(true);
    for (int player = 0; player < 12; ++player)
    {
        QAction * action = fogPreviewMenu->addAction(tr("플레이어 %1").arg(player + 1));
        action->setCheckable(true);
        action->setChecked(player == 0);
        fogPreviewGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, player] {
            mapView_->setFogPreviewPlayer(static_cast<std::uint8_t>(player));
        });
    }

    QAction * showPylons = viewMenu->addAction(tr("파일런 전력 범위(&Y)"));
    showPylons->setCheckable(true);
    showPylons->setToolTip(
        tr("프로토스 건물을 지을 수 있는 범위입니다. 게임 자료에 값이 없어 "
           "널리 쓰이는 크기(가로 16·세로 10 타일)로 그립니다."));
    connect(showPylons, &QAction::toggled, mapView_, &MapView::setPylonRangeVisible);

    QAction * showRanges = viewMenu->addAction(tr("고른 유닛의 사거리·시야(&R)"));
    showRanges->setCheckable(true);
    showRanges->setToolTip(
        tr("고른 유닛에 시야(점선)·탐지(일점쇄선)·지상 사거리(실선)·"
           "공중 사거리(파선)를 원으로 그립니다."));
    connect(showRanges, &QAction::toggled, mapView_, &MapView::setUnitRangesVisible);

    QAction * showTileValues = viewMenu->addAction(tr("타일 번호 표시(&T)"));
    showTileValues->setCheckable(true);
    showTileValues->setToolTip(tr("칸마다 타일 번호를 적습니다. 많이 확대해야 보입니다."));
    connect(showTileValues, &QAction::toggled, mapView_, &MapView::setTileValuesVisible);

    QAction * showLinks = viewMenu->addAction(tr("유닛 연결 표시(&K)"));
    showLinks->setCheckable(true);
    showLinks->setChecked(mapView_->unitLinksVisible());
    showLinks->setToolTip(
        tr("애드온이 붙은 건물과 이어진 나이더스 굴을 선으로 잇습니다."));
    connect(showLinks, &QAction::toggled, mapView_, &MapView::setUnitLinksVisible);

    QAction * showFog = viewMenu->addAction(tr("시야 가리개 표시(&F)"));
    showFog->setCheckable(true);
    showFog->setChecked(mapView_->fogVisible());
    showFog->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_4));
    connect(showFog, &QAction::toggled, mapView_, &MapView::setFogVisible);

    QMenu * gridMenu = viewMenu->addMenu(tr("격자 크기"));
    auto * gridGroup = new QActionGroup(this);
    gridGroup->setExclusive(true);
    const struct { int pixels; const char * label; } kGridSizes[] {
        {   8, QT_TR_NOOP("아주 촘촘 (8)") },
        {  16, QT_TR_NOOP("촘촘 (16)") },
        {  32, QT_TR_NOOP("한 타일 (32)") },
        {  64, QT_TR_NOOP("성김 (64)") },
        { 128, QT_TR_NOOP("아주 성김 (128)") },
    };
    for (const auto & choice : kGridSizes)
    {
        QAction * action = gridMenu->addAction(tr(choice.label));
        action->setCheckable(true);
        action->setChecked(choice.pixels == mapView_->gridSize());
        gridGroup->addAction(action);
        connect(action, &QAction::triggered, this, [this, choice] {
            mapView_->setGridSize(choice.pixels);
            mapView_->setGridVisible(true);
        });
    }

    QAction * gridColorAction = viewMenu->addAction(tr("격자 색…"));
    connect(gridColorAction, &QAction::triggered, this, [this] {
        const QColor chosen = QColorDialog::getColor(
            mapView_->gridColor(), this, tr("격자 색"),
            QColorDialog::ShowAlphaChannel);
        if (chosen.isValid())
            mapView_->setGridColor(chosen);
    });

    QAction * showCreep = viewMenu->addAction(tr("크립 표시(&C)"));
    showCreep->setCheckable(true);
    showCreep->setChecked(mapView_->creepVisible());
    showCreep->setShortcut(QKeySequence(Qt::CTRL | Qt::Key_3));
    connect(showCreep, &QAction::toggled, mapView_, &MapView::setCreepVisible);

    QAction * aboutAction = new QAction(
        tr("%1 정보").arg(QString::fromLatin1(kAppName)), this);
    aboutAction->setMenuRole(QAction::AboutRole);
    connect(aboutAction, &QAction::triggered, this, [this] {
        QMessageBox::about(
            this,
            tr("%1 정보").arg(QString::fromLatin1(kAppName)),
            tr("<h3>%1 %2</h3>"
               "<p>StarCraft: Brood War / Remastered 맵 에디터.</p>"
               "<p>이 프로그램은 MIT 라이선스입니다. Qt 는 LGPLv3 조건으로 "
               "동적 링크합니다.</p>")
                .arg(QString::fromLatin1(kAppName),
                     QStringLiteral(SPLASH_VERSION)));
    });

#if defined(Q_OS_MACOS)
    // AboutRole 이면 상단바 앱 메뉴로 옮겨진다. 도움말 메뉴는 비우지 않는다.
    fileMenu->addAction(aboutAction);
    // 상단바 관례: 파일 · 편집 · 보기 · (앱 메뉴) · 창
    menuBar()->removeAction(viewMenu->menuAction());
    menuBar()->insertMenu(toolMenu->menuAction(), viewMenu);
#else
    QMenu * helpMenu = menuBar()->addMenu(tr("도움말(&H)"));
    helpMenu->addAction(aboutAction);
#endif
}

void MainWindow::onUndo()
{
    if (!document().undo())
    {
        statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
        return;
    }
    mapView_->clearSelection();
    mapView_->refresh();
    refreshFromDocument();
    statusBar()->showMessage(tr("실행 취소"), 2000);
}

void MainWindow::onRedo()
{
    if (!document().redo())
    {
        statusBar()->showMessage(QString::fromStdString(document().lastError()), 3000);
        return;
    }
    mapView_->clearSelection();
    mapView_->refresh();
    refreshFromDocument();
    statusBar()->showMessage(tr("다시 실행"), 2000);
}

void MainWindow::onDeleteSelection()
{
    if (!mapView_->deleteSelectedUnit())
        statusBar()->showMessage(tr("선택된 유닛이 없습니다."), 2000);
}

void MainWindow::forEachView(const std::function<void(MapView *)> & apply)
{
    if (mapView_ != nullptr)
        apply(mapView_);

    for (QDockWidget * dock : extraViews_)
    {
        if (dock == nullptr)
            continue;
        if (auto * view = qobject_cast<MapView *>(dock->widget()))
            apply(view);
    }
}

void MainWindow::addViewport()
{
    auto * view = new MapView(this);
    view->setTileset(&tileset_);
    view->setDocument(document().isOpen() ? &document() : nullptr);
    if (mapView_ != nullptr)
        view->setUnitAnimation(mapView_->unitAnimation());

    // 새 창에서 고친 것도 다른 창에 곧바로 비친다.
    connect(view, &MapView::documentEdited, this, &MainWindow::onDocumentEdited);
    connect(view, &MapView::placementRejected, this, [this](const QString & reason) {
        statusBar()->showMessage(reason, 3000);
    });

    auto * dock = new QDockWidget(tr("보기 %1").arg(extraViews_.size() + 2), this);
    dock->setWidget(view);
    dock->setAttribute(Qt::WA_DeleteOnClose);
    dock->setAllowedAreas(Qt::AllDockWidgetAreas);
    dock->setFloating(true);
    dock->resize(520, 400);

    // 닫힌 창은 목록에서도 뺀다 — 남겨 두면 죽은 포인터를 건드린다.
    connect(dock, &QObject::destroyed, this, [this, dock] {
        extraViews_.erase(std::remove(extraViews_.begin(), extraViews_.end(), dock),
                          extraViews_.end());
    });

    extraViews_.push_back(dock);
    dock->show();

    // 주 화면이 보고 있는 자리에서 시작한다.
    if (mapView_ != nullptr)
        view->centerOnMap(mapView_->visibleMapRect().center());
}

void MainWindow::rebuildProfileMenu()
{
    if (profileMenu_ == nullptr)
        return;

    profileMenu_->clear();

    QSettings settings;
    const QStringList names = settings.value(QStringLiteral("profileNames")).toStringList();

    if (names.isEmpty())
    {
        QAction * empty = profileMenu_->addAction(tr("(없음)"));
        empty->setEnabled(false);
    }
    else
    {
        for (const QString & name : names)
        {
            QAction * choice = profileMenu_->addAction(name);
            connect(choice, &QAction::triggered, this, [this, name] { applyProfile(name); });
        }
    }

    profileMenu_->addSeparator();

    QAction * save = profileMenu_->addAction(tr("지금 설정을 프로필로 저장…"));
    connect(save, &QAction::triggered, this, [this] {
        bool accepted = false;
        const QString name = QInputDialog::getText(
            this, tr("프로필 저장"), tr("이름"), QLineEdit::Normal, QString(), &accepted);
        if (!accepted || name.trimmed().isEmpty())
            return;

        QSettings settings;
        QStringList names = settings.value(QStringLiteral("profileNames")).toStringList();
        if (!names.contains(name))
            names << name;
        settings.setValue(QStringLiteral("profileNames"), names);
        settings.setValue(QStringLiteral("profile/%1/install").arg(name),
                          settings.value(kInstallPathKey));
        settings.setValue(QStringLiteral("profile/%1/mods").arg(name),
                          settings.value(QStringLiteral("modArchives")));

        rebuildProfileMenu();
        statusBar()->showMessage(tr("프로필 '%1' 을 저장했습니다").arg(name), 3000);
    });

    if (!names.isEmpty())
    {
        QMenu * removeMenu = profileMenu_->addMenu(tr("프로필 지우기"));
        for (const QString & name : names)
        {
            QAction * choice = removeMenu->addAction(name);
            connect(choice, &QAction::triggered, this, [this, name] {
                QSettings settings;
                QStringList names = settings.value(QStringLiteral("profileNames")).toStringList();
                names.removeAll(name);
                settings.setValue(QStringLiteral("profileNames"), names);
                settings.remove(QStringLiteral("profile/%1").arg(name));

                rebuildProfileMenu();
                statusBar()->showMessage(tr("프로필 '%1' 을 지웠습니다").arg(name), 3000);
            });
        }
    }
}

void MainWindow::applyProfile(const QString & name)
{
    QSettings settings;
    const QString install =
        settings.value(QStringLiteral("profile/%1/install").arg(name)).toString();
    const QStringList mods =
        settings.value(QStringLiteral("profile/%1/mods").arg(name)).toStringList();

    settings.setValue(QStringLiteral("modArchives"), mods);

    if (install.isEmpty())
    {
        statusBar()->showMessage(tr("프로필 '%1' 에 설치 폴더가 없습니다").arg(name), 3000);
        return;
    }

    loadTilesetFrom(install, /*announce*/ true);
    statusBar()->showMessage(
        tr("프로필 '%1' 로 바꿨습니다 (모드 자료 %2개)").arg(name).arg(mods.size()), 3000);
}

void MainWindow::onManageModArchives()
{
    QDialog dialog(this);
    dialog.setWindowTitle(tr("모드 자료"));
    dialog.resize(560, 360);

    auto * list = new QListWidget(&dialog);
    for (const QString & path :
         QSettings().value(QStringLiteral("modArchives")).toStringList())
    {
        list->addItem(path);
    }

    auto * hint = new QLabel(
        tr("위에 있는 MPQ 가 먼저 쓰입니다. 여기 없는 파일은 게임 설치본에서 "
           "읽습니다."), &dialog);
    hint->setWordWrap(true);

    auto * add = new QPushButton(tr("추가…"), &dialog);
    auto * remove = new QPushButton(tr("빼기"), &dialog);
    auto * up = new QPushButton(tr("위로"), &dialog);
    auto * down = new QPushButton(tr("아래로"), &dialog);

    connect(add, &QPushButton::clicked, &dialog, [&dialog, list] {
        const QStringList chosen = QFileDialog::getOpenFileNames(
            &dialog, tr("모드 MPQ 고르기"), QString(),
            tr("MPQ 파일 (*.mpq *.MPQ *.snp *.exe);;모든 파일 (*)"));
        for (const QString & path : chosen)
        {
            if (list->findItems(path, Qt::MatchExactly).isEmpty())
                list->addItem(path);
        }
    });

    connect(remove, &QPushButton::clicked, &dialog, [list] {
        qDeleteAll(list->selectedItems());
    });

    const auto move = [list](int delta) {
        const int row = list->currentRow();
        const int target = row + delta;
        if (row < 0 || target < 0 || target >= list->count())
            return;
        list->insertItem(target, list->takeItem(row));
        list->setCurrentRow(target);
    };
    connect(up, &QPushButton::clicked, &dialog, [move] { move(-1); });
    connect(down, &QPushButton::clicked, &dialog, [move] { move(1); });

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * side = new QVBoxLayout();
    side->addWidget(add);
    side->addWidget(remove);
    side->addSpacing(12);
    side->addWidget(up);
    side->addWidget(down);
    side->addStretch(1);

    auto * row = new QHBoxLayout();
    row->addWidget(list, 1);
    row->addLayout(side);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addWidget(hint);
    layout->addLayout(row, 1);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    QStringList paths;
    for (int i = 0; i < list->count(); ++i)
        paths << list->item(i)->text();

    QSettings().setValue(QStringLiteral("modArchives"), paths);

    // 자료가 바뀌었으니 게임 자료를 다시 읽는다.
    const QString install = QSettings().value(kInstallPathKey).toString();
    if (!install.isEmpty())
        loadTilesetFrom(install, /*announce*/ true);

    statusBar()->showMessage(
        paths.isEmpty() ? tr("모드 자료를 모두 뺐습니다")
                        : tr("모드 자료 %1개를 얹었습니다").arg(paths.size()), 3000);
}

void MainWindow::tileViewports()
{
    // 떠 있는 창만 옮긴다 — 가장자리에 붙인 창은 Qt 가 자리를 맡고 있다.
    std::vector<QDockWidget *> floating;
    for (QDockWidget * dock : extraViews_)
    {
        if (dock != nullptr && dock->isFloating() && dock->isVisible())
            floating.push_back(dock);
    }

    if (floating.empty())
        return;

    // 주 창 오른쪽·아래로 격자를 이룬다. 화면 밖으로 나가지 않게 가둔다.
    const QRect area = geometry();
    const int columns = static_cast<int>(std::ceil(std::sqrt(double(floating.size()))));
    const int rows = static_cast<int>(std::ceil(double(floating.size()) / columns));

    const int cellWidth = std::max(320, area.width() / columns);
    const int cellHeight = std::max(240, area.height() / rows);

    for (std::size_t i = 0; i < floating.size(); ++i)
    {
        const int column = static_cast<int>(i) % columns;
        const int row = static_cast<int>(i) / columns;

        floating[i]->setGeometry(area.left() + column * cellWidth,
                                 area.top() + row * cellHeight,
                                 cellWidth - 8, cellHeight - 8);
    }
}

void MainWindow::onDocumentEdited()
{
    // 편집으로 유닛 목록이 바뀌었으니 뷰의 캐시도 무효가 된다.
    forEachView([](MapView * view) { view->refresh(); });
    refreshFromDocument();
}

void MainWindow::onSelectionChanged(int unitIndex)
{
    if (deleteAction_ != nullptr)
        deleteAction_->setEnabled(unitIndex >= 0);

    if (unitIndex < 0)
    {
        // 유닛이 아니면 로케이션이 잡혔을 수 있다.
        const int locationIndex = mapView_->selectedLocation();
        const auto & locations = document().locations();
        if (locationIndex >= 0 && static_cast<std::size_t>(locationIndex) < locations.size())
        {
            const auto & location = locations[static_cast<std::size_t>(locationIndex)];
            statusBar()->showMessage(
                tr("로케이션 #%1  %2  (%3, %4)-(%5, %6)")
                    .arg(location.index)
                    .arg(location.name.empty() ? tr("(이름 없음)")
                                               : QString::fromStdString(location.name))
                    .arg(location.left).arg(location.top)
                    .arg(location.right).arg(location.bottom));
            return;
        }

        statusBar()->clearMessage();
        return;
    }

    const auto & units = document().units();
    if (static_cast<std::size_t>(unitIndex) >= units.size())
        return;

    const auto & unit = units[static_cast<std::size_t>(unitIndex)];
    statusBar()->showMessage(
        tr("#%1  %2  P%3  (%4, %5)")
            .arg(unitIndex)
            .arg(QString::fromStdString(unit.typeName))
            .arg(unit.owner + 1)
            .arg(unit.x)
            .arg(unit.y));
}

namespace {

/// 타일셋 고르는 콤보를 만든다. 순서는 CHK 의 ERA 값과 같다.
QComboBox * makeTilesetBox(QWidget * parent, std::uint16_t current)
{
    auto * box = new QComboBox(parent);
    for (std::uint16_t id = 0; id < 8; ++id)
        box->addItem(QString::fromStdString(splash::chk::tilesetDisplayName(id)), id);
    box->setCurrentIndex(current % 8);
    return box;
}

} // namespace

void MainWindow::onNewMap()
{
    // 새 맵은 새 탭에 만든다. 열어 둔 맵을 밀어내지 않으므로 저장을
    // 물을 이유가 없다 — 닫을 때 묻는다.
    QDialog dialog(this);
    dialog.setWindowTitle(tr("새 맵"));

    auto * form = new QFormLayout();

    auto * widthBox = new QSpinBox(&dialog);
    widthBox->setRange(32, 256);
    widthBox->setSingleStep(32);
    widthBox->setValue(64);

    auto * heightBox = new QSpinBox(&dialog);
    heightBox->setRange(32, 256);
    heightBox->setSingleStep(32);
    heightBox->setValue(64);

    // 자주 쓰는 크기를 먼저 고르게 한다. 직접 입력도 그대로 된다.
    auto * presetBox = new QComboBox(&dialog);
    presetBox->addItem(tr("직접 입력"), QPoint(0, 0));
    for (const QPoint & size : {QPoint(64, 64), QPoint(96, 96), QPoint(128, 128),
                                QPoint(128, 96), QPoint(192, 192), QPoint(256, 256),
                                QPoint(256, 128)})
    {
        presetBox->addItem(tr("%1 x %2").arg(size.x()).arg(size.y()), size);
    }
    presetBox->setCurrentIndex(1); // 64x64

    connect(presetBox, &QComboBox::currentIndexChanged, &dialog,
            [presetBox, widthBox, heightBox](int) {
        const QPoint size = presetBox->currentData().toPoint();
        if (size.x() > 0)
        {
            widthBox->setValue(size.x());
            heightBox->setValue(size.y());
        }
    });

    auto * tilesetBox = makeTilesetBox(&dialog, 4); // Jungle

    // 시작 지형 — 타일셋마다 종류가 다르므로 타일셋을 바꾸면 다시 채운다.
    auto * terrainBox = new QComboBox(&dialog);
    const auto fillTerrain = [this, terrainBox](std::uint16_t tilesetId) {
        terrainBox->clear();
        if (!tileset_.isLoaded())
        {
            terrainBox->addItem(tr("기본"), 0);
            return;
        }
        for (const auto & type : tileset_.terrainTypes(tilesetId))
        {
            terrainBox->addItem(QString::fromStdString(type.name),
                                static_cast<qulonglong>(type.brushIndex));
        }
        if (terrainBox->count() == 0)
            terrainBox->addItem(tr("기본"), 0);
    };
    fillTerrain(4);

    connect(tilesetBox, &QComboBox::currentIndexChanged, &dialog,
            [tilesetBox, fillTerrain](int) {
        fillTerrain(static_cast<std::uint16_t>(tilesetBox->currentData().toInt()));
    });

    auto * formatBox = new QComboBox(&dialog);
    formatBox->addItem(tr("브루드워 (.scx)"), int(splash::io::MapFormat::ExpansionScx));
    formatBox->addItem(tr("하이브리드 (.scm)"), int(splash::io::MapFormat::HybridScm));
    formatBox->addItem(tr("리마스터 (.scx)"), int(splash::io::MapFormat::RemasteredScx));

    // 기본 트리거 — 옵저버가 있는 세트는 그 인원수만큼 겨루고 나머지는 구경한다.
    auto * triggerBox = new QComboBox(&dialog);
    triggerBox->addItem(tr("넣지 않음"),
                        int(splash::io::MapArchive::DefaultTriggers::None));
    triggerBox->addItem(tr("기본 melee"),
                        int(splash::io::MapArchive::DefaultTriggers::Melee));
    for (int players = 2; players <= 7; ++players)
    {
        triggerBox->addItem(tr("melee + 옵저버 (%1명 대전)").arg(players),
                            players);
    }
    triggerBox->setCurrentIndex(1);

    form->addRow(tr("크기 프리셋"), presetBox);
    form->addRow(tr("가로 (타일)"), widthBox);
    form->addRow(tr("세로 (타일)"), heightBox);
    form->addRow(tr("타일셋"), tilesetBox);
    form->addRow(tr("시작 지형"), terrainBox);
    form->addRow(tr("포맷"), formatBox);
    form->addRow(tr("기본 트리거"), triggerBox);

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addLayout(form);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    const auto format =
        static_cast<splash::io::MapFormat>(formatBox->currentData().toInt());

    // 열어 둔 맵이 있으면 새 탭에 만든다.
    if (document().isOpen())
    {
        const int index = addDocumentTab();
        switchToDocument(index);
    }

    if (!document().createNew(format,
                             static_cast<std::uint16_t>(tilesetBox->currentData().toInt()),
                             static_cast<std::uint16_t>(widthBox->value()),
                             static_cast<std::uint16_t>(heightBox->value()),
                             static_cast<splash::io::MapArchive::DefaultTriggers>(
                                 triggerBox->currentData().toInt()),
                             tileset_.isLoaded() ? &tileset_ : nullptr,
                             static_cast<std::size_t>(terrainBox->currentData().toULongLong())))
    {
        recordError(tr("새 맵을 만들지 못했습니다: %1")
                        .arg(QString::fromStdString(document().lastError())),
                    /*alsoStatus*/ false);
        QMessageBox::warning(this, tr("새 맵 실패"),
                             QString::fromStdString(document().lastError()));
        return;
    }

    // 따로 연 보기 창도 같은 맵을 보게 한다.
    forEachView([this](MapView * view) { view->setDocument(&document()); });
    mapView_->refresh();
    miniMap_->setDocument(&document());

    if (tilePalette_ != nullptr)
        tilePalette_->setTilesetId(document().info().tilesetId);
    if (unitPalette_ != nullptr)
        unitPalette_->setTilesetId(document().info().tilesetId);

    mapView_->clearSelection();
    mapView_->refresh();
    refreshFromDocument();
    refreshProblemList();
    recordInfo(tr("새 맵을 만들었습니다"));
}

void MainWindow::onMapProperties()
{
    if (!document().isOpen())
        return;

    const auto & info = document().info();

    QDialog dialog(this);
    dialog.setWindowTitle(tr("맵 속성"));
    dialog.resize(460, 320);

    auto * form = new QFormLayout();

    auto * nameEdit = new QLineEdit(QString::fromStdString(info.name), &dialog);
    auto * descEdit = new QPlainTextEdit(QString::fromStdString(info.description), &dialog);
    descEdit->setMaximumHeight(120);

    auto * tilesetBox = makeTilesetBox(&dialog, info.tilesetId);

    auto * widthBox = new QSpinBox(&dialog);
    widthBox->setRange(32, 256);
    widthBox->setValue(info.width);

    auto * heightBox = new QSpinBox(&dialog);
    heightBox->setRange(32, 256);
    heightBox->setValue(info.height);

    auto * warn = new QLabel(
        tr("크기를 바꾸면 실행 취소 이력이 지워집니다 — 여러 섹션을 한꺼번에 "
           "건드리므로 절반만 되돌리면 맵이 어긋납니다."), &dialog);
    warn->setWordWrap(true);

    form->addRow(tr("이름"), nameEdit);
    form->addRow(tr("설명"), descEdit);
    form->addRow(tr("타일셋"), tilesetBox);
    form->addRow(tr("가로 (타일)"), widthBox);
    form->addRow(tr("세로 (타일)"), heightBox);

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addLayout(form);
    layout->addWidget(warn);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    bool changed = false;

    if (nameEdit->text().toStdString() != info.name)
        changed |= document().setScenarioName(nameEdit->text().toStdString());

    if (descEdit->toPlainText().toStdString() != info.description)
        changed |= document().setScenarioDescription(descEdit->toPlainText().toStdString());

    const auto newTileset = static_cast<std::uint16_t>(tilesetBox->currentData().toInt());
    if (newTileset != info.tilesetId)
    {
        changed |= document().setTileset(newTileset);
        if (tilePalette_ != nullptr)
            tilePalette_->setTilesetId(newTileset);
        if (unitPalette_ != nullptr)
            unitPalette_->setTilesetId(newTileset);
    }

    const auto newWidth = static_cast<std::uint16_t>(widthBox->value());
    const auto newHeight = static_cast<std::uint16_t>(heightBox->value());
    if (newWidth != info.width || newHeight != info.height)
        changed |= document().setDimensions(newWidth, newHeight);

    if (changed)
    {
        mapView_->clearSelection();
        mapView_->refresh();
        refreshFromDocument();
        statusBar()->showMessage(tr("맵 속성을 바꿨습니다"), 3000);
    }
}

void MainWindow::rememberRecentFile(const QString & path)
{
    if (path.isEmpty())
        return;

    QSettings settings;
    QStringList recent = settings.value(QStringLiteral("recentFiles")).toStringList();

    recent.removeAll(path);
    recent.prepend(path);
    while (recent.size() > 8)
        recent.removeLast();

    settings.setValue(QStringLiteral("recentFiles"), recent);
    rebuildRecentMenu();
}

void MainWindow::rebuildRecentMenu()
{
    if (recentMenu_ == nullptr)
        return;

    recentMenu_->clear();

    const QStringList recent =
        QSettings().value(QStringLiteral("recentFiles")).toStringList();

    if (recent.isEmpty())
    {
        QAction * empty = recentMenu_->addAction(tr("(없음)"));
        empty->setEnabled(false);
        return;
    }

    for (const QString & path : recent)
    {
        // 메뉴에는 파일 이름만 보이고, 전체 경로는 툴팁으로 둔다.
        QAction * action = recentMenu_->addAction(QFileInfo(path).fileName());
        action->setToolTip(path);
        connect(action, &QAction::triggered, this, [this, path] { openPath(path); });
    }

    recentMenu_->addSeparator();
    QAction * clear = recentMenu_->addAction(tr("목록 비우기"));
    connect(clear, &QAction::triggered, this, [this] {
        QSettings().remove(QStringLiteral("recentFiles"));
        rebuildRecentMenu();
    });
}

void MainWindow::onStringEditor()
{
    if (!document().isOpen())
        return;

    auto * editor = new StringEditor(document(), this);
    editor->setAttribute(Qt::WA_DeleteOnClose);
    connect(editor, &StringEditor::documentEdited, this, [this] {
        mapView_->refresh();
        refreshFromDocument();
    });
    editor->show();
}

void MainWindow::onPlayerSettings()
{
    if (!document().isOpen())
        return;

    const auto settings = document().playerSettings();
    const auto forces = document().forceNames();
    if (settings.empty())
        return;

    QDialog dialog(this);
    dialog.setWindowTitle(tr("플레이어 설정"));
    dialog.resize(720, 620);

    auto * grid = new QGridLayout();
    grid->addWidget(new QLabel(tr("플레이어"), &dialog), 0, 0);
    grid->addWidget(new QLabel(tr("종족"), &dialog), 0, 1);
    grid->addWidget(new QLabel(tr("슬롯"), &dialog), 0, 2);
    grid->addWidget(new QLabel(tr("세력"), &dialog), 0, 3);
    grid->addWidget(new QLabel(tr("색"), &dialog), 0, 4);

    // Chk::Race 와 Sc::Player::SlotType 의 값들.
    const std::vector<std::pair<QString, int>> races {
        {tr("저그"), 0}, {tr("테란"), 1}, {tr("프로토스"), 2},
        {tr("독립"), 3}, {tr("중립"), 4}, {tr("선택 가능"), 5},
        {tr("무작위"), 6}, {tr("사용 안 함"), 7},
    };
    // 이름을 slots 로 두면 Qt 의 slots 매크로와 부딪힌다.
    const std::vector<std::pair<QString, int>> slotChoices {
        {tr("사용 안 함"), 0}, {tr("컴퓨터(게임)"), 1}, {tr("사람(게임)"), 2},
        {tr("구조 대상"), 3}, {tr("컴퓨터"), 5}, {tr("열림"), 6},
        {tr("중립"), 7}, {tr("닫힘"), 8},
    };

    std::vector<QComboBox *> raceBoxes(settings.size());
    std::vector<QComboBox *> slotBoxes(settings.size());
    std::vector<QComboBox *> forceBoxes(settings.size());
    std::vector<QComboBox *> colorBoxes(settings.size());

    for (std::size_t player = 0; player < settings.size(); ++player)
    {
        const int row = static_cast<int>(player) + 1;
        grid->addWidget(new QLabel(tr("%1").arg(player + 1), &dialog), row, 0);

        auto * raceBox = new QComboBox(&dialog);
        for (const auto & [name, value] : races)
            raceBox->addItem(name, value);
        raceBox->setCurrentIndex(
            static_cast<int>(std::distance(races.begin(),
                std::find_if(races.begin(), races.end(),
                    [&](const auto & e) { return e.second == settings[player].race; }))) %
            static_cast<int>(races.size()));
        grid->addWidget(raceBox, row, 1);
        raceBoxes[player] = raceBox;

        auto * slotBox = new QComboBox(&dialog);
        for (const auto & [name, value] : slotChoices)
            slotBox->addItem(name, value);
        const auto slotIt = std::find_if(slotChoices.begin(), slotChoices.end(),
            [&](const auto & e) { return e.second == settings[player].slotType; });
        if (slotIt != slotChoices.end())
            slotBox->setCurrentIndex(static_cast<int>(std::distance(slotChoices.begin(), slotIt)));
        grid->addWidget(slotBox, row, 2);
        slotBoxes[player] = slotBox;

        auto * forceBox = new QComboBox(&dialog);
        for (int force = 0; force < 4; ++force)
            forceBox->addItem(tr("세력 %1").arg(force + 1), force);
        forceBox->setCurrentIndex(std::min<int>(settings[player].force, 3));
        // 9~12번은 세력에 속하지 않는다(중립·구조물 자리).
        forceBox->setEnabled(player < 8);
        grid->addWidget(forceBox, row, 3);
        forceBoxes[player] = forceBox;

        // 색 — 목록에 실제 색을 칠해 둔다. 9번부터는 색 구역이 없다.
        auto * colorBox = new QComboBox(&dialog);
        const auto tilesetId = document().info().tilesetId;
        for (const auto & entry : splash::io::playerColors())
        {
            // 얼음·사막 지형은 묻히는 색을 초록으로 바꿔 그린다. 고른 색과
            // 화면에 보이는 색이 다르면 그 자리에서 알려 준다.
            const auto shown = splash::io::tilesetPlayerColor(tilesetId, entry.value);
            const auto & real = shown == entry.value
                ? entry : splash::io::playerColors()[shown];

            QPixmap swatch(14, 14);
            swatch.fill(QColor(real.red, real.green, real.blue));

            const QString label = shown == entry.value
                ? QString::fromStdString(entry.name)
                : tr("%1 (이 지형에서는 %2)")
                      .arg(QString::fromStdString(entry.name),
                           QString::fromStdString(real.name));

            colorBox->addItem(QIcon(swatch), label, entry.value);
        }
        const int colorIndex = colorBox->findData(settings[player].color);
        colorBox->setCurrentIndex(colorIndex >= 0 ? colorIndex : 0);
        colorBox->setEnabled(player < 8);
        grid->addWidget(colorBox, row, 4);
        colorBoxes[player] = colorBox;
    }

    // 세력 — 이름과 함께 동맹·공유 시야 같은 규칙을 정한다.
    const auto forceSettings = document().forceSettings();

    auto * forceGroup = new QGroupBox(tr("세력"), &dialog);
    auto * forceGrid = new QGridLayout(forceGroup);
    forceGrid->addWidget(new QLabel(tr("이름"), forceGroup), 0, 1);
    forceGrid->addWidget(new QLabel(tr("시작 위치 섞기"), forceGroup), 0, 2);
    forceGrid->addWidget(new QLabel(tr("무작위 동맹"), forceGroup), 0, 3);
    forceGrid->addWidget(new QLabel(tr("동맹 승리"), forceGroup), 0, 4);
    forceGrid->addWidget(new QLabel(tr("시야 공유"), forceGroup), 0, 5);

    std::vector<QLineEdit *> forceEdits(4);
    std::vector<std::array<QCheckBox *, 4>> forceFlags(4);

    for (int force = 0; force < 4; ++force)
    {
        const int row = force + 1;
        const auto index = static_cast<std::size_t>(force);

        forceGrid->addWidget(new QLabel(tr("세력 %1").arg(force + 1), forceGroup), row, 0);

        auto * edit = new QLineEdit(
            force < static_cast<int>(forces.size())
                ? QString::fromStdString(forces[index]) : QString(),
            forceGroup);
        forceGrid->addWidget(edit, row, 1);
        forceEdits[index] = edit;

        const bool known = index < forceSettings.size();
        const auto setting = known ? forceSettings[index] : splash::io::ForceSetting{};

        const bool values[4] {
            setting.randomizeStartLocation, setting.randomAllies,
            setting.alliedVictory, setting.sharedVision
        };

        for (int flag = 0; flag < 4; ++flag)
        {
            auto * box = new QCheckBox(forceGroup);
            box->setChecked(values[flag]);
            forceGrid->addWidget(box, row, 2 + flag, Qt::AlignCenter);
            forceFlags[index][static_cast<std::size_t>(flag)] = box;
        }
    }

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addLayout(grid);
    layout->addWidget(forceGroup);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    bool changed = false;
    for (std::size_t player = 0; player < settings.size(); ++player)
    {
        splash::io::PlayerSetting next;
        next.race = static_cast<std::uint8_t>(raceBoxes[player]->currentData().toInt());
        next.slotType = static_cast<std::uint8_t>(slotBoxes[player]->currentData().toInt());
        next.force = static_cast<std::uint8_t>(forceBoxes[player]->currentData().toInt());

        // 색 말고 다른 값은 그대로 이어 간다 (리마스터 색 설정 등).
        next.color = static_cast<std::uint8_t>(colorBoxes[player]->currentData().toInt());
        next.remasteredColors = settings[player].remasteredColors;
        next.colorSetting = settings[player].colorSetting;
        next.customRed = settings[player].customRed;
        next.customGreen = settings[player].customGreen;
        next.customBlue = settings[player].customBlue;

        if (next.race != settings[player].race ||
            next.slotType != settings[player].slotType ||
            (player < 8 && next.force != settings[player].force) ||
            (player < 8 && next.color != settings[player].color))
        {
            changed |= document().setPlayerSetting(player, next);
        }
    }

    for (int force = 0; force < 4; ++force)
    {
        const auto index = static_cast<std::size_t>(force);

        const std::string name = forceEdits[index]->text().toStdString();
        const std::string before = force < static_cast<int>(forces.size())
            ? forces[index] : std::string();
        if (name != before)
            changed |= document().setForceName(index, name);

        splash::io::ForceSetting setting;
        setting.name = name;
        setting.randomizeStartLocation = forceFlags[index][0]->isChecked();
        setting.randomAllies = forceFlags[index][1]->isChecked();
        setting.alliedVictory = forceFlags[index][2]->isChecked();
        setting.sharedVision = forceFlags[index][3]->isChecked();

        const bool known = index < forceSettings.size();
        if (!known ||
            setting.randomizeStartLocation != forceSettings[index].randomizeStartLocation ||
            setting.randomAllies != forceSettings[index].randomAllies ||
            setting.alliedVictory != forceSettings[index].alliedVictory ||
            setting.sharedVision != forceSettings[index].sharedVision)
        {
            changed |= document().setForceFlags(index, setting);
        }
    }

    if (changed)
    {
        refreshFromDocument();
        statusBar()->showMessage(tr("플레이어 설정을 바꿨습니다"), 3000);
    }
}

void MainWindow::onSpriteProperties()
{
    if (!document().isOpen() || mapView_ == nullptr)
        return;

    const int index = mapView_->selectedSprite();
    if (index < 0)
    {
        statusBar()->showMessage(tr("스프라이트를 먼저 고르세요."), 2000);
        return;
    }

    const auto current = document().spriteProperties(static_cast<std::size_t>(index));
    if (!current)
        return;

    const auto & sprites = document().sprites();
    if (index >= static_cast<int>(sprites.size()))
        return;

    QDialog dialog(this);
    dialog.setWindowTitle(tr("스프라이트 속성 — %1")
                              .arg(sprites[static_cast<std::size_t>(index)].type));

    auto * form = new QFormLayout();

    auto * ownerBox = new QComboBox(&dialog);
    for (int player = 1; player <= 12; ++player)
        ownerBox->addItem(tr("플레이어 %1").arg(player), player - 1);
    const int ownerIndex = ownerBox->findData(current->owner);
    ownerBox->setCurrentIndex(ownerIndex >= 0 ? ownerIndex : 0);
    form->addRow(tr("소유자"), ownerBox);

    auto * pureBox = new QCheckBox(tr("순수 스프라이트로 그리기"), &dialog);
    pureBox->setChecked(current->drawnAsSprite);
    pureBox->setToolTip(
        tr("끄면 유닛 그래픽으로 그립니다. 둘은 게임에서 다루는 방식이 다릅니다."));

    auto * disabledBox = new QCheckBox(tr("꺼 둠 (유닛 스프라이트만)"), &dialog);
    disabledBox->setChecked(current->disabled);
    disabledBox->setEnabled(!current->drawnAsSprite);

    connect(pureBox, &QCheckBox::toggled, disabledBox, [disabledBox](bool pure) {
        disabledBox->setEnabled(!pure);
    });

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addLayout(form);
    layout->addWidget(pureBox);
    layout->addWidget(disabledBox);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    splash::io::MapArchive::SpriteProperties next;
    next.owner = static_cast<std::uint8_t>(ownerBox->currentData().toInt());
    next.drawnAsSprite = pureBox->isChecked();
    next.disabled = disabledBox->isChecked();

    if (!document().setSpriteProperties(static_cast<std::size_t>(index), next))
    {
        QMessageBox::warning(this, tr("스프라이트 속성 실패"),
                             QString::fromStdString(document().lastError()));
        return;
    }

    mapView_->refreshUnits();
    onDocumentEdited();
    statusBar()->showMessage(tr("스프라이트 속성을 바꿨습니다"), 3000);
}

void MainWindow::onUnitProperties()
{
    if (!document().isOpen() || mapView_ == nullptr)
        return;

    const int index = mapView_->selectedUnit();
    if (index < 0)
    {
        statusBar()->showMessage(tr("유닛을 먼저 고르세요."), 2000);
        return;
    }

    const auto current = document().unitProperties(static_cast<std::size_t>(index));
    if (!current)
        return;

    const auto & units = document().units();
    const auto & unit = units[static_cast<std::size_t>(index)];

    // 여럿을 골랐으면 모두에 같은 값을 적용한다.
    std::vector<int> targets = mapView_->selectedUnits();
    if (targets.empty())
        targets.push_back(index);

    QDialog dialog(this);
    dialog.setWindowTitle(targets.size() > 1
        ? tr("유닛 속성 — %1개").arg(targets.size())
        : tr("유닛 속성 — %1").arg(QString::fromStdString(unit.typeName)));

    auto * form = new QFormLayout();

    auto * ownerBox = new QComboBox(&dialog);
    for (int player = 1; player <= 12; ++player)
        ownerBox->addItem(tr("플레이어 %1").arg(player), player - 1);
    ownerBox->setCurrentIndex(std::min<int>(current->owner, 11));

    const auto makePercent = [&dialog](int value) {
        auto * box = new QSpinBox(&dialog);
        box->setRange(0, 100);
        box->setSuffix(QStringLiteral(" %"));
        box->setValue(value);
        return box;
    };

    auto * hpBox = makePercent(current->hitpointPercent);
    auto * shieldBox = makePercent(current->shieldPercent);
    auto * energyBox = makePercent(current->energyPercent);

    auto * resourceBox = new QSpinBox(&dialog);
    resourceBox->setRange(0, 999999);
    resourceBox->setValue(static_cast<int>(current->resourceAmount));

    auto * hangarBox = new QSpinBox(&dialog);
    hangarBox->setRange(0, 255);
    hangarBox->setValue(current->hangarAmount);

    // 상태 비트는 Chk::Unit::State 의 값들이다.
    auto * cloakBox = new QCheckBox(tr("클로킹"), &dialog);
    cloakBox->setChecked(current->stateFlags & 0x01);
    auto * burrowBox = new QCheckBox(tr("버로우"), &dialog);
    burrowBox->setChecked(current->stateFlags & 0x02);
    auto * liftedBox = new QCheckBox(tr("떠 있음"), &dialog);
    liftedBox->setChecked(current->stateFlags & 0x04);
    auto * hallucinatedBox = new QCheckBox(tr("환영"), &dialog);
    hallucinatedBox->setChecked(current->stateFlags & 0x08);
    auto * invincibleBox = new QCheckBox(tr("무적"), &dialog);
    invincibleBox->setChecked(current->stateFlags & 0x10);

    form->addRow(tr("소유자"), ownerBox);
    form->addRow(tr("체력"), hpBox);
    form->addRow(tr("방어막"), shieldBox);
    form->addRow(tr("에너지"), energyBox);
    form->addRow(tr("자원"), resourceBox);
    form->addRow(tr("격납고"), hangarBox);
    form->addRow(tr("상태"), cloakBox);
    form->addRow(QString(), burrowBox);
    form->addRow(QString(), liftedBox);
    form->addRow(QString(), hallucinatedBox);
    form->addRow(QString(), invincibleBox);

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);

    auto * layout = new QVBoxLayout(&dialog);
    layout->addLayout(form);
    layout->addWidget(buttons);

    if (dialog.exec() != QDialog::Accepted)
        return;

    splash::io::UnitProperties next;
    next.owner = static_cast<std::uint8_t>(ownerBox->currentData().toInt());
    next.hitpointPercent = static_cast<std::uint8_t>(hpBox->value());
    next.shieldPercent = static_cast<std::uint8_t>(shieldBox->value());
    next.energyPercent = static_cast<std::uint8_t>(energyBox->value());
    next.resourceAmount = static_cast<std::uint32_t>(resourceBox->value());
    next.hangarAmount = static_cast<std::uint16_t>(hangarBox->value());
    next.stateFlags = static_cast<std::uint16_t>(
        (cloakBox->isChecked() ? 0x01 : 0) |
        (burrowBox->isChecked() ? 0x02 : 0) |
        (liftedBox->isChecked() ? 0x04 : 0) |
        (hallucinatedBox->isChecked() ? 0x08 : 0) |
        (invincibleBox->isChecked() ? 0x10 : 0));

    int changed = 0;
    for (int target : targets)
    {
        if (target < 0 || target >= static_cast<int>(document().units().size()))
            continue;

        if (document().setUnitProperties(static_cast<std::size_t>(target), next))
            ++changed;
    }

    if (changed == 0)
    {
        QMessageBox::warning(this, tr("유닛 속성 실패"),
                             QString::fromStdString(document().lastError()));
        return;
    }

    mapView_->refresh();
    refreshFromDocument();
    statusBar()->showMessage(tr("유닛 속성을 바꿨습니다 — %1개").arg(changed), 3000);
}

void MainWindow::onShowEudUsages()
{
    if (!document().isOpen())
    {
        statusBar()->showMessage(tr("먼저 맵을 여세요"), 3000);
        return;
    }

    QApplication::setOverrideCursor(Qt::WaitCursor);
    const auto usages = document().eudUsages();
    QApplication::restoreOverrideCursor();

    auto * dialog = new QDialog(this);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle(tr("이 맵의 EUD — %1군데").arg(usages.size()));
    dialog->resize(920, 560);

    auto * layout = new QVBoxLayout(dialog);

    auto * table = new QTreeWidget(dialog);
    table->setColumnCount(6);
    table->setHeaderLabels({tr("트리거"), tr("자리"), tr("주소"), tr("EPD"),
                            tr("리마스터"), tr("내용")});
    table->setRootIsDecorated(false);
    table->setAlternatingRowColors(true);
    layout->addWidget(table, 1);

    std::size_t unsupported = 0;
    std::size_t readOnly = 0;
    std::size_t misaligned = 0;

    for (const auto & usage : usages)
    {
        auto * item = new QTreeWidgetItem(table);
        item->setText(0, QString::number(usage.triggerIndex));
        item->setText(1, usage.isCondition ? tr("조건 %1").arg(usage.slot)
                                           : tr("동작 %1").arg(usage.slot));
        item->setText(2, QStringLiteral("0x%1")
                             .arg(usage.address, 8, 16, QLatin1Char('0')).toUpper()
                             .replace(QStringLiteral("0X"), QStringLiteral("0x")));
        item->setText(3, QString::number(io::eud::signedEpdFor(usage.address)));
        item->setText(5, QString::fromStdString(usage.text));

        // 묶음 플레이어를 쓰면 주소가 하나로 정해지지 않아 표와 견줄 수 없다.
        if (usage.playerDependent)
        {
            item->setText(4, tr("플레이어마다 다름"));
            item->setToolTip(2, tr("플레이어 1 이 실행할 때의 주소입니다"));
            continue;
        }

        if (!io::eud::isAligned(usage.address))
        {
            ++misaligned;
            item->setText(4, tr("경계 어긋남"));
            item->setForeground(4, QBrush(QColor(0xC0, 0x39, 0x2B)));
            continue;
        }

        const auto * entry = io::eud::offsetAt(usage.address);
        if (entry == nullptr)
        {
            item->setText(4, tr("모름"));
            continue;
        }

        item->setText(4, QString::fromStdString(io::eud::scrSupportName(entry->scr)));
        item->setToolTip(5, QString::fromStdString(entry->name));

        if (entry->scr == io::eud::ScrSupport::Unsupported)
        {
            ++unsupported;
            item->setForeground(4, QBrush(QColor(0xC0, 0x39, 0x2B)));
        }
        else if (!usage.isCondition && entry->scr == io::eud::ScrSupport::ReadOnly)
        {
            // 읽기만 되는 자리에 쓰는 맵은 리마스터에서 아예 열리지 않는다.
            ++readOnly;
            item->setForeground(4, QBrush(QColor(0xB7, 0x79, 0x1F)));
        }
    }

    for (int column = 0; column < 5; ++column)
        table->resizeColumnToContents(column);

    auto * note = new QLabel(dialog);
    note->setWordWrap(true);
    if (usages.empty())
    {
        note->setText(tr("이 맵은 EUD 를 쓰지 않습니다."));
    }
    else
    {
        note->setText(tr("리마스터에서 안 되는 자리 %1, 쓰기가 막힌 자리 %2, "
                         "네 바이트 경계가 아닌 자리 %3.\n"
                         "이름을 더 많이 가려내려면 EUD 주소 계산기에서 오프셋 표를 "
                         "불러오세요.")
                          .arg(unsupported).arg(readOnly).arg(misaligned));
    }
    layout->addWidget(note);

    auto * buttons = new QDialogButtonBox(QDialogButtonBox::Close, dialog);
    connect(buttons, &QDialogButtonBox::rejected, dialog, &QDialog::reject);
    layout->addWidget(buttons);

    dialog->show();
}

void MainWindow::onShowTriggers()
{
    if (!document().isOpen())
        return;

    if (!tileset_.hasUnitGraphics())
    {
        QMessageBox::information(this, tr("트리거"),
            tr("트리거를 글로 옮기려면 StarCraft 설치 폴더가 필요합니다.\n"
               "유닛과 업그레이드 이름표가 게임 데이터에 들어 있기 때문입니다.\n\n"
               "파일 › StarCraft 설치 폴더 지정…"));
        return;
    }

    QApplication::setOverrideCursor(Qt::WaitCursor);
    const auto text = document().triggerText(tileset_);
    QApplication::restoreOverrideCursor();

    if (!text)
    {
        QMessageBox::warning(this, tr("트리거"), tr("트리거를 글로 옮기지 못했습니다."));
        return;
    }

    auto * dialog = new QDialog(this);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle(tr("트리거 텍스트 — %1개").arg(document().info().triggerCount));
    dialog->resize(1000, 720);

    auto * layout = new QVBoxLayout(dialog);
    auto * editor = new CodeEditorPane(dialog);
    editor->setVocabulary(document().triggerVocabulary(tileset_));
    editor->setText(QString::fromStdString(*text));

    auto * buttons = new QDialogButtonBox(
        QDialogButtonBox::Apply | QDialogButtonBox::Close, dialog);

    // 텍스트 트리거를 파일로 주고받는다 — 다른 에디터와 나눠 쓰거나
    // 따로 손보기 위해서다.
    auto * importButton = buttons->addButton(tr("파일에서 열기…"),
                                             QDialogButtonBox::ActionRole);
    connect(importButton, &QPushButton::clicked, this, [this, editor, dialog] {
        const QString path = QFileDialog::getOpenFileName(
            dialog, tr("트리거 텍스트 열기"), QString(),
            tr("텍스트 (*.txt);;모든 파일 (*)"));
        if (path.isEmpty())
            return;

        QFile file(path);
        if (!file.open(QIODevice::ReadOnly))
        {
            QMessageBox::warning(dialog, tr("열기 실패"), tr("파일을 읽지 못했습니다."));
            return;
        }

        editor->setText(QString::fromUtf8(file.readAll()));
        statusBar()->showMessage(tr("트리거 텍스트를 읽었습니다: %1").arg(path), 4000);
    });

    auto * exportButton = buttons->addButton(tr("파일로 저장…"),
                                             QDialogButtonBox::ActionRole);
    connect(exportButton, &QPushButton::clicked, this, [this, editor, dialog] {
        const QString path = QFileDialog::getSaveFileName(
            dialog, tr("트리거 텍스트 저장"), QStringLiteral("triggers.txt"),
            tr("텍스트 (*.txt)"));
        if (path.isEmpty())
            return;

        QFile file(path);
        if (!file.open(QIODevice::WriteOnly | QIODevice::Truncate))
        {
            QMessageBox::warning(dialog, tr("저장 실패"), tr("파일을 쓰지 못했습니다."));
            return;
        }

        file.write(editor->text().toUtf8());
        statusBar()->showMessage(tr("트리거 텍스트를 썼습니다: %1").arg(path), 4000);
    });

    auto * hint = new QLabel(
        tr("고친 뒤 적용하면 트리거 전체가 새 내용으로 바뀝니다. "
           "적용 후에는 실행 취소 이력이 지워집니다."), dialog);
    hint->setWordWrap(true);

    layout->addWidget(editor, 1);
    layout->addWidget(hint);
    layout->addWidget(buttons);

    connect(buttons, &QDialogButtonBox::rejected, dialog, &QDialog::close);
    connect(buttons->button(QDialogButtonBox::Apply), &QPushButton::clicked, this,
            [this, editor, dialog] {
        // 문법 검사가 잡은 오류가 있으면 먼저 알린다 — 컴파일러는 실패
        // 이유를 돌려주지 않아, 그냥 넘기면 무엇이 잘못됐는지 알 수 없다.
        if (editor->hasErrors())
        {
            const auto answer = QMessageBox::question(dialog, tr("트리거 적용"),
                tr("편집기가 문법 오류를 찾았습니다. 그래도 적용할까요?"),
                QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
            if (answer != QMessageBox::Yes)
                return;
        }

        const QString edited = editor->text();

        QApplication::setOverrideCursor(Qt::WaitCursor);
        const bool ok = document().applyTriggerText(edited.toStdString(), tileset_);
        QApplication::restoreOverrideCursor();

        if (!ok)
        {
            QMessageBox::warning(dialog, tr("트리거 적용 실패"),
                                 QString::fromStdString(document().lastError()));
            return;
        }

        mapView_->refresh();
        refreshFromDocument();
        statusBar()->showMessage(
            tr("트리거를 적용했습니다 — %1개").arg(document().info().triggerCount), 4000);
        dialog->close();
    });

    dialog->show();
}

void MainWindow::onChooseInstallPath()
{
    const QString path = QFileDialog::getExistingDirectory(
        this, tr("StarCraft 설치 폴더 선택"),
        QSettings().value(kInstallPathKey).toString());

    if (path.isEmpty())
        return;

    loadTilesetFrom(path, /*announce*/ true);
}

void MainWindow::useInstallPath(const QString & installPath)
{
    loadTilesetFrom(installPath, /*announce*/ true);
}

void MainWindow::loadTilesetFrom(const QString & installPath, bool announce)
{
    if (installPath.isEmpty())
        return;

    // CASC 인덱스를 읽느라 몇 초가 걸릴 수 있다.
    QApplication::setOverrideCursor(Qt::WaitCursor);
    // 모드 자료가 있으면 설치본보다 먼저 뒤진다.
    std::vector<std::string> mods;
    for (const QString & path :
         QSettings().value(QStringLiteral("modArchives")).toStringList())
    {
        mods.push_back(path.toStdString());
    }

    std::string error;
    const bool ok = tileset_.load(installPath.toStdString(), &error, mods);
    QApplication::restoreOverrideCursor();

    if (!ok)
    {
        if (announce)
        {
            recordError(tr("타일셋을 읽지 못했습니다: %1")
                            .arg(QString::fromStdString(error)),
                        /*alsoStatus*/ false);
            QMessageBox::warning(this, tr("타일셋 로드 실패"),
                                 QString::fromStdString(error));
        }
        return;
    }

    QSettings().setValue(kInstallPathKey, installPath);
    mapView_->refresh();
    // 게임 데이터가 이제 막 로드됐다. 팔레트는 그것 없이는 비어 있었으므로
    // 타일셋을 다시 알려 목록을 채우게 한다.
    if (tilePalette_ != nullptr)
    {
        tilePalette_->setTileset(&tileset_);
        if (document().isOpen())
            tilePalette_->setTilesetId(document().info().tilesetId);
    }
    if (unitPalette_ != nullptr)
    {
        unitPalette_->setTileset(&tileset_);
        if (document().isOpen())
            unitPalette_->setTilesetId(document().info().tilesetId);
    }

    refreshProblemList();

    if (announce)
        recordInfo(tr("타일셋을 읽었습니다: %1").arg(installPath));
}

void MainWindow::applyOnLoadFixes()
{
    if (!document().isOpen())
        return;

    QSettings settings;
    QStringList done;

    if (settings.value(QStringLiteral("onLoadRemoveOutOfBounds"), false).toBool())
    {
        std::size_t removed = 0;
        document().removeOutOfBounds(&removed);
        if (removed > 0)
            done << tr("맵 밖으로 나간 것 %1개").arg(removed);
    }

    if (settings.value(QStringLiteral("onLoadRepairDoodads"), false).toBool() &&
        tileset_.isLoaded())
    {
        std::size_t repaired = 0;
        document().repairDoodads(tileset_, &repaired);
        if (repaired > 0)
            done << tr("어긋난 두대드 %1개").arg(repaired);
    }

    if (done.isEmpty())
        return;

    // 맵을 바꿨으면 반드시 알린다 — 연 것만으로 달라졌다는 것을 모르면
    // 안 된다.
    recordWarning(tr("열면서 손봤습니다: %1").arg(done.join(tr(", "))));
}

void MainWindow::openPath(const QString & path)
{
    if (path.isEmpty())
        return;

    // 지금 탭에 이미 맵이 있으면 새 탭에 연다 — 열어 둔 맵을 밀어내지 않는다.
    if (document().isOpen())
    {
        const int index = addDocumentTab();
        switchToDocument(index);
    }

    if (!document().open(path.toStdString()))
    {
        recordError(tr("열지 못했습니다: %1")
                        .arg(QString::fromStdString(document().lastError())),
                    /*alsoStatus*/ false);
        QMessageBox::warning(this, tr("열기 실패"),
                             QString::fromStdString(document().lastError()));
        refreshFromDocument();
        return;
    }

    applyOnLoadFixes();

    if (tilePalette_ != nullptr)
        tilePalette_->setTilesetId(document().info().tilesetId);
    if (unitPalette_ != nullptr)
        unitPalette_->setTilesetId(document().info().tilesetId);

    rememberRecentFile(path);
    // 따로 연 보기 창도 같은 맵을 보게 한다.
    forEachView([this](MapView * view) { view->setDocument(&document()); });
    mapView_->refresh();
    miniMap_->setDocument(&document());
    refreshFromDocument();
    refreshProblemList();
    recordInfo(tr("열었습니다: %1").arg(path));
    if (logPanel_ != nullptr && logPanel_->problemCount() > 0)
    {
        recordWarning(tr("어긋난 두대드 %1개").arg(logPanel_->problemCount()));
        logPanel_->focusProblems();
    }
}

void MainWindow::onOpen()
{
    const QString path = QFileDialog::getOpenFileName(
        this, tr("맵 열기"), QString(), mapFilter());
    openPath(path);
}

void MainWindow::announceSaveWarning()
{
    const QString warning = QString::fromStdString(document().lastSaveWarning());
    if (warning.isEmpty())
        return;

    recordWarning(warning, /*alsoStatus*/ false);
    QMessageBox::information(this, tr("저장했습니다"), warning);
}

void MainWindow::onSave()
{
    if (!document().isOpen())
        return;

    // 새로 만든 맵은 저장된 적이 없다 — 어디에 쓸지 물어야 한다.
    if (document().filePath().empty())
    {
        onSaveAs();
        return;
    }

    if (!document().save())
    {
        recordError(tr("저장하지 못했습니다: %1")
                        .arg(QString::fromStdString(document().lastError())),
                    /*alsoStatus*/ false);
        QMessageBox::warning(this, tr("저장 실패"),
                             QString::fromStdString(document().lastError()));
        return;
    }

    refreshFromDocument();
    announceSaveWarning();
    recordInfo(tr("저장했습니다: %1").arg(QString::fromStdString(document().filePath())));
}

void MainWindow::onSaveAs()
{
    if (!document().isOpen())
        return;

    const QString path = QFileDialog::getSaveFileName(
        this, tr("다른 이름으로 저장"),
        QString::fromStdString(document().filePath()), mapFilter());
    if (path.isEmpty())
        return;

    if (!document().saveAs(path.toStdString()))
    {
        recordError(tr("저장하지 못했습니다: %1")
                        .arg(QString::fromStdString(document().lastError())),
                    /*alsoStatus*/ false);
        QMessageBox::warning(this, tr("저장 실패"),
                             QString::fromStdString(document().lastError()));
        return;
    }

    refreshFromDocument();
    announceSaveWarning();
    recordInfo(tr("저장했습니다: %1").arg(path));
}

void MainWindow::onClose()
{
    if (!confirmDiscardChanges())
        return;

    // 탭을 닫는다. 마지막 하나면 비운 채로 남는다.
    closeDocumentTab(currentDocument_);
}

bool MainWindow::confirmDiscardChanges()
{
    if (!document().isOpen() || !document().isModified())
        return true;

    const auto choice = QMessageBox::question(
        this, tr("저장하지 않은 변경"),
        tr("저장하지 않은 변경이 있습니다. 저장할까요?"),
        QMessageBox::Save | QMessageBox::Discard | QMessageBox::Cancel,
        QMessageBox::Save);

    if (choice == QMessageBox::Cancel)
        return false;
    if (choice == QMessageBox::Discard)
        return true;

    onSave();
    return !document().isModified();
}

void MainWindow::closeEvent(QCloseEvent * event)
{
    // 탭마다 저장하지 않은 것이 있는지 묻는다.
    const int wasOn = currentDocument_;
    for (int i = 0; i < static_cast<int>(documents_.size()); ++i)
    {
        switchToDocument(i);
        if (!confirmDiscardChanges())
        {
            switchToDocument(wasOn);
            event->ignore();
            return;
        }
    }

    event->accept();
}

QString MainWindow::backupFolder()
{
    return QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) +
           QStringLiteral("/backups");
}

void MainWindow::applyAutosaveInterval(int minutes)
{
    if (autosaveTimer_ == nullptr)
    {
        autosaveTimer_ = new QTimer(this);
        connect(autosaveTimer_, &QTimer::timeout, this, &MainWindow::onAutosave);
    }

    if (minutes <= 0)
    {
        autosaveTimer_->stop();
        return;
    }

    autosaveTimer_->start(minutes * 60 * 1000);
}

void MainWindow::onAutosave()
{
    const QString folder = backupFolder();
    if (!QDir().mkpath(folder))
        return;

    const QString stamp = QDateTime::currentDateTime().toString(
        QStringLiteral("yyyyMMdd-HHmmss"));

    int saved = 0;
    for (const auto & document : documents_)
    {
        if (document == nullptr || !document->isOpen() || !document->isModified())
            continue;

        // 원래 이름을 살려 두면 어느 맵의 사본인지 바로 안다. 이름이 없는
        // 새 맵은 "제목 없음"으로 쌓는다.
        const QFileInfo source(QString::fromStdString(document->filePath()));
        const QString base = source.completeBaseName().isEmpty()
            ? tr("제목 없음") : source.completeBaseName();
        const QString suffix = source.suffix().isEmpty()
            ? QStringLiteral("scx") : source.suffix();

        const QString target =
            QStringLiteral("%1/%2-%3.%4").arg(folder, base, stamp, suffix);

        if (document->saveCopy(target.toStdString()))
            ++saved;
    }

    if (saved == 0)
        return;

    pruneBackups();
    statusBar()->showMessage(tr("사본 %1개를 쌓았습니다").arg(saved), 2500);
}

void MainWindow::pruneBackups()
{
    // 무한정 쌓이면 디스크를 먹는다. 최근 것만 남긴다.
    constexpr int kKeep = 40;

    QDir folder(backupFolder());
    const auto entries = folder.entryInfoList(
        {QStringLiteral("*.scm"), QStringLiteral("*.scx"), QStringLiteral("*.chk")},
        QDir::Files, QDir::Time);

    for (int i = kKeep; i < entries.size(); ++i)
        QFile::remove(entries[i].absoluteFilePath());
}

void MainWindow::refreshPaletteColor()
{
    if (unitPalette_ == nullptr)
        return;

    // 팔레트에 보이는 색도 맵이 정한 색이어야 한다. 맵이 닫혀 있으면
    // 플레이어 번호를 그대로 쓴다.
    if (!document().isOpen())
    {
        unitPalette_->setPlayerColor(0xFF);
        return;
    }

    const auto owner = unitPalette_->owner();
    const auto settings = document().playerSettings();
    const std::uint8_t color = owner < settings.size() ? settings[owner].color : owner;
    unitPalette_->setPlayerColor(color);
}

void MainWindow::recordInfo(const QString & text, bool alsoStatus)
{
    if (logPanel_ != nullptr)
        logPanel_->append(LogPanel::Level::Info, text);
    if (alsoStatus)
        statusBar()->showMessage(text, 4000);
}

void MainWindow::recordWarning(const QString & text, bool alsoStatus)
{
    if (logPanel_ != nullptr)
    {
        logPanel_->show();
        logPanel_->append(LogPanel::Level::Warning, text);
        logPanel_->focusLog();
    }
    if (alsoStatus)
        statusBar()->showMessage(text, 5000);
}

void MainWindow::recordError(const QString & text, bool alsoStatus)
{
    if (logPanel_ != nullptr)
    {
        logPanel_->show();
        logPanel_->append(LogPanel::Level::Error, text);
        logPanel_->focusLog();
    }
    if (alsoStatus)
        statusBar()->showMessage(text, 6000);
}

void MainWindow::refreshProblemList()
{
    if (logPanel_ == nullptr)
        return;

    if (!document().isOpen() || !tileset_.isLoaded())
    {
        logPanel_->setProblems({}, {});
        return;
    }

    const auto broken = document().findBrokenDoodads(tileset_);
    const auto & doodads = document().doodads();
    const auto known = tileset_.doodads(document().info().tilesetId);

    QStringList lines;
    QList<int> indices;
    lines.reserve(static_cast<int>(broken.size()));
    indices.reserve(static_cast<int>(broken.size()));

    for (const std::size_t index : broken)
    {
        QString name = tr("두대드");
        int tileX = -1;
        int tileY = -1;
        if (index < doodads.size())
        {
            const auto & doodad = doodads[index];
            tileX = doodad.x / 32;
            tileY = doodad.y / 32;
            const auto info = std::find_if(known.begin(), known.end(),
                [&doodad](const auto & entry) { return entry.id == doodad.type; });
            if (info != known.end())
                name = QString::fromStdString(info->name);
            else
                name = tr("두대드 %1").arg(doodad.type);
        }

        if (tileX >= 0)
        {
            lines << tr("%1 — 자리와 맞지 않음 (%2, %3)")
                         .arg(name)
                         .arg(tileX)
                         .arg(tileY);
        }
        else
        {
            lines << tr("%1 — 자리와 맞지 않음").arg(name);
        }
        indices << static_cast<int>(index);
    }

    logPanel_->setProblems(lines, indices);
}

void MainWindow::refreshFromDocument()
{
    refreshTabText(currentDocument_);
    refreshPaletteColor();

    if (objectTree_ != nullptr)
    {
        objectTree_->setDocument(document().isOpen() ? &document() : nullptr);
    }

    const bool open = document().isOpen();

    if (mapView_ != nullptr)
        mapView_->refresh();
    if (miniMap_ != nullptr)
    {
        miniMap_->refresh();
        miniMap_->setViewportRect(mapView_->visibleMapRect());
    }

    saveAction_->setEnabled(open);
    saveAsAction_->setEnabled(open);
    closeAction_->setEnabled(open);

    if (undoAction_ != nullptr)
        undoAction_->setEnabled(open && document().canUndo());
    if (redoAction_ != nullptr)
        redoAction_->setEnabled(open && document().canRedo());
    if (deleteAction_ != nullptr)
        deleteAction_->setEnabled(open && mapView_ != nullptr && mapView_->selectedUnit() >= 0);

    if (!open)
    {
        for (QLabel * label : {nameValue_, sizeValue_, tilesetValue_,
                               versionValue_, countsValue_, pathValue_})
        {
            label->setText(QStringLiteral("—"));
        }
        updateWindowTitle();
        return;
    }

    const auto & info = document().info();

    nameValue_->setText(orDash(info.name));
    sizeValue_->setText(tr("%1 × %2 타일").arg(info.width).arg(info.height));
    tilesetValue_->setText(QStringLiteral("%1 (%2)")
        .arg(QString::fromStdString(info.tilesetName))
        .arg(info.tilesetId));
    versionValue_->setText(QStringLiteral("%1 (%2)")
        .arg(QString::fromStdString(info.versionName))
        .arg(info.versionId));
    countsValue_->setText(tr("유닛 %1 · 로케이션 %2 · 트리거 %3 · 문자열 %4")
        .arg(info.unitCount)
        .arg(info.locationCount)
        .arg(info.triggerCount)
        .arg(info.stringCount));
    pathValue_->setText(orDash(document().filePath()));

    updateWindowTitle();
}

void MainWindow::updateWindowTitle()
{
    if (!document().isOpen())
    {
        setWindowTitle(QString::fromLatin1(kAppName));
        setWindowModified(false);
        return;
    }

    const QString fileName = QString::fromStdString(document().fileName());
#if defined(Q_OS_MACOS)
    // 상단바에 앱 이름이 있으므로 창 제목은 맵 이름만 둔다.
    setWindowTitle(fileName);
    setWindowModified(document().isModified());
#else
    setWindowTitle(QStringLiteral("%1%2 — %3")
        .arg(fileName)
        .arg(document().isModified() ? QStringLiteral("*") : QString())
        .arg(QString::fromLatin1(kAppName)));
#endif
}

} // namespace splash::ui
