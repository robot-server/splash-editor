#include "io/chk_bytes.h"
#include "io/map_archive.h"

#include "io/eud.h"

#include "io/game_graphics.h"
#include "io/trigger_diagnosis.h"

// MappingCore 헤더는 이 번역 단위 안에만 존재한다.
#include "cross_cut/logger.h"
#include "mapping_core/map_file.h"
#include "mapping_core/sc.h"
#include "mapping_core/text_trig_compiler.h"
#include "mapping_core/text_trig_generator.h"

#include <algorithm>
#include <cctype>
#include <cstring>
#include <exception>
#include <filesystem>
#include <iostream>
#include <fstream>
#include <iterator>
#include <sstream>
#include <string_view>

// MappingCore 의 여러 번역 단위가 `extern Logger logger` 로 참조하는 전역.
// Chkdraft 본체에서는 main.cpp 가 정의한다. 라이브러리로 쓰는 쪽에서는
// 우리가 제공해야 링크가 된다.
//
// stderr 로 보내는 이유: MappingCore 는 보호된 맵 등을 만나면 진단을 쏟아낸다.
// 그게 stdout 으로 가면 CLI 출력과 뒤섞여 스크립트가 파싱할 수 없게 된다.
Logger logger(std::cerr, LogLevel::Error);

namespace splash::io {

namespace {

/// ISOM 브러시가 계산한 타일을 실제 맵에 옮겨 적는 캐시.
///
/// Chk::IsomCache 의 setTileValue 는 기본 구현이 비어 있다 — 어디에 쓸지는
/// 쓰는 쪽이 정하라는 뜻이다. 이것을 구현하지 않으면 브러시가 계산만 하고
/// 맵은 그대로다.
struct ScenarioIsomCache : Chk::IsomCache
{
    Scenario & scenario;

    ScenarioIsomCache(Scenario & scenario, Sc::Terrain::Tileset tileset,
                      std::size_t tileWidth, std::size_t tileHeight,
                      const Sc::Terrain::Tiles & tiles)
        : Chk::IsomCache{tileset, tileWidth, tileHeight, tiles}, scenario(scenario) {}

