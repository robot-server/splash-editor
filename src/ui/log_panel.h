#pragma once

// 메인 창 아래의 로그·문제 패널.
//
// SCMDraft 2 의 하단 로그와 같은 자리 — 셸이 아니라, 에디터가 남긴
// 오류·경고와 좌표가 있는 문제를 맵을 보면서 훑는 곳이다.

#include <QDockWidget>

class QListWidget;
class QPlainTextEdit;
class QTabWidget;

namespace splash::ui {

class LogPanel : public QDockWidget
{
    Q_OBJECT

public:
    enum class Level
    {
        Info,
        Warning,
        Error,
    };

    explicit LogPanel(QWidget * parent = nullptr);

    void append(Level level, const QString & text);
    void clearLog();

    /// 문제 목록을 통째로 갈아 끼운다. 비우려면 빈 목록을 넘긴다.
    void setProblems(const QStringList & lines, const QList<int> & doodadIndices);

    int problemCount() const;

    QString logText() const;

    void focusLog();
    void focusProblems();

signals:
    /// 문제 줄을 눌렀을 때. doodadIndex 가 음수면 자리만 없는 안내 줄이다.
    void problemActivated(int doodadIndex);

    /// 지금 맵을 다시 훑어 달라는 요청.
    void inspectRequested();

private:
    void refreshProblemTabTitle();

    QTabWidget * tabs_ = nullptr;
    QPlainTextEdit * log_ = nullptr;
    QListWidget * problems_ = nullptr;
};

} // namespace splash::ui
