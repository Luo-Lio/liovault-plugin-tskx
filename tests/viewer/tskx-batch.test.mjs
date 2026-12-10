import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { runInNewContext } from 'node:vm'
import { batchPayloads, chaptersStoryPayload, normalizeBatchPick } from '../../viewer/app/core/downloads.js'

const html = readFileSync(new URL('../../viewer/app/games/tskx/index.html', import.meta.url), 'utf8')
const js = readFileSync(new URL('../../viewer/app/games/tskx/page.js', import.meta.url), 'utf8')
const css = readFileSync(new URL('../../viewer/app/games/tskx/page.css', import.meta.url), 'utf8')

function pageFunctionSource(name) {
  const start = js.indexOf(`function ${name}(`)
  assert.notEqual(start, -1, `找到 ${name} 函数`)
  const next = js.indexOf('\n  function ', start + 1)
  return js.slice(start, next === -1 ? js.length : next).trim()
}

// 部分函数依赖章节状态助手；装载时把未覆盖的依赖一并声明，保持与页面同一作用域。
const CHAPTER_HELPERS = [
  'skIndexGroupPresent',
  'skIndexGroupDownloaded',
  'skStoryProgramChapters',
  'skStoryProgramPresent',
  'skChapterAssetGroups',
  'skStoryVoiceMissing',
]

function loadPageFunction(name, globals = {}) {
  const names = [name].concat(CHAPTER_HELPERS.filter((helper) => (
    helper !== name && !Object.prototype.hasOwnProperty.call(globals, helper)
  )))
  const source = `(function () {\n${names.map((item) => pageFunctionSource(item)).join('\n')}\nreturn ${name};\n})()`
  return runInNewContext(source, globals)
}

function createBatchNode(tagName) {
  const classes = new Set()
  const attributes = new Map()
  return {
    tagName,
    children: [],
    classList: {
      add(name) { classes.add(name) },
      toggle(name, enabled) {
        if (enabled) classes.add(name)
        else classes.delete(name)
      },
      contains(name) { return classes.has(name) },
    },
    appendChild(child) { this.children.push(child); child.parentNode = this },
    setAttribute(name, value) { attributes.set(name, String(value)) },
    getAttribute(name) { return attributes.get(name) ?? null },
    addEventListener() {},
  }
}

function findBatchInputs(node) {
  return (node.tagName === 'input' ? [node] : []).concat(node.children.flatMap(findBatchInputs))
}

