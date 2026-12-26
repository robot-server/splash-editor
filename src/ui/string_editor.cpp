#include "ui/string_editor.h"

#include "chk/map_document.h"
#include "io/text_colors.h"
#include "ui/code_editor.h"
#include "ui/code_editor_pane.h"

#include <QDialogButtonBox>
#include <QRegularExpression>
#include <QSet>
#include <QHeaderView>
#include <QHBoxLayout>
#include <QLabel>
#include <QPushButton>
#include <QSplitter>
#include <QTabWidget>
#include <QTableWidget>
#include <QTextBlock>
#include <QTextCursor>
#include <QTextEdit>
#include <QToolButton>
#include <QVBoxLayout>

#include <utility>

namespace splash::ui {
namespace {

/// 글자 서식에 붙이는 것들. 색 코드가 바뀔 때마다 새 구간이 시작한다.
enum RunProperty
{
    RunId = QTextFormat::UserProperty + 1, ///< 구간 번호. 코드가 같아도 구간이 다르면 다르다
    RunCode,   ///< 이 구간의 색 코드 (0 이면 아직 색 코드가 없는 글자)
    RunPrefix, ///< 구간 앞에 원래 있던 색 코드들. 겹친 코드도 그대로 되돌린다
    RunMarker, ///< ⟪12⟫ 표기
};

/// 게임 화면처럼 보이도록 문자열을 올려 두는 바탕.
const QColor kPreviewBackground(16, 16, 20);

QColor colorOf(const io::TextControlCode & code)
{
    return QColor(code.red, code.green, code.blue);
}

/// 색이 아닌 제어 문자를 글 안에 남겨 두는 표기. 위지윅에서도 이 모습
/// 그대로 보이고, 되돌릴 때 원래 바이트로 돌아간다.
QString markerFor(std::uint8_t code)
{
    return QStringLiteral("⟪%1⟫").arg(code, 2, 16, QChar('0')).toUpper();
}

bool isControl(QChar c)
{
    const ushort value = c.unicode();
    return value < 0x20 && value != '\r' && value != '\n' && value != '\t';
}

/// 뒤따르는 글자의 색을 바꾸는 코드인지. 0x01 은 제 색이 없지만 색을 되돌린다.
bool changesColor(const io::TextControlCode * info)
{
    return info != nullptr && (info->isColor || info->code == 0x01);
}

QTextCharFormat runFormat(int id, std::uint8_t code, const QString & prefix, const QColor & color)
{
    QTextCharFormat format;
    format.setForeground(color);
    format.setProperty(RunId, id);
    format.setProperty(RunCode, static_cast<int>(code));
    format.setProperty(RunPrefix, prefix);
    return format;
}

QString newlineOf(const QString & raw)
{
    return raw.contains('\n') && !raw.contains(QStringLiteral("\r\n"))
        ? QStringLiteral("\n") : QStringLiteral("\r\n");
}

} // namespace

StringEditor::StringEditor(chk::MapDocument & document, QWidget * parent)
    : QDialog(parent), document_(document)
{
    setWindowTitle(tr("문자열 편집기"));
    resize(1120, 700);

    // --- 왼쪽: 문자열 목록 ---
    list_ = new QTableWidget(0, 3, this);
    list_->setHorizontalHeaderLabels({tr("번호"), tr("쓰임"), tr("내용")});
    list_->horizontalHeader()->setStretchLastSection(true);
    list_->verticalHeader()->setVisible(false);
    list_->setSelectionBehavior(QAbstractItemView::SelectRows);
    list_->setSelectionMode(QAbstractItemView::SingleSelection);
    list_->setEditTriggers(QAbstractItemView::NoEditTriggers);

    // --- 오른쪽: 위지윅과 원본 ---
    wysiwyg_ = new QTextEdit(this);
    wysiwyg_->setAcceptRichText(false);
    QPalette wysiwygColors = wysiwyg_->palette();
    wysiwygColors.setColor(QPalette::Base, kPreviewBackground);
    wysiwygColors.setColor(QPalette::Text, defaultColor());
    wysiwyg_->setPalette(wysiwygColors);

    QFont mono(QStringLiteral("Menlo"));
    mono.setStyleHint(QFont::Monospace);
    mono.setPointSize(13);
    wysiwyg_->setFont(mono);

    // 색 단추 줄 — 누르면 커서 자리부터 그 색이 된다.
    auto * colorBar = new QWidget(this);
    colorLayout_ = new QHBoxLayout(colorBar);
    colorLayout_->setContentsMargins(0, 0, 0, 0);
    colorLayout_->setSpacing(2);
    rebuildColorBar();

    auto * wysiwygPanel = new QWidget(this);
    auto * wysiwygLayout = new QVBoxLayout(wysiwygPanel);
    wysiwygLayout->setContentsMargins(4, 4, 4, 4);
    wysiwygLayout->addWidget(colorBar);
    wysiwygLayout->addWidget(wysiwyg_, 1);

    auto * wysiwygHint = new QLabel(
        tr("색 단추로 글자 색을 바꿉니다. 색이 아닌 제어 문자는 ⟪12⟫ 처럼 "
           "남겨 두고 그대로 저장합니다."), wysiwygPanel);
    wysiwygHint->setWordWrap(true);
    wysiwygHint->setStyleSheet(QStringLiteral("color: #9aa0a6;"));
    wysiwygLayout->addWidget(wysiwygHint);

    raw_ = new CodeEditorPane(this);

    tabs_ = new QTabWidget(this);
    tabs_->addTab(wysiwygPanel, tr("보이는 대로"));
    tabs_->addTab(raw_, tr("원본"));

    preview_ = new QLabel(this);
    preview_->setTextFormat(Qt::RichText);
    preview_->setWordWrap(true);
    preview_->setMinimumHeight(70);
    preview_->setAutoFillBackground(true);
    QPalette previewColors = preview_->palette();
    previewColors.setColor(QPalette::Window, kPreviewBackground);
    preview_->setPalette(previewColors);
    preview_->setFont(mono);

    auto * previewBox = new QWidget(this);
    auto * previewLayout = new QVBoxLayout(previewBox);
    previewLayout->setContentsMargins(0, 0, 0, 0);
    previewLabel_ = new QLabel(previewBox);
    previewLabel_->setStyleSheet(QStringLiteral("color: #9aa0a6;"));
    previewLayout->addWidget(previewLabel_);
    previewLayout->addWidget(preview_);

    auto * applyButton = new QPushButton(tr("이 문자열에 적용"), this);
    connect(applyButton, &QPushButton::clicked, this, [this] { applyCurrent(); });

    status_ = new QLabel(this);
    status_->setStyleSheet(QStringLiteral("color: #9aa0a6;"));

    auto * rightPanel = new QWidget(this);
    auto * rightLayout = new QVBoxLayout(rightPanel);
    rightLayout->setContentsMargins(0, 0, 0, 0);
    rightLayout->addWidget(tabs_, 1);
    rightLayout->addWidget(previewBox);
    rightLayout->addWidget(applyButton);
    rightLayout->addWidget(status_);

    auto * splitter = new QSplitter(Qt::Horizontal, this);
    splitter->addWidget(list_);
    splitter->addWidget(rightPanel);
    splitter->setStretchFactor(0, 1);
    splitter->setStretchFactor(1, 2);
    splitter->setSizes({420, 700});

    auto * buttons = new QDialogButtonBox(QDialogButtonBox::Close, this);
    connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::close);

