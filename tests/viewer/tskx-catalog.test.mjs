import assert from 'node:assert/strict'
import test from 'node:test'
import {
  loadTskxDirectory,
  loadTskxCharaTable,
  loadTskxStoryDoc,
  loadTskxStoryTitles,
  pickGalleryClips,
  playHref,
  UNIT_CAMPS,
  UNIT_ROLES,
  unitAnimationAssets,
  unitAnimationVariants,
  unitAnimations,
  unitBookVoice,
  unitCampName,
  unitCutinAssets,
  unitIcon,
  unitPortrait,
  unitRoleName,
  unitStory,
  unitTransformAssets,
  unitUniformPortrait,
  unitVoices,
} from '../../viewer/app/games/tskx/tskx-catalog.js'
import { res } from './helpers.mjs'

// tests/viewer/tskx-catalog.test.mjs

/** @param {object} [overrides] - 覆盖字段。@returns {object} 合法的图鉴文档。 */
function book(overrides = {}) {
  return {
    schema: 1,
    source: { appVersion: '1.0.0' },
    counts: { units: 1, characters: 1, names: 1, voices: 0 },
    camps: [{ id: 1, unitCount: 1 }],
    units: [{
      unitId: 1001001, characterId: 1001001, characterName: 'フィオナ', characterNameKana: '',
      fullName: '星見ほしみフィオナ', unitName: '流星の姫君', rarity: 5, maxRarity: 5, camp: 1,
      affiliation: 1, schoolYear: 1, committee: '星徒会', hobby: '', birthday: '5月29日',
      constellation: 1, guardianStar: '太陽', cv: '月城 黒魅', profile: '', voices: [],
    }],
    characters: [{ characterId: 1001001, name: 'フィオナ', unitIds: [1001001] }],
    ...overrides,
  }
}

/** @param {object} [overrides] - 覆盖字段。@returns {object} 合法的剧情文档。 */
function story(overrides = {}) {
  return {
    schema: 1,
    counts: { mainEpisodes: 1, eventEpisodes: 0, charaEpisodes: 1, episodes: 2, chapters: 1, playableChapters: 1, playableEpisodes: 2, libraryOnlyChapters: 0 },
    chapters: [{
      chapterAsset: 'MainScenario0001', area: 'main', title: '第1章', episodeCount: 1, playable: true,
      episodes: [{ scenarioNo: '第1話', title: 'はじまり' }],
    }],
    ...overrides,
  }
}

/** @param {object} [overrides] - 覆盖字段。@returns {object} 合法的覆盖文档。 */
function coverage(overrides = {}) {
  return {
    schema: 1,
    categories: {
      chara: { entries: 1, present: 1, missing: 0, missingBundles: 0 },
      voice: { entries: 1, present: 1, missing: 0, missingBundles: 0 },
      cutin: { entries: 1, present: 1, missing: 0, missingBundles: 0 },
      anim: { entries: 1, present: 1, missing: 0, missingBundles: 0 },
    },
    ...overrides,
  }
}

/** @param {string} key - 索引键。@param {object} [overrides] - 覆盖字段。@returns {object} 索引条目。 */
function entry(key, overrides = {}) {
  return { key, kind: 'chara', group: '', tags: [], files: [], complete: true, ...overrides }
}

/** @param {string} path - 代际内路径。@param {string} [role='texture'] - 文件角色。@param {string} [sha] - 内容哈希。@returns {object} 文件。 */
function file(path, role = 'texture', sha = 'a'.repeat(64)) {
  return { path, role, bytes: 1, sha256: sha }
}

test('角色目录读取:只请求 book 与 coverage 并校验', async () => {
  const urls = []
  const fetchImpl = async (url) => {
    urls.push(url)
    if (url.endsWith('/book.json')) return res(book())
    return res(coverage())
  }
  const result = await loadTskxDirectory('/lib/', { fetchImpl })
  assert.deepEqual(urls, [
    '/lib/derived/tskx/book.json',
    '/lib/derived/tskx/coverage.json',
  ])
  assert.equal(result.book.counts.units, 1)
  assert.equal(result.coverage.categories.chara.present, 1)
  assert.equal(result.root, '/lib')
  assert.equal(Object.hasOwn(result, 'story'), false)
})

test('角色目录读取:坏 schema、缺数组、非字符串名字显式报错', async () => {
  const run = (payload) => loadTskxDirectory('/lib', {
    fetchImpl: async (url) => res(url.endsWith('/book.json') ? payload : coverage()),
  })
  await assert.rejects(run(book({ schema: 2 })), /book\.schema/)
  await assert.rejects(run(book({ units: null })), /book\.units/)
  await assert.rejects(run(book({ units: [{ ...book().units[0], characterName: 7 }] })), /characterName/)
  // 空名字合法:官方清单发现的新单位在剧情下载前没有名字(占位),图鉴
  // 更新后重跑 import_offline 补上。
  await run(book({ units: [{ ...book().units[0], characterName: '', unitName: '' }] }))
  await assert.rejects(run(book({ characters: [{ characterId: 1, name: '', unitIds: [] }] })), /characters\[0\]\.name/)
})

