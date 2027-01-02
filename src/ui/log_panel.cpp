#include "ui/log_panel.h"

#include <QColor>
#include <QDateTime>
#include <QFontDatabase>
#include <QHBoxLayout>
#include <QListWidget>
#include <QListWidgetItem>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTabWidget>
#include <QTextCharFormat>
#include <QTextCursor>
#include <QVBoxLayout>
#include <QWidget>

namespace splash::ui {
namespace {

constexpr int kDoodadRole = Qt::UserRole;

QColor colorFor(LogPanel::Level level)
{
    switch (level)
    {
        case LogPanel::Level::Warning:
            return QColor(0xB7, 0x79, 0x1F);
        case LogPanel::Level::Error:
            return QColor(0xC0, 0x39, 0x2B);
        case LogPanel::Level::Info:
            break;
    }
    return QColor(0x3D, 0x3D, 0x3D);
}

QString prefixFor(LogPanel::Level level)
{
    switch (level)
    {
        case LogPanel::Level::Warning:
            return QObject::tr("경고");
        case LogPanel::Level::Error:
            return QObject::tr("오류");
        case LogPanel::Level::Info:
            break;
    }
    return {};
}

} // namespace

LogPanel::LogPanel(QWidget * parent)
    : QDockWidget(tr("로그"), parent)
{
    setObjectName(QStringLiteral("logDock"));
    setAllowedAreas(Qt::BottomDockWidgetArea | Qt::TopDockWidgetArea);

    auto * panel = new QWidget(this);
    panel->setMinimumHeight(80);
    auto * layout = new QVBoxLayout(panel);
    layout->setContentsMargins(4, 4, 4, 4);
    layout->setSpacing(4);

    tabs_ = new QTabWidget(panel);

    // --- 로그 ---
    auto * logPage = new QWidget(tabs_);
    auto * logLayout = new QVBoxLayout(logPage);
    logLayout->setContentsMargins(0, 0, 0, 0);
    logLayout->setSpacing(4);

    log_ = new QPlainTextEdit(logPage);
    log_->setObjectName(QStringLiteral("logOutput"));
    log_->setReadOnly(true);
    log_->setUndoRedoEnabled(false);
    log_->setMaximumBlockCount(2000);
    log_->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
    log_->setPlaceholderText(tr("열기·저장·검사에서 나온 글이 여기 쌓입니다."));

    auto * logButtons = new QWidget(logPage);
    auto * logButtonLayout = new QHBoxLayout(logButtons);
    logButtonLayout->setContentsMargins(0, 0, 0, 0);
    logButtonLayout->addStretch();
    auto * clearLog = new QPushButton(tr("지우기"), logButtons);
    logButtonLayout->addWidget(clearLog);

    logLayout->addWidget(log_, 1);
    logLayout->addWidget(logButtons);

    // --- 문제 ---
    auto * problemPage = new QWidget(tabs_);
    auto * problemLayout = new QVBoxLayout(problemPage);
    problemLayout->setContentsMargins(0, 0, 0, 0);
    problemLayout->setSpacing(4);

    problems_ = new QListWidget(problemPage);
    problems_->setObjectName(QStringLiteral("logProblems"));
    problems_->setAlternatingRowColors(true);
    problems_->setUniformItemSizes(true);

    auto * problemButtons = new QWidget(problemPage);
    auto * problemButtonLayout = new QHBoxLayout(problemButtons);
    problemButtonLayout->setContentsMargins(0, 0, 0, 0);
    problemButtonLayout->addStretch();
    auto * inspect = new QPushButton(tr("다시 검사"), problemButtons);
    inspect->setToolTip(tr("지금 맵의 어긋난 두대드를 다시 찾습니다."));
    problemButtonLayout->addWidget(inspect);

    problemLayout->addWidget(problems_, 1);
    problemLayout->addWidget(problemButtons);

    tabs_->addTab(logPage, tr("로그"));
    tabs_->addTab(problemPage, tr("문제"));

    layout->addWidget(tabs_, 1);
    setWidget(panel);

    connect(clearLog, &QPushButton::clicked, this, &LogPanel::clearLog);
    connect(inspect, &QPushButton::clicked, this, &LogPanel::inspectRequested);
    connect(problems_, &QListWidget::itemActivated, this,
            [this](QListWidgetItem * item) {
        if (item == nullptr)
            return;
        emit problemActivated(item->data(kDoodadRole).toInt());
    });
    // 한 번 눌러도 맵으로 가게 — 더블클릭만 기다리면 답답하다.
    connect(problems_, &QListWidget::itemClicked, this,
            [this](QListWidgetItem * item) {
        if (item == nullptr)
            return;
        emit problemActivated(item->data(kDoodadRole).toInt());
    });
}

void LogPanel::append(Level level, const QString & text)
{
    if (log_ == nullptr || text.isEmpty())
        return;

    const QString time = QDateTime::currentDateTime().toString(QStringLiteral("HH:mm:ss"));
    const QString tag = prefixFor(level);
    const QString line = tag.isEmpty()
        ? QStringLiteral("%1  %2").arg(time, text)
        : QStringLiteral("%1  [%2] %3").arg(time, tag, text);

    QTextCharFormat format;
    format.setForeground(colorFor(level));

    QTextCursor cursor(log_->document());
    cursor.movePosition(QTextCursor::End);
    if (log_->document()->blockCount() > 1 || !log_->toPlainText().isEmpty())
        cursor.insertText(QStringLiteral("\n"));
    cursor.insertText(line, format);
    log_->setTextCursor(cursor);
    log_->ensureCursorVisible();
}

void LogPanel::clearLog()
{
    if (log_ != nullptr)
        log_->clear();
}

void LogPanel::setProblems(const QStringList & lines, const QList<int> & doodadIndices)
{
    if (problems_ == nullptr)
        return;

    problems_->clear();
    const int count = lines.size();
    for (int i = 0; i < count; ++i)
    {
        auto * item = new QListWidgetItem(lines.at(i), problems_);
        const int doodad = (i < doodadIndices.size()) ? doodadIndices.at(i) : -1;
        item->setData(kDoodadRole, doodad);
    }
    refreshProblemTabTitle();
}

int LogPanel::problemCount() const
{
    return problems_ != nullptr ? problems_->count() : 0;
}

QString LogPanel::logText() const
{
    return log_ != nullptr ? log_->toPlainText() : QString();
}

void LogPanel::focusLog()
{
    if (tabs_ != nullptr)
        tabs_->setCurrentIndex(0);
}

void LogPanel::focusProblems()
{
    if (tabs_ != nullptr)
        tabs_->setCurrentIndex(1);
}

void LogPanel::refreshProblemTabTitle()
{
    if (tabs_ == nullptr)
        return;

    const int count = problemCount();
    tabs_->setTabText(1, count > 0 ? tr("문제 (%1)").arg(count) : tr("문제"));
}

} // namespace splash::ui