    auto * layout = new QVBoxLayout(this);
    layout->addWidget(splitter, 1);
    layout->addWidget(buttons);

    connect(list_, &QTableWidget::currentCellChanged, this,
            [this](int row, int, int, int) {
        if (loading_)
            return;
        currentRow_ = row;
        loadSelected();
    });

    // 탭을 옮기면 방금 고치던 내용을 다른 쪽으로 넘긴다.
    connect(tabs_, &QTabWidget::currentChanged, this, [this](int index) {
        if (loading_)
            return;
        if (lastTab_ == 0 && index == 1)
            syncFromWysiwyg();
        else if (lastTab_ == 1 && index == 0)
            syncFromRaw();
        lastTab_ = index;
    });

    connect(wysiwyg_, &QTextEdit::textChanged, this, [this] {
        if (loading_ || tabs_->currentIndex() != 0)
            return;
        syncFromWysiwyg();
    });

    connect(raw_->editor(), &CodeEditor::textChanged, this, [this] {
        if (loading_ || tabs_->currentIndex() != 1)
            return;
        syncFromRaw();
    });

    reloadList();
}

QColor StringEditor::defaultColor() const
{
    return colorOf(*io::findTextControlCode(0x02, screen_));
}

void StringEditor::rebuildColorBar()
{
    while (QLayoutItem * item = colorLayout_->takeAt(0))
    {
        if (item->widget() != nullptr)
        {
            item->widget()->hide(); // 지워지기 전까지 새 단추 뒤로 비쳐 보인다
            item->widget()->deleteLater();
        }
        delete item;
    }

    for (const auto & code : io::textControlCodes(screen_))
    {
        auto * button = new QToolButton(colorLayout_->parentWidget());
        button->setFixedSize(22, 22);
        button->setToolTip(QStringLiteral("%1  (0x%2)")
            .arg(QString::fromStdString(code.name))
            .arg(code.code, 2, 16, QChar('0')));

        if (code.isColor)
        {
            button->setStyleSheet(QStringLiteral(
                "background: %1; border: 1px solid #555;").arg(colorOf(code).name()));
        }
        else
        {
            button->setText(QStringLiteral("%1").arg(code.code, 2, 16, QChar('0')).toUpper());
            button->setStyleSheet(QStringLiteral("font-size: 9px;"));
        }

        connect(button, &QToolButton::clicked, this, [this, code] {
            QTextCursor cursor = wysiwyg_->textCursor();
            if (changesColor(&code))
            {
                // 고른 글자가 있으면 그 부분만, 없으면 여기서부터 색이 바뀐다.
                const QTextCharFormat format = runFormat(
                    ++lastRun_, code.code, QString(), code.isColor ? colorOf(code) : defaultColor());
                if (cursor.hasSelection())
                    cursor.mergeCharFormat(format);
                else
                    wysiwyg_->mergeCurrentCharFormat(format);
            }
            else
            {
                cursor.insertText(markerFor(code.code));
            }
            wysiwyg_->setFocus();
            syncFromWysiwyg();
        });

        colorLayout_->addWidget(button);
    }
    colorLayout_->addStretch();
}