test('批量弹层:仅列出名册单位,搜索按名称/单位/全名/编号过滤', () => {
  assert.match(pageFunctionSource('skOpenBatchSheet'), /skBatchSource = skRosterChars\(\)/u)
  assert.match(js, /function skRosterChars\(\)/u)
  assert.match(js, /var skBatchQuery = ""/u)
  assert.match(js, /function skBatchVisibleChars\(\)/u)
  assert.match(js, /char\.id \+ " " \+ char\.name \+ " " \+ char\.fullName \+ " " \+ char\.unitName/u)
  assert.match(html, /id="skBatchSearch"/u)
  assert.match(js, /\$\("#skBatchSearch"\)\.addEventListener\("input"/u)
  assert.match(js, /skBatchVisibleChars\(\)\.forEach/u)
  assert.doesNotMatch(js, /skBatchSource = skFilteredList\(\)/u)
})

test('批量模式:角色按 characterId 分组,章节使用独立模式并持久化选择', () => {
  assert.match(html, /data-sk-batch-mode="units"/u)
  assert.match(html, /data-sk-batch-mode="chapters"/u)
  assert.match(html, /data-sk-batch-tools="chapters"/u)
  assert.match(js, /function skBatchCharacterGroups\(chars\)/u)
  assert.match(js, /function skRenderBatchCharacterGroup\(group, index\)/u)
  assert.match(js, /var head = document\.createElement\("h3"\);\s*head\.className = "sk-batch-character-head"/u)
  assert.match(js, /section\.setAttribute\("aria-labelledby", headingId\)/u)
  assert.match(js, /function skBatchChapterGroups\(\)/u)
  assert.match(js, /var SK_BATCH_CHAPTER_KEY = "cg-batch-chapters-shining-knight"/u)
  assert.match(js, /function skSaveBatchChapters\(\)/u)
  assert.match(js, /function skLoadBatchChapters\(\)/u)

  const groupCharacters = loadPageFunction('skBatchCharacterGroups')
  const groups = JSON.parse(JSON.stringify(groupCharacters([
    { id: '1001001', characterId: '1001', name: '星野', unitName: '制服' },
    { id: '1001002', characterId: '1001', name: '星野', unitName: '礼服' },
    { id: '1002001', characterId: '1002', name: '月見', unitName: '初期' },
  ])))
  assert.deepEqual(groups.map((group) => [group.name, group.units.map((unit) => unit.unitName)]), [
    ['星野', ['制服', '礼服']],
    ['月見', ['初期']],
  ])
})

test('批量类别:保留语音、立绘、角色演出,剧情只有整章与仅 R18 两个选项', () => {
  assert.match(js, /\[\["voice", "语音"\], \["sprites", "立绘"\], \["animation", "角色演出"\], \["story", "整章剧情"\], \["r18", "仅 R18"\]\]/u)
  assert.match(js, /function skCharHasR18\(char\)/u)
  // seed 目录快照里 playable 全为 false，R18 入口只能认 R18 集本身。
  assert.match(js, /char\.storyEpisodes\.some\(function \(episode\) \{ return episode && episode\.r18 === true; \}\)/u)
  assert.match(js, /if \(key === "r18" && !hasR18\) \{\s*box\.disabled = true/u)
  assert.match(html, /data-sk-batch-all="animation"/u)
  assert.match(html, /全选角色演出/u)
  assert.match(html, /data-sk-batch-all="r18"/u)
  assert.match(html, /全选含 R18 章节/u)
})

test('批量联动:全部剧情与仅 R18 独立互斥,并共同锁定立绘', () => {
  assert.match(js, /skBatchPicks\[char\.id\] = normalizeBatchPick\(current, hasR18\)/u)
  assert.match(js, /if \(key === "story" && checked\) current\.r18 = false/u)
  assert.match(js, /if \(key === "r18" && checked\) current\.story = false/u)
  assert.match(js, /var locked = Boolean\(pick\.story \|\| pick\.r18\)/u)
  assert.match(js, /boxes\.sprites\.disabled = locked/u)
  assert.match(js, /texts\.sprites\.textContent = locked \? "剧情含立绘" : "立绘"/u)
  // 每个勾选框的可访问名带角色名,锁定态同步成可见文案。
  assert.match(js, /box\.setAttribute\("aria-label", char\.name \+ "，" \+ pair\[1\]\)/u)
  assert.match(js, /boxes\.sprites\.setAttribute\("aria-label", char\.name \+ \(locked \? "，剧情含立绘" : "，立绘"\)\)/u)
})

test('批量联动:先选演出后选整章剧情会重新连带立绘', () => {
  const normalize = loadPageFunction('skNormalizeBatchPick', {
    normalizeBatchPick,
    skCharHasR18: () => false,
    skBatchCanPick: (char, kind) => kind === 'sprites' || kind === 'story',
  })
  const char = { id: '1001001' }
  assert.equal(normalize(char, { animation: true }).sprites, false, '只选演出时没有立绘')
  assert.equal(
    normalize(char, { animation: true, sprites: false, story: true }).sprites,
    true,
    '之后勾整章剧情时按可下载性重新带上立绘',
  )
})

test('批量联动:立绘已下载时勾整章剧情不再要求立绘', () => {
  const normalize = loadPageFunction('skNormalizeBatchPick', {
    normalizeBatchPick,
    skCharHasR18: () => false,
    skBatchCanPick: () => false,
  })
  assert.equal(normalize({ id: '1001001' }, { story: true }).sprites, false)
})

test('批量文案与持久化：R18 与整章共用素材，剧情任务带语音', () => {
  assert.match(html, /剧情整章包包含全部话与剧情语音；R18 与普通话共用同一个章节包和场景素材/u)
  assert.match(html, /图鉴语音可单独下载/u)
  assert.doesNotMatch(html, /语音单独下载，不随剧情任务附带/u)
  assert.doesNotMatch(js, /r18Assets/u)
  assert.match(js, /r18: Boolean\(pick\.r18\)/u)
  assert.match(js, /pick\.voice \|\| pick\.sprites \|\| pick\.animation \|\| pick\.story \|\| pick\.r18/u)
  assert.match(js, /normalizeBatchPick\(doc\[char\.id\], skCharHasR18\(char\)\)/u)
  assert.match(js, /sprites: false/u)
  assert.match(js, /skBatchCanPick\(char, kind\)/u)
})

test('仅 R18 入口与批量资格不要求 playable', () => {
  // 空库目录快照只带章节脚本，全部剧集 playable=false；入口必须仍可用。
  const hasR18 = loadPageFunction('skCharHasR18')
  assert.equal(hasR18({ storyEpisodes: [{ r18: true, playable: false }] }), true)
  assert.equal(hasR18({ storyEpisodes: [{ r18: false, playable: true }] }), false)
  assert.equal(hasR18({ storyEpisodes: [] }), false)
  assert.equal(hasR18(null), false)

  const canPick = loadPageFunction('skBatchCanPick', {
    skUnitResourceState: () => 'missing',
    skAvailabilityUnit: () => null,
  })
  const seedOnly = {
    id: '1001001',
    storyChapter: { asset: '1001001' },
    storyEpisodes: [{ r18: true, playable: false }, { r18: false, playable: false }],
  }
  assert.equal(canPick(seedOnly, 'r18'), true, 'R18 集存在即可提交')
  assert.equal(canPick(seedOnly, 'story'), true, '整章按条目存在即可提交')
  assert.equal(canPick(seedOnly, 'r18'), true, 'playable=false 不影响 R18 资格')
  assert.equal(canPick({ ...seedOnly, storyEpisodes: [{ r18: false, playable: true }] }, 'r18'), false)
})

test('批量仅 R18 使用整章场景素材，并带上该章剧情语音', () => {
  const payloads = batchPayloads('tskx', [{
    id: '1001001',
    story: false,
    r18: true,
    sprites: false,
    assets: { bg: ['bg_1'], voice: ['a001_002_0001'], bgvoice: ['b001_002_0001'] },
  }])
  assert.equal(payloads.length, 1, '只生成一个剧情任务')
  assert.deepEqual(payloads[0].groups, ['1001001', 'bg_1', 'a001_002_0001', 'b001_002_0001'])
  assert.ok(payloads[0].kinds.includes('voice'), '剧情任务声明语音类别')
})

test('整章剧情任务带上剧情语音与背景语音', () => {
  const payload = chaptersStoryPayload('tskx', [{
    asset: '1001001',
    assets: { bg: ['bg_1'], voice: ['a001_002_0001'], bgvoice: ['b001_002_0001'] },
  }])
  assert.deepEqual(payload.groups, ['1001001', 'bg_1', 'a001_002_0001', 'b001_002_0001'])
  assert.ok(payload.kinds.includes('voice'))
})

test('批量立绘资格优先认 availability,缺少单位声明时回退本机 ch/sd/st 索引', () => {
  const unit = { id: '1001001', characterId: '1001' }
  const groupEntry = (group, kind = 'chara') => ({
    key: `Assets/AssetBundles/Characters/${group}/asset.png`,
    kind,
    group,
  })
  const hasGroup = (index, availability = null) => loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: index,
    SK_AVAILABILITY: availability,
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })(unit)

  const downloadable = { units: { '1001001': { sprite: true } } }
  assert.equal(hasGroup(null, downloadable), true, 'availability 声明 sprite 时即使没有本机索引也可选')
  assert.equal(hasGroup(undefined, downloadable), true, 'availability 声明 sprite 时忽略未定义的本机索引')
  assert.equal(hasGroup(null), false, '没有 availability 且索引尚未加载时不开放立绘')
  assert.equal(hasGroup(undefined), false, '没有 availability 且索引未定义时不开放立绘')
  assert.equal(hasGroup({}, downloadable), true, 'availability 声明优先于本机索引形状')
  assert.equal(hasGroup({}), false, '缺少 entries 且没有 availability 时不可判为有资源')
  assert.equal(hasGroup({ entries: [] }), false, '空索引且没有 availability 时不可判为有资源')
  assert.equal(hasGroup({ entries: [groupEntry('ch_1006001')] }), false, '不能借用其他单位的立绘组')
  assert.equal(loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: { entries: [groupEntry('ch_1006001')] },
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })({ id: '600102' }), false, '600102 不映射到 1006001 的资源组')
  assert.equal(hasGroup({ entries: [groupEntry('synthetic')] }), false, '非 ch/sd/st 资源组不是立绘候选')
  assert.equal(hasGroup({ entries: [groupEntry('ch_1001001', 'story')] }), false, '其他资源类型不能充当立绘组')
  assert.equal(hasGroup({ entries: [groupEntry('ch_1001001')] }), true, '当前单位的 ch 组可用')
  assert.equal(hasGroup({ entries: [groupEntry('ch_1001001')] }, { units: {} }), true, '没有该单位的声明时回退当前单位的本机组')
  assert.equal(hasGroup({ entries: [groupEntry('sd_1001001')] }), true, '当前单位的真实立绘组可用')
  assert.equal(hasGroup({ entries: [groupEntry('st_1001001')] }), true, '当前单位的 st 组可用')
  assert.equal(loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: { entries: [groupEntry('ch_1001001')] },
    SK_AVAILABILITY: { units: { '1001002': { sprite: false } } },
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })({ id: '1001002', characterId: unit.characterId }), false, '同角色的其他 unitId 不借用 ch 组')

  const canPick = (index) => {
    const hasSpriteGroup = loadPageFunction('skHasDownloadableSpriteGroup', {
      SK_INDEX: index,
      SK_AVAILABILITY: null,
      skSpriteGroupCache: null,
      skSpriteGroupEntries: null,
    })
    const pick = loadPageFunction('skBatchCanPick', {
      skUnitResourceState: () => 'missing',
      skHasDownloadableSpriteGroup: hasSpriteGroup,
    })
    return (char) => pick(char, 'sprites')
  }
  assert.equal(canPick({ entries: [] })(unit), false, '即使单位号有效，空索引也不能提交立绘任务')
  assert.equal(canPick({ entries: [] })(null), false, 'null 单位不可提交立绘任务')
  assert.equal(loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: { entries: [groupEntry('ch_1001001')] },
    SK_AVAILABILITY: { units: { '1001001': { sprite: false } } },
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })(unit), false, '有 availability 单位声明时以 sprite 标记为准')
})

