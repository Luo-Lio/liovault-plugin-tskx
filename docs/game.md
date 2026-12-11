# TSKX

## 资源键分类

`games/tskx/classify.py` 按 Addressables location key 的具体路径前缀分类资源。规则区分剧情、背景、角色素材、图鉴、语音和界面资源；更具体的目录规则优先于段级兜底。文件后缀还用于区分贴图、骨骼、音频、视频和文本等资源角色。

## 插件包内置目录快照

插件包可携带发布时生成的 `seed/` 目录快照，安装后由主程序发布为 `metadata` 代际。快照包含裁剪索引、`book`/`story`/`coverage`/`chara-table`、按代际重建的 `view` 文档、单位头像、播放器的 `native-ui/` 规格与贴图、章节标题清单与官方下载清单。未下载章节在 `story` 中标为 `download-pending` 且 `playable=false`，仍保留真实标题。官方 `story/catalog.json` 出现的章节即使只在本机 `libraryOnly` 里，也保留为待下载；没有部号的主线章补进「其他章节」，不会在打包快照时被当成本地专有章删掉。`seed` 数据不提交 Git，由 `tools/build_seed.py` 生成。

## 更新清单标准

`games/tskx/update.py` 把每次官方更新展开成单位级的资源清单，`dsv update` 负责生成报告并按需下载。更新入口由 `games/tskx/update_provider.py` 提供 light/full 模式、`light_payload` 与清单规则版本；共享契约在 `core/game_update_contract.py`。更新范围只认官方 catalog 重建的下载清单；`<game>/derived/book.json` 只提供单位名、已有称号与官方名单快照，离线快照不参与更新范围判断。

| 类别 | 必选 | 默认下载 | 官方路径 | 质量/层 |
| --- | --- | --- | --- | --- |
| `avatar` | 是 | 是 | `Sprites/Chara/**/chara_<unit>_*.png`、`chara_<unit>.png` | general/adult |
| `portrait` | 是 | 是 | `Characters/HighQuality/{general,adult}/ch_<unit>/` | HighQuality |
| `still` | 是 | 否 | `Stills/st_<unit>/` | general |
| `cutin` | 是 | 否 | `Cutin/Characters/HighQuality/{general,adult}/<unit>/` | HighQuality |
| `anim` | 是 | 否 | `GachaCharaAnim/HighQuality/{general,adult}/tf_<unit>/` | HighQuality |
| `story` | 新单位必选 | 否 | `Adventure/ImportChara/<unit>.chapter.asset` | 无层 |
| `voice` | 是 | 否 | `Sound/Voice/ImportChara/<unit>/` | 无层 |
| `bookVoice` | 是 | 否 | `Sound/Voice/<unit>/` | 无层 |
| `sd` | 否 | 否 | `CharactersSD/sd_<unit>/`、`Sisters/{HighQuality,LowQuality}/sd_<unit>/`、`Sprites/Chara/**/sd_<unit>_*.png` | HighQuality 优先 |

必选类别只认 `HighQuality`，`LowQuality` 即使存在也不进必选范围。X 层（`adult`）按类别单独记录：`cutin`、`anim`、`portrait`、`avatar` 都可能只有一般层或两套都有，清单里的 `x.present` 表示官方是否提供，`x.distinct` 用当前索引的 `source_bundles.sha256` 对比两层，尚未下载时记为 `null`。下载时不按播放层猜，选中哪个类别就连同该类别实际存在的 general/adult 键一起取。

称号从图鉴解析，`<game>/derived/book.json` 的 `unitName` 不因称号快照改写；`games/tskx/unit-titles.json` 只供更新盘点报告核对。这份快照按游戏内部 `unitId` 登记，带 Wiki 编号与角色名；实装日不进入派生记录。Wiki 编号与内部编号存在偏移，不能按编号换算，要以角色名与实装行人工对回。报告里图鉴已有的单位缺称号记 `error`；官方新增、图鉴尚未收录的单位缺称号只记 `warning`，不阻断更新。两边都有但字面不同记 `warning`。

常用命令（在 `LioVault/` 下运行）：

```text
python -m collector.cli update --check
python -m collector.cli update --refresh
python -m collector.cli update --download basic
python -m collector.cli update --download full --unit <单位号> --unit <单位号>
```

`--check` 只对比官方版本，退出码 0 表示最新、1 表示有更新或本地还没有清单。`--refresh` 先重建 `data/index/tskx/tskx.download.json`，再生成清单。`--download none` 只出报告；`basic` 下载头像与基本立绘；`full` 下载八个必选类别；`all` 再加 SD。`--unit` 只收窄下载范围，报告仍覆盖全部单位。称号快照缺省读 `games/tskx/unit-titles.json`，`--titles` 可换成另一份；快照只用于更新盘点报告的缺称号核对，不写回角色派生资料。图鉴已有单位缺称号仍记错误，官方新增、图鉴未收录的单位只记警告，不会静默忽略官方清单与库单位的数量差异。

清单写到 `data/reports/tskx/update-manifest.json`，收窄后的下载清单写到 `data/index/tskx/tskx.update.json`。新单位缺必选类别记 `error`；图鉴已有单位缺称号也记 `error`，图鉴未收录的新单位缺称号只记 `warning`。既有单位缺类别记 `warning`，让既有例外在报告里可见，但不阻断更新。资源库里仍有、官方下载清单没有的单位（例如旧代际留下的 6 位特殊号 `600102`）单独记 `not_in_catalog` 警告，仍留在盘点里；报告里的 `bookOnlyUnits` 与终端摘要会列出这组差异。下载完成后采集器会更新 `<game>/view/` 分片；观看层用的精简索引在 `<game>/derived/view/`，发布代际时由 `build_derived` 一并重建，不再需要单独跑 `build_view_index.py`（该工具保留作手工重建）。`tools/add_story.py` 与 `tools/import_offline.py` 不经过采集发布，跑完后要手工执行一次 `python -B tools/build_view_index.py --library-root <library-root>`，否则观看层仍读上一代的精简索引与语音、音轨分片。

