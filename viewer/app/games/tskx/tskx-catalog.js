/**
 * TSKX 离线目录读取层。
 *
 * 数据来自 `tools/import_offline.py` 生成的只读文档，放在库根的
 * `derived/tskx/` 下。这里只做三件事：取文档、校验形状、把单位号映射到
 * 索引里的立绘/图标/语音/过场条目。不猜资源路径，缺件返回 null。
 *
 * @module viewer/app/games/tskx/tskx-catalog
 */

import { fetchJson, normalizeLibraryRoot } from '../../core/config.js'
import { entryUrl } from '../../core/library-view.js'
import { partUrls } from '../../core/stage-assets.js'

const SCHEMA = 1
/** 剧情语音在索引里的目录前缀。 */
const STORY_VOICE_PREFIX = 'ImportChara/'

/**
 * 图鉴里的种族（页面上的「阵营」）与定位。
 *
 * 图鉴接口只给数字：`camp` 1/2/3、`role` 1/5。名字来自客户端本地化串表
 * （`resources.assets` 里 人間 / 天使 / 魔族）与单位基础 CT：role 2 最短
 * （10~12）、role 4（12~15）、role 1（14~17）、role 5（17~19）、role 3 最长
 * （19~22），与游戏里 SPD / SUP / ATK / HEAL / DEF 的出手顺序一一对应。
 *
 * 第二个种族客户端写作「天使」、技能文案写作「神族」，本项目术语表采用「神族」。
 *
 * @type {{id: number, name: string}[]}
 */
export const UNIT_CAMPS = [
  { id: 1, name: '人族' },
  { id: 2, name: '神族' },
  { id: 3, name: '魔族' },
]

/** 定位（类型）id 与显示名，按游戏内出手顺序。@type {{id: number, name: string}[]} */
export const UNIT_ROLES = [
  { id: 1, name: '攻击型' },
  { id: 2, name: '速度型' },
  { id: 3, name: '防御型' },
  { id: 4, name: '辅助型' },
  { id: 5, name: '治疗型' },
]

/**
 * 阵营 id → 显示名。
 *
 * @param {number|string} id - 图鉴接口的 `camp`。
 * @returns {string} 显示名；未知 id 返回空串。
 */
export function unitCampName(id) {
  const hit = UNIT_CAMPS.find((item) => item.id === Number(id))
  return hit ? hit.name : ''
}

/**
 * 定位 id → 显示名。
 *
 * @param {number|string} id - 图鉴接口的 `role`。
 * @returns {string} 显示名；未知 id 返回空串。
 */
