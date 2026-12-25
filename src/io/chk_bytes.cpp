#include "io/chk_bytes.h"

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstring>
#include <map>
#include <string_view>

namespace splash::io {

namespace {

/// 게임과 알려진 에디터가 쓰는 구역 이름 (MappingCore 의 SectionName 과 같다).
constexpr std::array<std::string_view, 45> kSectionNames {
    "TYPE", "VER ", "IVER", "IVE2", "VCOD", "IOWN", "OWNR", "ERA ", "DIM ",
    "SIDE", "MTXM", "PUNI", "UPGR", "PTEC", "UNIT", "ISOM", "TILE", "DD2 ",
    "THG2", "MASK", "STR ", "UPRP", "UPUS", "MRGN", "TRIG", "MBRF", "SPRP",
    "FORC", "WAV ", "UNIS", "UPGS", "TECS", "SWNM", "COLR", "PUPx", "PTEx",
    "UNIx", "UPGx", "TECx", "STRx", "CRGB", "OSTR", "KSTR", "KTRG", "KTGP",
};

/// 구역 이름을 화면에 찍을 수 있게. 깨진 바이트는 16진수로 적는다.
std::string printableName(std::string_view name)
{
    std::string out;
    for (const char c : name)
    {
        const auto byte = static_cast<unsigned char>(c);
        if (byte >= 0x20 && byte < 0x7F)
        {
            out.push_back(c);
            continue;
        }
        char buffer[8] = {};
        std::snprintf(buffer, sizeof(buffer), "\\x%02X", byte);
        out += buffer;
    }
    return out;
}

} // namespace

std::vector<std::string> protectionTraces(const std::vector<std::uint8_t> & chk)
{
    constexpr std::size_t kHeaderSize = 8;
    constexpr std::size_t kNamesShown = 5;

    std::map<std::string, std::size_t> counts;
    std::vector<std::string> unknown; // 나온 차례대로, 겹치지 않게
    std::vector<std::string> sizeTraces;

    std::size_t position = 0;
    while (position + kHeaderSize <= chk.size())
    {
        const std::string name(reinterpret_cast<const char *>(chk.data()) + position, 4);
        std::int32_t size = 0;
        std::memcpy(&size, chk.data() + position + 4, sizeof(size));
        position += kHeaderSize;

        const bool known = std::find(kSectionNames.begin(), kSectionNames.end(),
                                     std::string_view(name)) != kSectionNames.end();
        if (++counts[name] == 1 && !known)
            unknown.push_back(name);

        if (size < 0)
        {
            sizeTraces.push_back("크기가 음수인 섹션: " + printableName(name) + " (" +
                                 std::to_string(size) + ")");
            continue;
        }

        const std::size_t remaining = chk.size() - position;
        if (static_cast<std::size_t>(size) > remaining)
        {
            sizeTraces.push_back("마지막 섹션이 파일 끝을 넘어감: " + printableName(name) +
                                 " 크기 " + std::to_string(size) + ", 남은 바이트 " +
                                 std::to_string(remaining));
            position = chk.size();
            break;
        }
        position += static_cast<std::size_t>(size);
    }
    if (position < chk.size())
        sizeTraces.push_back("마지막 섹션 뒤에 남은 바이트 " +
                             std::to_string(chk.size() - position) + "개");

    std::vector<std::string> out;

    std::string missing;
    for (const char * name : {"IOWN", "ISOM", "TILE", "SWNM"})
    {
        if (counts.count(name) == 0)
            missing += (missing.empty() ? "" : ", ") + std::string(name);
    }
    if (!missing.empty())
        out.push_back("없는 섹션: " + missing);

    if (!unknown.empty())
    {
        std::string line = "규격에 없는 섹션 이름: ";
        for (std::size_t i = 0; i < unknown.size() && i < kNamesShown; ++i)
        {
            line += (i == 0 ? "" : ", ") + printableName(unknown[i]);
            if (counts[unknown[i]] > 1)
                line += " (" + std::to_string(counts[unknown[i]]) + "번)";
        }
        if (unknown.size() > kNamesShown)
            line += " … 모두 " + std::to_string(unknown.size()) + "가지";
        out.push_back(line);
    }

    for (const char * name : {"MTXM", "STR "})
    {
        if (const auto found = counts.find(name); found != counts.end() && found->second > 1)
            out.push_back("여러 번 나오는 섹션: " + std::string(name, name[3] == ' ' ? 3 : 4) +
                          " " + std::to_string(found->second) + "번");
    }

    out.insert(out.end(), sizeTraces.begin(), sizeTraces.end());
    return out;
}

void truncateOverlongSections(std::vector<std::uint8_t> & chk)
{
    constexpr std::size_t kHeaderSize = 8;

    std::size_t position = 0;
    while (position + kHeaderSize <= chk.size())
    {
        std::int32_t size = 0;
        std::memcpy(&size, chk.data() + position + 4, sizeof(size));

        if (size < 0)
        {
            position += kHeaderSize;
            continue;
        }

        const std::size_t remaining = chk.size() - position - kHeaderSize;
        if (static_cast<std::size_t>(size) > remaining)
        {
            chk.resize(position); // 이 구역 머리말부터 버린다
            return;
        }

        position += kHeaderSize + static_cast<std::size_t>(size);
    }
}

std::vector<std::uint8_t> packStringsSharingTails(const std::vector<std::string> & strings)
{
    const std::size_t count = strings.size();
    const std::size_t headerSize = 2 + 2 * count;
    if (headerSize > 0xFFFF)
        return {};

    // 긴 것부터 담아야 짧은 꼬리가 그 안에 들어간다.
    std::vector<std::size_t> order(count);
    for (std::size_t i = 0; i < count; ++i)
        order[i] = i;
    std::sort(order.begin(), order.end(), [&](std::size_t a, std::size_t b) {
        return strings[a].size() > strings[b].size();
    });

    std::string data(1, '\0'); // 첫 NUL — 빈 자리는 모두 여기를 가리킨다
    std::vector<std::size_t> offsets(count, 0);

    for (const std::size_t index : order)
    {
        const std::string & text = strings[index];
        if (text.empty())
        {
            offsets[index] = 0; // 첫 NUL
            continue;
        }

        const std::string needle = text + '\0';
        const std::size_t found = data.find(needle);
        if (found != std::string::npos)
        {
            offsets[index] = found;
            continue;
        }

        offsets[index] = data.size();
        data += needle;
    }

    if (headerSize + data.size() > 0xFFFF)
        return {};

    std::vector<std::uint8_t> out(headerSize + data.size(), 0);
    const auto put16 = [&out](std::size_t at, std::uint16_t value) {
        out[at] = static_cast<std::uint8_t>(value & 0xFF);
        out[at + 1] = static_cast<std::uint8_t>(value >> 8);
    };

    put16(0, static_cast<std::uint16_t>(count));
    for (std::size_t i = 0; i < count; ++i)
        put16(2 + 2 * i, static_cast<std::uint16_t>(headerSize + offsets[i]));

    std::memcpy(out.data() + headerSize, data.data(), data.size());
    return out;
}

} // namespace splash::io