## 更新后的图鉴与清单复用

TSKX 资源更新分两档：基础资料在服务启动后自动执行，之后每 6 小时复查，更新坞不再提供手动入口；完整资源在游戏页更新坞手动执行。任务会先刷新官方下载清单再重建派生。「基础资料」只取 `Assets/AssetBundles/Sprites/Chara/` 与 `Assets/Adventure/` 前缀，刷新角色头像与剧情章节脚本，让新角色和新剧情进入总览；「完整资源」先刷新完整官方主目录与声音目录，再执行全范围采集。两档发布前都按最终索引同代重建 `derived/book.json`、`derived/story.json`、`derived/view/` 与 `derived/view/availability.json`。完整官方 `unitResourceIds` 限定资源覆盖，目录还要求同号的官方单位记录、官方角色剧情章，或完整的官方角色美术佐证。美术佐证指不在 `Thumb_006` 下的单人头像 `chara_<单位>_2_1.png` 加 `Stills/st_<单位>` 或 `CharactersSD/sd_<单位>`（含 `Sprites/Chara` 下的 `sd_<单位>_*`）；`Thumb_006` 九宫格/缩略图永远不构成单人头像，因此 `1004001` 这类只有基础美术号的单位不进角色目录；美术佐证必须同时有有效单人头像和静帧或 SD 美术。角色总览也以官方清单为准：下载清单里已有完整角色美术、本代尚未下载的单位照样建卡，页面按 `availability` 显示「未入库」并保留下载按钮。只有头像、`ch` 立绘、Cutin 或语音的编号仍不算一套服装，敌人与 NPC 的实测反例 1900001、2001001、1001999、1006900 继续排除。派生 `book.json` 的 `source.officialUnitIds` 保存这次有效覆盖名单，资源包扫描与合并沿用同一份。社区名册不新增角色或补展示字段；图鉴与官方 UnitLister 提供生日、守护星和 CV。称号只从能按单位号核实的官方游戏资料取值，公告和仅供报告核对的称号快照不写回。没有当前完整覆盖时，不采信仅名册发现或明确 `not_in_catalog` 的行，也不沿用旧 `officialUnitIds`。已确认的角色资源或剧情尚未下载时仍保留入口。章节标题自动从官方 bundle 编译结果提取；编译失败、官方内容没有标题且上一代也没有主表标题时显示待补全，不把资源 ID 当标题。已知活动号的章节没有标题卡时，派生阶段按 `endscenario` 结尾边界分集，话数写成 `第N話`，更新时按话数沿用旧主表的场景名、ADV 标签与活动号；没有活动号的类别桶仍一资源一集。生成不了任何集时才沿用上一代目录，避免把活动章清空。重建还会把官方清单里该章的剧情语音并入 `assets.voice`，并移除没有对应官方 `st_`/`cutin` 组的默认占位，避免新章缺语音或旧章误报缺立绘。任务结束摘要列出角色变化、剧情变化与未下载章节。图鉴没有记录、只以角色剧情章出现的新单位，用该章编译程序里说话次数最多的人补显示名，主表 `CharacterName` 在空名时回填主名；图鉴语音从官方清单 `Sound/Voice/<单位>/` 生成，只取 `vo_c`，名称按后缀复用其他单位一致的图鉴名，没有名称来源的后缀标为「未命名语音（后缀）」，`vo_h`/`vo_z` 剧情语音不混入图鉴列表。新单位的角色号按 `1 + 3 位角色号 + 3 位服装号` 推导，同角色不同服装因此折进同一个角色组。基础资料更新后，1048004 这类单位直接显示 `マハムート`，不再停在编号或空名。

刷新官方下载清单时，只有 `source_asset_version` 与 `catalog_hash` 都相同，才会按 bundle 名继承上一份清单或当前代际索引里实测的 `bytes` 与 `sha256`。来源身份变化时不沿用旧摘要；更新会重新检查对应 bundle，避免同名但内容已变化的包被误判为可复用。索引没有包字节数时只补 SHA-256，复用判定比较包名与摘要。同一官方版本下重建清单时仍会恢复摘要，未变化的包继续满足增量复用条件，不会因为清单重建而重新导出整个范围。

## 角色资源可用性

`build_derived` 还会写 `derived/view/availability.json`，用官方下载清单判断每个 `unitResourceIds` 单位有哪些类别可下载。文档 `schema` 为 1，`source` 记录 `generation`、`asset_version` 与 `catalog_hash`，`units` 以单位号文本为键，值为 `sprite`、`cutin`、`anim`、`voice`、`story` 五个布尔字段：

- `sprite`：清单里有 `ch_<单位>`、`sd_<单位>` 或 `st_<单位>` 角色资源组。
- `cutin`：清单里有 `Cutin/Characters/.../<单位>/` 条目。
- `anim`：清单里有 `tf_<单位>` 动画组或该组键。
- `voice`：清单里有 `Sound/Voice/<单位>/` 或 `Sound/Voice/ImportChara/<单位>/` 条目。
- `story`：清单里有 `Adventure/ImportChara/<单位>.chapter.asset`。

这几项只说明官方是否提供，不表示本机已经下载。角色页优先按它决定下载入口：本机没有素材但 `availability` 声明存在时显示「未入库」并保留下载按钮；官方清单也没有时才显示「无」。`availability.json` 缺失或校验失败时退回本机 `ch/sd/st` 索引判断，旧代际页面仍能工作。单位名不写进这份文档；图鉴与主表仍是名称来源。