void StringEditor::reloadList(int selectRow)
{
    strings_ = document_.strings();

    loading_ = true;
    list_->setRowCount(static_cast<int>(strings_.size()));

    for (std::size_t row = 0; row < strings_.size(); ++row)
    {
        const auto & entry = strings_[row];
        const int r = static_cast<int>(row);

        list_->setItem(r, 0, new QTableWidgetItem(QString::number(entry.id)));
        list_->setItem(r, 1, new QTableWidgetItem(entry.used ? tr("예") : tr("아니오")));

        // 목록에서는 제어 문자를 지우고 한 줄로 줄여 보여 준다.
        QString shown = QString::fromStdString(entry.text);
        QString plain;
        plain.reserve(shown.size());
        for (QChar c : shown)
        {
            if (isControl(c))
                continue;
            plain += (c == '\r' || c == '\n') ? QChar(' ') : c;
        }
        list_->setItem(r, 2, new QTableWidgetItem(plain.trimmed()));
    }
    loading_ = false;

    setWindowTitle(tr("문자열 편집기 — %1개").arg(strings_.size()));

    if (!strings_.empty())
    {
        const int row = std::clamp(selectRow, 0, static_cast<int>(strings_.size()) - 1);
        list_->setCurrentCell(row, 2);
        currentRow_ = row;
        loadSelected();
    }
}

void StringEditor::loadSelected()
{
    if (currentRow_ < 0 || currentRow_ >= static_cast<int>(strings_.size()))
        return;

    const std::string & text = strings_[static_cast<std::size_t>(currentRow_)].text;
    const QString raw = QString::fromStdString(text);

    // 시나리오 이름만 맵 찾기 화면에 나온다. 그 화면은 색이 다르다.
    const bool isName = !text.empty() && text == document_.info().name;
    const io::TextScreen screen = isName ? io::TextScreen::MapList : io::TextScreen::InGame;
    if (screen != screen_)
    {
        screen_ = screen;
        rebuildColorBar();
    }
    previewLabel_->setText(isName ? tr("맵 찾기 화면에서 보이는 모습")
                                  : tr("게임 안에서 보이는 모습"));

    newline_ = newlineOf(raw);
    showInWysiwyg(raw);
    loading_ = true;
    raw_->setText(toVisible(raw));
    loading_ = false;

    refreshPreview(raw);
    status_->setText(tr("문자열 %1번").arg(strings_[static_cast<std::size_t>(currentRow_)].id));
}

