#pragma once

// 텍스트 트리거가 컴파일되지 않을 때 어디가 틀렸는지 찾는다.
//
// MappingCore 의 컴파일러는 줄 번호와 기대한 것까지 만들어 두고는 CHKD_ERR 로
// 버린다(라이브러리로 쓸 때 그 매크로는 아무 일도 하지 않는다). 파서를 다시
// 만들지 않고, 같은 컴파일러의 부품을 한 번 더 돌려 그 말을 받아 낸다.
//
// MappingCore 형식이 드러나므로 splash_io 안에서만 쓴다.

#include <cstddef>
#include <functional>
#include <optional>
#include <string>

struct Scenario;
namespace Sc { class Data; }

namespace splash::io {

struct TriggerTextSource
{
    const std::string & utf8;    ///< 사람이 적은 글. 줄 번호를 여기서 센다
    const std::string & encoded; ///< 맵의 코드 페이지로 옮긴 글. 컴파일러가 읽는다
    std::function<std::string(const std::string &)> decode; ///< 맵 글자를 UTF-8 로
};

/// 트리거 [begin, end) 를 바꿔 넣으려던 글이 왜 컴파일되지 않는지 말한다.
/// 맵은 건드리지 않는다. 글에서 틀린 곳을 찾지 못하면 nullopt.
///
/// expected 를 주면 트리거 개수가 그와 다른 것도 잘못으로 본다.
std::optional<std::string> diagnoseTriggerText(const TriggerTextSource & source,
                                               const Scenario & scenario,
                                               Sc::Data & scData,
                                               std::size_t begin, std::size_t end,
                                               std::optional<std::size_t> expected = {});

} // namespace splash::io