没有本地角色章节但 `story` 为真时，角色页用一条以 `chapterAsset` 标识、带 `characterId`、`assets` 为空对象、`episodes` 为空数组的占位章开放整章下载，不伪造剧情、语音或立绘条目，提交的 payload 只取章包；下载并重建派生后才出现真实分集。按角色或按剧情下载与完整更新共用同一套章节编译：缓存里的章包会生成 `story/<章节>.json` 并合并进 `derived/story.json`，未选中的章节保留上一代标题与 `download-pending` 状态，不会因为一次局部下载把目录标题清成占位文本。该占位章不放宽「仅 R18」——该选项仍要求本地已有可播放的 R18 集。

清单还记录 `rules_version`。分类规则变化时，即使官方 `source_asset_version` 没变，刷新清单也会重新解析目录并重投影。公开 CDN 不提供 `Assets/Shaders/` 与 `Assets/AssetBundles/Shaders/` 下的包，请求返回 403，分类器因此跳过 `Shaders` 段，清单里不再出现这些条目。`Assets/AssetBundles/Sprites/` 下的商店、横幅、推荐、扭蛋、登录奖励、活动入口等游戏原生界面贴图也跳过，观看层自绘界面，不依赖这些素材。

## 资源包导入

维护者可以分发完整库树资源包，让用户跳过逐个下载。导入包要求 `index/gNNNN.json`、`derived/book.json` 与 `derived/story.json`，`derived/titleband/` 可选；选择逻辑在 `games/tskx/import_package.py`。扫描按 `book.json` 的单位列表核对角色的实装证据；包内 `source.officialUnitIds` 有效时还要求命中这份名单。导入合并时以本机当前有效 `officialUnitIds` 为准，本机没有有效覆盖时才回退包内名单；空列表也是有效覆盖。两者都没有时不采信仅名册发现或明确 `not_in_catalog` 的行。分类为立绘、语音、剧情；剧情分组是主线与活动，按章计数。角色剧情会带入该单位的角色章节与章节 `assets` 引用的背景、音效、界面、cutin、スチル、台词语音与背景语音素材；选择分组按章节整包导入。R18 话与普通话在同一章内，不能只取其中一话，因此不提供「仅 R18」分类，也不支持界面素材分组。

导入后按新代际重建 `book.json`、`story.json` 与 `derived/view/{index,bookvoices,audio}.json`，标题卡规格与图片从包内复制。资源包导入不重建 `derived/view/availability.json`；文件缺失时页面按回退逻辑处理。只导入部分剧情时，主线的 `parts` 可以为空，页面会显示可读空态，不抛异常。格式与事务细节见[资源包导入](../../technical/resource-import.md)。

## 角色与剧情目录

角色总览按单位逐套服装出卡，不再把同一角色的多套服装折成一张卡。2026-11-24 的 g0079 库与社区名册合并后实测 149 个角色、304 套服装；这是旧口径，本轮起角色只按完整官方 `unitResourceIds` 过滤，社区名册不再并入，g0098 基础资料更新后为 149 个角色记录、299 套服装；1014005、1048004、1090003 三个新单位由角色章发现后按单位号补 `characterId`，折回各自角色组，页面不再多出 3 个只含单套服装的组。索引里只有头像、图鉴没有记录的编号（`1006002`、`1013003`、`1028002`、`1106002`、`1107003`、`1114002`）不再进单位表，避免同名占位卡和「未下载」误判；缺称号的真实单位显示「新服装（待补称号）」。标题下按全库实时统计角色组、服装套数与已下载/未下载套数，筛选（含收藏与下载状态）和搜索只改变列表，不改统计分母。每张卡显示角色名与服装名，观看层去掉角色名结尾的《…》后缀，搜索与 aria 仍用原名，数据不改；本机资源按这一套服装计算：立绘在本机有资源时显示「已入库」，`availability.sprite` 声明存在但未下载时显示「未入库」并保留下载入口，官方清单也没有时才显示「无」。动画按 `bc`/`ex` 与 `tf` 两套资源判定，两套齐全才显示「已入库」，只有一套仍显示「未入库」并保留下载入口，两项官方声明都没有时显示「无」。语音索引按需读取，读取期间显示「读取中…」，读取失败显示「未知」，部分可用时直接写可用条数（如 `64/94`）；本机没有语音条目但 `availability.voice` 为真时按「未入库」处理。剧情没有本地章节但 `availability.story` 为真时显示「未入库」，详情页用占位章开放整章下载。角色剧情章按单位号归属，每套服装各有自己的章节与素材清单；同角色换装时剧情列表随之切换，不拿主服装的章顶替。g0079 时的 305 套服装里 295 套有已编译的角色剧情；没有章节的 10 套由官方清单发现，剧情还没有对应的本地章包，社区名册不再补入单位。`1069003` 的章包已经下载并编译为 5 集，立绘、语音与动画 `tf` 也已入库，不再显示占位章或缺失态；搜索、收藏与排序都作用于单套服装，排序只按编号，可切换升降序。

2026-11-24 本轮角色列表、头像与立绘资格实测：总览无单人头像时保留编号占位，只标记头像缺失，立绘状态由资源轨独立显示；不使用 `Thumb_006` 或其他 `unitId` 的头像代替。批量立绘资格优先按 `availability.sprite` 判断，缺少该单位声明时回退当前 `unitId` 的真实 `ch`/`sd`/`st` 索引组。社区名册单位 `600102` 只保留在覆盖与更新报告数据中，不在角色总览、统计、搜索、筛选、批量候选与详情数据中，不映射或借用 `1006001` 的头像；搜索 0 项，打开 `#/characters/600102` 会重定向到角色总览。内置浏览器窄屏实测显示头像缺失占位。

