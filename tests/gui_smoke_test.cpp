// 화면을 실제로 두드려 보는 스모크 테스트.
//
// 여태 화면은 "크래시 없이 뜬다"까지만 확인했다. 도구를 바꾸고 마우스를
// 눌러 유닛을 놓고 지우는 길은 손으로만 확인해 왔는데, 그 길에서 나온
// 버그가 적지 않았다(고른 것이 커서를 따라다니거나, 끌기가 끝나지 않거나).
// 여기서는 게임 자료 없이 갈 수 있는 데까지 두드린다.
//
// 자료가 필요한 것(유닛 그림·지형)은 없으면 건너뛴다 — 없다고 실패시키면
// 자료 없는 곳에서 테스트가 늘 빨개진다.

#include "chk/map_document.h"
#include "io/eud.h"
#include "io/game_graphics.h"
#include "io/text_encoding.h"
#include "io/map_archive.h"
#include "ui/main_window.h"
#include "ui/map_view.h"
#include "ui/string_editor.h"
#include "test_support.h"

#include <QApplication>
#include <QMouseEvent>
#include <QAction>
#include <QDockWidget>
#include <QSettings>
#include <QPointer>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QTabWidget>
#include <QTableWidget>
#include <QTextCursor>
#include <QTextEdit>
#include <QToolButton>
#include <QTimer>

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

namespace fs = std::filesystem;
using namespace splash;