test('剧情目录读取:只请求 story 且形状校验失败时抛出', async () => {
  const urls = []
  const result = await loadTskxStoryDoc('/lib/', {
    fetchImpl: async (url) => {
      urls.push(url)
      return res(story())
    },
  })
  assert.deepEqual(urls, ['/lib/derived/tskx/story.json'])
  assert.equal(result.counts.chapters, 1)

  await assert.rejects(loadTskxStoryDoc('/lib', {
    fetchImpl: async () => res(story({ schema: 2 })),
  }), /story\.schema/u)
})

test('卡片头像:优先方形 Thumb_005/L,回退 Thumb_003,缺件返回 null', () => {
  const index = { entries: [
    entry('Assets/Sprites/Chara/Thumb_001/chara_1001001_2_1.png', { kind: 'icon', files: [file('x')] }),
    entry('Assets/Sprites/Chara/Thumb_003/chara_1001001_2_1.png', { kind: 'icon', files: [file('y')] }),
    entry('Assets/Sprites/Chara/Thumb_005/L/chara_1001001_2_1.png', { kind: 'icon', files: [file('w')] }),
    entry('Assets/Sprites/Chara/Thumb_006/chara_1001001_2_1.png', { kind: 'icon', files: [file('z')] }),
  ] }
  assert.match(unitIcon(index, 1001001).key, /Thumb_005\/L/)
  const headOnly = { entries: [
    entry('Assets/Sprites/Chara/Thumb_001/chara_1001001_2_1.png', { kind: 'icon', files: [file('x')] }),
    entry('Assets/Sprites/Chara/Thumb_003/chara_1001001_2_1.png', { kind: 'icon', files: [file('y')] }),
  ] }
  assert.match(unitIcon(headOnly, 1001001).key, /Thumb_003/)
  const sheetOnly = { entries: [
    entry('Assets/Sprites/Chara/Thumb_006/chara_1001001_2_1.png', { kind: 'icon', files: [file('z')] }),
  ] }
  assert.equal(unitIcon(sheetOnly, 1001001), null, 'Thumb_006 表情拼图不能当头像')
  const smallOnly = { entries: [
    entry('Assets/Sprites/Chara/Thumb_006/chara_1001001_2_1.png', { kind: 'icon', files: [file('z')] }),
    entry('Assets/Sprites/Chara/Thumb_001/chara_1001001_2_1.png', { kind: 'icon', files: [file('x')] }),
  ] }
  assert.match(unitIcon(smallOnly, 1001001).key, /Thumb_001/)
  assert.equal(unitIcon(index, 1001002), null)
})

test('阵营与定位:接口只给 id,按游戏内名称解析,未知 id 返回空串', () => {
  assert.deepEqual(UNIT_CAMPS.map((item) => item.id), [1, 2, 3])
  assert.deepEqual(UNIT_CAMPS.map((item) => item.name), ['人族', '神族', '魔族'])
  // 顺序即游戏内出手顺序:速度型(CT 最短)在前,防御型(CT 最长)在后。
  assert.deepEqual(UNIT_ROLES.map((item) => [item.id, item.name]), [
    [1, '攻击型'], [2, '速度型'], [3, '防御型'], [4, '辅助型'], [5, '治疗型'],
  ])
  assert.equal(unitCampName('1'), '人族')
  assert.equal(unitCampName(3), '魔族')
  assert.equal(unitCampName(0), '')
  assert.equal(unitCampName('x'), '')
  assert.equal(unitRoleName(5), '治疗型')
  assert.equal(unitRoleName(99), '')
  assert.equal(unitRoleName(null), '')
})

