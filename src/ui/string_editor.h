#pragma once

// 맵 문자열 편집 창.
//
// 맵 문자열은 0x01~0x1F 제어 문자로 글자 색을 바꾼다. 그래서 편집기를
// 둘로 나눈다 — 색이 그대로 보이는 쪽(위지윅)과 제어 문자를 <03> 처럼
// 드러내는 쪽(원본)이다. 둘은 같은 문자열을 보며, 탭을 옮길 때마다
// 서로의 내용을 넘겨받는다.
//
// 색 코드는 화면의 색이 아니라 글자 서식에 붙인 코드 번호로 기억한다.
// 색이 같은 코드가 여럿이라, 색만 보고 되돌리면 다른 코드로 바뀐다.

#include <QColor>
#include <QDialog>
#include <QString>

#include <cstddef>
#include <vector>

#include "io/map_archive.h"
#include "io/text_colors.h"

class QHBoxLayout;
class QLabel;
class QTabWidget;
class QTableWidget;
class QTextEdit;

namespace splash::chk { class MapDocument; }

namespace splash::ui {

class CodeEditorPane;

class StringEditor : public QDialog
{
    Q_OBJECT

public:
    explicit StringEditor(chk::MapDocument & document, QWidget * parent = nullptr);

signals:
    void documentEdited();

private:
    void reloadList(int selectRow = 0);
    void loadSelected();
    void rebuildColorBar();
    void applyCurrent();
    void syncFromWysiwyg();
    void syncFromRaw();
    void refreshPreview(const QString & raw);

    /// 제어 문자가 든 문자열을 색 서식이 붙은 문서로 옮긴다.
    void fillDocument(QTextEdit * edit, const QString & raw);

    /// 색 서식이 붙은 문서를 제어 문자가 든 문자열로 되돌린다.
    QString documentToRaw(const QTextEdit * edit) const;

    /// 제어 문자를 <03> 처럼 드러낸 표기로.
    static QString toVisible(const QString & raw);

    /// <03> 표기를 제어 문자로.
    static QString fromVisible(const QString & visible, const QString & newline);

    /// 고치는 중인 문자열을 바꾸고, 위지윅에 새로 올린다.
    void showInWysiwyg(const QString & raw);

    /// 이 문자열의 글자가 색을 입기 전의 색.
    QColor defaultColor() const;

    chk::MapDocument & document_;
    std::vector<io::MapString> strings_;

    QTableWidget * list_ = nullptr;
    QTabWidget * tabs_ = nullptr;
    QTextEdit * wysiwyg_ = nullptr;
    CodeEditorPane * raw_ = nullptr;
    QHBoxLayout * colorLayout_ = nullptr;
    QLabel * preview_ = nullptr;
    QLabel * previewLabel_ = nullptr;
    QLabel * status_ = nullptr;

    io::TextScreen screen_ = io::TextScreen::InGame; ///< 고른 문자열이 보이는 화면
    QString current_;            ///< 고치는 중인 문자열 (제어 문자 그대로)
    QString untouched_;          ///< 위지윅에 막 올렸을 때 되읽은 값. 같으면 안 고친 것이다
    QString newline_ = QStringLiteral("\r\n"); ///< 이 문자열이 쓰는 줄바꿈
    int lastRun_ = 0;            ///< 마지막으로 붙인 색 구간 번호

    int currentRow_ = -1;
    bool loading_ = false;
    int lastTab_ = 0;
};

} // namespace splash::ui