test('批量资格:排除已下载或无资源类别,提交清单不含失效选择', () => {
  const hasSpriteGroup = loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: { entries: [{ key: 'Assets/AssetBundles/Characters/ch_1001002/asset.png', kind: 'chara', group: 'ch_1001002' }] },
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })
  const canPick = loadPageFunction('skBatchCanPick', {
    SK_AVAILABILITY: null,
    skAvailabilityUnit: () => null,
    skUnitResourceState(char, kind) { return char.states[kind] },
    skHasDownloadableSpriteGroup: hasSpriteGroup,
  })
  const complete = {
    id: '1001001',
    storyChapter: { asset: '1001001' },
    states: { portrait: 'ready', voice: 'ready', animation: 'ready', story: 'ready' },
    voiceTracks: [{ fileState: 'ready' }],
    storyEpisodes: [{ r18: true, playable: true }],
  }
  const partial = {
    id: '1001002',
    storyChapter: { asset: '1001002' },
    states: { portrait: 'missing', voice: 'partial', animation: 'missing', story: 'partial' },
    voiceTracks: [{ fileState: 'ready' }, { fileState: 'missing' }],
    storyEpisodes: [{ r18: true, playable: true }, { r18: false, playable: false }],
  }
  const empty = {
    id: 'invalid-unit',
    storyChapter: null,
    states: { portrait: 'none', voice: 'none', animation: 'none', story: 'missing' },
    voiceTracks: [],
    storyEpisodes: [{ r18: true, playable: false }],
  }

  for (const kind of ['voice', 'animation', 'story', 'r18']) {
    assert.equal(canPick(complete, kind), false, `${kind} 已下载时不可选`)
    assert.equal(canPick(empty, kind), false, `${kind} 没有资源时不可选`)
  }
  assert.equal(canPick(complete, 'sprites'), false, '已下载立绘不可选')
  assert.equal(canPick(empty, 'sprites'), false, '无效单位没有可下载立绘')
  assert.deepEqual(['sprites', 'voice', 'animation', 'story', 'r18'].map((kind) => canPick(partial, kind)), [
    true, true, true, true, true,
  ])

  const pickList = loadPageFunction('skBatchPickList', {
    skBatchSource: [complete, partial, empty],
    skBatchPicks: {
      '1001001': { voice: true, sprites: true, story: true, r18: true, animation: true },
      '1001002': { voice: true, sprites: true, story: true, r18: true, animation: true },
      'invalid-unit': { voice: true, sprites: true, story: true, r18: true, animation: true },
    },
    skBatchCanPick: canPick,
    skCharHasR18: (char) => char.storyEpisodes.some((episode) => episode.r18 && episode.playable === true),
    normalizeBatchPick(pick, hasR18) {
      return {
        voice: Boolean(pick.voice),
        sprites: Boolean(pick.sprites),
        animation: Boolean(pick.animation),
        story: Boolean(pick.story),
        r18: Boolean(pick.r18 && hasR18 && !pick.story),
      }
    },
  })
  const submitted = JSON.parse(JSON.stringify(pickList()))
  assert.deepEqual(submitted.map((pick) => pick.id), ['1001002'])
  assert.deepEqual(submitted[0], {
    id: '1001002', voice: true, sprites: true, animation: true, story: true, r18: false,
    assets: {},
  })
})