2026-11-24 旧口径实测（历史记录，不代表当前导入规则）：当时角色总览只有 `implementationStatus="not_in_catalog"` 显示标记。完整官方主目录与声音目录的本机缓存快照版本与当时索引一致，含 590890 个合并 catalog keys、1023 个可识别单位资源 ID；`1002003`、`1003002` 命中，`600102`、`1004002`、`1020003` 缺席。当时 `unitResourceIds` 与 `source_asset_version`、`catalog_hash` 属于同一完整快照；字段缺失或无效表示覆盖未知，不得按空集推断。当时角色收录已按有效的完整 `unitResourceIds` 为准，名册记录不参与收录或展示资料补入；`_roster_discovered` 本身不构成收录资格，也不得补入或覆盖展示记录。当时覆盖确认缺席时写 `not_in_catalog`，命中或缺少有效覆盖证据时写 JSON `null`；`null` 或字段缺失均不显示标记。旧版 `book` 整体没有该字段时，Viewer 仅对 `600102`、`1004002`、`1020003` 做精确兼容。该标记只描述当时官方资源清单覆盖，不推断开发计划。2026-11-26 更正：上述 `not_in_catalog` 写入规则只适用于 2026-11-24 的旧数据与旧 Viewer 兼容；新生成路径不再依赖 `_roster_discovered` 写 `not_in_catalog`，新角色收录以当前有效的完整 `unitResourceIds` 为准，空列表也算有效覆盖。没有当前有效覆盖时清除旧 `source.officialUnitIds`，并排除仅名册发现与明确 `not_in_catalog` 的行。旧版 Viewer 的精确 ID 兼容仍保留。

2026-11-24 本轮验证摘要：`npm test` 694 项通过，`node --check viewer/app/games/tskx/page.js` 通过；Python 全量 pytest 2035 项通过、3 项因环境条件跳过。内置浏览器实测总览 149 个角色、304 套服装、`600102` 搜索 0 项且详情深链已按名册资格拒绝（跳回总览），并检查窄屏头像占位。`1067002` 显示 5/5 集可播放但素材待补。批量弹层已手动输入 `1002003`，确认仅匹配 1 个单位；无匹配词显示空态，清空后恢复完整名单，390px 视口下控件正常换行。

2026-11-26 角色收录与页面主题：完整官方 `unitResourceIds` 只记录素材覆盖；角色与服装目录另需同号的官方单位记录、角色剧情章或单人头像加静帧/SD 的完整角色美术，剧情别名不另计服装。派生 `book.json` 的 `source.officialUnitIds` 保存完整资源覆盖，资源包扫描与合并沿用这份范围。社区名册不再新增角色或补展示字段。图鉴与官方 UnitLister 的生日、守护星、CV 仍写进派生记录，UnitLister 补齐不再因基础字段齐全而整行跳过；角色详情页不再展示这组字段。Wiki release-dates 与社区来源上架时间停止导入，自动更新重建的派生记录不写 `release`，页面不再展示上架时间或提供按上架时间排序。TSKX 页面统一为星图档案主题，剧情与角色目录共用同一套颜色、表面层级与明暗配色。角色详情用一行切换角色，头像和当前角色名放在搜索入口，前后箭头快速换人；同角色的服装单独选择。

2026-11-29 实装日期调查与撤销：曾接入官方图鉴 `start_date`、按实装时间排序并在详情显示日期，后按维护者决定移除。该字段只存在于需要登录态的 `/api/book/list`；官方 CDN 的 `Master.book` 是空表，`Master.chapter` 只有 ADV 角色、背景与声音配置，`Assets/Debug/Json/unit_list.json` 是 2022 年的调试夹具，都没有单位实装日期。角色页只保留编号排序与升降序，不再提供收藏优先；日期与称号都只用官方图鉴，Wiki 快照不补展示字段。`1004007`、`1124003` 的 `unitName` 为空，卡片仍显示「新服装（待补称号）」；要补需重新抓取包含这两个单位的官方图鉴。

2026-11-29 页头图标与纸感主题：主页封面保持原来的浅紫星图底板和 1070×322 官方字标，不把新主视觉铺成封面。新的 5:4 主视觉（1402×1122）只取中央 760×760 区域，缩成 128×128 的 `icon.png`，供 TSKX 页头、主页侧栏、添加游戏弹窗与 favicon 共用。TSKX 正式页改用这套主视觉的纸白、洋红、冰蓝、靛紫与暖金，剧情页与角色页共用纸感表面；标题和数字用 Chakra Petch，正文用 Noto Sans SC。角色页排序仍只按编号，可切升降序。

总览卡使用该单位自身的图鉴头像（优先 `Thumb_005/L`，128px）铺满方形卡面；缺少图鉴头像时保留编号占位，立绘状态由资源轨单独显示；卡片不显示阵营、定位和稀有度。资源轨固定为四列状态点加一行缺口摘要：四类齐全写「资源齐全」，缺项写「剧情 5/5 · 素材待补」这类短句，完整说明保留在每个状态点的 `title` 与 `aria-label`，同一行的卡片不再因为某套服装缺资源而被撑高。批量下载弹层的「角色素材 / 剧情章节」改为等宽胶囊分段，选中态用浅洋红底和洋红文字，不再叠加内阴影或下划线。总览卡片不各自挂载 Spine 渲染上下文，立绘渲染只在详情页创建。页首工具条把更新坞（导入资源包、检查更新）与当前页面的批量下载、下载任务放在一起；角色页不再单独放导入入口，角色详情隐藏更新坞，只在剧情总览与角色总览保留。顶栏依次是「应用主页」、指向 `/tskx` 的游戏主页、剧情/角色模块导航和「切换游戏」菜单，菜单按 `registry.installed` 动态生成，只列已安装的其他游戏，当前库装有 `aoharu` 与 `dotabyss` 时列出这两项；不再把其他游戏常驻在顶栏。