    void setTileValue(std::size_t tileX, std::size_t tileY, std::uint16_t tileValue) final
    {
        // 에디터용(TILE)과 게임용(MTXM)을 함께 쓴다. 둘이 어긋나면 화면과
        // 게임이 달라진다.
        scenario.setTile(tileX, tileY, tileValue, Chk::Scope::Both);
    }
};

/// MPQ 안에서 시나리오가 저장되는 고정 경로.
constexpr const char * kScenarioChkPath = "staredit\\scenario.chk";

bool hasChkExtension(const std::string & filePath)
{
    const std::filesystem::path path(filePath);
    std::string ext = path.extension().string();
    for (char & c : ext)
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return ext == ".chk";
}

/// 업그레이드 종류 이름. sc.h 의 열거값을 사람이 읽게 띄어 쓴 것이다.
const std::array<const char *, 61> kUpgradeNames {
    "Terran Infantry Armor",
    "Terran Vehicle Plating",
    "Terran Ship Plating",
    "Zerg Carapace",
    "Zerg Flyer Carapace",
    "Protoss Armor",
    "Protoss Plating",
    "Terran Infantry Weapons",
    "Terran Vehicle Weapons",
    "Terran Ship Weapons",
    "Zerg Melee Attacks",
    "Zerg Missile Attacks",
    "Zerg Flyer Attacks",
    "Protoss Ground Weapons",
    "Protoss Air Weapons",
    "Protoss Plasma Shields",
    "U238 Shells",
    "Ion Thrusters",
    "Burst Lasers Unused",
    "Titan Reactor",
    "Ocular Implants",
    "Moebius Reactor",
    "Apollo Reactor",
    "Colossus Reactor",
    "Ventral Sacs",
    "Antennae",
    "Pneumatized Carapace",
    "Metabolic Boost",
    "Adrenal Glands",
    "Muscular Augments",
    "Grooved Spines",
    "Gamete Meiosis",
    "Metasynaptic Node",
    "Singularity Charge",
    "Leg Enhancements",
    "Scarab Damage",
    "Reaver Capacity",
    "Gravitic Drive",
    "Sensor Array",
    "Gravitic Boosters",
    "Khaydarin Amulet",
    "Apial Sensors",
    "Gravitic Thrusters",
    "Carrier Capacity",
    "Khaydarin Core",
    "UnusedUpgrade 45",
    "UnusedUpgrade 46",
    "Argus Jewel",
    "UnusedUpgrade 48",
    "Argus Talisman",
    "UnusedUpgrade 50",
    "Caduceus Reactor",
    "Chitinous Plating",
    "Anabolic Synthesis",
    "Charon Booster",
    "UnusedUpgrade 55",
    "UnusedUpgrade 56",
    "UnusedUpgrade 57",
    "UnusedUpgrade 58",
    "UnusedUpgrade 59",
    "SpecialUpgrade 60"
};

/// 기술 종류 이름. sc.h 의 열거값을 사람이 읽게 띄어 쓴 것이다.
const std::array<const char *, 44> kTechNames {
    "Stim Packs",
    "Lockdown",
    "EMPShockwave",
    "Spider Mines",
    "Scanner Sweep",
    "Tank Siege Mode",
    "Defensive Matrix",
    "Irradiate",
    "Yamato Gun",
    "Cloaking Field",
    "Personnel Cloaking",
    "Burrowing",
    "Infestation",
    "Spawn Broodlings",
    "Dark Swarm",
    "Plague",
    "Consume",
    "Ensnare",
    "Parasite",
    "Psionic Storm",
    "Hallucination",
    "Recall",
    "Stasis Field",
    "Archon Warp",
    "Restoration",
    "Disruption Web",
    "UnusedTech 26",
    "Mind Control",
    "Dark Archon Meld",
    "Feedback",
    "Optical Flare",
    "Maelstrom",
    "Lurker Aspect",
    "UnusedTech 33",
    "Healing",
    "UnusedTech 35",
    "UnusedTech 36",
    "UnusedTech 37",
    "UnusedTech 38",
    "UnusedTech 39",
    "UnusedTech 40",
    "UnusedTech 41",
    "UnusedTech 42",
    "UnusedTech 43"
};

} // namespace

std::string unitTypeName(std::uint16_t type)
{
    const auto & names = Sc::Unit::defaultDisplayNames;
    if (type < names.size())
        return names[type];

    return "Unit " + std::to_string(type);
}

std::string upgradeTypeName(std::uint16_t type)
{
    if (type < kUpgradeNames.size())
        return kUpgradeNames[type];
    return "Upgrade " + std::to_string(type);
}

std::size_t upgradeTypeCount() { return kUpgradeNames.size(); }

std::string techTypeName(std::uint16_t type)
{
    if (type < kTechNames.size())
        return kTechNames[type];
    return "Tech " + std::to_string(type);
}

std::size_t techTypeCount() { return kTechNames.size(); }

IsomDiamondCentre isomDiamondCentre(int pixelX, int pixelY, int brushSize)
{
    IsomDiamondCentre out;
    if (pixelX < 0 || pixelY < 0)
        return out;

    // MappingCore 가 쓰는 것과 같은 변환이다. 마름모 (x, y) 의 오른쪽
    // 아래 사각형이 ISOM 격자 (x, y) 이고, 격자 한 칸은 가로 두 타일·
    // 세로 한 타일이다. 그래서 마름모 한가운데는 (x*2, y) 타일 모서리가 된다.
    const auto diamond = Chk::IsomDiamond::fromMapCoordinates(
        static_cast<std::size_t>(pixelX), static_cast<std::size_t>(pixelY));

    out.x = static_cast<int>(diamond.x) * 2 * kTilePixels;
    out.y = static_cast<int>(diamond.y) * kTilePixels;

    // 마름모 하나는 가로 네 타일·세로 두 타일을 덮는다.
    const int size = std::max(1, brushSize);
    out.halfWidth = 2 * kTilePixels * size;
    out.halfHeight = kTilePixels * size;
    return out;
}

std::optional<std::vector<std::uint8_t>> readScenarioChk(const std::string & filePath)
{
    std::error_code ec;
    if (filePath.empty() || !std::filesystem::exists(filePath, ec))
        return std::nullopt;

    // 확장자가 .chk 면 MPQ 컨테이너가 아니라 시나리오 그 자체다.
    if (hasChkExtension(filePath))
    {
        std::ifstream in(filePath, std::ios::binary);
        if (!in)
            return std::nullopt;
        return std::vector<std::uint8_t>(
            std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
    }

    try
    {
        MpqFile mpq;
        if (!mpq.open(filePath, /*readOnly*/ true, /*createIfNotFound*/ false))
            return std::nullopt;

        auto chk = mpq.getFile(kScenarioChkPath);

        // 로케일로 숨긴 보호. 같은 이름을 로케일만 달리해 두 번 넣고,
        // 중립 로케일 쪽에는 빈 파일을 놓는다. 게임과 euddraft 는 로케일을
        // 훑어 진짜를 찾지만, 여기서 중립 쪽을 그대로 받으면 0바이트를
        // 시나리오로 착각한다. MpqFile::getFile 은 **열기에 실패했을 때만**
        // 다른 로케일을 보므로 (빈 파일은 열기에 성공한다) 여기서 더 본다.
        if (!chk || chk->empty())
        {
            const std::uint32_t previousLocale = mpq.getLocale();
            for (const std::uint32_t locale : mpq.getLocales(kScenarioChkPath))
            {
                mpq.setLocale(locale);
                if (auto alternate = mpq.getFile(kScenarioChkPath, /*tryLocales*/ false);
                    alternate && !alternate->empty())
                {
                    chk = std::move(alternate);
                    break;
                }
            }
            mpq.setLocale(previousLocale);
        }

        mpq.close();
        return chk;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

/// Scenario::write 가 만든 CHK 에서 STR 섹션 끝에 strTailData 를 되살린다.
///
/// MappingCore 는 STR 을 읽을 때 정규 문자열 데이터 뒤에 남은 바이트를
/// strTailData 로 보존하지만(syncBytesToStrings), 쓸 때는 그것을 붙이지 않는다
/// (syncStringsToBytes). 그래서 저장할 때마다 그 바이트가 사라진다.
/// 맵 보호나 서명에 쓰이는 경우가 있어 "모르는 바이트는 보존한다" 원칙상
/// 되돌려 놓아야 한다.
///
/// 실패하면 원본을 그대로 두고 false 를 돌려준다 — 불확실하면 건드리지 않는다.
bool restoreStrTailData(std::string & chkBytes, const std::vector<u8> & tail)
{
    if (tail.empty())
        return true;

    constexpr std::size_t kHeaderSize = 8; // 이름 4 + 크기 4
    constexpr std::size_t kMaxSectionSize = 65535;

    // 같은 섹션이 여러 번 나오면 뒤엣것이 이긴다. 마지막 STR 을 찾는다.
    std::size_t target = std::string::npos;
    std::int32_t targetSize = 0;

    std::size_t off = 0;
    while (off + kHeaderSize <= chkBytes.size())
    {
        std::int32_t size = 0;
        std::memcpy(&size, chkBytes.data() + off + 4, sizeof(size));

        if (std::memcmp(chkBytes.data() + off, "STR ", 4) == 0 && size >= 0)
        {
            target = off;
            targetSize = size;
        }

        if (size < 0) // 음수 크기는 앞선 섹션을 되감는다. 여기서는 다루지 않는다.
            return false;

        off += kHeaderSize + static_cast<std::size_t>(size);
    }

    if (target == std::string::npos)
        return false;

    const std::size_t bodyEnd =
        target + kHeaderSize + static_cast<std::size_t>(targetSize);
    if (bodyEnd > chkBytes.size())
        return false;

    const std::size_t newSize = static_cast<std::size_t>(targetSize) + tail.size();
    if (newSize > kMaxSectionSize)
        return false; // 규격을 깨느니 tail 을 포기한다

    chkBytes.insert(bodyEnd, reinterpret_cast<const char *>(tail.data()), tail.size());

    const std::int32_t written = static_cast<std::int32_t>(newSize);
    std::memcpy(&chkBytes[target + 4], &written, sizeof(written));
    return true;
}

struct MapArchive::Impl
{
    // MapFile 은 복사도 이동도 되지 않는다(Scenario 가 대입 연산자를 지운다).
    // 새 맵으로 통째로 교체하려면 포인터로 들고 있어야 한다.
    std::unique_ptr<MapFile> mapFile;
    std::string sourcePath;

    // MappingCore 는 편집을 액션 단위로 기록하는데, 우리 편집 하나가 그쪽
    // 액션 여러 개로 나뉘는 경우가 있다(좌표 변경은 삭제+삽입으로 만든다).
    // 되돌릴 때 한 번만 되돌리면 절반만 취소되므로, 연산마다 몇 액션을
    // 만들었는지 쌓아 두고 그만큼 되돌린다.
    std::vector<int> undoSteps;
    std::vector<int> redoSteps;

    // 맵 안에 넣고 뺄 파일들. 저장은 원본 MPQ 를 복사한 뒤 CHK 만
    // 갈아 끼우므로, 소리처럼 시나리오 밖에 있는 파일은 저장할 때 함께
    // 손봐야 원본을 잃지 않는다.
    std::vector<std::pair<std::string, std::vector<std::uint8_t>>> pendingFileAdds;
    std::vector<std::string> pendingFileRemovals;

    // 보호된 맵은 MPQ 자체도 조작되어 덮어쓸 수 없다. 보호를 풀면 원본을
    // 베끼지 않고 새 MPQ 를 만들어 쓴다.
    bool rebuildArchive = false;
    mutable std::string saveWarning;

    // 맵 문자열이 쓰는 코드 페이지. 열 때 가려내고, 저장할 때 그대로
    // 되돌린다 — 다른 인코딩으로 쓰면 게임에서 글자가 깨진다.
    TextEncoding encoding = TextEncoding::Ascii;

    /// 맵에서 꺼낸 바이트를 UTF-8 로.
    std::string decode(const std::string & raw) const { return decodeText(raw, encoding); }

    /// UTF-8 을 맵에 넣을 바이트로.
    std::string encode(const std::string & utf8) const { return encodeText(utf8, encoding); }

    bool isOpen() const { return mapFile != nullptr; }

    /// 트리거 글이 컴파일되지 않았을 때 돌려줄 실패. 어디가 틀렸는지 함께 적는다.
    Result triggerTextFailure(const std::string & text, Sc::Data & scData,
                              std::size_t begin, std::size_t end,
                              std::optional<std::size_t> expected = {}) const
    {
        const std::string encoded = encode(text);
        const TriggerTextSource source {
            text, encoded, [this](const std::string & raw) { return decode(raw); }};
        const auto why = diagnoseTriggerText(source, *mapFile, scData, begin, end, expected);
        return Result::failure(
            why ? "트리거 문법에 오류가 있습니다.\n" + *why
                : "트리거 글은 읽었지만 맵에 넣지 못했습니다 (문자열 칸이 가득 찼을 수 있습니다).");
    }
};

MapArchive::MapArchive() : impl_(std::make_unique<Impl>()) {}
MapArchive::~MapArchive() = default;
MapArchive::MapArchive(MapArchive &&) noexcept = default;
MapArchive & MapArchive::operator=(MapArchive &&) noexcept = default;

namespace {

/// 문자열이 한 구역에 그대로는 들어가지 않는지.
bool stringsOverflowSection(const MapFile & map)
{
    std::size_t characters = 1; // 첫 NUL

    // getCapacity 는 0 번 자리까지 센다. 구역에 적는 개수는 그것을 뺀 값이다.
    const std::size_t capacity = map.getCapacity();
    const std::size_t count = capacity > 0 ? capacity - 1 : 0;

    for (std::size_t id = 1; id <= count; ++id)
    {
        if (auto text = map.getString<RawString>(id))
            characters += text->size() + 1;
    }
    return 2 + 2 * count + characters > 0xFFFF;
}

/// 구역을 하나씩 쓰되 STR 만 꼬리를 겹쳐 담은 것으로 바꿔 넣는다.
void writeWithPackedStrings(MapFile & map, std::ostream & out)
{
    // 자리 번호는 1 부터 세고, getCapacity 는 0 번 자리까지 센다. 구역에
    // 적는 개수는 그것을 뺀 값이다 — 그러지 않으면 저장할 때마다 빈 칸이
    // 하나씩 불어난다.
    const std::size_t capacity = map.getCapacity();
    const std::size_t count = capacity > 0 ? capacity - 1 : 0;
    std::vector<std::string> strings(count);
    for (std::size_t id = 1; id <= count; ++id)
    {
        if (auto text = map.getString<RawString>(id))
            strings[id - 1] = *text;
    }

    const std::vector<std::uint8_t> packed = packStringsSharingTails(strings);

    for (const auto & section : map.read.saveSections)
    {
        if (section.sectionName == Chk::SectionName::STR && !packed.empty())
        {
            const Chk::SectionSize size = Chk::SectionSize(packed.size());
            out.write(reinterpret_cast<const char *>(&section.sectionName),
                      sizeof(section.sectionName));
            out.write(reinterpret_cast<const char *>(&size), sizeof(size));
            out.write(reinterpret_cast<const char *>(packed.data()),
                      static_cast<std::streamsize>(packed.size()));
            continue;
        }

        map.Scenario::writeSection(out, section, true);
    }

    if (map.read.tailLength > 0)
    {
        out.write(reinterpret_cast<const char *>(&map.read.tailData[0]),
                  std::streamsize(map.read.tailLength < 8 ? map.read.tailLength : 7));
    }
}

/// 그 맵의 시나리오에 끝을 넘어가는 구역이 있는지.
///
/// MappingCore 는 구역 머리말의 길이 칸을 그대로 믿고 자리를 잡는다. 1.8GB
/// 라고 적어 둔 구역이 있으면 열기만 해도 그만큼을 쓴다. 그런 맵은 우리가
/// 손질한 시나리오로 직접 읽는다.
bool hasOverlongSection(const std::string & filePath)
{
    try
    {
        MpqFile mpq;
        if (!mpq.open(filePath, /*readOnly*/ true, /*createIfNotFound*/ false))
            return false;

        auto contents = mpq.getFile(kScenarioChkPath);
        mpq.close();

        if (!contents || contents->empty())
            return false;

        const std::size_t original = contents->size();
        truncateOverlongSections(*contents);
        return contents->size() != original;
    }
    catch (const std::exception &)
    {
        return false;
    }
}

/// MPQ 를 직접 열어 시나리오만 읽는다.
///
/// MappingCore 는 파일 확장자를 소문자로만 알아본다. ".SCX" 처럼 대문자로
/// 된 맵은 그대로는 열리지 않는데, 게임은 잘 연다. 이름 때문에 못 여는
/// 일은 없어야 하므로 같은 일을 직접 한다.
bool loadArchiveDirectly(MapFile & map, const std::string & filePath)
{
    try
    {
        if (!map.MpqFile::open(filePath, /*readOnly*/ true, /*createIfNotFound*/ false))
            return false;

        auto contents = map.MpqFile::getFile(kScenarioChkPath);
        map.MpqFile::close();

        if (!contents || contents->empty())
            return false;

        truncateOverlongSections(*contents);
        if (contents->empty())
            return false;

        std::stringstream chk(std::ios_base::in | std::ios_base::out | std::ios_base::binary);
        chk.write(reinterpret_cast<const char *>(contents->data()),
                  static_cast<std::streamsize>(contents->size()));

        return map.Scenario::parse(chk, /*fromMpq*/ true);
    }
    catch (const std::exception &)
    {
        return false;
    }
}

} // namespace

Result MapArchive::open(const std::string & filePath)
{
    if (filePath.empty())
        return Result::failure("파일 경로가 비어 있습니다.");

    std::error_code ec;
    if (!std::filesystem::exists(filePath, ec))
        return Result::failure("파일이 존재하지 않습니다: " + filePath);

    // 이전 상태를 버리고 새 MapFile 로 시작한다. MapFile 은 재사용 시
    // 이전 맵의 잔여 상태가 남을 수 있어 통째로 교체하는 편이 안전하다.
    auto fresh = std::make_unique<Impl>();

    try
    {
        auto candidate = std::make_unique<MapFile>();

        // 길이를 부풀린 구역이 있으면 MappingCore 에 그대로 맡기지 않는다 —
        // 열기만 해도 기가바이트를 쓰기 때문이다.
        const bool bomb = !hasChkExtension(filePath) && hasOverlongSection(filePath);

        if ((bomb || !candidate->load(filePath)) &&
            !loadArchiveDirectly(*candidate, filePath))
        {
            // 아카이브 자체가 열리지 않는 것과 시나리오가 이상한 것은 다른
            // 일이다. 헤더를 손질해 MPQ 로 보이지 않게 만든 맵이 있다.
            if (!hasChkExtension(filePath) &&
                !candidate->MpqFile::open(filePath, /*readOnly*/ true,
                                          /*createIfNotFound*/ false))
            {
                return Result::failure(
                    "맵 아카이브를 열지 못했습니다. MPQ 머리말을 손질해 둔 맵일 "
                    "수 있습니다: " + filePath);
            }
            candidate->MpqFile::close();

            return Result::failure("맵을 파싱하지 못했습니다: " + filePath);
        }
        fresh->mapFile = std::move(candidate);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("맵을 여는 중 예외가 발생했습니다: ") + e.what());
    }
    catch (...)
    {
        return Result::failure("맵을 여는 중 알 수 없는 예외가 발생했습니다.");
    }

    fresh->sourcePath = filePath;

    // 맵에 든 문자열을 모아 어떤 코드 페이지인지 가려낸다. CHK 는
    // 인코딩을 적어 두지 않으므로 글자 모양으로 판단할 수밖에 없다.
    try
    {
        std::vector<std::string> samples;
        const MapFile & map = *fresh->mapFile;

        // 문자열 하나에서 가져올 최대 길이와, 표본 전체의 최대 길이.
        //
        // 문자열 표를 망가뜨려 둔 맵에서는 한 칸이 파일 끝까지 이어진
        // 것처럼 읽힌다. 그대로 모으면 작은 맵 하나를 여는 데 기가바이트를
        // 쓴다. 코드 페이지를 가리는 데는 앞부분 몇 글자면 충분하다.
        constexpr std::size_t kMaxSample = 4096;
        constexpr std::size_t kMaxTotal = 256 * 1024;
        std::size_t total = 0;

        const auto addSample = [&](const std::string & text) {
            if (total >= kMaxTotal || text.empty())
                return false;

            const std::size_t take = std::min({text.size(), kMaxSample, kMaxTotal - total});
            samples.push_back(text.substr(0, take));
            total += take;
            return true;
        };

        // 맵 이름·설명은 늘 있으므로 먼저 넣는다.
        if (auto name = map.getScenarioName<RawString>())
            addSample(*name);
        if (auto desc = map.getScenarioDescription<RawString>())
            addSample(*desc);

        // 나머지 문자열도 모은다. 글자가 많을수록 판정이 정확해지지만,
        // 앞쪽 몇 백 개면 충분하고 보호된 맵에서는 읽다 실패할 수도 있다.
        const std::size_t capacity = std::min<std::size_t>(map.getCapacity(Chk::Scope::Either), 2048);
        for (std::size_t id = 1; id <= capacity && total < kMaxTotal; ++id)
        {
            try
            {
                if (auto text = map.getString<RawString>(id))
                    addSample(*text);
            }
            catch (const std::exception &)
            {
                break;
            }
        }
        fresh->encoding = detectEncoding(samples);
    }
    catch (const std::exception &)
    {
    }

    impl_ = std::move(fresh);
    return Result::success();
}

// ---------------------------------------------------------------- 소리

// -------------------------------------------------- 유닛 속성 프리셋

namespace {

/// 뜻을 아는 상태 비트: 은폐·버로우·떠 있음·환영·무적.
constexpr std::uint16_t kPresetStates = 0x1F;

/// 뜻을 아는 값 비트: 소유자·체력·방패·마나·자원·격납고.
constexpr std::uint16_t kPresetFields = 0x3F;

} // namespace

std::vector<MapArchive::UnitPreset> MapArchive::unitPresets() const
{
    std::vector<UnitPreset> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        // CUWP 는 64자리로 정해져 있다.
        constexpr std::size_t kTotalPresets = 64;
        out.reserve(kTotalPresets);

        for (std::size_t i = 0; i < kTotalPresets; ++i)
        {
            const Chk::Cuwp cuwp = map.getCuwp(i);

            UnitPreset preset;
            preset.index = i;
            preset.used = map.cuwpUsed(i);

            using Field = Chk::Cuwp::ValidField;
            preset.setOwner = (cuwp.validUnitFieldFlags & Field::Owner) != 0;
            preset.setHitpoints = (cuwp.validUnitFieldFlags & Field::Hitpoints) != 0;
            preset.setShields = (cuwp.validUnitFieldFlags & Field::Shields) != 0;
            preset.setEnergy = (cuwp.validUnitFieldFlags & Field::Energy) != 0;
            preset.setResources = (cuwp.validUnitFieldFlags & Field::Resources) != 0;
            preset.setHangar = (cuwp.validUnitFieldFlags & Field::Hangar) != 0;

            preset.owner = cuwp.owner;
            preset.hitpointPercent = cuwp.hitpointPercent;
            preset.shieldPercent = cuwp.shieldPercent;
            preset.energyPercent = cuwp.energyPercent;
            preset.resourceAmount = cuwp.resourceAmount;
            preset.hangarAmount = cuwp.hangarAmount;

            preset.cloaked = cuwp.isCloaked();
            preset.burrowed = cuwp.isBurrowed();
            preset.inTransit = cuwp.isInTransit();
            preset.hallucinated = cuwp.isHallucinated();
            preset.invincible = cuwp.isInvincible();
            preset.statesApplied =
                (cuwp.unitStateFlags & ~cuwp.validUnitStateFlags & kPresetStates) == 0;

            out.push_back(preset);
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setUnitPreset(std::size_t index, const UnitPreset & preset)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (index >= 64)
        return Result::failure("프리셋 번호가 범위를 벗어났습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        // 있던 자리에서 시작한다. 새로 만들면 뜻을 모르는 비트와, 맵이 이미
        // 적어 둔 유효 표시까지 0 이 된다.
        Chk::Cuwp cuwp = map.getCuwp(index);

        using Field = Chk::Cuwp::ValidField;
        std::uint16_t fields = 0;
        if (preset.setOwner)     fields |= Field::Owner;
        if (preset.setHitpoints) fields |= Field::Hitpoints;
        if (preset.setShields)   fields |= Field::Shields;
        if (preset.setEnergy)    fields |= Field::Energy;
        if (preset.setResources) fields |= Field::Resources;
        if (preset.setHangar)    fields |= Field::Hangar;
        cuwp.validUnitFieldFlags = static_cast<std::uint16_t>(
            (cuwp.validUnitFieldFlags & ~kPresetFields) | fields);

        cuwp.owner = preset.owner;
        cuwp.hitpointPercent = preset.hitpointPercent;
        cuwp.shieldPercent = preset.shieldPercent;
        cuwp.energyPercent = preset.energyPercent;
        cuwp.resourceAmount = preset.resourceAmount;
        cuwp.hangarAmount = preset.hangarAmount;

        cuwp.setCloaked(preset.cloaked);
        cuwp.setBurrowed(preset.burrowed);
        cuwp.setInTransit(preset.inTransit);
        cuwp.setHallucinated(preset.hallucinated);
        cuwp.setInvincible(preset.invincible);

        // 켠 상태에는 유효 표시도 켠다. MappingCore 의 setXxx 는 값만 바꾸는데,
        // 값만 켜진 자리는 실제 맵에 하나도 없었다(쓰는 자리 2178개 가운데 0개).
        // 끌 때는 유효 표시를 남긴다 — 원래 에디터가 적는 꼴이 그렇다.
        cuwp.validUnitStateFlags |= cuwp.unitStateFlags & kPresetStates;

        map.setCuwp(index, cuwp);

        // 값을 넣었으면 그 자리를 쓰는 것으로 표시한다 — 표시하지 않으면
        // 다른 편집이 그 자리를 덮어쓴다.
        map.setCuwpUsed(index, true);

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛 속성 프리셋을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::clearUnitPreset(std::size_t index)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (index >= 64)
        return Result::failure("프리셋 번호가 범위를 벗어났습니다.");

    impl_->mapFile->setCuwp(index, Chk::Cuwp {});
    impl_->undoSteps.clear();
    impl_->redoSteps.clear();
    return Result::success();
}

// ------------------------------------------------------- 스위치 이름·보호

std::size_t MapArchive::placeMapRevealers(std::uint8_t owner, int spacingTiles)
{
    if (!impl_->isOpen())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        constexpr std::uint16_t kMapRevealer = 101;

        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());
        const int step = std::max(1, spacingTiles);

        std::size_t placed = 0;
        int actions = 0;

        // 격자로 띄엄띄엄 놓는다. 가운데를 맞춰야 가장자리도 덮인다.
        for (int ty = step / 2; ty < height; ty += step)
        {
            for (int tx = step / 2; tx < width; tx += step)
            {
                Chk::Unit unit {};
                unit.type = Sc::Unit::Type(kMapRevealer);
                unit.owner = owner;
                unit.xc = static_cast<std::uint16_t>(tx * kTilePixels + kTilePixels / 2);
                unit.yc = static_cast<std::uint16_t>(ty * kTilePixels + kTilePixels / 2);

                map.addUnit(unit);
                ++placed;
                ++actions;
            }
        }

        if (actions > 0)
        {
            impl_->undoSteps.push_back(actions);
            impl_->redoSteps.clear();
        }
        return placed;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

std::size_t MapArchive::removeMapRevealers()
{
    if (!impl_->isOpen())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        constexpr std::uint16_t kMapRevealer = 101;

        // 뒤에서부터 지워야 앞 번호가 밀리지 않는다.
        std::size_t removed = 0;
        for (std::size_t i = map.numUnits(); i-- > 0;)
        {
            if (static_cast<std::uint16_t>(map.getUnit(i).type) != kMapRevealer)
                continue;

            map.deleteUnit(i);
            ++removed;
        }

        if (removed > 0)
        {
            impl_->undoSteps.push_back(static_cast<int>(removed));
            impl_->redoSteps.clear();
        }
        return removed;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

Result MapArchive::setFogEverywhere(std::uint8_t players, bool covered)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (!map.hasSection(Chk::SectionName::MASK))
        {
            if (!covered)
                return Result::success(); // 가리개가 없으면 걷을 것도 없다
            map.addSaveSection(Chk::SectionName::MASK);
        }

        const std::size_t width = map.getTileWidth();
        const std::size_t height = map.getTileHeight();

        int actions = 0;
        for (std::size_t y = 0; y < height; ++y)
        {
            for (std::size_t x = 0; x < width; ++x)
            {
                const std::uint8_t before = map.getFog(x, y);
                const std::uint8_t after = covered
                    ? static_cast<std::uint8_t>(before | players)
                    : static_cast<std::uint8_t>(before & ~players);

                if (after == before)
                    continue;

                map.setFog(x, y, after);
                ++actions;
            }
        }

        if (actions > 0)
        {
            impl_->undoSteps.push_back(actions);
            impl_->redoSteps.clear();
        }
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("가리개를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::size_t MapArchive::randomizeResources(std::uint32_t minimum, std::uint32_t maximum)
{
    if (!impl_->isOpen())
        return 0;
    if (maximum < minimum)
        std::swap(minimum, maximum);

    MapFile & map = *impl_->mapFile;
    try
    {
        // 자원 유닛만 고른다 — units.dat 의 특성으로 가린다.
        std::size_t changed = 0;
        int actions = 0;

        const std::uint32_t span = maximum - minimum + 1;

        for (std::size_t i = 0; i < map.numUnits(); ++i)
        {
            Chk::Unit unit = map.getUnit(i);

            // 미네랄 덩이(176~178)와 베스핀 간헐천(188).
            const auto type = static_cast<std::uint16_t>(unit.type);
            const bool isResource = (type >= 176 && type <= 178) || type == 188;
            if (!isResource)
                continue;

            unit.resourceAmount = minimum + (static_cast<std::uint32_t>(std::rand()) % span);

            map.deleteUnit(i);
            map.insertUnit(i, unit);
            actions += 2;
            ++changed;
        }

        if (actions > 0)
        {
            impl_->undoSteps.push_back(actions);
            impl_->redoSteps.clear();
        }
        return changed;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

std::vector<std::size_t> MapArchive::aiTownLocations() const
{
    std::vector<std::size_t> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        for (std::size_t i = 0; i < map.numTriggers(); ++i)
        {
            const Chk::Trigger & trigger = map.getTrigger(i);
            for (const auto & action : trigger.actions)
            {
                if (action.actionType != Chk::Action::Type::RunAiScriptAtLocation)
                    continue;
                if (action.locationId == 0)
                    continue;

                if (std::find(out.begin(), out.end(), action.locationId) == out.end())
                    out.push_back(action.locationId);
            }
        }
    }
    catch (const std::exception &)
    {
    }

    std::sort(out.begin(), out.end());
    return out;
}

std::vector<std::string> MapArchive::switchNames() const
{
    std::vector<std::string> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    out.resize(256);
    try
    {
        for (std::size_t i = 0; i < 256; ++i)
        {
            if (auto name = map.getSwitchName<RawString>(i))
                out[i] = impl_->decode(*name);
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setSwitchName(std::size_t switchIndex, const std::string & name)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (switchIndex >= 256)
        return Result::failure("스위치 번호가 범위를 벗어났습니다.");

    try
    {
        impl_->mapFile->setSwitchName<RawString>(switchIndex, RawString(impl_->encode(name)));

        // 문자열 표를 건드리므로 실행 취소 단위를 셀 수 없다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("스위치 이름을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

bool MapArchive::isProtected() const
{
    if (!impl_->isOpen())
        return false;
    try
    {
        return impl_->mapFile->isProtected();
    }
    catch (const std::exception &)
    {
        return false;
    }
}

bool MapArchive::hasPassword() const
{
    if (!impl_->isOpen())
        return false;
    try
    {
        return impl_->mapFile->hasPassword();
    }
    catch (const std::exception &)
    {
        return false;
    }
}

Result MapArchive::unprotect()
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    std::vector<std::string> fixed;

    try
    {
        // 1) 비밀번호를 지운다.
        if (map.hasPassword())
        {
            if (map.setPassword("", ""))
                fixed.push_back("비밀번호를 지웠습니다");
            else
                fixed.push_back("비밀번호를 지우지 못했습니다 (맞는 비밀번호가 필요합니다)");
        }

        // 2) 게임이 읽는 데 꼭 있어야 하는 구역을 채운다. 보호된 맵은 이런
        //    구역을 일부러 빼거나 망가뜨려 에디터를 막는다.
        const std::pair<Chk::SectionName, const char *> required[] {
            { Chk::SectionName::VER,  "VER" },
            { Chk::SectionName::TYPE, "TYPE" },
            { Chk::SectionName::IVER, "IVER" },
            { Chk::SectionName::VCOD, "VCOD" },
        };

        for (const auto & [section, name] : required)
        {
            if (!map.hasSection(section))
            {
                map.addSaveSection(section);
                fixed.push_back(std::string(name) + " 구역을 채웠습니다");
            }
        }

        // 3) 문자열 표를 규격 안으로 들인다. 보호된 맵은 문자열 수를
        //    65535 처럼 실제보다 크게 적어 두는데, STR 은 32766 개까지만
        //    담을 수 있어 저장이 막힌다. 쓰이지 않는 것을 지운 뒤 표를
        //    다지고, 그래도 넘치면 용량을 규격 상한으로 줄인다.
        // STR 의 문자열 포인터는 2바이트라 구역 전체가 65535 바이트를
        // 넘을 수 없다. 포인터만으로 자리를 다 쓰면 글자가 들어갈 곳이
        // 없으므로, 실제로 쓰는 만큼까지 줄여야 한다.
        constexpr std::size_t kMaxStrings = 32766;

        const std::size_t before = map.getCapacity(Chk::Scope::Game);
        if (before > kMaxStrings)
        {
            map.deleteUnusedStrings(Chk::Scope::Both);
            map.defragment(Chk::Scope::Both, /*matchCapacityToUsage*/ true);

            // 다진 뒤에도 표가 크면, 실제로 글자가 든 마지막 자리까지만
            // 남긴다. 그 뒤는 아무도 가리키지 않는 빈 자리다.
            std::size_t lastUsed = 0;
            const std::size_t capacity = map.getCapacity(Chk::Scope::Game);
            for (std::size_t id = 1; id <= capacity; ++id)
            {
                if (map.stringStored(id))
                    lastUsed = id;
            }

            const std::size_t target = std::min(kMaxStrings, std::max<std::size_t>(lastUsed, 1));
            if (capacity > target)
                map.setCapacity(target, Chk::Scope::Game, /*autoDefragment*/ true);

            const std::size_t after = map.getCapacity(Chk::Scope::Game);
            fixed.push_back("문자열 표를 " + std::to_string(before) + " -> " +
                            std::to_string(after) + " 개로 줄였습니다");
        }

        // 4) 맵 밖으로 나간 것들을 안으로 들인다.
        map.downsizeOutOfBoundsLocations();
        map.removeOutOfBoundsDoodads();

        // 5) 저장은 새 MPQ 를 만들어 한다. 보호된 맵은 아카이브 자체가
        //    조작되어 있어 덮어쓸 수 없다. 그 전에 맵 안 소리를 챙겨 둬야
        //    새 아카이브에도 함께 들어간다.
        collectArchiveSounds();

        if (!impl_->pendingFileAdds.empty())
            fixed.push_back("소리 " + std::to_string(impl_->pendingFileAdds.size()) + "개를 챙겼습니다");

        impl_->rebuildArchive = true;
        fixed.push_back("저장할 때 맵을 새 아카이브로 다시 씁니다");

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("보호를 푸는 중 문제가 생겼습니다: ") + e.what());
    }

    if (fixed.empty())
        return Result{true, "고칠 것이 없었습니다."};

    std::string message;
    for (const std::string & entry : fixed)
    {
        if (!message.empty())
            message += "\n";
        message += "- " + entry;
    }
    return Result{true, message};
}

// ---------------------------------------------------------------- 두대드

std::vector<MapArchive::RawDoodad> MapArchive::doodads() const
{
    std::vector<RawDoodad> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t count = map.numDoodads();
        out.reserve(count);
        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Doodad & doodad = map.getDoodad(i);

            RawDoodad raw;
            raw.index = i;
            raw.type = static_cast<std::uint16_t>(doodad.type);
            raw.x = doodad.xc;
            raw.y = doodad.yc;
            raw.owner = doodad.owner;
            raw.enabled = (doodad.enabled == Chk::Doodad::Enabled::Enabled);
            out.push_back(raw);
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::optional<bool> MapArchive::doodadFits(const GameGraphics & graphics,
                                           std::uint16_t doodadId,
                                           int tileX, int tileY) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());
        std::vector<std::uint16_t> gameTiles;
        gameTiles.reserve(static_cast<std::size_t>(width) * height);
        for (int y = 0; y < height; ++y)
        {
            for (int x = 0; x < width; ++x)
            {
                gameTiles.push_back(map.getTile(static_cast<std::size_t>(x),
                                                static_cast<std::size_t>(y),
                                                Chk::Scope::Game));
            }
        }
        return graphics.doodadFits(static_cast<std::uint16_t>(map.getTileset()),
                                   doodadId, gameTiles, width, height, tileX, tileY);
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::placeDoodad(const GameGraphics & graphics, std::uint16_t doodadId,
                               int tileX, int tileY, std::uint8_t owner)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const auto tileset = static_cast<std::uint16_t>(map.getTileset());
        const auto list = graphics.doodads(tileset);
        const auto found = std::find_if(list.begin(), list.end(),
            [doodadId](const auto & entry) { return entry.id == doodadId; });

        if (found == list.end())
            return Result::failure("이 타일셋에 없는 두대드입니다.");

        const auto tiles = graphics.doodadTiles(tileset, doodadId);
        if (tiles.empty())
            return Result::failure("두대드 타일을 읽지 못했습니다.");

        const int width = found->tileWidth;
        const int height = found->tileHeight;

        const int mapWidth = static_cast<int>(map.getTileWidth());
        const int mapHeight = static_cast<int>(map.getTileHeight());

        // 두대드는 놓는 자리를 가운데로 삼는다.
        const int left = tileX - width / 2;
        const int top = tileY - height / 2;

        if (left < 0 || top < 0 || left + width > mapWidth || top + height > mapHeight)
            return Result::failure("두대드가 맵 밖으로 나갑니다.");

        // 타일은 MTXM(게임용)에만 쓴다. TILE(에디터용)은 두대드를 걷어낸 밑
        // 지형으로 남겨 둬야 나중에 두대드를 지울 때 원래 땅이 돌아온다.
        int actions = 0;
        for (int y = 0; y < height; ++y)
        {
            for (int x = 0; x < width; ++x)
            {
                const std::uint16_t tile = tiles[static_cast<std::size_t>(y) * width + x];
                if (tile == 0)
                    continue; // 두대드에 속하지 않는 빈 칸

                map.setTile(static_cast<std::size_t>(left + x),
                            static_cast<std::size_t>(top + y), tile, Chk::Scope::Game);
                ++actions;
            }
        }

        const auto centerX = static_cast<std::uint16_t>(doodadCenterPixel(left, width));
        const auto centerY = static_cast<std::uint16_t>(doodadCenterPixel(top, height));

        Chk::Doodad doodad {};
        doodad.type = Sc::Terrain::Doodad::Type(doodadId);
        doodad.xc = centerX;
        doodad.yc = centerY;
        doodad.owner = owner;
        doodad.enabled = Chk::Doodad::Enabled::Enabled;

        map.addDoodad(doodad);
        ++actions;

        // 움직이는 두대드는 타일 위에 그림 조각을 하나 더 얹는다.
        if (found->overlayIndex != 0)
        {
            Chk::Sprite sprite {};
            sprite.type = Sc::Sprite::Type(found->overlayIndex);
            sprite.xc = centerX;
            sprite.yc = centerY;
            sprite.owner = owner;
            sprite.flags = found->spriteOverlay ? Chk::Sprite::SpriteFlags::DrawAsSprite : 0;
            map.addSprite(sprite);
            ++actions;
        }

        impl_->undoSteps.push_back(actions);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("두대드를 놓지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<std::size_t> MapArchive::findBrokenDoodads(const GameGraphics & graphics) const
{
    std::vector<std::size_t> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const auto tileset = static_cast<std::uint16_t>(map.getTileset());
        const auto list = graphics.doodads(tileset);
        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());

        for (std::size_t i = 0; i < map.numDoodads(); ++i)
        {
            const Chk::Doodad & doodad = map.getDoodad(i);
            const auto doodadId = static_cast<std::uint16_t>(doodad.type);

            const auto info = std::find_if(list.begin(), list.end(),
                [doodadId](const auto & entry) { return entry.id == doodadId; });
            if (info == list.end())
                continue;

            const auto expected = graphics.doodadTiles(tileset, doodadId);
            const auto expectedGraphics = graphics.doodadMegaTiles(tileset, doodadId);
            if (expected.empty() || expectedGraphics.empty())
                continue;

            const int left = doodadOriginTile(doodad.xc, info->tileWidth);
            const int top = doodadOriginTile(doodad.yc, info->tileHeight);

            // 타일 번호가 아니라 눈에 보이는 그림으로 따진다. 같은 그림을
            // 가리키는 타일은 에디터마다 번호가 달라, 번호로 재면 멀쩡한
            // 두대드까지 어긋났다고 하게 된다.
            bool broken = false;
            for (int y = 0; y < info->tileHeight && !broken; ++y)
            {
                for (int x = 0; x < info->tileWidth; ++x)
                {
                    const std::size_t slot = static_cast<std::size_t>(y) * info->tileWidth + x;
                    if (expected[slot] == 0)
                        continue; // 두대드에 속하지 않는 빈 칸

                    const int mapX = left + x;
                    const int mapY = top + y;
                    if (mapX < 0 || mapY < 0 || mapX >= width || mapY >= height)
                    {
                        broken = true;
                        break;
                    }

                    const auto tile = map.getTile(static_cast<std::size_t>(mapX),
                                                  static_cast<std::size_t>(mapY),
                                                  Chk::Scope::Game);
                    if (graphics.tileMegaTile(tileset, tile) != expectedGraphics[slot])
                    {
                        broken = true;
                        break;
                    }
                }
            }

            if (broken)
                out.push_back(i);
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::size_t MapArchive::repairDoodads(const GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return 0;

    const auto broken = findBrokenDoodads(graphics);
    if (broken.empty())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        const auto tileset = static_cast<std::uint16_t>(map.getTileset());
        const auto list = graphics.doodads(tileset);

        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());

        int actions = 0;
        std::size_t repaired = 0;

        for (std::size_t index : broken)
        {
            const Chk::Doodad & doodad = map.getDoodad(index);
            const auto doodadId = static_cast<std::uint16_t>(doodad.type);

            const auto info = std::find_if(list.begin(), list.end(),
                [doodadId](const auto & entry) { return entry.id == doodadId; });
            if (info == list.end())
                continue;

            const auto tiles = graphics.doodadTiles(tileset, doodadId);
            if (tiles.empty())
                continue;

            const int left = doodadOriginTile(doodad.xc, info->tileWidth);
            const int top = doodadOriginTile(doodad.yc, info->tileHeight);

            for (int y = 0; y < info->tileHeight; ++y)
            {
                for (int x = 0; x < info->tileWidth; ++x)
                {
                    const std::uint16_t value =
                        tiles[static_cast<std::size_t>(y) * info->tileWidth + x];
                    if (value == 0)
                        continue;

                    const int mapX = left + x;
                    const int mapY = top + y;
                    if (mapX < 0 || mapY < 0 || mapX >= width || mapY >= height)
                        continue;

                    map.setTile(static_cast<std::size_t>(mapX), static_cast<std::size_t>(mapY),
                                value, Chk::Scope::Game);
                    ++actions;
                }
            }

            ++repaired;
        }

        if (actions > 0)
        {
            impl_->undoSteps.push_back(actions);
            impl_->redoSteps.clear();
        }
        return repaired;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

std::size_t MapArchive::convertDoodadsToTerrain(const GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t count = map.numDoodads();
        if (count == 0)
            return 0;

        const auto tileset = static_cast<std::uint16_t>(map.getTileset());
        const auto list = graphics.doodads(tileset);
        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());

        int actions = 0;

        // 두대드 타일을 TILE(에디터용)에도 적어 굳힌다. 이렇게 해야 DD2 를
        // 지운 뒤에도 그 자리가 그냥 지형으로 남는다.
        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Doodad & doodad = map.getDoodad(i);
            const auto doodadId = static_cast<std::uint16_t>(doodad.type);

            const auto info = std::find_if(list.begin(), list.end(),
                [doodadId](const auto & entry) { return entry.id == doodadId; });
            if (info == list.end())
                continue;

            const auto tiles = graphics.doodadTiles(tileset, doodadId);
            if (tiles.empty())
                continue;

            const int left = doodadOriginTile(doodad.xc, info->tileWidth);
            const int top = doodadOriginTile(doodad.yc, info->tileHeight);

            for (int y = 0; y < info->tileHeight; ++y)
            {
                for (int x = 0; x < info->tileWidth; ++x)
                {
                    const std::uint16_t value =
                        tiles[static_cast<std::size_t>(y) * info->tileWidth + x];
                    if (value == 0)
                        continue;

                    const int mapX = left + x;
                    const int mapY = top + y;
                    if (mapX < 0 || mapY < 0 || mapX >= width || mapY >= height)
                        continue;

                    const auto tileXc = static_cast<std::size_t>(mapX);
                    const auto tileYc = static_cast<std::size_t>(mapY);

                    if (map.getTile(tileXc, tileYc, Chk::Scope::Editor) != value)
                    {
                        map.setTile(tileXc, tileYc, value, Chk::Scope::Editor);
                        ++actions;
                    }
                    if (map.getTile(tileXc, tileYc, Chk::Scope::Game) != value)
                    {
                        map.setTile(tileXc, tileYc, value, Chk::Scope::Game);
                        ++actions;
                    }
                }
            }
        }

        // 뒤에서부터 지워야 앞 번호가 밀리지 않는다.
        for (std::size_t i = count; i-- > 0;)
            map.deleteDoodad(i);
        actions += static_cast<int>(count);

        impl_->undoSteps.push_back(actions);
        impl_->redoSteps.clear();
        return count;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

Result MapArchive::setDoodadEnabled(std::size_t index, bool enabled)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numDoodads())
            return Result::failure("두대드 번호가 범위를 벗어났습니다.");

        Chk::Doodad doodad = map.getDoodad(index);
        const auto want = enabled ? Chk::Doodad::Enabled::Enabled
                                  : Chk::Doodad::Enabled::Disabled;
        if (doodad.enabled == want)
            return Result::success();

        doodad.enabled = want;

        // 항목 하나를 통째로 갈아 끼운다 — 지우고 넣는 두 액션이 한 편집이다.
        // 자리를 지켜야 번호로 가리키던 것이 어긋나지 않는다.
        map.deleteDoodad(index);
        map.insertDoodad(index, doodad);

        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("두대드를 켜고 끄지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeDoodad(const GameGraphics & graphics, std::size_t index)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numDoodads())
            return Result::failure("두대드 번호가 범위를 벗어났습니다.");

        const Chk::Doodad doodad = map.getDoodad(index);
        const auto doodadId = static_cast<std::uint16_t>(doodad.type);

        const auto tileset = static_cast<std::uint16_t>(map.getTileset());
        const auto list = graphics.doodads(tileset);
        const auto info = std::find_if(list.begin(), list.end(),
            [doodadId](const auto & entry) { return entry.id == doodadId; });

        int actions = 0;

        if (info != list.end())
        {
            const auto tiles = graphics.doodadTiles(tileset, doodadId);
            const int width = static_cast<int>(map.getTileWidth());
            const int height = static_cast<int>(map.getTileHeight());

            const int left = doodadOriginTile(doodad.xc, info->tileWidth);
            const int top = doodadOriginTile(doodad.yc, info->tileHeight);

            // 아직 두대드 타일이 깔려 있는 칸만 밑 지형으로 되돌린다. 그 뒤에
            // 다른 지형을 덧그렸다면 그 편집을 지우지 않는다.
            for (int y = 0; y < info->tileHeight && !tiles.empty(); ++y)
            {
                for (int x = 0; x < info->tileWidth; ++x)
                {
                    const std::uint16_t value =
                        tiles[static_cast<std::size_t>(y) * info->tileWidth + x];
                    if (value == 0)
                        continue;

                    const int mapX = left + x;
                    const int mapY = top + y;
                    if (mapX < 0 || mapY < 0 || mapX >= width || mapY >= height)
                        continue;

                    const auto tileXc = static_cast<std::size_t>(mapX);
                    const auto tileYc = static_cast<std::size_t>(mapY);

                    const auto current = map.getTile(tileXc, tileYc, Chk::Scope::Game);
                    const auto underlying = map.getTile(tileXc, tileYc, Chk::Scope::Editor);
                    if (current == value && current != underlying)
                    {
                        map.setTile(tileXc, tileYc, underlying, Chk::Scope::Game);
                        ++actions;
                    }
                }
            }

            // 같은 자리에 얹어 둔 그림 조각도 함께 걷는다.
            if (info->overlayIndex != 0)
            {
                for (std::size_t i = map.numSprites(); i-- > 0;)
                {
                    const Chk::Sprite & sprite = map.getSprite(i);
                    if (static_cast<std::uint16_t>(sprite.type) == info->overlayIndex &&
                        sprite.xc == doodad.xc && sprite.yc == doodad.yc)
                    {
                        map.deleteSprite(i);
                        ++actions;
                    }
                }
            }
        }

        map.deleteDoodad(index);
        ++actions;

        impl_->undoSteps.push_back(actions);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("두대드를 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<MapArchive::MapSound> MapArchive::sounds(bool checkArchive) const
{
    std::vector<MapSound> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        // 맵 안에 파일이 들어 있는지 보려면 MPQ 를 열어야 한다. 여는 데
        // 실패해도(새 맵이거나 .chk 라면) 목록 자체는 보여 준다.
        MapFile & mutableMap = const_cast<MapFile &>(map);
        const bool opened = checkArchive && !impl_->sourcePath.empty() &&
            mutableMap.MpqFile::open(impl_->sourcePath, /*readOnly*/ true,
                                     /*createIfNotFound*/ false);

        struct CloseWhenDone
        {
            MapFile & map;
            bool opened;
            ~CloseWhenDone() { if (opened) map.MpqFile::close(); }
        } closer{mutableMap, opened};

        // 경로가 같은 소리를 여러 번 싣지 않도록 자리를 기억해 둔다.
        // MPQ 의 목록 파일은 경로를 소문자로 적어 두는 일이 흔해서,
        // 대소문자를 무시하고 견준다.
        std::map<std::string, std::size_t> seen;

        const auto key = [](std::string path) {
            for (char & c : path)
                c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
            return path;
        };

        const auto pathOf = [&](std::size_t stringId) -> std::string {
            if (stringId == 0 || stringId == Chk::StringId::UnusedSound)
                return {};
            if (auto stored = map.getString<RawString>(stringId))
                return impl_->decode(*stored);
            return {};
        };

        const auto remember = [&](std::string path, std::size_t stringId,
                                  std::size_t index, bool registered,
                                  bool usedByTrigger) -> MapSound & {
            const std::string lookup = key(path);
            auto found = seen.find(lookup);
            if (found != seen.end())
            {
                MapSound & existing = out[found->second];
                if (registered)
                {
                    existing.registered = true;
                    existing.index = index;
                }
                if (usedByTrigger)
                    existing.usedByTrigger = true;
                if (existing.stringId == 0)
                    existing.stringId = stringId;
                return existing;
            }

            MapSound sound;
            sound.index = index;
            sound.stringId = stringId;
            sound.path = path;
            sound.registered = registered;
            sound.usedByTrigger = usedByTrigger;

            seen.emplace(lookup, out.size());
            out.push_back(std::move(sound));
            return out.back();
        };

        // 1) WAV 구역에 올라 있는 소리.
        for (std::size_t index = 0; index < Chk::TotalSounds; ++index)
        {
            const std::size_t stringId = map.getSoundStringId(index);
            std::string path = pathOf(stringId);
            if (path.empty())
                continue;

            remember(std::move(path), stringId, index, /*registered*/ true,
                     map.stringUsed(stringId, Chk::Scope::Either, Chk::Scope::Game,
                                    Chk::StringUserFlag::AnyTrigger));
        }

        // 2) 트리거·브리핑이 직접 가리키는 소리. WAV 구역에 올리지 않고
        //    쓰는 맵이 흔하다 — 그런 소리도 보여 줘야 한다.
        const auto collectFrom = [&](const Chk::Trigger & trigger, bool briefing) {
            for (const auto & action : trigger.actions)
            {
                const bool isSoundAction = briefing
                    ? (action.actionType == Chk::Action::Type::BriefingPlaySound ||
                       action.actionType == Chk::Action::Type::BriefingTransmission)
                    : (action.actionType == Chk::Action::Type::PlaySound ||
                       action.actionType == Chk::Action::Type::Transmission);

                if (!isSoundAction || action.soundStringId == Chk::StringId::NoString)
                    continue;

                std::string path = pathOf(action.soundStringId);
                if (path.empty())
                    continue;

                remember(std::move(path), action.soundStringId, std::size_t(-1),
                         /*registered*/ false, /*usedByTrigger*/ true);
            }
        };

        for (std::size_t i = 0; i < map.numTriggers(); ++i)
            collectFrom(map.getTrigger(i), /*briefing*/ false);
        for (std::size_t i = 0; i < map.numBriefingTriggers(); ++i)
            collectFrom(map.getBriefingTrigger(i), /*briefing*/ true);

        // 3) 맵 안에 파일은 있는데 어디에서도 가리키지 않는 소리.
        if (opened)
        {
            if (auto listfile = mutableMap.MpqFile::getListfile())
            {
                for (const std::string & entry : *listfile)
                {
                    // 소리만 본다. 시나리오·그림 따위는 건너뛴다.
                    std::string lower = entry;
                    for (char & c : lower)
                        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));

                    if (lower.size() < 4 || lower.compare(lower.size() - 4, 4, ".wav") != 0)
                        continue;

                    remember(entry, 0, std::size_t(-1), /*registered*/ false,
                             /*usedByTrigger*/ false);
                }
            }
        }

        // 맵 안에 파일이 실제로 있는지, 크기는 얼마인지 채운다.
        for (MapSound & sound : out)
        {
            // 아직 저장하지 않고 넣은 소리도 "맵 안"으로 센다.
            const auto pending = std::find_if(
                impl_->pendingFileAdds.begin(), impl_->pendingFileAdds.end(),
                [&sound](const auto & entry) { return entry.first == sound.path; });

            if (pending != impl_->pendingFileAdds.end())
            {
                // 아직 저장하지 않았어도 우리가 넣은 것은 안다.
                sound.archiveChecked = true;
                sound.inArchive = true;
                sound.bytes = pending->second.size();
            }
            else if (opened)
            {
                sound.archiveChecked = true;
                if (mutableMap.MpqFile::findFile(sound.path))
                {
                    sound.inArchive = true;
                    sound.bytes = mutableMap.MpqFile::getFileSize(sound.path);
                }
            }
        }

        // 등록된 소리를 앞에, 그 다음 경로 차례로 보여 준다.
        std::sort(out.begin(), out.end(), [](const MapSound & a, const MapSound & b) {
            if (a.registered != b.registered)
                return a.registered;
            if (a.index != b.index)
                return a.index < b.index;
            return a.path < b.path;
        });
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::addSound(const std::string & sourceFilePath, const std::string & mapPath)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    std::error_code ec;
    if (!std::filesystem::exists(sourceFilePath, ec))
        return Result::failure("소리 파일이 없습니다: " + sourceFilePath);

    try
    {
        std::string destination = mapPath;
        if (destination.empty())
        {
            const std::filesystem::path source(sourceFilePath);
            destination = "staredit\\wav\\" + source.filename().string();
        }

        // 소리는 원본 그대로 넣는다. 다시 압축하면 게임에서 나는 소리가
        // 달라지고, 되돌릴 수도 없다.
        if (!impl_->mapFile->addSound(sourceFilePath, destination,
                                      WavQuality::Uncompressed, /*virtualFile*/ false))
        {
            return Result::failure("소리를 맵에 넣지 못했습니다.");
        }

        // 저장할 때 다시 넣어야 하므로 내용을 들고 있는다.
        std::ifstream in(sourceFilePath, std::ios::binary);
        if (!in)
            return Result::failure("소리 파일을 읽지 못했습니다: " + sourceFilePath);

        std::vector<std::uint8_t> contents((std::istreambuf_iterator<char>(in)),
                                            std::istreambuf_iterator<char>());
        if (contents.empty())
            return Result::failure("소리 파일이 비어 있습니다: " + sourceFilePath);

        impl_->pendingFileRemovals.erase(
            std::remove(impl_->pendingFileRemovals.begin(), impl_->pendingFileRemovals.end(),
                        destination),
            impl_->pendingFileRemovals.end());

        auto existing = std::find_if(impl_->pendingFileAdds.begin(), impl_->pendingFileAdds.end(),
            [&destination](const auto & entry) { return entry.first == destination; });
        if (existing != impl_->pendingFileAdds.end())
            existing->second = std::move(contents);
        else
            impl_->pendingFileAdds.emplace_back(destination, std::move(contents));

        // 파일과 문자열을 함께 건드리므로 실행 취소 단위를 셀 수 없다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("소리를 넣지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeSound(std::size_t soundIndex, bool removeIfUsed)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        if (soundIndex >= Chk::TotalSounds)
            return Result::failure("소리 번호가 범위를 벗어났습니다.");

        // 빼기 전에 경로를 봐 둔다 — 빼고 나면 문자열이 사라진다.
        std::string path;
        const std::size_t stringId = impl_->mapFile->getSoundStringId(soundIndex);
        if (stringId != 0 && stringId != Chk::StringId::UnusedSound)
        {
            if (auto stored = impl_->mapFile->getString<RawString>(stringId))
                path = *stored;
        }

        if (!impl_->mapFile->removeSoundBySoundIndex(static_cast<std::uint16_t>(soundIndex),
                                                     removeIfUsed))
        {
            return Result::failure(removeIfUsed
                ? "소리를 빼지 못했습니다."
                : "트리거가 쓰고 있는 소리입니다. 그래도 빼려면 '쓰는 중이어도 빼기'를 켜세요.");
        }

        if (!path.empty())
        {
            impl_->pendingFileAdds.erase(
                std::remove_if(impl_->pendingFileAdds.begin(), impl_->pendingFileAdds.end(),
                               [&path](const auto & entry) { return entry.first == path; }),
                impl_->pendingFileAdds.end());

            if (std::find(impl_->pendingFileRemovals.begin(), impl_->pendingFileRemovals.end(),
                          path) == impl_->pendingFileRemovals.end())
            {
                impl_->pendingFileRemovals.push_back(path);
            }
        }

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("소리를 빼지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::extractSound(std::size_t soundIndex, const std::string & destFilePath) const
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    if (soundIndex >= Chk::TotalSounds)
        return Result::failure("소리 번호가 범위를 벗어났습니다.");

    try
    {
        const std::size_t stringId = impl_->mapFile->getSoundStringId(soundIndex);
        if (stringId == 0 || stringId == Chk::StringId::UnusedSound)
            return Result::failure("그 자리에는 소리가 없습니다.");

        return extractSoundByStringId(stringId, destFilePath);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("소리를 꺼내지 못했습니다: ") + e.what());
    }
}

Result MapArchive::extractSoundByStringId(std::size_t stringId,
                                          const std::string & destFilePath) const
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        const MapFile & map = *impl_->mapFile;
        if (stringId == 0 || stringId == Chk::StringId::UnusedSound)
            return Result::failure("그 자리에는 소리가 없습니다.");

        auto contents = const_cast<MapFile &>(map).getSound(stringId);
        if (!contents)
            return Result::failure("맵 안에 소리 파일이 없습니다 (게임 기본 소리일 수 있습니다).");

        std::ofstream out(destFilePath, std::ios::binary);
        if (!out)
            return Result::failure("파일을 쓰지 못했습니다: " + destFilePath);

        out.write(reinterpret_cast<const char *>(contents->data()),
                  static_cast<std::streamsize>(contents->size()));
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("소리를 꺼내지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<std::uint8_t> MapArchive::fogTiles() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t width = map.getTileWidth();
        const std::size_t height = map.getTileHeight();
        if (width == 0 || height == 0)
            return {};

        if (!map.hasSection(Chk::SectionName::MASK))
            return {};

        std::vector<std::uint8_t> out(width * height, 0);
        for (std::size_t y = 0; y < height; ++y)
        {
            for (std::size_t x = 0; x < width; ++x)
                out[y * width + x] = map.getFog(x, y);
        }
        return out;
    }
    catch (const std::exception &)
    {
        return {};
    }
}

Result MapArchive::setFogTile(int tileX, int tileY, std::uint8_t players)
{
    return setFogTiles({{tileX, tileY}}, players);
}

Result MapArchive::setFogTiles(const std::vector<std::pair<int, int>> & tiles,
                               std::uint8_t players)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (tiles.empty())
        return Result::success();

    MapFile & map = *impl_->mapFile;
    try
    {
        const int width = static_cast<int>(map.getTileWidth());
        const int height = static_cast<int>(map.getTileHeight());

        // MASK 는 없을 수 있다. 칠하려면 먼저 만들어 둔다.
        if (!map.hasSection(Chk::SectionName::MASK))
            map.addSaveSection(Chk::SectionName::MASK);

        int written = 0;
        for (const auto & [x, y] : tiles)
        {
            if (x < 0 || y < 0 || x >= width || y >= height)
                continue;

            map.setFog(static_cast<std::size_t>(x), static_cast<std::size_t>(y), players);
            ++written;
        }

        if (written > 0)
        {
            impl_->undoSteps.push_back(written);
            impl_->redoSteps.clear();
        }
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("시야 가리개를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

TextEncoding MapArchive::textEncoding() const
{
    return impl_->encoding;
}

void MapArchive::setTextEncoding(TextEncoding encoding)
{
    impl_->encoding = encoding;
}

Result MapArchive::createNew(MapFormat format,
                             std::uint16_t tilesetId,
                             std::uint16_t width,
                             std::uint16_t height,
                             DefaultTriggers defaultTriggers,
                             const GameGraphics * graphics,
                             std::size_t terrainTypeIndex)
{
    if (width == 0 || height == 0)
        return Result::failure("맵 크기는 0 이 될 수 없습니다.");

    SaveType saveType = SaveType::HybridScm;
    switch (format)
    {
        case MapFormat::HybridScm:    saveType = SaveType::HybridScm;     break;
        case MapFormat::ExpansionScx: saveType = SaveType::ExpansionScx;  break;
        case MapFormat::RemasteredScx:saveType = SaveType::RemasteredScx; break;
    }

    // 우리 열거값은 MappingCore 의 것과 번호를 맞춰 두었다.
    const auto triggers = static_cast<Chk::DefaultTriggers>(defaultTriggers);

    auto fresh = std::make_unique<Impl>();
    try
    {
        // 타일셋 자료를 주면 고른 지형으로 바닥을 제대로 채운다.
        // 주지 않으면 기본 타일로만 채워진다.
        const Sc::Terrain::Tiles * tilesetData = nullptr;
        if (graphics != nullptr)
        {
            const auto * scData = static_cast<const Sc::Data *>(graphics->internalScData());
            if (scData != nullptr)
                tilesetData = &scData->terrain.get(Sc::Terrain::Tileset(tilesetId));
        }

        fresh->mapFile = std::make_unique<MapFile>(
            Sc::Terrain::Tileset(tilesetId), width, height,
            terrainTypeIndex, triggers, saveType, tilesetData);

        // 요청한 포맷의 버전으로 맞춘다.
        //
        // saveAs() 는 버전을 바꾸지 않는다 — 기존 맵에서 changeVersionTo() 가
        // deleteUnusedStrings 를 불러 문자열을 지우기 때문이다. 하지만 **갓
        // 만든 맵**에는 잃을 문자열이 없다. 여기서 맞추지 않으면 .scx 로
        // 만들어도 VER 이 63(하이브리드)으로 남아, 브루드워 전용 유닛
        // (럴커·메딕·커세어…)을 놓을 수 없는 맵이 나온다.
        Chk::Version version = Chk::Version::StarCraft_Hybrid;
        switch (format)
        {
            case MapFormat::HybridScm:     version = Chk::Version::StarCraft_Hybrid;     break;
            case MapFormat::ExpansionScx:  version = Chk::Version::StarCraft_BroodWar;   break;
            case MapFormat::RemasteredScx: version = Chk::Version::StarCraft_Remastered; break;
        }
        if (!fresh->mapFile->changeVersionTo(version))
            return Result::failure("새 맵의 버전을 맞추지 못했습니다.");

        // 모두에게 가리개를 씌운다. MappingCore 는 0 으로 두는데, 그러면 안
        // 가 본 곳의 지형이 처음부터 다 보인다. 실제 유즈맵 642장 가운데
        // 567장이 맵 전체를 가린 채 시작한다.
        if (!fresh->mapFile->hasSection(Chk::SectionName::MASK))
            fresh->mapFile->addSaveSection(Chk::SectionName::MASK);
        for (std::size_t y = 0; y < height; ++y)
        {
            for (std::size_t x = 0; x < width; ++x)
                fresh->mapFile->setFog(x, y, 0xFF);
        }
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("새 맵을 만들지 못했습니다: ") + e.what());
    }
    catch (...)
    {
        return Result::failure("새 맵을 만드는 중 알 수 없는 예외가 발생했습니다.");
    }

    // MappingCore 는 새 맵을 만들 때 ISOM 에서 에디터용 TILE 층을 뽑지만,
    // 게임이 쓰는 MTXM 층은 0 으로 남긴다. 만든 지형을 MTXM 에도 옮겨
    // 게임과 렌더러가 같은 바닥을 보게 한다.
    if (graphics != nullptr)
    {
        const auto editorTiles = fresh->mapFile->read.editorTiles;
        const std::size_t tileWidth = fresh->mapFile->getTileWidth();
        const std::size_t tileHeight = fresh->mapFile->getTileHeight();
        try
        {
            for (std::size_t y = 0; y < tileHeight; ++y)
            {
                for (std::size_t x = 0; x < tileWidth; ++x)
                {
                    const std::uint16_t editorTile = editorTiles[y * tileWidth + x];
                    fresh->mapFile->setTile(x, y, editorTile, Chk::Scope::Game);
                }
            }
        }
        catch (const std::exception & e)
        {
            return Result::failure(std::string("새 맵의 게임 지형을 초기화하지 못했습니다: ") + e.what());
        }
    }

    impl_ = std::move(fresh);
    return Result::success();
}

const std::string & MapArchive::lastSaveWarning() const
{
    return impl_->saveWarning;
}

void MapArchive::collectArchiveSounds() const
{
    // 맵 안에 들어 있는 소리를 메모리로 옮겨 둔다. 아카이브를 새로 쓸 때
    // 함께 넣기 위해서다 — 그러지 않으면 소리가 사라진 맵이 나온다.
    if (!impl_->isOpen() || impl_->sourcePath.empty())
        return;

    MapFile & map = *impl_->mapFile;

    for (const MapSound & sound : sounds(/*checkArchive*/ true))
    {
        if (!sound.inArchive || sound.path.empty())
            continue;

        const auto already = std::find_if(
            impl_->pendingFileAdds.begin(), impl_->pendingFileAdds.end(),
            [&sound](const auto & entry) { return entry.first == sound.path; });
        if (already != impl_->pendingFileAdds.end())
            continue;

        if (!map.MpqFile::open(impl_->sourcePath, /*readOnly*/ true,
                               /*createIfNotFound*/ false))
            break;

        auto contents = map.MpqFile::getFile(sound.path);
        map.MpqFile::close();

        if (contents && !contents->empty())
            impl_->pendingFileAdds.emplace_back(sound.path, std::move(*contents));
    }

    impl_->rebuildArchive = true;
}

Result MapArchive::saveAs(const std::string & filePath) const
{
    impl_->saveWarning.clear();

    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (filePath.empty())
        return Result::failure("저장 경로가 비어 있습니다.");

    MapFile & map = *impl_->mapFile;

    // MappingCore 의 MapFile::save() 를 쓰지 않는 이유:
    //
    // 그 함수는 saveType 에 맞춰 Scenario::changeVersionTo() 를 무조건 호출하고,
    // changeVersionTo() 는 마지막에 deleteUnusedStrings(Scope::Both) 를 실행한다.
    // 그 결과 "쓰이지 않는다"고 판단된 STR 문자열이 저장 때마다 사라진다.
    // 실제 맵에서 고유 문자열이 302 -> 233 개로 줄어드는 것을 확인했다.
    //
    // 편집하지 않은 섹션의 바이트를 보존해야 하고, 보호된 맵에서는 참조를
    // 추적할 수 없는 문자열이 중요할 수 있으므로 그 경로를 피한다.
    // 대신 Scenario::write() 로 CHK 를 직렬화하고 MPQ 에 직접 넣는다.
    // 두 API 모두 public 이며, MapFile::save() 가 내부에서 하는 일과 같다.
    //
    // 결과적으로 버전 변환은 일어나지 않는다. 포맷을 바꾸는 "다른 형식으로
    // 저장"이 필요해지면 그때 명시적인 별도 연산으로 만든다.

    // 문자열 칸이 한계를 넘으면 어떤 방법으로도 쓸 수 없다. 보호된 맵이
    // 칸을 부풀려 두는 수법이라, 먼저 풀어야 한다고 알린다.
    constexpr std::size_t kMaxStrings = 32766;
    if (map.getCapacity() > kMaxStrings + 1)
    {
        return Result::failure(
            map.isProtected()
                ? "보호된 맵이라 그대로 저장할 수 없습니다. '보호 해제'를 먼저 "
                  "하세요."
                : "문자열 칸이 한계(32766)를 넘어 그대로 저장할 수 없습니다. "
                  "'보호 해제'를 먼저 하세요 — 쓰이지 않는 칸을 줄여 줍니다.");
    }

    std::stringstream chk(std::ios_base::in | std::ios_base::out | std::ios_base::binary);
    try
    {
        // 글자가 많아 한 구역에 그대로는 들어가지 않는 맵이 있다. 그럴 때만
        // 구역을 하나씩 쓰면서 STR 만 꼬리를 겹쳐 담은 것으로 바꿔 넣는다.
        // 나머지 구역은 MappingCore 가 쓰던 그대로다.
        if (stringsOverflowSection(map))
            writeWithPackedStrings(map, chk);
        else
            map.Scenario::write(chk);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("CHK 직렬화에 실패했습니다: ") + e.what());
    }
    catch (...)
    {
        return Result::failure("CHK 직렬화 중 알 수 없는 예외가 발생했습니다.");
    }

    // Scenario::write 는 직렬화 중 예외를 잡아 failbit 로 바꾼다.
    // 따라서 failbit 는 "쓰다 말았다"는 뜻이며, 부분 출력을 저장해서는 안 된다.
    // 구체적 사유는 MappingCore 가 stderr 로 남긴다.
    if (!chk.good())
    {
        // 보호된 맵은 문자열 칸을 한계 너머로 부풀려 두는 수법을 쓴다.
        // 그 상태로는 CHK 를 쓸 수 없으니 먼저 풀어야 한다. 보호 표시가
        // 없는데 칸만 부풀려 둔 맵도 흔하므로 칸 수로도 가른다.
        constexpr std::size_t kMaxStrings = 32766;
        if (map.isProtected() || map.getCapacity() > kMaxStrings)
        {
            return Result::failure(
                map.isProtected()
                    ? "보호된 맵이라 그대로 저장할 수 없습니다. '보호 해제'를 "
                      "먼저 하세요."
                    : "문자열 칸이 한계(32766)를 넘어 그대로 저장할 수 "
                      "없습니다. '보호 해제'를 먼저 하세요 — 쓰이지 않는 칸을 "
                      "줄여 줍니다.");
        }

        // 문자열을 꼬리부터 겹쳐 담아 한계를 피한 맵이 있다. 우리 저장
        // 경로는 아직 그 방식을 쓰지 못한다.
        std::size_t characters = 0;
        for (std::size_t id = 1; id <= map.getCapacity(); ++id)
        {
            if (auto text = map.getString<RawString>(id))
                characters += text->size() + 1;
        }

        constexpr std::size_t kPointableSpace = 65535;
        if (characters + 2 * map.getCapacity() > kPointableSpace)
        {
            return Result::failure(
                "문자열이 " + std::to_string(characters) + "자라 한 구역(" +
                std::to_string(kPointableSpace) + "바이트)에 들어가지 않습니다. "
                "이 맵은 문자열을 꼬리부터 겹쳐 담아 한계를 피하고 있는데, "
                "아직 그렇게 저장하지 못합니다.");
        }

        return Result::failure(
            "CHK 를 직렬화하지 못했습니다. CHK 가 유효하지 않을 수 있습니다"
            " (자세한 사유는 stderr 의 MappingCore 진단 참고).");
    }

    // MappingCore 가 쓰기에서 누락하는 STR 꼬리 데이터를 되살린다.
    std::string chkBytes = chk.str();
    restoreStrTailData(chkBytes, map.getStrTailData());

    // 대상이 .chk 면 MPQ 로 감싸지 않고 시나리오 자체를 쓴다.
    if (hasChkExtension(filePath))
    {
        std::ofstream out(filePath, std::ios::binary | std::ios::trunc);
        if (!out)
            return Result::failure("출력 파일을 열지 못했습니다: " + filePath);
        out.write(chkBytes.data(), static_cast<std::streamsize>(chkBytes.size()));
        if (!out.good())
            return Result::failure("CHK 를 쓰지 못했습니다: " + filePath);
        return Result::success();
    }

    std::error_code ec;
    const bool inPlace =
        !impl_->rebuildArchive &&
        !impl_->sourcePath.empty() &&
        std::filesystem::exists(filePath, ec) &&
        std::filesystem::equivalent(impl_->sourcePath, filePath, ec);

    // 다른 경로로 저장할 때는 원본 MPQ 를 먼저 복사한다.
    // 사운드 등 시나리오 밖의 에셋을 잃지 않기 위해서다.
    if (!inPlace)
    {
        std::filesystem::remove(filePath, ec);

        const bool sourceIsMpq =
            !impl_->sourcePath.empty() && !hasChkExtension(impl_->sourcePath) &&
            !impl_->rebuildArchive;

        if (sourceIsMpq)
        {
            std::filesystem::copy_file(
                impl_->sourcePath, filePath,
                std::filesystem::copy_options::overwrite_existing, ec);
            if (ec)
                return Result::failure("원본 MPQ 를 복사하지 못했습니다: " + ec.message());
        }
    }

    // 한 번의 쓰기. 시나리오가 들어갔는지, 소리가 다 들어갔는지 알려 준다.
    const auto writeArchive = [&](bool * scenarioIn, bool * soundsIn) -> Result {
        if (!map.MpqFile::open(filePath, /*readOnly*/ false, /*createIfNotFound*/ true))
            return Result::failure("MPQ 를 열지 못했습니다: " + filePath);

        std::stringstream finalChk(
            chkBytes, std::ios_base::in | std::ios_base::out | std::ios_base::binary);
        *scenarioIn = map.MpqFile::addFile(kScenarioChkPath, finalChk);

        // 시나리오 밖의 파일들(소리)을 여기서 손본다. 저장은 원본 MPQ 의
        // 복사본 위에서 이뤄지므로, 넣고 뺀 것을 다시 적용해야 한다.
        for (const std::string & path : impl_->pendingFileRemovals)
            map.MpqFile::removeFile(path);

        *soundsIn = true;
        for (const auto & [path, contents] : impl_->pendingFileAdds)
        {
            if (!map.MpqFile::addFile(path, contents, WavQuality::Uncompressed))
                *soundsIn = false;
        }

        map.MpqFile::setUpdatingListFile(true);
        map.MpqFile::close();
        return Result::success();
    };

    try
    {
        bool added = false;
        bool soundsOk = false;
        if (const Result opened = writeArchive(&added, &soundsOk); !opened)
            return opened;

        if (!added)
        {
            // 파일 목록을 지우고 자리를 딱 맞춰 둔 맵이 있다. 그런 아카이브는
            // StormLib 이 읽기 전용으로 붙잡아 시나리오를 갈아 끼울 수 없다.
            // 맵 안 소리를 챙긴 뒤 빈 아카이브에 다시 쓴다.
            collectArchiveSounds();

            std::error_code removeError;
            std::filesystem::remove(filePath, removeError);

            if (const Result retried = writeArchive(&added, &soundsOk); !retried)
                return retried;

            // 새 아카이브에는 시나리오와 트리거가 이름으로 찾는 소리만
            // 담긴다. 원본에 그 밖의 파일이 있었다면 이름을 알 수 없어
            // 옮기지 못한다 — 게임도 이름으로 찾으므로 쓰이지 않던
            // 파일이겠지만, 그래도 알려 줘야 한다.
            impl_->saveWarning =
                "이 맵은 아카이브가 손질되어 있어 통째로 새로 써서 "
                "저장했습니다. 시나리오와 트리거가 쓰는 소리는 그대로 "
                "옮겼지만, 이름을 알 수 없는 파일이 원본에 있었다면 "
                "옮기지 못했습니다.";
        }

        if (!added)
            return Result::failure("시나리오를 MPQ 에 넣지 못했습니다: " + filePath);
        if (!soundsOk)
            return Result::failure("소리 파일을 MPQ 에 넣지 못했습니다: " + filePath);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("맵을 저장하는 중 예외가 발생했습니다: ") + e.what());
    }
    catch (...)
    {
        return Result::failure("맵을 저장하는 중 알 수 없는 예외가 발생했습니다.");
    }

    return Result::success();
}

bool MapArchive::isOpen() const
{
    return impl_->isOpen();
}

void MapArchive::close()
{
    impl_ = std::make_unique<Impl>();
}

const std::string & MapArchive::sourcePath() const
{
    return impl_->sourcePath;
}

Result MapArchive::moveUnit(std::size_t unitIndex, std::uint16_t x, std::uint16_t y)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (unitIndex >= map.numUnits())
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");

        // 필드를 직접 쓰는 통로(edit 프록시)는 Scenario 내부 전용이라
        // 밖에서는 쓸 수 없다. 대신 public API 인 삭제+삽입으로 같은 결과를
        // 만든다 — 이쪽도 변경이 기록되므로 실행 취소가 성립한다.
        Chk::Unit unit = map.getUnit(unitIndex);
        unit.xc = x;
        unit.yc = y;
        map.deleteUnit(unitIndex);
        map.insertUnit(unitIndex, unit);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear(); // 새 편집이 들어오면 되돌린 이력은 버린다
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛을 옮기지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeUnit(std::size_t unitIndex)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (unitIndex >= map.numUnits())
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");
        map.deleteUnit(unitIndex);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛을 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::addUnit(std::uint16_t unitType, std::uint8_t owner,
                           std::uint16_t x, std::uint16_t y)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        Chk::Unit unit {};
        unit.type = Sc::Unit::Type(unitType);
        unit.owner = owner;
        unit.xc = x;
        unit.yc = y;
        unit.hitpointPercent = 100;
        unit.shieldPercent = 100;
        unit.energyPercent = 100;

        // 자원 유닛은 남은 양이 그래픽과 게임 양쪽에 영향을 준다.
        // StarCraft 의 기본값을 쓴다.
        switch (unitType)
        {
            case 176: case 177: case 178: // Mineral Field 1~3
                unit.resourceAmount = 1500;
                break;
            case 188: // Vespene Geyser
                unit.resourceAmount = 5000;
                break;
            default:
                break;
        }

        // 채워 넣은 값이 실제로 쓰이도록 "이 필드는 유효하다" 표시를 켠다.
        // 이 비트가 없으면 게임과 다른 에디터는 값을 무시하고 기본값을 쓴다 —
        // 미네랄을 놓고 남은 양을 1500 으로 적어도 0 으로 보인다.
        // setUnitProperties() 와 같은 잣대를 쓴다.
        unit.validFieldFlags |= Chk::Unit::ValidField::Owner
                              | Chk::Unit::ValidField::Hitpoints
                              | Chk::Unit::ValidField::Shields
                              | Chk::Unit::ValidField::Energy
                              | Chk::Unit::ValidField::Resources
                              | Chk::Unit::ValidField::Hangar;

        // classId 는 맵 안에서 유닛을 가리키는 번호다. 겹치지 않게 뒤에서 잇는다.
        std::uint32_t nextClassId = 0;
        for (std::size_t i = 0; i < map.numUnits(); ++i)
            nextClassId = std::max(nextClassId, map.getUnit(i).classId + 1);
        unit.classId = nextClassId;
        unit.relationClassId = nextClassId;

        map.addUnit(unit);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛을 놓지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::addSprite(std::uint16_t spriteType, std::uint8_t owner,
                             std::uint16_t x, std::uint16_t y, bool drawnAsSprite)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        Chk::Sprite sprite {};
        sprite.type = Sc::Sprite::Type(spriteType);
        sprite.owner = owner;
        sprite.xc = x;
        sprite.yc = y;
        sprite.flags = drawnAsSprite ? Chk::Sprite::toPureSpriteFlags(0)
                                     : Chk::Sprite::toSpriteUnitFlags(0);

        impl_->mapFile->addSprite(sprite);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("스프라이트를 놓지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeSprite(std::size_t spriteIndex)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        if (spriteIndex >= impl_->mapFile->numSprites())
            return Result::failure("스프라이트 번호가 범위를 벗어났습니다.");
        impl_->mapFile->deleteSprite(spriteIndex);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("스프라이트를 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::optional<MapArchive::SpriteProperties> MapArchive::spriteProperties(
    std::size_t spriteIndex) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        if (spriteIndex >= map.numSprites())
            return std::nullopt;

        const Chk::Sprite & sprite = map.getSprite(spriteIndex);

        SpriteProperties properties;
        properties.owner = sprite.owner;
        properties.drawnAsSprite = (sprite.flags & Chk::Sprite::SpriteFlags::DrawAsSprite) != 0;
        properties.disabled =
            (sprite.flags & Chk::Sprite::SpriteFlags::SpriteUnitDiabled) != 0;
        return properties;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setSpriteProperties(std::size_t spriteIndex,
                                       const SpriteProperties & properties)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (spriteIndex >= map.numSprites())
            return Result::failure("스프라이트 번호가 범위를 벗어났습니다.");

        Chk::Sprite sprite = map.getSprite(spriteIndex);
        sprite.owner = properties.owner;

        // 순수 스프라이트와 유닛 스프라이트는 플래그 묶음이 다르다.
        // MappingCore 의 변환기를 써서 짝이 맞게 만든다.
        sprite.flags = properties.drawnAsSprite
            ? Chk::Sprite::toPureSpriteFlags(sprite.flags)
            : Chk::Sprite::toSpriteUnitFlags(sprite.flags);

        // "꺼 둠"은 유닛 스프라이트에만 뜻이 있다.
        if (!properties.drawnAsSprite && properties.disabled)
            sprite.flags |= Chk::Sprite::SpriteFlags::SpriteUnitDiabled;

        map.deleteSprite(spriteIndex);
        map.insertSprite(spriteIndex, sprite);

        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("스프라이트를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setUnitOwner(std::size_t unitIndex, std::uint8_t owner)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (unitIndex >= map.numUnits())
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");
        Chk::Unit unit = map.getUnit(unitIndex);
        unit.owner = owner;
        map.deleteUnit(unitIndex);
        map.insertUnit(unitIndex, unit);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("소유자를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::placeIsomTerrain(GameGraphics & graphics,
                                    std::size_t pixelX, std::size_t pixelY,
                                    std::size_t terrainType,
                                    std::size_t brushExtent)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return Result::failure("게임 데이터가 준비되지 않았습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t tileWidth = map.getTileWidth();
        const std::size_t tileHeight = map.getTileHeight();
        if (pixelX >= tileWidth * 32 || pixelY >= tileHeight * 32)
            return Result::failure("좌표가 맵 범위를 벗어났습니다.");

        const Sc::Terrain::Tiles & tilesetData =
            scData->terrain.get(map.getTileset());

        // ISOM 은 타일 격자가 아니라 마름모 격자 위에서 움직인다.
        // 가로는 타일 두 칸이 마름모 한 칸이다(isomWidth = tileWidth/2 + 1).
        ScenarioIsomCache cache(map, map.getTileset(), tileWidth, tileHeight, tilesetData);

        // 마름모 격자는 타일 격자와 어긋나 있다. 직접 나누면 엉뚱한 칸이
        // 잡히므로 MappingCore 의 변환을 쓴다.
        const Chk::IsomDiamond diamond =
            Chk::IsomDiamond::fromMapCoordinates(pixelX, pixelY);
        if (!map.placeIsomTerrain(diamond, terrainType, brushExtent, cache))
            return Result::failure("그 자리에는 이 지형을 놓을 수 없습니다.");

        if (std::getenv("SPLASH_DEBUG_ISOM") != nullptr)
        {
            std::cerr << "    isom diamond=(" << diamond.x << "," << diamond.y << ")"
                      << " isomWH=" << cache.isomWidth << "x" << cache.isomHeight
                      << " changed=(" << cache.changedArea.left << "," << cache.changedArea.top
                      << ")-(" << cache.changedArea.right << "," << cache.changedArea.bottom << ")"
                      << " isomRects=" << map.read.isomRects.size()
                      << " editorTiles=" << map.read.editorTiles.size() << "\n";
        }

        // ISOM 을 고쳤으면 실제 타일로 펼쳐야 화면과 게임에 반영된다.
        map.updateTilesFromIsom(cache);

        // ISOM 한 번이 타일 여러 개를 바꾼다. 몇 액션이 생기는지 알 수 없어
        // 이력을 비운다 — 절반만 되돌리면 지형이 어긋난다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("지형을 놓지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setTile(std::size_t tileX, std::size_t tileY, std::uint16_t tileValue)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (tileX >= map.getTileWidth() || tileY >= map.getTileHeight())
            return Result::failure("타일 좌표가 맵 범위를 벗어났습니다.");

        // Scope::Both 는 MTXM 과 TILE 을 각각 고치므로 액션이 두 개 생긴다
        // (Scenario::setTile 이 create_action 을 두 번 호출한다).
        // TILE 섹션이 없는 맵에서는 하나만 생긴다.
        const bool hasEditorTiles =
            map.read.editorTiles.size() > (tileY * map.getTileWidth() + tileX);

        map.setTile(tileX, tileY, tileValue, Chk::Scope::Both);
        impl_->undoSteps.push_back(hasEditorTiles ? 2 : 1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("타일을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::linkUnits(std::size_t unitA, std::size_t unitB, bool addon)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (unitA == unitB)
        return Result::failure("같은 유닛끼리는 이을 수 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t count = map.numUnits();
        if (unitA >= count || unitB >= count)
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");

        Chk::Unit first = map.getUnit(unitA);
        Chk::Unit second = map.getUnit(unitB);

        // classId 는 맵 안에서 고유해야 한다. 없는 유닛에는 남는 번호를 준다.
        std::uint32_t nextClassId = 0;
        for (std::size_t i = 0; i < count; ++i)
            nextClassId = std::max(nextClassId, map.getUnit(i).classId);
        ++nextClassId;

        if (first.classId == 0)
            first.classId = nextClassId++;
        if (second.classId == 0)
            second.classId = nextClassId++;

        const std::uint16_t flag = addon ? Chk::Unit::RelationFlag::AddonLink
                                         : Chk::Unit::RelationFlag::NydusLink;

        first.relationFlags = flag;
        first.relationClassId = second.classId;
        second.relationFlags = flag;
        second.relationClassId = first.classId;

        // 유닛을 통째로 갈아 끼운다 — 지우고 넣는 두 액션이 한 편집이다.
        const std::size_t lower = std::min(unitA, unitB);
        const std::size_t upper = std::max(unitA, unitB);
        const Chk::Unit & lowerUnit = (lower == unitA) ? first : second;
        const Chk::Unit & upperUnit = (upper == unitA) ? first : second;

        map.deleteUnit(upper);
        map.insertUnit(upper, upperUnit);
        map.deleteUnit(lower);
        map.insertUnit(lower, lowerUnit);

        impl_->undoSteps.push_back(4);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛을 잇지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::unlinkUnit(std::size_t unitIndex)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t count = map.numUnits();
        if (unitIndex >= count)
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");

        Chk::Unit unit = map.getUnit(unitIndex);
        if (unit.relationFlags == 0)
            return Result::success(); // 이어진 것이 없다

        const std::uint32_t partnerClassId = unit.relationClassId;

        unit.relationFlags = 0;
        unit.relationClassId = 0;
        map.deleteUnit(unitIndex);
        map.insertUnit(unitIndex, unit);
        int actions = 2;

        // 짝도 함께 끊는다 — 한쪽만 끊으면 게임이 반쪽 연결을 본다.
        for (std::size_t i = 0; i < count; ++i)
        {
            if (i == unitIndex)
                continue;

            Chk::Unit other = map.getUnit(i);
            if (other.classId == 0 || other.classId != partnerClassId)
                continue;

            other.relationFlags = 0;
            other.relationClassId = 0;
            map.deleteUnit(i);
            map.insertUnit(i, other);
            actions += 2;
            break;
        }

        impl_->undoSteps.push_back(actions);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("연결을 끊지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::size_t MapArchive::addLocation(std::uint32_t left, std::uint32_t top,
                                    std::uint32_t right, std::uint32_t bottom,
                                    const std::string & name)
{
    if (!impl_->isOpen())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        Chk::Location location {};
        location.left = left;
        location.top = top;
        location.right = right;
        location.bottom = bottom;

        // 기본은 모든 높이를 잡는다 — 게임에서 가장 흔한 설정이다.
        location.elevationFlags = 0;

        const std::size_t index = map.addLocation(location);
        if (index == 0)
            return 0;

        if (!name.empty())
            map.setLocationName<RawString>(index, RawString(impl_->encode(name)));

        // 자리와 이름을 함께 넣으므로 실행 취소 단위를 세기 어렵다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
        return index;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

Result MapArchive::removeLocation(std::size_t locationIndex, bool force)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (locationIndex >= map.numLocations())
            return Result::failure("로케이션 번호가 범위를 벗어났습니다.");

        // Anywhere(64번)는 트리거가 단어로 가리키는 자리다.
        // force 없이 비우면 그 단어가 향할 칸이 사라지므로 거절한다.
        // force 면 칸만 비운다. 컴파일러는 이름이 없어도 Anywhere 를 64번으로 넣는다.
        if (locationIndex == Chk::LocationId::Anywhere && !force)
            return Result::failure("Anywhere 로케이션은 지울 수 없습니다.");

        map.deleteLocation(locationIndex, /*deleteOnlyIfUnused*/ !force);

        // 지워졌는지는 비어 있는지로 확인한다 — deleteLocation 은 쓰이는
        // 중이면 조용히 넘어간다.
        if (!map.isBlank(locationIndex))
        {
            return Result::failure(
                "트리거가 쓰고 있는 로케이션입니다. 그래도 지우려면 '쓰는 중이어도 지우기'를 켜세요.");
        }

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("로케이션을 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setLocationName(std::size_t locationIndex, const std::string & name)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (locationIndex >= map.numLocations())
            return Result::failure("로케이션 번호가 범위를 벗어났습니다.");

        map.setLocationName<RawString>(locationIndex, RawString(impl_->encode(name)));

        // 문자열 표를 건드리므로 실행 취소 단위를 세기 어렵다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("로케이션 이름을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setLocationElevationFlags(std::size_t locationIndex, std::uint16_t flags)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (locationIndex >= map.numLocations())
            return Result::failure("로케이션 번호가 범위를 벗어났습니다.");

        auto edit = map.create_action(ActionDescriptor::UpdateLocationRawFlags);
        edit->locations[locationIndex].elevationFlags = flags;

        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("로케이션 높이를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setLocationBounds(std::size_t locationIndex,
                                     std::uint32_t left, std::uint32_t top,
                                     std::uint32_t right, std::uint32_t bottom)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (locationIndex >= map.numLocations())
            return Result::failure("로케이션 번호가 범위를 벗어났습니다.");

        // Scenario::replaceLocation 은 이름과 달리 "빈 자리에 채우기"라
        // 이미 쓰이는 로케이션은 바꾸지 않는다. 좌표만 고치는 public API 가
        // 따로 없어, 변경 추적기에 직접 적는다 — MappingCore 가 안에서 하는
        // 일과 같다.
        auto edit = map.create_action(ActionDescriptor::MoveLocation);
        edit->locations[locationIndex].left = left;
        edit->locations[locationIndex].top = top;
        edit->locations[locationIndex].right = right;
        edit->locations[locationIndex].bottom = bottom;

        // 네 값을 각각 적으므로 액션도 그만큼 생긴다.
        impl_->undoSteps.push_back(4);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("로케이션을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setScenarioName(const std::string & name)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        impl_->mapFile->setScenarioName(RawString(impl_->encode(name)));
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("이름을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setScenarioDescription(const std::string & description)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        impl_->mapFile->setScenarioDescription(RawString(impl_->encode(description)));
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("설명을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::writeTiles(const std::vector<TileWrite> & writes)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (writes.empty())
        return Result::success();

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t width = map.getTileWidth();
        const std::size_t height = map.getTileHeight();

        int actions = 0;
        for (const TileWrite & write : writes)
        {
            if (write.x >= width || write.y >= height)
                continue;

            // Scope::Both 는 MTXM 과 TILE 을 각각 고치므로 액션이 두 개 생긴다.
            const bool hasEditorTiles =
                map.read.editorTiles.size() > (write.y * width + write.x);

            map.setTile(write.x, write.y, write.value, Chk::Scope::Both);
            actions += hasEditorTiles ? 2 : 1;
        }

        if (actions > 0)
        {
            // 한 번의 실행 취소로 붙여 넣은 것을 통째로 되돌린다.
            impl_->undoSteps.push_back(actions);
            impl_->redoSteps.clear();
        }
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("타일을 쓰지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setTileset(std::uint16_t tilesetId)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        impl_->mapFile->setTileset(Sc::Terrain::Tileset(tilesetId));
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("타일셋을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setDimensions(std::uint16_t width, std::uint16_t height)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (width == 0 || height == 0)
        return Result::failure("맵 크기는 0 이 될 수 없습니다.");

    try
    {
        impl_->mapFile->setDimensions(width, height);

        // 크기 변경은 여러 섹션을 한꺼번에 건드린다. 몇 액션이 생기는지
        // 알 수 없어 실행 취소 이력을 비운다 — 절반만 되돌리면 맵이 어긋난다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("크기를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

void MapArchive::mergeLastEdits(int count)
{
    if (count <= 1)
        return;

    int total = 0;
    for (int i = 0; i < count && !impl_->undoSteps.empty(); ++i)
    {
        total += impl_->undoSteps.back();
        impl_->undoSteps.pop_back();
    }
    if (total > 0)
        impl_->undoSteps.push_back(total);
}

std::optional<UnitProperties> MapArchive::unitProperties(std::size_t unitIndex) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        if (unitIndex >= map.numUnits())
            return std::nullopt;

        const Chk::Unit & unit = map.getUnit(unitIndex);
        UnitProperties properties;
        properties.owner = unit.owner;
        properties.hitpointPercent = unit.hitpointPercent;
        properties.shieldPercent = unit.shieldPercent;
        properties.energyPercent = unit.energyPercent;
        properties.resourceAmount = unit.resourceAmount;
        properties.hangarAmount = unit.hangarAmount;
        properties.stateFlags = unit.stateFlags;
        return properties;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setUnitProperties(std::size_t unitIndex,
                                     const UnitProperties & properties)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (unitIndex >= map.numUnits())
            return Result::failure("유닛 번호가 범위를 벗어났습니다.");

        Chk::Unit unit = map.getUnit(unitIndex);
        unit.owner = properties.owner;
        unit.hitpointPercent = properties.hitpointPercent;
        unit.shieldPercent = properties.shieldPercent;
        unit.energyPercent = properties.energyPercent;
        unit.resourceAmount = properties.resourceAmount;
        unit.hangarAmount = properties.hangarAmount;
        unit.stateFlags = properties.stateFlags;

        // 바꾼 값이 실제로 쓰이도록 "이 필드는 유효하다" 표시를 켠다.
        // 이 비트가 없으면 게임이 기본값을 쓴다.
        unit.validFieldFlags |= Chk::Unit::ValidField::Owner
                              | Chk::Unit::ValidField::Hitpoints
                              | Chk::Unit::ValidField::Shields
                              | Chk::Unit::ValidField::Energy
                              | Chk::Unit::ValidField::Resources
                              | Chk::Unit::ValidField::Hangar;
        unit.validStateFlags |= properties.stateFlags;

        map.deleteUnit(unitIndex);
        map.insertUnit(unitIndex, unit);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛 속성을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::undo()
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    if (impl_->undoSteps.empty())
        return Result::failure("되돌릴 편집이 없습니다.");

    try
    {
        const int steps = impl_->undoSteps.back();
        for (int i = 0; i < steps; ++i)
            impl_->mapFile->undoAction();

        impl_->undoSteps.pop_back();
        impl_->redoSteps.push_back(steps);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("되돌리지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::redo()
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    if (impl_->redoSteps.empty())
        return Result::failure("다시 실행할 편집이 없습니다.");

    try
    {
        const int steps = impl_->redoSteps.back();
        for (int i = 0; i < steps; ++i)
            impl_->mapFile->redoAction();

        impl_->redoSteps.pop_back();
        impl_->undoSteps.push_back(steps);
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("다시 실행하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<RawUnit> MapArchive::units() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;
    std::vector<RawUnit> out;

    try
    {
        const std::size_t count = map.numUnits();
        out.reserve(count);

        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Unit & unit = map.getUnit(i);
            RawUnit raw;
            raw.classId    = unit.classId;
            raw.x          = unit.xc;
            raw.y          = unit.yc;
            raw.type       = static_cast<std::uint16_t>(unit.type);
            raw.owner      = unit.owner;
            raw.stateFlags = unit.stateFlags;
            raw.resourceAmount = unit.resourceAmount;
            raw.hitpointPercent = unit.hitpointPercent;
            raw.shieldPercent = unit.shieldPercent;
            raw.energyPercent = unit.energyPercent;
            raw.hangarAmount = unit.hangarAmount;
            raw.relationFlags = unit.relationFlags;
            raw.relationClassId = unit.relationClassId;
            out.push_back(raw);
        }
    }
    catch (const std::exception &)
    {
        return out; // 읽은 데까지는 돌려준다
    }

    return out;
}

std::vector<RawSprite> MapArchive::sprites() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;
    std::vector<RawSprite> out;

    try
    {
        const std::size_t count = map.numSprites();
        out.reserve(count);

        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Sprite & sprite = map.getSprite(i);
            RawSprite raw;
            raw.type          = static_cast<std::uint16_t>(sprite.type);
            raw.x             = sprite.xc;
            raw.y             = sprite.yc;
            raw.owner         = sprite.owner;
            raw.flags         = sprite.flags;
            raw.drawnAsSprite = sprite.isDrawnAsSprite();
            out.push_back(raw);
        }
    }
    catch (const std::exception &)
    {
        return out;
    }

    return out;
}

std::vector<RawLocation> MapArchive::locations() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;
    std::vector<RawLocation> out;

    try
    {
        const std::size_t count = map.numLocations();
        out.reserve(count);

        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Location & location = map.getLocation(i);

            // 좌표가 전부 0 이고 이름도 없는 슬롯은 쓰이지 않는 자리다.
            // MRGN 은 항상 255개(또는 확장 시 더) 슬롯을 갖지만 대부분 비어 있다.
            if (location.isBlank())
                continue;

            RawLocation raw;
            raw.left           = location.left;
            raw.top            = location.top;
            raw.right          = location.right;
            raw.bottom         = location.bottom;
            raw.stringId       = location.stringId;
            raw.elevationFlags = location.elevationFlags;
            raw.index          = i;

            if (auto name = map.getLocationName<RawString>(i))
                raw.name = impl_->decode(*name);

            out.push_back(raw);
        }
    }
    catch (const std::exception &)
    {
        return out;
    }

    return out;
}

std::optional<std::string> MapArchive::triggerText(const GameGraphics & graphics) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return std::nullopt;

    try
    {
        // 인자 의미: 메모리를 주소로 표기할지, death table 오프셋, 빈 문자열 표기 방식.
        // Chkdraft 기본값과 맞춘다.
        TextTrigGenerator generator(false, 0);

        std::string text;
        // 템플릿은 Scenario 로만 인스턴스화되어 있다. MapFile 이 그것을
        // 상속하므로 기반 클래스로 넘긴다.
        const Scenario & scenario = *impl_->mapFile;
        if (!generator.generateTextTrigs(scenario, text, *scData))
            return std::nullopt;

        return impl_->decode(text);
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

namespace {

/// 트리거를 실행하는 플레이어들을 읽기 좋은 문장으로.
std::string describeOwners(const Chk::Trigger & trigger)
{
    // 앞 8개가 플레이어 1~8, 그 뒤는 All players 같은 특수 항목이다.
    std::string out;
    for (std::size_t i = 0; i < 8; ++i)
    {
        if (trigger.owners[i] == Chk::Trigger::Owned::Yes)
        {
            if (!out.empty())
                out += ", ";
            out += std::to_string(i + 1);
        }
    }

    if (trigger.owners[17] == Chk::Trigger::Owned::Yes) // All players
        return "모든 플레이어";

    return out.empty() ? std::string("(없음)") : ("플레이어 " + out);
}

} // namespace

std::optional<UpgradeSettings> MapArchive::upgradeSettings(std::uint16_t upgradeType) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Upgrade::Type(upgradeType);
        UpgradeSettings settings;

        settings.useDefaultCosts = map.upgradeUsesDefaultCosts(type);
        settings.baseMineralCost = map.getUpgradeBaseMineralCost(type);
        settings.mineralCostFactor = map.getUpgradeMineralCostFactor(type);
        settings.baseGasCost = map.getUpgradeBaseGasCost(type);
        settings.gasCostFactor = map.getUpgradeGasCostFactor(type);
        settings.baseResearchTime = map.getUpgradeBaseResearchTime(type);
        settings.researchTimeFactor = map.getUpgradeResearchTimeFactor(type);

        settings.defaultStartLevel =
            static_cast<std::uint8_t>(map.getDefaultStartUpgradeLevel(type));
        settings.defaultMaxLevel =
            static_cast<std::uint8_t>(map.getDefaultMaxUpgradeLevel(type));

        for (std::size_t player = 0; player < 12; ++player)
        {
            settings.playerUsesDefault[player] = map.playerUsesDefaultUpgradeLeveling(type, player);
            settings.startLevel[player] =
                static_cast<std::uint8_t>(map.getStartUpgradeLevel(type, player));
            settings.maxLevel[player] =
                static_cast<std::uint8_t>(map.getMaxUpgradeLevel(type, player));
        }
        return settings;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setUpgradeSettings(std::uint16_t upgradeType, const UpgradeSettings & settings)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Upgrade::Type(upgradeType);

        map.setUpgradeUsesDefaultCosts(type, settings.useDefaultCosts);
        if (!settings.useDefaultCosts)
        {
            map.setUpgradeBaseMineralCost(type, settings.baseMineralCost);
            map.setUpgradeMineralCostFactor(type, settings.mineralCostFactor);
            map.setUpgradeBaseGasCost(type, settings.baseGasCost);
            map.setUpgradeGasCostFactor(type, settings.gasCostFactor);
            map.setUpgradeBaseResearchTime(type, settings.baseResearchTime);
            map.setUpgradeResearchTimeFactor(type, settings.researchTimeFactor);
        }

        map.setDefaultStartUpgradeLevel(type, settings.defaultStartLevel);
        map.setDefaultMaxUpgradeLevel(type, settings.defaultMaxLevel);

        for (std::size_t player = 0; player < 12; ++player)
        {
            map.setPlayerUsesDefaultUpgradeLeveling(type, player, settings.playerUsesDefault[player]);
            if (!settings.playerUsesDefault[player])
            {
                map.setStartUpgradeLevel(type, player, settings.startLevel[player]);
                map.setMaxUpgradeLevel(type, player, settings.maxLevel[player]);
            }
        }

        // 여러 값을 한꺼번에 쓰므로 실행 취소 단위를 셀 수 없다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("업그레이드 설정을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::optional<TechSettings> MapArchive::techSettings(std::uint16_t techType) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Tech::Type(techType);
        TechSettings settings;

        settings.useDefaultCosts = map.techUsesDefaultSettings(type);
        settings.mineralCost = map.getTechMineralCost(type);
        settings.gasCost = map.getTechGasCost(type);
        settings.researchTime = map.getTechResearchTime(type);
        settings.energyCost = map.getTechEnergyCost(type);

        settings.defaultAvailable = map.techDefaultAvailable(type);
        settings.defaultResearched = map.techDefaultResearched(type);

        for (std::size_t player = 0; player < 12; ++player)
        {
            settings.playerUsesDefault[player] = map.playerUsesDefaultTechSettings(type, player);
            settings.available[player] = map.techAvailable(type, player);
            settings.researched[player] = map.techResearched(type, player);
        }
        return settings;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setTechSettings(std::uint16_t techType, const TechSettings & settings)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Tech::Type(techType);

        map.setTechUsesDefaultSettings(type, settings.useDefaultCosts);
        if (!settings.useDefaultCosts)
        {
            map.setTechMineralCost(type, settings.mineralCost);
            map.setTechGasCost(type, settings.gasCost);
            map.setTechResearchTime(type, settings.researchTime);
            map.setTechEnergyCost(type, settings.energyCost);
        }

        map.setDefaultTechAvailable(type, settings.defaultAvailable);
        map.setDefaultTechResearched(type, settings.defaultResearched);

        for (std::size_t player = 0; player < 12; ++player)
        {
            map.setPlayerUsesDefaultTechSettings(type, player, settings.playerUsesDefault[player]);
            if (!settings.playerUsesDefault[player])
            {
                map.setTechAvailable(type, player, settings.available[player]);
                map.setTechResearched(type, player, settings.researched[player]);
            }
        }

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("기술 설정을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

TriggerVocabulary MapArchive::triggerVocabulary(const GameGraphics & graphics) const
{
    TriggerVocabulary out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return out;

    try
    {
        const MapFile & map = *impl_->mapFile;
        const Scenario & scenario = map;

        TextTrigGenerator generator(false, 0);
        if (!generator.loadScenario(scenario, *scData))
            return out;

        // 이름표가 붙은 타입만 거둔다. 알 수 없는 번호는 생성기가 숫자를
        // 그대로 돌려주므로 글자가 섞였는지로 가린다.
        const auto named = [](const std::string & name) {
            return !name.empty() &&
                name.find_first_not_of("0123456789") != std::string::npos;
        };

        for (int i = 0; i < 256; ++i)
        {
            std::string name = generator.getConditionName(Chk::Condition::Type(i));
            if (named(name))
                out.conditions.push_back(std::move(name));
        }
        for (int i = 0; i < 256; ++i)
        {
            std::string name = generator.getActionName(Chk::Action::Type(i));
            if (named(name))
                out.actions.push_back(std::move(name));
        }

        const auto push = [&named](std::vector<std::string> & into, std::string name) {
            if (!named(name))
                return;
            if (std::find(into.begin(), into.end(), name) == into.end())
                into.push_back(std::move(name));
        };

        for (int i = 0; i < 12; ++i)
            push(out.constants, generator.getTrigNumericComparison(Chk::Condition::Comparison(i)));
        for (int i = 0; i < 12; ++i)
            push(out.constants, generator.getTrigNumericModifier(Chk::Trigger::ValueModifier(i)));
        for (int i = 0; i < 12; ++i)
            push(out.constants, generator.getTrigSwitchState(Chk::Trigger::ValueModifier(i)));
        for (int i = 0; i < 12; ++i)
            push(out.constants, generator.getTrigSwitchModifier(Chk::Trigger::ValueModifier(i)));
        for (int i = 0; i < 8; ++i)
            push(out.constants, generator.getTrigAllyState(Chk::Action::AllianceStatus(i)));
        for (int i = 0; i < 8; ++i)
            push(out.constants, generator.getTrigOrder(Chk::Action::Order(i)));
        for (int i = 0; i < 12; ++i)
            push(out.constants, generator.getTrigScoreType(Chk::Trigger::ScoreType(i)));
        for (int i = 0; i < 4; ++i)
            push(out.constants, generator.getTrigResourceType(Chk::Trigger::ResourceType(i)));
        for (int i = 0; i < 8; ++i)
            push(out.constants, generator.getTrigTextFlags(Chk::Action::Flags(i)));
        push(out.constants, generator.getTrigNumUnits(Chk::Action::NumUnits(0)));

        for (std::size_t i = 1; i <= map.numLocations(); ++i)
        {
            std::string name = impl_->decode(generator.getTrigLocation(i));
            if (!name.empty() && name != "No Location")
                push(out.locations, std::move(name));
        }
        for (std::size_t i = 0; i < 256; ++i)
            push(out.switches, impl_->decode(generator.getTrigSwitch(i)));
        for (int i = 0; i < int(Sc::Unit::TotalReferenceTypes); ++i)
            push(out.units, impl_->decode(generator.getTrigUnit(Sc::Unit::Type(i))));
        for (std::size_t i = 0; i < 27; ++i)
            push(out.players, impl_->decode(generator.getTrigPlayer(i)));
        for (std::size_t i = 0; i < scData->ai.numEntries(); ++i)
            push(out.scripts, generator.getTrigScript(Sc::Ai::ScriptId(scData->ai.getEntry(i).identifier)));
    }
    catch (const std::exception &)
    {
    }

    return out;
}

std::optional<UnitStats> MapArchive::unitStats(std::uint16_t unitType) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Unit::Type(unitType);
        UnitStats stats;
        stats.useDefault = map.unitUsesDefaultSettings(type);
        stats.hitpoints = map.getUnitHitpoints(type);
        stats.shields = map.getUnitShieldPoints(type);
        stats.armor = map.getUnitArmorLevel(type);
        stats.buildTime = map.getUnitBuildTime(type);
        stats.mineralCost = map.getUnitMineralCost(type);
        stats.gasCost = map.getUnitGasCost(type);

        stats.defaultBuildable = map.isUnitDefaultBuildable(type);
        for (std::size_t player = 0; player < 12; ++player)
        {
            stats.playerUsesDefault[player] = map.playerUsesDefaultUnitBuildability(type, player);
            stats.buildable[player] = map.isUnitBuildable(type, player);
        }
        return stats;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

std::optional<std::string> MapArchive::unitName(std::uint16_t unitType) const
{
    if (!impl_->isOpen())
        return std::nullopt;
    try
    {
        const MapFile & map = *impl_->mapFile;
        const auto type = Sc::Unit::Type(unitType);
        const std::size_t id = map.getUnitNameStringId(
            type, Chk::UseExpSection::Auto, Chk::Scope::Game);
        if (id == Chk::StringId::NoString)
            return std::nullopt;
        const auto stored = map.getString<RawString>(id, Chk::Scope::Game);
        if (!stored)
            return std::nullopt;
        const std::string decoded = impl_->decode(*stored);
        return decoded.empty() ? std::nullopt
                               : std::optional<std::string>(decoded);
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setUnitName(std::uint16_t unitType,
                               const std::optional<std::string> & name)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        MapFile & map = *impl_->mapFile;
        const auto type = Sc::Unit::Type(unitType);
        if (name)
        {
            // 게임 STR에만 기록하고 자동 문자열 재배치는 하지 않는다.
            map.setUnitName<RawString>(type, RawString(impl_->encode(*name)),
                                       Chk::UseExpSection::Both,
                                       Chk::Scope::Game, /*autoDefragment*/ false);
        }
        else
        {
            map.setUnitNameStringId(type, Chk::StringId::NoString,
                                    Chk::UseExpSection::Both, Chk::Scope::Game);
        }

        // UNIS/UNIx와 STR은 여러 바이트를 함께 바꾸므로 반쪽 undo를 허용하지 않는다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛 표시 이름을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setUnitStats(std::uint16_t unitType, const UnitStats & stats)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const auto type = Sc::Unit::Type(unitType);

        map.setUnitUsesDefaultSettings(type, stats.useDefault);
        if (!stats.useDefault)
        {
            map.setUnitHitpoints(type, stats.hitpoints);
            map.setUnitShieldPoints(type, stats.shields);
            map.setUnitArmorLevel(type, stats.armor);
            map.setUnitBuildTime(type, stats.buildTime);
            map.setUnitMineralCost(type, stats.mineralCost);
            map.setUnitGasCost(type, stats.gasCost);
        }

        map.setUnitDefaultBuildable(type, stats.defaultBuildable);
        for (std::size_t player = 0; player < 12; ++player)
        {
            map.setPlayerUsesDefaultUnitBuildability(type, player, stats.playerUsesDefault[player]);
            if (!stats.playerUsesDefault[player])
                map.setUnitBuildable(type, player, stats.buildable[player]);
        }

        // 여러 필드를 각각 기록한다. 몇 액션이 생기는지 세기 어려워 이력을
        // 비운다 — 절반만 되돌리면 능력치가 뒤섞인다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("유닛 능력치를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::optional<MapArchive::WeaponDamage> MapArchive::weaponDamage(std::uint16_t weapon) const
{
    if (!impl_->isOpen() || weapon >= 130)
        return std::nullopt;
    try
    {
        const MapFile & map = *impl_->mapFile;
        const auto type = static_cast<Sc::Weapon::Type>(weapon);
        WeaponDamage out;
        out.base = map.getWeaponBaseDamage(type, Chk::UseExpSection::Yes);
        out.bonus = map.getWeaponUpgradeDamage(type, Chk::UseExpSection::Yes);
        return out;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setWeaponDamage(std::uint16_t weapon, std::uint16_t baseDamage,
                                   std::uint16_t bonusDamage)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (weapon >= 130)
        return Result::failure("무기 번호가 UNIx 범위를 벗어났습니다.");
    try
    {
        MapFile & map = *impl_->mapFile;
        const auto type = static_cast<Sc::Weapon::Type>(weapon);
        // 브루드워 맵은 UNIx 만 쓴다. UNIS 원본 표는 무기 100개까지만 있다.
        map.setWeaponBaseDamage(type, baseDamage, Chk::UseExpSection::Yes);
        map.setWeaponUpgradeDamage(type, bonusDamage, Chk::UseExpSection::Yes);
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("무기 피해를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<MapString> MapArchive::strings() const
{
    std::vector<MapString> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t capacity = map.getCapacity();
        for (std::size_t id = 1; id <= capacity; ++id)
        {
            if (!map.stringStored(id))
                continue;

            auto text = map.getString<RawString>(id);
            if (!text)
                continue;

            MapString entry;
            entry.id = id;
            entry.text = impl_->decode(*text);
            entry.used = map.stringUsed(id);
            out.push_back(std::move(entry));
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setString(std::size_t stringId, const std::string & text)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        impl_->mapFile->replaceString(stringId, RawString(impl_->encode(text)));
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("문자열을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

const std::vector<PlayerColorInfo> & playerColors()
{
    // 게임이 쓰는 12가지 색. RGB 는 tunit.pcx 의 대표색에 가깝게 적었다.
    static const std::vector<PlayerColorInfo> kColors {
        {  0, "빨강",       244,   4,   4 },
        {  1, "파랑",        12,  72, 204 },
        {  2, "청록",        44, 180, 148 },
        {  3, "보라",       136,  64, 156 },
        {  4, "주황",       248, 140,  20 },
        {  5, "갈색",       112,  48,  20 },
        {  6, "흰색",       204, 224, 208 },
        {  7, "노랑",       252, 252,  56 },
        {  8, "초록",         8, 128,   8 },
        {  9, "연노랑",     252, 252, 124 },
        { 10, "연갈색",     184, 156, 124 },
        { 11, "하늘",        16, 152, 248 },
    };
    return kColors;
}

std::vector<PlayerSetting> MapArchive::playerSettings() const
{
    std::vector<PlayerSetting> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        // 12칸이지만 앞 8칸만 사람이 고를 수 있다. 나머지는 중립·구조물용이다.
        for (std::size_t player = 0; player < 12; ++player)
        {
            PlayerSetting setting;
            setting.race = static_cast<std::uint8_t>(map.getPlayerRace(player));
            setting.slotType = static_cast<std::uint8_t>(map.getSlotType(player));
            setting.force = (player < 8)
                ? static_cast<std::uint8_t>(map.getPlayerForce(player)) : 0;

            if (player < 8)
            {
                setting.color = static_cast<std::uint8_t>(map.getPlayerColor(player));

                // 리마스터 색을 묻는 함수들은 const 가 아니다(없으면 구역을
                // 만들어 넣기 때문이다). 읽기만 하므로 const 를 벗긴다.
                MapFile & mutableMap = const_cast<MapFile &>(map);
                setting.remasteredColors = mutableMap.isUsingRemasteredColors();
                if (setting.remasteredColors)
                {
                    setting.colorSetting =
                        static_cast<std::uint8_t>(mutableMap.getPlayerColorSetting(player));
                    const Chk::Rgb rgb = mutableMap.getPlayerCustomColor(player);
                    setting.customRed = rgb.red;
                    setting.customGreen = rgb.green;
                    setting.customBlue = rgb.blue;
                }
            }

            out.push_back(setting);
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setPlayerSetting(std::size_t player, const PlayerSetting & setting)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (player >= 12)
        return Result::failure("플레이어 번호가 범위를 벗어났습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        map.setPlayerRace(player, Chk::Race(setting.race));
        map.setSlotType(player, Sc::Player::SlotType(setting.slotType));
        if (player < 8)
            map.setPlayerForce(player, Chk::Force(setting.force));

        // 세 가지를 각각 기록하므로 액션도 그만큼 생긴다.
        impl_->undoSteps.push_back(player < 8 ? 3 : 2);
        impl_->redoSteps.clear();

        if (player < 8)
        {
            // 색은 별개의 구역(COLR/CRGB)이라 몇 액션이 생기는지 세기
            // 어렵다. 색까지 바꿀 때는 이력을 비운다.
            // COLR 은 하이브리드 이후 맵에만 있다. 오래된 맵에는 구역이
            // 없으므로 색을 바꾸기 전에 먼저 만들어 준다 — 그러지 않으면
            // 값을 써도 저장되지 않는다.
            if (!map.hasSection(Chk::SectionName::COLR))
            {
                map.addSaveSection(Chk::SectionName::COLR);
                for (std::size_t slot = 0; slot < 8; ++slot)
                    map.setPlayerColor(slot, Chk::PlayerColor(slot));
            }

            const auto before = static_cast<std::uint8_t>(map.getPlayerColor(player));
            bool touchedColor = false;

            if (before != setting.color)
            {
                map.setPlayerColor(player, Chk::PlayerColor(setting.color));
                touchedColor = true;
            }

            if (setting.remasteredColors)
            {
                if (!map.isUsingRemasteredColors())
                    map.upgradeToRemasteredColors();

                map.setPlayerColorSetting(player,
                    Chk::PlayerColorSetting(setting.colorSetting));

                Chk::Rgb rgb {};
                rgb.red = setting.customRed;
                rgb.green = setting.customGreen;
                rgb.blue = setting.customBlue;
                map.setPlayerCustomColor(player, rgb);
                touchedColor = true;
            }

            if (touchedColor)
            {
                impl_->undoSteps.clear();
                impl_->redoSteps.clear();
            }
        }
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("플레이어 설정을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<ForceSetting> MapArchive::forceSettings() const
{
    std::vector<ForceSetting> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        using Flags = Chk::ForceFlags;

        for (std::size_t force = 0; force < 4; ++force)
        {
            ForceSetting setting;

            if (auto name = map.getForceName<RawString>(Chk::Force(force)))
                setting.name = impl_->decode(*name);

            const std::uint8_t flags = map.getForceFlags(Chk::Force(force));
            setting.randomizeStartLocation = (flags & Flags::RandomizeStartLocation) != 0;
            setting.randomAllies = (flags & Flags::RandomAllies) != 0;
            setting.alliedVictory = (flags & Flags::AlliedVictory) != 0;
            setting.sharedVision = (flags & Flags::SharedVision) != 0;

            out.push_back(std::move(setting));
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setForceFlags(std::size_t force, const ForceSetting & setting)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (force >= 4)
        return Result::failure("세력 번호가 범위를 벗어났습니다.");

    try
    {
        using Flags = Chk::ForceFlags;

        std::uint8_t flags = 0;
        if (setting.randomizeStartLocation) flags |= Flags::RandomizeStartLocation;
        if (setting.randomAllies)           flags |= Flags::RandomAllies;
        if (setting.alliedVictory)          flags |= Flags::AlliedVictory;
        if (setting.sharedVision)           flags |= Flags::SharedVision;

        impl_->mapFile->setForceFlags(Chk::Force(force), flags);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("세력 설정을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<std::string> MapArchive::forceNames() const
{
    std::vector<std::string> out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        for (std::size_t force = 0; force < 4; ++force)
        {
            if (auto name = map.getForceName<RawString>(Chk::Force(force)))
                out.push_back(impl_->decode(*name));
            else
                out.push_back(std::string());
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

Result MapArchive::setForceName(std::size_t force, const std::string & name)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (force >= 4)
        return Result::failure("세력 번호가 범위를 벗어났습니다.");

    try
    {
        impl_->mapFile->setForceName(Chk::Force(force), RawString(impl_->encode(name)));
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("세력 이름을 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<TriggerSummary> MapArchive::triggerSummaries(const GameGraphics & graphics) const
{
    std::vector<TriggerSummary> out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    const MapFile & map = *impl_->mapFile;

    try
    {
        TextTrigGenerator generator(false, 0);
        const std::size_t count = map.numTriggers();
        out.reserve(count);

        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Trigger & trigger = map.getTrigger(i);

            TriggerSummary summary;
            summary.index = i;
            summary.players = describeOwners(trigger);
            summary.disabled = (trigger.flags & Chk::Trigger::Flags::Disabled) != 0;

            for (const auto & condition : trigger.conditions)
            {
                if (condition.conditionType != Chk::Condition::Type::NoCondition)
                    ++summary.conditions;
            }
            for (const auto & action : trigger.actions)
            {
                if (action.actionType != Chk::Action::Type::NoAction)
                    ++summary.actions;
            }

            // 무엇을 하는 트리거인지 한 줄로 보여 준다. 이름표는 텍스트
            // 생성기가 채우므로 그쪽에서 첫 동작 줄을 가져온다.
            if (scData != nullptr && summary.actions > 0)
            {
                std::string text;
                const Scenario & scenario = map;
                if (generator.generateTextTrigs(scenario, i, text, *scData))
                {
                    const std::size_t actionsAt = text.find("Actions:");
                    if (actionsAt != std::string::npos)
                    {
                        std::size_t lineStart = text.find_first_not_of(" \t\r\n",
                            actionsAt + std::strlen("Actions:"));
                        if (lineStart != std::string::npos)
                        {
                            std::size_t lineEnd = text.find_first_of(";\n", lineStart);
                            if (lineEnd == std::string::npos)
                                lineEnd = text.size();
                            summary.firstAction =
                                impl_->decode(text.substr(lineStart, lineEnd - lineStart));
                        }
                    }
                }
            }

            out.push_back(std::move(summary));
        }
    }
    catch (const std::exception &)
    {
    }

    return out;
}

std::optional<TriggerDetail> MapArchive::triggerDetail(std::size_t index,
                                                       const GameGraphics & graphics) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;

    try
    {
        if (index >= map.numTriggers())
            return std::nullopt;

        const Chk::Trigger & trigger = map.getTrigger(index);

        TriggerDetail detail;
        detail.flags = trigger.flags;
        for (std::size_t i = 0; i < 27 && i < Chk::Trigger::MaxOwners; ++i)
            detail.owners[i] = (trigger.owners[i] == Chk::Trigger::Owned::Yes);

        TextTrigGenerator generator(false, 0);

        // 이 트리거만의 텍스트. 자세히 고칠 때 쓰고, 조건·동작 목록도
        // 여기서 뽑는다 — 이름만 따로 물으면 인자가 빠져 "Bring" 처럼
        // 반쪽짜리가 되고, 이름표가 준비되지 않으면 숫자만 나온다.
        std::string text;
        const Scenario & scenario = map;
        if (generator.generateTextTrigs(scenario, index, text, *scData))
            detail.text = impl_->decode(text);

        // 텍스트는 다음 모양이다:
        //   Trigger("...")\n{\nConditions:\n\t...;\n\nActions:\n\t...;\n}
        // 탭으로 들여쓴 줄이 조건·동작 한 줄씩이다.
        const auto collect = [](const std::string & body,
                                std::vector<std::string> & out) {
            std::size_t start = 0;
            while (start < body.size())
            {
                std::size_t end = body.find('\n', start);
                if (end == std::string::npos)
                    end = body.size();

                std::string line = body.substr(start, end - start);
                start = end + 1;

                // 앞뒤 공백·탭을 걷어낸다.
                const auto first = line.find_first_not_of(" \t\r");
                if (first == std::string::npos)
                    continue;
                const auto last = line.find_last_not_of(" \t\r");
                line = line.substr(first, last - first + 1);

                if (line.empty() || line == "{" || line == "}")
                    continue;
                if (line.rfind("Trigger(", 0) == 0)
                    continue;
                // 트리거 사이 구분선 주석은 목록에 넣지 않는다.
                if (line.rfind("//", 0) == 0)
                    continue;

                // 끝의 세미콜론은 목록에서 군더더기다.
                if (!line.empty() && line.back() == ';')
                    line.pop_back();

                out.push_back(std::move(line));
            }
        };

        const std::size_t conditionsAt = detail.text.find("Conditions:");
        const std::size_t actionsAt = detail.text.find("Actions:");

        if (conditionsAt != std::string::npos)
        {
            const std::size_t from = conditionsAt + std::strlen("Conditions:");
            const std::size_t to = (actionsAt != std::string::npos && actionsAt > from)
                ? actionsAt : detail.text.size();
            collect(detail.text.substr(from, to - from), detail.conditions);
        }
        if (actionsAt != std::string::npos)
        {
            const std::size_t from = actionsAt + std::strlen("Actions:");
            collect(detail.text.substr(from), detail.actions);
        }

        return detail;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

// ------------------------------------------- 트리거 조건·액션의 인자 다루기

namespace {

/// 조건 구조체에서 필드 하나를 읽는다.
std::uint32_t readField(const Chk::Condition & condition, Chk::Condition::ArgField field)
{
    switch (field)
    {
        case Chk::Condition::ArgField::LocationId:    return condition.locationId;
        case Chk::Condition::ArgField::Player:        return condition.player;
        case Chk::Condition::ArgField::Amount:        return condition.amount;
        case Chk::Condition::ArgField::UnitType:      return std::uint32_t(condition.unitType);
        case Chk::Condition::ArgField::Comparison:    return std::uint32_t(condition.comparison);
        case Chk::Condition::ArgField::ConditionType: return std::uint32_t(condition.conditionType);
        case Chk::Condition::ArgField::TypeIndex:     return condition.typeIndex;
        case Chk::Condition::ArgField::Flags:         return condition.flags;
        case Chk::Condition::ArgField::MaskFlag:      return std::uint32_t(condition.maskFlag);
        case Chk::Condition::ArgField::NoField:       break;
    }
    return 0;
}

/// 조건 구조체의 필드 하나에 값을 쓴다.
void writeField(Chk::Condition & condition, Chk::Condition::ArgField field, std::uint32_t value)
{
    switch (field)
    {
        case Chk::Condition::ArgField::LocationId:    condition.locationId = value; break;
        case Chk::Condition::ArgField::Player:        condition.player = value; break;
        case Chk::Condition::ArgField::Amount:        condition.amount = value; break;
        case Chk::Condition::ArgField::UnitType:
            condition.unitType = Sc::Unit::Type(std::uint16_t(value)); break;
        case Chk::Condition::ArgField::Comparison:
            condition.comparison = Chk::Condition::Comparison(std::uint8_t(value)); break;
        case Chk::Condition::ArgField::ConditionType:
            condition.conditionType = Chk::Condition::Type(std::uint8_t(value)); break;
        case Chk::Condition::ArgField::TypeIndex:
            condition.typeIndex = std::uint8_t(value); break;
        case Chk::Condition::ArgField::Flags:
            condition.flags = std::uint8_t(value); break;
        case Chk::Condition::ArgField::MaskFlag:
            condition.maskFlag = Chk::Condition::MaskFlag(std::uint16_t(value)); break;
        case Chk::Condition::ArgField::NoField: break;
    }
}

std::uint32_t readField(const Chk::Action & action, Chk::Action::ArgField field)
{
    switch (field)
    {
        case Chk::Action::ArgField::LocationId:    return action.locationId;
        case Chk::Action::ArgField::StringId:      return action.stringId;
        case Chk::Action::ArgField::SoundStringId: return action.soundStringId;
        case Chk::Action::ArgField::Time:          return action.time;
        case Chk::Action::ArgField::Group:         return action.group;
        case Chk::Action::ArgField::Number:        return action.number;
        case Chk::Action::ArgField::Type:          return action.type;
        case Chk::Action::ArgField::ActionType:    return std::uint32_t(action.actionType);
        case Chk::Action::ArgField::Type2:         return action.type2;
        case Chk::Action::ArgField::Flags:         return action.flags;
        case Chk::Action::ArgField::Padding:       return action.padding;
        case Chk::Action::ArgField::MaskFlag:      return std::uint32_t(action.maskFlag);
        case Chk::Action::ArgField::NoField:       break;
    }
    return 0;
}

void writeField(Chk::Action & action, Chk::Action::ArgField field, std::uint32_t value)
{
    switch (field)
    {
        case Chk::Action::ArgField::LocationId:    action.locationId = value; break;
        case Chk::Action::ArgField::StringId:      action.stringId = value; break;
        case Chk::Action::ArgField::SoundStringId: action.soundStringId = value; break;
        case Chk::Action::ArgField::Time:          action.time = value; break;
        case Chk::Action::ArgField::Group:         action.group = value; break;
        case Chk::Action::ArgField::Number:        action.number = value; break;
        case Chk::Action::ArgField::Type:          action.type = std::uint16_t(value); break;
        case Chk::Action::ArgField::ActionType:
            action.actionType = Chk::Action::Type(std::uint8_t(value)); break;
        case Chk::Action::ArgField::Type2:         action.type2 = std::uint8_t(value); break;
        case Chk::Action::ArgField::Flags:         action.flags = std::uint8_t(value); break;
        case Chk::Action::ArgField::Padding:       action.padding = std::uint8_t(value); break;
        case Chk::Action::ArgField::MaskFlag:
            action.maskFlag = Chk::Action::MaskFlag(std::uint16_t(value)); break;
        case Chk::Action::ArgField::NoField: break;
    }
}

/// 이름이 붙은 값만 선택지로 삼는다. 이름표가 없으면 생성기가 숫자를
/// 그대로 돌려주므로 글자가 섞였는지로 가린다.
bool namedValue(const std::string & text)
{
    return !text.empty() && text.find_first_not_of("0123456789") != std::string::npos;
}

// --- EUD(메모리) 조건·액션 ---
//
// EUD 는 새 조건이 아니다. Deaths 조건의 플레이어 자리에 플레이어일 수
// 없는 큰 수를 넣으면 게임이 Deaths 표 밖의 메모리를 읽는다. MappingCore
// 는 그것을 Memory / Memory Masked 라는 가상 종류로 다루고, 텍스트 트리거
// 생성기와 컴파일러가 이미 그 이름을 알고 있다. 여기서도 같은 잣대를 써야
// 텍스트로 뽑았다 다시 넣을 때 어긋나지 않는다.

// 다만 이것은 **편집기가 Memory 줄로 보여 줄 것**만 가린다. 플레이어는 그대로
// 두고 유닛 번호를 표 밖으로 키운 EUD 는 텍스트에서도 Deaths 로 남으므로
// 여기 넣지 않는다. 맵이 쓰는 EUD 를 모두 세는 잣대는 eud::classifyDeaths 다.

using eud::kMemoryPlayerThreshold;

bool isMemoryCondition(const Chk::Condition & condition)
{
    return condition.conditionType == Chk::Condition::Type::Deaths &&
           condition.player > kMemoryPlayerThreshold;
}

bool isMemoryAction(const Chk::Action & action)
{
    return action.actionType == Chk::Action::Type::SetDeaths &&
           action.group > kMemoryPlayerThreshold;
}

/// 이 줄이 Deaths 표의 무엇을 건드리는지. Deaths 가 아니면 Table 로 본다.
eud::DeathsTarget deathsTarget(const Chk::Condition & condition)
{
    if (condition.conditionType != Chk::Condition::Type::Deaths)
        return eud::DeathsTarget::Table;
    return eud::classifyDeaths(condition.player, std::uint32_t(condition.unitType));
}

eud::DeathsTarget deathsTarget(const Chk::Action & action)
{
    if (action.actionType != Chk::Action::Type::SetDeaths)
        return eud::DeathsTarget::Table;
    return eud::classifyDeaths(action.group, action.type);
}

Chk::Condition::VirtualType conditionVirtualType(const Chk::Condition & condition)
{
    if (!isMemoryCondition(condition))
        return Chk::Condition::VirtualType(condition.conditionType);
    return condition.maskFlag == Chk::Condition::MaskFlag::Enabled
               ? Chk::Condition::VirtualType::MemoryMasked
               : Chk::Condition::VirtualType::Memory;
}

Chk::Action::VirtualType actionVirtualType(const Chk::Action & action)
{
    if (!isMemoryAction(action))
        return Chk::Action::VirtualType(action.actionType);
    return action.maskFlag == Chk::Action::MaskFlag::Enabled
               ? Chk::Action::VirtualType::SetMemoryMasked
               : Chk::Action::VirtualType::SetMemory;
}

/// 인자 자리표. 메모리 줄이면 가상 종류의 자리표를 쓴다 — 그래야 첫 자리가
/// "플레이어" 가 아니라 "메모리 위치" 로 읽힌다.
const Chk::Condition::Argument & conditionTextArg(const Chk::Condition & condition,
                                                  std::size_t argIndex)
{
    if (isMemoryCondition(condition))
        return Chk::Condition::getTextArg(conditionVirtualType(condition), argIndex);
    return Chk::Condition::getTextArg(condition.conditionType, argIndex);
}

const Chk::Action::Argument & actionTextArg(const Chk::Action & action,
                                            std::size_t argIndex)
{
    if (isMemoryAction(action))
        return Chk::Action::getTextArg(actionVirtualType(action), argIndex);
    return Chk::Action::getTextArg(action.actionType, argIndex);
}

std::string comparisonName(Chk::Condition::Comparison comparison)
{
    switch (comparison)
    {
        case Chk::Condition::Comparison::AtLeast: return "AtLeast";
        case Chk::Condition::Comparison::AtMost:  return "AtMost";
        case Chk::Condition::Comparison::Exactly: return "Exactly";
        case Chk::Condition::Comparison::Set:     return "Set";
        case Chk::Condition::Comparison::NotSet:  return "NotSet";
    }
    return std::to_string(std::uint32_t(comparison));
}

std::string modifierName(std::uint8_t modifier)
{
    switch (Chk::Trigger::ValueModifier(modifier))
    {
        case Chk::Trigger::ValueModifier::SetTo:    return "SetTo";
        case Chk::Trigger::ValueModifier::Add:      return "Add";
        case Chk::Trigger::ValueModifier::Subtract: return "Subtract";
        default: break;
    }
    return std::to_string(std::uint32_t(modifier));
}

std::string hexAddress(std::uint32_t address)
{
    char buffer[16] = {};
    std::snprintf(buffer, sizeof(buffer), "0x%08X", address);
    return buffer;
}

/// 묶음 플레이어의 이름. 자리가 하나로 정해지지 않아 주소 대신 적는다.
std::string playerGroupName(std::uint32_t player)
{
    static constexpr const char * kNames[] {
        "None", "Current Player", "Foes", "Allies", "Neutral Players", "All Players",
        "Force 1", "Force 2", "Force 3", "Force 4",
        "Unused 1", "Unused 2", "Unused 3", "Unused 4", "Non AV Players",
    };
    const std::size_t index = player - eud::kPlayers;
    return index < std::size(kNames) ? kNames[index] : std::to_string(player);
}

/// EUD 한 줄의 자리. 주소가 정해지면 주소, 아니면 "묶음, 유닛 번호".
std::string memoryPlaceText(std::uint32_t player, std::uint32_t unit)
{
    if (eud::isPlayerGroup(player))
        return playerGroupName(player) + ", 유닛 " + std::to_string(unit);
    return hexAddress(eud::addressFor(player, unit));
}

/// 자리·주소 칸을 채운다. 묶음이면 플레이어 1 의 자리를 적고 표시를 남긴다.
void fillEudPlace(EudUsage & usage, std::uint32_t player, std::uint32_t unit)
{
    usage.playerDependent = eud::isPlayerGroup(player);
    usage.epd = eud::epdForSlot(usage.playerDependent ? 0 : player, unit);
    usage.address = eud::addressForEpd(usage.epd);
}

std::string memoryConditionText(const Chk::Condition & condition)
{
    const bool masked = condition.maskFlag == Chk::Condition::MaskFlag::Enabled;
    std::string out = masked ? "MemoryMasked(" : "Memory(";
    out += memoryPlaceText(condition.player, std::uint32_t(condition.unitType));
    out += ", " + comparisonName(condition.comparison);
    out += ", " + std::to_string(condition.amount);
    if (masked)
        out += ", " + hexAddress(condition.locationId);
    out += ")";
    return out;
}

std::string memoryActionText(const Chk::Action & action)
{
    const bool masked = action.maskFlag == Chk::Action::MaskFlag::Enabled;
    std::string out = masked ? "SetMemoryMasked(" : "SetMemory(";
    out += memoryPlaceText(action.group, action.type);
    out += ", " + modifierName(action.type2);
    out += ", " + std::to_string(action.number);
    if (masked)
        out += ", " + hexAddress(action.locationId);
    out += ")";
    return out;
}

} // namespace

namespace {

/// 조건 인자 한 자리를 편집기가 쓸 수 있는 꼴로 푼다.
TriggerArg describeConditionArg(const TextTrigGenerator & generator,
                                const Chk::Condition & condition,
                                std::size_t argIndex,
                                const Scenario & scenario,
                                const Sc::Data & scData)
{
    using ArgType = Chk::Condition::ArgType;

    const Chk::Condition::Argument & argument = conditionTextArg(condition, argIndex);

    TriggerArg out;
    if (argument.type == ArgType::NoType)
        return out;

    out.value = readField(condition, argument.field);
    // 글자도 **우리가 고른 자리표**로 뽑아야 한다. 번호를 넘기는 오버로드는
    // 생성기가 condition.conditionType 으로 자리표를 다시 만드는데, EUD 줄은
    // 그것이 Deaths(플레이어·유닛·비교·수량) 라 한 칸씩 밀린다.
    out.text = generator.getConditionArgument(condition, argument);

    const auto addChoice = [&out](std::uint32_t value, std::string text) {
        if (!namedValue(text))
            return;
        out.choices.push_back(TriggerChoice{value, std::move(text)});
    };

    switch (argument.type)
    {
        case ArgType::Unit:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::UnitType;
            out.label = "유닛";
            for (int i = 0; i < int(Sc::Unit::TotalReferenceTypes); ++i)
                addChoice(std::uint32_t(i), generator.getTrigUnit(Sc::Unit::Type(i)));
            break;

        case ArgType::Location:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Location;
            out.label = "위치";
            for (std::size_t i = 0; i <= scenario.numLocations(); ++i)
                addChoice(std::uint32_t(i), generator.getTrigLocation(i));
            break;

        case ArgType::Player:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Player;
            out.label = "플레이어";
            for (std::size_t i = 0; i < 27; ++i)
                addChoice(std::uint32_t(i), generator.getTrigPlayer(i));
            break;

        case ArgType::Amount:
            out.kind = TriggerArgKind::Number;
            out.role = TriggerArgRole::Amount;
            out.label = "수량";
            break;

        case ArgType::NumericComparison:
        case ArgType::Comparison:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Comparison;
            out.label = "비교";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigNumericComparison(Chk::Condition::Comparison(i)));
            break;

        case ArgType::SwitchState:
            out.kind = TriggerArgKind::Choice;
            out.label = "스위치 상태";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigSwitchState(Chk::Trigger::ValueModifier(i)));
            break;

        case ArgType::ResourceType:
            out.kind = TriggerArgKind::Choice;
            out.label = "자원";
            for (int i = 0; i < 4; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigResourceType(Chk::Trigger::ResourceType(i)));
            break;

        case ArgType::ScoreType:
            out.kind = TriggerArgKind::Choice;
            out.label = "점수 종류";
            for (int i = 0; i < 12; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigScoreType(Chk::Trigger::ScoreType(i)));
            break;

        case ArgType::Switch:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Switch;
            out.label = "스위치";
            for (std::size_t i = 0; i < 256; ++i)
                addChoice(std::uint32_t(i), generator.getTrigSwitch(i));
            break;

        case ArgType::TypeIndex:
            out.kind = TriggerArgKind::Number;
            out.label = "종류 번호";
            out.maximum = 255;
            break;

        case ArgType::MemoryOffset:
            out.kind = TriggerArgKind::Number;
            out.role = TriggerArgRole::MemoryOffset;
            out.label = "메모리 위치 (EPD)";
            break;

        case ArgType::MemoryBitmask:
            out.kind = TriggerArgKind::Number;
            out.role = TriggerArgRole::MemoryBitmask;
            out.label = "비트마스크";
            break;

        default:
            // ConditionType·Flags·MaskFlag 는 편집기가 따로 다루므로 숨긴다.
            out.kind = TriggerArgKind::None;
            break;
    }

    (void)scData;
    return out;
}

/// 액션 인자 한 자리를 편집기가 쓸 수 있는 꼴로 푼다.
TriggerArg describeActionArg(const TextTrigGenerator & generator,
                             const Chk::Action & action,
                             std::size_t argIndex,
                             const Scenario & scenario,
                             const Sc::Data & scData)
{
    using ArgType = Chk::Action::ArgType;

    const Chk::Action::Argument & argument = actionTextArg(action, argIndex);

    TriggerArg out;
    if (argument.type == ArgType::NoType)
        return out;

    out.value = readField(action, argument.field);
    // 조건 쪽과 같은 까닭으로 자리표를 그대로 넘긴다.
    out.text = generator.getActionArgument(action, argument);

    const auto addChoice = [&out](std::uint32_t value, std::string text) {
        if (!namedValue(text))
            return;
        out.choices.push_back(TriggerChoice{value, std::move(text)});
    };

    switch (argument.type)
    {
        case ArgType::Location:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Location;
            out.label = "위치";
            for (std::size_t i = 0; i <= scenario.numLocations(); ++i)
                addChoice(std::uint32_t(i), generator.getTrigLocation(i));
            break;

        case ArgType::String:
            out.kind = TriggerArgKind::Text;
            out.label = "문자열";
            break;

        case ArgType::Sound:
            out.kind = TriggerArgKind::Sound;
            out.label = "소리 파일";
            break;

        case ArgType::Player:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Player;
            out.label = "플레이어";
            for (std::size_t i = 0; i < 27; ++i)
                addChoice(std::uint32_t(i), generator.getTrigPlayer(i));
            break;

        case ArgType::Unit:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::UnitType;
            out.label = "유닛";
            for (int i = 0; i < int(Sc::Unit::TotalReferenceTypes); ++i)
                addChoice(std::uint32_t(i), generator.getTrigUnit(Sc::Unit::Type(i)));
            break;

        case ArgType::NumUnits:
            // 0 은 "All" 이고 나머지는 개수다. 숫자로 두되 0 의 뜻을 적어 준다.
            out.kind = TriggerArgKind::Number;
            out.label = "유닛 수 (0=모두)";
            out.maximum = 255;
            break;

        case ArgType::CUWP:
            out.kind = TriggerArgKind::Number;
            out.label = "유닛 속성 번호";
            out.maximum = 63;
            break;

        case ArgType::TextFlags:
            out.kind = TriggerArgKind::Choice;
            out.label = "표시 방식";
            for (int i = 0; i < 8; ++i)
                addChoice(std::uint32_t(i), generator.getTrigTextFlags(Chk::Action::Flags(i)));
            break;

        case ArgType::Amount:
        case ArgType::Number:
            out.kind = TriggerArgKind::Number;
            out.label = "값";
            break;

        case ArgType::Percent:
            out.kind = TriggerArgKind::Number;
            out.label = "퍼센트";
            break;

        case ArgType::Duration:
            out.kind = TriggerArgKind::Number;
            out.label = "시간 (밀리초)";
            break;

        case ArgType::ScoreType:
            out.kind = TriggerArgKind::Choice;
            out.label = "점수 종류";
            for (int i = 0; i < 12; ++i)
                addChoice(std::uint32_t(i), generator.getTrigScoreType(Chk::Trigger::ScoreType(i)));
            break;

        case ArgType::ResourceType:
            out.kind = TriggerArgKind::Choice;
            out.label = "자원";
            for (int i = 0; i < 4; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigResourceType(Chk::Trigger::ResourceType(i)));
            break;

        case ArgType::StateMod:
            out.kind = TriggerArgKind::Choice;
            out.label = "상태";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigStateModifier(Chk::Trigger::ValueModifier(i)));
            break;

        case ArgType::NumericMod:
            out.kind = TriggerArgKind::Choice;
            out.label = "수정 방식";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigNumericModifier(Chk::Trigger::ValueModifier(i)));
            break;

        case ArgType::SwitchMod:
            out.kind = TriggerArgKind::Choice;
            out.label = "스위치 동작";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigSwitchModifier(Chk::Trigger::ValueModifier(i)));
            break;

        case ArgType::Switch:
            out.kind = TriggerArgKind::Choice;
            out.role = TriggerArgRole::Switch;
            out.label = "스위치";
            for (std::size_t i = 0; i < 256; ++i)
                addChoice(std::uint32_t(i), generator.getTrigSwitch(i));
            break;

        case ArgType::Order:
            out.kind = TriggerArgKind::Choice;
            out.label = "명령";
            for (int i = 0; i < 4; ++i)
                addChoice(std::uint32_t(i), generator.getTrigOrder(Chk::Action::Order(i)));
            break;

        case ArgType::AllyState:
            out.kind = TriggerArgKind::Choice;
            out.label = "동맹 상태";
            for (int i = 0; i < 4; ++i)
                addChoice(std::uint32_t(i),
                          generator.getTrigAllyState(Chk::Action::AllianceStatus(i)));
            break;

        case ArgType::Script:
            out.kind = TriggerArgKind::Choice;
            out.label = "AI 스크립트";
            for (std::size_t i = 0; i < scData.ai.numEntries(); ++i)
            {
                const std::uint32_t id = scData.ai.getEntry(i).identifier;
                addChoice(id, generator.getTrigScript(Sc::Ai::ScriptId(id)));
            }
            break;

        case ArgType::TypeIndex:
        case ArgType::SecondaryTypeIndex:
            out.kind = TriggerArgKind::Number;
            out.label = "종류 번호";
            out.maximum = 65535;
            break;

        case ArgType::MemoryOffset:
            out.kind = TriggerArgKind::Number;
            out.role = TriggerArgRole::MemoryOffset;
            out.label = "메모리 위치 (EPD)";
            break;

        case ArgType::MemoryBitmask:
            out.kind = TriggerArgKind::Number;
            out.role = TriggerArgRole::MemoryBitmask;
            out.label = "비트마스크";
            break;

        default:
            out.kind = TriggerArgKind::None;
            break;
    }

    return out;
}

} // namespace

namespace {

/// 소리 인자에 맵에 든 소리를 고를 수 있게 채운다. 목록에 없는 경로를
/// 직접 적는 길도 열어 두어야 하므로 kind 는 Sound 로 남긴다.
///
/// **부르는 차례가 중요하다** — 다른 선택지를 글자 옮김(decode)에 통과시킨
/// **뒤에** 불러야 한다. 여기서 붙이는 꼬리표는 이미 UTF-8 인 우리말이라,
/// 맵의 코드 페이지(CP949 등)로 한 번 더 옮기면 깨진다. 그래서 경로만
/// 여기서 옮기고 꼬리표는 그 뒤에 붙인다.
template <typename Decode>
void fillSoundChoices(TriggerArg & arg, const std::vector<MapArchive::MapSound> & sounds,
                      const Decode & decode)
{
    if (arg.kind != TriggerArgKind::Sound)
        return;

    for (const auto & sound : sounds)
    {
        if (sound.path.empty())
            continue;

        std::string label = decode(sound.path);
        // 확인하지 않았으면 아무 말도 하지 않는다. 없는 것과 모르는 것은
        // 다르다 — 모르면서 "맵에 없음" 이라고 적으면 뜻이 정반대가 된다.
        if (sound.archiveChecked && !sound.inArchive)
            label += "  (맵에 없음)";

        arg.choices.push_back(TriggerChoice{static_cast<std::uint32_t>(sound.stringId),
                                            std::move(label)});
    }
}

} // namespace

Result MapArchive::duplicateTrigger(std::size_t index)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numTriggers())
            return Result::failure("트리거 번호가 범위를 벗어났습니다.");

        // 문자열은 그대로 가리키게 둔다 — 같은 글자를 두 번 넣을 이유가 없고,
        // 한쪽을 고치면 어차피 새 문자열이 생긴다.
        const Chk::Trigger copy = map.getTrigger(index);
        map.insertTrigger(index + 1, copy);

        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 베끼지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::vector<TriggerElement> MapArchive::triggerConditions(std::size_t index,
                                                          const GameGraphics & graphics) const
{
    std::vector<TriggerElement> out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numTriggers())
            return out;

        const Scenario & scenario = map;
        TextTrigGenerator generator(false, 0);
        if (!generator.loadScenario(scenario, *scData))
            return out;

        const Chk::Trigger & trigger = map.getTrigger(index);
        for (std::size_t slot = 0; slot < Chk::Trigger::MaxConditions; ++slot)
        {
            const Chk::Condition & condition = trigger.conditions[slot];

            TriggerElement element;
            element.type = std::uint8_t(condition.conditionType);
            element.disabled = condition.isDisabled();
            element.name = impl_->decode(generator.getConditionName(condition.conditionType));
            element.memory = isMemoryCondition(condition);
            element.masked = element.memory &&
                             condition.maskFlag == Chk::Condition::MaskFlag::Enabled;
            element.typeKey = element.memory
                                  ? (element.masked ? kMemoryMaskedType : kMemoryType)
                                  : std::uint32_t(element.type);
            if (element.memory)
                element.name = element.masked ? "Memory Masked" : "Memory";

            if (condition.conditionType != Chk::Condition::Type::NoCondition)
            {
                std::string text = element.name + "(";
                bool first = true;
                for (std::size_t i = 0; i < Chk::Condition::MaxArguments; ++i)
                {
                    TriggerArg arg = describeConditionArg(generator, condition, i,
                                                          scenario, *scData);
                    if (arg.kind == TriggerArgKind::None)
                        continue;

                    arg.text = impl_->decode(arg.text);
                    arg.label = arg.label;
                    for (auto & choice : arg.choices)
                        choice.text = impl_->decode(choice.text);

                    if (!first)
                        text += ", ";
                    text += arg.text;
                    first = false;

                    element.args.push_back(std::move(arg));
                }
                text += ")";
                element.text = text;
            }

            out.push_back(std::move(element));
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::vector<TriggerElement> MapArchive::triggerActions(std::size_t index,
                                                       const GameGraphics & graphics) const
{
    std::vector<TriggerElement> out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numTriggers())
            return out;

        const Scenario & scenario = map;
        TextTrigGenerator generator(false, 0);
        if (!generator.loadScenario(scenario, *scData))
            return out;

        // 맵 안에 있는지까지 보여 주려면 확인해야 한다. MPQ 를 소리마다가
        // 아니라 한 번만 열기 때문에 큰 맵에서도 값이 눈에 띄지 않는다.
        const auto mapSounds = sounds(/*checkArchive*/ true);

        const Chk::Trigger & trigger = map.getTrigger(index);
        for (std::size_t slot = 0; slot < Chk::Trigger::MaxActions; ++slot)
        {
            const Chk::Action & action = trigger.actions[slot];

            TriggerElement element;
            element.type = std::uint8_t(action.actionType);
            element.disabled = action.isDisabled();
            element.name = impl_->decode(generator.getActionName(action.actionType));
            element.memory = isMemoryAction(action);
            element.masked = element.memory &&
                             action.maskFlag == Chk::Action::MaskFlag::Enabled;
            element.typeKey = element.memory
                                  ? (element.masked ? kMemoryMaskedType : kMemoryType)
                                  : std::uint32_t(element.type);
            if (element.memory)
                element.name = element.masked ? "Set Memory Masked" : "Set Memory";

            if (action.actionType != Chk::Action::Type::NoAction)
            {
                std::string text = element.name + "(";
                bool first = true;
                for (std::size_t i = 0; i < Chk::Action::MaxArguments; ++i)
                {
                    TriggerArg arg = describeActionArg(generator, action, i, scenario, *scData);
                    if (arg.kind == TriggerArgKind::None)
                        continue;

                    arg.text = impl_->decode(arg.text);
                    for (auto & choice : arg.choices)
                        choice.text = impl_->decode(choice.text);

                    // 소리 선택지는 글자 옮김을 마친 뒤에 붙인다 (위 주석 참고).
                    fillSoundChoices(arg, mapSounds, [this](const std::string & text) {
                        return impl_->decode(text);
                    });

                    if (!first)
                        text += ", ";
                    text += arg.text;
                    first = false;

                    element.args.push_back(std::move(arg));
                }
                text += ")";
                element.text = text;
            }

            out.push_back(std::move(element));
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::vector<TriggerChoice> MapArchive::conditionTypes(const GameGraphics & graphics) const
{
    std::vector<TriggerChoice> out;
    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (!impl_->isOpen() || scData == nullptr)
        return out;

    try
    {
        const Scenario & scenario = *impl_->mapFile;
        TextTrigGenerator generator(false, 0);
        if (!generator.loadScenario(scenario, *scData))
            return out;

        for (std::size_t i = 0; i < Chk::Condition::NumConditionTypes; ++i)
        {
            std::string name = generator.getConditionName(Chk::Condition::Type(i));
            if (namedValue(name))
                out.push_back(TriggerChoice{std::uint32_t(i), impl_->decode(name)});
        }

        // EUD. CHK 에는 Deaths 로 들어가지만 고르는 자리는 따로 둔다 —
        // SCMDraft 2 의 Memory 조건과 같은 모양새다.
        out.push_back(TriggerChoice{kMemoryType, "Memory (EUD)"});
        out.push_back(TriggerChoice{kMemoryMaskedType, "Memory Masked (EUD)"});
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::vector<TriggerChoice> MapArchive::actionTypes(const GameGraphics & graphics) const
{
    std::vector<TriggerChoice> out;
    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (!impl_->isOpen() || scData == nullptr)
        return out;

    try
    {
        const Scenario & scenario = *impl_->mapFile;
        TextTrigGenerator generator(false, 0);
        if (!generator.loadScenario(scenario, *scData))
            return out;

        for (std::size_t i = 0; i < Chk::Action::NumActionTypes; ++i)
        {
            std::string name = generator.getActionName(Chk::Action::Type(i));
            if (namedValue(name))
                out.push_back(TriggerChoice{std::uint32_t(i), impl_->decode(name)});
        }

        out.push_back(TriggerChoice{kMemoryType, "Set Memory (EUD)"});
        out.push_back(TriggerChoice{kMemoryMaskedType, "Set Memory Masked (EUD)"});
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::size_t MapArchive::deathsUnitGroupCount() const
{
    if (!impl_->isOpen())
        return 0;

    std::size_t count = 0;
    try
    {
        const MapFile & map = *impl_->mapFile;
        for (std::size_t index = 0; index < map.numTriggers(); ++index)
        {
            const Chk::Trigger & trigger = map.getTrigger(index);
            for (const auto & condition : trigger.conditions)
                count += deathsTarget(condition) == eud::DeathsTarget::UnitGroup;
            for (const auto & action : trigger.actions)
                count += deathsTarget(action) == eud::DeathsTarget::UnitGroup;
        }
    }
    catch (const std::exception &)
    {
    }
    return count;
}

std::vector<EudUsage> MapArchive::eudUsages() const
{
    std::vector<EudUsage> out;
    if (!impl_->isOpen())
        return out;

    try
    {
        const MapFile & map = *impl_->mapFile;
        for (std::size_t index = 0; index < map.numTriggers(); ++index)
        {
            const Chk::Trigger & trigger = map.getTrigger(index);

            for (std::size_t slot = 0; slot < Chk::Trigger::MaxConditions; ++slot)
            {
                const Chk::Condition & condition = trigger.conditions[slot];
                if (deathsTarget(condition) != eud::DeathsTarget::Memory)
                    continue;

                EudUsage usage;
                usage.triggerIndex = index;
                usage.slot = slot;
                usage.isCondition = true;
                usage.masked = condition.maskFlag == Chk::Condition::MaskFlag::Enabled;
                fillEudPlace(usage, condition.player, std::uint32_t(condition.unitType));
                usage.bitmask = usage.masked ? condition.locationId : 0xFFFFFFFFu;
                usage.amount = condition.amount;
                usage.text = memoryConditionText(condition);
                out.push_back(std::move(usage));
            }

            for (std::size_t slot = 0; slot < Chk::Trigger::MaxActions; ++slot)
            {
                const Chk::Action & action = trigger.actions[slot];
                if (deathsTarget(action) != eud::DeathsTarget::Memory)
                    continue;

                EudUsage usage;
                usage.triggerIndex = index;
                usage.slot = slot;
                usage.isCondition = false;
                usage.masked = action.maskFlag == Chk::Action::MaskFlag::Enabled;
                fillEudPlace(usage, action.group, action.type);
                usage.bitmask = usage.masked ? action.locationId : 0xFFFFFFFFu;
                usage.amount = action.number;
                usage.text = memoryActionText(action);
                out.push_back(std::move(usage));
            }
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

namespace {

/// 조건 하나를 고친 뒤 트리거를 다시 넣는다. MappingCore 는 트리거를
/// 통째로 다루므로, 지우고 넣는 두 액션이 한 편집이 된다.
template <typename Mutator>
Result mutateTrigger(MapFile & map, std::vector<int> & undoSteps, std::vector<int> & redoSteps,
                     std::size_t index, Mutator && mutate)
{
    if (index >= map.numTriggers())
        return Result::failure("트리거 번호가 범위를 벗어났습니다.");

    Chk::Trigger trigger = map.getTrigger(index);
    if (!mutate(trigger))
        return Result::failure("고칠 수 없는 자리입니다.");

    map.deleteTrigger(index);
    map.insertTrigger(index, trigger);
    undoSteps.push_back(2);
    redoSteps.clear();
    return Result::success();
}

} // namespace

namespace {

/// EUD 를 새로 만들 때 채워 둘 자리. 아무 자리나 넣으면 게임이 엉뚱한 곳을
/// 건드리므로, 건드려도 탈이 없고 눈에 잘 보이는 곳을 고른다 —
/// 플레이어 1 의 미네랄이다.
///
/// 셈은 eud::epdFor 에 맡긴다. 여기서 직접 나눗셈을 쓰면 부호를 놓치기 쉽고,
/// 그러면 같은 주소를 가리키되 값이 다른 EPD(1073730403 대 4294955875)가
/// 나와 손으로 넣은 EUD 와 글자가 달라진다. 게임은 둘 다 같은 자리로 읽지만
/// eudplib·EUD Book·SCMDraft 는 부호 있는 쪽(-11421)을 쓴다.
inline constexpr std::uint32_t kDefaultMemoryEpd = eud::epdFor(0x0057F0F0u);

} // namespace

Result MapArchive::setConditionMemory(std::size_t triggerIndex, std::size_t slot,
                                      const MemoryConditionSpec & spec)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (!eud::isAligned(spec.address))
        return Result::failure("주소가 네 바이트 경계가 아닙니다 — Deaths 로는 읽을 수 없습니다.");

    const std::uint32_t epd = eud::epdFor(spec.address);
    if (epd <= 28)
    {
        // 이 범위는 게임이 진짜 플레이어 번호로 읽는다. EUD 로 쓰면
        // Deaths 표 첫머리를 건드리게 되고, 편집기도 EUD 로 알아보지 못한다.
        return Result::failure("이 주소는 Deaths 표 첫머리라 EUD 로 쓸 수 없습니다.");
    }

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, spec, epd](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxConditions)
                return false;

            Chk::Condition fresh {};
            fresh.conditionType = Chk::Condition::Type::Deaths;
            fresh.player = epd;
            fresh.unitType = Sc::Unit::Type(0);
            fresh.comparison = Chk::Condition::Comparison(spec.comparison);
            fresh.amount = spec.amount;
            fresh.maskFlag = spec.masked ? Chk::Condition::MaskFlag::Enabled
                                         : Chk::Condition::MaskFlag::Disabled;
            fresh.locationId = spec.masked ? spec.bitmask : 0u;
            fresh.flags = Chk::Condition::getDefaultFlags(
                spec.masked ? Chk::Condition::VirtualType::MemoryMasked
                            : Chk::Condition::VirtualType::Memory);
            trigger.conditions[slot] = fresh;
            return true;
        });
}

Result MapArchive::setActionMemory(std::size_t triggerIndex, std::size_t slot,
                                   const MemoryActionSpec & spec)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    if (!eud::isAligned(spec.address))
        return Result::failure("주소가 네 바이트 경계가 아닙니다 — Deaths 로는 쓸 수 없습니다.");

    const std::uint32_t epd = eud::epdFor(spec.address);
    if (epd <= 28)
        return Result::failure("이 주소는 Deaths 표 첫머리라 EUD 로 쓸 수 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, spec, epd](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action fresh {};
            fresh.actionType = Chk::Action::Type::SetDeaths;
            fresh.group = epd;
            fresh.type = 0;
            fresh.type2 = spec.modifier;
            fresh.number = spec.amount;
            fresh.maskFlag = spec.masked ? Chk::Action::MaskFlag::Enabled
                                         : Chk::Action::MaskFlag::Disabled;
            fresh.locationId = spec.masked ? spec.bitmask : 0u;
            fresh.flags = Chk::Action::getDefaultFlags(
                spec.masked ? Chk::Action::VirtualType::SetMemoryMasked
                            : Chk::Action::VirtualType::SetMemory);
            trigger.actions[slot] = fresh;
            return true;
        });
}

Result MapArchive::setConditionType(std::size_t triggerIndex, std::size_t slot,
                                    std::uint32_t type)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    const bool memory = (type == kMemoryType || type == kMemoryMaskedType);
    const bool masked = (type == kMemoryMaskedType);
    if (!memory && type > 0xFF)
        return Result::failure("모르는 조건 종류입니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, type, memory, masked](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxConditions)
                return false;

            // 종류가 바뀌면 인자 자리의 뜻도 바뀐다. 남은 값이 엉뚱하게
            // 읽히지 않도록 비우고 기본 플래그를 새로 준다.
            Chk::Condition fresh {};
            if (memory)
            {
                // EUD 는 Deaths 로 들어간다. 플레이어 자리가 EPD 다.
                fresh.conditionType = Chk::Condition::Type::Deaths;
                fresh.player = kDefaultMemoryEpd;
                fresh.unitType = Sc::Unit::Type(0);
                fresh.comparison = Chk::Condition::Comparison::AtLeast;
                fresh.maskFlag = masked ? Chk::Condition::MaskFlag::Enabled
                                        : Chk::Condition::MaskFlag::Disabled;
                fresh.locationId = masked ? 0xFFFFFFFFu : 0u; // 마스크는 전부 켜 둔다
                fresh.flags = Chk::Condition::getDefaultFlags(
                    masked ? Chk::Condition::VirtualType::MemoryMasked
                           : Chk::Condition::VirtualType::Memory);
            }
            else
            {
                fresh.conditionType = Chk::Condition::Type(std::uint8_t(type));
                fresh.flags = Chk::Condition::getDefaultFlags(fresh.conditionType);
            }
            trigger.conditions[slot] = fresh;
            return true;
        });
}

Result MapArchive::setActionType(std::size_t triggerIndex, std::size_t slot,
                                 std::uint32_t type)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    const bool memory = (type == kMemoryType || type == kMemoryMaskedType);
    const bool masked = (type == kMemoryMaskedType);
    if (!memory && type > 0xFF)
        return Result::failure("모르는 동작 종류입니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, type, memory, masked](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action fresh {};
            if (memory)
            {
                fresh.actionType = Chk::Action::Type::SetDeaths;
                fresh.group = kDefaultMemoryEpd;
                fresh.type = 0;                                   // 유닛 자리는 쓰지 않는다
                fresh.type2 = std::uint8_t(Chk::Trigger::ValueModifier::SetTo);
                fresh.maskFlag = masked ? Chk::Action::MaskFlag::Enabled
                                        : Chk::Action::MaskFlag::Disabled;
                fresh.locationId = masked ? 0xFFFFFFFFu : 0u;
                fresh.flags = Chk::Action::getDefaultFlags(
                    masked ? Chk::Action::VirtualType::SetMemoryMasked
                           : Chk::Action::VirtualType::SetMemory);
            }
            else
            {
                fresh.actionType = Chk::Action::Type(std::uint8_t(type));
                fresh.flags = Chk::Action::getDefaultFlags(fresh.actionType);
            }
            trigger.actions[slot] = fresh;
            return true;
        });
}

Result MapArchive::setConditionArg(std::size_t triggerIndex, std::size_t slot,
                                   std::size_t argIndex, std::uint32_t value)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, argIndex, value](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxConditions)
                return false;

            Chk::Condition & condition = trigger.conditions[slot];

            // 편집기가 세는 인자 번호는 "쓰이는 자리" 기준이다. 빈 자리를
            // 건너뛰며 같은 번호를 찾는다.
            std::size_t seen = 0;
            for (std::size_t i = 0; i < Chk::Condition::MaxArguments; ++i)
            {
                const auto & argument = conditionTextArg(condition, i);
                if (argument.type == Chk::Condition::ArgType::NoType ||
                    argument.field == Chk::Condition::ArgField::NoField)
                    continue;

                if (seen == argIndex)
                {
                    writeField(condition, argument.field, value);
                    return true;
                }
                ++seen;
            }
            return false;
        });
}

Result MapArchive::setActionArg(std::size_t triggerIndex, std::size_t slot,
                                std::size_t argIndex, std::uint32_t value)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, argIndex, value](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action & action = trigger.actions[slot];

            std::size_t seen = 0;
            for (std::size_t i = 0; i < Chk::Action::MaxArguments; ++i)
            {
                const auto & argument = actionTextArg(action, i);
                if (argument.type == Chk::Action::ArgType::NoType ||
                    argument.field == Chk::Action::ArgField::NoField)
                    continue;

                if (seen == argIndex)
                {
                    writeField(action, argument.field, value);
                    return true;
                }
                ++seen;
            }
            return false;
        });
}

Result MapArchive::setActionArgText(std::size_t triggerIndex, std::size_t slot,
                                    std::size_t argIndex, const std::string & text)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        // 글자를 맵 문자열 표에 넣고, 그 번호를 인자에 적는다. 같은 글자가
        // 이미 있으면 그것을 다시 쓴다 — STR 이 쓸데없이 불어나지 않는다.
        const std::string encoded = impl_->encode(text);
        std::size_t stringId = map.findString(RawString(encoded));
        if (stringId == 0 || stringId == std::size_t(-1))
            stringId = map.addString(RawString(encoded));

        if (stringId == 0 || stringId == std::size_t(-1))
            return Result::failure("문자열을 넣지 못했습니다 (STR 이 가득 찼을 수 있습니다).");

        return setActionArg(triggerIndex, slot, argIndex, std::uint32_t(stringId));
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("문자열을 넣지 못했습니다: ") + e.what());
    }
}

Result MapArchive::setConditionDisabled(std::size_t triggerIndex, std::size_t slot, bool disabled)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, disabled](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxConditions)
                return false;

            Chk::Condition & condition = trigger.conditions[slot];
            if (condition.isDisabled() != disabled)
                condition.toggleDisabled();
            return true;
        });
}

Result MapArchive::setActionDisabled(std::size_t triggerIndex, std::size_t slot, bool disabled)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot, disabled](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action & action = trigger.actions[slot];
            if (action.isDisabled() != disabled)
                action.toggleDisabled();
            return true;
        });
}

Result MapArchive::removeCondition(std::size_t triggerIndex, std::size_t slot)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxConditions)
                return false;

            for (std::size_t i = slot; i + 1 < Chk::Trigger::MaxConditions; ++i)
                trigger.conditions[i] = trigger.conditions[i + 1];
            trigger.conditions[Chk::Trigger::MaxConditions - 1] = Chk::Condition {};
            return true;
        });
}

Result MapArchive::removeAction(std::size_t triggerIndex, std::size_t slot)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [slot](Chk::Trigger & trigger) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            for (std::size_t i = slot; i + 1 < Chk::Trigger::MaxActions; ++i)
                trigger.actions[i] = trigger.actions[i + 1];
            trigger.actions[Chk::Trigger::MaxActions - 1] = Chk::Action {};
            return true;
        });
}

Result MapArchive::moveCondition(std::size_t triggerIndex, std::size_t from, std::size_t to)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [from, to](Chk::Trigger & trigger) {
            if (from >= Chk::Trigger::MaxConditions || to >= Chk::Trigger::MaxConditions)
                return false;

            std::swap(trigger.conditions[from], trigger.conditions[to]);
            return true;
        });
}

Result MapArchive::moveAction(std::size_t triggerIndex, std::size_t from, std::size_t to)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateTrigger(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, triggerIndex,
        [from, to](Chk::Trigger & trigger) {
            if (from >= Chk::Trigger::MaxActions || to >= Chk::Trigger::MaxActions)
                return false;

            std::swap(trigger.actions[from], trigger.actions[to]);
            return true;
        });
}

// ------------------------------------------------------------ 미션 브리핑

std::vector<BriefingSummary> MapArchive::briefingSummaries(const GameGraphics & graphics) const
{
    std::vector<BriefingSummary> out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    const MapFile & map = *impl_->mapFile;

    try
    {
        BriefingTextTrigGenerator generator;
        const std::size_t count = map.numBriefingTriggers();
        out.reserve(count);

        for (std::size_t i = 0; i < count; ++i)
        {
            const Chk::Trigger & trigger = map.getBriefingTrigger(i);

            BriefingSummary summary;
            summary.index = i;
            summary.players = describeOwners(trigger);

            for (const auto & action : trigger.actions)
            {
                if (action.actionType != Chk::Action::Type::BriefingNoAction)
                    ++summary.actions;
            }

            // 첫 동작 한 줄은 텍스트 생성기에서 가져온다 — 이름표가 붙어야
            // "Display Speaking Portrait" 처럼 읽히기 때문이다.
            if (scData != nullptr && summary.actions > 0)
            {
                std::string text;
                const Scenario & scenario = map;
                if (generator.generateBriefingTextTrigs(scenario, i, text, *scData))
                {
                    const std::size_t bodyAt = text.find('{');
                    if (bodyAt != std::string::npos)
                    {
                        const std::size_t lineStart = text.find_first_not_of(" \t\r\n", bodyAt + 1);
                        if (lineStart != std::string::npos)
                        {
                            std::size_t lineEnd = text.find_first_of(";\n", lineStart);
                            if (lineEnd == std::string::npos)
                                lineEnd = text.size();
                            summary.firstAction =
                                impl_->decode(text.substr(lineStart, lineEnd - lineStart));
                        }
                    }
                }
            }

            out.push_back(std::move(summary));
        }
    }
    catch (const std::exception &)
    {
    }

    return out;
}

std::optional<BriefingDetail> MapArchive::briefingDetail(std::size_t index,
                                                        const GameGraphics & graphics) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return std::nullopt;

    const MapFile & map = *impl_->mapFile;

    try
    {
        if (index >= map.numBriefingTriggers())
            return std::nullopt;

        const Chk::Trigger & trigger = map.getBriefingTrigger(index);

        BriefingDetail detail;
        for (std::size_t i = 0; i < 27 && i < Chk::Trigger::MaxOwners; ++i)
            detail.owners[i] = (trigger.owners[i] == Chk::Trigger::Owned::Yes);

        BriefingTextTrigGenerator generator;
        std::string text;
        const Scenario & scenario = map;
        if (generator.generateBriefingTextTrigs(scenario, index, text, *scData))
            detail.text = impl_->decode(text);

        // 본문의 들여쓴 줄이 동작 하나씩이다.
        const std::size_t bodyAt = detail.text.find('{');
        if (bodyAt != std::string::npos)
        {
            std::size_t start = bodyAt + 1;
            while (start < detail.text.size())
            {
                std::size_t end = detail.text.find('\n', start);
                if (end == std::string::npos)
                    end = detail.text.size();

                std::string line = detail.text.substr(start, end - start);
                start = end + 1;

                const auto first = line.find_first_not_of(" \t\r");
                if (first == std::string::npos)
                    continue;
                line = line.substr(first);
                while (!line.empty() && (line.back() == '\r' || line.back() == ' '))
                    line.pop_back();

                if (line.empty() || line == "}" || line.rfind("//", 0) == 0)
                    continue;

                detail.actions.push_back(std::move(line));
            }
        }

        return detail;
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

std::optional<std::string> MapArchive::briefingText(const GameGraphics & graphics) const
{
    if (!impl_->isOpen())
        return std::nullopt;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return std::nullopt;

    try
    {
        BriefingTextTrigGenerator generator;
        std::string text;
        const Scenario & scenario = *impl_->mapFile;
        if (!generator.generateBriefingTextTrigs(scenario, text, *scData))
            return std::nullopt;

        return impl_->decode(text);
    }
    catch (const std::exception &)
    {
        return std::nullopt;
    }
}

Result MapArchive::setBriefingText(std::size_t index, const std::string & text,
                                   GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    auto * scData = static_cast<Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return Result::failure("게임 데이터가 준비되지 않았습니다.");

    try
    {
        if (index >= impl_->mapFile->numBriefingTriggers())
            return Result::failure("브리핑 번호가 범위를 벗어났습니다.");

        BriefingTextTrigCompiler compiler;
        std::string working = impl_->encode(text);
        Scenario & scenario = *impl_->mapFile;

        if (!compiler.compileBriefingTrigger(working, scenario, *scData, index))
            return Result::failure("브리핑 문법에 오류가 있습니다.");

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑을 컴파일하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setBriefingText(const std::string & text, GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    auto * scData = static_cast<Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return Result::failure("게임 데이터가 준비되지 않았습니다.");

    try
    {
        BriefingTextTrigCompiler compiler;
        std::string working = impl_->encode(text);
        Scenario & scenario = *impl_->mapFile;

        const std::size_t count = scenario.numBriefingTriggers();
        if (!compiler.compileBriefingTriggers(working, scenario, *scData, 0, count))
            return Result::failure("브리핑 문법에 오류가 있습니다.");

        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑을 컴파일하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

namespace {

/// 브리핑 동작의 인자 한 자리를 편집기가 쓸 수 있는 꼴로 푼다.
TriggerArg describeBriefingArg(const BriefingTextTrigGenerator & generator,
                               const Chk::Action & action,
                               std::size_t argIndex,
                               const Sc::Data & scData)
{
    using ArgType = Chk::Action::ArgType;

    const Chk::Action::Argument & argument =
        Chk::Action::getBriefingTextArg(action.actionType, argIndex);

    TriggerArg out;
    if (argument.type == ArgType::NoType)
        return out;

    out.value = readField(action, argument.field);
    out.text = generator.getBriefingActionArgument(action, argIndex);

    const auto addChoice = [&out](std::uint32_t value, std::string text) {
        if (!namedValue(text))
            return;
        out.choices.push_back(TriggerChoice{value, std::move(text)});
    };

    switch (argument.type)
    {
        case ArgType::String:
            out.kind = TriggerArgKind::Text;
            out.label = "문자열";
            break;

        case ArgType::Sound:
            out.kind = TriggerArgKind::Sound;
            out.label = "소리 파일";
            break;

        case ArgType::Unit:
            out.kind = TriggerArgKind::Choice;
            out.label = "초상화 유닛";
            for (int i = 0; i < int(Sc::Unit::TotalReferenceTypes); ++i)
                addChoice(std::uint32_t(i), generator.getBriefingTrigUnit(Sc::Unit::Type(i)));
            break;

        case ArgType::BriefingSlot:
            out.kind = TriggerArgKind::Choice;
            out.label = "자리";
            for (std::uint32_t i = 0; i < 4; ++i)
                addChoice(i, generator.getBriefingSlot(i));
            break;

        case ArgType::Duration:
            out.kind = TriggerArgKind::Number;
            out.label = "시간 (밀리초)";
            break;

        case ArgType::NumericMod:
            out.kind = TriggerArgKind::Choice;
            out.label = "수정 방식";
            for (int i = 0; i < 16; ++i)
                addChoice(std::uint32_t(i),
                          generator.getBriefingTrigNumericModifier(Chk::Trigger::ValueModifier(i)));
            break;

        case ArgType::Amount:
        case ArgType::Number:
            out.kind = TriggerArgKind::Number;
            out.label = "값";
            break;

        default:
            out.kind = TriggerArgKind::None;
            break;
    }

    (void)scData;
    return out;
}

} // namespace

std::vector<TriggerElement> MapArchive::briefingActions(std::size_t index,
                                                        const GameGraphics & graphics) const
{
    std::vector<TriggerElement> out;
    if (!impl_->isOpen())
        return out;

    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return out;

    const MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numBriefingTriggers())
            return out;

        const Scenario & scenario = map;
        BriefingTextTrigGenerator generator;
        if (!generator.loadScenario(scenario, *scData))
            return out;

        // 맵 안에 있는지까지 보여 주려면 확인해야 한다. MPQ 를 소리마다가
        // 아니라 한 번만 열기 때문에 큰 맵에서도 값이 눈에 띄지 않는다.
        const auto mapSounds = sounds(/*checkArchive*/ true);

        const Chk::Trigger & briefing = map.getBriefingTrigger(index);
        for (std::size_t slot = 0; slot < Chk::Trigger::MaxActions; ++slot)
        {
            const Chk::Action & action = briefing.actions[slot];

            TriggerElement element;
            element.type = std::uint8_t(action.actionType);
            element.disabled = action.isDisabled();
            element.name = impl_->decode(generator.getBriefingActionName(action.actionType));

            if (action.actionType != Chk::Action::Type::BriefingNoAction)
            {
                std::string text = element.name + "(";
                bool first = true;
                for (std::size_t i = 0; i < Chk::Action::MaxArguments; ++i)
                {
                    TriggerArg arg = describeBriefingArg(generator, action, i, *scData);
                    if (arg.kind == TriggerArgKind::None)
                        continue;

                    arg.text = impl_->decode(arg.text);
                    for (auto & choice : arg.choices)
                        choice.text = impl_->decode(choice.text);

                    // 소리 선택지는 글자 옮김을 마친 뒤에 붙인다 (위 주석 참고).
                    fillSoundChoices(arg, mapSounds, [this](const std::string & text) {
                        return impl_->decode(text);
                    });

                    if (!first)
                        text += ", ";
                    text += arg.text;
                    first = false;

                    element.args.push_back(std::move(arg));
                }
                text += ")";
                element.text = text;
            }

            out.push_back(std::move(element));
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

std::vector<TriggerChoice> MapArchive::briefingActionTypes(const GameGraphics & graphics) const
{
    std::vector<TriggerChoice> out;
    const auto * scData = static_cast<const Sc::Data *>(graphics.internalScData());
    if (!impl_->isOpen() || scData == nullptr)
        return out;

    try
    {
        const Scenario & scenario = *impl_->mapFile;
        BriefingTextTrigGenerator generator;
        if (!generator.loadScenario(scenario, *scData))
            return out;

        for (std::size_t i = 0; i < Chk::Action::NumBriefingActionTypes; ++i)
        {
            std::string name = generator.getBriefingActionName(Chk::Action::Type(i));
            if (namedValue(name))
                out.push_back(TriggerChoice{std::uint32_t(i), impl_->decode(name)});
        }
    }
    catch (const std::exception &)
    {
    }
    return out;
}

namespace {

/// 브리핑 트리거 하나를 고쳐 다시 넣는다.
template <typename Mutator>
Result mutateBriefing(MapFile & map, std::vector<int> & undoSteps, std::vector<int> & redoSteps,
                      std::size_t index, Mutator && mutate)
{
    if (index >= map.numBriefingTriggers())
        return Result::failure("브리핑 번호가 범위를 벗어났습니다.");

    Chk::Trigger briefing = map.getBriefingTrigger(index);
    if (!mutate(briefing))
        return Result::failure("고칠 수 없는 자리입니다.");

    map.deleteBriefingTrigger(index);
    map.insertBriefingTrigger(index, briefing);
    undoSteps.push_back(2);
    redoSteps.clear();
    return Result::success();
}

} // namespace

Result MapArchive::setBriefingActionType(std::size_t index, std::size_t slot, std::uint8_t type)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateBriefing(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, index,
        [slot, type](Chk::Trigger & briefing) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action fresh {};
            fresh.actionType = Chk::Action::Type(type);
            fresh.flags = Chk::Action::getBriefingDefaultFlags(fresh.actionType);
            briefing.actions[slot] = fresh;
            return true;
        });
}

Result MapArchive::setBriefingActionArg(std::size_t index, std::size_t slot,
                                        std::size_t argIndex, std::uint32_t value)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateBriefing(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, index,
        [slot, argIndex, value](Chk::Trigger & briefing) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            Chk::Action & action = briefing.actions[slot];

            std::size_t seen = 0;
            for (std::size_t i = 0; i < Chk::Action::MaxArguments; ++i)
            {
                const auto & argument = Chk::Action::getBriefingTextArg(action.actionType, i);
                if (argument.type == Chk::Action::ArgType::NoType ||
                    argument.field == Chk::Action::ArgField::NoField)
                    continue;

                if (seen == argIndex)
                {
                    writeField(action, argument.field, value);
                    return true;
                }
                ++seen;
            }
            return false;
        });
}

Result MapArchive::setBriefingActionArgText(std::size_t index, std::size_t slot,
                                            std::size_t argIndex, const std::string & text)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::string encoded = impl_->encode(text);
        std::size_t stringId = map.findString(RawString(encoded));
        if (stringId == 0 || stringId == std::size_t(-1))
            stringId = map.addString(RawString(encoded));

        if (stringId == 0 || stringId == std::size_t(-1))
            return Result::failure("문자열을 넣지 못했습니다 (STR 이 가득 찼을 수 있습니다).");

        return setBriefingActionArg(index, slot, argIndex, std::uint32_t(stringId));
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("문자열을 넣지 못했습니다: ") + e.what());
    }
}

Result MapArchive::removeBriefingAction(std::size_t index, std::size_t slot)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateBriefing(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, index,
        [slot](Chk::Trigger & briefing) {
            if (slot >= Chk::Trigger::MaxActions)
                return false;

            for (std::size_t i = slot; i + 1 < Chk::Trigger::MaxActions; ++i)
                briefing.actions[i] = briefing.actions[i + 1];
            briefing.actions[Chk::Trigger::MaxActions - 1] = Chk::Action {};
            return true;
        });
}

Result MapArchive::moveBriefingAction(std::size_t index, std::size_t from, std::size_t to)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    return mutateBriefing(*impl_->mapFile, impl_->undoSteps, impl_->redoSteps, index,
        [from, to](Chk::Trigger & briefing) {
            if (from >= Chk::Trigger::MaxActions || to >= Chk::Trigger::MaxActions)
                return false;

            std::swap(briefing.actions[from], briefing.actions[to]);
            return true;
        });
}

Result MapArchive::addBriefing()
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        // 빈 브리핑 한 줄. 아무도 보지 않는 상태로 시작하고, 플레이어는
        // 편집기에서 고른다.
        Chk::Trigger briefing {};
        impl_->mapFile->addBriefingTrigger(briefing);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑을 더하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeBriefing(std::size_t index)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        if (index >= impl_->mapFile->numBriefingTriggers())
            return Result::failure("브리핑 번호가 범위를 벗어났습니다.");

        impl_->mapFile->deleteBriefingTrigger(index);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑을 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::moveBriefing(std::size_t from, std::size_t to)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    try
    {
        const std::size_t count = impl_->mapFile->numBriefingTriggers();
        if (from >= count || to >= count)
            return Result::failure("브리핑 번호가 범위를 벗어났습니다.");

        impl_->mapFile->moveBriefingTrigger(from, to);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑 순서를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setBriefingOwners(std::size_t index, const std::array<bool, 27> & owners)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numBriefingTriggers())
            return Result::failure("브리핑 번호가 범위를 벗어났습니다.");

        Chk::Trigger briefing = map.getBriefingTrigger(index);
        for (std::size_t i = 0; i < 27 && i < Chk::Trigger::MaxOwners; ++i)
        {
            briefing.owners[i] = owners[i] ? Chk::Trigger::Owned::Yes
                                           : Chk::Trigger::Owned::No;
        }

        map.deleteBriefingTrigger(index);
        map.insertBriefingTrigger(index, briefing);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("브리핑 플레이어를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setTriggerOwners(std::size_t index, const std::array<bool, 27> & owners)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numTriggers())
            return Result::failure("트리거 번호가 범위를 벗어났습니다.");

        Chk::Trigger trigger = map.getTrigger(index);
        for (std::size_t i = 0; i < 27 && i < Chk::Trigger::MaxOwners; ++i)
        {
            trigger.owners[i] = owners[i] ? Chk::Trigger::Owned::Yes
                                          : Chk::Trigger::Owned::No;
        }

        map.deleteTrigger(index);
        map.insertTrigger(index, trigger);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("플레이어를 바꾸지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setTriggerEnabled(std::size_t index, bool enabled)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    MapFile & map = *impl_->mapFile;
    try
    {
        if (index >= map.numTriggers())
            return Result::failure("트리거 번호가 범위를 벗어났습니다.");

        Chk::Trigger trigger = map.getTrigger(index);
        if (enabled)
            trigger.flags &= ~std::uint32_t(Chk::Trigger::Flags::Disabled);
        else
            trigger.flags |= std::uint32_t(Chk::Trigger::Flags::Disabled);

        map.deleteTrigger(index);
        map.insertTrigger(index, trigger);
        impl_->undoSteps.push_back(2);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 켜고 끄지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::removeTrigger(std::size_t index)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        if (index >= impl_->mapFile->numTriggers())
            return Result::failure("트리거 번호가 범위를 벗어났습니다.");

        impl_->mapFile->deleteTrigger(index);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 지우지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::addTrigger()
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");
    try
    {
        Chk::Trigger trigger {};
        // 새 트리거는 플레이어 1이 실행하도록 둔다 — 아무도 실행하지 않는
        // 트리거는 만들어 놓고 잊기 쉽다.
        trigger.owners[0] = Chk::Trigger::Owned::Yes;

        impl_->mapFile->addTrigger(trigger);
        impl_->undoSteps.push_back(1);
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 더하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

namespace
{

/// `Switch("Switch 8", ...)` 처럼 빈칸이 든 기본 스위치 이름에서 빈칸을 뺀다.
///
/// MappingCore 의 parseSwitch 는 0 으로 채우지 않은 배열에 빈칸을 빼며 옮기고,
/// 끝 표시는 빼기 전 길이 자리에 적는다. 그 사이에 남은 찌꺼기가 숫자면
/// "Switch 8" 이 80번으로 읽힌다. 빈칸이 없으면 끝 표시가 제자리에 온다.
/// 화면에 내는 글은 건드리지 않게 스위치 조건·동작의 첫 인자만 고친다.
void compactSwitchNames(std::string & text)
{
    const auto isBlank = [](char c) { return c == ' ' || c == '\t'; };
    const auto isDigit = [](char c) { return c >= '0' && c <= '9'; };
    const auto wordAt = [&text](std::size_t at) {
        static constexpr std::string_view word = "switch";
        if (at + word.size() > text.size())
            return false;
        for (std::size_t i = 0; i < word.size(); ++i)
        {
            const char c = text[at + i];
            if ((c >= 'A' && c <= 'Z' ? char(c + 32) : c) != word[i])
                return false;
        }
        return true;
    };

    for (std::size_t open = text.find('('); open != std::string::npos;
         open = text.find('(', open + 1))
    {
        std::size_t nameEnd = open;
        while (nameEnd > 0 && isBlank(text[nameEnd - 1]))
            --nameEnd;
        if (nameEnd < 6 || !wordAt(nameEnd - 6))
            continue;

        std::size_t quote = open + 1;
        while (quote < text.size() && isBlank(text[quote]))
            ++quote;
        if (quote >= text.size() || text[quote] != '"' || !wordAt(quote + 1))
            continue;

        const std::size_t begin = quote + 7;
        std::size_t end = begin;
        std::string digits;
        while (end < text.size() && (text[end] == ' ' || isDigit(text[end])))
        {
            if (text[end] != ' ')
                digits += text[end];
            ++end;
        }
        // 숫자로 끝나지 않으면 사람이 지은 이름이다.
        if (end >= text.size() || text[end] != '"' || digits.empty())
            continue;
        text.replace(begin, end - begin, digits);
    }
}

} // namespace

Result MapArchive::setTriggerText(std::size_t index, const std::string & text,
                                  GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    auto * scData = static_cast<Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return Result::failure("게임 데이터가 준비되지 않았습니다.");

    try
    {
        if (index >= impl_->mapFile->numTriggers())
            return Result::failure("트리거 번호가 범위를 벗어났습니다.");

        TextTrigCompiler compiler(false, 0);
        // 편집기는 UTF-8 로 넘겨 준다. 맵이 쓰는 코드 페이지로 되돌려야
        // 게임이 같은 글자로 읽는다.
        std::string working = impl_->encode(text);
        compactSwitchNames(working);
        Scenario & scenario = *impl_->mapFile;

        if (!compiler.compileTrigger(working, scenario, *scData, index))
            return impl_->triggerTextFailure(text, *scData, index, index + 1, 1);

        // 컴파일은 TRIG 과 STR 을 함께 바꾼다. 몇 액션이 생기는지 알 수 없어
        // 이력을 비운다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 컴파일하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

Result MapArchive::setTriggerText(const std::string & text, GameGraphics & graphics)
{
    if (!impl_->isOpen())
        return Result::failure("열린 맵이 없습니다.");

    auto * scData = static_cast<Sc::Data *>(graphics.internalScData());
    if (scData == nullptr)
        return Result::failure("게임 데이터가 준비되지 않았습니다.");

    try
    {
        TextTrigCompiler compiler(false, 0);

        // 컴파일러는 문자열을 다듬으며 읽으므로 사본을 넘긴다. 맵이 쓰는
        // 코드 페이지로 되돌려 넘긴다.
        std::string working = impl_->encode(text);
        compactSwitchNames(working);
        Scenario & scenario = *impl_->mapFile;

        // 트리거 전체를 교체한다. 범위를 0~현재개수로 주면 그 구간이 새 내용이 된다.
        const std::size_t count = scenario.numTriggers();
        if (!compiler.compileTriggers(working, scenario, *scData, 0, count))
            return impl_->triggerTextFailure(text, *scData, 0, count);

        // 컴파일은 TRIG 과 STR 을 한꺼번에 바꾼다. 몇 액션이 생기는지 알 수
        // 없으므로, 실행 취소 단위로 묶지 않고 이력을 비운다 — 잘못 묶어
        // 엉뚱한 곳까지 되돌리는 것보다 안전하다.
        impl_->undoSteps.clear();
        impl_->redoSteps.clear();
    }
    catch (const std::exception & e)
    {
        return Result::failure(std::string("트리거를 컴파일하지 못했습니다: ") + e.what());
    }
    return Result::success();
}

std::size_t MapArchive::removeOutOfBounds()
{
    if (!impl_->isOpen())
        return 0;

    MapFile & map = *impl_->mapFile;
    try
    {
        const std::size_t unitsBefore = map.numUnits();
        const std::size_t doodadsBefore = map.numDoodads();

        map.removeOutOfBoundsUnits();
        map.removeOutOfBoundsDoodads();
        map.downsizeOutOfBoundsLocations();

        const std::size_t removed =
            (unitsBefore - map.numUnits()) + (doodadsBefore - map.numDoodads());

        if (removed > 0)
        {
            // 무엇이 몇 개 사라졌는지 되돌릴 수 있게 세어 둔다.
            impl_->undoSteps.push_back(static_cast<int>(removed));
            impl_->redoSteps.clear();
        }
        return removed;
    }
    catch (const std::exception &)
    {
    }
    return 0;
}

std::vector<std::uint16_t> MapArchive::underlyingTiles() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;

    try
    {
        const std::size_t width  = map.getTileWidth();
        const std::size_t height = map.getTileHeight();
        if (width == 0 || height == 0)
            return {};

        const auto & editorTiles = map.read.editorTiles;
        const bool usable =
            map.hasSection(Chk::SectionName::TILE) &&
            editorTiles.size() >= width * height &&
            std::any_of(editorTiles.begin(), editorTiles.end(),
                        [](std::uint16_t tile) { return tile != 0; });

        if (!usable)
            return terrainTiles();

        std::vector<std::uint16_t> out(width * height, 0);
        const std::size_t available = std::min(editorTiles.size(), out.size());
        for (std::size_t i = 0; i < available; ++i)
            out[i] = editorTiles[i];

        return out;
    }
    catch (const std::exception &)
    {
        return {};
    }
}

std::vector<std::uint16_t> MapArchive::terrainTiles() const
{
    if (!impl_->isOpen())
        return {};

    const MapFile & map = *impl_->mapFile;

    try
    {
        const std::size_t width  = map.getTileWidth();
        const std::size_t height = map.getTileHeight();
        if (width == 0 || height == 0)
            return {};

        // MTXM(게임용)이 화면에 실제로 나오는 지형이다. TILE(에디터용)은
        // 두대드를 걷어낸 밑 지형이라, 그쪽을 그리면 캠페인 맵의 절벽이며
        // 바위가 통째로 사라진다.
        //
        // 섹션이 없는 맵에서도 MappingCore 는 자리만 0 으로 채워 두므로,
        // 크기만 보고 고르면 지형이 검게 나온다. 섹션이 실제로 들어 있는지와
        // 내용이 비어 있지 않은지를 함께 보고 다른 쪽으로 내려간다.
        const auto & editorTiles = map.read.editorTiles;
        const auto & gameTiles   = map.read.tiles;

        const auto usable = [&](const std::vector<std::uint16_t> & tiles,
                                Chk::SectionName section) {
            return map.hasSection(section) && tiles.size() >= width * height &&
                   std::any_of(tiles.begin(), tiles.end(),
                               [](std::uint16_t tile) { return tile != 0; });
        };

        const auto & source = usable(gameTiles, Chk::SectionName::MTXM) ? gameTiles
                                                                       : editorTiles;

        std::vector<std::uint16_t> out(width * height, 0);
        const std::size_t available = std::min(source.size(), out.size());
        for (std::size_t i = 0; i < available; ++i)
            out[i] = source[i];

        return out;
    }
    catch (const std::exception &)
    {
        return {};
    }
}

RawMapInfo MapArchive::info() const
{
    RawMapInfo out;
    if (!impl_->isOpen())
        return out;

    const MapFile & map = *impl_->mapFile;

    try
    {
        if (auto name = map.getScenarioName<RawString>())
            out.scenarioName = impl_->decode(*name);
        if (auto desc = map.getScenarioDescription<RawString>())
            out.scenarioDescription = impl_->decode(*desc);

        out.tileWidth  = static_cast<std::uint16_t>(map.getTileWidth());
        out.tileHeight = static_cast<std::uint16_t>(map.getTileHeight());
        out.tilesetId  = static_cast<std::uint16_t>(map.getTileset());
        out.versionId  = static_cast<std::uint16_t>(map.getVersion());

        out.unitCount     = map.numUnits();
        out.locationCount = map.numLocations();
        out.triggerCount  = map.numTriggers();
        out.stringCount   = map.getCapacity();
        out.isProtected   = map.isProtected();
    }
    catch (const std::exception &)
    {
        // 메타데이터 일부를 못 읽어도 나머지는 그대로 돌려준다.
        // 열기 자체는 이미 성공했으므로 전체를 실패로 만들 이유가 없다.
    }

    return out;
}

} // namespace splash::io