namespace {

/// 그 자리를 왼쪽 단추로 눌렀다 뗀다.
void clickAt(QWidget * target, const QPointF & at)
{
    QMouseEvent press(QEvent::MouseButtonPress, at, target->mapToGlobal(at.toPoint()),
                      Qt::LeftButton, Qt::LeftButton, Qt::NoModifier);
    QMouseEvent release(QEvent::MouseButtonRelease, at, target->mapToGlobal(at.toPoint()),
                        Qt::LeftButton, Qt::NoButton, Qt::NoModifier);
    QApplication::sendEvent(target, &press);
    QApplication::sendEvent(target, &release);
}

fs::path workDir()
{
    fs::path dir = fs::temp_directory_path() / "splash-gui-test";
    std::error_code ec;
    fs::create_directories(dir, ec);
    return dir;
}

fs::path newMapPath()
{
    return workDir() / "smoke.scm";
}

/// 제어 문자를 <07> 처럼 드러낸다. 실패했을 때 무엇이 달라졌는지 보려는 것이다.
std::string shown(const std::string & text)
{
    static const char * hex = "0123456789ABCDEF";
    std::string out;
    for (const char c : text)
    {
        const auto value = static_cast<unsigned char>(c);
        if (value < 0x20)
            out += std::string("<") + hex[value >> 4] + hex[value & 15] + ">";
        else
            out += c;
    }
    return out;
}

std::string stringOf(const chk::MapDocument & document, std::size_t id)
{
    for (const auto & entry : document.strings())
        if (entry.id == id)
            return entry.text;
    return {};
}

/// 문자열 편집기를 열어 id 번 문자열을 고르고, edit 로 만진 뒤 적용한다.
template <typename Edit>
std::string editString(chk::MapDocument & document, std::size_t id, int tab, Edit edit)
{
    ui::StringEditor editor(document);
    auto * list = editor.findChild<QTableWidget *>();
    for (int row = 0; row < list->rowCount(); ++row)
        if (list->item(row, 0)->text().toULongLong() == id)
            list->setCurrentCell(row, 2);

    auto * tabs = editor.findChild<QTabWidget *>();
    tabs->setCurrentIndex(tab);
    edit(*editor.findChild<QTextEdit *>());

    for (auto * button : editor.findChildren<QPushButton *>())
        if (button->text() == QStringLiteral("이 문자열에 적용"))
            button->click();
    return stringOf(document, id);
}

/// 글자를 고쳐도 손대지 않은 색 코드와 줄바꿈은 그대로여야 한다.
void checkStringEditor(chk::MapDocument & document)
{
    const std::size_t id = document.strings().back().id;

    for (const std::string text : {
             "\x06" "빨강 " "\x02" "기본 " "\x0E" "파랑 " "\x05" "회색",
             "\x02\x07" "졌습니다",
             "\x03\x03" "겹침 " "\x03" "같은 색",
             "\x13" "가운데 " "\x07" "초록 " "\x13" "또",
             "\x07" "초록\n둘째 줄\n\x06" "셋째 줄",
             "윈도우\r\n줄바꿈",
             "\x07\n\x06\n" "빈 줄 앞의 색",
             "\x08" "표에 " "\x1F" "드문 " "\x0C" "코드",
             "\x01" "처음 " "\x07" "초록 " "\x01" "처음",
             "<10> 글자로 적은 꺾쇠" })
    {
        for (const int tab : { 0, 1 })
        {
            SPLASH_CHECK(document.setString(id, text));
            SPLASH_CHECK_EQ(shown(editString(document, id, tab, [](QTextEdit &) {})), shown(text));
        }

        // 끝에 한 글자를 보태면 그 글자만 늘어야 한다.
        SPLASH_CHECK(document.setString(id, text));
        SPLASH_CHECK_EQ(shown(editString(document, id, 0, [](QTextEdit & edit) {
            QTextCursor cursor = edit.textCursor();
            cursor.movePosition(QTextCursor::End);
            cursor.insertText(QStringLiteral("X"));
        })), shown(text + "X"));
    }

    // 가운데만 빨강으로 칠하면 그 뒤는 원래 색으로 돌아온다. 색 단추는
    // 코드마다 하나라 색이 같은 0x02 와 0x1A 도 저마다 제 코드를 넣는다.
    const auto paintMiddle = [&](const std::string & text, const char * tip) {
        SPLASH_CHECK(document.setString(id, text));
        ui::StringEditor editor(document);
        auto * list = editor.findChild<QTableWidget *>();
        for (int row = 0; row < list->rowCount(); ++row)
            if (list->item(row, 0)->text().toULongLong() == id)
                list->setCurrentCell(row, 2);
        auto * edit = editor.findChild<QTextEdit *>();
        QTextCursor cursor = edit->textCursor();
        cursor.setPosition(1);
        cursor.setPosition(2, QTextCursor::KeepAnchor);
        edit->setTextCursor(cursor);
        for (auto * button : editor.findChildren<QToolButton *>())
            if (button->toolTip().contains(QString::fromUtf8(tip)))
                button->click();
        for (auto * button : editor.findChildren<QPushButton *>())
            if (button->text() == QStringLiteral("이 문자열에 적용"))
                button->click();
        return shown(stringOf(document, id));
    };
    SPLASH_CHECK_EQ(paintMiddle("\x07" "가나다", "(0x06)"), shown("\x07" "가" "\x06" "나" "\x07" "다"));
    SPLASH_CHECK_EQ(paintMiddle("가나다", "(0x1a)"), shown("가" "\x1A" "나" "\x01" "다"));

    // 원본 탭에서 고친 것도 줄바꿈을 바꾸지 않는다.
    SPLASH_CHECK(document.setString(id, "\x06" "첫 줄\n" "둘째"));
    {
        ui::StringEditor editor(document);
        auto * list = editor.findChild<QTableWidget *>();
        for (int row = 0; row < list->rowCount(); ++row)
            if (list->item(row, 0)->text().toULongLong() == id)
                list->setCurrentCell(row, 2);
        editor.findChild<QTabWidget *>()->setCurrentIndex(1);
        auto * raw = editor.findChild<QPlainTextEdit *>();
        SPLASH_CHECK(raw != nullptr);
        raw->setPlainText(QStringLiteral("<07>첫 줄\n둘째"));
        for (auto * button : editor.findChildren<QPushButton *>())
            if (button->text() == QStringLiteral("이 문자열에 적용"))
                button->click();
        SPLASH_CHECK_EQ(shown(stringOf(document, id)), shown("\x07" "첫 줄\n" "둘째"));
    }

    // 끝에 붙은 색 코드도 남는다.
    SPLASH_CHECK(document.setString(id, "\x07" "초록" "\x02"));
    SPLASH_CHECK_EQ(shown(editString(document, id, 0, [](QTextEdit & edit) {
        QTextCursor cursor = edit.textCursor();
        cursor.movePosition(QTextCursor::Start);
        cursor.movePosition(QTextCursor::Right);
        cursor.insertText(QStringLiteral("X"));
    })), shown("\x07" "초X록" "\x02"));
}

} // namespace