剧情目录只保留主线与活动，角色剧情在角色详情查看。主线可按分部切换；部号缺失的章节归到「其他章节」，补录单独成组。活动分类不显示封面：索引里的 `event_logo_*` 是活动 logo，不是活动剧情封面，宁可不放也不拿别的图顶替；没有 `eventId` 的章节按资源前缀合并成类别条目，首页事件、活动剧情、Boss Rush、讨伐战、道具事件与特别剧情各占一条，同一类别下的多个 `chapterAsset` 留在该条目的分集列表里；没有已知前缀的章节仍单独成条，标题取官方目录或编译结果。官方清单中的章节尚未下载时目录显示「未下载」；打包快照时，官方 `story/catalog.json` 中出现的章节即使只在本机 `libraryOnly` 里也保留为待下载，没有部号的主线章补进「其他章节」，页面能直接看到。已下载但编译失败或没有标题卡时显示「待补全」，同时 `completionStatus`/`titleSource` 分别记录 `download-pending`、`compile-pending` 或 `title-pending`，不回退资源 ID。编译目录里的「待补全」「未下载」「标题待补全」只作占位，页面按空值处理并回退派生文档里的活动名或章节名，不能让它盖掉已有标题；已知活动号的章节按 `endscenario` 分段显示真实集数，常见 8–15 集，没有活动号的类别桶仍一资源一集。类目行可整类下载，任务把各 `chapterAsset` 与素材组合并成一个剧情 payload；跨多个资源的类目不进入按单章勾选的批量弹层。桌面布局把左侧章节栏、右侧播放区与分集栏锁在同一个固定高度（981px 以上为 `clamp(460px, 64vh, 640px)`），播放器撑满可用高度，舞台下方不再留大块空白；翻页、切换活动或集数多少都不改外框，两侧列表各自在框内滚动。手机竖屏保持播放区在上、分集列表在下；横屏（高度不超过 560px）时播放区与分集栏改为左右排列，角色详情的角色/服装栏收成可折叠区块，展开后角色切换与服装列表单列排列、服装条横向滚动，不再固定压住正文。搜索范围是当前主线分部或活动分类，每页显示 8 条，桌面目录与手机抽屉共用搜索词和页码。分页在总页数超过 7 时固定 7 个页码槽（首尾、当前页左右各一页与省略号），不足 7 页按实际页数显示，两侧另有上一页与下一页；桌面章节栏把 9 个槽位压到 22px 宽、间距 2px，箭头不再被裁切，页数变化时不跳动。URL 用 `storyArc`、`storyPart`、`storySearch` 和 `storyPage` 保存目录状态，同时保留 `import`、`debug` 等既有参数。章节全部集的剧情程序均可播放，且章节包、`assets` 引用的场景组与剧情语音都在观看层索引里时，才标为已下载、行尾显示对勾并跳过重复任务。剧本可播放但素材引用未齐时显示「可播放但素材待补」；`1067002` 的 5/5 表示可播放的剧集数，不代表素材齐全。若下载任务报 `SHA-256 不符`，说明官方换了资源包而本地下载清单还是旧哈希，任务面板会提示先「检查官方更新」刷新清单。页面查看层不提供 R18 筛选；主线与活动按整章或归类后的章包下载。角色详情的剧情下载菜单提供「整章剧情」与「仅 R18」，分集行只提供播放，不再提供单集下载按钮；批量下载选项包括语音、立绘、角色演出、整章剧情与仅 R18。「仅 R18」仍提交完整章节脚本包，只筛选可播放 R18 集引用的场景素材与剧情语音。角色剧情里的 R18 话没有独立封面，用该章静帧（`assets.still[0]`，如 `st_1002002`）的 Spine 首帧定格在播放器背景，并在选集列表的 R18 行放一张 64×36 的静帧缩略图；R18 集不显示场景副标题，列表、舞台与播放器统一写「第♥話」，普通集标题按内容完整换行；条目少时列表从顶部排列，不再把行拉满外框。静帧封面只作背景，不接收指针事件，舞台播放键保持在上层，选中 R18 话后仍能打开播放器。`assets.still` 为空的角色按 `st_<章节号>` 回退，新角色下载静帧后自动出封面。切换剧集或离开详情时立即销毁，避免常驻 WebGL 上下文。

已下载章节也会在批量下载与角色详情的剧情菜单中禁用，避免重复提交。批量弹层「剧情章节」的勾选条件只看合法资源名与至少一集，不再要求章节内已有可播放单集；空库首装只有目录快照时，整章可以直接提交下载，不必先走单集或角色下载。

角色剧情的章节 `assets` 现在同时记录剧本引用的台词语音与背景语音（`voice`、`bgvoice`）。派生阶段还会把官方清单里该章的剧情语音并入 `assets.voice`，并移除没有对应官方 `st_`/`cutin` 组的默认占位；新章因此能直接看到语音可下载，旧章也不再因为假占位报缺立绘。整章下载会连同这两类组一起提交，复用到的立绘、静帧与场景组也随任务入库，下载后按同一份索引判断状态。观看层按合并 overlay 后的 `SK_INDEX.entries` 判断剧情语音组是否已经下载：视觉素材齐全但语音缺失时，章节仍显示可补下载；只有剧情程序全部可播放、章节包、场景组与语音都在索引里，才标为已下载。角色页「语音」按钮下载 `Sound/Voice/<单位>/` 与 `ImportChara/<单位>/` 两段前缀，图鉴语音与剧情语音一次取齐。

2026-12-09 补齐章节素材范围。`games/tskx/story_assets.py` 的 `program_asset_refs` 现在同时收集 `bgm` 曲目、`still_` 图鉴静帧和 `chara` 剧情立绘：`ch_<单位号>_b/f` 直接归组，`bgevent` 的 `st_<单位号>` 与带机位台词按 `derived/chara-table.json` 的显示名映射补 `ch_<单位号>`，`bgse` 的 `bg_` 引用也回到背景组。章节与活动行的 `assets` 都带上这些组，活动行另有 `parts` 记录多个 `chapterAsset` 各自的素材，避免整类下载只发章节包。`tools/build_seed.py` 在生成快照时按 `story/<章节>.json` 重算一遍，旧库的派生文档即使还是旧口径，首装目录也能拿到完整清单。观看层的章节、单集与批量 payload 和完整性检查同步加入 `bgm`、`chara`、`picturebook`。下载 19章（MainScenario2019）实测 51 个素材组、330 个文件，播放到 238/238 不再出现「缺素材:BGM BGM_A013」或角色立绘缺口。

