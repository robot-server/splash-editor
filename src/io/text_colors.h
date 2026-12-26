#pragma once

// StarCraft 문자열의 색·정렬 제어 문자.
//
// 맵 문자열은 0x01~0x1F 의 제어 문자로 뒤따르는 글자의 색을 바꾼다.
// 같은 코드라도 화면마다 색이 다르다 — 게임 안에서 초록인 0x07 이 맵 찾기
// 화면의 시나리오 이름에서는 빨강이다. 그래서 표를 화면마다 따로 둔다.
// 색은 보여 주는 데만 쓰고, 저장되는 바이트는 언제나 원래 코드다.

#include <cstdint>
#include <string>
#include <vector>

namespace splash::io {

/// 제어 문자 하나가 하는 일.
struct TextControlCode
{
    std::uint8_t code = 0;
    std::string name;      ///< 사람이 읽는 이름
    bool isColor = false;  ///< 색을 바꾸는 코드인지
    std::uint8_t red = 0;
    std::uint8_t green = 0;
    std::uint8_t blue = 0;
};

/// 글자가 보이는 화면.
enum class TextScreen
{
    InGame,  ///< 게임 안 (Display Text Message · 유닛 이름 · 임무 목표)
    MapList, ///< 맵 찾기 화면의 시나리오 이름
};

/// 그 화면에서 쓸 수 있는 제어 문자 목록.
const std::vector<TextControlCode> & textControlCodes(TextScreen screen);

/// 그 코드의 뜻. 모르는 코드면 nullptr.
const TextControlCode * findTextControlCode(std::uint8_t code, TextScreen screen);

} // namespace splash::io