test('全身立绘:优先 m1、其次 m0,不拿卡面 c 充数', () => {
  const base = '/lib/tskx/'
  const index = { entries: [
    entry('Assets/Chara/HighQuality/general/ch_1001001_c.skel.bytes', { group: 'ch_1001001', files: [file('assets/c.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_c.atlas.txt', { group: 'ch_1001001', files: [file('assets/c.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_c.png', { group: 'ch_1001001', files: [file('assets/c.png')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m0.skel.bytes', { group: 'ch_1001001', files: [file('assets/m0.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m0.atlas.txt', { group: 'ch_1001001', files: [file('assets/m0.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m0.png', { group: 'ch_1001001', files: [file('assets/m0.png')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m1.skel.bytes', { group: 'ch_1001001', files: [file('assets/m1.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m1.atlas.txt', { group: 'ch_1001001', files: [file('assets/m1.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001001_m1.png', { group: 'ch_1001001', files: [file('assets/m1.png')] }),
    // 只有卡面背景和基础服装:退回 m0。
    entry('Assets/Chara/HighQuality/general/ch_1001002_c.skel.bytes', { group: 'ch_1001002', files: [file('assets/c2.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001002_c.atlas.txt', { group: 'ch_1001002', files: [file('assets/c2.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001002_c.png', { group: 'ch_1001002', files: [file('assets/c2.png')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001002_m0.skel.bytes', { group: 'ch_1001002', files: [file('assets/b.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001002_m0.atlas.txt', { group: 'ch_1001002', files: [file('assets/b.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001002_m0.png', { group: 'ch_1001002', files: [file('assets/b.png')] }),
    // 只有卡面背景:返回 null,页面退回图鉴缩略图。
    entry('Assets/Chara/HighQuality/general/ch_1001003_c.skel.bytes', { group: 'ch_1001003', files: [file('assets/d.skel.bytes', 'skel')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001003_c.atlas.txt', { group: 'ch_1001003', files: [file('assets/d.atlas.txt', 'atlas')] }),
    entry('Assets/Chara/HighQuality/general/ch_1001003_c.png', { group: 'ch_1001003', files: [file('assets/d.png')] }),
  ] }

  const m1 = unitPortrait(index, 1001001, base)
  assert.equal(m1.variant, 'm1')
  assert.equal(m1.kind, 'portrait')
  assert.equal(m1.urls.skel, '/lib/tskx/assets/m1.skel.bytes')
  assert.equal(m1.urls.atlas, '/lib/tskx/assets/m1.atlas.txt')
  assert.deepEqual(m1.urls.images, ['/lib/tskx/assets/m1.png'])

  assert.equal(unitPortrait(index, 1001002, base).variant, 'm0')
  assert.equal(unitPortrait(index, 1001003, base), null)
  assert.equal(unitPortrait(index, 1001004, base), null)
  // 指定变体时即使 m1 存在也取 m0，供角色详情页单列校服立绘。
  assert.equal(unitPortrait(index, 1001001, base, 'm0').variant, 'm0')
  assert.equal(unitPortrait(index, 1001001, base, 'm0').urls.skel, '/lib/tskx/assets/m0.skel.bytes')
})

test('校服立绘:同一角色取单位号最小的 m0,缺件时按顺序继续找', () => {
  const base = '/lib/'
  const chara = (unitId, variant, sha) => {
    const group = `ch_${unitId}`
    const dir = `Assets/Chara/HighQuality/general/${group}`
    return [
      entry(`${dir}/${group}_${variant}.skel.bytes`, { group, files: [file(`assets/${group}-${variant}.skel.bytes`, 'skel', sha)] }),
      entry(`${dir}/${group}_${variant}.atlas.txt`, { group, files: [file(`assets/${group}-${variant}.atlas.txt`, 'atlas', sha)] }),
      entry(`${dir}/${group}_${variant}.png`, { group, files: [file(`assets/${group}-${variant}.png`, 'texture', sha)] }),
    ]
  }
  const index = { entries: [
    ...chara(1001002, 'm0', 'b'.repeat(64)),
    ...chara(1001001, 'm0', 'c'.repeat(64)),
    ...chara(1001001, 'm1', 'd'.repeat(64)),
  ] }

  const uniform = unitUniformPortrait(index, [1001002, 1001001], base)
  assert.equal(uniform.variant, 'm0')
  assert.equal(uniform.unitId, '1001001')
  assert.equal(uniform.urls.skel, '/lib/assets/ch_1001001-m0.skel.bytes')
  // 最低单位没有 m0 时继续找下一套，不拿 m1 或别的服装顶替。
  assert.equal(unitUniformPortrait(index, [1001003, 1001002], base).unitId, '1001002')
  assert.equal(unitUniformPortrait(index, [1001003], base), null)
})

test('图鉴动画:adult 完整时一律优先并标 X,m1 抽卡、m0 变身', () => {
  const base = '/lib/'
  const anim = (unitId, layer, variant, ext, path, sha) => entry(
    `Assets/AssetBundles/GachaCharaAnim/HighQuality/${layer}/tf_${unitId}/tf_${unitId}_${variant}.${ext}`,
    {
      kind: 'anim',
      group: `tf_${unitId}`,
      files: path ? [file(path, ext === 'skel.bytes' ? 'skel' : ext === 'atlas.txt' ? 'atlas' : 'texture', sha)] : [],
    },
  )
  const index = { entries: [
    // 成人版内容不同:两套都取 adult 并标 X。
    anim(1001001, 'general', 'm1', 'skel.bytes', 'assets/g1.skel.bytes', 'g1'),
    anim(1001001, 'general', 'm1', 'atlas.txt', 'assets/g1.atlas.txt', 'g1'),
    anim(1001001, 'general', 'm1', 'png', 'assets/g1.png', 'g1'),
    anim(1001001, 'adult', 'm1', 'skel.bytes', 'assets/a1.skel.bytes', 'a1'),
    anim(1001001, 'adult', 'm1', 'atlas.txt', 'assets/a1.atlas.txt', 'a1'),
    anim(1001001, 'adult', 'm1', 'png', 'assets/a1.png', 'a1'),
    anim(1001001, 'general', 'm0', 'skel.bytes', 'assets/g0.skel.bytes', 'g0'),
    anim(1001001, 'general', 'm0', 'atlas.txt', 'assets/g0.atlas.txt', 'g0'),
    anim(1001001, 'general', 'm0', 'png', 'assets/g0.png', 'g0'),
    anim(1001001, 'adult', 'm0', 'skel.bytes', 'assets/a0.skel.bytes', 'a0'),
    anim(1001001, 'adult', 'm0', 'atlas.txt', 'assets/a0.atlas.txt', 'a0'),
    anim(1001001, 'adult', 'm0', 'png', 'assets/a0.png', 'a0'),
    // 成人版逐文件哈希一致,仍然优先成人版并标 X(新角色常见这套资源)。
    anim(1001002, 'general', 'm1', 'skel.bytes', 'assets/s1.skel.bytes', 's1'),
    anim(1001002, 'general', 'm1', 'atlas.txt', 'assets/s1.atlas.txt', 's1'),
    anim(1001002, 'general', 'm1', 'png', 'assets/s1.png', 's1'),
    anim(1001002, 'adult', 'm1', 'skel.bytes', 'assets/s1a.skel.bytes', 's1'),
    anim(1001002, 'adult', 'm1', 'atlas.txt', 'assets/s1a.atlas.txt', 's1'),
    anim(1001002, 'adult', 'm1', 'png', 'assets/s1a.png', 's1'),
    anim(1001002, 'general', 'm0', 'skel.bytes', 'assets/s0.skel.bytes', 's0'),
    anim(1001002, 'general', 'm0', 'atlas.txt', 'assets/s0.atlas.txt', 's0'),
    anim(1001002, 'general', 'm0', 'png', 'assets/s0.png', 's0'),
    anim(1001002, 'adult', 'm0', 'skel.bytes', 'assets/s0a.skel.bytes', 's0'),
    anim(1001002, 'adult', 'm0', 'atlas.txt', 'assets/s0a.atlas.txt', 's0'),
    anim(1001002, 'adult', 'm0', 'png', 'assets/s0a.png', 's0'),
    // 成人版缺贴图:整套不完整,回退一般版。
    anim(1001003, 'general', 'm1', 'skel.bytes', 'assets/h1.skel.bytes', 'h1'),
    anim(1001003, 'general', 'm1', 'atlas.txt', 'assets/h1.atlas.txt', 'h1'),
    anim(1001003, 'general', 'm1', 'png', 'assets/h1.png', 'h1'),
    anim(1001003, 'adult', 'm1', 'skel.bytes', 'assets/h1a.skel.bytes', 'h1a'),
    // 只有 m1 的不完整件。
    anim(1001004, 'general', 'm1', 'skel.bytes', 'assets/i1.skel.bytes', 'i1'),
    anim(1001004, 'general', 'm1', 'atlas.txt', 'assets/i1.atlas.txt', 'i1'),
  ] }

  const xRows = unitAnimationVariants(index, 1001001, base)
  assert.deepEqual(xRows.map((row) => [row.variant, row.layer, row.x]), [
    ['m1', 'adult', true], ['m0', 'adult', true],
  ])
  assert.equal(xRows[0].urls.skel, '/lib/assets/a1.skel.bytes')
  assert.equal(xRows[1].urls.skel, '/lib/assets/a0.skel.bytes')
  // layers 保留 general/adult 两套地址,供变身组合取同层资源。
  assert.equal(xRows[0].layers.general.skel, '/lib/assets/g1.skel.bytes')
  assert.equal(xRows[0].layers.adult.skel, '/lib/assets/a1.skel.bytes')
  assert.equal(unitAnimationAssets(index, 1001001, base).variant, 'm1')

  const sameRows = unitAnimationVariants(index, 1001002, base)
  assert.deepEqual(sameRows.map((row) => [row.variant, row.layer, row.x]), [
    ['m1', 'adult', true], ['m0', 'adult', true],
  ])
  assert.equal(sameRows[0].urls.skel, '/lib/assets/s1a.skel.bytes')

  const fallback = unitAnimationVariants(index, 1001003, base)
  assert.deepEqual(fallback.map((row) => [row.variant, row.layer, row.x]), [['m1', 'general', false]])
  assert.equal(unitAnimationAssets(index, 1001003, base).urls.skel, '/lib/assets/h1.skel.bytes')
  assert.deepEqual(unitAnimationVariants(index, 1001004, base), [])
  assert.equal(unitAnimationAssets({ entries: [] }, 1001001, base), null)
})

test('变身组合:m0 裸体层与 m1 着装层按同一版本配对', () => {
  const base = '/lib/'
  const anim = (unitId, layer, variant, ext, path, sha) => entry(
    `Assets/AssetBundles/GachaCharaAnim/HighQuality/${layer}/tf_${unitId}/tf_${unitId}_${variant}.${ext}`,
    {
      kind: 'anim',
      group: `tf_${unitId}`,
      files: [file(path, ext === 'skel.bytes' ? 'skel' : ext === 'atlas.txt' ? 'atlas' : 'texture', sha)],
    },
  )
  const pair = (unitId, layer, variant, dir, sha) => [
    anim(unitId, layer, variant, 'skel.bytes', `assets/${dir}.skel.bytes`, sha),
    anim(unitId, layer, variant, 'atlas.txt', `assets/${dir}.atlas.txt`, sha),
    anim(unitId, layer, variant, 'png', `assets/${dir}.png`, sha),
  ]
  const index = { entries: [
    // 1001001:m0、m1 的成人版都与一般版不同,两层都取 adult。
    ...pair(1001001, 'general', 'm1', 'g1', 'g1'),
    ...pair(1001001, 'adult', 'm1', 'a1', 'a1'),
    ...pair(1001001, 'general', 'm0', 'g0', 'g0'),
    ...pair(1001001, 'adult', 'm0', 'a0', 'a0'),
    // 1001005:只有 m0 有成人版,m1 缺成人版;裸体层用 adult,着装层退回 general。
    ...pair(1001005, 'general', 'm1', 'm1g', 'm1g'),
    ...pair(1001005, 'general', 'm0', 'm0g', 'm0g'),
    ...pair(1001005, 'adult', 'm0', 'm0x', 'm0x'),
    // 1001003:只有 m1,没有裸体层,不能组合。
    ...pair(1001003, 'general', 'm1', 'h1', 'h1'),
  ] }

  const xPair = unitTransformAssets(index, 1001001, base)
  assert.equal(xPair.layer, 'adult')
  assert.equal(xPair.x, true)
  assert.equal(xPair.nude.skel, '/lib/assets/a0.skel.bytes')
  assert.equal(xPair.clothed.skel, '/lib/assets/a1.skel.bytes')

  const mixed = unitTransformAssets(index, 1001005, base)
  assert.equal(mixed.layer, 'adult')
  assert.equal(mixed.x, true)
  assert.equal(mixed.nude.skel, '/lib/assets/m0x.skel.bytes')
  assert.equal(mixed.clothed.skel, '/lib/assets/m1g.skel.bytes')

  assert.equal(unitTransformAssets(index, 1001003, base), null)
  assert.equal(unitTransformAssets({ entries: [] }, 1001001, base), null)
})

test('图鉴片段:普通 EX 只取 cut_1..cut_5,cut_6 不并入连段', () => {
  const clips = pickGalleryClips([
    'wait_45F', 'cut_1', 'cut_2', 'cut_3', 'cut_4', 'cut_5', 'cut_6', 'cut_out', 'cut_1_FB',
  ])
  assert.equal(clips.idle, 'wait_45F')
  assert.equal(clips.cut, 'cut_1')
  assert.deepEqual(clips.cuts, ['cut_1', 'cut_2', 'cut_3', 'cut_4', 'cut_5'])
  assert.equal(clips.outro, 'cut_out')
  // tf 骨架只有一个 cut_N，编号因单位而异；首个片段要按编号取，不能写死 cut_1。
  assert.equal(pickGalleryClips(['cut_4', 'wait_45F', 'cut_out']).cut, 'cut_4')
  assert.deepEqual(pickGalleryClips([]), { idle: '', cut: '', cuts: [], outro: '' })
})

test('演出骨架:拆分索引没有 sha256 时成人版完整就用成人版', () => {
  const base = '/lib/'
  const anim = (unitId, layer, variant, ext, path) => entry(
    `Assets/AssetBundles/GachaCharaAnim/HighQuality/${layer}/tf_${unitId}/tf_${unitId}_${variant}.${ext}`,
    {
      kind: 'anim',
      group: `tf_${unitId}`,
      files: [{
        path,
        role: ext === 'skel.bytes' ? 'skel' : ext === 'atlas.txt' ? 'atlas' : 'texture',
        bytes: 1,
      }],
    },
  )
  const split = (unitId, generalDir, adultDir) => [
    anim(unitId, 'general', 'm0', 'skel.bytes', `assets/anim/${generalDir}/tf_${unitId}_m0.skel.bytes`),
    anim(unitId, 'general', 'm0', 'atlas.txt', `assets/anim/${generalDir}/tf_${unitId}_m0.atlas.txt`),
    anim(unitId, 'general', 'm0', 'png', `assets/anim/${generalDir}/tf_${unitId}_m0.png`),
    anim(unitId, 'adult', 'm0', 'skel.bytes', `assets/anim/${adultDir}/tf_${unitId}_m0.skel.bytes`),
    anim(unitId, 'adult', 'm0', 'atlas.txt', `assets/anim/${adultDir}/tf_${unitId}_m0.atlas.txt`),
    anim(unitId, 'adult', 'm0', 'png', `assets/anim/${adultDir}/tf_${unitId}_m0.png`),
  ]

  const differ = unitAnimationVariants({ entries: split(1001001, 'aaaa1111', 'bbbb2222') }, 1001001, base)
  assert.deepEqual(differ.map((row) => [row.layer, row.x]), [['adult', true]])

  const same = unitAnimationVariants({ entries: split(1001002, 'cccc3333', 'cccc3333') }, 1001002, base)
  assert.deepEqual(same.map((row) => [row.layer, row.x]), [['adult', true]])
})

test('过场骨架:bc 与 ex 分开取,adult 完整时一律优先', () => {
  const base = '/lib/'
  const cutin = (unitId, layer, prefix, ext, path, sha) => entry(
    `Assets/AssetBundles/Cutin/Characters/HighQuality/${layer}/${unitId}/${prefix}_${unitId}.${ext}`,
    {
      kind: 'cutin',
      group: String(unitId),
      files: path ? [file(path, ext === 'skel.bytes' ? 'skel' : ext === 'atlas.txt' ? 'atlas' : 'texture', sha)] : [],
    },
  )
  const index = { entries: [
    // bc 成人版内容不同:取 adult 并标 X。
    cutin(1001001, 'general', 'bc', 'skel.bytes', 'assets/bc.skel.bytes', 'bc'),
    cutin(1001001, 'general', 'bc', 'atlas.txt', 'assets/bc.atlas.txt', 'bc'),
    cutin(1001001, 'general', 'bc', 'png', 'assets/bc.png', 'bc'),
    cutin(1001001, 'adult', 'bc', 'skel.bytes', 'assets/bcx.skel.bytes', 'bcx'),
    cutin(1001001, 'adult', 'bc', 'atlas.txt', 'assets/bcx.atlas.txt', 'bcx'),
    cutin(1001001, 'adult', 'bc', 'png', 'assets/bcx.png', 'bcx'),
    // ex 两套哈希一致,仍优先成人版并标 X。
    cutin(1001001, 'general', 'ex', 'skel.bytes', 'assets/ex.skel.bytes', 'ex'),
    cutin(1001001, 'general', 'ex', 'atlas.txt', 'assets/ex.atlas.txt', 'ex'),
    cutin(1001001, 'general', 'ex', 'png', 'assets/ex.png', 'ex'),
    cutin(1001001, 'adult', 'ex', 'skel.bytes', 'assets/exa.skel.bytes', 'ex'),
    cutin(1001001, 'adult', 'ex', 'atlas.txt', 'assets/exa.atlas.txt', 'ex'),
    cutin(1001001, 'adult', 'ex', 'png', 'assets/exa.png', 'ex'),
    // 成人版缺贴图:回退一般版。
    cutin(1001002, 'general', 'bc', 'skel.bytes', 'assets/bc2.skel.bytes', 'bc2'),
    cutin(1001002, 'general', 'bc', 'atlas.txt', 'assets/bc2.atlas.txt', 'bc2'),
    cutin(1001002, 'general', 'bc', 'png', 'assets/bc2.png', 'bc2'),
    cutin(1001002, 'adult', 'bc', 'skel.bytes', 'assets/bc2a.skel.bytes', 'bc2a'),
    // 只有成人版:仍标 X。
    cutin(1001003, 'adult', 'bc', 'skel.bytes', 'assets/bc3.skel.bytes', 'bc3'),
    cutin(1001003, 'adult', 'bc', 'atlas.txt', 'assets/bc3.atlas.txt', 'bc3'),
    cutin(1001003, 'adult', 'bc', 'png', 'assets/bc3.png', 'bc3'),
  ] }

  const bc = unitCutinAssets(index, 1001001, base, 'bc')
  assert.equal(bc.kind, 'bc')
  assert.equal(bc.layer, 'adult')
  assert.equal(bc.x, true)
  assert.equal(bc.urls.skel, '/lib/assets/bcx.skel.bytes')
  assert.equal(bc.urls.atlas, '/lib/assets/bcx.atlas.txt')
  assert.deepEqual(bc.urls.images, ['/lib/assets/bcx.png'])

  const ex = unitCutinAssets(index, 1001001, base, 'ex')
  assert.equal(ex.kind, 'ex')
  assert.equal(ex.layer, 'adult')
  assert.equal(ex.x, true)
  assert.equal(ex.urls.skel, '/lib/assets/exa.skel.bytes')

  const fallback = unitCutinAssets(index, 1001002, base, 'bc')
  assert.equal(fallback.layer, 'general')
  assert.equal(fallback.x, false)
  assert.equal(fallback.urls.skel, '/lib/assets/bc2.skel.bytes')

  const adultOnly = unitCutinAssets(index, 1001003, base, 'bc')
  assert.equal(adultOnly.layer, 'adult')
  assert.equal(adultOnly.x, true)
  assert.equal(adultOnly.urls.skel, '/lib/assets/bc3.skel.bytes')

  assert.equal(unitCutinAssets(index, 1001002, base, 'ex'), null)
  assert.equal(unitCutinAssets({ entries: [] }, 1001001, base, 'bc'), null)
  assert.throws(() => unitCutinAssets(index, 1001001, base, 'normal'), /bc 或 ex/)
})

test('语音:只收本单位前缀,按文件名排序,坏文件不生成地址', () => {
  const index = { entries: [
    entry('ImportChara/1001001/a002.ogg', { kind: 'voice', files: [file('assets/2.ogg', 'audio')] }),
    entry('ImportChara/1001001/a001.ogg', { kind: 'voice', files: [file('assets/1.ogg', 'audio')] }),
    entry('ImportChara/1001001/bad.ogg', { kind: 'voice', files: [] }),
    entry('ImportChara/1001002/a001.ogg', { kind: 'voice', files: [file('assets/other.ogg', 'audio')] }),
  ] }
  assert.deepEqual(unitVoices(index, 1001001, '/lib/'), [
    { key: 'ImportChara/1001001/a001.ogg', label: 'a001', url: '/lib/assets/1.ogg' },
    { key: 'ImportChara/1001001/a002.ogg', label: 'a002', url: '/lib/assets/2.ogg' },
  ])
})

test('图鉴语音:按官方 voice_id 精确取 Sound/Voice 文件,缺条目与坏文件可区分', () => {
  const key = 'Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg'
  const index = { entries: [
    entry(key, { kind: 'voice', files: [file('assets/voice/1001001.ogg', 'audio')] }),
    entry('Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0002.ogg', { kind: 'voice', files: [] }),
    entry('Assets/AssetBundles/Sound/Voice/1001002/vo_c1001001_0001.ogg', {
      kind: 'voice', files: [file('assets/other.ogg', 'audio')],
    }),
  ] }
  const ready = unitBookVoice(index, 1001001, 'vo_c1001001_0001', '/lib/')
  assert.equal(ready.key, key)
  assert.equal(ready.url, '/lib/assets/voice/1001001.ogg')
  assert.equal(unitBookVoice(index, 1001001, 'vo_c1001001_0002', '/lib/').url, '')
  assert.equal(unitBookVoice(index, 1001001, 'vo_c1001001_9999', '/lib/'), null)
  assert.equal(unitBookVoice(index, 1001001, 'vo_c1002002_0001', '/lib/'), null)
  assert.equal(unitBookVoice(index, 1001001, '../1001001/vo_c1001001_0001', '/lib/'), null)
  assert.equal(unitBookVoice({ entries: [] }, 1001001, 'vo_c1001001_0001', '/lib/'), null)
})

test('索引分片:同一索引复用倒排表,entries 换掉后重建', () => {
  const base = '/lib/'
  const index = { entries: [
    entry('ImportChara/1001001/a001.ogg', { kind: 'voice', files: [file('assets/1.ogg', 'audio')] }),
  ] }
  const expected = [{ key: 'ImportChara/1001001/a001.ogg', label: 'a001', url: '/lib/assets/1.ogg' }]
  assert.deepEqual(unitVoices(index, 1001001, base), expected)
  // 第二次查询命中同一份倒排表,结果必须一致。
  assert.deepEqual(unitVoices(index, 1001001, base), expected)

  // 条目整批换掉(重扫后重新装配索引)时必须重建,不能返回旧表。
  index.entries = [
    entry('ImportChara/1001001/a002.ogg', { kind: 'voice', files: [file('assets/2.ogg', 'audio')] }),
  ]
  assert.deepEqual(unitVoices(index, 1001001, base), [
    { key: 'ImportChara/1001001/a002.ogg', label: 'a002', url: '/lib/assets/2.ogg' },
  ])
  assert.equal(unitBookVoice(index, 1001001, 'vo_c1001001_0001', base), null)
})

test('索引分片:空索引与缺 entries 都不抛错', () => {
  assert.equal(unitBookVoice(null, 1001001, 'vo_c1001001_0001', '/lib/'), null)
  assert.equal(unitIcon({}, 1001001), null)
  assert.deepEqual(unitVoices({}, 1001001, '/lib/'), [])
  assert.equal(unitAnimations({ entries: [] }, 1001001), 0)
})

test('压缩语音:键保留 .ogg,落盘文件改成 .m4a 后地址仍按文件取', () => {  const storyKey = 'ImportChara/1001001/a001.ogg'
  const bookKey = 'Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg'
  const index = { entries: [
    entry(storyKey, { kind: 'voice', files: [file('assets/story/a001.m4a', 'audio')] }),
    entry(bookKey, { kind: 'voice', files: [file('assets/book/9f2c.m4a', 'audio')] }),
  ] }

  assert.deepEqual(unitVoices(index, 1001001, '/lib/'), [
    { key: storyKey, label: 'a001', url: '/lib/assets/story/a001.m4a' },
  ])
  const book = unitBookVoice(index, 1001001, 'vo_c1001001_0001', '/lib/')
  assert.equal(book.key, bookKey)
  assert.equal(book.url, '/lib/assets/book/9f2c.m4a')
})

test('单位剧情:只匹配 chara 分类与角色号;播放地址编码章节名', () => {
  const doc = story({ chapters: [
    { chapterAsset: 'MainScenario0001', area: 'main', title: '主线', episodeCount: 1, playable: true, episodes: [] },
    { chapterAsset: '1001001', area: 'chara', characterId: 1001001, title: '角色剧情', episodeCount: 1, playable: true, episodes: [] },
  ] })
  assert.equal(unitStory(doc, 1001001).chapterAsset, '1001001')
  assert.equal(unitStory(doc, 1001002), null)
  assert.equal(playHref('Main Scenario/001'), '/play?game=tskx&chapter=Main%20Scenario%2F001')
})

/** @param {object} [overrides] - 覆盖字段。@returns {object} 合法的角色名表文档。 */
function charaTable(overrides = {}) {
  return {
    schema: 1,
    game: 'tskx',
    source: { asset: 'Assets/Adventure/Master.chapter.asset', bundle: 'x.bundle', sha256: 'a'.repeat(64), sheet: 'settingList[0]' },
    count: 1,
    characters: [{ name: 'ロロット-水着', unit: '1107003', variant: 'm1' }],
    ...overrides,
  }
}

test('角色名表:请求固定路径,返回剧本名到单位号与变体的 Map', async () => {
  const urls = []
  const table = await loadTskxCharaTable('/lib/', {
    fetchImpl: async (url) => {
      urls.push(url)
      return res(charaTable())
    },
  })
  assert.deepEqual(urls, ['/lib/derived/tskx/chara-table.json'])
  assert.deepEqual([...table.entries()], [['ロロット-水着', { unit: '1107003', variant: 'm1' }]])
})

test('角色名表:旧库没有派生表时返回 null,其余状态码与坏文档显式报错', async () => {
  const load = (payload, status = 200) => loadTskxCharaTable('/lib', {
    fetchImpl: async () => res(payload, status),
  })
  assert.equal(await load(null, 404), null)
  await assert.rejects(load(charaTable(), 500), /HTTP 500/u)
  await assert.rejects(load(charaTable({ schema: 2 })), /chara-table\.schema/u)
  await assert.rejects(load(charaTable({ game: 'dotabyss' })), /chara-table\.game/u)
  await assert.rejects(load(charaTable({ count: 2 })), /count/u)
  await assert.rejects(load(charaTable({ characters: [{ name: 'x', unit: '1', variant: 'm1' }] })), /unit/u)
  await assert.rejects(load(charaTable({ characters: [{ name: 'x', unit: '1107003', variant: 'b' }] })), /variant/u)
  await assert.rejects(load(charaTable({
    count: 2,
    characters: [
      { name: 'x', unit: '1107003', variant: 'm1' },
      { name: 'x', unit: '1107003', variant: 'm1' },
    ],
  })), /重复/u)
})

test('剧情副标题表:请求固定路径,按章节资源名返回副标题', async () => {
  const urls = []
  const titles = await loadTskxStoryTitles('/lib/', {
    fetchImpl: async (url) => {
      urls.push(url)
      return res({
        schema: 1,
        source: { kind: 'wiki', page: 'Hストーリー一覧' },
        titles: {
          1004004: { subtitle: '渚の羞恥心', unit: 'ナギサフォーム' },
          1005003: 'ソフィアの副标题',
          1009003: { subtitle: '   ' },
        },
      })
    },
  })
  assert.deepEqual(urls, ['/lib/tskx/overrides/story-titles.json'])
  assert.deepEqual([...titles.entries()], [['1004004', '渚の羞恥心'], ['1005003', 'ソフィアの副标题']])
})

test('剧情副标题表:没有快照时返回 null,其余状态码与坏文档显式报错', async () => {
  const load = (payload, status = 200) => loadTskxStoryTitles('/lib', {
    fetchImpl: async () => res(payload, status),
  })
  assert.equal(await load(null, 404), null)
  await assert.rejects(load({ titles: {} }, 500), /HTTP 500/u)
  await assert.rejects(load({ schema: 1 }), /story-titles\.titles/u)
  await assert.rejects(load({ titles: [] }), /story-titles\.titles/u)
})