int main(int argc, char ** argv)
{
    // 테스트가 사용자의 설정을 건드리지 않게 한다.
    QCoreApplication::setOrganizationName(QStringLiteral("SplashEditorTest"));
    QCoreApplication::setApplicationName(QStringLiteral("GuiSmoke"));
    QSettings().clear();

    QApplication app(argc, argv);

    // --- 빈 맵 하나 만들기 ---
    chk::MapDocument document;
    const fs::path path = newMapPath();
    SPLASH_CHECK(document.createNew(io::MapFormat::HybridScm, /*badlands*/ 0, 64, 64,
                                    io::MapArchive::DefaultTriggers::None));
    SPLASH_CHECK(document.isOpen());

    io::GameGraphics graphics;
    const char * install = std::getenv("SPLASH_STARCRAFT_PATH");
    if (install == nullptr)
        install = std::getenv("SC_INSTALL");
    const bool haveAssets = install != nullptr && graphics.load(install);

    ui::MapView view;
    view.resize(400, 300);
    view.setDocument(&document);
    if (haveAssets)
        view.setTileset(&graphics);
    view.show();

    if (haveAssets)
    {
        // 두대드 미리보기는 첫 칸이 아니라 덮는 칸 전체를 이어 그려야 한다.
        bool checked = false;
        for (const auto & doodad : graphics.doodads(0))
        {
            if (doodad.tileWidth * doodad.tileHeight < 2)
                continue;
            const auto tiles = graphics.doodadTiles(0, doodad.id);
            int filled = 0;
            for (const auto tile : tiles)
            {
                if (tile != 0)
                    ++filled;
            }
            if (filled < 2)
                continue;

            const auto image = graphics.renderDoodad(0, doodad.id);
            SPLASH_CHECK_EQ(image.width, doodad.tileWidth * io::kTilePixels);
            SPLASH_CHECK_EQ(image.height, doodad.tileHeight * io::kTilePixels);

            int opaqueRest = 0;
            for (int y = 0; y < image.height; ++y)
            {
                for (int x = 0; x < image.width; ++x)
                {
                    if (x < io::kTilePixels && y < io::kTilePixels)
                        continue;
                    const std::size_t at =
                        (static_cast<std::size_t>(y) * image.width + x) * 4 + 3;
                    if (at < image.rgba.size() && image.rgba[at] != 0)
                        ++opaqueRest;
                }
            }
            SPLASH_CHECK(opaqueRest > 0);
            checked = true;
            break;
        }
        SPLASH_CHECK(checked);
    }

    // --- 문자열 편집기 ---
    checkStringEditor(document);

    // --- 도구 바꾸기 ---
    for (const auto tool : { ui::MapView::Tool::Select, ui::MapView::Tool::Terrain,
                             ui::MapView::Tool::PlaceUnit, ui::MapView::Tool::PlaceSprite,
                             ui::MapView::Tool::PlaceDoodad, ui::MapView::Tool::SelectTerrain,
                             ui::MapView::Tool::Location, ui::MapView::Tool::Fog })
    {
        view.setTool(tool);
        SPLASH_CHECK(view.tool() == tool);
    }

    // --- 유닛 놓기 ---
    const std::size_t before = document.units().size();
    view.setTool(ui::MapView::Tool::PlaceUnit);
    view.setPlacementUnit(/*Terran Marine*/ 0, /*owner*/ 0);
    clickAt(view.viewport(), QPointF(120, 90));
    SPLASH_CHECK_EQ(document.units().size(), before + 1);

    // --- 고르고 지우기 ---
    //
    // 놓은 자리와 유닛이 앉은 자리는 다르다 — 배치 상자에 맞춰 격자로
    // 끌어당기기 때문이다. 화면 좌표는 유닛이 앉은 자리에서 다시 구한다.
    view.setTool(ui::MapView::Tool::Select);
    {
        // 화면이 맵 왼쪽 위에 붙어 있으면 가운데로 옮길 수 없으므로,
        // 보이는 영역에서 화면 좌표를 직접 구한다.
        const auto & unit = document.units().back();
        const QRectF visible = view.visibleMapRect();
        clickAt(view.viewport(),
                QPointF(unit.x - visible.left(), unit.y - visible.top()));
    }
    SPLASH_CHECK_EQ(view.selectedUnits().size(), std::size_t(1));

    SPLASH_CHECK(view.deleteSelectedUnit());
    SPLASH_CHECK_EQ(document.units().size(), before);
    SPLASH_CHECK_EQ(view.selectedUnits().size(), std::size_t(0));

    // --- 놓았다 지운 뒤에도 저장되고 다시 열린다 ---
    view.setTool(ui::MapView::Tool::PlaceUnit);
    clickAt(view.viewport(), QPointF(150, 120));
    SPLASH_CHECK(document.saveAs(path.string()));

    chk::MapDocument reopened;
    SPLASH_CHECK(reopened.open(path.string()));
    SPLASH_CHECK_EQ(reopened.units().size(), document.units().size());

    // --- SCMDraft 문법으로 적은 트리거를 그대로 읽는지 ---
    //
    // 글줄은 SCMDraft 2 가 함께 주는 "Text Trigedit Syntax Help" 에 적힌
    // 형태 그대로다. 우리가 쓴 글을 우리가 다시 읽을 수 있는지도 본다.
    if (haveAssets)
    {
        const std::string script =
            "Trigger(\"Player 1\"){\n"
            "Conditions:\n"
            "\tAlways();\n"
            "\tDeaths(\"Player 1\", \"Terran Marine\", At least, 1);\n"
            "\tAccumulate(\"Player 1\", At least, 500, ore);\n"
            "Actions:\n"
            "\tCreate Unit(\"Player 1\", \"Terran Marine\", 1, \"Anywhere\");\n"
            "\tSet Resources(\"Player 1\", Add, 100, ore and gas);\n"
            "\tDisplay Text Message(Always Display, \"hi\");\n"
            "\tPreserve Trigger();\n"
            "}\n";

        chk::MapDocument scripted;
        SPLASH_CHECK(scripted.createNew(io::MapFormat::HybridScm, 0, 64, 64,
                                        io::MapArchive::DefaultTriggers::None));
        SPLASH_CHECK(scripted.applyTriggerText(script, graphics));
        SPLASH_CHECK_EQ(scripted.info().triggerCount, std::size_t(1));

        const auto written = scripted.triggerText(graphics);
        SPLASH_CHECK(written.has_value());
        if (written)
        {
            SPLASH_CHECK(written->find("Deaths(\"Player 1\", \"Terran Marine\", "
                                       "At least, 1)") != std::string::npos);
            SPLASH_CHECK(scripted.applyTriggerText(*written, graphics));
            SPLASH_CHECK_EQ(scripted.info().triggerCount, std::size_t(1));
        }

        // 인자에 쓰는 낱말도 그 문서의 Reference List 그대로여야 한다.
        // 하나라도 다르면 남이 만든 글을 못 읽는다.
        const char * const vocabulary[] = {
            // 자원 / 고치는 방식
            "Trigger(\"Player 1\"){\nConditions:\n"
            "\tAccumulate(\"Player 1\", At least, 1, ore);\n"
            "\tAccumulate(\"Player 1\", At most, 1, gas);\n"
            "\tAccumulate(\"Player 1\", Exactly, 1, ore and gas);\nActions:\n"
            "\tSet Resources(\"Player 1\", Set To, 1, ore);\n"
            "\tSet Resources(\"Player 1\", Add, 1, gas);\n"
            "\tSet Resources(\"Player 1\", Subtract, 1, ore and gas);\n}\n",

            // 상태 / 움직임
            "Trigger(\"Player 1\"){\nConditions:\n\tAlways();\nActions:\n"
            "\tSet Doodad State(\"Player 1\", \"Terran Marine\", \"Anywhere\", enabled);\n"
            "\tSet Doodad State(\"Player 1\", \"Terran Marine\", \"Anywhere\", disabled);\n"
            "\tSet Doodad State(\"Player 1\", \"Terran Marine\", \"Anywhere\", toggle);\n"
            "\tOrder(\"Player 1\", \"Terran Marine\", \"Anywhere\", \"Anywhere\", move);\n"
            "\tOrder(\"Player 1\", \"Terran Marine\", \"Anywhere\", \"Anywhere\", patrol);\n"
            "\tOrder(\"Player 1\", \"Terran Marine\", \"Anywhere\", \"Anywhere\", attack);\n}\n",

            // 점수 / 동맹 / 유닛 묶음 이름
            "Trigger(\"Player 1\"){\nConditions:\n"
            "\tScore(\"Player 1\", Total, At least, 1);\n"
            "\tScore(\"Player 1\", Kills, At least, 1);\n"
            "\tScore(\"Player 1\", Razings, At least, 1);\n"
            "\tScore(\"Player 1\", Custom, At least, 1);\n"
            "\tBring(\"Player 1\", \"Any unit\", \"Anywhere\", At least, 1);\n"
            "\tBring(\"Player 1\", \"Men\", \"Anywhere\", At least, 1);\n"
            "\tBring(\"Player 1\", \"Factories\", \"Anywhere\", At least, 1);\nActions:\n"
            "\tSet Alliance Status(\"Player 2\", Enemy);\n"
            "\tSet Alliance Status(\"Player 2\", Ally);\n"
            "\tSet Alliance Status(\"Player 2\", Allied Victory);\n"
            "\tKill Unit At Location(\"Player 1\", \"Terran Marine\", All, \"Anywhere\");\n}\n",

            // 실행 플레이어 이름들과 글자 색
            "Trigger(\"All players\"){\nConditions:\n\tAlways();\nActions:\n"
            "\tDisplay Text Message(Always Display, \"<1>a<4>b<8>c<C>d<R>e\");\n}\n"
            "Trigger(\"Current player\"){\nConditions:\n\tAlways();\nActions:\n"
            "\tPreserve Trigger();\n}\n"
            "Trigger(\"Foes\"){\nConditions:\n\tAlways();\nActions:\n"
            "\tPreserve Trigger();\n}\n"
            "Trigger(\"Allies\"){\nConditions:\n\tAlways();\nActions:\n"
            "\tPreserve Trigger();\n}\n",
        };

        for (const char * text : vocabulary)
        {
            chk::MapDocument sheet;
            SPLASH_CHECK(sheet.createNew(io::MapFormat::HybridScm, 0, 64, 64,
                                         io::MapArchive::DefaultTriggers::None));
            SPLASH_CHECK(sheet.applyTriggerText(text, graphics));
        }

        // --- 소리 선택지가 "맵에 없음" 을 제대로 말하는지 ---
        //
        // 트리거 편집기의 소리 고르개는 맵 안에 파일이 실제로 들어 있는지를
        // 꼬리표로 알려 준다. 그런데 목록을 만들 때 맵 안을 확인하지 않으면
        // inArchive 가 늘 false 로 남아 **모든** 소리에 "맵에 없음" 이 붙는다.
        // 표시가 뜻을 정반대로 말하는 셈이라, 두 쪽을 다 못박아 둔다.
        {
            const fs::path soundMapPath = workDir() / "sound-label.scm";
            const fs::path wavPath = workDir() / "probe.wav";

            {
                // 맵에 넣을 파일. 내용은 보지 않으므로 아무 바이트나 된다.
                std::ofstream wav(wavPath, std::ios::binary);
                wav << "RIFF....WAVEfmt ";
            }

            chk::MapDocument soundMap;
            SPLASH_CHECK(soundMap.createNew(io::MapFormat::HybridScm, 0, 64, 64,
                                            io::MapArchive::DefaultTriggers::None));
            SPLASH_CHECK(soundMap.addSound(wavPath.string(), "staredit\\wav\\here.wav"));
            SPLASH_CHECK(soundMap.applyTriggerText(
                "Trigger(\"Player 1\"){\n"
                "Conditions:\n\tAlways();\n"
                "Actions:\n"
                "\tPlay WAV(\"staredit\\\\wav\\\\here.wav\", 1000);\n"
                "\tPlay WAV(\"staredit\\\\wav\\\\missing.wav\", 1000);\n"
                "\tPreserve Trigger();\n}\n",
                graphics));
            SPLASH_CHECK(soundMap.saveAs(soundMapPath.string()));

            // 디스크에서 다시 열어야 MPQ 를 뒤져 확인할 수 있다.
            chk::MapDocument reopenedSounds;
            SPLASH_CHECK(reopenedSounds.open(soundMapPath.string()));

            // 맵 글자를 CP949 로 읽게 해 둔다.
            //
            // 꼬리표("맵에 없음")는 이미 UTF-8 인 우리말이라, 맵의 코드
            // 페이지로 한 번 더 옮기면 깨진다. 새 맵은 대개 ASCII 로 잡혀
            // 그 길이 안 드러나므로 여기서 일부러 CP949 로 세운다 —
            // 한국 유즈맵이 실제로 그 인코딩이다.
            reopenedSounds.setTextEncoding(io::TextEncoding::Cp949);

            const auto soundActions = reopenedSounds.triggerActions(0, graphics);
            bool sawSoundArg = false;
            bool sawPresent = false;
            bool sawMissing = false;
            for (const auto & action : soundActions)
            {
                for (const auto & arg : action.args)
                {
                    if (arg.kind != io::TriggerArgKind::Sound)
                        continue;

                    sawSoundArg = true;
                    for (const auto & choice : arg.choices)
                    {
                        const bool tagged =
                            choice.text.find("(맵에 없음)") != std::string::npos;
                        if (choice.text.find("here.wav") != std::string::npos)
                        {
                            sawPresent = true;
                            SPLASH_CHECK(!tagged);   // 넣어 둔 것에 붙으면 거짓말
                        }
                        if (choice.text.find("missing.wav") != std::string::npos)
                        {
                            sawMissing = true;
                            SPLASH_CHECK(tagged);    // 없는 것에 안 붙으면 놓친 것
                        }
                    }
                }
            }

            // 이름이 목록에 아예 없으면 위 단언이 한 번도 안 돈다. 그러면
            // 그물이 있는 척만 하는 셈이라 둘 다 봤는지 못박아 둔다.
            SPLASH_CHECK(sawSoundArg);
            SPLASH_CHECK(sawPresent);
            SPLASH_CHECK(sawMissing);
        }

        // --- EUD(메모리) 조건·동작이 편집기에 그렇게 보이는지 ---
        //
        // CHK 안에서 EUD 는 그냥 Deaths 다. 편집기가 그것을 Memory 로
        // 알아보지 못하면 첫 자리가 "플레이어" 로 보이고, 거기 든 큰 수를
        // 사람이 플레이어 번호로 고치는 순간 맵이 망가진다.
        {
            chk::MapDocument eudMap;
            SPLASH_CHECK(eudMap.createNew(io::MapFormat::HybridScm, 0, 64, 64,
                                          io::MapArchive::DefaultTriggers::None));
            SPLASH_CHECK(eudMap.addTrigger());

            io::MemoryActionSpec action;
            action.address = 0x0057F0F0; // 플레이어 1 미네랄
            action.modifier = 7;         // Set To
            action.amount = 1234;
            SPLASH_CHECK(eudMap.setActionMemory(0, 0, action));

            io::MemoryConditionSpec condition;
            condition.address = 0x0058D720;
            condition.comparison = 0;    // At least
            condition.amount = 1;
            condition.masked = true;
            condition.bitmask = 0xFF;
            SPLASH_CHECK(eudMap.setConditionMemory(0, 0, condition));

            const auto conditions = eudMap.triggerConditions(0, graphics);
            SPLASH_CHECK(!conditions.empty());
            if (!conditions.empty())
            {
                const auto & first = conditions.front();
                SPLASH_CHECK(first.memory);
                SPLASH_CHECK(first.masked);
                SPLASH_CHECK_EQ(first.typeKey, io::kMemoryMaskedType);
                SPLASH_CHECK(!first.args.empty());
                if (!first.args.empty())
                {
                    SPLASH_CHECK(first.args[0].role == io::TriggerArgRole::MemoryOffset);
                    SPLASH_CHECK_EQ(first.args[0].value,
                                    io::eud::epdFor(condition.address));
                }
                // 마스크 자리까지 보여야 한다 — 안 보이면 고칠 길이 없다.
                bool sawMask = false;
                for (const auto & arg : first.args)
                    sawMask = sawMask || arg.role == io::TriggerArgRole::MemoryBitmask;
                SPLASH_CHECK(sawMask);

                // 인자에 붙는 **글자**도 같은 자리표로 뽑아야 한다.
                //
                // 자리표만 가상 종류로 고르고 글자는 번호로 뽑으면, 생성기가
                // Deaths(플레이어·유닛·비교·수량) 자리표를 다시 만들어 글자가
                // 한 칸씩 밀린다 — 값과 이름표는 맞는데 비교 자리에 유닛
                // 이름이 뜨는 꼴이 된다. 값을 글자로 되읽어 확인한다.
                if (first.args.size() >= 3)
                {
                    SPLASH_CHECK_EQ(first.args[2].text,
                                    std::to_string(condition.amount));
                    SPLASH_CHECK(first.args[1].text.find("Marine") == std::string::npos);
                }
            }

            const auto actions = eudMap.triggerActions(0, graphics);
            SPLASH_CHECK(!actions.empty());
            if (!actions.empty())
            {
                SPLASH_CHECK(actions.front().memory);
                SPLASH_CHECK(!actions.front().masked);
                SPLASH_CHECK_EQ(actions.front().typeKey, io::kMemoryType);
            }

            // 맵이 스스로 세는 EUD 자리와, 편집기가 보는 것이 같아야 한다.
            const auto usages = eudMap.eudUsages();
            SPLASH_CHECK_EQ(usages.size(), std::size_t(2));

            // 종류 목록에 Memory 가 있어야 고를 수 있다.
            bool offersMemory = false;
            for (const auto & choice : eudMap.conditionTypes(graphics))
                offersMemory = offersMemory || choice.value == io::kMemoryType;
            SPLASH_CHECK(offersMemory);

            // 종류만 골라 만든 EUD 는 기본 자리가 채워져 있어야 하고, 그 값이
            // 손으로 넣은 것과 같은 표기여야 한다. 부호를 놓치면 같은 주소를
            // 가리키되 값이 다른 EPD 가 나와 글자가 갈린다.
            SPLASH_CHECK(eudMap.setConditionType(0, 1, io::kMemoryType));
            const auto fresh = eudMap.triggerConditions(0, graphics);
            if (fresh.size() > 1)
            {
                SPLASH_CHECK(fresh[1].memory);
                SPLASH_CHECK(!fresh[1].args.empty());
                if (!fresh[1].args.empty())
                {
                    SPLASH_CHECK_EQ(fresh[1].args[0].value,
                                    io::eud::epdFor(0x0057F0F0));
                }
            }
            SPLASH_CHECK(eudMap.removeCondition(0, 1));

            // 텍스트로 뽑았다 다시 넣어도 그대로여야 한다.
            const auto text = eudMap.triggerText(graphics);
            SPLASH_CHECK(text.has_value());
            if (text)
            {
                SPLASH_CHECK(text->find("Memory") != std::string::npos);
                SPLASH_CHECK(eudMap.applyTriggerText(*text, graphics));
                SPLASH_CHECK_EQ(eudMap.eudUsages().size(), std::size_t(2));
            }
        }
    }

    // --- 실행 취소가 화면을 흔들지 않는지 ---
    SPLASH_CHECK(document.undo());
    view.refresh();
    SPLASH_CHECK_EQ(document.units().size(), before);

    // --- 맵이 없을 때 메뉴를 눌러도 버티는지 ---
    //
    // 맵을 열기 전에 메뉴를 누르는 일은 흔하다. 대부분 "먼저 맵을 여세요"
    // 로 끝나야 하는데, 한 군데라도 빈 문서를 만지면 거기서 터진다.
    //
    // 창을 띄우는 항목이 있으면 테스트가 멈추므로, 열린 창은 주기적으로
    // 닫아 준다.
    {
        ui::MainWindow window;
        window.resize(800, 600);
        window.show();

        auto * logDock = window.findChild<QDockWidget *>(QStringLiteral("logDock"));
        SPLASH_CHECK(logDock != nullptr);
        SPLASH_CHECK(logDock->isVisible());

        QTimer closer;
        closer.setInterval(10);
        QObject::connect(&closer, &QTimer::timeout, [] {
            const auto windows = QApplication::topLevelWidgets();
            for (QWidget * widget : windows)
            {
                if (qobject_cast<ui::MainWindow *>(widget) != nullptr)
                    continue;
                if (widget->isVisible())
                    widget->close();
            }
        });
        closer.start();

        // 파일·색 고르기 창은 운영체제가 띄우는 것이라 닫기 어렵다.
        // (macOS 의 색 고르기는 모달이라 여기서 테스트가 멈춘다.)
        // 그런 항목만 빼고 누른다.
        const QStringList skip {
            QStringLiteral("새 맵"), QStringLiteral("열기"),
            QStringLiteral("다른 이름으로"), QStringLiteral("StarCraft 설치 폴더"),
            QStringLiteral("모드 자료"), QStringLiteral("종료"),
            QStringLiteral("맵을 그림으로"), QStringLiteral("쌓아 둔 사본"),
            QStringLiteral("격자 색"),
            QStringLiteral("Splash Editor 정보"),
        };

        // 어떤 항목은 누르면 메뉴를 다시 만든다(최근 파일 목록 따위).
        // 그때 지워진 항목을 붙들고 있으면 안 되므로 약한 손잡이로 든다.
        const auto pressAll = [&skip](ui::MainWindow & target) {
            QList<QPointer<QAction>> actions;
            for (QAction * action : target.findChildren<QAction *>())
                actions.append(action);

            int count = 0;
            for (const QPointer<QAction> & action : actions)
            {
                if (action.isNull())
                    continue;

                const QString text = action->text();
                if (text.isEmpty() || !action->isEnabled())
                    continue;

                bool skipThis = false;
                for (const QString & needle : skip)
                    skipThis = skipThis || text.contains(needle);
                if (skipThis)
                    continue;

                action->trigger();
                QApplication::processEvents();
                ++count;
            }
            return count;
        };

        const int pressed = pressAll(window);

        std::cout << "  맵 없이 누른 메뉴 " << pressed << "개\n";
        SPLASH_CHECK(pressed > 20);

        // 맵을 연 뒤에도 한 바퀴 — 이쪽이 더 위험하다. 문서를 실제로
        // 만지는 길이 열리기 때문이다.
        window.openPath(QString::fromStdString(path.string()));
        QApplication::processEvents();

        auto * logOutput = window.findChild<QPlainTextEdit *>(QStringLiteral("logOutput"));
        SPLASH_CHECK(logOutput != nullptr);
        SPLASH_CHECK(logOutput->toPlainText().contains(QStringLiteral("열었습니다")));

        const int pressedOpen = pressAll(window);

        closer.stop();
        std::cout << "  맵을 연 뒤 누른 메뉴 " << pressedOpen << "개\n";
        SPLASH_CHECK(pressedOpen > 20);
    }

    QSettings().clear();
    return splash::test::registry().report("화면 스모크");
}