2026-12-08 本机真实库 g0112：活动目录 74 条，其中 70 个官方活动共 636 集，4 个没有活动号的类别桶共 46 集；全库 2654 集（主线 484、活动 682、角色 1488）。主线与角色章没有标题卡时，更新阶段从当前编译程序取 label 与后续指令来补回缺集：主线按 label 末两位核对话数，角色章把 `ch<单位号>` 与旧目录不带前缀的写法视作同一 label。`battle` 段、空 label 占位段和无法对应数字话数的旧集不补；旧目录的 15 个战斗段与 4 个空 label 占位段因此不再计入可播放集。

## 音频导出

包内语音与音效是 Vorbis（约 54–90 kbps），BGM 与背景语音是 PCM。UnityPy 只能交出解码后的 WAV，原样落盘会把语音放大约 13 倍，所以 `TskxModule.export_bundle` 按资源类别把 WAV 重编码成 AAC（语音 64 kbps、音效与背景语音 96 kbps、BGM 160 kbps），文件名改为 `.m4a`，资源键保持不变。已经是 Ogg 的音轨原样保留，不再编码。

编码依赖 `av`，失败会进入导出失败清单，不会写出未压缩替身。

## 空占位文本

`Assets/AssetBundles/Sound/Voice` 下有个别空 `TextAsset`（例如 `test.txt`）。对象在包里、内容确实为空，导出时按零字节文件落盘；不这样做的话，它们会被记成「对象缺失」，让库长期带着假缺口。`atlas` 与 `skel` 的空对象仍按缺失处理，避免拿空对象顶替真骨架。

## 视频与字体导出

视频字节不在 bundle 的对象里，而是放在同一个包内的 `CAB-*.resource` 流中；`VideoClip` 只记 `m_ExternalResources` 的流名、偏移与长度。`TskxModule.export_bundle` 按这三个字段切出原始 mp4（`role: video`），不转码，切出来的字节本身就是播放器能直接吃的文件。切片不含 `ftyp` 时记失败，不落盘。

字体同理：`Assets/Fonts` 下的 `.otf` 对应 Unity 的 `Font` 资产，原字体文件存在 `m_FontData` 里。导出时按清单文件名原样落盘（`role: font`），只校验 TTF/OTF 魔数。

旧下载清单可能把视频与字体记成 `other`，所以采集时会用当前分类器刷新选中条目的 `role`（`TskxModule.refresh_roles_from_classifier`）。不刷新的话，清单里记着 `other` 的字体永远轮不到字体分支。

## Utage 剧情数据

`games/tskx/module.py` 读取 Utage 的 `.chapter.asset` 与 `.book` 表格数据，并将识别出的行转换为结构化指令。多张表按 sheet 序号排序；未知命令、无效列和歧义标签会报错或进入覆盖诊断，不根据相邻行猜测运行时语义。

表格尾部超出表头的空单元格是 Excel 填充，不含信息，只记 `row_padding`。带值的尾列仍按致命溢出处理，除非它就是同行 `Text` 的改写稿：运行时按列名取值，这类尾列本来就不会被读到，记 `row_overflow_duplicate_text` 并按非致命处理。

尚未验证的命令语义和表格执行顺序会保留诊断标记，不能据此声称已完整还原原作演出。

## 角色名表与立绘解析

剧本里的角色名按「角色名-服装」组织，服装后缀有一百多种，而每个单位只入库 `m0` / `m1` 两套立绘。只靠后缀猜不出去掉对应哪一套，单单位角色甚至无法判断库里有没有这套衣服。官方 ADV 主表 `Assets/Adventure/Master.chapter.asset` 的 `settingList[0]` 记录角色名到骨架的映射：`CharacterName` 列是剧本显示名，`FileName` 列直接指向 `Characters/ch_<单位>/ch_<单位>_<变体>_SkeletonData.asset`。

`tools/tskx_chara_table.py` 从活动代际索引找到该包，解析主表后写出 `<库根>/derived/tskx/chara-table.json`，观看层通过 `/lib/derived/tskx/chara-table.json` 读取。文件只记名字、单位号、变体号与来源校验和：

完整自动更新在候选索引含有主表、缓存 bundle 的 SHA-256 与索引一致时重建这份表，写入当前活树的 `<game>/derived/chara-table.json`；观看层优先读这份随代际发布的副本，没有时才回退到库根 `derived/tskx/` 下的手工表。主表或缓存不可用时保留现有文件，不用未校验资源覆盖。这份表只用于资源解析，角色详情页不再展示其中的剧情名。派生重建时，若图鉴行的 `characterName` 为空，会用表中的主名（`-` 或 `（` 之前的部分）回填 `characterName`；图鉴已有名称优先，`unitName` 不改，主表也不参与角色收录资格判断。正式角色名与服装称号仍以图鉴字段为准。

```bash
cd LioVault
python -B tools/tskx_chara_table.py --library-root ../data/library-root --cache ../data/cache/tskx/bundle
```

播放页先查这张表，命中就按表里的单位号与变体取骨架。表里没有的名字或库中还没生成表时，退回原来的后缀启发式（`制服` 取 `m0`、`戦闘服` 取 `m1`）。表命中但骨架缺件时如实记缺，不拿同角色的默认服装顶替；官方 atlas 命名与单位号不一致时按实际文件名判断，不按编号猜。

## 角色头像与静态立绘

