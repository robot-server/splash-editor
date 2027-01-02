#include "ui/tile_palette.h"

#include "io/game_graphics.h"

#include <QImage>
#include <QMouseEvent>
#include <QPaintEvent>
#include <QPainter>
#include <QColor>
#include <QScrollBar>
#include <QSize>
#include <QToolTip>

#include <algorithm>

namespace splash::ui {
namespace {

/// 팔레트 칸 한 변의 화면 크기. 타일 원본(32)보다 조금 키워 고르기 쉽게 한다.
constexpr int kCell = 36;

/// 캐시 상한. 한 칸이 32x32 RGBA(4KB)이므로 2048개면 약 8MB 다.
constexpr int kMaxCached = 2048;

/// 두대드 미리보기 세로 상한. 램프처럼 큰 것도 한눈에 들어오게 줄인다.
constexpr int kDoodadPreviewMaxHeight = 128;

/// 두대드 줄에서 그림과 이름 사이 여백.
constexpr int kDoodadRowPad = 6;
constexpr int kDoodadCaption = 22;

/// 지형 종류 한 줄 높이.
constexpr int kTerrainRowHeight = 52;

/// 두대드 그림 캐시 상한. 큰 두대드 하나가 백 킬로바이트를 넘을 수 있다.
constexpr int kMaxDoodadCached = 256;

// 시스템 테마를 따르면 밝은 테마에서 배경이 하얘진다. 타일 사이 틈이
// 눈에 띄어 고르기 나쁘므로 늘 어둡게 둔다.
const QColor kBackground(38, 38, 42);

} // namespace

TilePalette::TilePalette(QWidget * parent) : QAbstractScrollArea(parent)
{
    viewport()->setAutoFillBackground(true);
    setMinimumWidth(kCell * 4 + 24);
}

TilePalette::~TilePalette() = default;

void TilePalette::setTileset(const io::GameGraphics * tileset)
{
    tileset_ = tileset;
    rebuild();
}

void TilePalette::clearCache()
{
    cache_.clear();
    doodadCache_.clear();
    viewport()->update();
}

void TilePalette::setTilesetId(std::uint16_t tilesetId)
{
    // 같은 타일셋이라도 목록이 비어 있으면 다시 만든다. 게임 데이터가 나중에
    // 로드되는 경우가 있어 한 번 비었다고 그대로 두면 영영 비어 있게 된다.
    const bool empty = listMode() ? terrainTypes_.empty() : tiles_.empty();
    if (tilesetId_ == tilesetId && !empty)
        return;
    tilesetId_ = tilesetId;
    rebuild();
}

void TilePalette::setSelectedTile(std::uint16_t tileId)
{
    if (selectedTile_ == tileId)
        return;
    selectedTile_ = tileId;
    viewport()->update();
}

void TilePalette::setDoodadMode(bool on)
{
    if (doodadMode_ == on)
        return;

    doodadMode_ = on;
    selectedTerrainRow_ = 0;
    rebuild();
    verticalScrollBar()->setValue(0);
}

void TilePalette::setTerrainTypeMode(bool on)
{
    if (terrainTypeMode_ == on)
        return;
    terrainTypeMode_ = on;
    rebuild();
    verticalScrollBar()->setValue(0);
}

void TilePalette::rebuild()
{
    cache_.clear();
    doodadCache_.clear();
    tiles_.clear();
    terrainTypes_.clear();

    if (tileset_ != nullptr && tileset_->isLoaded())
    {
        if (doodadMode_)
        {
            for (const auto & doodad : tileset_->doodads(tilesetId_))
            {
                TerrainEntry entry;
                entry.doodadId = doodad.id;
                entry.name = QString::fromStdString(doodad.name);
                entry.detail = QStringLiteral("%1 x %2").arg(doodad.tileWidth).arg(doodad.tileHeight);
                entry.previewTileId = doodad.previewTileId;
                entry.hasPreview = true;
                entry.tileWidth = doodad.tileWidth;
                entry.tileHeight = doodad.tileHeight;
                terrainTypes_.push_back(std::move(entry));
            }
        }
        else if (terrainTypeMode_)
        {
            for (const auto & type : tileset_->terrainTypes(tilesetId_))
            {
                TerrainEntry entry;
                entry.brushIndex = type.brushIndex;
                entry.name = QString::fromStdString(type.name);
                entry.previewTileId = type.previewTileId;
                entry.hasPreview = type.hasPreview;
                terrainTypes_.push_back(std::move(entry));
            }
        }
        else
        {
            tiles_ = tileset_->paletteTileIds(tilesetId_);
        }
    }

    updateScrollRange();
    viewport()->update();
}

int TilePalette::columns() const
{
    return std::max(1, viewport()->width() / kCell);
}

bool TilePalette::listMode() const
{
    return doodadMode_ || terrainTypeMode_;
}

void TilePalette::updateScrollRange()
{
    if (doodadMode_)
    {
        // 두대드는 크기가 제각각이라 줄 높이도 제각각이다.
        const int contentHeight = doodadContentHeight();
        verticalScrollBar()->setRange(0, std::max(0, contentHeight - viewport()->height()));
        verticalScrollBar()->setPageStep(viewport()->height());
        verticalScrollBar()->setSingleStep(32);
        return;
    }

    if (listMode())
    {
        // 지형 종류는 한 줄에 하나씩 이름으로 보여 준다.
        const int contentHeight = static_cast<int>(terrainTypes_.size()) * kTerrainRowHeight;
        verticalScrollBar()->setRange(0, std::max(0, contentHeight - viewport()->height()));
        verticalScrollBar()->setPageStep(viewport()->height());
        verticalScrollBar()->setSingleStep(kTerrainRowHeight);
        return;
    }

    const int cols = columns();
    const int rows = (static_cast<int>(tiles_.size()) + cols - 1) / cols;
    const int contentHeight = rows * kCell;

    verticalScrollBar()->setRange(0, std::max(0, contentHeight - viewport()->height()));
    verticalScrollBar()->setPageStep(viewport()->height());
    verticalScrollBar()->setSingleStep(kCell);
}

void TilePalette::resizeEvent(QResizeEvent * event)
{
    QAbstractScrollArea::resizeEvent(event);
    updateScrollRange();
}

const QPixmap * TilePalette::tilePixmap(std::uint16_t tileId)
{
    if (tileset_ == nullptr || !tileset_->isLoaded())
        return nullptr;

    auto found = cache_.find(tileId);
    if (found != cache_.end())
        return &found.value();

    if (cache_.size() >= kMaxCached)
        cache_.clear();

    std::vector<std::uint8_t> rgba(io::kTileRgbaBytes);
    if (!tileset_->renderTile(tilesetId_, tileId, rgba.data()))
        return nullptr;

    const QImage image(rgba.data(), io::kTilePixels, io::kTilePixels,
                       io::kTilePixels * 4, QImage::Format_RGBA8888);
    auto inserted = cache_.insert(tileId, QPixmap::fromImage(image.copy()));
    return &inserted.value();
}

const QPixmap * TilePalette::doodadPixmap(std::uint16_t doodadId)
{
    if (tileset_ == nullptr || !tileset_->isLoaded())
        return nullptr;

    auto found = doodadCache_.find(doodadId);
    if (found != doodadCache_.end())
        return found.value().isNull() ? nullptr : &found.value();

    if (doodadCache_.size() >= kMaxDoodadCached)
        doodadCache_.clear();

    const io::UnitImage image = tileset_->renderDoodad(tilesetId_, doodadId);
    QPixmap pixmap;
    if (image.width > 0 && image.height > 0 &&
        static_cast<int>(image.rgba.size()) >= image.width * image.height * 4)
    {
        const QImage qimage(image.rgba.data(), image.width, image.height,
                            image.width * 4, QImage::Format_RGBA8888);
        pixmap = QPixmap::fromImage(qimage.copy());
    }

    auto inserted = doodadCache_.insert(doodadId, pixmap);
    return inserted.value().isNull() ? nullptr : &inserted.value();
}

QSize TilePalette::doodadPreviewSize(const TerrainEntry & entry) const
{
    const int nativeW = std::max(1, entry.tileWidth) * io::kTilePixels;
    const int nativeH = std::max(1, entry.tileHeight) * io::kTilePixels;
    // 스크롤바가 생겼다가 사라지며 너비가 진동하지 않게, 위젯 전체에서
    // 스크롤바 자리를 미리 뺀다.
    const int maxW = std::max(32, width() - verticalScrollBar()->sizeHint().width() - 16);
    QSize size(nativeW, nativeH);
    if (nativeW <= maxW && nativeH <= kDoodadPreviewMaxHeight)
        return size;
    size.scale(maxW, kDoodadPreviewMaxHeight, Qt::KeepAspectRatio);
    return size;
}

int TilePalette::doodadRowHeight(const TerrainEntry & entry) const
{
    return doodadPreviewSize(entry).height() + kDoodadCaption + kDoodadRowPad * 2;
}

int TilePalette::doodadContentHeight() const
{
    int height = 0;
    for (const auto & entry : terrainTypes_)
        height += doodadRowHeight(entry);
    return height;
}

int TilePalette::doodadIndexAtY(int contentY) const
{
    if (contentY < 0)
        return -1;
    int y = 0;
    for (std::size_t i = 0; i < terrainTypes_.size(); ++i)
    {
        const int height = doodadRowHeight(terrainTypes_[i]);
        if (contentY < y + height)
            return static_cast<int>(i);
        y += height;
    }
    return -1;
}

void TilePalette::paintEvent(QPaintEvent * event)
{
    QPainter painter(viewport());
    painter.fillRect(event->rect(), kBackground);

    if (listMode())
    {
        if (terrainTypes_.empty())
        {
            painter.setPen(QColor(200, 200, 205));
            painter.drawText(viewport()->rect(), Qt::AlignCenter,
                             doodadMode_
                                 ? tr("두대드를 보려면\nStarCraft 설치 폴더가 필요합니다.")
                                 : tr("지형 종류를 보려면\nStarCraft 설치 폴더가 필요합니다."));
            return;
        }

        const int origin = verticalScrollBar()->value();

        if (doodadMode_)
        {
            // 두대드는 여러 칸을 덮는다. 첫 타일만 보여 주면 나무와 램프가
            // 같은 한 칸으로 보여 고를 수가 없다.
            int y = -origin;
            for (std::size_t i = 0; i < terrainTypes_.size(); ++i)
            {
                const auto & entry = terrainTypes_[i];
                const int rowHeight = doodadRowHeight(entry);
                const QRect row(0, y, viewport()->width(), rowHeight);
                y += rowHeight;
                if (!row.intersects(event->rect()))
                    continue;

                const bool selected = (static_cast<int>(i) == selectedTerrainRow_);
                painter.fillRect(row, selected ? QColor(58, 84, 62) : QColor(46, 46, 52));
                painter.setPen(QColor(70, 70, 78));
                painter.drawLine(row.bottomLeft(), row.bottomRight());

                const QSize preview = doodadPreviewSize(entry);
                const QRect dest((row.width() - preview.width()) / 2,
                                 row.top() + kDoodadRowPad,
                                 preview.width(), preview.height());
                if (const QPixmap * pixmap = doodadPixmap(entry.doodadId))
                {
                    painter.setRenderHint(QPainter::SmoothPixmapTransform, true);
                    painter.drawPixmap(dest, *pixmap);
                    painter.setRenderHint(QPainter::SmoothPixmapTransform, false);
                }
                painter.setPen(QColor(90, 90, 98));
                painter.setBrush(Qt::NoBrush);
                painter.drawRect(dest);

                const QRect caption(row.left() + 4, dest.bottom() + 2,
                                    row.width() - 8, kDoodadCaption - 2);
                const QString label = entry.detail.isEmpty()
                    ? entry.name
                    : QStringLiteral("%1  %2").arg(entry.name, entry.detail);
                painter.setPen(selected ? QColor(150, 255, 170) : QColor(215, 215, 220));
                painter.drawText(caption, Qt::AlignHCenter | Qt::AlignVCenter,
                                 painter.fontMetrics().elidedText(
                                     label, Qt::ElideRight, caption.width()));
            }
            return;
        }

        // 이름만 있으면 어떤 지형인지 감이 안 온다. 대표 타일을 함께 보여 준다.
        for (std::size_t i = 0; i < terrainTypes_.size(); ++i)
        {
            const QRect row(0, static_cast<int>(i) * kTerrainRowHeight - origin,
                            viewport()->width(), kTerrainRowHeight);
            if (!row.intersects(event->rect()))
                continue;

            const bool selected = (static_cast<int>(i) == selectedTerrainRow_);
            painter.fillRect(row, selected ? QColor(58, 84, 62) : QColor(46, 46, 52));
            painter.setPen(QColor(70, 70, 78));
            painter.drawLine(row.bottomLeft(), row.bottomRight());

            const auto & entry = terrainTypes_[i];
            if (entry.hasPreview)
            {
                if (const QPixmap * pixmap = tilePixmap(entry.previewTileId))
                {
                    // 32픽셀 타일을 그대로 두면 이름 옆에서 눈에 잘 띄지 않는다.
                    painter.drawPixmap(QRect(row.left() + 6, row.top() + 6, 40, 40), *pixmap);
                    painter.setPen(QColor(90, 90, 98));
                    painter.setBrush(Qt::NoBrush);
                    painter.drawRect(QRect(row.left() + 6, row.top() + 6, 40, 40));
                }
            }

            painter.setPen(selected ? QColor(150, 255, 170) : QColor(215, 215, 220));
            painter.drawText(row.adjusted(56, 0, -4, 0), Qt::AlignVCenter | Qt::AlignLeft,
                             entry.name);
        }
        return;
    }

    if (tiles_.empty())
    {
        painter.setPen(QColor(200, 200, 205));
        painter.drawText(viewport()->rect(), Qt::AlignCenter,
                         tr("타일을 보려면\nStarCraft 설치 폴더가 필요합니다."));
        return;
    }

    const int cols = columns();
    const int origin = verticalScrollBar()->value();

    // 보이는 줄만 그린다.
    const int firstRow = std::max(0, (origin + event->rect().top()) / kCell);
    const int lastRow = (origin + event->rect().bottom()) / kCell;

    for (int row = firstRow; row <= lastRow; ++row)
    {
        for (int col = 0; col < cols; ++col)
        {
            const std::size_t index = static_cast<std::size_t>(row) * cols + col;
            if (index >= tiles_.size())
                return;

            const std::uint16_t tileId = tiles_[index];
            const QPixmap * pixmap = tilePixmap(tileId);
            if (pixmap == nullptr)
                continue;

            const QRect cell(col * kCell, row * kCell - origin, kCell, kCell);
            const QRect target = cell.adjusted(2, 2, -2, -2);
            painter.drawPixmap(target, *pixmap);

            if (tileId == selectedTile_)
            {
                painter.setPen(QPen(QColor(90, 255, 120), 2.0));
                painter.setBrush(Qt::NoBrush);
                painter.drawRect(cell.adjusted(1, 1, -1, -1));
            }
        }
    }
}

void TilePalette::mousePressEvent(QMouseEvent * event)
{
    if (listMode())
    {
        if (event->button() != Qt::LeftButton || terrainTypes_.empty())
            return;

        const int contentY =
            static_cast<int>(event->position().y()) + verticalScrollBar()->value();
        const int index = doodadMode_
            ? doodadIndexAtY(contentY)
            : contentY / kTerrainRowHeight;
        if (index < 0 || index >= static_cast<int>(terrainTypes_.size()))
            return;

        selectedTerrainRow_ = index;
        const auto & entry = terrainTypes_[static_cast<std::size_t>(index)];
        if (doodadMode_)
        {
            emit doodadSelected(entry.doodadId);
            const QString tip = entry.detail.isEmpty()
                ? entry.name
                : QStringLiteral("%1  %2").arg(entry.name, entry.detail);
            QToolTip::showText(event->globalPosition().toPoint(), tip, this);
        }
        else
            emit terrainTypeSelected(entry.brushIndex);
        viewport()->update();
        event->accept();
        return;
    }

    if (event->button() != Qt::LeftButton || tiles_.empty())
    {
        QAbstractScrollArea::mousePressEvent(event);
        return;
    }

    const int cols = columns();
    const int origin = verticalScrollBar()->value();
    const int col = static_cast<int>(event->position().x()) / kCell;
    const int row = (static_cast<int>(event->position().y()) + origin) / kCell;

    if (col < 0 || col >= cols || row < 0)
        return;

    const std::size_t index = static_cast<std::size_t>(row) * cols + col;
    if (index >= tiles_.size())
        return;

    selectedTile_ = tiles_[index];
    emit tileSelected(selectedTile_);
    viewport()->update();
    event->accept();
}

} // namespace splash::ui