test('批量语音资格:图鉴语音列表为空时接受 availability 声明', () => {
  const unit = { id: '1014005', voiceTracks: [] }
  const canPick = (availability) => loadPageFunction('skBatchCanPick', {
    SK_AVAILABILITY: availability,
    skUnitResourceState: () => 'none',
  })(unit, 'voice')

  assert.equal(canPick(null), false, '没有语音条目且没有 availability 时不可选')
  assert.equal(canPick({ units: { '1014005': { voice: true } } }), true, 'availability.voice=true 时可下载')
})

test('availability 声明的动画与空剧情章可批量选择,但不能生成 R18 选项', () => {
  const availability = {
    units: { '1014005': { sprite: true, cutin: true, anim: true, voice: true, story: true } },
  }
  const unit = {
    id: '1014005',
    name: '新单位',
    unitName: '制服',
    gallery: {},
    voiceTracks: [],
    storyChapter: { chapterAsset: '1014005', characterId: '1014005', assets: {}, episodes: [] },
    storyEpisodes: [],
  }
  const skAvailabilityUnit = loadPageFunction('skAvailabilityUnit', { SK_AVAILABILITY: availability })
  const skUnitResourceState = loadPageFunction('skUnitResourceState', { skAvailabilityUnit, SK_STORY_LOAD_STATE: 'loaded' })
  const skCharHasR18 = loadPageFunction('skCharHasR18')
  const skCharHasAnimation = loadPageFunction('skCharHasAnimation')
  const skHasAvailableAnimation = loadPageFunction('skHasAvailableAnimation', { skAvailabilityUnit })
  const hasSprite = loadPageFunction('skHasDownloadableSpriteGroup', {
    SK_INDEX: { entries: [] },
    SK_AVAILABILITY: availability,
    skSpriteGroupCache: null,
    skSpriteGroupEntries: null,
  })
  const canPick = loadPageFunction('skBatchCanPick', {
    SK_AVAILABILITY: availability,
    skAvailabilityUnit,
    skUnitResourceState,
    skHasDownloadableSpriteGroup: hasSprite,
  })

  for (const kind of ['sprites', 'voice', 'animation', 'story']) {
    assert.equal(canPick(unit, kind), true, `${kind} availability 分类可批量选择`)
  }
  assert.equal(canPick(unit, 'r18'), false, '空占位章不提供仅 R18 选择')
  const unavailable = { ...unit, id: '1014006', storyChapter: null }
  assert.equal(canPick(unavailable, 'animation'), false)
  assert.equal(canPick(unavailable, 'story'), false)

  const units = [unit, unavailable]
  const animationGlobals = { skCharHasR18, skCharHasAnimation, skHasAvailableAnimation, normalizeBatchPick }
  const restored = loadPageFunction('skLoadBatchPicks', {
    ...animationGlobals,
    readStore: () => JSON.stringify({ [unit.id]: { animation: true, story: true }, [unavailable.id]: { animation: true } }),
    SK_BATCH_KEY: 'test',
    skRosterChars: () => units,
  })()
  assert.equal(restored[unit.id].animation, true, 'availability 动画恢复已保存的选择')
  assert.equal(restored[unit.id].story, true, 'availability 剧情恢复已保存的选择')
  assert.equal(restored[unavailable.id], undefined, '没有动画的单位丢弃旧动画选择')

  const rendered = loadPageFunction('skRenderBatchUnitRow', {
    ...animationGlobals,
    document: { createElement: createBatchNode },
    skJoinText: (values, separator) => values.filter(Boolean).join(separator),
    skVisibleName: (value) => value,
    skBatchPicks: {},
    skNormalizeBatchPick: loadPageFunction('skNormalizeBatchPick', {
      skBatchCanPick: canPick, skCharHasR18, normalizeBatchPick,
    }),
    skBatchCanPick: canPick,
    skUnitResourceState,
    skBatchSubmitting: false,
  })
  const renderedInputs = findBatchInputs(rendered(unit))
  for (const label of ['新单位，制服，角色演出', '新单位，整章剧情']) {
    const input = renderedInputs.find((item) => item.getAttribute('aria-label') === label)
    assert.equal(input?.disabled, false, `${label} 复选框可用`)
    assert.equal(input.parentNode.classList.contains('is-disabled'), false)
  }
  assert.equal(renderedInputs.find((input) => input.getAttribute('aria-label').includes('仅 R18'))?.disabled, true)
  const downloaded = { ...unit, gallery: { bc: {}, tf: [{}] } }
  const downloadedAnimation = findBatchInputs(rendered(downloaded)).find((input) =>
    input.getAttribute('aria-label').includes('角色演出'))
  assert.equal(downloadedAnimation?.disabled, true)
  assert.equal(downloadedAnimation.parentNode.title, '角色演出已下载')

  const picks = {}
  const end = js.indexOf('$("#skBatchStart").addEventListener(')
  const start = js.lastIndexOf('\n  $$(".sk-batch-all").forEach(', end)
  assert.ok(start >= 0 && end > start, '定位全选按钮绑定')
  const clicks = new Map()
  runInNewContext(js.slice(start, end), {
    ...animationGlobals,
    $$: () => ['animation', 'story', 'r18'].map((kind) => ({
      dataset: { skBatchAll: kind },
      addEventListener(_event, click) { clicks.set(kind, click) },
    })),
    skBatchVisibleChars: () => units,
    skBatchSubmitting: false,
    skBatchMode: 'units',
    skBatchPicks: picks,
    skBatchCanPick: canPick,
    skSaveBatchPicks() {},
    skRenderBatch() {},
  })
  clicks.get('r18')()
  assert.deepEqual(picks, {}, '空占位章不会被仅 R18 全选选中')
  clicks.get('story')()
  clicks.get('animation')()

  const pickList = loadPageFunction('skBatchPickList', {
    skBatchSource: units, skBatchPicks: picks, skBatchCanPick: canPick, skCharHasR18, normalizeBatchPick,
  })()
  assert.deepEqual(JSON.parse(JSON.stringify(pickList)), [{
    id: unit.id, voice: false, sprites: true, animation: true, story: true, r18: false, assets: {},
  }], '全选后可下载动画与剧情进入清单，剧情连带立绘')
})