void StringEditor::showInWysiwyg(const QString & raw)
{
    loading_ = true;
    fillDocument(wysiwyg_, raw);
    loading_ = false;

    current_ = raw;
    untouched_ = documentToRaw(wysiwyg_);
}

void StringEditor::fillDocument(QTextEdit * edit, const QString & raw)
{
    edit->clear();
    lastRun_ = 0;

    QTextCursor cursor(edit->document());
    QTextCharFormat format = runFormat(0, 0, QString(), defaultColor());

    QTextCharFormat markerFormat;
    markerFormat.setForeground(QColor(150, 150, 160));
    markerFormat.setFontItalic(true);
    markerFormat.setProperty(RunMarker, true);

    QString run;
    const auto flush = [&] {
        if (run.isEmpty())
            return;
        cursor.insertText(run, format);
        run.clear();
    };

    // 아직 글자를 만나지 못한 색 코드. 서식은 글자에만 붙으므로, 줄 끝이나
    // 다른 제어 문자 앞에서 끝나면 표기로 남겨야 사라지지 않는다.
    QString pending;
    std::uint8_t color = 0;
    QColor shade = defaultColor();
    const auto startRun = [&] {
        format = runFormat(++lastRun_, color, pending, shade);
        pending.clear();
    };
    const auto spill = [&] {
        if (pending.isEmpty())
            return;
        for (QChar c : std::as_const(pending))
            cursor.insertText(markerFor(static_cast<std::uint8_t>(c.unicode())), markerFormat);
        pending.clear();
        startRun();
    };

    for (QChar c : raw)
    {
        if (!isControl(c))
        {
            if (c == '\r' || c == '\n')
                spill();
            else if (!pending.isEmpty())
                startRun();
            run += c;
            continue;
        }

        flush();

        const auto code = static_cast<std::uint8_t>(c.unicode());
        const io::TextControlCode * info = io::findTextControlCode(code, screen_);
        if (changesColor(info))
        {
            pending += c;
            color = code;
            shade = info->isColor ? colorOf(*info) : defaultColor();
        }
        else
        {
            // 색이 아닌 제어 문자는 눈에 보이게 남긴다.
            spill();
            cursor.insertText(markerFor(code), markerFormat);
        }
    }
    flush();
    spill();
}

QString StringEditor::documentToRaw(const QTextEdit * edit) const
{
    static const QRegularExpression marker(QStringLiteral("⟪([0-9A-Fa-f]{2})⟫"));

    QString out;
    int color = 0;    // 지금까지 적은 코드대로라면 다음 글자가 입을 색 코드
    int lastRun = 0;
    QSet<int> seen { 0 };

    for (QTextBlock block = edit->document()->begin(); block.isValid(); block = block.next())
    {
        if (block.blockNumber() > 0)
            out += newline_;

        for (auto it = block.begin(); !it.atEnd(); ++it)
        {
            const QTextFragment fragment = it.fragment();
            if (!fragment.isValid())
                continue;

            const QTextCharFormat format = fragment.charFormat();
            if (!format.boolProperty(RunMarker))
            {
                const int run = format.intProperty(RunId);
                const int wanted = format.intProperty(RunCode);
                const QString prefix = format.stringProperty(RunPrefix);

                if (run != lastRun && !seen.contains(run) && !prefix.isEmpty())
                {
                    out += prefix;
                    color = wanted;
                }
                else if (wanted != color)
                {
                    // 사이에 다른 색이 끼었거나 단추로 칠한 글자다. 색 코드가
                    // 없던 글자로 돌아갈 때는 0x01 로 되돌린다.
                    if (wanted != 0 || color != 0x01)
                        out += QChar(static_cast<ushort>(wanted != 0 ? wanted : 0x01));
                    color = wanted;
                }
                seen.insert(run);
                lastRun = run;
            }

            // ⟪hh⟫ 표기를 원래 제어 문자로 되돌린다.
            QString text = fragment.text();
            text.replace(QChar::LineSeparator, newline_);

            qsizetype at = 0;
            auto matches = marker.globalMatch(text);
            while (matches.hasNext())
            {
                const auto match = matches.next();
                const ushort code = match.captured(1).toUShort(nullptr, 16);
                out += text.mid(at, match.capturedStart() - at);
                out += QChar(code);
                if (code < 0x20 && changesColor(io::findTextControlCode(
                        static_cast<std::uint8_t>(code), screen_)))
                    color = code;
                at = match.capturedEnd();
            }
            out += text.mid(at);
        }
    }

    return out;
}