export function unitRoleName(id) {
  const hit = UNIT_ROLES.find((item) => item.id === Number(id))
  return hit ? hit.name : ''
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {object} 非数组对象。 */
function record(value, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(`${label} 必须是对象`)
  return value
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {Array} 原数组。 */
function list(value, label) {
  if (!Array.isArray(value)) throw new Error(`${label} 必须是数组`)
  return value
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {string} 非空文本。 */
function text(value, label) {
  if (typeof value !== 'string' || !value.trim() || /[\u0000-\u001f\u007f]/u.test(value)) throw new Error(`${label} 必须是非空字符串`)
  return value
}

/**
 * 允许为空的文本(官方清单发现的新单位:剧情没下载前没有名字/型番,图鉴
 * 更新后重跑 import_offline 会补上)。仍拒绝非字符串与控制字符。
 * @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {string} 文本(可为空串)。
 */
function looseText(value, label) {
  if (typeof value !== 'string' || /[\u0000-\u001f\u007f]/u.test(value)) throw new Error(`${label} 必须是字符串`)
  return value
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {number} 非负安全整数。 */
function count(value, label) {
  if (!Number.isSafeInteger(value) || value < 0) throw new Error(`${label} 必须是非负安全整数`)
  return value
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {void} */
function bookDoc(value) {
  record(value, 'book')
  if (value.schema !== SCHEMA) throw new Error(`book.schema 不兼容: ${value.schema}`)
  const counts = record(value.counts, 'book.counts')
  count(counts.units, 'book.counts.units')
  count(counts.characters, 'book.counts.characters')
  count(counts.names, 'book.counts.names')
  for (const [index, unit] of list(value.units, 'book.units').entries()) {
    record(unit, `book.units[${index}]`)
    if (!Number.isSafeInteger(unit.unitId) || unit.unitId <= 0) throw new Error(`book.units[${index}].unitId 必须是正整数`)
    looseText(unit.characterName, `book.units[${index}].characterName`)
    looseText(unit.unitName, `book.units[${index}].unitName`)
    list(unit.voices, `book.units[${index}].voices`)
  }
  for (const [index, character] of list(value.characters, 'book.characters').entries()) {
    record(character, `book.characters[${index}]`)
    text(character.name, `book.characters[${index}].name`)
    list(character.unitIds, `book.characters[${index}].unitIds`)
  }
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {void} */
function storyDoc(value) {
  record(value, 'story')
  if (value.schema !== SCHEMA) throw new Error(`story.schema 不兼容: ${value.schema}`)
  const counts = record(value.counts, 'story.counts')
  count(counts.chapters, 'story.counts.chapters')
  count(counts.episodes, 'story.counts.episodes')
  for (const [index, chapter] of list(value.chapters, 'story.chapters').entries()) {
    record(chapter, `story.chapters[${index}]`)
    text(chapter.chapterAsset, `story.chapters[${index}].chapterAsset`)
    text(chapter.area, `story.chapters[${index}].area`)
    list(chapter.episodes, `story.chapters[${index}].episodes`)
  }
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {void} */
function coverageDoc(value) {
  record(value, 'coverage')
  if (value.schema !== SCHEMA) throw new Error(`coverage.schema 不兼容: ${value.schema}`)
  const categories = record(value.categories, 'coverage.categories')
  for (const name of ['chara', 'voice', 'cutin', 'anim']) {
    const row = record(categories[name], `coverage.categories.${name}`)
    count(row.entries, `coverage.categories.${name}.entries`)
    count(row.present, `coverage.categories.${name}.present`)
    count(row.missing, `coverage.categories.${name}.missing`)
    count(row.missingBundles, `coverage.categories.${name}.missingBundles`)
  }
}

/** @param {unknown} value - 待校验值。@param {string} label - 字段名。@returns {void} */
function charaTableDoc(value) {
  record(value, 'chara-table')
  if (value.schema !== SCHEMA) throw new Error(`chara-table.schema 不兼容: ${value.schema}`)
  if (value.game !== 'tskx') throw new Error(`chara-table.game 必须是 tskx: ${value.game}`)
  const rows = list(value.characters, 'chara-table.characters')
  if (count(value.count, 'chara-table.count') !== rows.length) throw new Error('chara-table.count 与 characters 数量不一致')
  const seen = new Set()
  for (const [index, row] of rows.entries()) {
    record(row, `chara-table.characters[${index}]`)
    const name = text(row.name, `chara-table.characters[${index}].name`)
    if (seen.has(name)) throw new Error(`chara-table.characters[${index}].name 重复: ${name}`)
    seen.add(name)
    if (typeof row.unit !== 'string' || !/^\d{7}$/u.test(row.unit)) {
      throw new Error(`chara-table.characters[${index}].unit 必须是 7 位单位号`)
    }
    if (row.variant !== 'm0' && row.variant !== 'm1') {
      throw new Error(`chara-table.characters[${index}].variant 必须是 m0 或 m1`)
    }
  }
}

/**
 * 读取官方 ADV 名表（`derived/tskx/chara-table.json`）。
 *
 * 表由 `tools/tskx_chara_table.py` 从 `Master.chapter` 生成，只记剧本显示名到
 * 「单位号 + 变体」的对应关系。文件不存在（旧库还没跑过生成工具）时返回
 * `null`，调用方退回后缀启发式；文件存在但格式不对则抛错，不静默当没表。
 *
 * @param {string} libraryRoot - 同源库根，例如 `/lib`。
 * @param {{fetchImpl?: typeof fetch}} [options] - 可注入 fetch。
 * @returns {Promise<Map<string, {unit: string, variant: string}>|null>} 名字到骨架的表；没有文件时返回 null。
 */
export async function loadTskxCharaTable(libraryRoot, { fetchImpl } = {}) {
  const root = normalizeLibraryRoot(libraryRoot).replace(/\/$/u, '')
  const fetcher = fetchImpl ?? globalThis.fetch?.bind(globalThis)
  if (typeof fetcher !== 'function') throw new Error('当前环境没有 fetch,无法读取角色名表')
  const response = await fetcher(`${root}/derived/tskx/chara-table.json`, { cache: 'no-store' })
  if (!response || !Number.isInteger(response.status)) throw new Error('角色名表响应缺少有效 HTTP 状态')
  if (response.status === 404) return null
  if (response.status < 200 || response.status >= 300) throw new Error(`角色名表 HTTP ${response.status}`)
  if (typeof response.json !== 'function') throw new Error('角色名表响应缺少 json()')
  const doc = await response.json()
  charaTableDoc(doc)
  return new Map(doc.characters.map((row) => [row.name, { unit: row.unit, variant: row.variant }]))
}

/**
 * 读取第♥話的副标题表（`tskx/overrides/story-titles.json`）。
 *
 * 第♥話在剧本里没有 Title 卡：整章标题卡没有一张带 ``♥``，所以
 * ``<game>/derived/story.json`` 里这一集的 title 是空串，界面只能显示话数。
 * 官方在亲爱度一览里给这一集配了副标题，这里读的是攻略 Wiki 按「サブタイ」
 * 列整理的本地快照（``source`` 字段记着页面与抓取日期）。
 *
 * 文件不存在（没导入过快照）时返回 ``null``，界面照旧只显示话数；文件存在
 * 但形状不对则抛错，不静默当没有。
 *
 * @param {string} libraryRoot - 同源库根，例如 `/lib`。
 * @param {{fetchImpl?: typeof fetch}} [options] - 可注入 fetch。
 * @returns {Promise<Map<string, string>|null>} 章节资源名到副标题；没有文件时返回 null。
 */
export async function loadTskxStoryTitles(libraryRoot, { fetchImpl } = {}) {
  const root = normalizeLibraryRoot(libraryRoot).replace(/\/$/u, '')
  const fetcher = fetchImpl ?? globalThis.fetch?.bind(globalThis)
  if (typeof fetcher !== 'function') throw new Error('当前环境没有 fetch,无法读取剧情副标题表')
  const response = await fetcher(`${root}/tskx/overrides/story-titles.json`, { cache: 'no-store' })
  if (!response || !Number.isInteger(response.status)) throw new Error('剧情副标题表响应缺少有效 HTTP 状态')
  if (response.status === 404) return null
  if (response.status < 200 || response.status >= 300) throw new Error(`剧情副标题表 HTTP ${response.status}`)
  if (typeof response.json !== 'function') throw new Error('剧情副标题表响应缺少 json()')
  const doc = await response.json()
  const titles = doc?.titles
  if (!titles || typeof titles !== 'object' || Array.isArray(titles)) {
    throw new Error('story-titles.titles 必须是对象')
  }
  const map = new Map()
  for (const [key, value] of Object.entries(titles)) {
    const subtitle = typeof value === 'string' ? value : value?.subtitle
    if (typeof subtitle !== 'string' || !subtitle.trim()) continue
    map.set(String(key), subtitle.trim())
  }
  return map
}

/**
 * 读取 TSKX 的只读目录。
 *
 * @param {string} libraryRoot - 同源库根，例如 `/lib`。
 * @param {{fetchImpl?: typeof fetch}} [options] - 可注入 fetch。
 * @returns {Promise<{book: object, coverage: object, root: string}>} 已校验文档与库根。
 */
export async function loadTskxDirectory(libraryRoot, { fetchImpl } = {}) {
  const root = normalizeLibraryRoot(libraryRoot).replace(/\/$/u, '')
  const [book, coverage] = await Promise.all([
    fetchJson(`${root}/derived/tskx/book.json`, { fetchImpl }),
    fetchJson(`${root}/derived/tskx/coverage.json`, { fetchImpl }),
  ])
  bookDoc(book)
  coverageDoc(coverage)
  return { book, coverage, root }
}

/**
 * 单独读取 TSKX 剧情目录。大文档由页面按需加载，不阻塞角色总览。
 *
 * @param {string} libraryRoot - 同源库根，例如 `/lib`。
 * @param {{fetchImpl?: typeof fetch}} [options] - 可注入 fetch。
 * @returns {Promise<object>} 已校验剧情文档。
 */
export async function loadTskxStoryDoc(libraryRoot, { fetchImpl } = {}) {
  const root = normalizeLibraryRoot(libraryRoot).replace(/\/$/u, '')
  const story = await fetchJson(`${root}/derived/tskx/story.json`, { fetchImpl })
  storyDoc(story)
  return story
}

/**
 * 兼容一次读取完整目录的调用方；新页面应按需组合目录与剧情入口。
 *
 * @param {string} libraryRoot - 同源库根，例如 `/lib`。
 * @param {{fetchImpl?: typeof fetch}} [options] - 可注入 fetch。
 * @returns {Promise<{book: object, story: object, coverage: object, root: string}>} 已校验目录文档与库根。
 */
export async function loadTskxCatalog(libraryRoot, { fetchImpl } = {}) {
  const [directory, story] = await Promise.all([
    loadTskxDirectory(libraryRoot, { fetchImpl }),
    loadTskxStoryDoc(libraryRoot, { fetchImpl }),
  ])
  return { ...directory, story }
}

/**
 * 索引分片表的缓存。
 *
 * 索引是只读契约，但条目有十几万条；按单位查一次就整表过滤一遍，
 * 一个页面三百个单位、上万条语音会退化成数十亿次比较（实测星骑士首屏
 * 因此卡 25 秒）。这里把索引拆成按单位号分好的倒排表，只建一次。
 * 挂在 WeakMap 上，不额外占用索引生命周期之外的内存。
 *
 * @type {WeakMap<object, {entries: object[], maps: object}>}
 */
const INDEX_MAPS = new WeakMap()

/** @param {Map<string, object[]>} map - 分片表。@param {string} key - 分片键。@param {object} entry - 条目。@returns {void} */
function pushBucket(map, key, entry) {
  const bucket = map.get(key)
  if (bucket) bucket.push(entry)
  else map.set(key, [entry])
}

/**
 * 取索引的分片表（按 entries 数组对象判缓存，条目换掉就重建）。
 *
 * @param {{entries?: object[]}|null|undefined} index - 代际索引。
 * @returns {{byKey: Map<string, object>, icons: Map<string, object[]>, chara: Map<string, object[]>, cutin: Map<string, object[]>, anim: Map<string, object[]>, voice: Map<string, object[]>}} 分片表。
 * @complexity 首次调用 O(条目数)，之后 O(1)。
 */
function indexMaps(index) {
  const entries = Array.isArray(index?.entries) ? index.entries : []
  const cacheable = index !== null && typeof index === 'object'
  const cached = cacheable ? INDEX_MAPS.get(index) : null
  if (cached && cached.entries === entries) return cached.maps

  const maps = {
    byKey: new Map(), // 完整键 → 条目（图鉴语音按官方 ID 精确取）
    icons: new Map(), // chara_<号>_2_1.png → 各尺寸图标
    chara: new Map(), // ch_<号> → 卡面骨架
    cutin: new Map(), // <号> → 过场骨架
    anim: new Map(), // tf_<号> → 演出骨架
    voice: new Map(), // 单位号 → ImportChara 语音
  }
  for (const entry of entries) {
    if (!entry || typeof entry.key !== 'string') continue
    maps.byKey.set(entry.key, entry)
    const group = typeof entry.group === 'string' ? entry.group : ''
    if (entry.kind === 'icon') {
      const base = entry.key.slice(entry.key.lastIndexOf('/') + 1)
      if (base.startsWith('chara_') && base.endsWith('_2_1.png')) pushBucket(maps.icons, base, entry)
    } else if (entry.kind === 'chara' && group) {
      pushBucket(maps.chara, group, entry)
    } else if (entry.kind === 'cutin' && group) {
      pushBucket(maps.cutin, group, entry)
    } else if (entry.kind === 'anim' && group) {
      pushBucket(maps.anim, group, entry)
    } else if (entry.kind === 'voice') {
      const at = entry.key.indexOf(STORY_VOICE_PREFIX)
      if (at < 0) continue
      const rest = entry.key.slice(at + STORY_VOICE_PREFIX.length)
      const slash = rest.indexOf('/')
      if (slash > 0) pushBucket(maps.voice, rest.slice(0, slash), entry)
    }
  }
  if (cacheable) INDEX_MAPS.set(index, { entries, maps })
  return maps
}

/**
 * 取一个单位的头像。优先 128px 的方形 Thumb_005/L；缺件时依次回退
 * 到 Thumb_003、Thumb_004/a 与 Thumb_001。Thumb_006 是表情九宫格拼图，
 * 不能当头像，遇到时继续找其它条目；全缺返回 null。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @returns {object|null} 图标条目。
 */
export function unitIcon(index, unitId) {
  const suffix = `chara_${unitId}_2_1.png`
  const hits = (indexMaps(index).icons.get(suffix) ?? []).filter((entry) => {
    if (entry.kind !== 'icon') return false
    return ['/Thumb_005/L/', '/Thumb_003/', '/Thumb_004/a/', '/Thumb_001/']
      .some((prefix) => entry.key.includes(prefix))
  })
  const rank = (entry) => {
    if (entry.key.includes('/Thumb_005/L/')) return 0
    if (entry.key.includes('/Thumb_003/')) return 1
    if (entry.key.includes('/Thumb_004/a/')) return 2
    if (entry.key.includes('/Thumb_001/')) return 3
    return 4
  }
  return hits.sort((left, right) => rank(left) - rank(right))[0] ?? null
}

/**
 * 取一个单位的全身立绘骨架三件套。
 *
 * 同一单位有五个变体：`b` 战斗特效、`c` 角色卡背景、`f` 武器、`m0` 基础服装、
 * `m1` 该单位自己的服装。`m1` 才是图鉴卡片上画的那套衣服：有图鉴条目的单位全都有 m1，
 * 同一角色的多套单位之间 m1 互不重复；`m0` 是制服，常被同角色多个单位共用
 * （1001001/1001002/1001004/1001005 的 m0 是同一张制服），拿它当本单位的立绘会张冠李戴。
 * `c` 是卡框与背景（场景、道具），只在没有 m* 时返回 null，让页面退回图鉴缩略图，
 * 不拿场景图充数。
 *
 * 传 `variant` 时只取指定变体，供角色详情页单独挂校服立绘；不传仍按 m1 → m0 回退。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @param {'m0'|'m1'} [variant] - 指定服装变体；省略时优先 m1。
 * @returns {{variant: string, kind: string, urls: {skel: string, atlas: string, images: string[]}}|null} 可加载地址。
 */
export function unitPortrait(index, unitId, assetBase, variant = '') {
  const entries = (indexMaps(index).chara.get(`ch_${unitId}`) ?? []).filter((entry) =>
    entry.kind === 'chara' && entry.key.includes('/HighQuality/general/'))
  const variants = new Map()
  for (const entry of entries) {
    const base = entry.key.slice(entry.key.lastIndexOf('/') + 1)
    const match = /^ch_\d+_([a-z0-9]+)\.(skel\.bytes|atlas\.txt|png)$/u.exec(base)
    if (!match) continue
    const key = match[1]
    if (!variants.has(key)) variants.set(key, { textures: [] })
    const bucket = variants.get(key)
    if (match[2] === 'skel.bytes') bucket.skel = entry
    else if (match[2] === 'atlas.txt') bucket.atlas = entry
    else bucket.textures.push(entry)
  }
  const preference = variant ? [variant] : ['m1', 'm0']
  for (const key of preference) {
    const urls = partUrls(variants.get(key), assetBase)
    if (urls) return { variant: key, kind: 'portrait', urls }
  }
  return null
}

/**
 * 取一个角色共用的校服立绘。
 *
 * 同一角色的不同服装共用一套制服，但库里的 `m0` 是按单位导出的；角色有多个
 * 单位时取单位号最小的那套，保证同一角色每次打开详情都落到同一份资源。
 * 最低单位缺 m0 时按单位号顺序继续找，不拿别的服装顶替。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {(number|string)[]} unitIds - 同一角色的单位号。
 * @param {string} assetBase - 代际根路径。
 * @returns {{variant: string, kind: string, unitId: string, urls: object}|null} 校服立绘；没有 m0 时返回 null。
 */
export function unitUniformPortrait(index, unitIds, assetBase) {
  const ids = [...new Set((Array.isArray(unitIds) ? unitIds : [unitIds]).map(String))]
    .filter((id) => /^\d+$/u.test(id))
    .sort((left, right) => Number(left) - Number(right))
  for (const unitId of ids) {
    const hit = unitPortrait(index, unitId, assetBase, 'm0')
    if (hit) return { ...hit, unitId }
  }
  return null
}

/**
 * 在 general 与 adult 两层里挑一套可加载资源。
 *
 * 有完整的成人版时一律用成人版并标记 `x`，普通层只作为缺件时的回退。
 * 新角色的两套资源往往内容相同，按内容去重会让详情页看不出 X 版，因此
 * 这里不再比较签名。
 *
 * @param {object} general - 一般版三件套。
 * @param {object} adult - 成人版三件套。
 * @param {string} assetBase - 代际根路径。
 * @returns {{layer: string, x: boolean, urls: object}|null} 选中层与地址；两层都不完整时返回 null。
 */
function preferredSpine(general, adult, assetBase) {
  const generalUrls = partUrls(general, assetBase)
  const adultUrls = partUrls(adult, assetBase)
  if (adultUrls) return { layer: 'adult', x: true, urls: adultUrls }
  if (generalUrls) return { layer: 'general', x: false, urls: generalUrls }
  return null
}

/**
 * 取一个单位的普通攻击或 EX 过场骨架三件套。
 *
 * 图鉴单位目录下并排放着两套骨架：`bc_<unit>` 是普通攻击（骨架里是
 * `cut_1`、`cut_2`），`ex_<unit>` 是 EX 演出（`cut_1..cut_5`，部分单位多
 * 一段 `cut_6`）。两者文件名前缀不同，必须分开取；旧实现把整个 group
 * 塞进同一个 bucket，`bc_` 与 `ex_` 会互相覆盖。
 *
 * `HighQuality/adult` 是成人版，完整时优先它并标 `x`；缺件才回退一般版。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @param {'bc'|'ex'} kind - `bc` 普通攻击，`ex` EX 演出。
 * @returns {{kind: string, layer: string, x: boolean, urls: {skel: string, atlas: string, images: string[]}}|null} 可加载地址。
 */
export function unitCutinAssets(index, unitId, assetBase, kind) {
  if (kind !== 'bc' && kind !== 'ex') throw new Error(`cutin.kind 必须是 bc 或 ex: ${kind}`)
  const prefix = `${kind}_${unitId}.`
  const entries = (indexMaps(index).cutin.get(String(unitId)) ?? []).filter((entry) => {
    if (entry.kind !== 'cutin') return false
    const base = entry.key.slice(entry.key.lastIndexOf('/') + 1)
    return base.startsWith(prefix)
  })
  const layers = { general: [], adult: [] }
  for (const entry of entries) {
    if (entry.key.includes('/HighQuality/adult/')) layers.adult.push(entry)
    else if (entry.key.includes('/HighQuality/general/')) layers.general.push(entry)
  }
  const bucketOf = (list) => {
    const bucket = { textures: [] }
    for (const entry of list) {
      if (entry.key.endsWith('.skel.bytes')) bucket.skel = entry
      else if (entry.key.endsWith('.atlas.txt')) bucket.atlas = entry
      else if (entry.key.endsWith('.png')) bucket.textures.push(entry)
    }
    return bucket
  }
  const picked = preferredSpine(bucketOf(layers.general), bucketOf(layers.adult), assetBase)
  return picked ? { kind, ...picked } : null
}

/**
 * 取一个单位已入库的语音文件。
 *
 * 文件名是 `a001_002_0277.ogg` 这类资源号，不是图鉴里的 `vo_c…` 名称；
 * 这里不把两者硬凑成对应关系，只返回真实可播放的文件。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @returns {{key: string, label: string, url: string}[]} 可播放语音。
 */
export function unitVoices(index, unitId, assetBase) {
  const rows = []
  for (const entry of indexMaps(index).voice.get(String(unitId)) ?? []) {
    if (entry.kind !== 'voice') continue
    const base = entry.key.slice(entry.key.lastIndexOf('/') + 1).replace(/\.[^.]+$/u, '')
    try {
      rows.push({ key: entry.key, label: base, url: entryUrl(assetBase, entry, 'audio') })
    } catch {
      // 文件缺失时不生成必然 404 的地址。
    }
  }
  return rows.sort((left, right) => left.label.localeCompare(right.label, 'en'))
}

/**
 * 取一个图鉴语音的官方文件。
 *
 * 图鉴语音放在 `Sound/Voice/<unitId>/<voiceId>.ogg`，文件名就是官方
 * `voice_id`，不是 `ImportChara` 下的剧情语音。这里按完整键精确查找，不用
 * 顺序或文件名前缀猜对应关系。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} voiceId - 图鉴里的官方语音 ID，如 `vo_c1001001_0001`。
 * @param {string} assetBase - 代际根路径。
 * @returns {{key: string, entry: object, url: string}|null} 缺条目返回 null；
 *   条目存在但没有可用音频时返回空 url，供页面区分“未入库”和“缺文件”。
 */
export function unitBookVoice(index, unitId, voiceId, assetBase) {
  const unit = String(unitId)
  const id = String(voiceId)
  if (!/^\d+$/u.test(unit) || !/^vo_[a-z]\d+_\d+(?:_\d+)?$/u.test(id)) return null
  const key = `Assets/AssetBundles/Sound/Voice/${unit}/${id}.ogg`
  const hit = indexMaps(index).byKey.get(key)
  const entry = hit && hit.kind === 'voice' ? hit : null
  if (!entry) return null
  try {
    return { key, entry, url: entryUrl(assetBase, entry, 'audio') }
  } catch {
    return { key, entry, url: '' }
  }
}

/**
 * 取一个单位已入库的演出骨架数量。
 *
 * 只数真实条目，不生成播放入口；可播放地址由 `unitAnimationVariants`
 * 取。分页贴图不算骨架。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @returns {number} `tf_<unitId>` 组里 HighQuality/general 的 skel.bytes 数量。
 */
export function unitAnimations(index, unitId) {
  const group = `tf_${unitId}`
  return (indexMaps(index).anim.get(group) ?? []).filter((entry) =>
    entry.kind === 'anim' &&
    entry.key.includes('/HighQuality/general/') &&
    entry.key.endsWith('.skel.bytes')).length
}

/**
 * 取一个单位全部可用的图鉴动画骨架变体。
 *
 * `GachaCharaAnim/HighQuality/{general,adult}/tf_<unit>/` 下按服装分成 m1 与 m0：
 * 有图鉴条目的单位都有 m1，绝大多数有 m0，个别初始单位只有 m1（例如 1006001）。两套的语义不同：
 * m1 是抽卡演出，也是变身的着装层；m0 是变身的裸体层。成人版（adult）完整时优先成人版，页面据此标 X 版。
 *
 * 有完整的成人版时一律返回 adult 并标 X；成人版缺件时回退 general。
 * 动画名要等 `mountSpine` 解析骨架后从
 * `animations` 取，本函数只负责返回可加载的地址与版本标记。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @returns {{variant: string, kind: string, layer: string, x: boolean, urls: {skel: string, atlas: string, images: string[]}, layers: Record<string, {skel: string, atlas: string, images: string[]}>}[]} 可加载地址，按 m1、m0 排序；layers 保留 general 与 adult 两套，供变身组合取同层资源。
 */
export function unitAnimationVariants(index, unitId, assetBase) {
  const group = `tf_${unitId}`
  const entries = (indexMaps(index).anim.get(group) ?? []).filter((entry) => entry.kind === 'anim')
  const layers = {
    general: { m1: { textures: [] }, m0: { textures: [] } },
    adult: { m1: { textures: [] }, m0: { textures: [] } },
  }
  for (const entry of entries) {
    if (!entry.key.includes('/GachaCharaAnim/')) continue
    const layer = entry.key.includes('/HighQuality/adult/')
      ? 'adult'
      : entry.key.includes('/HighQuality/general/') ? 'general' : ''
    if (!layer) continue
    const base = entry.key.slice(entry.key.lastIndexOf('/') + 1)
    const match = /^tf_\d+_(m[01])\.(skel\.bytes|atlas\.txt|png)$/u.exec(base)
    if (!match) continue
    const bucket = layers[layer][match[1]]
    if (match[2] === 'skel.bytes') bucket.skel = entry
    else if (match[2] === 'atlas.txt') bucket.atlas = entry
    else bucket.textures.push(entry)
  }
  const rows = []
  for (const variant of ['m1', 'm0']) {
    const picked = preferredSpine(layers.general[variant], layers.adult[variant], assetBase)
    if (!picked) continue
    // 变身是 m0（裸体层）叠在 m1（着装层）上，两层必须同属 adult 或 general。
    // 去重后的 picked 只保留一层，这里把另一层也留着，供组合播放取同层资源。
    const urlsByLayer = {}
    for (const layer of ['general', 'adult']) {
      const urls = partUrls(layers[layer][variant], assetBase)
      if (urls) urlsByLayer[layer] = urls
    }
    rows.push({ variant, kind: 'gallery', ...picked, layers: urlsByLayer })
  }
  return rows
}

/**
 * 取变身的裸体层与着装层。
 *
 * `tf_<单位>_m0` 是裸体层，骨架里的 `tf_mask` 裁剪附件在 2.5 秒后把整层裁掉；
 * 单独播放会从 2.5 秒起空白。官方把 m0 叠在 m1（着装层）上，两层同播
 * `cut_1`，靠裁剪完成换装。这里优先返回同一层的两套地址；m1 在该层缺件时
 * 退回它自己选中的层，保证裸体层与服装仍能组合播放。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @returns {{nude: object, clothed: object, layer: string, x: boolean}|null} 两层地址；缺 m0 或 m1 时返回 null。
 */
export function unitTransformAssets(index, unitId, assetBase) {
  const rows = unitAnimationVariants(index, unitId, assetBase)
  const nude = rows.find((row) => row.variant === 'm0')
  const clothed = rows.find((row) => row.variant === 'm1')
  if (!nude || !clothed) return null
  const layer = nude.layer
  return {
    nude: nude.layers?.[layer] ?? nude.urls,
    clothed: clothed.layers?.[layer] ?? clothed.urls,
    layer,
    x: nude.x,
  }
}

/**
 * 从骨架动画名里挑出图鉴需要的片段。
 *
 * bc_ 是普通攻击（cut_1/cut_2），ex_ 是普通 EX 连段（cut_1..cut_5），tf_ 是
 * 抽卡演出或变身（只有一个 cut_N）。cut_N 的编号因单位而异，不能写死 cut_1；
 * `cut` 取编号最小的一段，EX 与抽卡/变身都只播这一段，攻击行再从 `cuts`
 * 里取 `cut_2`。
 *
 * `cut_6` 不并入普通 EX：客户端把 `cut_6` 归在 `SetExBurstCutin` 的 EX Burst
 * 分支，普通 EX 连段止于 `cut_5`。旧实现把所有 cut_N 都塞进队列，播完 cut_5
 * 会多插一段不属于这套连段的动画。
 *
 * @param {string[]} names - 骨架动画名。
 * @returns {{idle: string, cut: string, cuts: string[], outro: string}} 片段名，缺段为空串/空数组。
 */
export function pickGalleryClips(names) {
  const list = Array.isArray(names) ? names : []
  let idle = list.indexOf('wait_45F') >= 0 ? 'wait_45F'
    : list.indexOf('wait_45') >= 0 ? 'wait_45' : ''
  if (!idle) idle = list.find((name) => /^wait/u.test(name) && !/^cut/u.test(name)) || ''
  if (!idle) idle = list.find((name) => !/^cut/u.test(name)) || ''
  const cuts = list.filter((name) => {
    const match = /^cut_([1-9]\d*)$/u.exec(name)
    return Boolean(match) && Number(match[1]) <= 5
  }).sort((left, right) => Number(left.slice(4)) - Number(right.slice(4)))
  return {
    idle,
    cut: cuts[0] || '',
    cuts,
    outro: list.indexOf('cut_out') >= 0 ? 'cut_out' : '',
  }
}

/**
 * 取一个单位的图鉴动画骨架三件套（优先 m1，缺 m1 再退 m0）。
 *
 * @param {{entries: object[]}} index - 代际索引。
 * @param {number|string} unitId - 单位号。
 * @param {string} assetBase - 代际根路径。
 * @returns {{variant: string, kind: string, urls: {skel: string, atlas: string, images: string[]}}|null} 可加载地址。
 */
export function unitAnimationAssets(index, unitId, assetBase) {
  return unitAnimationVariants(index, unitId, assetBase)[0] ?? null
}

/**
 * 找一个单位的角色剧情章节。
 *
 * @param {object} story - `story.json`。
 * @param {number|string} unitId - 单位号（角色剧情的章节键）。
 * @returns {object|null} 章节。
 */
export function unitStory(story, unitId) {
  return (story.chapters ?? []).find((chapter) =>
    chapter.area === 'chara' && String(chapter.characterId) === String(unitId)) ?? null
}

/**
 * 独立播放页地址。当前播放器按整章载入，集内跳转尚未接入。
 *
 * @param {string} chapterAsset - 章节资源名。
 * @returns {string} `/play` 地址。
 */
export function playHref(chapterAsset) {
  return `/play?game=tskx&chapter=${encodeURIComponent(text(chapterAsset, 'chapterAsset'))}`
}