test('批量任务:一次提交全部 payload,不等待终态;POST 冲突会中止后续', async () => {
  const submit = loadPageFunction('skSubmitBatchPayloads')
  const events = []
  const ids = await submit(
    [{ name: 'voice' }, { name: 'sprites' }, { name: 'story' }],
    async (payload) => {
      events.push('post:' + payload.name)
      return 'task-' + payload.name
    }
  )

  assert.deepEqual(events, ['post:voice', 'post:sprites', 'post:story'])
  assert.deepEqual(Array.from(ids), ['task-voice', 'task-sprites', 'task-story'])

  const attempted = []
  await assert.rejects(submit(
    [{ name: 'first' }, { name: 'conflict' }, { name: 'must-not-run' }],
    async (payload) => {
      attempted.push(payload.name)
      if (payload.name === 'conflict') throw new Error('HTTP 409 已有任务')
      return payload.name
    }
  ), /HTTP 409/u)
  assert.deepEqual(attempted, ['first', 'conflict'])
  assert.doesNotMatch(js, /skWaitBatchTaskTerminal/u, '批量提交不再等待单个任务终态')
})

test('批量完成:每个任务完成即软刷新观看层,不再整页重载', () => {
  assert.doesNotMatch(js, /window\.location\.reload\(\)/u)
  assert.match(js, /async function skRefreshViewData\(\)/u)
  assert.match(js, /await skApplyViewOverlay\(\)/u)
  assert.match(js, /skBuildCharsFromBook\(\)/u)
  const check = pageFunctionSource('skCheckViewReload')
  assert.match(check, /skPendingViewTasks\.delete\(id\)/u)
  assert.match(check, /skScheduleViewRefresh\(400\)/u)
  assert.match(js, /function skStartViewPoll\(\)/u)
  assert.match(js, /skViewPollTimer = window\.setInterval/u)
  assert.match(pageFunctionSource('skStartDownload'), /skStartViewPoll\(\)/u)
})