角色头像在 `Sprites/Chara` 下，供图鉴、角色卡、详情切换栏与服装列表使用。图鉴索引里的 `unitIcon` 只接受单人头像：优先 `Thumb_005/L` 的方形脸图，缺件时回退 `Thumb_003`，再回退 `Thumb_004/a` 与 `Thumb_001`；`Thumb_006` 是表情九宫格拼图，不参与头像选择。某个单位缺头像时按索引如实显示缺件，不用占位图冒充。

图鉴演出分四类，资源主要落在三套骨架上，每套都分 `general` 与 `adult` 两层。普通攻击 1/2 用 `Cutin/Characters/HighQuality/<层>/<单位>/bc_<单位>`，动画表通常是 `cut_1`、`cut_2`，收尾待机是 `wait_45F` 或 `wait_35F` 等变体。EX 用同目录的 `ex_<单位>`，通常有 `cut_1..cut_5`，部分骨架多一段 `cut_6`。抽卡与变身用 `GachaCharaAnim/HighQuality/<层>/tf_<单位>/`；m1 是抽卡动画，m0 是变身的裸体层，并非每个单位都有 m0。tf 骨架只有一个 `cut_N`、可选的 `cut_out` 与 `wait_45F`。

观看层不把 `bc_` 与 `ex_` 混进同一个资源桶，按文件名前缀分别取整套三件套。每类先取 `adult` 层：成年层完整时一律用 `adult` 并标 X 版；成年层缺件或官方只有一般层时才退回 `general`。不再比较两层内容是否相同。动画名等骨架解析后从动画表读：攻击行固定对应 `cut_1`/`cut_2`，EX 行只播编号最小的第一段，`cut_6` 属客户端的 EX Burst 分支（`SetExBurstCutin`），不并入；有 m0 的单位只列变身动画行，把 m0（裸体层）叠在 m1（着装层）上同播同一个 `cut_N`：m0 的 `tf_mask` 裁剪附件在 2.5 秒时挂到首位，把整层裁掉，露出下面 m1 的服装，之后由 m1 继续播到 `cut_out` → `wait_45F`。只有 m1 的单位保留抽卡行，按 `cut_N` 播一次，再按 `cut_out` → `wait_45F` 收尾。两层取同一版本，m0 有成人版而 m1 缺成人版时，裸体层保持 adult，着装层退回 general。

演出速度提供 0.5×、0.75×、1× 三档，默认 1× 保持官方时长，只改 `AnimationState.timeScale`，不裁段、不改资源。攻击 1 官方节奏偏快，可以用 0.75× 或 0.5× 慢放。

角色详情的主立绘按每个单位自己的 m1 → m0 取。校服立绘单独一套：同一角色的不同服装共用同一份制服，取该角色单位号最小的 m0，页面用单列紧凑按钮切换（序号 + 名称 + 当前态），不再拿图鉴头像冒充立绘缩略图。服装列表的校服缩略图只显示「校服」文字标签：单位图鉴头像画的是变身服装，拿它当校服缩略图会张冠李戴。表情按钮从 `mountSpine` 返回的 `skins` 里筛 `faceN` 生成，不假设固定张数，校服骨架同样带表情。滚轮与双指按指针位置缩放，拖动平移，双击或点百分比复位。立绘最大化沿用同一个 WebGL 实例，只把容器移到 `body` 并加遮罩，关闭后插回原位；离开详情页时统一销毁立绘与动画的渲染上下文。详情页四个视图共用 `--sk-stage-h` 舞台：901px 以上为 `clamp(340px, 46vh, 460px)`，默认窄屏为 `clamp(300px, 42vh, 400px)`，手机另有 220px 与 168px 两档，立绘、动画、语音与剧情舞台都铺满左列，右侧资源列表与舞台同高，切换视图时外框不跳高；面板区按见过的最大高度撑住，页面长度不随视图变化，切换视图不再带动整页上下滑动。语音没有画面，语音区不再放独立播放框，分类列表占满宽度，按问候、主页、战斗、养成、其他分组，分类按钮可只看其中一组；官方图鉴没有名称的新单位语音按固定槽位段补分组（0001–0004 问候，其中 0001–0002 有名称、0003–0004 紧接其后按位置归入；0005–0039 战斗、0040–0046 养成、0047–0086 主页，其中 0048 登录奖励与 0064 职位决定归养成，0087–0092 战斗、0093 主页、0900–0901 战斗），标题仍保留「未命名语音（后缀）」，不按槽位伪造日文名，桌面用 2–4 列自适应网格，窄屏回到单列。手机横屏时角色与服装栏改为可折叠区块，展开后单列排列，服装条横向滚动并隐藏滚动条，角色弹层限制在视口内；舞台与资源列表保持左右排列，竖屏恢复上下排列。立绘、动画与剧情播放器各有全屏开关；剧情播放器支持 Esc 或 F 退出，立绘与动画只支持 Esc；剧情播放器全屏时隐藏标题与页脚，只留右上角「取消全屏」和「退出」。详情头部压成两行：标题与副标题在左，立绘、动画、语音与剧情下载收成一条分段胶囊，剧情保留下拉菜单，收藏按钮贴在胶囊右边；不再渲染图鉴事实框，切换栏不产生纵向滚动；对应资源已入库或这一代明确没有该类资源时，下载按钮禁用并在 `title` 里说明原因。动画按 `bc`/`ex` 与 `tf` 两套判定：两套齐全才禁用，只有一套时仍可点「下载角色动画」补齐 `tf`，两套都没有时按钮禁用。剧情章包还没下载时保留剧情下载菜单，提供「整章剧情」与「仅 R18」；下载并编译后再显示分集，分集行只提供播放，不提供单集下载按钮。批量下载选项包括语音、立绘、角色演出、整章剧情与仅 R18；「仅 R18」仍提交完整章节脚本包，只筛选可播放 R18 集引用的场景素材与剧情语音。右侧列表的每一行都有独立的播放按钮，点行内按钮会切换选中项并播放/暂停，行高亮与播放态同步。

