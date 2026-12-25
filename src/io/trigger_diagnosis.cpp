#include "io/trigger_diagnosis.h"

#include "mapping_core/sc.h"
#include "mapping_core/scenario.h"
#include "mapping_core/text_trig_compiler.h"

#include <algorithm>
#include <sstream>
#include <vector>

namespace splash::io {

namespace {

/// 컴파일러는 줄을 세기 전에 글을 다듬는다. 문자열은 통째로 빼 두므로 그 안의
/// 줄바꿈은 세지 않고, CRLF 는 하나로 센다. 컴파일러가 말하는 줄 번호를 원문의
/// 줄로 되돌린다.
struct SourceLine
{
    std::size_t number = 1;
    std::string text;
};

SourceLine sourceLineAt(const std::string & text, std::size_t compilerLine)
{
    SourceLine out;
    std::size_t counted = 1;
    std::size_t lineBegin = 0;
    std::size_t at = 0;

    const auto isBreak = [](char c) {
        return c == '\n' || c == '\r' || c == '\v' || c == '\f';
    };
    const auto takeBreak = [&] {
        if (text[at] == '\r' && at + 1 < text.size() && text[at + 1] == '\n')
            ++at;
        ++at;
        ++out.number;
        lineBegin = at;
    };

    while (at < text.size() && counted < compilerLine)
    {
        if (isBreak(text[at]))
        {
            takeBreak();
            ++counted;
        }
        else if (text[at] == '/' && at + 1 < text.size() && text[at + 1] == '/')
        {
            while (at < text.size() && !isBreak(text[at]))
                ++at;
        }
        else if (text[at] == '"')
        {
            const std::size_t close = findStringEnd(text, at + 1);
            if (close == std::string::npos)
                break;
            while (at < close)
            {
                if (isBreak(text[at]))
                    takeBreak();
                else
                    ++at;
            }
            at = close + 1;
        }
        else
        {
            ++at;
        }
    }

    std::size_t lineEnd = lineBegin;
    while (lineEnd < text.size() && !isBreak(text[lineEnd]))
        ++lineEnd;
    out.text = text.substr(lineBegin, lineEnd - lineBegin);
    out.text.erase(0, std::min(out.text.find_first_not_of(" \t"), out.text.size()));
    return out;
}

/// 틀린 인자 하나.
struct BadArgument
{
    enum class Kind { Player, Location, Unit, Switch, Other };
    Kind kind = Kind::Other;
    std::string text; ///< 따옴표를 뗀, 맵 글자 그대로의 인자
};

BadArgument::Kind kindOf(Chk::Condition::ArgType type)
{
    using Type = Chk::Condition::ArgType;
    switch (type)
    {
        case Type::Player:   return BadArgument::Kind::Player;
        case Type::Location: return BadArgument::Kind::Location;
        case Type::Unit:     return BadArgument::Kind::Unit;
        case Type::Switch:   return BadArgument::Kind::Switch;
        default:             return BadArgument::Kind::Other;
    }
}

BadArgument::Kind kindOf(Chk::Action::ArgType type)
{
    using Type = Chk::Action::ArgType;
    switch (type)
    {
        case Type::Player:   return BadArgument::Kind::Player;
        case Type::Location: return BadArgument::Kind::Location;
        case Type::Unit:     return BadArgument::Kind::Unit;
        case Type::Switch:   return BadArgument::Kind::Switch;
        default:             return BadArgument::Kind::Other;
    }
}

class DiagnosingCompiler : public TextTrigCompiler
{
public:
    DiagnosingCompiler() : TextTrigCompiler(false, 0) {}