QString StringEditor::toVisible(const QString & raw)
{
    // 글자로 적은 <10> 은 제어 문자로 읽히지 않게 꺾쇠를 <3C> 로 적는다.
    static const QRegularExpression literal(QStringLiteral("<(?=[0-9A-Fa-f]{2}>)"));
    QString source = raw;
    source.replace(literal, QStringLiteral("<3C>"));

    QString out;
    out.reserve(source.size());

    for (QChar c : std::as_const(source))
    {
        if (c == '\r')
            continue; // \r\n 은 줄바꿈 하나로 보여 준다
        if (c == '\n')
        {
            out += '\n';
            continue;
        }
        if (isControl(c))
        {
            out += QStringLiteral("<%1>")
                .arg(static_cast<ushort>(c.unicode()), 2, 16, QChar('0')).toUpper();
            continue;
        }
        out += c;
    }
    return out;
}

QString StringEditor::fromVisible(const QString & visible, const QString & newline)
{
    static const QRegularExpression code(QStringLiteral("<([0-9A-Fa-f]{2})>"));

    QString out;
    out.reserve(visible.size());

    int at = 0;
    auto matches = code.globalMatch(visible);
    while (matches.hasNext())
    {
        const auto match = matches.next();
        out += visible.mid(at, match.capturedStart() - at);
        out += QChar(static_cast<ushort>(match.captured(1).toUShort(nullptr, 16)));
        at = match.capturedEnd();
    }
    out += visible.mid(at);

    out.replace(QChar('\n'), newline);
    return out;
}

void StringEditor::syncFromWysiwyg()
{
    // 손대지 않았으면 원래 글을 그대로 둔다. 되읽은 글로 바꾸지 않는다.
    const QString raw = documentToRaw(wysiwyg_);
    if (raw != untouched_)
        untouched_ = current_ = raw;

    loading_ = true;
    raw_->setText(toVisible(current_));
    loading_ = false;

    refreshPreview(current_);
}

void StringEditor::syncFromRaw()
{
    const QString visible = raw_->text();
    if (visible != toVisible(current_))
        current_ = fromVisible(visible, newline_);

    showInWysiwyg(current_);
    refreshPreview(current_);
}

void StringEditor::refreshPreview(const QString & raw)
{
    // 게임 화면처럼 색을 입힌 한 덩어리로 보여 준다.
    QString html = QStringLiteral(
        "<div style='color:%1; white-space:pre-wrap;'>").arg(defaultColor().name());
    QString open;

    const auto escape = [](const QString & text) {
        QString out = text;
        out.replace('&', QStringLiteral("&amp;"));
        out.replace('<', QStringLiteral("&lt;"));
        out.replace('>', QStringLiteral("&gt;"));
        return out;
    };

    QString run;
    for (QChar c : raw)
    {
        if (!isControl(c))
        {
            run += c;
            continue;
        }

        html += escape(run);
        run.clear();

        const auto code = static_cast<std::uint8_t>(c.unicode());
        const io::TextControlCode * info = io::findTextControlCode(code, screen_);
        if (!changesColor(info))
            continue;

        if (!open.isEmpty())
        {
            html += QStringLiteral("</span>");
            open.clear();
        }

        if (info->isColor)
        {
            open = colorOf(*info).name();
            html += QStringLiteral("<span style='color:%1'>").arg(open);
        }
    }
    html += escape(run);
    if (!open.isEmpty())
        html += QStringLiteral("</span>");
    html += QStringLiteral("</div>");

    preview_->setText(html);
}

void StringEditor::applyCurrent()
{
    if (currentRow_ < 0 || currentRow_ >= static_cast<int>(strings_.size()))
        return;

    if (tabs_->currentIndex() == 0)
        syncFromWysiwyg();
    else
        syncFromRaw();
    const QString raw = current_;

    const auto & entry = strings_[static_cast<std::size_t>(currentRow_)];
    if (raw.toStdString() == entry.text)
    {
        status_->setText(tr("바뀐 내용이 없습니다"));
        return;
    }

    if (!document_.setString(entry.id, raw.toStdString()))
    {
        status_->setText(QString::fromStdString(document_.lastError()));
        return;
    }

    emit documentEdited();

    const int row = currentRow_;
    reloadList(row);
    status_->setText(tr("문자열 %1번을 바꿨습니다").arg(entry.id));
}

} // namespace splash::ui
