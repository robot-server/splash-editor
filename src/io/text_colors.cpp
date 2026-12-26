#include "io/text_colors.h"

namespace splash::io {
namespace {

/// 맵 찾기 화면의 코드와 색. 0x09(탭)·0x0A·0x0D(줄바꿈)처럼 글자를 흘리는 제어 문자는
/// 여기에 넣지 않는다 — 편집기가 글자 그대로 다루기 때문이다.
///
/// 값은 2026-09-28에 StarCraft: Remastered 맵 찾기 화면의 시나리오
/// 이름란에서 실측했다(`docs/tools/editors.md`의 "실측한 색 코드" 참고).
/// 어둡거나 배경과 구분이 안 돼 실측하지 못한 코드는 아예 넣지 않았다 —
/// `findTextControlCode`가 그런 코드는 nullptr을 돌려준다.
const std::vector<TextControlCode> kMapListCodes {
    { 0x01, "이전 색으로",   false,   0,   0,   0 },
    { 0x02, "기본색(흰색)",  true,  240, 240, 240 },
    { 0x03, "초록",          true,   66, 182,  53 },
    { 0x04, "연두",          true,  170, 249, 115 },
    { 0x05, "회색",          true,  130, 130, 130 },
    { 0x06, "흰색",          true,  240, 240, 240 },
    { 0x07, "빨강",          true,  238,   0,   8 },
    { 0x0E, "회색",          true,  130, 130, 130 },
    { 0x11, "노랑",          true,  225, 210,  67 },
    { 0x12, "오른쪽 정렬",   false,   0,   0,   0 },
    { 0x13, "가운데 정렬",   false,   0,   0,   0 },
    { 0x14, "숨김",          false,   0,   0,   0 },
};

/// 게임 안의 코드와 색. 0x07 이 초록인 것은 2026-12-26에 게임에서 확인했다.
/// 나머지는 Chkdraft `string_guide.cpp` 의 표를 따랐고(0x07 이 그 표와
/// 맞았다) 하나씩 대조하지는 않았다.
const std::vector<TextControlCode> kInGameCodes {
    { 0x01, "이전 색으로",         false,   0,   0,   0 },
    { 0x02, "기본색(하늘색)",      true,  184, 184, 232 },
    { 0x03, "노랑",                true,  220, 220,  60 },
    { 0x04, "흰색",                true,  255, 255, 255 },
    { 0x05, "회색",                true,  132, 116, 116 },
    { 0x06, "빨강",                true,  200,  24,  24 },
    { 0x07, "초록",                true,   16, 252,  24 },
    { 0x08, "밝은 빨강 (1번)",     true,  244,   4,   4 },
    { 0x0B, "숨김",                false,   0,   0,   0 },
    { 0x0C, "뒤 글자 지움",        false,   0,   0,   0 },
    { 0x0E, "파랑 (2번)",          true,   12,  72, 204 },
    { 0x0F, "청록 (3번)",          true,   44, 180, 148 },
    { 0x10, "보라 (4번)",          true,  132,  64, 156 },
    { 0x11, "주황 (5번)",          true,  248, 140,  20 },
    { 0x12, "오른쪽 정렬",         false,   0,   0,   0 },
    { 0x13, "가운데 정렬",         false,   0,   0,   0 },
    { 0x14, "숨김",                false,   0,   0,   0 },
    { 0x15, "갈색 (6번)",          true,  112,  48,  20 },
    { 0x16, "흰색 (7번)",          true,  204, 224, 208 },
    { 0x17, "밝은 노랑 (8번)",     true,  252, 252,  56 },
    { 0x18, "짙은 초록 (9번)",     true,    8, 128,   8 },
    { 0x19, "연노랑 (10번)",       true,  252, 252, 124 },
    { 0x1A, "하늘색",              true,  184, 184, 232 },
    { 0x1B, "연분홍 (11번)",       true,  236, 196, 176 },
    { 0x1C, "짙은 하늘색 (12번)",  true,   64, 104, 212 },
    { 0x1D, "회녹색",              true,  116, 164, 124 },
    { 0x1E, "회청색",              true,  144, 144, 184 },
    { 0x1F, "옥색",                true,    0, 228, 252 },
};

} // namespace

const std::vector<TextControlCode> & textControlCodes(TextScreen screen)
{
    return screen == TextScreen::MapList ? kMapListCodes : kInGameCodes;
}

const TextControlCode * findTextControlCode(std::uint8_t code, TextScreen screen)
{
    for (const auto & entry : textControlCodes(screen))
    {
        if (entry.code == code)
            return &entry;
    }
    return nullptr;
}

} // namespace splash::io