    std::optional<std::string> diagnose(const TriggerTextSource & source,
                                        const Scenario & scenario, Sc::Data & scData,
                                        std::size_t begin, std::size_t end,
                                        std::optional<std::size_t> expected)
    {
        if (!loadCompiler(scenario, scData, begin, end))
            return std::nullopt;

        std::string text = source.encoded;
        std::stringstream error;
        if (!cleanText(text, strings_, error))
            return "따옴표가 닫히지 않은 문자열이 있습니다.";

        std::vector<Chk::Trigger> triggers;
        if (parseTriggers(text, strings_, triggers, error))
        {
            if (expected && triggers.size() != *expected)
                return "트리거 " + std::to_string(*expected) + "개가 있어야 하는데 " +
                       std::to_string(triggers.size()) + "개가 있습니다.";
            return std::nullopt;
        }

        // 컴파일러의 말은 "Line: 9\n\nExpected: ..." 꼴이다.
        std::string label;
        std::size_t line = 0;
        if (!(error >> label >> line) || label != "Line:" || line == 0)
            return "컴파일러의 말: " + error.str();
        std::string reason;
        std::getline(error >> std::ws, reason);

        const SourceLine where = sourceLineAt(source.utf8, line);
        std::string out = std::to_string(where.number) + "번째 줄: ";
        if (const auto bad = findBadArgument(text, line))
            out += describe(*bad, source, scenario);
        else
            out += "읽을 수 없습니다 (" + reason + ")";
        out += "\n  " + where.text;
        return out;
    }

private:
    /// 그 줄의 조건·동작을 앞에서부터 다시 읽어, 처음으로 막히는 인자를 찾는다.
    /// 여러 줄에 걸친 문장처럼 자리를 확신할 수 없으면 nullopt.
    std::optional<BadArgument> findBadArgument(std::string & text, std::size_t line)
    {
        std::size_t at = 0;
        for (std::size_t i = 1; i < line; ++i)
        {
            at = text.find('\n', at);
            if (at == std::string::npos)
                return std::nullopt;
            ++at;
        }
        const std::size_t lineEnd = std::min(text.find('\n', at), text.size());

        // 다듬은 글에서 문자열은 빈 따옴표 한 쌍이다. 앞의 쌍을 세면 이 줄의 첫
        // 문자열이 몇 번째인지 나온다.
        std::size_t nextString =
            std::size_t(std::count(text.begin(), text.begin() + std::ptrdiff_t(at), '"')) / 2;

        while (at < lineEnd)
        {
            const std::size_t open = text.find('(', at);
            const std::size_t close = text.find(')', at);
            if (open == std::string::npos || close == std::string::npos ||
                open > close || close > lineEnd)
                return std::nullopt;

            // 문장 앞의 "ACTIONS:" 나 꺼 둔 줄의 ';' 를 건너뛴다.
            std::size_t name = at;
            for (std::size_t i = at; i < open; ++i)
            {
                if (text[i] == ':' || text[i] == ';' || text[i] == '}')
                    name = i + 1;
            }

            bool understood = false;
            if (auto bad = checkStatement(text, name, open, close, nextString, understood))
                return bad;
            if (!understood)
                return std::nullopt;
            at = close + 1;
        }
        return std::nullopt;
    }