test('?batch=1:数据加载完成后自动打开批量弹层并清掉 query', () => {
  assert.match(js, /skOpenBatchFromQuery\(\)/u)
  assert.match(js, /new URLSearchParams\(window\.location\.search\)\.get\("batch"\) === "1"/u)
  assert.match(js, /if \(!skBatchQueryPending\) return/u)
  assert.match(js, /window\.history\.replaceState\(null, "", window\.location\.pathname \+ window\.location\.hash\)/u)
})

test('角色剧情分类移除后不再持久化查看筛选，批量里的仅 R18 选项仍在', () => {
  assert.doesNotMatch(js, /sk-r18-only|skR18OnlyIds|skApplyR18Picks|skRefreshR18Note/u)
  assert.doesNotMatch(html, /id="skR18Note"|id="skR18Clear"/u)
  assert.doesNotMatch(js, /playable: episodes\.some\(function \(episode\) \{ return episode\.playable === true; \}\)/u)

  // 批量下载仍使用整章脚本 bundle，只裁剪随包附带的场景素材。
  assert.match(js, /\["r18", "仅 R18"\]/u)
  assert.match(js, /function skCharHasR18\(char\)/u)

  // 角色分类可能为空:没有章节时留在原分类,不带着未选中的分类渲染。
  assert.match(js, /var previousArc = skState\.arc;/u)
  assert.match(js, /if \(!first \|\| !first\.chapters\.length\) \{\s*skState\.arc = previousArc/u)
})

test('资源完整性提示已移除:首页缺口、章节素材 meter 与立绘覆盖文案都不再出现', () => {
  assert.doesNotMatch(html, /skHeroGap/u)
  assert.doesNotMatch(js, /skHeroGap/u)
  assert.doesNotMatch(js, /assetBar|assetTotal|assetHave|sk-asset-meter/u)
  assert.doesNotMatch(js, /charaCoverage|coverageById|资源完整性|立绘条目 /u)
  assert.doesNotMatch(css, /sk-hero-gap|sk-asset-meter/u)

  // 剧集状态按整章素材判定，不只看剧本是否编译过。
  assert.match(js, /var playback = skEpisodePlaybackState\(chapter, episode\)/u)
  assert.match(js, /state\.textContent = playback\.playable \? "可播放" : playback\.reason/u)
})

test('剧情章节批量聚合为单个整章 payload,并合并去重章节素材组', () => {
  const payload = chaptersStoryPayload('tskx', [
    { asset: 'MainScenario0001', assets: { bg: ['BG_01'], se: ['SE_01'] } },
    { id: '1001001', assets: { bg: ['BG_01'], cutin: ['CUTIN_01'] } },
  ], { allowVersionChange: true })

  assert.deepEqual(payload, {
    limit: 0,
    quality: 'HighQuality',
    game: 'tskx',
    kinds: ['story', 'bg', 'bgm', 'se', 'ui', 'cutin', 'chara', 'voice', 'picturebook'],
    groups: ['MainScenario0001', '1001001', 'BG_01', 'SE_01', 'CUTIN_01'],
    allow_version_change: true,
  })
  assert.throws(() => chaptersStoryPayload('tskx', []), /章节列表不能为空/u)
  assert.match(js, /chaptersStoryPayload\(SK_DL_GAME,\s*chapters\)/u)
})

test('合并后的活动类别不进入按单章勾选的批量弹层', () => {
  const batchAsset = loadPageFunction('skBatchChapterAsset')
  assert.equal(batchAsset({ asset: 'HomeEventScenario0001', parts: [] }), 'HomeEventScenario0001')
  assert.equal(batchAsset({
    asset: 'event-group-home',
    parts: [
      { asset: 'HomeEventScenario0001' },
      { asset: 'HomeEventScenario0002' },
    ],
  }), '', '跨多个资源的类别没有单一 chapterAsset，不能按单章提交')
  assert.equal(batchAsset({
    asset: '103402',
    parts: [{ asset: '103402' }],
  }), '103402', '单资源类别仍可按真实章节名提交')
})

test('批量章节资格:素材未下载但章节条目存在时仍可勾选整章', () => {
  // metadata seed 只带章节脚本，playable 全为 false；批量勾选不能要求可播放，
  // 否则空库首装后所有章节都提交不进整章任务。
  const canPick = loadPageFunction('skBatchChapterCanPick', {
    skBatchChapterAsset: (chapter) => String(chapter && (chapter.asset || chapter.id) || ''),
  })

  assert.equal(canPick({ asset: 'MainScenario0001', episodes: [{ playable: false }] }), true, '素材未下载的章节仍可勾选')
  assert.equal(canPick({ asset: 'MainScenario0001', episodes: [{ playable: true }] }), true, '已下载章节保持可选')
  assert.equal(canPick({ id: '1001001', episodes: [{ playable: false }] }), true, '只有 id 的章节按 id 勾选')
  assert.equal(canPick({ asset: 'MainScenario0001', episodes: [] }), false, '没有章节条目不可勾选')
  assert.equal(canPick({ asset: 'MainScenario0001', episodes: null }), false, 'episodes 不是数组不可勾选')
  assert.equal(canPick({ asset: '', episodes: [{ playable: true }] }), false, 'asset 为空不可勾选')
  assert.equal(canPick({ asset: 'Main Scenario 0001', episodes: [{ playable: true }] }), false, 'asset 含非法字符不可勾选')
  assert.equal(canPick(null), false, '空章节不可勾选')
})

test('批量请求体按 UTF-8 字节计数,恰好 64 KiB 可提交,超出即拦截', () => {
  assert.match(js, /var API_MAX_BODY\s*=\s*64\s*\*\s*1024/u)
  assert.match(js, /function skJsonUtf8Bytes\(payload\)/u)
  assert.match(js, /new TextEncoder\(\)\.encode\(JSON\.stringify\(payload\)\)\.byteLength/u)

  const byteLength = loadPageFunction('skJsonUtf8Bytes', { TextEncoder })
  const limit = 64 * 1024
  const exactLimit = { body: 'x'.repeat(limit - 11) }
  assert.equal(byteLength(exactLimit), limit)
  assert.equal(byteLength({ body: exactLimit.body + 'x' }), limit + 1)
  assert.equal(byteLength({ body: '星' }), Buffer.byteLength(JSON.stringify({ body: '星' }), 'utf8'))
  assert.match(js, /payloadBytes\s*>\s*API_MAX_BODY/u)
  assert.match(js, /请求体超过 64 KiB，请减少选择/u)
})