静态立绘分两类。图鉴静态图是 `Sprites/PictureBook/Still/still_###.png`；剧本 `sprite` 指令写大写 `STILL_###`，`stage-assets.js` 先按原名与别名查，落空后再做大小写不敏感匹配，同名多份不同素材时判歧义，不猜。角色静态立绘在 `Stills/st_<单位>/`，每套至少含 `SkeletonData`、`Atlas`、`Material` 三件，采集按当前清单与索引比对，缺件如实记录，不拿同角色其它服装顶替。`st_*` 静帧里的 Screen 槽位与 `EF` 命名的 Multiply 槽位是 Unity 的整幅调色与闪光层，网页端按 Spine 混合模式直接叠会整块泛白（`st_1158001` 的 `EF2` 会盖掉右半张 CG）。当前 298 张静帧，带混合层的数量需按当前索引重新统计，其中大量是人物 `shadow`；全幅演出与 R18 封面挂载时只跳过 Screen 与 EF Multiply，保留普通阴影和原图细节。

## 第♥話副标题

角色剧情的第♥話在剧本里没有 Title 卡，所以 `<game>/derived/story.json` 里这一集的 `title` 是空串。客户端资源也没有备用字段：章节的 `chapterName` 为空，角色剧本的 `.book` 里没有 Title 行；`Master.chapter` 与 `Master.book` 都不含剧情标题列。

标题只在服务端接口里，游戏内「親愛度ボーナス一覧」读的是 `/api/unit/loveLvStrengthenData` 的 `love_lv_list[love_lv=7].unlock_adv_list[].adv_name`，「キャラクターストーリー」读的是 `/api/story/charaList` 的 `scenario_list[is_r=1].scenario_name`。两者是同一份文案；官方 Wiki 的「Hストーリー一覧」按「サブタイ」列抄的也是它。接口要登录态，离线客户端无法自行生成该标题。

`tools/tskx_hstory_titles.py` 支持两种输入，官方数据优先：

```bash
cd LioVault
python -B tools/tskx_hstory_titles.py \
  --official-json ../data/cache/tskx/official/LoveLevelData.json \
  --html ../data/cache/tskx/official/hstory.html \
  --library-root ../data/library-root
```

`--official-json` 可重复，两种响应形状都接受：亲爱度数据取 `adv_name`，角色剧情一览取 `scenario_list[is_r=1].scenario_name`，条目来源记为 `official-api`；`--html` 读保存的 Wiki 页面，条目来源记为 `wiki`。官方条目覆盖同一单位的 Wiki 条目，`titles.<章节>.source` 与文档级 `sources` 都记录来源。只给官方数据时 `--html` 可以省略。同一单位出现两个不同标题直接报错，不静默挑一条。

官方响应有两种来源：抓包存档，或在游戏内截获实体——角色剧情一览对应 `UnitStoryChapterEntity`，亲爱度数据对应 `LoveLvUpDataResultEntity`，原样存成 JSON 即可作为 `--official-json` 输入。

输出写到 `tskx/overrides/story-titles.json`。观看层由 `viewer/app/core/tskx-catalog.js` 的 `loadTskxStoryTitles` 读取，没有文件时按 404 处理。界面不再展示这份副标题：R18 集在列表、舞台与播放器统一显示「第♥話」，副标题只进搜索索引。

## 演出特效

剧情表的 `sprite` 指令按名字引用演出特效（`AE_0010`、`AE_0141` 等）。名字可能落在两处：`Adventure/Effects` 下的 `AE_*` 预制体，或 `Adventure/Spine` 下的骨架。播放层先按骨架解析，命不中再找特效条目。

导出名与剧本名会对不上，`viewer/app/core/stage-assets.js` 按三种形状兜底，真名或已有别名命中时一律优先：骨架导出名的空格后缀（`AE_0141_ all` 对 `AE_0141`）、目录名后的变体序号（`AE_0090_50` 对 `AE_0090`）、剧本给同一骨架加的实例编号（`AE_0181_1` 对 `AE_0181`）。后两种只在目录名等于去掉后缀的基名时成立，别的目录里的同名骨架不会被冒领。下载侧同样把 `AE_<编号>_<序号>` 归一成 `AE_<编号>`：`tools/import_offline.py` 编译章节素材、`viewer/app/core/downloads.js` 收集单集素材时都按基名记，否则采集器对实例名 0 命中，任务成功但骨架不会被下载。观看层判断章节是否已下载时只对 `AE_` 前缀做同样的基名回退，`bg_`、`SE_`、`vo_` 等末尾数字是独立资源组，不回退。

`TskxModule.export_bundle` 把特效预制体交给 `collector/effects.py` 导出粒子文档（`role: effect`，`format: tskx-effect`）与贴图（`role: image`），并把这些文件并入同一个预制体条目。文档保留每层 `ParticleSystem` 的模块参数、层在预制体里的累积位移与缩放，以及贴图的落盘名。完全没有可发射粒子的预制体记为不可导出，不产出半套文档。

播放层由 `viewer/app/core/stage-assets.js` 的 `effectOf` 解析条目，`viewer/app/core/story-effect.js` 校验文档，`viewer/app/core/story-particles.js` 用 Canvas 2D 重放。像素深渊与 TSKX 共用 `story-particles.js`；`story-effect.js` 只校验 TSKX 的 `tskx-effect`，DOTABYSS 由 `core/dotabyss-catalog.js` 的 `parseEffect` 校验 `dotabyss-effect`；粒子播放的差别只在文档的 `format` 字段与预制体目录。

## 游戏专属规则

清单地址、资源路径、分类规则和剧情指令语义只适用于 TSKX。跨游戏的模块边界与资源库格式见[公共架构文档](../../technical/architecture.md)和[资源库格式](../../technical/library-format.md)。