    std::optional<BadArgument> checkStatement(std::string & text, std::size_t name,
                                              std::size_t open, std::size_t close,
                                              std::size_t & nextString, bool & understood)
    {
        const bool header = text.compare(name, open - name, "TRIGGER") == 0;

        // 조건인지 동작인지는 마지막으로 나온 머리말이 정한다. 문자열을 빼 둔
        // 글이라 이름이 겹칠 일이 없다.
        const auto lastBefore = [&](const char * word) {
            const std::size_t found = text.rfind(word, name);
            return found == std::string::npos ? std::ptrdiff_t(-1) : std::ptrdiff_t(found);
        };
        const bool isAction = lastBefore("ACTIONS") > lastBefore("CONDITIONS");

        Chk::Condition::VirtualType conditionType {};
        Chk::Action::VirtualType actionType {};
        u8 flags = 0;
        u16 maskFlag = 0;
        understood = header ||
                     (isAction ? parseAction(text, name, open, actionType, flags, maskFlag)
                               : parseCondition(text, name, open, conditionType, flags, maskFlag));
        if (!understood)
            return std::nullopt;

        Chk::Trigger trigger {};
        Chk::Condition condition {};
        Chk::Action action {};
        std::size_t begin = open + 1;
        for (std::size_t index = 0; begin < close; ++index)
        {
            const std::size_t end = std::min(text.find(',', begin), close);
            const std::size_t stringIndex = nextString;
            std::size_t cursor = nextString;
            std::stringstream ignored;

            bool ok = false;
            auto kind = BadArgument::Kind::Player;
            if (header)
            {
                ok = parseExecutingPlayer(text, strings_, cursor, trigger, begin, end);
            }
            else if (isAction)
            {
                const auto & argument = Chk::Action::getTextArg(actionType, index);
                if (argument.type == Chk::Action::ArgType::NoType)
                    return std::nullopt; // 이름이 아니라 개수가 틀렸다
                kind = kindOf(argument.type);
                ok = parseActionArg(text, strings_, cursor, action, begin, end, argument,
                                    ignored, 0, 0).has_value();
            }
            else
            {
                const auto & argument = Chk::Condition::getTextArg(conditionType, index);
                if (argument.type == Chk::Condition::ArgType::NoType)
                    return std::nullopt;
                kind = kindOf(argument.type);
                ok = parseConditionArg(text, strings_, cursor, condition, begin, end, argument,
                                       ignored).has_value();
            }

            const bool quoted = text[begin] == '"';
            if (!ok)
            {
                BadArgument bad;
                bad.kind = kind;
                bad.text = quoted && stringIndex < strings_.size()
                               ? std::string(strings_[stringIndex])
                               : text.substr(begin, end - begin);
                return bad;
            }
            if (quoted)
                ++nextString;
            begin = end + 1;
        }
        return std::nullopt;
    }

    static std::string describe(const BadArgument & bad, const TriggerTextSource & source,
                                const Scenario & scenario)
    {
        const std::string name = quote(bad.text, source);
        switch (bad.kind)
        {
            case BadArgument::Kind::Player:
                return "플레이어·세력 이름 " + name + " 을(를) 이 맵에서 찾지 못했습니다. " +
                       forceNames(source, scenario);
            case BadArgument::Kind::Location:
                return "로케이션 이름 " + name + " 을(를) 이 맵에서 찾지 못했습니다.";
            case BadArgument::Kind::Unit:
                return "유닛 이름 " + name + " 을(를) 알 수 없습니다.";
            case BadArgument::Kind::Switch:
                return "스위치 이름 " + name + " 을(를) 이 맵에서 찾지 못했습니다.";
            case BadArgument::Kind::Other: break;
        }
        return "인자 " + name + " 을(를) 읽을 수 없습니다.";
    }

    /// 트리거 글에 적는 꼴 그대로. 색 제어 문자가 섞인 이름도 눈에 보인다.
    static std::string quote(const std::string & raw, const TriggerTextSource & source)
    {
        EscString escaped;
        convertStr(RawString(raw), escaped);
        return "\"" + source.decode(escaped) + "\"";
    }

    static std::string forceNames(const TriggerTextSource & source, const Scenario & scenario)
    {
        std::string names;
        for (u32 i = 0; i < Chk::TotalForces; ++i)
        {
            // 컴파일러가 이름표를 만드는 차례와 같다: 게임 쪽 이름이 먼저다.
            auto name = scenario.getForceName<RawString>(Chk::Force(i), Chk::Scope::Game);
            if (!name)
                name = scenario.getForceName<RawString>(Chk::Force(i), Chk::Scope::Editor);
            // 이름을 빈칸으로 둔 세력은 보여 줘도 도움이 되지 않는다.
            if (name && name->find_first_not_of(' ') != std::string::npos)
                names += (names.empty() ? "" : ", ") + quote(*name, source);
        }
        return names.empty() ? "이 맵의 세력에는 이름이 없습니다."
                             : "이 맵의 세력 이름: " + names;
    }

    std::vector<RawString> strings_;
};

} // namespace

std::optional<std::string> diagnoseTriggerText(const TriggerTextSource & source,
                                               const Scenario & scenario, Sc::Data & scData,
                                               std::size_t begin, std::size_t end,
                                               std::optional<std::size_t> expected)
{
    return DiagnosingCompiler().diagnose(source, scenario, scData, begin, end, expected);
}

} // namespace splash::io
