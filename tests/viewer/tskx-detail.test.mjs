import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { runInNewContext } from 'node:vm'
import * as downloadApi from '../../viewer/app/core/downloads.js'

const HTML = readFileSync(new URL('../../viewer/app/games/tskx/index.html', import.meta.url), 'utf8')
const JS = readFileSync(new URL('../../viewer/app/games/tskx/page.js', import.meta.url), 'utf8').replace(/\r\n/g, '\n')
const CSS = readFileSync(new URL('../../viewer/app/games/tskx/page.css', import.meta.url), 'utf8')
const UI_CSS = readFileSync(new URL('../../viewer/app/games/tskx/page.ui.css', import.meta.url), 'utf8')
const THEME_JS = readFileSync(new URL('../../viewer/app/games/tskx/theme.js', import.meta.url), 'utf8')
const SPINE_JS = readFileSync(new URL('../../viewer/app/core/spine-canvas.js', import.meta.url), 'utf8')
const ADV_PLAYER_JS = readFileSync(new URL('../../viewer/app/core/adv-player.js', import.meta.url), 'utf8')

function functionSourceAt(start, label) {
  const bodyStart = JS.indexOf('{', start)
  assert.notEqual(bodyStart, -1, `找到 ${label} 函数体`)

  let depth = 0
  let quote = ''
  let escaped = false
  let lineComment = false
  let blockComment = false
  for (let index = bodyStart; index < JS.length; index += 1) {
    const char = JS[index]
    const next = JS[index + 1]

    if (lineComment) {
      if (char === '\n') lineComment = false
      continue
    }
    if (blockComment) {
      if (char === '*' && next === '/') {
        blockComment = false
        index += 1
      }
      continue
    }
    if (quote) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === quote) quote = ''
      continue
    }
    if (char === '/' && next === '/') {
      lineComment = true
      index += 1
      continue
    }
    if (char === '/' && next === '*') {
      blockComment = true
      index += 1
      continue
    }
    if (char === "'" || char === '"' || char === '`') {
      quote = char
      continue
    }
    if (char === '{') depth += 1
    else if (char === '}') {
      depth -= 1
      if (depth === 0) return JS.slice(start, index + 1).trim()
    }
  }
  assert.fail(`找到 ${label} 函数结束位置`)
}

function functionSource(name) {
  const start = JS.indexOf(`function ${name}(`)
  assert.notEqual(start, -1, `找到 ${name} 函数`)
  return functionSourceAt(start, name)
}

function handlerSourceAfter(marker) {
  const markerStart = JS.indexOf(marker)
  assert.notEqual(markerStart, -1, `找到事件处理器 ${marker}`)
  const start = JS.indexOf('function ', markerStart)
  assert.ok(start < markerStart + marker.length, `找到 ${marker} 中的处理函数`)
  return functionSourceAt(start, marker)
}

// 章节状态相关的助手函数互相调用；装载单个函数时把未覆盖的依赖一并声明，
// 让它们在同一个 VM 里共享 SK_INDEX 等全局。用例显式传入的同名全局优先。
const CHAPTER_HELPERS = [
  'skIndexGroupPresent',
  'skIndexGroupDownloaded',
  'skStoryProgramChapters',
  'skStoryProgramPresent',
  'skChapterAssetGroups',
  'skStoryVoiceMissing',
]

function loadFunction(name, globals = {}) {
  const names = [name].concat(CHAPTER_HELPERS.filter((helper) => (
    helper !== name && !Object.prototype.hasOwnProperty.call(globals, helper)
  )))
  const source = `(function () {\n${names.map((item) => functionSource(item)).join('\n')}\nreturn ${name};\n})()`
  return runInNewContext(source, globals)
}

/** 章节素材拆分函数没有外部依赖，测试里直接复用真实实现。 */
function loadChapterAssetGroups() {
  return loadFunction('skChapterAssetGroups')
}

/** 剧情语音缺失判定；默认所有语音组都已下载，具体用例可覆盖。 */
function loadStoryVoiceMissing(globals = {}) {
  return loadFunction('skStoryVoiceMissing', {
    skIndexGroupDownloaded: () => true,
    ...globals,
  })
}

function loadHandler(marker, globals = {}) {
  return runInNewContext(`(${handlerSourceAfter(marker)})`, globals)
}

function createTaskElement(tagName) {
  const attributes = new Map()
  const element = {
    tagName,
    children: [],
    className: '',
    dataset: {},
    style: {},
    textContentHistory: [],
    hidden: false,
    disabled: false,
    scrollTop: 0,
    listeners: {},
    appendChild(child) {
      this.children.push(child)
      child.parentNode = this
      return child
    },
    setAttribute(name, value) { attributes.set(name, String(value)) },
    getAttribute(name) { return attributes.has(name) ? attributes.get(name) : null },
    addEventListener(name, callback) { this.listeners[name] = callback },
    remove() {
      if (!this.parentNode) return
      this.parentNode.children = this.parentNode.children.filter((child) => child !== this)
      this.parentNode = null
    },
    querySelector(selector) {
      const match = /^\[data-([a-z-]+)\]$/u.exec(selector)
      if (!match) return null
      const attribute = `data-${match[1]}`
      const visit = (node) => {
        if (node.getAttribute(attribute) !== null) return node
        for (const child of node.children) {
          const found = visit(child)
          if (found) return found
        }
        return null
      }
      for (const child of this.children) {
        const found = visit(child)
        if (found) return found
      }
      return null
    },
    contains(target) {
      return target === this || this.children.some((child) => child.contains(target))
    },
    querySelectorAll(selector) {
      const attribute = selector === '[data-sk-task]'
        ? 'data-sk-task'
        : selector === '[data-sk-voice-category]' ? 'data-sk-voice-category' : ''
      if (!attribute) return []
      const found = []
      const visit = (node) => {
        if (node.getAttribute(attribute) !== null) found.push(node)
        node.children.forEach(visit)
      }
      this.children.forEach(visit)
      return found
    },
    focus() {},
    get childElementCount() { return this.children.length },
  }
  element.classList = {
    toggle(name, force) {
      const names = new Set(element.className.split(/\s+/u).filter(Boolean))
      const enabled = force === undefined ? !names.has(name) : Boolean(force)
      if (enabled) names.add(name)
      else names.delete(name)
      element.className = Array.from(names).join(' ')
      return enabled
    },
  }
  Object.defineProperty(element, 'textContent', {
    get() { return (this._textContent || '') + this.children.map((child) => child.textContent).join('') },
    set(value) {
      this._textContent = String(value ?? '')
      this.textContentHistory.push(this._textContent)
      this.children = []
    },
  })
  Object.defineProperty(element, 'innerHTML', {
    get() { return this._innerHTML || '' },
    set(value) {
      this._innerHTML = String(value ?? '')
      this.children = []
    },
  })
  return element
}

function taskNodesByClass(root, className) {
  const found = []
  const visit = (node) => {
    if ((node.className || '').split(/\s+/u).includes(className)) found.push(node)
    node.children.forEach(visit)
  }
  visit(root)
  return found
}

function loadTaskTimeText() {
  const localeNumber = (value, options) => new Intl.NumberFormat('zh-CN', options).format(value)
  const parseTime = loadFunction('skTaskParseTime')
  const stampText = loadFunction('skTaskStampText', { skTaskParseTime: parseTime })
  const durationText = loadFunction('skTaskDurationText', {
    skTaskParseTime: parseTime,
    skLocaleNumber: localeNumber,
  })
  return loadFunction('skTaskTimeText', {
    skTaskStampText: stampText,
    skTaskDurationText: durationText,
  })
}

function renderTskxTasks(tasks) {
  const body = createTaskElement('div')
  const localeNumber = (value, options) => new Intl.NumberFormat('zh-CN', options).format(value)
  const render = loadFunction('skRenderTasks', {
    $: (selector) => (selector === '#skTaskSheetBody' ? body : null),
    document: { activeElement: null, createElement: createTaskElement },
    SK_DL_GAME: 'tskx',
    skTaskListScrollTop: 0,
    SK_DL_STATE_TEXT: { pending: '等待中', running: '进行中', done: '已完成', failed: '失败', cancelled: '已取消' },
    escapeHtml: (value) => String(value),
    skTaskUpdateSummary: loadFunction('skTaskUpdateSummary', { SK_DL_GAME: 'tskx' }),
    skDownloadLabel: () => '资源更新 · 完整资源',
    skTaskTimeText: loadTaskTimeText(),
    skLocaleNumber: localeNumber,
    skTaskProgressPercent: loadFunction('skTaskProgressPercent'),
    skTaskProgressText: loadFunction('skTaskProgressText', { skLocaleNumber: localeNumber }),
    skTaskRangeText: loadFunction('skTaskRangeText', { skLocaleNumber: localeNumber }),
    skTaskJump: () => null,
    skIsGenerationConflict: () => false,
    skIsBundleHashMismatch: () => false,
  })
  render(tasks)
  return body.children
}

function renderTskxVoiceList(char, detailVoice = -1) {
  const list = createTaskElement('div')
  const filters = createTaskElement('div')
  const count = createTaskElement('span')
  const state = {
    $: (selector) => ({ '#skVoiceList': list, '#skVoiceFilters': filters, '#skVoiceCount': count })[selector] || null,
    document: { activeElement: null, createElement: createTaskElement },
    skVoiceCategory: loadFunction('skVoiceCategory'),
    skVoiceCategoryFilter: 'all',
    skVoiceListScrollTop: 0,
    skLocaleNumber: (value, options) => new Intl.NumberFormat('zh-CN', options).format(value),
    skDetailVoice: detailVoice,
    skPad2: (value) => (value < 10 ? `0${value}` : String(value)),
    escapeHtml: (value) => String(value),
    SK_PLAY_SVG: '<play>',
    selectVoiceCalls: 0,
    syncCalls: 0,
  }
  state.skSelectVoice = () => { state.selectVoiceCalls += 1 }
  state.skPlayVoice = () => {}
  state.skSyncVoicePlayback = () => { state.syncCalls += 1 }
  const render = runInNewContext(`(${functionSource('skRenderVoiceList')})`, state)
  render(char)
  return { list, filters, count, state }
}

function createTskxTaskPoller() {
  const liveRegion = createTaskElement('div')
  const timers = []
  const state = {
    initialized: false,
    taskStates: new Map(),
    announcedUpdateTaskIds: new Set(),
    queue: [],
    timer: null,
  }
  let responseTasks = []
  const responseResolvers = []
  const appliedTasks = []
  const globals = {
    $: (selector) => {
      if (selector === '#skTaskAnnouncement') return liveRegion
      if (selector === '#skTaskSheet') return { hidden: true }
      return null
    },
    listTasks: () => new Promise((resolve) => responseResolvers.push(resolve)),
    window: { setTimeout(callback) { timers.push(callback); return timers.length } },
    SK_DL_GAME: 'tskx',
    skTaskUpdateAnnouncementState: state,
    skDlTaskRefreshSequence: 0,
    skDlTaskAppliedRefreshSequence: 0,
    skTaskUpdateSummary: loadFunction('skTaskUpdateSummary', { SK_DL_GAME: 'tskx' }),
    skDownloadLabel: loadFunction('skDownloadLabel'),
    skCheckViewReload() {},
    skUpdateTaskBadge() {},
    skUpdateDock: {
      setTasks(tasks) {
        appliedTasks.push(tasks.map((task) => ({ id: task.id, state: task.state })))
      },
    },
    skDlTasks: [],
  }
  const announce = loadFunction('skAnnounceTaskUpdateCompletions', globals)
  const refresh = loadFunction('skRefreshTasks', {
    ...globals,
    skIsLocal: true,
    skAnnounceTaskUpdateCompletions: announce,
  })
  return {
    async poll(tasks) {
      responseTasks = tasks
      const responseIndex = responseResolvers.length
      const request = refresh()
      responseResolvers[responseIndex](responseTasks)
      await request
    },
    beginPoll() {
      const responseIndex = responseResolvers.length
      const request = refresh()
      return async (tasks) => {
        responseResolvers[responseIndex](tasks)
        await request
      }
    },
    flushTimers() {
      let count = 0
      while (timers.length) {
        assert.ok(count++ < 20, '播报队列应在有限次数内清空')
        timers.shift()()
      }
    },
    get announcements() { return liveRegion.textContentHistory.filter(Boolean) },
    get appliedTasks() { return appliedTasks },
    taskState(id) { return state.taskStates.get(String(id)) },
    liveRegion,
  }
}

function buildTskxStory(story, titles = {}) {
  const catalogTitle = (asset) => titles[asset] || ''
  const chapterTitleText = loadFunction('skChapterTitleText', {})
  const mapChapter = loadFunction('skMapChapter', {
    skChapterTitleText: chapterTitleText,
    skEpisodeOrder: () => 0,
    skMapEpisode: (episode) => episode,
  })
  const eventName = loadFunction('skEventChapterName', {
    skChapterTitleText: chapterTitleText,
    skCatalogTitle: catalogTitle,
  })
  const eventCategory = loadFunction('skEventCategory', {})
  const groupUnknown = loadFunction('skGroupUnknownEventChapters', {
    skEventCategory: eventCategory,
    skEventChapterName: eventName,
  })
  const splitUnknown = loadFunction('skSplitUnknownEvent', {
    skGroupUnknownEventChapters: groupUnknown,
  })
  return runInNewContext(
    `(${functionSource('skBuildStoryDocs')})(); SK_STORY`,
    {
      SK_STORY_DOC: story,
      SK_STORY: null,
      skChapterTitleText: chapterTitleText,
      skCatalogTitle: catalogTitle,
      skMapChapter: mapChapter,
      skGroupUnknownEventChapters: groupUnknown,
      skSplitUnknownEvent: splitUnknown,
    },
  )
}

function divContentsByClass(html, className) {
  const openingTagMatch = html.match(new RegExp(`<div\\b(?=[^>]*\\bclass="${className}")[^>]*>`, 'u'))
  if (!openingTagMatch) return null
  const openingTag = openingTagMatch[0]
  const openingIndex = openingTagMatch.index

  const tags = /<\/?div\b[^>]*>/gu
  tags.lastIndex = openingIndex
  let depth = 0
  let match
  while ((match = tags.exec(html))) {
    if (match[0].startsWith('</')) depth -= 1
    else depth += 1
    if (depth === 0) return html.slice(openingIndex + openingTag.length, match.index)
  }
  return null
}

function parseHtmlElements(html) {
  const documentNode = { tag: '#document', attributes: {}, children: [], parent: null }
  const stack = [documentNode]
  const voidTags = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'])
  const tokens = html.match(/<!--[\s\S]*?-->|<![^>]*>|<\/?[a-z][^>]*>/giu) || []

  for (const token of tokens) {
    if (token.startsWith('<!--') || token.startsWith('<!')) continue

    const closing = token.match(/^<\/\s*([a-z][\w:-]*)/iu)
    if (closing) {
      const tag = closing[1].toLowerCase()
      for (let index = stack.length - 1; index > 0; index -= 1) {
        if (stack[index].tag === tag) {
          stack.length = index
          break
        }
      }
      continue
    }

    const opening = token.match(/^<\s*([a-z][\w:-]*)([\s\S]*?)>$/iu)
    if (!opening) continue
    const tag = opening[1].toLowerCase()
    const rawAttributes = opening[2].replace(/\/\s*$/u, '')
    const attributes = {}
    const attributePattern = /([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/gu
    for (const attribute of rawAttributes.matchAll(attributePattern)) {
      attributes[attribute[1].toLowerCase()] = attribute[2] ?? attribute[3] ?? attribute[4] ?? ''
    }

    const node = { tag, attributes, children: [], parent: stack[stack.length - 1] }
    node.parent.children.push(node)
    if (!voidTags.has(tag) && !/\/\s*>$/u.test(token)) stack.push(node)
  }

  return documentNode
}

function htmlElements(root) {
  if (!root) return []
  const result = []
  const visit = (node) => {
    for (const child of node.children) {
      result.push(child)
      visit(child)
    }
  }
  visit(root)
  return result
}

function hasClass(node, name) {
  return (node?.attributes.class || '').split(/\s+/u).includes(name)
}

function isDescendant(node, ancestor) {
  for (let current = node?.parent; current; current = current.parent) {
    if (current === ancestor) return true
  }
  return false
}

test('角色详情路由支持四视图，缺省与旧 gallery 都归到立绘', () => {
  const location = { hash: '' }
  const parseHash = loadFunction('parseHash', { window: { location } })
  const route = (hash) => {
    location.hash = hash
    return JSON.parse(JSON.stringify(parseHash()))
  }

  assert.deepEqual(route('#/characters/1001001'), {
    name: 'game', slug: 'shining-knight', module: 'characters', id: '1001001', view: 'portrait'
  })
  for (const view of ['portrait', 'animation', 'voice', 'story']) {
    assert.equal(route('#/characters/1001001/' + view).view, view)
  }
  assert.equal(route('#/characters/1001001/gallery').view, 'portrait')
  assert.equal(route('#/characters/1001001/unknown').view, 'portrait')
})

test('四个视图导航与内容面板联动，同一时刻只显示一个面板', () => {
  const views = [
    ['portrait', '立绘'], ['animation', '动画'], ['voice', '语音'], ['story', '剧情']
  ]
  for (const [view, label] of views) {
    assert.match(HTML, new RegExp(`<a\\b[^>]*data-sk-detail-view="${view}"[^>]*>${label}<\\/a>`, 'u'))
    assert.match(HTML, new RegExp(`data-sk-detail-panel="${view}"`, 'u'))
  }

  const panels = views.map(([view]) => ({ dataset: { skDetailPanel: view }, hidden: true }))
  const links = views.map(([view]) => ({
    dataset: { skDetailView: view },
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value },
    removeAttribute(name) { delete this.attributes[name] }
  }))
  const panelsHost = { offsetHeight: 480, style: {} }
  const sync = loadFunction('skSyncDetailPanels', {
    $: () => panelsHost,
    $$: (selector) => selector === '[data-sk-detail-panel]' ? panels : links,
    skDetailView: 'portrait',
    skPanelsMinHeight: 0,
    skSetPortraitMaximized() {},
    skSetAnimMaximized() {}
  })

  for (const [view] of views) {
    assert.equal(sync(view), view)
    assert.deepEqual(panels.filter((panel) => !panel.hidden).map((panel) => panel.dataset.skDetailPanel), [view])
    assert.deepEqual(links.filter((link) => link.attributes['aria-current'] === 'page').map((link) => link.dataset.skDetailView), [view])
  }
})

test('切换详情视图不改变面板区高度，避免页面长度变化带动滚动', () => {
  const views = ['portrait', 'animation', 'voice', 'story']
  const panels = views.map((view) => ({ dataset: { skDetailPanel: view }, hidden: true }))
  const links = views.map((view) => ({
    dataset: { skDetailView: view },
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value },
    removeAttribute(name) { delete this.attributes[name] }
  }))
  const panelsHost = { offsetHeight: 1003, style: {} }
  const sync = loadFunction('skSyncDetailPanels', {
    $: () => panelsHost,
    $$: (selector) => selector === '[data-sk-detail-panel]' ? panels : links,
    skDetailView: 'portrait',
    skPanelsMinHeight: 0,
    skSetPortraitMaximized() {},
    skSetAnimMaximized() {}
  })

  sync('portrait')
  assert.equal(panelsHost.style.minHeight, '1003px')

  panelsHost.offsetHeight = 484
  sync('voice')
  assert.equal(panelsHost.style.minHeight, '1003px', '面板变矮时仍按见过的最大高度撑住')

  assert.match(functionSource('skResetDetailPanelsHeight'), /skPanelsMinHeight = 0/u)
  assert.match(functionSource('skRenderDetail'), /skResetDetailPanelsHeight\(\)/u, '换角色时清掉高度下限')
  assert.match(functionSource('skDetailTeardown'), /skResetDetailPanelsHeight\(\)/u, '退出详情时清掉高度下限')
})

test('详情路由把选中的视图同步到唯一可见面板', () => {
  const views = ['portrait', 'animation', 'voice', 'story']
  const panels = views.map((view) => ({ dataset: { skDetailPanel: view }, hidden: true }))
  const links = views.map((view) => ({
    dataset: { skDetailView: view },
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value },
    removeAttribute(name) { delete this.attributes[name] }
  }))
  const panelsHost = { offsetHeight: 480, style: {} }
  const sync = loadFunction('skSyncDetailPanels', {
    $: () => panelsHost,
    $$: (selector) => selector === '[data-sk-detail-panel]' ? panels : links,
    skDetailView: 'portrait',
    skPanelsMinHeight: 0,
    skSetPortraitMaximized() {},
    skSetAnimMaximized() {}
  })
  const open = loadFunction('skOpenDetail', {
    skDetailToken: 0,
    skDetailView: 'portrait',
    SK_SPLIT: false,
    skSyncDetailPanels: sync,
    skRenderDetail() {}
  })
  const renderRoute = loadFunction('skRenderRoute', {
    skPlayerEl: null,
    SK_BOOK: {},
    skAudio: null,
    skCloseCharSwitch() {},
    skSyncManagementTools() {},
    skVisibleName: (value) => String(value || '').replace(/《[^》]*》\s*$/u, '').trim(),
    skPrevRoute: null,
    SK_BY_ID: { '1001001': { id: '1001001', name: '测试角色' } },
    skIsRosterEligible: () => true,
    root: { setAttribute() {} },
    skTabs: [],
    skStory: {},
    skCharacters: {},
    skRoster: {},
    skCharDetail: {},
    document: { title: '' },
    skCloseFilter() {},
    skCloseChapterSheet() {},
    skEnsureStoryDoc() {},
    skOpenDetail: open,
    $: () => null,
    $$: () => [],
    window: { requestAnimationFrame() {}, scrollY: 0, scrollTo() {}, setTimeout() {} },
    writeStore() {},
    SK_VIEW_KEY: 'view'
  })

  renderRoute({ module: 'characters', id: '1001001', view: 'voice' })

  assert.deepEqual(panels.filter((panel) => !panel.hidden).map((panel) => panel.dataset.skDetailPanel), ['voice'])
  assert.deepEqual(links.filter((link) => link.attributes['aria-current'] === 'page').map((link) => link.dataset.skDetailView), ['voice'])
  assert.match(functionSource('skSyncManagementTools'), /\$\("#skUpdateDock"\)\.hidden = !skIsLocal \|\| isDetail/u, '角色详情和远程隐藏检查更新坞')
})

test('同一角色内切换视图不滚动页面，只有进出详情才对齐', () => {
  const scrolls = []
  const renderRoute = loadFunction('skRenderRoute', {
    skPlayerEl: null,
    SK_BOOK: {},
    skAudio: null,
    skCloseCharSwitch() {},
    skSyncManagementTools() {},
    skVisibleName: (value) => String(value || ''),
    skPrevRoute: { module: 'characters', id: '1001001', view: 'portrait' },
    SK_BY_ID: { '1001001': { id: '1001001', name: '测试角色' } },
    skIsRosterEligible: () => true,
    root: { setAttribute() {} },
    skTabs: [],
    skStory: { hidden: false },
    skCharacters: { hidden: true },
    skRoster: { hidden: true },
    skCharDetail: { hidden: false, getBoundingClientRect: () => ({ top: 0 }) },
    document: { title: '' },
    skCloseFilter() {},
    skCloseChapterSheet() {},
    skEnsureStoryDoc() {},
    skOpenDetail() {},
    $: () => null,
    $$: () => [],
    window: { requestAnimationFrame() {}, scrollY: 142, scrollTo: (options) => scrolls.push(options), setTimeout() {} },
    writeStore() {},
    SK_VIEW_KEY: 'view'
  })

  renderRoute({ module: 'characters', id: '1001001', view: 'voice' })
  assert.deepEqual(scrolls, [], '同角色换视图不再回滚到角色列表的滚动位置')
  assert.match(functionSource('skRenderRoute'), /else if \(!isDetail && prevDetail && mod === "characters"\)/u,
    '列表滚动恢复只在离开详情时触发')
})

test('角色步进和服装切换保留当前视图路由', () => {
  const groups = [
    { key: 'a', units: [{ id: '1001001' }, { id: '1001002' }] },
    { key: 'b', units: [{ id: '1002001' }] }
  ]
  const unitsById = Object.fromEntries(groups.flatMap((group) => group.units.map((unit) => [unit.id, unit])))
  const location = { hash: '' }
  const navigate = loadFunction('skNavigateDetailUnit', {
    skDetailView: 'story',
    SK_BY_ID: unitsById,
    skIsRosterEligible: () => true,
    window: { location }
  })
  const skStepChar = loadFunction('skStepChar', {
    SK_CHARACTER_GROUPS: groups,
    skDetailChar: groups[0].units[1],
    skDetailView: 'story',
    skCharacterGroupFor: (unit) => groups.find((group) => group.units.includes(unit)),
    skCloseCharSwitch() {},
    skNavigateDetailUnit: navigate
  })

  skStepChar(1)
  assert.equal(location.hash, '#/characters/1002001/story')

  for (const view of ['portrait', 'animation', 'voice', 'story']) {
    const navigateInView = loadFunction('skNavigateDetailUnit', {
      skDetailView: view,
      SK_BY_ID: unitsById,
      skIsRosterEligible: () => true,
      window: { location }
    })
    navigateInView('1001002')
    assert.equal(location.hash, '#/characters/1001002/' + view)
  }

  const selectOutfit = loadFunction('skSelectDetailOutfit', {
    SK_BY_ID: Object.fromEntries(groups.flatMap((group) => group.units.map((unit) => [unit.id, unit]))),
    skDetailChar: groups[0].units[0],
    skCharacterGroupFor: (unit) => groups.find((group) => group.units.includes(unit)),
    skNavigateDetailUnit: navigate
  })
  selectOutfit('1001002')
  assert.equal(location.hash, '#/characters/1001002/story')
  selectOutfit('1002001')
  assert.equal(location.hash, '#/characters/1001002/story')
})

test('切换条显示当前服装头像，长角色名的可访问名称不截断也不拼接角色数量', () => {
  const rawName = '魔女を狩る魔女マリオン《称号》'
  const char = { id: '1002002', name: rawName, iconUrl: '/lib/tskx/avatar.png' }
  const groups = [
    { name: '星野', units: [{ id: '1001001' }] },
    { name: rawName, units: [{ id: '1002001' }, char] },
    { name: '月見', units: [{ id: '1003001' }] },
  ]
  const name = createTaskElement('strong')
  const button = createTaskElement('button')
  const mark = createTaskElement('span')
  const prev = createTaskElement('button')
  const next = createTaskElement('button')
  const update = loadFunction('skUpdateCharSwitch', {
    SK_CHARACTER_GROUPS: groups,
    skCharacterGroupFor: (unit) => groups.find((group) => group.units.includes(unit)),
    skVisibleName: loadFunction('skVisibleName'),
    skSwitchNow: name,
    skSwitchMark: mark,
    skSwitchBtn: button,
    skPrevChar: prev,
    skNextChar: next,
    document: { createElement: createTaskElement },
  })

  update(char)
  assert.equal(name.textContent, '魔女を狩る魔女マリオン')
  assert.equal(button.getAttribute('aria-label'), `切换角色，当前 ${rawName}`)
  assert.equal(mark.children[0].src, '/lib/tskx/avatar.png')
  assert.equal(mark.children[0].alt, '')
  assert.equal(prev.getAttribute('aria-label'), '上一个角色：星野')
  assert.equal(next.getAttribute('aria-label'), '下一个角色：月見')

  groups.splice(0, groups.length, groups[1])
  char.iconUrl = ''
  update(char)
  assert.equal(mark.children.length, 0)
  assert.equal(mark.textContent, '✦')
  assert.equal(prev.disabled, true)
  assert.equal(next.disabled, true)
})

test('弹层重选当前角色保留服装，选择另一角色保留详情子路由', () => {
  const location = { hash: '#/characters/1001002/voice' }
  const pop = { hidden: false }
  const trigger = createTaskElement('button')
  const heading = { focused: false, focus() { this.focused = true } }
  const select = loadHandler('skSwitchList.addEventListener("click", function (event)', {
    skCloseCharSwitch: loadFunction('skCloseCharSwitch', { skSwitchPop: pop, skSwitchBtn: trigger }),
    skNavigateDetailUnit: loadFunction('skNavigateDetailUnit', {
      skDetailView: 'voice',
      SK_BY_ID: { '1001001': { id: '1001001' }, '1002001': { id: '1002001' } },
      skIsRosterEligible: () => true,
      window: { location },
    }),
    $: (selector) => selector === '#skDetailName' ? heading : null,
  })
  const click = (id, current) => {
    const item = createTaskElement('button')
    item.setAttribute('data-char-id', id)
    item.setAttribute('aria-selected', String(current))
    select({ target: { closest: () => item } })
  }

  click('1001001', true)
  assert.equal(location.hash, '#/characters/1001002/voice')
  assert.equal(pop.hidden, true)
  assert.equal(trigger.getAttribute('aria-expanded'), 'false')
  assert.equal(heading.focused, true)

  pop.hidden = false
  click('1002001', false)
  assert.equal(location.hash, '#/characters/1002001/voice')
  assert.equal(pop.hidden, true)
})

test('角色搜索匹配同角色的其他服装，列表仍标记当前角色', () => {
  const current = { id: '1001002', unitName: 'Lunar Dress' }
  const group = { name: '星野《称号》', units: [{ id: '1001001', unitName: '制服' }, current] }
  const first = { name: '先头角色', units: [{ id: '1000001' }] }
  const search = { value: '' }
  const list = createTaskElement('div')
  const count = createTaskElement('span')
  const empty = createTaskElement('p')
  const render = loadFunction('skRenderSwitchList', {
    SK_CHARACTER_GROUPS: [first, group],
    skDetailChar: current,
    skCharacterGroupFor: () => group,
    skSwitchSearch: search,
    skSwitchList: list,
    skSwitchCount: count,
    skSwitchEmpty: empty,
    skVisibleName: loadFunction('skVisibleName'),
    skPad3: loadFunction('skPad3'),
    escapeHtml: (value) => String(value),
    document: {
      createElement: createTaskElement,
      createDocumentFragment: () => createTaskElement('#fragment'),
    },
  })

  render()
  assert.deepEqual(taskNodesByClass(list, 'sk-switch-item').map((item) => item.tabIndex), [-1, 0],
    'Tab 只需要停在当前角色，不遍历整个列表')
  for (const value of ['  LUNAR DRESS  ', '1001002', '称号']) {
    search.value = value
    render()
    const options = taskNodesByClass(list, 'sk-switch-item')
    assert.deepEqual(options.map((item) => item.getAttribute('data-char-id')), ['1001001'])
    assert.equal(options[0].getAttribute('aria-selected'), 'true')
    assert.equal(count.textContent, '1 个角色')
    assert.equal(empty.hidden, true)
  }
  search.value = '找不到的角色'
  render()
  assert.equal(taskNodesByClass(list, 'sk-switch-item').length, 0)
  assert.equal(count.textContent, '0 个角色')
  assert.equal(empty.hidden, false)
  assert.equal(list.hidden, true)
})

test('角色弹层按输入设备选择焦点，Escape 回到入口，外点不抢焦点', () => {
  const document = { activeElement: null }
  const focus = (element) => () => { document.activeElement = element }
  const trigger = createTaskElement('button')
  trigger.focus = focus(trigger)
  const search = { value: '' }
  search.focus = focus(search)
  const current = { tabIndex: 0, scrollIntoView() {} }
  const next = { tabIndex: -1, scrollIntoView() {} }
  current.focus = focus(current)
  next.focus = focus(next)
  const pop = { hidden: true, style: {} }
  let finePointer = true
  const close = loadFunction('skCloseCharSwitch', { skSwitchPop: pop, skSwitchBtn: trigger })
  const open = loadFunction('skOpenCharSwitch', {
    skSwitchPop: pop,
    skSwitchBtn: trigger,
    skSwitchSearch: search,
    skSwitchList: { querySelector: () => current },
    skRenderSwitchList() {},
    skScrollSwitchCurrent() {},
    window: {
      matchMedia: (query) => ({ matches: finePointer && query === '(pointer: fine)' }),
      requestAnimationFrame: (fn) => fn(),
    },
  })
  const focusBlock = JS.indexOf('/* ---------- focus containment ---------- */')
  const keydownStart = JS.indexOf('document.addEventListener("keydown", function (event)', focusBlock)
  const keydownSource = functionSourceAt(JS.indexOf('function (event)', keydownStart), '详情页 Escape')
  const keydown = runInNewContext(`(${keydownSource})`, {
    skPortraitMaximized: false,
    skAnimMaximized: false,
    skSwitchPop: pop,
    skCloseCharSwitch: close,
  })
  const outsideClick = loadHandler('document.addEventListener("click", function (event) {\n    if (skSwitchPop.hidden)', {
    skSwitchPop: pop,
    skCloseCharSwitch: close,
  })
  const arrow = loadHandler('skSwitchPop.addEventListener("keydown", function (event)', {
    document,
    $$: () => [current, next],
    skSwitchList: { querySelector: () => current },
  })

  open()
  assert.equal(document.activeElement, search)
  assert.equal(trigger.getAttribute('aria-expanded'), 'true')
  arrow({ key: 'ArrowDown', preventDefault() {} })
  assert.equal(document.activeElement, current)
  arrow({ key: 'ArrowDown', preventDefault() {} })
  assert.equal(document.activeElement, next)
  assert.deepEqual([current.tabIndex, next.tabIndex], [-1, 0], '箭头移动后仍只有一个 Tab 停靠点')
  let prevented = false
  keydown({ key: 'Escape', preventDefault() { prevented = true } })
  assert.equal(prevented, true)
  assert.equal(pop.hidden, true)
  assert.equal(trigger.getAttribute('aria-expanded'), 'false')
  assert.equal(document.activeElement, trigger)

  finePointer = false
  open()
  assert.equal(document.activeElement, current)
  outsideClick({ target: { closest: (selector) => selector === '#skSwitchPop' ? pop : null } })
  assert.equal(pop.hidden, false, '点弹层内部不关闭')
  const outside = { closest: () => null }
  document.activeElement = outside
  outsideClick({ target: outside })
  assert.equal(pop.hidden, true)
  assert.equal(document.activeElement, outside)
})

test('紧凑切换条同排摆放头像、姓名和下拉提示，服装区独立', () => {
  const rule = CSS.match(/\.sk-char-switchbar\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(rule, /grid-template-columns:\s*44px minmax\(0,\s*1fr\) 44px/u)
  const trigger = CSS.match(/\.sk-switch-main\s*\{[^}]*grid-template-columns:([^}]*)\}/u)?.[1] || ''
  assert.match(trigger, /minmax\(0,\s*1fr\) auto\s*;/u)
  assert.match(CSS, /\.sk-switch-step,\s*\.sk-switch-main\s*\{[^}]*min-height:\s*44px/u)
  assert.match(CSS, /\.sk-char-switchbar[^{}]*:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent\)/u)
  assert.doesNotMatch(CSS, /"mark chevron"|"copy copy"/u, '窄侧栏不把姓名另起一排')
  const name = CSS.match(/\.sk-switch-name\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(name, /text-overflow:\s*ellipsis/u)
  assert.match(name, /white-space:\s*nowrap/u)

  const barHtml = HTML.slice(HTML.indexOf('class="sk-char-switchbar"'), HTML.indexOf('class="sk-switch-pop"'))
  assert.match(barHtml, /id="skSwitchBtn"[^>]*aria-haspopup="dialog"[^>]*aria-controls="skSwitchPop"/u)
  assert.match(barHtml, /id="skSwitchMark"[\s\S]*id="skSwitchNow"[\s\S]*class="sk-switch-chevron"/u)
  assert.doesNotMatch(barHtml, /skSwitchPosition|套服装/u)
  assert.match(HTML, /id="skSwitchPop"[^>]*role="dialog"[^>]*aria-label="选择角色"/u)
  assert.match(HTML, /class="sk-outfit-picker"[\s\S]*id="skOutfitCount"/u)
})

test('横屏折叠不隐藏竖屏和桌面的角色切换栏', () => {
  const collapse = /\.sk-detail-switchrail\.is-collapsed\s+\.sk-detail-drawer\s*\{[^}]*display:\s*none/u
  const landscapeBlocks = /@media\s*\(orientation:\s*landscape\)\s*and\s*\(max-height:\s*560px\)\s*\{[\s\S]*?\n\}/gu
  const landscapeCss = [...CSS.matchAll(landscapeBlocks)].map(([block]) => block).join('\n')
  assert.match(landscapeCss, collapse)
  assert.doesNotMatch(CSS.replace(landscapeBlocks, ''), collapse)
})

test('详情视图链接指向当前角色的对应视图', () => {
  const links = ['portrait', 'animation', 'voice', 'story'].map((view) => ({
    dataset: { skDetailView: view },
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value }
  }))
  const syncLinks = loadFunction('skSyncDetailLinks', {
    $$: () => links,
    encodeURIComponent
  })

  syncLinks('1001001')

  assert.deepEqual(links.map((link) => link.attributes.href), [
    '#/characters/1001001/portrait',
    '#/characters/1001001/animation',
    '#/characters/1001001/voice',
    '#/characters/1001001/story'
  ])
})

test('详情导航的选中态用单色胶囊，不叠加额外装饰', () => {
  const activeRules = [...CSS.matchAll(/\.sk-detail-nav a\[aria-current="page"\]\s*\{([^}]*)\}/gu)]
  const afterRules = [...CSS.matchAll(/\.sk-detail-nav a\[aria-current="page"\]::after\s*\{([^}]*)\}/gu)]
  const activeDeclarations = activeRules.at(-1)?.[1] || ''
  const afterDeclarations = afterRules.at(-1)?.[1] || ''

  assert.notEqual(activeDeclarations, '', '找到当前视图样式')
  assert.doesNotMatch(activeDeclarations, /box-shadow\s*:/u)
  assert.match(activeDeclarations, /background:\s*var\(--accent\)/u)
  assert.match(afterDeclarations, /display:\s*none/u, '胶囊选中态不再画下划线')

  const navRule = [...CSS.matchAll(/\.sk-detail-nav\s*\{([^}]*)\}/gu)].at(-1)?.[1] || ''
  assert.match(navRule, /border-radius:\s*999px/u)
})

test('角色详情头部压成两行，单独下载入口与标题同行且不留滚动条', () => {
  const head = HTML.match(/<header class="sk-detail-head">([\s\S]*?)<\/header>/u)?.[1] || ''
  assert.notEqual(head, '', '找到角色详情头部')
  assert.match(head, /<h2 id="skDetailName" tabindex="-1">/u)
  assert.ok(!head.includes('sk-detail-facts'), '角色详情不再渲染图鉴事实框')
  assert.match(head, /<div class="sk-dl-cluster" id="skDetailDownloads" aria-label="单独下载该角色的素材" hidden>/u)
  assert.match(head, /<div class="sk-dl-group" role="group" aria-label="选择要下载的角色素材">/u)
  assert.match(head, /<span class="sk-dl-label">[\s\S]*?单独下载/u)
  assert.match(CSS, /\.sk-dl-group\s*\{[^}]*display:\s*inline-flex/u)
  assert.match(CSS, /\.sk-dl-group\s*\{[^}]*border-radius:\s*999px/u)
  assert.match(CSS, /\.sk-dl-split\s*\{[^}]*position:\s*relative/u)
  for (const [id, label] of [['skDlSprites', '立绘'], ['skDlAnimation', '动画'], ['skDlVoice', '语音']]) {
    assert.match(head, new RegExp(`<button class="sk-dl-btn" id="${id}" type="button"[^>]*>${label}</button>`, 'u'))
  }
  assert.match(head, /<button class="sk-dl-btn" id="skDlStory" type="button"[^>]*aria-haspopup="menu"[^>]*aria-expanded="false"[^>]*aria-controls="skDlStoryMenu">剧情<svg/u)
  assert.doesNotMatch(head, /sk-detail-kicker|sk-detail-eyebrow/u, '头部不再有英文小标题')

  const headRule = CSS.match(/\.sk-detail-head\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(headRule, /padding:\s*8px 0 12px/u)
  assert.doesNotMatch(headRule, /min-height:\s*280px/u)
  const titleRule = CSS.match(/\.sk-detail-title h2\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(titleRule, /font-size:\s*34px/u)
  assert.match(CSS, /\.sk-detail-actions \.sk-dl-cluster\s*\{[^}]*border-top:\s*0/u)

  const navRule = CSS.match(/\.sk-detail-nav\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(navRule, /overflow-y:\s*hidden/u, '切换栏不产生纵向滚动')
  assert.match(navRule, /scrollbar-width:\s*none/u)
  assert.match(CSS, /\.sk-detail-nav::-webkit-scrollbar\s*\{\s*display:\s*none/u)
  const underlineRule = CSS.match(/\.sk-detail-nav a\[aria-current="page"\]::after\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(underlineRule, /bottom:\s*0/u, '下划线贴在切换栏底边，不撑高容器')
})

test('TSKX 字号不随视口宽度连续缩放且不使用负字距', () => {
  assert.doesNotMatch(CSS, /font-size:\s*clamp\([^}]*vw/u)
  assert.doesNotMatch(CSS, /letter-spacing:\s*-\s*(?:\d|\.)/u)
})

test('详情选择栏桌面限高内滚动，手机回到文档流并横向浏览服装', () => {
  const rail = CSS.match(/\.sk-detail-switchrail\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(rail, /position:\s*fixed/u)
  assert.match(rail, /left:\s*max\(/u)
  assert.doesNotMatch(rail, /right:/u)
  assert.match(rail, /top:\s*calc\(\(100dvh\s*\+\s*var\(--sk-head-h\)\)\s*\/\s*2\)/u)
  assert.match(rail, /transform:\s*translateY\(-50%\)/u)
  assert.match(rail, /height:\s*min\(68dvh/u)
  assert.match(rail, /grid-template-rows:\s*auto\s+minmax\(0,\s*1fr\)/u)
  assert.match(CSS, /\.sk-char-detail\s*\{[^}]*padding-left:\s*272px/u)
  assert.match(CSS, /\.sk-outfit-picker\s*\{[^}]*min-height:\s*0/u)
  assert.match(CSS, /\.sk-outfit-list\s*\{[^}]*min-height:\s*0[^}]*overflow-y:\s*auto/u)
  const switchPopover = CSS.match(/\.sk-detail-switchrail\s+\.sk-switch-pop\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(switchPopover, /left:\s*calc\(100%\s*\+\s*24px\)/u)
  assert.match(switchPopover, /right:\s*auto/u)
  assert.match(switchPopover, /width:\s*min\(560px,\s*calc\(100vw\s*-\s*300px\)\)/u)
  assert.match(CSS, /@media\s*\(max-width:\s*760px\)[\s\S]*?\.sk-detail-switchrail\s*\{[^}]*position:\s*static/u)
  assert.match(CSS, /@media\s*\(max-width:\s*760px\)[\s\S]*?\.sk-char-detail\s*\{[^}]*padding-left:\s*0/u)
  const mobilePopover = CSS.match(/@media\s*\(max-width:\s*760px\)[\s\S]*?\.sk-detail-switchrail\s+\.sk-switch-pop\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(mobilePopover, /left:\s*0/u)
  assert.match(mobilePopover, /right:\s*0/u)
  assert.match(mobilePopover, /width:\s*auto/u)
  assert.match(CSS, /@media\s*\(max-width:\s*760px\)[\s\S]*?\.sk-outfit-list\s*\{[^}]*overflow-x:\s*auto/u)
  assert.match(CSS, /prefers-reduced-motion:\s*reduce/u)
  assert.match(HTML, /aria-label="角色内容导航"/u)
})

test('固定选择栏的详情入场动效不创建 transform 包含块', () => {
  for (const name of ['skSectionIn', 'skDetailIn']) {
    const keyframes = CSS.match(new RegExp(`@keyframes ${name}\\s*\\{[\\s\\S]*?\\n\\}`, 'u'))?.[0] || ''
    assert.notEqual(keyframes, '', `找到 ${name} 动画`)
    assert.doesNotMatch(keyframes, /transform:/u, `${name} 不限制 fixed 子元素的视口坐标`)
  }
})

test('角色弹层的大型列表跳过非可视选项的渲染', () => {
  const switchItem = CSS.match(/\.sk-switch-item\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(switchItem, /content-visibility:\s*auto/u)
  assert.match(switchItem, /contain-intrinsic-size:\s*auto\s+88px/u)
})

test('交互元素按主题设置移动端按压反馈', () => {
  const themeStart = CSS.lastIndexOf('纸感星图 · 主视觉皮肤')
  const theme = CSS.slice(themeStart)
  assert.match(theme, /--sk-tap-highlight:\s*rgba\(207,\s*47,\s*102,\s*\.16\)/u)
  assert.match(theme, /\[data-theme="dark"\]\s*\{[^}]*--sk-tap-highlight:\s*rgba\(240,\s*106,\s*148,\s*\.2\)/u)
  assert.match(CSS, /:where\(a,\s*button\)\s*\{[^}]*-webkit-tap-highlight-color:\s*var\(--sk-tap-highlight\)/u)
})

test('正式页采用主视觉纸感皮肤，保留专属模块的统一表面', () => {
  assert.match(CSS, /--font-display:\s*"Chakra Petch"/u)
  assert.match(CSS, /--bg:\s*#f2ebdf/u)
  assert.match(CSS, /--accent:\s*#cf2f66/u)
  assert.match(CSS, /\[data-theme="dark"\]\s*\{[^}]*--bg:\s*#17152a[^}]*--accent:\s*#f06a94/u)

  const visualStart = CSS.lastIndexOf('星图档案 · 样品视觉系统')
  assert.notEqual(visualStart, -1, '找到正式页样品视觉系统映射')
  const visual = CSS.slice(visualStart)
  assert.match(visual, /\.sk-stage,[\s\S]*?\.sk-anim-stage,[\s\S]*?border-radius:\s*4px;[\s\S]*?background:\s*var\(--player\)/u)
  for (const selector of [
    '.sk-card', '.sk-detail-switchrail', '.sk-outfit-option', '.sk-detail-block',
    '.sk-sheet', '.sk-player-panel', '.batchdl-panel'
  ]) {
    assert.ok(visual.includes(selector), `样品视觉映射覆盖 ${selector}`)
  }
  assert.match(visual, /--gud-radius:\s*4px/u)
  assert.match(visual, /--batchdl-radius:\s*4px/u)
  assert.doesNotMatch(visual, /#1d2088|#00d4ff|#0a93ad/u)

  const themeStart = CSS.lastIndexOf('纸感星图 · 主视觉皮肤')
  const theme = CSS.slice(themeStart)
  assert.match(theme, /:root\s*\{[^}]*--bg:\s*#f2ebdf/u, '最终浅色底色与首屏 theme-color 一致')
  assert.match(theme, /\[data-theme="dark"\]\s*\{[^}]*--bg:\s*#17152a/u, '最终深色底色与 theme.js 一致')
})

test('模块导航并入顶栏，剧情与角色各用紧凑页头并保留可访问名称', () => {
  const header = HTML.match(/<header class="site-head">([\s\S]*?)<\/header>/u)?.[1] || ''
  const compact = CSS.slice(CSS.lastIndexOf('/* 紧凑档案页头与顶栏导航 */'))
  const navRule = compact.match(/\.sk-nav,\s*\[data-theme\]\s*\.sk-nav\s*\{([^}]*)\}/u)?.[1] || ''
  const pageHeadRule = CSS.match(/\.sk-page-head\s*\{([^}]*)\}/u)?.[1] || ''
  const pageHeadTitleRule = CSS.match(/\.sk-page-head h1\s*\{([^}]*)\}/u)?.[1] || ''

  assert.notEqual(header, '', '找到正式页顶栏')
  assert.match(header, /<a class="site-back"[^>]*href="\/"[^>]*aria-label="返回应用主页"/u)
  assert.match(header, /<a class="site-brand"[^>]*href="\/tskx"[^>]*aria-label="返回闪耀星骑士游戏主页"/u)
  assert.match(header, /<nav class="sk-nav" aria-label="闪耀星骑士模块">[\s\S]*?<\/nav>/u)
  assert.match(header, /id="gameSwitchBtn"[^>]*aria-label="切换到其他游戏"/u)
  assert.match(header, /id="gameSwitchMenu"[^>]*>\s*<\/div>/u, '切换菜单容器留空，由注册表渲染')
  assert.doesNotMatch(header, /href="\/aoharu"|href="\/dotabyss"/u, '切换菜单不再写死其他游戏')
  assert.match(JS, /mountGameSwitch\(gameSwitchMenu, "tskx"/u, '切换菜单由共享模块按已安装游戏渲染')
  assert.match(JS, /function skOpenGameMenu\(\)/u)
  assert.match(JS, /function skCloseGameMenu\(restoreFocus\)/u)
  assert.match(JS, /gameSwitchBtn\.addEventListener\("click", function \(\)/u)
  assert.match(JS, /gameSwitchMenu\.addEventListener\("keydown"/u)
  assert.match(JS, /document\.addEventListener\("click", function \(event\)[\s\S]*?skCloseGameMenu\(false\)/u)
  for (const [module, href, label] of [['story', '#/story', '剧情'], ['characters', '#/characters', '角色']]) {
    assert.match(header, new RegExp(`<a class="sk-tab" href="${href}" data-sk-tab="${module}">${label}</a>`, 'u'))
  }
  assert.doesNotMatch(header, /sk-tab-count/u, '模块导航不再挂静态计数')
  assert.doesNotMatch(HTML.slice(HTML.indexOf('</header>') + '</header>'.length), /<nav class="sk-nav"/u)
  assert.match(JS, /var skTabs = \$\$\("\.sk-tab"\);/u, '模块导航仍由全局 .sk-tab 查询绑定')
  assert.match(JS, /skTabs\.forEach\(function \(tab\)[\s\S]*?tab\.getAttribute\("data-sk-tab"\)[\s\S]*?setAttribute\("aria-current", "page"\)/u)

  assert.match(HTML, /<section class="sk-section" id="skStory" aria-labelledby="skStoryTitle">/u)
  assert.match(HTML, /<section class="sk-section" id="skCharacters" aria-labelledby="skCharsTitle" hidden>/u)
  assert.equal((HTML.match(/class="sk-page-head"/gu) || []).length, 2, '剧情与角色各有一个页头')
  assert.match(HTML, /<h1 id="skStoryTitle">剧情<\/h1>/u)
  assert.match(HTML, /<h1 id="skCharsTitle">角色<\/h1>/u)
  assert.doesNotMatch(HTML, /id="skStoryNote"|id="skCharsNote"/u, '页头不再挂本机统计文案')
  assert.doesNotMatch(HTML, /class="sk-hero|class="sk-title|class="sk-lede|site-brand-text small/u, '旧大 Hero 与英文副标题已移除')

  assert.match(pageHeadRule, /display:\s*flex/u)
  assert.match(pageHeadRule, /justify-content:\s*space-between/u)
  assert.match(pageHeadTitleRule, /font-size:\s*30px/u)
  assert.match(CSS, /\.sk-page-head p\s*\{[^}]*color:\s*var\(--fg-muted\)/u)
  assert.match(CSS, /@media \(max-width: 760px\)[\s\S]*?\.sk-page-head\s*\{[^}]*flex-direction:\s*column/u)
  assert.match(navRule, /position:\s*static/u)
  assert.match(navRule, /margin:\s*0 0 0 6px/u)
  assert.match(navRule, /min-width:\s*0/u)
  assert.match(compact, /\.site-head-inner\s*\{[^}]*min-width:\s*0/u)
  assert.match(compact, /@media \(max-width: 760px\)[\s\S]*?\.site-brand\s*\{\s*min-width:\s*0;\s*flex:\s*0 1 auto;/u)
  assert.match(compact, /\.site-head :where\(a, button\):focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent\)[^}]*outline-offset:\s*2px/u)
  assert.doesNotMatch(compact, /@media \(max-width: 380px\)[\s\S]*?\.site-brand-text\s*\{\s*display:\s*none/u)
})

test('剧情布局把播放器与分集并入目录右侧，窄屏用独立入口打开章节目录', () => {
  const storyBody = divContentsByClass(HTML, 'sk-story-body')
  const storyMain = divContentsByClass(HTML, 'sk-story-main')

  assert.ok(storyBody, '找到剧情布局')
  assert.ok(storyMain, '找到目录右侧的播放区')
  assert.ok(storyBody.indexOf('<aside class="sk-chapters"') < storyBody.indexOf('<div class="sk-story-main">'))
  assert.ok(storyMain.indexOf('class="sk-stage"') < storyMain.indexOf('class="sk-episodes"'))
  assert.match(HTML, /class="sk-inline-player" role="group" aria-label="剧情播放器"/u)
  assert.match(HTML, /class="sk-stage" role="group" aria-label="剧情放映画面"/u)
  assert.match(HTML, /class="sk-stage-caption"/u, '播放器信息位于独立 caption')
  for (const id of ['skStageChapter', 'skStagePlay', 'skStageTitle', 'skStageSub', 'skStageDur', 'skStageBar', 'skEpisodeList']) {
    assert.match(HTML, new RegExp(`id="${id}"`, 'u'), `${id} 播放钩子保留`)
  }
  assert.ok(/id="skChapterPicker"[^>]*aria-haspopup="dialog"[^>]*aria-controls="skChapterSheet"/u.test(HTML), '章节入口关联到目录对话框')
  assert.ok(/<div class="sk-sheet sk-chapter-drawer" id="skChapterSheet"[^>]*role="dialog"[^>]*aria-modal="true"[^>]*aria-labelledby="skChapterSheetTitle"[^>]*aria-describedby="skChapterSheetNote"/u.test(HTML), '目录是有名称与说明的模态对话框')
  assert.match(HTML, /id="skChapterClose"[^>]*aria-label="关闭章节选择"/u)
  assert.match(HTML, /<div class="sk-scrim" id="skChapterScrim" hidden><\/div>/u)

  const storyBodyRules = [...CSS.matchAll(/#skStory \.sk-story-body\s*\{([^}]*)\}/gu)]
  const storyMainRules = [...CSS.matchAll(/#skStory \.sk-story-main\s*\{([^}]*)\}/gu)]
  const storyBodyCss = storyBodyRules.map(([, declarations]) => declarations)
    .find((rule) => /display:\s*grid/u.test(rule) && /grid-template-columns:\s*clamp\(/u.test(rule)) || ''
  const storyMainCss = storyMainRules.map(([, declarations]) => declarations)
    .find((rule) => /display:\s*grid/u.test(rule) && /grid-template-columns:\s*minmax\(0,\s*1fr\)\s+clamp\(/u.test(rule)) || ''
  assert.match(storyBodyCss, /display:\s*grid/u)
  assert.match(storyBodyCss, /grid-template-columns:\s*clamp\(/u)
  assert.match(storyBodyCss, /align-items:\s*stretch/u, '章节栏与右侧播放区等高')
  assert.match(storyMainCss, /display:\s*grid/u)
  assert.match(storyMainCss, /grid-template-columns:\s*minmax\(0,\s*1fr\)\s+clamp\(/u)
  const chaptersRule = CSS.match(/#skStory \.sk-chapters\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(chaptersRule, /height:\s*100%/u, '章节栏撑满固定高度，内容多少不改外框')
  const episodesRule = CSS.match(/#skStory \.sk-episodes\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(episodesRule, /height:\s*100%/u)
  assert.match(episodesRule, /max-height:\s*none/u)
  const inlineScreen = CSS.match(/\.sk-inline-player \.sk-stage\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(inlineScreen, /aspect-ratio:\s*16\s*\/\s*9/u)
  assert.match(inlineScreen, /height:\s*auto/u, '内联画面覆盖旧手机固定高度，按 16:9 自适应')
  const stageTitleRules = [...CSS.matchAll(/\.sk-stage-title\s*\{([^}]*)\}/gu)].map(([, declarations]) => declarations)
  assert.ok(stageTitleRules.length > 0, '找到放映标题规则')
  assert.doesNotMatch(stageTitleRules.at(-1), /overflow:\s*hidden|line-clamp/u, '标题与状态文案不会被裁剪')
  assert.match(CSS, /\.sk-stage-title\s*\{[^}]*max-width:\s*100%[^}]*overflow-wrap:\s*anywhere/u)
  assert.match(CSS, /@media \(max-width: 760px\)[\s\S]*?#skStory \.sk-story-body\s*\{[^}]*display:\s*flex/u)
  assert.match(CSS, /@media \(max-width: 760px\)[\s\S]*?#skStory \.sk-story-main\s*\{[^}]*flex-direction:\s*column/u)
})

test('ADV 姓名映射:缺少角色名时回退全名,不丢单位键', () => {
  const aliases = loadFunction('skBuildRoleAliases', { Map })([
    { unitId: 1001001, characterName: 'フィオナ', fullName: '星見フィオナ' },
    { unitId: 1001002, characterName: '', fullName: '星見フィオナ' },
    { unitId: 0, characterName: '无效单位', fullName: '无效单位' },
  ])

  assert.deepEqual(Array.from(aliases.entries()), [
    ['1001001', 'フィオナ'],
    ['1001002', '星見フィオナ'],
  ])
})

test('剧情分集列表只负责播放，角色剧情下载改为整章与仅 R18 菜单', () => {
  const episodes = functionSource('skRenderEpisodes')
  assert.doesNotMatch(episodes, /sk-ep-row|sk-ep-download|skDownloadEpisode/u)
  assert.match(episodes, /btn\.className = "sk-ep"/u)
  assert.match(episodes, /list\.appendChild\(btn\)/u)
  const detail = functionSource('skRenderDetail')
  assert.doesNotMatch(detail, /sk-story-download|skChapterEpisodeIndex|skDownloadEpisode/u)

  assert.match(HTML, /id="skDlStory"[^>]*aria-haspopup="menu"[^>]*aria-expanded="false"[^>]*aria-controls="skDlStoryMenu"/u)
  assert.match(HTML, /id="skDlStoryMenu" role="menu" aria-label="角色剧情下载选项" hidden/u)
  assert.match(HTML, /id="skDlStoryAll"[^>]*role="menuitem"[^>]*data-sk-story-download="chapter"[^>]*>整章剧情<\/button>/u)
  assert.match(HTML, /id="skDlStoryR18"[^>]*role="menuitem"[^>]*data-sk-story-download="r18"[^>]*>仅 R18<\/button>/u)
  for (const name of ['skOpenStoryDownloadMenu', 'skCloseStoryDownloadMenu', 'skStoryDownloadMenuKeydown', 'skStoryDownloadOutsideClick', 'skStoryDownloadFocusOut']) {
    assert.match(JS, new RegExp(`function ${name}\\(`, 'u'))
  }
  const menuRule = CSS.match(/\.sk-dl-menu\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(menuRule, /position:\s*absolute/u)
  assert.match(menuRule, /right:\s*0/u)
  assert.match(menuRule, /width:\s*min\(216px,\s*calc\(100vw\s*-\s*24px\)\)/u)
  assert.match(CSS, /\.sk-dl-menu\[hidden\]\s*\{\s*display:\s*none/u)

  assert.match(HTML, /id="skDetailDrawerToggle"[^>]*aria-controls="skDetailDrawer"/u)
  assert.match(HTML, /<div class="sk-detail-drawer" id="skDetailDrawer">/u)
  assert.match(JS, /skDetailDrawerToggle\.addEventListener\("click"/u)
  assert.match(CSS, /\.sk-detail-switchrail\.is-collapsed/u)
  assert.match(CSS, /\.sk-detail-switchrail\.is-collapsed\s+\.sk-detail-drawer\s*\{[^}]*display:\s*none/u)
  assert.match(CSS, /\.sk-grid \{[^}]*grid-template-columns:\s*repeat\(3, minmax\(0, 1fr\)\)/u)
  assert.match(CSS, /\.sk-story-info strong\s*\{[^}]*display:\s*flex/u)
  assert.match(CSS, /\.sk-story-item\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)[^}]*border:\s*1px solid var\(--line\)/u)
  assert.doesNotMatch(CSS, /\.sk-story-download\s*\{/u)
  assert.match(HTML, /id="skStoryListHint"/u)
  assert.match(JS, /storyHint\.classList\.toggle\("is-ready"/u)
  assert.match(CSS, /\.sk-story-title\s*\{[^}]*text-overflow:\s*ellipsis/u)
  assert.match(CSS, /\.sk-r18-badge\s*\{[^}]*flex:\s*none/u)
  assert.match(CSS, /\.sk-batch-unit-row\s*\{[^}]*grid-template-columns:/u)
  assert.match(CSS, /\.sk-batch-chapter-copy strong\s*\{[^}]*text-overflow:\s*ellipsis/u)
  assert.match(CSS, /\.sk-batch-r18-badge\s*\{[^}]*flex:\s*none/u)
  assert.doesNotMatch(JS, /episode\.playable \? "本机剧情"/u)

  const footer = HTML.match(/<footer class="site-foot">([\s\S]*?)<\/footer>/u)?.[1] || ''
  assert.match(footer, /素材版权/u)
  assert.doesNotMatch(footer, /本机离线数据|播放器已接入|缺失素材按缺口显示|返回片库|官方网站/u)
})

test('章节可播放进度使用原生 progress，空章节也不生成行内样式', () => {
  assert.doesNotMatch(HTML, /\bstyle\s*=/u, '正式页 HTML 不含 CSP 会拒绝的行内样式属性')

  function createElement(tagName) {
    return {
      tagName: tagName.toUpperCase(),
      attributes: {},
      children: [],
      dataset: {},
      className: '',
      classList: { add() {}, remove() {}, toggle() {} },
      textContent: '',
      clientHeight: 0,
      setAttribute(name, value) { this.attributes[name] = String(value) },
      appendChild(child) { this.children.push(child); return child },
      addEventListener() {},
    }
  }

  const part = {
    chapters: [
      { id: 'playable', no: '1', label: '可播放章节', title: '可播放章节', episodes: [{ playable: true }, { playable: false }, { playable: true }] },
      { id: 'empty', no: '2', label: '空章节', title: '空章节', episodes: [] },
    ],
  }
  const box = createElement('div')
  const foot = createElement('p')
  const state = { arc: 'main', chapter: '', chapterQ: '', chapterPage: 1 }
  const clampPage = loadFunction('skClampPage')
  const pageData = loadFunction('skStoryPageData', { skClampPage: clampPage, SK_STORY_PAGE_SIZE: 8 })
  const filterChapters = loadFunction('skFilteredChapters', { skState: state })
  const render = loadFunction('skRenderChapters', {
    document: {
      createElement,
      createTextNode(text) { return { tagName: '#text', textContent: text, attributes: {}, children: [] } },
    },
    $: (selector) => selector === '#skChapterList' ? box : selector === '#skChapterFoot' ? foot : null,
    skCurrentPart: () => part,
    skState: state,
    skChapterSearch: null,
    skChapterSheetSearch: null,
    skChapterPagination: { hidden: false },
    skStoryPageData: pageData,
    skFilteredChapters: filterChapters,
    skRenderChapterPagination() {},
    skChapterDownloadState: () => 'ready',
    SK_STORY_PAGE_SIZE: 8,
    SK_DL_SVG: '',
    SK_DONE_SVG: '',
  })

  render()

  const chapters = box.children.filter((node) => node.className.includes('sk-chapter'))
  const progressFor = (chapter) => chapter.children
    .find((node) => node.className === 'sk-chapter-meta')
    .children.find((node) => node.tagName === 'PROGRESS')
  const playable = progressFor(chapters[0])
  const empty = progressFor(chapters[1])
  assert.equal(playable.attributes.max, '3')
  assert.equal(playable.attributes.value, '2')
  assert.equal(playable.attributes['aria-hidden'], 'true')
  assert.equal(empty.attributes.max, '1')
  assert.equal(empty.attributes.value, '0')
  assert.equal(foot.textContent, '显示 1–2 / 2 章', '页脚只报当前筛选的章节范围')
  state.chapterQ = '空章节'
  render()
  assert.equal(foot.textContent, '显示 1–1 / 1 章', '搜索后页脚按筛选结果收缩')
  assert.ok(CSS.includes('.sk-mini-bar::-webkit-progress-value'), '进度值沿用页面主题色')
  for (const name of ['skRenderChapters', 'skRenderChapterSheet', 'skRenderTasks']) {
    assert.doesNotMatch(functionSource(name), /style\s*=\s*["']/u, `${name} 不生成 CSP 禁止的行内样式属性`)
  }
  assert.match(functionSource('skRenderTasks'), /document\.createElement\("progress"\)/u, '下载任务进度使用原生 progress')

  const visit = (node) => {
    assert.equal(Object.hasOwn(node.attributes, 'style'), false, '章节目录不写入行内 style')
    node.children.forEach(visit)
  }
  chapters.forEach(visit)
})

test('章节抽屉长列表跳过屏外绘制并预留稳定行高', () => {
  const pickRule = CSS.match(/\.sk-pick\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(pickRule, /content-visibility:\s*auto/u)
  assert.match(pickRule, /contain-intrinsic-size:\s*auto 53px/u)
})

test('剧情 HTML 使用单一紧凑页头、先选章节再进入放映区，目录与播放器信息分离', () => {
  const documentNode = parseHtmlElements(HTML)
  const elements = htmlElements(documentNode)
  const byId = (id) => elements.find((node) => node.attributes.id === id)
  const byClass = (name, scope = documentNode) => htmlElements(scope).find((node) => hasClass(node, name))
  const byClassAll = (name, scope = documentNode) => htmlElements(scope).filter((node) => hasClass(node, name))
  const main = byId('skApp')
  const story = byId('skStory')
  const storyPageHead = byClass('sk-page-head', story)
  const mobileControls = byClass('sk-story-mobile-controls', story)
  const storyBody = byClass('sk-story-body', story)
  const picker = byId('skChapterPicker')
  const drawer = byId('skChapterSheet')
  const drawerArc = byClass('sk-drawer-arc', drawer)
  const updateDock = byId('skUpdateDock')
  const player = byClass('sk-inline-player', story)
  const screen = byClass('sk-stage', player)
  const caption = byClass('sk-stage-caption', player)

  assert.equal(byClassAll('sk-page-head', story).length, 1, '剧情区只有一个页头')
  assert.ok(storyPageHead, '剧情页头存在')
  assert.ok(isDescendant(byId('skStoryTitle'), storyPageHead), '剧情标题留在剧情页头')
  assert.equal(byId('skStoryNote'), undefined, '剧情页头不再挂统计摘要')
  assert.equal(byClassAll('sk-hero-stats', story).length, 0, '剧情页头不再堆放统计块')
  assert.equal(byClassAll('sk-section-head', story).length, 0, '剧情区不再叠加第二层 section head')

  assert.ok(main && story && mobileControls && storyBody && picker, '剧情区、移动控制、主体布局和章节入口都存在')
  assert.strictEqual(mobileControls.parent, story, '移动端章节控制独立于完整目录')
  assert.ok(isDescendant(picker, mobileControls), '章节入口不嵌在完整目录里')
  assert.ok(story.children.indexOf(mobileControls) < story.children.indexOf(storyBody), '章节入口位于剧情主体布局之前')
  assert.equal(mobileControls.children.length, 1, '移动正文只保留一个章节入口')
  assert.strictEqual(mobileControls.children[0], picker, '章节入口之后立即进入播放器与选集正文')
  assert.equal(byClassAll('sk-picker').length, 1, '页面只有一个章节选择入口')
  assert.equal(byClassAll('sk-mobile-arc', mobileControls).length, 0, '分类栏不再占据正文入口上方')
  assert.ok(isDescendant(byClass('sk-chapters', storyBody), storyBody), '完整章节目录只保留在桌面主体布局')
  assert.ok(drawer && !isDescendant(drawer, story), '章节抽屉不受剧情区入场动画的层叠上下文限制')
  assert.strictEqual(drawer.parent, byId('skChapterScrim').parent, '章节抽屉与遮罩同属页面级浮层')
  assert.ok(drawerArc, '章节分类入口移入抽屉')
  assert.deepEqual(drawerArc.children.map((node) => node.attributes['data-sk-arc']), ['main', 'event'], '抽屉只切换主线与活动剧情')
  assert.deepEqual(drawerArc.children.map((node) => node.attributes['aria-pressed']), ['true', 'false'], '抽屉分类保留初始 aria 状态')
  assert.match(JS, /\$\$\("\[data-sk-arc\]"\)\.forEach\(function \(btn\) \{\s*btn\.setAttribute\("aria-pressed"/u, '剧情渲染同步正文与抽屉分类的 aria 状态')
  assert.match(JS, /\$\$\("\[data-sk-arc\]"\)\.forEach\(function \(btn\) \{\s*btn\.addEventListener\("click"/u, '抽屉分类沿用剧情分类事件处理')

  const chars = byId('skCharacters')
  const topbar = byClass('sk-topbar', main)
  const topbarActions = byClass('sk-topbar-actions', topbar)
  assert.ok(updateDock && chars && topbar, '更新坞、页首工具条与角色区仍挂载')
  assert.equal(byClassAll('sk-update-host').length, 1, '页面只有一个更新坞容器')
  assert.equal(updateDock.attributes['data-game'], 'tskx', '更新坞仍绑定 TSKX')
  assert.ok(isDescendant(updateDock, topbar), '更新坞位于页首工具条内')
  assert.ok(topbarActions, '页首工具条带页面工具按钮组')
  assert.ok(isDescendant(byId('skBatchBtnStory'), topbarActions), '剧情批量下载与更新坞同处页首')
  assert.ok(isDescendant(byId('skTasksBtnStory'), topbarActions), '下载任务与更新坞同处页首')
  assert.ok(main.children.indexOf(topbar) < main.children.indexOf(story), '页首工具条位于剧情区之前')
  assert.ok(main.children.indexOf(topbar) < main.children.indexOf(chars), '页首工具条位于角色区之前')

  assert.ok(player && screen && caption, '找到独立播放器、画面和信息栏')
  assert.strictEqual(screen.parent, player)
  assert.strictEqual(caption.parent, player)
  assert.ok(player.children.indexOf(screen) < player.children.indexOf(caption), '信息栏紧跟 16:9 画面')
  assert.ok(isDescendant(byId('skStagePlay'), screen), '播放入口位于画面内')
  assert.ok(isDescendant(byId('skStageChapter'), screen), '章节状态留在画面内')
  for (const id of ['skStageTitle', 'skStageSub', 'skStageDur', 'skStageBar']) {
    assert.ok(isDescendant(byId(id), caption), `${id} 位于独立信息栏`)
  }
  assert.ok(isDescendant(byId('skEpisodeList'), byClass('sk-episodes', story)), '选集列表仍位于播放器旁的选集面板')

  const ids = elements.map((node) => node.attributes.id).filter(Boolean)
  const duplicates = [...new Set(ids.filter((id, index) => ids.indexOf(id) !== index))]
  assert.deepEqual(duplicates, [], '正式页所有播放与功能钩子 ID 全局唯一')
  for (const id of ['skBatchBtn', 'skBatchBtnStory', 'skTasksBtn', 'skTasksBtnStory', 'themeBtn']) {
    assert.ok(byId(id), `${id} 对应的现有功能入口仍保留`)
  }
  for (const id of ['skAnimFs', 'skAnimScrim', 'skPlayerFs']) {
    assert.ok(byId(id), `${id} 提供媒体全屏入口`)
  }
  assert.equal(byId('skImportBtn'), undefined, '页面级导入入口并入更新坞，不再重复')
})

test('章节目录打开时锁定页面、聚焦关闭按钮，关闭后还原入口焦点', () => {
  const trigger = { focused: false, focus() { this.focused = true } }
  const closeButton = { focused: false, focus() { this.focused = true } }
  const currentChapter = {
    scrolled: null,
    scrollIntoView(options) { this.scrolled = options }
  }
  const chapterSheet = { hidden: true }
  const chapterScrim = { hidden: true }
  const picker = {
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = value }
  }
  const lockCalls = []
  let rendered = 0
  const open = loadFunction('skOpenChapterSheet', {
    skChapterSheet: chapterSheet,
    skChapterScrim: chapterScrim,
    skChapterPicker: picker,
    skChapterLastFocus: null,
    skRenderChapterSheet() { rendered += 1 },
    lockBody(value) { lockCalls.push(value) },
    document: { activeElement: trigger },
    window: { setTimeout(callback) { callback() } },
    $(selector) {
      if (selector === "#skChapterSheetBody [aria-current='true']") return currentChapter
      if (selector === '#skChapterClose') return closeButton
      return null
    }
  })

  open()

  assert.equal(rendered, 1)
  assert.equal(chapterSheet.hidden, false)
  assert.equal(chapterScrim.hidden, false)
  assert.equal(picker.attributes['aria-expanded'], 'true')
  assert.deepEqual(lockCalls, [true])
  assert.equal(currentChapter.scrolled.block, 'center')
  assert.equal(closeButton.focused, true)

  const close = loadFunction('skCloseChapterSheet', {
    skChapterSheet: chapterSheet,
    skChapterScrim: chapterScrim,
    skChapterPicker: picker,
    skChapterLastFocus: trigger,
    skFilterSheet: { hidden: true },
    lockBody(value) { lockCalls.push(value) },
    $(selector) { return selector === '#skFilterSheet' ? { hidden: true } : null }
  })

  close(true)

  assert.equal(chapterSheet.hidden, true)
  assert.equal(chapterScrim.hidden, true)
  assert.equal(picker.attributes['aria-expanded'], 'false')
  assert.deepEqual(lockCalls, [true, false])
  assert.equal(trigger.focused, true)
})

test('章节目录由 Escape 与遮罩关闭，并在 Tab 循环中限制焦点', () => {
  let prevented = false
  let restored = null
  const keydown = loadHandler('document.addEventListener("keydown", function (event) {\n    if (skPortraitMaximized', {
    skPortraitMaximized: false,
    skAnimMaximized: false,
    skSetAnimMaximized() {},
    skPlayerCinema: false,
    skSetPlayerCinema() {},
    skSwitchPop: { hidden: true },
    skCloseCharSwitch() {},
    skCloseSettingsSheet() {},
    skCloseBatchSheet() {},
    skCloseTaskSheet() {},
    skChapterSheet: { hidden: false },
    skCloseChapterSheet(restoreFocus) { restored = restoreFocus },
    skTrapFocus() {},
    skCloseFilter() {},
    skFilterSheet: { hidden: true },
    $(selector) { return { hidden: true } }
  })

  keydown({ key: 'Escape', preventDefault() { prevented = true } })

  assert.equal(prevented, true)
  assert.equal(restored, true)

  let scrimCloseFocus = null
  const scrimClick = loadHandler('skChapterScrim.addEventListener("click", function () {', {
    skCloseChapterSheet(restoreFocus) { scrimCloseFocus = restoreFocus }
  })
  scrimClick()
  assert.equal(scrimCloseFocus, true)

  const first = { offsetParent: {}, focused: false, focus() { this.focused = true } }
  const last = { offsetParent: {}, focused: false, focus() { this.focused = true } }
  const focusables = [first, last]
  const trapFocus = loadFunction('skTrapFocus', {
    $$: () => focusables,
    document: { activeElement: first }
  })
  let tabPrevented = false
  trapFocus({}, { key: 'Tab', shiftKey: true, preventDefault() { tabPrevented = true } })
  assert.equal(tabPrevented, true)
  assert.equal(last.focused, true)
})

test('窄屏章节目录从左侧滑入，完整占用视口高度且保留安全区', () => {
  const drawerStart = CSS.lastIndexOf('/* 窄屏章节目录抽屉 */')
  const drawerCss = CSS.slice(drawerStart)

  assert.notEqual(drawerStart, -1, '找到章节目录抽屉样式区')
  assert.ok(/@media \(max-width: 760px\)[\s\S]*?#skChapterSheet\.sk-chapter-drawer\s*\{[^}]*position:\s*fixed/u.test(drawerCss), '抽屉只在窄屏固定定位')
  assert.ok(/#skChapterSheet\.sk-chapter-drawer\s*\{[^}]*top:\s*0[^}]*right:\s*auto[^}]*bottom:\s*0[^}]*left:\s*0/u.test(drawerCss), '抽屉贴齐左边并覆盖视口高度')
  assert.ok(/#skChapterSheet\.sk-chapter-drawer\s*\{[^}]*width:\s*min\(368px,\s*calc\(100vw\s*-\s*44px\)\)[^}]*height:\s*100dvh[^}]*max-height:\s*none/u.test(drawerCss), '抽屉留出可见遮罩边并避免超出窄屏')
  assert.ok(/safe-area-inset-top/u.test(drawerCss), '抽屉避开顶部安全区')
  assert.ok(/safe-area-inset-bottom/u.test(drawerCss), '抽屉避开底部安全区')
  assert.ok(/@keyframes skChapterDrawerIn[\s\S]*?from\s*\{[^}]*transform:\s*translateX\(-100%\)[^}]*\}\s*to\s*\{[^}]*transform:\s*translateX\(0\)/u.test(drawerCss), '目录从左侧滑入')
  assert.ok(/#skChapterClose\s*\{[^}]*min-width:\s*44px[^}]*min-height:\s*44px/u.test(drawerCss), '关闭控件触控面积至少 44px')
  assert.ok(/@media \(min-width: 761px\)[\s\S]*?#skChapterSheet,\s*#skChapterScrim\s*\{\s*display:\s*none\s*!important/u.test(CSS), '桌面继续使用固定目录而不显示移动抽屉')
})

test('角色详情保留只下载当前角色立绘、动画、语音与剧情的入口', () => {
  assert.match(HTML, /id="skDetailDownloads" aria-label="单独下载该角色的素材"/u)
  assert.match(JS, /\$\("#skDlSprites"\)\.addEventListener\("click", function \(\) \{[\s\S]*?spritePayload\(SK_DL_GAME, skDetailChar\.id/u)
  assert.match(JS, /\$\("#skDlAnimation"\)\.addEventListener\("click", function \(\) \{[\s\S]*?animationPayload\(SK_DL_GAME, skDetailChar\.id/u)
  assert.match(JS, /\$\("#skDlVoice"\)\.addEventListener\("click", function \(\) \{[\s\S]*?voicePayload\(SK_DL_GAME, skDetailChar\.id/u)
  assert.match(JS, /skDlStory\.addEventListener\("click", function \(\) \{[\s\S]*?skOpenStoryDownloadMenu\(\)/u)
  assert.match(JS, /data-sk-story-download/u)
  assert.match(functionSource('skDownloadCharacterStory'), /charaStoryPayload\(SK_DL_GAME, asset, chapter\.assets\)/u)
  assert.match(functionSource('skDownloadCharacterStory'), /skEpisodeStoryItems/u, 'R18 按集裁剪随附素材')
  assert.match(functionSource('skDownloadCharacterStory'), /skStoryAssetsFromItems/u, 'R18 只带入选中集的素材')
  assert.match(JS, /story\.disabled = !hasStory \|\| storyReady/u, '没有角色剧情或完整下载后禁用剧情菜单')
})

test('角色剧情菜单键盘可用，Escape、焦点离开与外点关闭时管理焦点', () => {
  const attributes = {}
  const trigger = { disabled: false, setAttribute(name, value) { attributes[name] = value }, focused: false, focus() { this.focused = true } }
  const first = { disabled: false, attributes: {}, focused: false, focus() { this.focused = true }, getAttribute(name) { return this.attributes[name] || null } }
  const second = { disabled: false, attributes: {}, focused: false, focus() { this.focused = true }, getAttribute(name) { return this.attributes[name] || null } }
  const menu = {
    hidden: true,
    contains(target) { return target === first || target === second },
  }
  const items = [first, second]
  const open = loadFunction('skOpenStoryDownloadMenu', {
    skDlStory: trigger,
    skDlStoryMenu: menu,
    skStoryDownloadMenuItems: () => items,
  })
  const close = loadFunction('skCloseStoryDownloadMenu', {
    skDlStory: trigger,
    skDlStoryMenu: menu,
  })

  open()
  assert.equal(menu.hidden, false)
  assert.equal(attributes['aria-expanded'], 'true')
  assert.equal(first.focused, true, '打开后聚焦首个可用选项')

  let active = first
  let restored = null
  const keydown = loadFunction('skStoryDownloadMenuKeydown', {
    document: { get activeElement() { return active } },
    skStoryDownloadMenuItems: () => items,
    skCloseStoryDownloadMenu(value) { restored = value; close(value) },
  })
  keydown({ key: 'ArrowDown', preventDefault() {}, shiftKey: false })
  assert.equal(second.focused, true, '向下键移动到下一选项')
  active = second
  keydown({ key: 'ArrowDown', preventDefault() {}, shiftKey: false })
  assert.equal(first.focused, true, '末项向下循环到首项')
  active = first
  keydown({ key: 'Escape', preventDefault() {}, shiftKey: false })
  assert.equal(menu.hidden, true)
  assert.equal(restored, true)
  assert.equal(trigger.focused, true, 'Escape 后焦点回到菜单触发按钮')

  let outsideRestore = null
  const outside = loadFunction('skStoryDownloadOutsideClick', {
    skDlStory: trigger,
    skDlStoryMenu: menu,
    skCloseStoryDownloadMenu(value) { outsideRestore = value },
  })
  menu.hidden = false
  outside({ target: { closest: () => null } })
  assert.equal(outsideRestore, false, '外点关闭不抢回焦点')

  let focusoutRestore = null
  const focusout = loadFunction('skStoryDownloadFocusOut', {
    skDlStoryMenu: menu,
    skCloseStoryDownloadMenu(value) { focusoutRestore = value },
  })
  focusout({ relatedTarget: { outside: true } })
  assert.equal(focusoutRestore, false, 'Tab 离开菜单后关闭且不还原到触发按钮')
})

test('详情的仅 R18 下载按 R18 集裁剪场景与语音素材', async () => {
  const chapter = {
    chapterAsset: '1067002',
    assets: { bg: ['bg_shared'], cutin: ['cutin_shared'], still: ['still_shared'], voice: ['v_all'], bgvoice: ['b_all'] },
    episodes: [
      { scenarioNo: '第2話', label: '2', r18: false, playable: true },
      { scenarioNo: '第1話', label: '1', r18: false, playable: true },
      { scenarioNo: '第♥話', label: '♥1', r18: true, playable: false },
      { scenarioNo: '第♥話', label: '♥2', r18: true, playable: true },
    ],
  }
  const char = {
    id: '1067002',
    name: '测试角色',
    storyChapter: chapter,
    storyEpisodes: [chapter.episodes[1], chapter.episodes[0], chapter.episodes[3], chapter.episodes[2]],
  }
  const scopedAssets = { bg: ['bg_r18'], cutin: ['cutin_shared'], voice: ['v_r18'], bgvoice: ['b_r18'] }
  const started = []
  const download = loadFunction('skDownloadCharacterStory', {
    Promise,
    SK_DL_GAME: 'tskx',
    skDetailChar: char,
    skCharHasR18: () => true,
    charaStoryPayload: downloadApi.charaStoryPayload,
    skChapterEpisodeIndex: (value, episode) => chapter.episodes.indexOf(episode),
    skEpisodeStoryItems: () => Promise.resolve([{ asset: '1067002', assets: scopedAssets }]),
    skStoryAssetsFromItems: (items) => items[0].assets,
    skStartDownload(payload, label) { started.push({ payload, label }); return Promise.resolve() },
    toast: assert.fail,
  })

  await download('r18')

  assert.deepEqual(JSON.parse(JSON.stringify(started[0])), {
    payload: downloadApi.charaStoryPayload('tskx', '1067002', scopedAssets),
    label: '仅 R18 · 测试角色',
  }, 'R18 共用整章包，但场景与语音只带选中 R18 集')

  started.length = 0
  await download('story')
  assert.deepEqual(JSON.parse(JSON.stringify(started[0].payload)), downloadApi.charaStoryPayload(
    'tskx', '1067002', chapter.assets,
  ), '整章选项提交完整的章节素材范围')
})

test('详情的仅 R18 在章节程序未就绪时回退为整章下载', async () => {
  const started = []
  const toasts = []
  const char = {
    name: 'Alice',
    storyChapter: { chapterAsset: '1001001', assets: { bg: ['bg_1'] } },
    storyEpisodes: [{ r18: true, chapterAsset: '1001001' }],
  }
  const download = loadFunction('skDownloadCharacterStory', {
    SK_DL_GAME: 'tskx',
    skDetailChar: char,
    skCharHasR18: () => true,
    skChapterEpisodeIndex: () => 0,
    skEpisodeStoryItems: () => Promise.reject(new Error('这一章还没有编译好的剧本程序')),
    charaStoryPayload: (game, asset, assets) => ({ game, asset, assets }),
    skStartDownload: (payload, label) => {
      started.push({ payload, label })
      return Promise.resolve()
    },
    toast: (message) => { toasts.push(message) },
  })

  await download('r18')

  assert.equal(started.length, 1, '程序缺失时只提交一次整章任务')
  assert.deepEqual(JSON.parse(JSON.stringify(started[0].payload)), {
    game: 'tskx',
    asset: '1001001',
    assets: { bg: ['bg_1'] },
  })
  assert.match(started[0].label, /剧情整章/u)
  assert.match(toasts[0], /整章|章节程序/u)
})

test('已入库的立绘、动画、语音与剧情不再提供重复下载', () => {
  const control = () => ({
    disabled: false,
    title: '',
    attrs: {},
    setAttribute(key, value) { this.attrs[key] = value },
  })
  const elements = {
    '#skDlSprites': control(),
    '#skDlAnimation': control(),
    '#skDlVoice': control(),
    '#skDlStory': control(),
    '#skDlStoryAll': control(),
    '#skDlStoryR18': control(),
  }
  const sync = (char, overrides = {}) => loadFunction('skSyncDetailDownloads', {
    $: (selector) => elements[selector],
    SK_STORY_LOAD_STATE: 'loaded',
    skUnitResourceState: (unit, kind) => overrides[kind] || 'missing',
    skChapterDownloadState: () => overrides.story || 'missing',
    skCharHasR18: (unit) => Array.isArray(unit.storyEpisodes) && unit.storyEpisodes.some((episode) => episode.r18 && episode.playable === true),
  })(char)

  const downloaded = { storyEpisodes: [{ r18: true, playable: true }], storyChapter: { chapterAsset: '1069001' } }
  sync(downloaded, { portrait: 'ready', animation: 'ready', voice: 'ready', story: 'ready' })
  for (const [selector, title] of [
    ['#skDlSprites', '该角色立绘已下载'],
    ['#skDlAnimation', '该角色动画已下载'],
    ['#skDlVoice', '该角色语音已下载'],
    ['#skDlStory', '该角色剧情已下载'],
  ]) {
    assert.equal(elements[selector].disabled, true, `${selector} 已入库时禁用`)
    assert.equal(elements[selector].title, title)
  }
  assert.equal(elements['#skDlStoryAll'].disabled, true, '整章已下载时禁用整章剧情选项')
  assert.equal(elements['#skDlStoryR18'].disabled, true, '整章已下载时禁用仅 R18 选项')

  sync(downloaded, { portrait: 'missing', animation: 'missing', voice: 'missing', story: 'missing' })
  assert.equal(elements['#skDlSprites'].disabled, false, '立绘缺文件时保留下载')
  assert.equal(elements['#skDlAnimation'].disabled, false, '动画缺文件时保留下载')
  assert.equal(elements['#skDlVoice'].disabled, false, '语音缺文件时保留下载')
  assert.equal(elements['#skDlStory'].disabled, false, '剧情缺文件时保留下载')
  assert.equal(elements['#skDlStoryAll'].disabled, false, '剧情缺文件时开放整章选项')
  assert.equal(elements['#skDlStoryR18'].disabled, false, '存在可播放 R18 話时开放仅 R18 选项')

  sync(downloaded, { animation: 'none' })
  assert.equal(elements['#skDlAnimation'].disabled, true, '这一代没有动画时不必下载')
  assert.equal(elements['#skDlAnimation'].title, '该角色没有动画资源')

  sync(downloaded, { voice: 'none' })
  assert.equal(elements['#skDlVoice'].disabled, true, '这一代没有语音时不必下载')
  assert.equal(elements['#skDlVoice'].title, '该角色没有语音资源')

  sync({ storyEpisodes: [], storyChapter: null }, {})
  assert.equal(elements['#skDlStory'].disabled, true, '没有剧情章节时禁用')
  assert.equal(elements['#skDlStory'].title, '该角色没有剧情章节')
  assert.equal(elements['#skDlStoryAll'].disabled, true)
  assert.equal(elements['#skDlStoryR18'].disabled, true)

  sync({ storyEpisodes: [], storyChapter: { chapterAsset: '1069003' } }, {})
  assert.equal(elements['#skDlStory'].disabled, false, '有章包但还没编译时仍可下载')
  assert.equal(elements['#skDlStory'].title, '下载该角色的剧情整章包')
  assert.equal(elements['#skDlStoryR18'].disabled, true, '没有可播放 R18 話时禁用仅 R18')
})

test('角色剧情菜单明确区分整章剧情与仅 R18', () => {
  assert.match(HTML, /id="skDlStoryAll"[\s\S]*?>整章剧情<\/button>/u)
  assert.match(HTML, /id="skDlStoryR18"[\s\S]*?>仅 R18<\/button>/u)
  assert.doesNotMatch(HTML, /id="skStoryHint"/u, '详情页不再重复整章包说明')
})

test('设置面板输入具有可访问名称、说明和稳定字段名', () => {
  assert.match(HTML, /<strong id="skSetPortLabel">监听端口<\/strong>/u)
  assert.match(HTML, /<span id="skSetPortHelp">[^<]+<\/span>[\s\S]*?<input\b(?=[^>]*\bid="skSetPort")(?=[^>]*\bname="port")(?=[^>]*\btype="number")(?=[^>]*\baria-labelledby="skSetPortLabel")(?=[^>]*\baria-describedby="skSetPortHelp")(?=[^>]*\bautocomplete="off")[^>]*>/u)
  assert.match(HTML, /<strong id="skSetLanLabel">局域网访问<\/strong>/u)
  assert.match(HTML, /<span id="skSetLanHelp">[^<]+<\/span>[\s\S]*?<input\b(?=[^>]*\bid="skSetLan")(?=[^>]*\bname="lanEnabled")(?=[^>]*\btype="checkbox")(?=[^>]*\bautocomplete="off")(?=[^>]*\baria-labelledby="skSetLanLabel")(?=[^>]*\baria-describedby="skSetLanHelp")[^>]*>/u)
  assert.match(HTML, /<strong id="skSetLanAddrLabel">绑定地址<\/strong>/u)
  assert.match(HTML, /<span id="skSetLanAddrHelp">[^<]+<\/span>[\s\S]*?<input\b(?=[^>]*\bid="skSetLanAddr")(?=[^>]*\bname="lanAddress")(?=[^>]*\btype="text")(?=[^>]*\bplaceholder="示例：0\.0\.0\.0…")(?=[^>]*\baria-labelledby="skSetLanAddrLabel")(?=[^>]*\baria-describedby="skSetLanAddrHelp")(?=[^>]*\bautocomplete="off")[^>]*>/u)
})

test('任务面板不再提供跨版本采集入口', () => {
  assert.doesNotMatch(HTML, /skTaskAllowVersion|allowCrossVersion|允许跨版本采集/u)
})

test('手机剧情播放器在窄屏横向拉伸', () => {
  const mobileBlocks = [...CSS.matchAll(/@media \(max-width: 760px\)\s*\{/gu)].map(({ index }) => {
    const open = CSS.indexOf('{', index)
    let depth = 1
    for (let cursor = open + 1; cursor < CSS.length; cursor += 1) {
      if (CSS[cursor] === '{') depth += 1
      if (CSS[cursor] === '}' && --depth === 0) return CSS.slice(open + 1, cursor)
    }
    return ''
  })
  const playerRule = mobileBlocks.map((block) => block.match(/\.sk-inline-player\s*\{([^}]*)\}/u)?.[1])
    .find(Boolean) || ''

  assert.match(playerRule, /width:\s*100%/u)
  assert.match(playerRule, /align-self:\s*stretch/u)
  assert.match(CSS, /\.sk-inline-player \.sk-stage\s*\{[^}]*aspect-ratio:\s*16\s*\/\s*9/u)
})

test('HTML 初始 theme-color 与浅色页面背景一致', () => {
  const themeColor = HTML.match(/<meta name="theme-color" content="([^"]+)"/u)?.[1]

  assert.equal(themeColor, '#f2ebdf')
})

test('主题启动脚本按页面背景设置浏览器主题色', () => {
  function runThemeBootstrap(savedTheme) {
    let themeColor = ''
    const meta = {
      setAttribute(name, value) {
        if (name === 'content') themeColor = value
      }
    }
    const document = {
      documentElement: { setAttribute() {} },
      querySelector(selector) {
        return selector === 'meta[name="theme-color"]' ? meta : null
      }
    }
    const localStorage = {
      getItem(key) {
        return key === 'sk-theme' ? savedTheme : null
      }
    }

    runInNewContext(THEME_JS, { document, localStorage })
    return themeColor
  }

  assert.equal(runThemeBootstrap(null), '#f2ebdf')
  assert.equal(runThemeBootstrap('dark'), '#17152a')
})

test('动态主题切换按页面背景更新浏览器主题色', () => {
  function applyTheme(theme) {
    let themeColor = ''
    const meta = {
      setAttribute(name, value) {
        if (name === 'content') themeColor = value
      }
    }
    const updateTheme = loadFunction('applyTheme', {
      root: { classList: { add() {}, remove() {} }, setAttribute() {} },
      themeBtn: { setAttribute() {} },
      SK_THEME_KEY: 'sk-theme',
      themeTimer: null,
      writeStore() {},
      document: {
        querySelector(selector) {
          return selector === 'meta[name="theme-color"]' ? meta : null
        }
      },
      window: { clearTimeout() {}, setTimeout() { return 1 } }
    })

    updateTheme(theme)
    return themeColor
  }

  assert.equal(applyTheme('light'), '#f2ebdf')
  assert.equal(applyTheme('dark'), '#17152a')
})

test('角色目录按服装展开，收藏、搜索与编号升降序作用于单套服装', () => {
  const units = [
    { id: '1001002', characterId: '1001', name: '星野', unitName: '礼服' },
    { id: '1001001', characterId: '1001', name: '星野', unitName: '制服' },
    { id: '1002001', characterId: '1002', name: '月見', unitName: '初始服' },
    { id: '1003001', name: '无角色编号', unitName: '单套服装' },
  ]
  const buildGroups = loadFunction('skBuildCharacterGroups', {
    SK_CHARS: units,
    skIsRosterEligible: () => true,
  })
  const groups = JSON.parse(JSON.stringify(buildGroups()))

  // 详情页与服装切换仍按 characterId 聚合；列表本身按单位出卡。
  assert.deepEqual(groups.map((group) => [group.key, group.units.map((unit) => unit.id)]), [
    ['character:1001', ['1001001', '1001002']],
    ['character:1002', ['1002001']],
    ['unit:1003001', ['1003001']],
  ])
  assert.match(HTML, /<h1 id="skCharsTitle">角色<\/h1>/u)
  assert.doesNotMatch(HTML, /id="skCharsNote"|id="skImportBtn"/u, '角色页头不再挂统计文案，导入统一走更新坞')
  assert.match(HTML, /id="skGrid" role="list" aria-label="按服装列出的角色档案"/u)
  assert.doesNotMatch(HTML, /skMoreBtn|skMoreWrap|加载更多/u)
  assert.match(JS, /SK_CHARACTER_GROUPS = skBuildCharacterGroups\(\)/u)
  assert.match(functionSource('skBuildCharsFromBook'), /\.\.\.skUnitRosterFields\(unit\)/u, '保留图鉴显式资源状态字段')
  assert.doesNotMatch(functionSource('skFilteredList'), /!char\.unitName|char\.unitName\s*\|\|\s*false/u, '没有服装名的占位单位仍可出现在角色目录')
  assert.match(functionSource('skFilteredList'), /skRosterChars\(\)\.filter/u)
  assert.match(functionSource('skRosterChars'), /skIsRosterEligible/u)
  assert.match(CSS, /\.sk-grid\s*\{[^}]*grid-template-columns:\s*repeat\(auto-fill,\s*minmax\(146px,\s*1fr\)\)/u)
  assert.match(CSS, /@media \(max-width: 760px\)[\s\S]*?\.sk-grid\s*\{[^}]*repeat\(3,\s*minmax\(0,\s*1fr\)\)/u)
  assert.match(functionSource('skBuildResourceRail'), /rail\.id = "skResourceRail-" \+ char\.id/u)
  assert.match(functionSource('skBuildCard'), /setAttribute\("aria-describedby", "skResourceRail-" \+ char\.id\)/u)
  assert.match(functionSource('skBuildCard'), /sk-card-img/u)
  assert.doesNotMatch(functionSource('skBuildCard'), /sk-card-spine|mountSpine/u, '总览卡不使用 Spine，避免 WebGL 上下文超限')
  assert.doesNotMatch(functionSource('skRenderCharacters'), /skMountVisibleCardPortraits|skCardSpines/u)
  assert.match(functionSource('skBuildCard'), /fav\.setAttribute\("aria-label",/u)

  const visibleUnits = () => loadFunction('skRosterChars', {
    SK_CHARS: units,
    skIsRosterEligible: () => true,
  })()
  const favorites = new Set(['1001002'])
  const filterUnits = loadFunction('skFilteredList', {
    SK_CHARS: units,
    skRosterChars: visibleUnits,
    skFavSet: favorites,
    skState: { q: '', favOnly: true, sortDir: 'asc' },
  })
  assert.deepEqual(JSON.parse(JSON.stringify(filterUnits().map((unit) => unit.id))), ['1001002'])

  const descending = loadFunction('skFilteredList', {
    SK_CHARS: units,
    skRosterChars: visibleUnits,
    skFavSet: new Set(),
    skState: { q: '', favOnly: false, sortDir: 'desc' },
  })
  assert.deepEqual(JSON.parse(JSON.stringify(descending().map((unit) => unit.id))), [
    '1003001', '1002001', '1001002', '1001001',
  ])

  assert.match(HTML, /id="skSortDir"[^>]*aria-label="当前按编号升序，点击切换为降序"/u)
  assert.match(HTML, /<span class="sort-dir-key">编号<\/span>/u)
  assert.match(HTML, /<span id="skSortDirLabel">升序<\/span>/u)
  assert.doesNotMatch(HTML, /id="skSortBtn"|id="skSortMenu"|sort-opt|sort-menu|收藏优先/u,
    '排序只保留编号升降序')
  assert.doesNotMatch(HTML, /data-value="release"|按上架时间|排序方式：实装/u, '不再提供实装或上架时间排序')
  assert.doesNotMatch(HTML, /data-value="birthday"|生日月份/u, '生日月份排序已移除')
  assert.doesNotMatch(JS, /releaseDate|skReleaseCompare|official-release-dates|上架时间/u,
    '页面不读取或展示实装日期')

  const control = () => ({
    textContent: '',
    attrs: {},
    setAttribute(key, value) { this.attrs[key] = value },
  })
  const dirBtn = control()
  const dirLabel = control()
  const state = { sortDir: 'asc' }
  const syncSortUi = loadFunction('skSyncSortUi', {
    skState: state,
    skSortDirBtn: dirBtn,
    skSortDirLabel: dirLabel,
  })
  syncSortUi()
  assert.equal(dirLabel.textContent, '升序')
  assert.equal(dirBtn.attrs['data-dir'], 'asc')
  assert.match(dirBtn.attrs['aria-label'], /当前按编号升序，点击切换为降序/u)

  state.sortDir = 'desc'
  syncSortUi()
  assert.equal(dirLabel.textContent, '降序')
  assert.equal(dirBtn.attrs['data-dir'], 'desc')
  assert.match(dirBtn.attrs['aria-label'], /当前按编号降序，点击切换为升序/u)

  const calls = []
  const toggleSortDir = loadFunction('skToggleSortDir', {
    skState: state,
    skSyncSortUi: () => calls.push('sync'),
    skRenderCharacters: () => calls.push('render'),
  })
  toggleSortDir()
  assert.equal(state.sortDir, 'asc')
  assert.deepEqual(calls, ['sync', 'render'])
})

test('官方单位覆盖优先决定角色资格，并严格校验完整 ID 名单', () => {
  const parseIds = loadFunction('skParseOfficialUnitIds', { Set, Object })
  assert.match(functionSource('skBoot'), /SK_OFFICIAL_UNIT_IDS = skParseOfficialUnitIds\(SK_BOOK\)/u,
    '启动时从当前 book 的 source.officialUnitIds 建立资格索引')
  assert.deepEqual(Array.from(parseIds({ source: { officialUnitIds: ['1001001', '1001002'] } })), ['1001001', '1001002'])
  const emptyOfficialIds = parseIds({ source: { officialUnitIds: [] } })
  assert.deepEqual(Array.from(emptyOfficialIds), [], '完整空名单有效且不触发旧库回退')
  assert.equal(parseIds({ source: {} }), null, '旧 book 缺字段时返回兼容回退状态')
  for (const officialUnitIds of [
    ['1001001', '1001001'],
    ['01001001'],
    ['0'],
    ['-1'],
    ['1.2'],
    [1001001],
    null,
  ]) {
    assert.throws(() => parseIds({ source: { officialUnitIds } }), /官方单位资格名单格式错误/u,
      `拒绝无效覆盖 ${JSON.stringify(officialUnitIds)}`)
  }

  const isUnimplemented = loadFunction('skIsUnimplemented', { SK_GENERATION: 'g0083' })
  const eligible = loadFunction('skIsRosterEligible', {
    SK_OFFICIAL_UNIT_IDS: new Set(['1001001', '600102']),
    skIsUnimplemented: isUnimplemented,
  })
  assert.equal(eligible({ id: '1001001', numericId: 1001001, implementationStatus: 'not_in_catalog' }), true,
    '完整官方名单优先于旧兼容字段')
  assert.equal(eligible({ id: '1001002', numericId: 1001002 }), false, '名单外单位不具备角色资格')
  assert.equal(eligible({ id: '600102', numericId: 600102 }), true, '完整名单包含时不再套用旧库排除表')
  assert.equal(loadFunction('skIsRosterEligible', {
    SK_OFFICIAL_UNIT_IDS: emptyOfficialIds,
    skIsUnimplemented: isUnimplemented,
  })({ id: '1001001' }), false, '空覆盖排除全部本地单位，即使旧规则原本允许')

  const invalidCoverage = loadFunction('skIsRosterEligible', {
    SK_OFFICIAL_UNIT_IDS: null,
    skIsUnimplemented: isUnimplemented,
  })
  assert.equal(invalidCoverage({ id: '1001001' }), true, '无有效覆盖时回到旧 book 兼容规则')
  assert.equal(invalidCoverage({ id: '1001001', implementationStatus: 'not_in_catalog' }), false,
    '旧 book 显式 not_in_catalog 状态仍排除单位')
  for (const id of ['600102', '1004002', '1020003']) {
    assert.equal(invalidCoverage({ id }), false, `${id} 保留 g0083 精确回退`)
  }
  const newerGeneration = loadFunction('skIsRosterEligible', {
    SK_OFFICIAL_UNIT_IDS: null,
    skIsUnimplemented: loadFunction('skIsUnimplemented', { SK_GENERATION: 'g0084' }),
  })
  assert.equal(newerGeneration({ id: '600102' }), true, 'g0083 兼容名单不扩展到新代际')
})

test('旧名册标记保留到 Viewer，有无完整官方名单都不把旧行计入角色与服装', () => {
  const mapRosterFields = loadFunction('skUnitRosterFields')
  const rawUnits = [
    { id: '1001001', numericId: 1001001, characterId: '1001', name: '角色甲' },
    { id: '1001002', numericId: 1001002, characterId: '1001', name: '旧服装', _roster_discovered: true },
    { id: '1002001', numericId: 1002001, characterId: '1002', name: '旧角色', _roster_discovered: true },
  ]
  const chars = rawUnits.map(({ _roster_discovered, ...unit }) => ({
    ...unit,
    ...mapRosterFields({ _roster_discovered }),
  }))
  const parseIds = loadFunction('skParseOfficialUnitIds')
  for (const source of [{}, { officialUnitIds: ['1001001', '1001002', '1002001'] }]) {
    const eligible = loadFunction('skIsRosterEligible', {
      SK_OFFICIAL_UNIT_IDS: parseIds({ source }),
      skIsUnimplemented: loadFunction('skIsUnimplemented', { SK_GENERATION: 'g0084' }),
    })
    const roster = loadFunction('skRosterChars', { SK_CHARS: chars, skIsRosterEligible: eligible })
    const groups = loadFunction('skBuildCharacterGroups', { SK_CHARS: chars, skIsRosterEligible: eligible })
    const summary = loadFunction('skRosterSummary', {
      skRosterChars: roster,
      skBuildCharacterGroups: groups,
      skUnitResourceState: () => 'none',
    })

    assert.deepEqual(roster().map((unit) => unit.id), ['1001001'])
    assert.deepEqual(Array.from(groups(), ({ units }) => Array.from(units, (unit) => unit.id)), [['1001001']])
    assert.deepEqual({ ...summary() }, { groups: 1, outfits: 1, downloaded: 1, missing: 0 })
    assert.equal(eligible({ id: '1002001' }), true, '官方重建后未标记的同一 ID 可展示')
  }
  assert.equal(chars.length, 3, '展示过滤不删除底层记录')
  assert.equal(chars[1]._roster_discovered, true)
  assert.deepEqual({ ...mapRosterFields({ implementationStatus: 'not_in_catalog' }) }, { implementationStatus: 'not_in_catalog' })
  assert.match(functionSource('skBuildCharsFromBook'), /\.\.\.skUnitRosterFields\(unit\)/u)
})

test('旧 book 的显式未收录状态与精确代际兼容表统一排除所有角色入口', () => {
  const isUnimplemented = loadFunction('skIsUnimplemented', { SK_GENERATION: 'g0083' })
  const eligible = loadFunction('skIsRosterEligible', {
    SK_OFFICIAL_UNIT_IDS: null,
    skIsUnimplemented: isUnimplemented,
  })
  const allUnits = [
    { id: '1001001', numericId: 1001001, characterId: '1001', name: '星野', unitName: '制服' },
    { id: '1001002', numericId: 1001002, characterId: '1001', name: '星野', unitName: '礼服' },
    { id: '1002001', numericId: 1002001, characterId: '1002', name: '月見', unitName: '初始服' },
    { id: '600102', numericId: 600102, characterId: '6', name: '旧社区单位', implementationStatus: 'not_in_catalog' },
    { id: '1004002', numericId: 1004002, characterId: '4', name: '旧名单单位' },
    { id: '1020003', numericId: 1020003, characterId: '20', name: '旧名单单位二' },
  ]
  const rosterChars = loadFunction('skRosterChars', { SK_CHARS: allUnits, skIsRosterEligible: eligible })
  const roster = rosterChars()
  assert.deepEqual(roster.map((unit) => unit.id), ['1001001', '1001002', '1002001'])
  assert.strictEqual(allUnits[3].id, '600102', '过滤不修改底层单位表')

  const buildGroups = loadFunction('skBuildCharacterGroups', { SK_CHARS: allUnits, skIsRosterEligible: eligible })
  const groups = buildGroups()
  assert.deepEqual(JSON.parse(JSON.stringify(groups.map((group) => group.units.map((unit) => unit.id)))), [
    ['1001001', '1001002'], ['1002001'],
  ], '角色切换和详情服装组不含社区名单外单位')

  const summary = loadFunction('skRosterSummary', {
    skRosterChars: rosterChars,
    skBuildCharacterGroups: buildGroups,
    skUnitResourceState: () => 'none',
  })()
  assert.deepEqual(JSON.parse(JSON.stringify(summary)), { groups: 2, outfits: 3, downloaded: 3, missing: 0 })

  const filtered = loadFunction('skFilteredList', {
    skRosterChars: rosterChars,
    skFavSet: new Set(),
    skState: { q: '600102', favOnly: false, sortDir: 'asc', download: 'all' },
  })
  assert.deepEqual(filtered().map((unit) => unit.id), [], '按隐藏单位编号搜索也不出现在总览')
  assert.equal(loadFunction('skFavoriteCount', {
    skRosterChars: rosterChars,
    skFavSet: new Set(['600102']),
  })(), 0, '收藏统计不计入隐藏单位')

  assert.deepEqual(loadFunction('skBatchVisibleChars', {
    skBatchSource: allUnits,
    skBatchQuery: '',
    skIsRosterEligible: eligible,
  })().map((unit) => unit.id), ['1001001', '1001002', '1002001'], '批量候选重复应用资格校验')
  assert.deepEqual(loadFunction('skBatchVisibleChars', {
    skBatchSource: allUnits,
    skBatchQuery: '600102',
    skIsRosterEligible: eligible,
  })(), [], '批量搜索不能返回名册外单位')
  assert.deepEqual(JSON.parse(JSON.stringify(loadFunction('skBatchCharacterGroups', {
    skIsRosterEligible: eligible,
  })(allUnits).map((group) => group.units.map((unit) => unit.id)))), [
    ['1001001', '1001002'], ['1002001'],
  ], '批量角色分组也只包含合格单位')
  assert.match(functionSource('skOpenBatchSheet'), /skBatchSource = skRosterChars\(\)/u)
  assert.equal(loadFunction('skBatchCanPick', {
    skIsRosterEligible: eligible,
    skUnitResourceState: () => 'missing',
  })({ id: '600102', voiceTracks: [{ id: 'v1' }] }, 'voice'), false, '直接调用批量能力检查也拒绝名册外单位')

  const restored = loadFunction('skLoadBatchPicks', {
    SK_CHARS: allUnits,
    skRosterChars: rosterChars,
    readStore: () => JSON.stringify({ '600102': { voice: true }, '1001001': { voice: true } }),
    SK_BATCH_KEY: 'batch',
    normalizeBatchPick: (pick) => ({ voice: Boolean(pick.voice) }),
    skCharHasR18: () => false,
    skCharHasAnimation: () => true,
  })()
  assert.deepEqual(JSON.parse(JSON.stringify(restored)), { '1001001': { voice: true } }, '旧批量存档丢弃不具资格的单位')

  const redirects = []
  const renderRoute = loadFunction('skRenderRoute', {
    skPlayerEl: null,
    SK_BOOK: {},
    skAudio: null,
    skCloseCharSwitch() {},
    skPrevRoute: null,
    SK_BY_ID: { '600102': allUnits[3] },
    skIsRosterEligible: eligible,
    skEnsureStoryDoc() {},
    window: { location: { replace: (hash) => redirects.push(hash) } },
    $$: () => [],
  })
  renderRoute({ module: 'characters', id: '600102', view: 'story' })
  assert.deepEqual(redirects, ['#/characters'], '直接详情路由也拒绝名册外单位')

  const location = { hash: '' }
  const navigate = loadFunction('skNavigateDetailUnit', {
    skDetailView: 'story',
    SK_BY_ID: Object.fromEntries(allUnits.map((unit) => [unit.id, unit])),
    skIsRosterEligible: eligible,
    window: { location },
  })
  navigate('600102')
  assert.equal(location.hash, '', '角色切换导航不能打开名册外单位')
  navigate('1002001')
  assert.equal(location.hash, '#/characters/1002001/story', '合格角色继续保留当前详情视图')
})

test('角色名展示去掉称号后缀,搜索与 aria 保留原名且缺名回退', () => {
  const catalogName = loadFunction('skCatalogUnitName')
  const visibleName = loadFunction('skVisibleName')
  const rawName = catalogName({
    unitId: 1061002,
    characterName: '',
    fullName: '魔女を狩る魔女マリオン《称号》',
  })
  assert.equal(rawName, '魔女を狩る魔女マリオン《称号》')
  assert.equal(visibleName(rawName), '魔女を狩る魔女マリオン')
  assert.equal(catalogName({ unitId: 1061002, characterName: '', fullName: '' }), '新单位 1061002')
  assert.equal(visibleName(''), '')

  const card = functionSource('skBuildCard')
  assert.match(card, /name\.textContent = skVisibleName\(char\.name\)/u)
  assert.match(card, /setAttribute\("aria-label", cardLabel\)/u)
  assert.match(functionSource('skFilteredList'), /char\.fullName/u)
  assert.match(functionSource('skRenderBatchUnitRow'), /skVisibleName\(char\.unitName\)/u)
  assert.match(functionSource('skBuildCard'), /var cardLabel = char\.name/u, '卡片 aria 使用未裁剪原名')
  assert.match(functionSource('skRenderBatchUnitRow'), /skJoinText\(\[char\.name, char\.unitName, char\.id\]/u)
  assert.match(JS, /document\.title = skVisibleName\(char\.name\)/u)
  assert.doesNotMatch(JS, /characterName \|\| "undefined"/u)
})

test('缺少图鉴头像时保留编号并单独报告立绘，未实装卡片标明官方资源缺失', () => {
  const createNode = (tag) => ({
    tag,
    children: [],
    dataset: {},
    attributes: {},
    className: '',
    innerHTML: '',
    textContent: '',
    appendChild(child) { this.children.push(child); return child },
    setAttribute(name, value) { this.attributes[name] = value },
    addEventListener() {},
  })
  const makeBuildCard = (generation) => loadFunction('skBuildCard', {
      document: { createElement: createNode },
      $: () => null,
      escapeHtml: (value) => String(value),
      skVisibleName: (value) => value || '',
      skBuildResourceRail: () => createNode('div'),
      skFavSet: new Set(),
      SK_STAR_SVG: '',
      skIsUnimplemented: loadFunction('skIsUnimplemented', { SK_GENERATION: generation }),
    })
  const buildCard = makeBuildCard('g0083')
  const avatarless = {
    id: '1002003', name: '头像缺失角色', unitName: '制服', motif: 0,
    iconUrl: '', portrait: { variant: 'm1' }, _roster_discovered: true,
  }
  const card = buildCard(avatarless)
  const portrait = card.children[0].children[0]
  assert.match(portrait.innerHTML, /class="sk-pid"[^>]*>1002003/u)
  assert.doesNotMatch(portrait.innerHTML, /sk-card-img/u, '不借用其他单位头像')
  assert.match(portrait.innerHTML, /图鉴头像未入库/u)
  assert.doesNotMatch(portrait.innerHTML, /头像与立绘均未入库/u)
  assert.equal(portrait.children.some((node) => node.className === 'sk-ptag'), false, '1002003 不能仅凭 _roster_discovered 显示未实装')
  assert.equal(loadFunction('skResourceStatusText', {
    skUnitResourceState: loadFunction('skUnitResourceState', { skAvailabilityUnit: () => null }),
  })(avatarless, 'portrait').label, '已入库', '立绘资源轨独立显示实际状态')

  const markerFor = (unit, render = buildCard) => {
    const rendered = render({
      name: '名册单位', unitName: '社区称号', motif: 0, iconUrl: '', portrait: null,
      ...unit,
    })
    return rendered.children[0].children[0].children.find((node) => node.className === 'sk-ptag') || null
  }
  const implementationStatusFields = loadFunction('skUnitRosterFields')
  const legacyProjected = {
    id: '600102',
    ...implementationStatusFields({ unitId: 600102 }),
  }
  assert.equal(Object.prototype.hasOwnProperty.call(legacyProjected, 'implementationStatus'), false, '旧 unit 映射后继续保持字段缺省')
  assert.equal(markerFor(legacyProjected)?.textContent, '未实装', '旧 unit 映射后仍命中 g0083 精确回退')
  const explicitNullProjected = {
    id: '600102',
    ...implementationStatusFields({ unitId: 600102, implementationStatus: null }),
  }
  assert.equal(Object.prototype.hasOwnProperty.call(explicitNullProjected, 'implementationStatus'), true)
  assert.equal(markerFor(explicitNullProjected), null, '显式 null 经映射后抑制旧数据回退')

  for (const id of ['600102', '1004002', '1020003']) {
    assert.equal(markerFor({ id })?.textContent, '未实装', `${id} 的 g0083 无字段旧数据使用精确回退`)
    assert.equal(markerFor({ id, implementationStatus: 'not_in_catalog' })?.textContent, '未实装', `${id} 的新字段应显示标记`)
  }
  for (const id of ['1002003', '1003002']) {
    assert.equal(markerFor({ id, _roster_discovered: true }), null, `${id} 虽是名册发现项，但不可推断未实装`)
    assert.equal(markerFor({ id }), null, `${id} 不在旧数据兼容表中`)
    assert.equal(markerFor({ id, implementationStatus: null }), null, `${id} 的显式 null 不显示标记`)
    assert.equal(markerFor({ id, implementationStatus: 'not_in_catalog' })?.textContent, '未实装', `${id} 的显式未收录状态优先于已知资源证据`)
  }
  for (const implementationStatus of [null, 'implemented']) {
    assert.equal(markerFor({ id: '600102', implementationStatus }), null, `显式状态 ${implementationStatus} 优先于旧数据回退`)
  }
  assert.equal(markerFor({ id: '1001001', implementationStatus: 'not_in_catalog' })?.textContent, '未实装', '新字段不依赖旧代际回退表')
  assert.equal(markerFor({ id: '600102' }, makeBuildCard('g0084')), null, '旧字段回退不扩展到 g0084')
  assert.equal(markerFor({ id: '600102', implementationStatus: 'not_in_catalog' }, makeBuildCard('g0084'))?.textContent, '未实装')

  const legacy = buildCard({
    id: '600102', name: '名册单位', unitName: '社区称号', motif: 0,
    iconUrl: '', portrait: null,
  })
  const hit = legacy.children[0]
  const marker = hit.children[0].children.find((node) => node.className === 'sk-ptag')
  assert.ok(marker, 'g0083 旧 book 数据的精确兼容对象显示标记')
  assert.equal(marker.textContent, '未实装')
  assert.equal(marker.title, '当前官方客户端资源目录未收录')
  assert.equal(marker.attributes['aria-label'], '未实装，当前官方客户端资源目录未收录')
  assert.match(hit.attributes['aria-label'], /未实装.*当前官方客户端资源目录未收录/u)
  assert.equal(hit.title, '当前官方客户端资源目录未收录')
})

test('剧情目录搜索跨章节字段，分页严格按 8 条并夹取非法页码', () => {
  const chapters = [
    { id: 'chapter-1', label: '星落的夜晚', owner: '星野', episodes: [{ t: '序章', scenarioNo: 'S001' }] },
    { id: 'chapter-2', label: '月见的来信', owner: '月見', episodes: [{ t: '海边会面', scenarioNo: 'S002' }] },
    { id: 'chapter-3', label: '第三章', episodes: [{ t: '星野的约定', scenarioNo: 'S003' }] },
  ]
  const filter = loadFunction('skFilteredChapters', { skState: { chapterQ: '星野' } })
  assert.deepEqual(JSON.parse(JSON.stringify(filter(chapters).map((chapter) => chapter.id))), ['chapter-1', 'chapter-3'])
  assert.deepEqual(JSON.parse(JSON.stringify(loadFunction('skFilteredChapters', { skState: { chapterQ: '' } })(chapters))), chapters)

  const clampPage = loadFunction('skClampPage')
  const pageData = loadFunction('skStoryPageData', { skClampPage: clampPage, SK_STORY_PAGE_SIZE: 8 })
  const rows = Array.from({ length: 19 }, (_, index) => index + 1)
  const middle = JSON.parse(JSON.stringify(pageData(rows, 2, 8)))
  assert.deepEqual(middle, { items: [9, 10, 11, 12, 13, 14, 15, 16], page: 2, totalPages: 3, start: 8, end: 16, total: 19 })
  assert.equal(pageData(rows, 99, 8).page, 3)
  assert.equal(pageData(rows, 0, 8).page, 1)
  assert.deepEqual(JSON.parse(JSON.stringify(pageData([], 9, 8))), { items: [], page: 1, totalPages: 1, start: 0, end: 0, total: 0 })

  const state = { arc: 'main', part: 'p2', chapter: 'm1', episode: 0 }
  const currentPart = loadFunction('skCurrentPart', {
    skState: state,
    skPartsForArc: () => [
      { id: 'p1', chapters: [{ id: 'm1' }] },
      { id: 'p2', chapters: [{ id: 'm2' }] },
    ],
  })
  assert.equal(currentPart().id, 'p2')
  assert.equal(state.chapter, 'm2')
})

test('剧情搜索和页码写入 URL，同时保留导入与调试参数', () => {
  const read = loadFunction('skReadStoryUrlState', {
    URLSearchParams,
    window: { location: { search: '?import=1&debug=1&storyArc=event&storyPart=ev&storySearch=%E6%98%9F%E8%90%BD&storyPage=3' } },
  })
  assert.deepEqual(JSON.parse(JSON.stringify(read())), {
    query: '星落', page: 3, arc: 'event', part: 'ev',
  })

  const location = {
    href: 'https://example.test/tskx?import=1&debug=1&storyPage=8#/story',
    pathname: '/tskx',
    search: '?import=1&debug=1&storyPage=8',
    hash: '#/story',
  }
  const history = {
    state: { navigation: true },
    replaceState(state, _title, url) { this.lastState = state; this.lastUrl = url },
  }
  const write = loadFunction('skWriteStoryUrlState', {
    URL,
    skState: { arc: 'event', part: 'ev', chapterQ: '星落', chapterPage: 2 },
    window: { location, history },
  })
  write()
  const next = new URL(history.lastUrl, location.href)
  assert.deepEqual(Object.fromEntries(next.searchParams.entries()), {
    import: '1', debug: '1', storyPage: '2', storyArc: 'event', storySearch: '星落',
  })
  assert.equal(next.hash, '#/story')
  assert.equal(history.lastState, history.state)

  const mainLocation = {
    href: 'https://example.test/tskx?import=1&debug=1&storyArc=event&storyPart=ev#/story',
    pathname: '/tskx',
    search: '?import=1&debug=1&storyArc=event&storyPart=ev',
    hash: '#/story',
  }
  const mainHistory = { state: null, replaceState(_state, _title, url) { this.lastUrl = url } }
  loadFunction('skWriteStoryUrlState', {
    URL,
    skState: { arc: 'main', part: 'p2', chapterQ: '', chapterPage: 1 },
    window: { location: mainLocation, history: mainHistory },
  })()
  const mainNext = new URL(mainHistory.lastUrl, mainLocation.href)
  assert.equal(mainNext.searchParams.get('storyArc'), null)
  assert.equal(mainNext.searchParams.get('storyPart'), 'p2')
  assert.equal(mainNext.searchParams.get('storySearch'), null)
  assert.equal(mainNext.searchParams.get('storyPage'), null)
})

test('章节分页器可访问、边界禁用，并在单页时清空', () => {
  function createElement(tagName) {
    return {
      tagName,
      children: [],
      attributes: {},
      handlers: {},
      disabled: false,
      hidden: false,
      _text: '',
      set textContent(value) {
        this._text = String(value)
        if (this._text === '') this.children = []
      },
      get textContent() { return this._text },
      setAttribute(name, value) { this.attributes[name] = String(value) },
      appendChild(child) { this.children.push(child); return child },
      addEventListener(name, handler) { this.handlers[name] = handler },
    }
  }
  const render = loadFunction('skRenderChapterPagination', {
    document: { createElement },
    skPaginationSlots: () => [1, 'gap', 3, 4, 5, 'gap', 10]
  })
  const nav = createElement('nav')
  let selected = null
  render(nav, { page: 4, totalPages: 10 }, (page) => { selected = page })

  assert.equal(nav.hidden, false)
  assert.deepEqual(nav.children.map((button) => button.textContent), ['‹', '1', '…', '3', '4', '5', '…', '10', '›'])
  assert.equal(nav.children[4].attributes['aria-current'], 'page')
  assert.equal(nav.children[4].title, '第 4 页')
  nav.children.at(-1).handlers.click()
  assert.equal(selected, 5)

  render(nav, { page: 1, totalPages: 1 }, () => {})
  assert.equal(nav.hidden, true)
  assert.equal(nav.children.length, 0)
})

test('单套服装的资源状态区分未入库、无此资源、读取中与读取失败', () => {
  const unloadedVoiceStatus = loadFunction('skUnitResourceState', {
    SK_SPLIT: true,
    SK_BOOK_VOICES: null,
    skVoiceStatusError: false,
    skAvailabilityUnit: () => null,
    skChapterAssetGroups: loadChapterAssetGroups(),
    skStoryVoiceMissing: loadStoryVoiceMissing(),
  })
  assert.equal(unloadedVoiceStatus({ voiceTracks: [{ fileState: 'ready' }] }, 'voice'), 'pending')

  const unitStatus = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'loaded',
    SK_SPLIT: true,
    SK_BOOK_VOICES: {},
    skVoiceStatusError: false,
    skAvailabilityUnit: () => null,
    skChapterAssetGroups: loadChapterAssetGroups(),
    skStoryVoiceMissing: loadStoryVoiceMissing(),
  })
  const statusText = loadFunction('skResourceStatusText', { skUnitResourceState: unitStatus })

  assert.equal(unitStatus({ portrait: null }, 'portrait'), 'none')
  assert.equal(unitStatus({ portrait: { urls: {} } }, 'portrait'), 'ready')
  assert.equal(unitStatus({ gallery: {} }, 'animation'), 'none')
  assert.equal(unitStatus({ gallery: { bc: { urls: {} } } }, 'animation'), 'missing')
  assert.equal(unitStatus({ gallery: { bc: { urls: {} }, tf: [{}] } }, 'animation'), 'ready')
  assert.equal(unitStatus({ storyEpisodes: [], storyChapter: null }, 'story'), 'none')
  assert.equal(unitStatus({ storyEpisodes: [], storyChapter: {} }, 'story'), 'missing')
  assert.equal(unitStatus({ storyEpisodes: [{ playable: true }, { playable: false }], storyChapter: {} }, 'story'), 'partial')
  assert.equal(unitStatus({ voiceTracks: [] }, 'voice'), 'none')
  assert.equal(unitStatus({ voiceTracks: [{ fileState: 'pending' }] }, 'voice'), 'pending')
  assert.equal(unitStatus({ voiceTracks: [{ fileState: 'broken' }] }, 'voice'), 'missing')
  assert.deepEqual(JSON.parse(JSON.stringify(statusText({ voiceTracks: [
    { fileState: 'ready' }, { fileState: 'missing' },
  ] }, 'voice'))), { state: 'partial', label: '1/2' })
  assert.deepEqual(JSON.parse(JSON.stringify(statusText({ portrait: null }, 'portrait'))), {
    state: 'none', label: '无',
  })

  const failedVoiceStatus = loadFunction('skUnitResourceState', {
    SK_SPLIT: true,
    SK_BOOK_VOICES: null,
    skVoiceStatusError: true,
    skAvailabilityUnit: () => null,
    skChapterAssetGroups: loadChapterAssetGroups(),
    skStoryVoiceMissing: loadStoryVoiceMissing(),
  })
  assert.equal(failedVoiceStatus({ voiceTracks: [{ fileState: 'pending' }] }, 'voice'), 'unknown')

  const pendingStoryStatus = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'loading',
    skAvailabilityUnit: () => ({ story: true }),
  })
  const pendingStoryText = loadFunction('skResourceStatusText', { skUnitResourceState: pendingStoryStatus })
  assert.equal(pendingStoryStatus({ storyChapter: null, storyEpisodes: [] }, 'story'), 'pending')
  assert.deepEqual(JSON.parse(JSON.stringify(pendingStoryText({ storyChapter: null, storyEpisodes: [] }, 'story'))), {
    state: 'pending', label: '读取中…',
  }, '未读剧情目录时不误报未入库')
  const failedStoryStatus = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'error',
    skAvailabilityUnit: () => ({ story: true }),
  })
  assert.equal(failedStoryStatus({ storyChapter: null, storyEpisodes: [] }, 'story'), 'unknown')
})

test('角色详情在剧情目录未加载时显示中性状态且无剧情数据不抛错', () => {
  const nodes = {
    '#skStoryList': { textContent: '', children: [], appendChild(node) { this.children.push(node) } },
    '#skStoryListHint': { textContent: '', classList: { toggle() {} } },
    '#skStoryCount': { textContent: '' },
    '#skStoryKicker': { textContent: '' },
    '#skStoryNow': { textContent: '' },
    '#skStoryTime': { textContent: '' },
  }
  const render = loadFunction('skRenderDetailStory', {
    $: (selector) => nodes[selector],
    document: { createElement: (tagName) => ({ tagName, className: '', textContent: '' }) },
    SK_STORY_LOAD_STATE: 'loading',
    SK_STORY_LOAD_ERROR: '',
    skDetailStory: 0,
    skClearStoryCover() {},
    skClearStoryListCovers() {},
    skSelectStory(index) { assert.equal(index, -1) },
  })
  assert.doesNotThrow(() => render({ id: '1001001' }), '缺 storyChapter/storyEpisodes 仍可渲染详情')
  assert.equal(nodes['#skStoryCount'].textContent, '读取中')
  assert.equal(nodes['#skStoryList'].children[0].textContent, '剧情目录读取中…')
  assert.equal(nodes['#skStoryListHint'].textContent, '剧情目录读取中')
})

test('剧情目录请求并发复用，失败可由后续进入重试且成功只附加和构建一次', async () => {
  const deferred = () => {
    let resolve
    let reject
    const promise = new Promise((res, rej) => { resolve = res; reject = rej })
    return { promise, resolve, reject }
  }
  const first = deferred()
  const second = deferred()
  const requests = [first, second]
  let attachCount = 0
  let buildCount = 0
  let refreshCount = 0
  const globals = {
    SK_STORY_DOC: null,
    SK_STORY_LOAD_STATE: 'idle',
    SK_STORY_LOAD_ERROR: '',
    skStoryLoadPromise: null,
    Promise,
    Error,
    console,
    loadTskxStoryDoc() { return requests.shift().promise },
    skAttachCharacterStories() { attachCount += 1 },
    skBuildStoryDocs() { buildCount += 1 },
    skCurrentChapter: () => null,
    skPickInitialArc() {},
    skRefreshStoryViews() { refreshCount += 1 },
  }
  const ensure = loadFunction('skEnsureStoryDoc', globals)

  const pending = ensure()
  assert.strictEqual(ensure(), pending, '同一时刻复用唯一请求')
  assert.equal(requests.length, 1)
  first.reject(new Error('HTTP 503'))
  assert.equal(await pending, null)
  assert.equal(globals.SK_STORY_LOAD_STATE, 'error')
  assert.equal(globals.SK_STORY_LOAD_ERROR, 'HTTP 503')

  const retry = ensure()
  assert.equal(requests.length, 0, '失败后下一次进入可重新请求')
  second.resolve({ chapters: [] })
  assert.deepEqual(await retry, { chapters: [] })
  assert.equal(globals.SK_STORY_LOAD_STATE, 'loaded')
  assert.equal(attachCount, 1)
  assert.equal(buildCount, 1)
  assert.equal(refreshCount, 2)
  assert.strictEqual(await ensure(), globals.SK_STORY_DOC, '已加载后不再重复请求')
})

test('availability 让本机缺失的四类资源开放下载并创建幂等剧情占位章', async () => {
  const availability = {
    units: {
      '1014005': { sprite: true, cutin: true, anim: true, voice: true, story: true },
    },
  }
  const availabilityUnit = loadFunction('skAvailabilityUnit', { SK_AVAILABILITY: availability })
  const resourceState = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'loaded',
    SK_SPLIT: false,
    skVoiceStatusError: false,
    skAvailabilityUnit: availabilityUnit,
  })
  const unit = {
    id: '1014005',
    name: '新单位',
    portrait: null,
    gallery: {},
    voiceTracks: [],
    storyChapter: null,
    storyEpisodes: [],
  }

  assert.deepEqual(['portrait', 'animation', 'voice', 'story'].map((kind) => resourceState(unit, kind)), [
    'missing', 'missing', 'missing', 'missing',
  ])

  const groups = [{ units: [unit] }]
  const attach = loadFunction('skAttachCharacterStories', {
    SK_STORY_DOC: { chapters: [] },
    SK_CHARACTER_GROUPS: groups,
    skAvailabilityUnit: availabilityUnit,
    skEpisodeOrder: () => 0,
    skMapEpisode: (episode) => episode,
  })
  attach()
  const placeholder = unit.storyChapter
  attach()
  assert.strictEqual(unit.storyChapter, placeholder, '重复附加保持同一占位章')
  assert.deepEqual(JSON.parse(JSON.stringify(placeholder)), {
    chapterAsset: '1014005', characterId: '1014005', assets: {}, episodes: [],
  })
  assert.deepEqual(unit.storyEpisodes, [])

  const existingChapter = { chapterAsset: 'existing-1014005', assets: { bg: ['existing-bg'] }, episodes: [] }
  const existingUnit = { ...unit, storyChapter: existingChapter, storyEpisodes: [] }
  const attachExisting = loadFunction('skAttachCharacterStories', {
    SK_STORY_DOC: { chapters: [] },
    SK_CHARACTER_GROUPS: [{ units: [existingUnit] }],
    skAvailabilityUnit: availabilityUnit,
    skEpisodeOrder: () => 0,
    skMapEpisode: (episode) => episode,
  })
  attachExisting()
  assert.strictEqual(existingUnit.storyChapter, existingChapter, 'availability 不覆盖已有章节对象')

  const selectors = ['#skDlSprites', '#skDlAnimation', '#skDlVoice', '#skDlStory', '#skDlStoryAll', '#skDlStoryR18']
  const controls = Object.fromEntries(selectors.map((selector) => [selector, {
    disabled: false,
    attrs: {},
    setAttribute(name, value) { this.attrs[name] = value },
  }]))
  loadFunction('skSyncDetailDownloads', {
    $: (selector) => controls[selector],
    SK_STORY_LOAD_STATE: 'loaded',
    skUnitResourceState: resourceState,
    skChapterDownloadState: () => 'missing',
    skCharHasR18: loadFunction('skCharHasR18'),
  })(unit)
  for (const selector of ['#skDlSprites', '#skDlAnimation', '#skDlVoice', '#skDlStory', '#skDlStoryAll']) {
    assert.equal(controls[selector].disabled, false, `${selector} 可下载`)
  }
  assert.equal(controls['#skDlStoryR18'].disabled, true, '空占位章不开放仅 R18')

  const started = []
  await loadFunction('skDownloadCharacterStory', {
    Promise,
    SK_DL_GAME: 'tskx',
    skDetailChar: unit,
    charaStoryPayload: downloadApi.charaStoryPayload,
    skStartDownload(payload, label) { started.push({ payload, label }); return Promise.resolve() },
    toast: assert.fail,
  })('chapter')
  assert.deepEqual(JSON.parse(JSON.stringify(started[0])), {
    payload: downloadApi.charaStoryPayload('tskx', '1014005', {}),
    label: '剧情整章 · 新单位',
  }, '占位章只提交章节包与空素材表')

  const noAvailabilityUnit = loadFunction('skAvailabilityUnit', { SK_AVAILABILITY: null })
  const localState = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'loaded',
    SK_SPLIT: false,
    skVoiceStatusError: false,
    skAvailabilityUnit: noAvailabilityUnit,
    skChapterAssetGroups: loadChapterAssetGroups(),
    skStoryVoiceMissing: loadStoryVoiceMissing(),
  })
  const localOnly = { id: '1014005', portrait: null, gallery: {}, voiceTracks: [], storyChapter: null, storyEpisodes: [] }
  assert.deepEqual(['portrait', 'animation', 'voice', 'story'].map((kind) => localState(localOnly, kind)), [
    'none', 'none', 'none', 'none',
  ], '没有 availability 时四类仍遵从本机状态')
})

test('本机已有部分动画时保持 missing,齐全后才 ready,不被 availability 覆盖', () => {
  const availabilityUnit = loadFunction('skAvailabilityUnit', {
    SK_AVAILABILITY: {
      units: { '1014005': { sprite: true, cutin: true, anim: true, voice: true, story: true } },
    },
  })
  const resourceState = loadFunction('skUnitResourceState', {
    SK_STORY_LOAD_STATE: 'loaded',
    SK_SPLIT: false,
    skVoiceStatusError: false,
    skAvailabilityUnit: availabilityUnit,
  })

  assert.equal(resourceState({ id: '1014005', gallery: { bc: {} } }, 'animation'), 'missing')
  assert.equal(resourceState({ id: '1014005', gallery: { tf: [{}] } }, 'animation'), 'missing')
  assert.equal(resourceState({ id: '1014005', gallery: { bc: {}, tf: [{}] } }, 'animation'), 'ready')
  assert.equal(resourceState({ id: '1014005', voiceTracks: [{ fileState: 'missing' }] }, 'voice'), 'missing')
  assert.equal(resourceState({ id: '1014005', voiceTracks: [{ fileState: 'ready' }] }, 'voice'), 'ready')
})

test('角色剧情按单位归属，同角色不同服装各用各的章节', () => {
  const doc = {
    chapters: [
      {
        area: 'chara',
        characterId: '1004003',
        chapterAsset: '1004003',
        episodes: [{ scenarioNo: 'S1', playable: true }, { scenarioNo: 'S2', playable: true }],
      },
      {
        area: 'chara',
        characterId: '1004004',
        chapterAsset: '1004004',
        episodes: [{ scenarioNo: 'S3', playable: true }],
      },
    ],
  }
  const groups = [{
    key: 'character:4',
    name: 'アポロ',
    units: [
      { id: '1004003', storyChapter: null, storyEpisodes: [] },
      { id: '1004004', storyChapter: null, storyEpisodes: [] },
      { id: '1004005', storyChapter: null, storyEpisodes: [] },
    ],
  }]
  const attach = loadFunction('skAttachCharacterStories', {
    SK_STORY_DOC: doc,
    SK_CHARACTER_GROUPS: groups,
    skAvailabilityUnit: () => null,
    skEpisodeOrder: (episode) => Number(String(episode.scenarioNo || '').replace(/\D+/gu, '')) || 9999,
    skMapEpisode: (episode) => ({ ...episode, title: episode.scenarioNo }),
  })
  attach()

  assert.equal(groups[0].units[0].storyChapter.chapterAsset, '1004003')
  assert.deepEqual(groups[0].units[0].storyEpisodes.map((episode) => episode.scenarioNo), ['S1', 'S2'])
  assert.equal(groups[0].units[1].storyChapter.chapterAsset, '1004004')
  assert.deepEqual(groups[0].units[1].storyEpisodes.map((episode) => episode.scenarioNo), ['S3'])
  assert.equal(groups[0].units[2].storyChapter, null, '没有对应章节的服装不被别的服装顶替')
  assert.deepEqual(groups[0].units[2].storyEpisodes, [])
})

test('剧情话数排序兼容全角数字', () => {
  const order = loadFunction('skEpisodeOrder')
  assert.equal(order({ scenarioNo: '第１話' }), 1)
  assert.equal(order({ scenarioNo: '第2話' }), 2)
  assert.equal(order({ scenarioNo: '第１０話' }), 10)
  assert.equal(order({ scenarioNo: '第♥話' }), 9999)
  const episodes = ['第２話', '第♥話', '第１話', '第１０話'].map((scenarioNo) => ({ scenarioNo }))
  episodes.sort((left, right) => order(left) - order(right))
  assert.deepEqual(
    episodes.map((episode) => episode.scenarioNo),
    ['第１話', '第２話', '第１０話', '第♥話'],
  )
})

test('角色详情不再展示图鉴事实与剧情名', () => {
  assert.doesNotMatch(HTML, /sk-detail-facts|skDetailFacts/u, '事实框已从页面移除')
  assert.doesNotMatch(JS, /skCharacterFactRows|skStoryNameFactHtml|skStoryNamesForUnit/u,
    '事实与剧情名的生成逻辑一并删除')
  assert.doesNotMatch(functionSource('skRenderDetail'), /skDetailFacts|skStoryNameFactHtml/u)
  assert.doesNotMatch(CSS, /\.sk-fact|\.sk-detail-facts/u, '事实框样式一并删除')
  assert.match(functionSource('skRosterChars'), /SK_CHARS\.filter\(skIsRosterEligible\)/u,
    '空 unitName 不参与角色资格过滤')
})

test('语音索引错误仅在角色目录可见时播报', () => {
  function createRefresh(hidden) {
    const messages = []
    let renders = 0
    const refresh = loadFunction('skRefreshVoiceResourceCards', {
      skCharacters: { hidden },
      skRoster: { hidden: false },
      skDetailChar: null,
      document: { activeElement: null },
      skGrid: {},
      skRenderCharacters() { renders += 1 },
      toast(message) { messages.push(message) },
      $() { return null },
      $$() { return [] },
    })
    return { refresh, messages, get renders() { return renders } }
  }

  const hidden = createRefresh(true)
  assert.equal(hidden.refresh('', '语音下载状态读取失败：离线'), false)
  assert.deepEqual(hidden.messages, [])
  assert.equal(hidden.renders, 0)

  const visible = createRefresh(false)
  assert.equal(visible.refresh('', '语音下载状态读取失败：离线'), true)
  assert.deepEqual(visible.messages, ['语音下载状态读取失败：离线'])
  assert.equal(visible.renders, 1)
})

test('角色资源轨与剧情目录遵守严格 CSP，并在 980px 以下纵向排列', () => {
  assert.doesNotMatch(HTML, /\bstyle\s*=/u)
  for (const name of ['skBuildCard', 'skBuildResourceRail', 'skRenderChapterPagination', 'skRenderChapters', 'skRenderChapterSheet']) {
    assert.doesNotMatch(functionSource(name), /\.style(?:\.|\s*=)|setAttribute\(["']style/u, `${name} 不生成行内样式`)
  }
  for (const id of ['skChapterSearch', 'skChapterSheetSearch', 'skChapterPagination', 'skChapterSheetPagination', 'skChapterSheetPartList']) {
    assert.match(HTML, new RegExp(`id="${id}"`, 'u'), `${id} 控件存在`)
  }
  assert.match(CSS, /@media \(max-width: 980px\)[\s\S]*?#skStory \.sk-story-body\s*\{[^}]*flex-direction:\s*column/u)
  assert.match(CSS, /\.sk-resource\[data-state="ready"\]/u)
  assert.match(CSS, /\.sk-resource\[data-state="partial"\]/u)
  assert.match(CSS, /\.sk-resource-value\s*\{[^}]*white-space:\s*nowrap/u, '资源状态保持单行')
  assert.match(CSS, /\.sk-batch-mode\s*\{[^}]*width:\s*min\(100%,\s*264px\)/u, '批量模式是等宽胶囊分段')
  assert.match(CSS, /\.sk-batch-mode-btn\s*\{[^}]*border-radius:\s*999px/u)
  assert.match(CSS, /\.sk-batch-mode-btn\[aria-pressed="true"\]\s*\{[^}]*box-shadow:\s*none/u, '激活项不再叠加内阴影')
  assert.match(functionSource('skBuildResourceRail'), /status\.shortLabel \|\| status\.label/u)
  assert.match(UI_CSS, /\.sk-card-body \.sk-resource-rail\s*\{[^}]*grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/u, '四类资源固定一排状态点')
  assert.match(UI_CSS, /\.sk-resource-rail::after\s*\{[^}]*content:\s*attr\(data-summary\)/u, '缺口摘要占独立一行')
  assert.doesNotMatch(UI_CSS, /:has\(\.sk-resource/u, '不再按缺项展开四行明细')
  assert.match(UI_CSS, /\.sk-resource-value\s*\{[^}]*clip-path:\s*inset\(50%\)/u, '单行摘要之外只留状态点')
  assert.match(functionSource('skBuildResourceRail'), /rail\.dataset\.summaryState = summaryState/u)
  assert.match(functionSource('skBuildResourceRail'), /gaps\.length \? gaps\.join\(" · "\) : "资源齐全"/u)
  assert.match(CSS, /contain-intrinsic-size:\s*auto 250px/u)
  assert.match(CSS, /@media \(max-width: 760px\)[\s\S]*?contain-intrinsic-size:\s*auto 210px/u)
  assert.match(CSS, /\.sk-page-head\s*\{[^}]*display:\s*flex/u)
  assert.match(HTML, /class="sk-topbar"/u)
})

test('章节分页使用固定槽位，首尾与当前页优先，省略号占同样宽度', () => {
  const clampPage = loadFunction('skClampPage')
  const slots = loadFunction('skPaginationSlots', { skClampPage: clampPage })
  const pages = (page, total) => JSON.parse(JSON.stringify(slots(page, total)))

  assert.deepEqual(pages(1, 12), [1, 2, 3, 4, 5, 'gap', 12])
  assert.deepEqual(pages(6, 12), [1, 'gap', 5, 6, 7, 'gap', 12])
  assert.deepEqual(pages(12, 12), [1, 'gap', 8, 9, 10, 11, 12])
  assert.deepEqual(pages(1, 7), [1, 2, 3, 4, 5, 6, 7])
  assert.deepEqual(pages(5, 1), [1])
  assert.match(CSS, /\.sk-chapter-pagination\s*\{[^}]*flex-wrap:\s*nowrap/u)
  assert.match(CSS, /\.sk-chapter-pagination button,\s*\.sk-pagination-gap\s*\{[^}]*inline-size:\s*30px[^}]*min-inline-size:\s*30px/u)
  assert.match(
    CSS,
    /#skStory \.sk-chapter-pagination button,[\s\S]*?#skStory \.sk-chapter-pagination \.sk-pagination-gap\s*\{[^}]*inline-size:\s*22px[^}]*min-inline-size:\s*22px/u,
    '桌面章节栏的 9 个槽位压缩到 22px，上一页与下一页不能被裁掉',
  )
  assert.match(CSS, /@media \(min-width: 901px\) \{\s*#skStory \.sk-chapter-pagination \{ gap: 2px; \}/u)
})

test('立绘、动画与剧情保留两栏，语音只保留全宽分类列表', () => {
  const documentNode = parseHtmlElements(HTML)
  const panels = htmlElements(documentNode).filter((node) => node.attributes['data-sk-detail-panel'])

  assert.deepEqual(panels.map((node) => node.attributes['data-sk-detail-panel']), ['portrait', 'animation', 'voice', 'story'])
  for (const panel of panels.filter((item) => item.attributes['data-sk-detail-panel'] !== 'voice')) {
    const blocks = htmlElements(panel).filter((node) => hasClass(node, 'sk-media-block'))
    assert.equal(blocks.length, 1, `${panel.attributes['data-sk-detail-panel']} 面板有一个两栏容器`)
    const columns = htmlElements(blocks[0])
    assert.ok(columns.find((node) => hasClass(node, 'sk-media-col')), '左侧媒体舞台存在')
    const side = columns.find((node) => hasClass(node, 'sk-media-side'))
    assert.ok(side, '右侧资源列表存在')
    assert.ok(htmlElements(side).find((node) => hasClass(node, 'sk-side-head')), '右侧列表有独立标题行')
  }
  const voicePanel = panels.find((item) => item.attributes['data-sk-detail-panel'] === 'voice')
  const voiceNodes = htmlElements(voicePanel)
  assert.equal(voiceNodes.filter((node) => hasClass(node, 'sk-media-block')).length, 0)
  assert.ok(!voiceNodes.find((node) => hasClass(node, 'sk-voice-player')), '语音区不再有独立播放框')
  assert.ok(voiceNodes.find((node) => hasClass(node, 'sk-voice-library')))
  assert.ok(voiceNodes.find((node) => hasClass(node, 'sk-voice-filters')))
  assert.ok(voiceNodes.find((node) => hasClass(node, 'sk-voice-list')))
  assert.match(CSS, /#skVoicePanel \.sk-voice-block\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/u)
  assert.doesNotMatch(CSS, /\.sk-voice-player/u, '播放框样式一并删除')
  assert.match(CSS, /#skVoicePanel \.sk-voice-grid\s*\{[^}]*grid-template-columns:\s*repeat\(auto-fill,\s*minmax\(230px,\s*1fr\)\)/u)
  assert.match(CSS, /#skVoicePanel \.sk-voice-list\s*\{[^}]*max-height:\s*min\(66vh,\s*640px\)[^}]*overflow-y:\s*auto/u)
  assert.match(CSS, /@media \(max-width: 640px\)[\s\S]*?#skVoicePanel \.sk-voice-grid\s*\{\s*grid-template-columns:\s*minmax\(0,\s*1fr\)/u)
  assert.match(CSS, /\.sk-media-block\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)\s+minmax\(216px,\s*292px\)/u)
  assert.match(CSS, /\.sk-media-side\s*\{[^}]*border-left:\s*1px solid/u)
  assert.match(CSS, /\.sk-media-side \.sk-anim-list,[\s\S]*?max-height:\s*min\(52vh,\s*440px\)/u)
  assert.match(CSS, /@media \(max-width: 900px\)[\s\S]*?\.sk-media-block\s*\{\s*grid-template-columns:\s*minmax\(0,\s*1fr\)/u)
})

test('媒体舞台尺寸保留给画面视图，语音分类列表独立布局', () => {
  assert.match(CSS, /\.sk-detail-panels\s*\{\s*--sk-stage-h:\s*clamp\(340px,\s*46vh,\s*460px\)/u)
  assert.match(CSS, /\.sk-media-col \.sk-showcase:not\(\.is-maximized\),\s*\.sk-media-col \.sk-anim-stage:not\(\.is-maximized\),\s*\.sk-media-col \.sk-story-stage\s*\{[^}]*width:\s*100%[^}]*height:\s*var\(--sk-stage-h\)/u)
  assert.match(CSS, /\.sk-story-block \.sk-media-side\s*\{[^}]*height:\s*var\(--sk-stage-h\)/u)
  assert.match(CSS, /\.sk-story-block \.sk-media-side \.sk-story-list\s*\{[^}]*overflow-y:\s*auto/u)

  const voiceLayout = CSS.match(/#skVoicePanel \.sk-voice-block\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(voiceLayout, /grid-template-columns:\s*minmax\(0,\s*1fr\)/u)
  assert.doesNotMatch(voiceLayout, /grid-template-rows/u)
  assert.doesNotMatch(voiceLayout, /min-height:\s*var\(--sk-stage-h\)/u, '语音列表不跟随画面舞台高度')
})

test('手机横屏角色栏改为单列，服装横滑且角色弹层不超出视口', () => {
  const landscapeStart = CSS.lastIndexOf('@media (orientation: landscape) and (max-height: 560px)')
  assert.notEqual(landscapeStart, -1, '找到横屏样式块')
  const landscapeCss = CSS.slice(landscapeStart)

  assert.match(landscapeCss, /\.sk-detail-drawer\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/u)
  assert.match(landscapeCss, /\.sk-detail-switchrail \.sk-switch-pop\s*\{[^}]*left:\s*0[^}]*right:\s*0[^}]*max-width:\s*100%/u)
  assert.match(landscapeCss, /\.sk-outfit-list\s*\{[^}]*display:\s*flex[^}]*overflow-x:\s*auto[^}]*scrollbar-width:\s*none/u)
  assert.match(landscapeCss, /\.sk-outfit-option\s*\{[^}]*width:\s*auto/u)
  assert.match(landscapeCss, /\.sk-detail-switchrail\s*\{[^}]*border:\s*0[^}]*box-shadow:\s*none/u)
})

test('角色页标题下实时统计全部服装的已下载与缺口', () => {
  assert.match(HTML, /<p class="sk-roster-stats" id="skRosterStats" aria-live="polite">/u)
  assert.match(CSS, /\.sk-roster-stats\s*\{[^}]*font-variant-numeric:\s*tabular-nums/u)

  const states = {
    ready: { portrait: 'ready', animation: 'ready', voice: 'ready', story: 'ready' },
    none: { portrait: 'ready', animation: 'none', voice: 'ready', story: 'none' },
    voiceMissing: { portrait: 'ready', animation: 'ready', voice: 'missing', story: 'ready' },
    storyPartial: { portrait: 'ready', animation: 'ready', voice: 'ready', story: 'partial' },
  }
  const statsUnits = [
    { id: 'ready', characterId: 'group-a' },
    { id: 'none', characterId: 'group-a' },
    { id: 'voiceMissing', characterId: 'group-b' },
    { id: 'storyPartial', characterId: 'group-b' },
  ]
  const summary = loadFunction('skRosterSummary', {
    SK_CHARS: statsUnits,
    skRosterChars: loadFunction('skRosterChars', { SK_CHARS: statsUnits, skIsRosterEligible: () => true }),
    skBuildCharacterGroups: loadFunction('skBuildCharacterGroups', { SK_CHARS: statsUnits, skIsRosterEligible: () => true }),
    skUnitResourceState: (char, kind) => states[char.id]?.[kind] || 'unknown',
  })()
  assert.deepEqual(
    JSON.parse(JSON.stringify(summary)),
    { groups: 2, outfits: 4, downloaded: 2, missing: 2 },
    'none 不算缺口，缺文件与部分入库按套计未下载',
  )

  const node = { innerHTML: '' }
  loadFunction('skSyncRosterStats', {
    skRosterStats: node,
    skRosterSummary: () => ({ groups: 149, outfits: 295, downloaded: 293, missing: 2 }),
  })()
  assert.match(node.innerHTML, /<strong>149<\/strong> 位角色/u)
  assert.match(node.innerHTML, /<strong>295<\/strong> 套服装/u)
  assert.match(node.innerHTML, /sk-roster-downloaded[^>]*><strong>293<\/strong> 套已下载/u)
  assert.match(node.innerHTML, /sk-roster-missing[^>]*><strong>2<\/strong> 套未下载/u)

  assert.match(functionSource('skSyncFilterUi'), /skSyncRosterStats\(\)/u, '每次同步筛选都刷新统计')
})

test('角色总览可按已下载与未下载筛选', () => {
  const units = [{ id: 'a' }, { id: 'b' }, { id: 'c' }]
  const run = (download, downloaded) => loadFunction('skFilteredList', {
    SK_CHARS: units,
    skRosterChars: loadFunction('skRosterChars', { SK_CHARS: units, skIsRosterEligible: () => true }),
    skFavSet: new Set(),
    skUnitDownloaded: (unit) => downloaded.has(unit.id),
    skState: { q: '', favOnly: false, sortDir: 'asc', download },
  })()
  const ids = (list) => list.map((unit) => unit.id)

  assert.deepEqual(ids(run('downloaded', new Set(['a']))), ['a'])
  assert.deepEqual(ids(run('missing', new Set(['a']))), ['b', 'c'])
  assert.deepEqual(ids(run('all', new Set(['a']))), ['a', 'b', 'c'])

  const count = loadFunction('skActiveFilterCount', { skState: { download: 'missing' } })
  assert.equal(count(), 1)
  const none = loadFunction('skActiveFilterCount', { skState: { download: 'all' } })
  assert.equal(none(), 0)

  const controls = functionSource('skRenderFilterControls')
  assert.match(controls, /skBuildDownloadFilters\(skInlineFilters\)/u)
  assert.match(controls, /skBuildDownloadFilters\(skFilterBody\)/u)
  assert.match(functionSource('skBuildDownloadFilters'), /\["all", "全部"\], \["downloaded", "已下载"\], \["missing", "未下载"\]/u)
  assert.match(functionSource('skRenderCharacters'), /skState\.download !== "all"/u, '筛选结果提示包含下载状态')
})

test('一套服装四类资源都齐才算已下载', () => {
  const downloaded = loadFunction('skUnitDownloaded', {
    skUnitResourceState: () => 'ready',
  })
  assert.equal(downloaded({}), true)

  const withNone = loadFunction('skUnitDownloaded', {
    skUnitResourceState: (unit, kind) => (kind === 'voice' ? 'none' : 'ready'),
  })
  assert.equal(withNone({}), true, 'none 表示这一代没有该类资源，不算缺口')

  const withMissing = loadFunction('skUnitDownloaded', {
    skUnitResourceState: (unit, kind) => (kind === 'story' ? 'missing' : 'ready'),
  })
  assert.equal(withMissing({}), false)
  assert.equal(downloaded(null), false)
})

test('立绘版本只列名称与序号，不再用头像冒充缩略图', () => {
  const detail = functionSource('skRenderDetail')
  assert.doesNotMatch(detail, /sk-variant-img|sk-variant-missing|showVariantThumbs|thumbUrl/u, '版本按钮不再渲染缩略图')
  assert.match(detail, /'<span class="sk-variant-no">' \+ skPad2\(index \+ 1\)/u)
  assert.match(detail, /'<span class="sk-variant-state">当前<\/span>'/u)

  assert.match(detail, /var showOutfitAvatars = outfits\.every\(function \(unit\) \{ return Boolean\(unit\.iconUrl\); \}\);/u)
  assert.match(detail, /showOutfitAvatars \? "" : " no-avatar"/u)
  assert.doesNotMatch(detail, /avatar\.textContent = String\(unit\.id\)\.slice\(-2\)/u, '缺失头像不再用单位号占位')

  const variants = CSS.match(/\.sk-variants\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(variants, /grid-template-columns:\s*minmax\(0,\s*1fr\)/u, '版本列表单列排列')
  assert.doesNotMatch(CSS, /\.sk-variant-img|\.sk-variant-missing/u, '旧缩略图样式已清理')
})

test('剧情页不显示活动封面，两侧列表外框固定高度', () => {
  const chapters = functionSource('skRenderChapters')
  assert.doesNotMatch(chapters, /skEventLogoUrl|sk-chapter-cover/u, '活动 logo 不是活动剧情封面，已整体移除')
  assert.doesNotMatch(JS, /function skEventLogoUrl/u)
  assert.doesNotMatch(CSS, /\.sk-chapter-cover/u)
  assert.match(JS, /skChapterTitleText\(item\.title, item\.chapterAsset\)[\s\S]*标题待补全/u)

  assert.match(
    CSS,
    /#skStory \.sk-story-body\s*\{[^}]*height:\s*clamp\(460px,\s*64vh,\s*640px\)[^}]*min-height:\s*0/u,
    '目录与剧集两列共用一个固定高度',
  )
  assert.match(CSS, /#skStory \.sk-chapters\s*\{[^}]*height:\s*100%/u)
  assert.match(CSS, /#skStory \.sk-story-main\s*\{[^}]*align-items:\s*stretch[^}]*height:\s*100%/u)
  assert.match(CSS, /#skStory \.sk-episodes\s*\{[^}]*height:\s*100%[^}]*max-height:\s*none/u)
})

test('未归类活动按类别合并，名称优先官方目录标题', () => {
  const name = loadFunction('skEventChapterName', {
    skChapterTitleText: loadFunction('skChapterTitleText', {}),
    skCatalogTitle: (asset) => (asset === '103402' ? '満腹フードファイト' : ''),
  })
  assert.equal(name('103402'), '満腹フードファイト')
  assert.equal(name('StoryEventScenario0005'), '标题待补全')
  assert.equal(name('HomeEventScenario0001'), '标题待补全')
  assert.equal(name('BossrushEventScenario0003'), '标题待补全')
  assert.equal(name('SubjugationEventScenario0037'), '标题待补全')
  assert.equal(name('unknown_asset'), '标题待补全')

  const split = loadFunction('skSplitUnknownEvent', {
    skEventChapterName: name,
    skGroupUnknownEventChapters: loadFunction('skGroupUnknownEventChapters', {
      skEventCategory: loadFunction('skEventCategory', {}),
      skEventChapterName: name,
    }),
  })
  const rows = JSON.parse(JSON.stringify(split({
    eventId: null,
    eventName: '',
    bannerId: 'b1',
    episodes: [
      { id: 'a1', chapterAsset: '103402', playable: true },
      { id: 'a2', chapterAsset: '103402', playable: true },
      { id: 'h1', chapterAsset: 'HomeEventScenario0001', playable: false },
      { id: 'h2', chapterAsset: 'HomeEventScenario0002', playable: true },
      { id: 's1', chapterAsset: 'StoryEventScenario9019', playable: true },
    ],
  })))
  assert.deepEqual(rows.map((row) => [row.eventName, row.episodeCount, row.playable]), [
    ['満腹フードファイト', 2, true],
    ['首页事件', 2, true],
    ['活动剧情', 1, true],
  ])
  assert.equal(rows[0].bannerId, 'b1', '合并后保留活动横幅')
  assert.equal(rows[1].parts.length, 2, '首页事件的两个资源留在同一条')

  const single = split({ eventId: null, eventName: '', episodes: [
    { id: 'a1', chapterAsset: '103402', playable: true },
  ] })
  assert.equal(single.length, 1, '只有一个章节时仍是一条')
  assert.equal(single[0].eventName, '満腹フードファイト', '单章也用目录标题，不退回未归类')

  const known = split({ eventId: 2001, eventName: '活动', episodes: [] })
  assert.equal(known.length, 1)
  assert.equal(known[0].eventId, 2001)
})

test('章节标题优先官方编译目录，使用已有 chapterName；无标题不泄漏资源 ID', () => {
  const knownAsset = 'MainScenario0007'
  const compiled = buildTskxStory({
    main: { parts: [{ partNumber: 1, chapters: [{
      chapterNo: 7,
      chapterName: '离线目录标题',
      title: '普通派生标题',
      chapterAsset: knownAsset,
      episodeCount: 0,
      episodes: [],
    }] }] },
    chapters: [],
    event: { events: [] },
  }, { [knownAsset]: '官方编译标题' })
  assert.equal(compiled.main[0].chapters[0].title, '官方编译标题', '官方 bundle 编译标题优先')

  const chapterNameFallback = buildTskxStory({
    main: { parts: [{ partNumber: 1, chapters: [{
      chapterNo: 8,
      chapterName: '已有主线标题',
      title: '其他来源标题',
      chapterAsset: 'MainScenario0008',
      episodeCount: 0,
      episodes: [],
    }] }] },
    chapters: [],
    event: { events: [] },
  })
  assert.equal(chapterNameFallback.main[0].chapters[0].title, '已有主线标题')

  const eventTitlePriority = buildTskxStory({
    main: { parts: [] },
    chapters: [],
    event: { events: [{
      eventId: 1001,
      eventName: '已有活动标题',
      title: '其他派生标题',
      chapterAsset: 'StoryEventScenario1001',
      episodeCount: 0,
      episodes: [],
    }] },
  }, { StoryEventScenario1001: '官方活动编译标题' })
  assert.equal(eventTitlePriority.event[0].title, '官方活动编译标题', '官方编译标题优先于已有活动字段')

  const placeholderMain = buildTskxStory({
    main: { parts: [{ partNumber: 1, chapters: [{
      chapterNo: 9,
      chapterName: '派生主线标题',
      title: '',
      chapterAsset: 'MainScenario0009',
      episodeCount: 1,
      episodes: [],
    }] }] },
    chapters: [],
    event: { events: [] },
  }, { MainScenario0009: '待补全' })
  assert.equal(placeholderMain.main[0].chapters[0].title, '派生主线标题', '目录占位符不能盖掉派生标题')

  const placeholderEvent = buildTskxStory({
    main: { parts: [] },
    chapters: [],
    event: { events: [{
      eventId: 1002,
      eventName: '派生活动标题',
      title: '',
      chapterAsset: 'StoryEventScenario1002',
      episodeCount: 1,
      episodes: [],
    }] },
  }, { StoryEventScenario1002: '待补全' })
  assert.equal(placeholderEvent.event[0].title, '派生活动标题', '活动目录占位符同样不能盖掉派生标题')

  const eventTitleFallback = buildTskxStory({
    main: { parts: [] },
    chapters: [],
    event: { events: [{
      eventId: 1002,
      eventName: '已有活动标题',
      title: '其他派生标题',
      chapterAsset: 'StoryEventScenario1002',
      episodeCount: 0,
      episodes: [],
    }] },
  })
  assert.equal(eventTitleFallback.event[0].title, '已有活动标题', '没有编译标题时沿用已有字段')

  const missingAsset = 'MainScenario0099'
  const missing = buildTskxStory({
    main: { parts: [{ partNumber: 1, chapters: [{
      chapterNo: 99,
      chapterName: '',
      title: '',
      chapterAsset: missingAsset,
      episodeCount: 0,
      episodes: [],
    }] }] },
    chapters: [],
    event: { events: [] },
  })
  assert.equal(missing.main[0].chapters[0].title, '标题待补全')
  assert.equal(missing.main[0].chapters[0].no, '99', '章节号保留为辅助信息')
  assert.notEqual(missing.main[0].chapters[0].title, missingAsset)

  const incomplete = buildTskxStory({
    main: { parts: [{ partNumber: 1, chapters: [
      { chapterNo: 90, chapterAsset: 'MainScenario0090', title: '未下载',
        completionStatus: 'download-pending', catalogOnly: true, episodes: [] },
      { chapterNo: 91, chapterAsset: 'MainScenario0091', title: '待补全',
        completionStatus: 'compile-pending', episodes: [] },
    ] }] },
    chapters: [],
    event: { events: [] },
  })
  assert.deepEqual(incomplete.main[0].chapters.map((chapter) => chapter.title), ['未下载', '待补全'])

  const unknownAsset = 'MysteryEventAsset77'
  const unknownEvent = buildTskxStory({
    main: { parts: [] },
    chapters: [{
      area: 'event', eventId: null, chapterAsset: unknownAsset, episodeCount: 1,
      episodes: [{ id: 'episode-1', chapterAsset: unknownAsset, playable: true }],
    }],
    event: { events: [] },
  })
  assert.equal(unknownEvent.event[0].title, '标题待补全')
  assert.notEqual(unknownEvent.event[0].title, unknownAsset, '未知活动资源键不能作为章节标题')
})

test('章节目录把无活动号的首页事件、讨伐战与 Boss Rush 各并成一条', () => {
  const group = loadFunction('skGroupUnknownEventChapters', {
    skEventCategory: loadFunction('skEventCategory', {}),
    skEventChapterName: loadFunction('skEventChapterName', {
      skChapterTitleText: loadFunction('skChapterTitleText', {}),
      skCatalogTitle: () => '',
    }),
  })
  const rows = JSON.parse(JSON.stringify(group([
    { area: 'event', chapterAsset: 'HomeEventScenario0001', episodes: [{ id: 'h1', playable: true }] },
    { area: 'event', chapterAsset: 'HomeEventScenario0002', episodes: [{ id: 'h2', playable: true }] },
    { area: 'event', chapterAsset: 'BossrushEventScenario0003', episodes: [{ id: 'b1', playable: true }] },
    { area: 'event', chapterAsset: 'SubjugationEventScenario0006', episodes: [{ id: 's1', playable: true }] },
    { area: 'event', chapterAsset: 'SubjugationEventScenario0037', episodes: [{ id: 's2', playable: true }] },
    { area: 'event', chapterAsset: '103402', episodes: [{ id: 'a1', playable: true }] },
    { area: 'event', eventId: 2001, chapterAsset: 'StoryEventScenario0099', episodes: [{ id: 'x1', playable: true }] },
    { area: 'main', chapterAsset: 'MainScenario0017', episodes: [{ id: 'm1', playable: true }] },
  ])))
  assert.deepEqual(rows.map((row) => [row.eventName, row.episodeCount, row.parts.length]), [
    ['首页事件', 2, 2],
    ['Boss Rush', 1, 1],
    ['讨伐战', 2, 2],
    ['标题待补全', 1, 1],
  ])
  assert.match(rows[0].chapterAsset, /^event-group-/u, '跨资源类别用合成 id，避免批量按单章提交')
  assert.equal(rows[3].chapterAsset, '103402', '单资源类别仍用真实章节名')
})


test('未归类活动章在目录占位时使用派生标题', () => {
  const name = loadFunction('skEventChapterName', {
    skChapterTitleText: loadFunction('skChapterTitleText', {}),
    skCatalogTitle: () => '待补全',
  })
  assert.equal(name('MysteryEvent99', '派生标题'), '派生标题')
  assert.equal(name('MysteryEvent99', ''), '标题待补全')
})

test('已下载的章节不再提交重复任务', () => {
  const state = (index, groups, chapter) => loadFunction('skChapterDownloadState', {
    SK_INDEX: index,
    skIndexGroupPresent: group => groups.has(group),
    skIndexGroupDownloaded: group => groups.has(group),
    skStoryProgramPresent: asset => groups.has(String(asset)),
  })(chapter)

  const base = { asset: '103402', episodes: [{ playable: true }], assets: {} }
  assert.equal(state({ entries: [{}] }, new Set(['103402']), base), 'ready', '章节包与剧情程序都在索引里')
  assert.equal(
    state({ entries: [{}] }, new Set(['103402', 'bg_adv_001_1']), {
      ...base, assets: { bg: ['bg_adv_001_1'] },
    }),
    'ready',
    '场景素材齐全时同样视为已下载',
  )
  assert.equal(
    state({ entries: [{}] }, new Set(['103402']), { ...base, assets: { bg: ['bg_adv_001_1'] } }),
    'missing',
    '场景组缺失时仍允许补下载',
  )
  assert.equal(state({ entries: [{}] }, new Set(['103402']), { ...base, episodes: [{ playable: false }] }), 'ready',
    'story.json 里的旧 playable 快照不再参与判定')
  assert.equal(state(null, new Set(), base), 'unknown', '索引未加载时保留下载入口')

  const grouped = {
    asset: 'event-group-home',
    parts: [
      { asset: 'HomeEventScenario0001', assets: {} },
      { asset: 'HomeEventScenario0002', assets: { bg: ['bg_home_2'] } },
    ],
    episodes: [{ playable: true }, { playable: true }],
  }
  assert.equal(
    state({ entries: [{}] }, new Set(['HomeEventScenario0001']), grouped),
    'missing',
    '合并后的类别缺任一资源就允许下载',
  )
  assert.equal(
    state(
      { entries: [{}] },
      new Set(['HomeEventScenario0001', 'HomeEventScenario0002', 'bg_home_2']),
      grouped,
    ),
    'ready',
    '合并类别的所有 parts 与素材都在索引里才算已下载',
  )

  const download = functionSource('skDownloadChapter')
  assert.match(download, /skChapterDownloadState\(chapter\) === "ready"/u)
  assert.match(download, /该章已下载，无需重复下载/u)
  assert.match(download, /chaptersStoryPayload\(SK_DL_GAME, parts/u, '多资源类别合成一个剧情任务')

  const chapters = functionSource('skRenderChapters')
  assert.match(chapters, /var downloaded = skChapterDownloadState\(chapter\) === "ready"/u)
  assert.match(chapters, /dl\.classList\.add\("is-done"\)/u)
  assert.match(chapters, /dl\.innerHTML = SK_DONE_SVG/u)

  const batch = functionSource('skRenderBatchChapter')
  assert.match(batch, /var downloaded = skChapterDownloadState\(chapter\) === "ready"/u)
  assert.match(batch, /box\.disabled = skBatchSubmitting \|\| downloaded/u)
  assert.match(batch, /meta\.textContent = downloaded \? "已下载"/u)
})

test('演出特效实例名按骨架组判断已下载', () => {
  const index = { entries: [
    { group: 'AE_0181', files: [{ path: 'a' }] },
    { group: 'bg_adv_001_1', files: [{ path: 'b' }] },
    { group: 'vo_c1057002_0044_2', files: [{ path: 'c' }] },
    { group: '1067002', complete: false, files: [] },
  ] }
  const present = loadFunction('skIndexGroupPresent', {
    SK_INDEX: index,
    skIndexGroupCache: null,
  })
  const downloaded = loadFunction('skIndexGroupDownloaded', {
    SK_INDEX: index,
    skIndexDownloadedCache: null,
  })

  assert.equal(present('AE_0181'), true, '骨架组本身精确命中')
  assert.equal(present('AE_0181_1'), true, '实例名回退到骨架组')
  assert.equal(downloaded('AE_0181_1'), true, '骨架组有文件时实例名同样算已下载')
  assert.equal(present('AE_0200_1'), false, '基组不存在时不回退')
  assert.equal(downloaded('bg_adv_001_2'), false, '非 AE 前缀不做后缀回退')
  assert.equal(downloaded('vo_c1057002_0044_1'), false, 'vo_ 后缀是独立组，不回退到基名')
  assert.equal(present(''), false)

  const chapterState = loadFunction('skChapterDownloadState', {
    SK_INDEX: index,
    skIndexGroupPresent: present,
    skIndexGroupDownloaded: downloaded,
    skStoryProgramPresent: (asset) => asset === '1067002',
  })
  const chapter = {
    asset: '1067002',
    episodes: [{ playable: true }],
    assets: { ui: ['AE_0142', 'AE_0181_1', 'AE_0181_2'] },
  }
  assert.equal(chapterState(chapter), 'missing', '缺 AE_0142 时仍允许补下载')
  const readyIndex = { entries: index.entries.concat([{ group: 'AE_0142', files: [{ path: 'd' }] }]) }
  const ready = loadFunction('skChapterDownloadState', {
    SK_INDEX: readyIndex,
    skIndexGroupPresent: loadFunction('skIndexGroupPresent', {
      SK_INDEX: readyIndex,
      skIndexGroupCache: null,
    }),
    skIndexGroupDownloaded: loadFunction('skIndexGroupDownloaded', {
      SK_INDEX: readyIndex,
      skIndexDownloadedCache: null,
    }),
    skStoryProgramPresent: (asset) => asset === '1067002',
  })
  assert.equal(ready(chapter), 'ready', '实例名齐全时整章判为已下载')
})

test('剧情语音缺失时保留补下入口，但不拦观看', () => {
  const chapter = {
    asset: '1048004',
    episodes: [{ playable: true }],
    assets: {
      cutin: ['1048004'], still: ['st_1048004'],
      voice: ['a0484_042_000350'],
      bgvoice: ['b0484_042_000080'],
    },
  }
  const state = loadFunction('skChapterDownloadState', {
    SK_INDEX: { entries: [{ group: '1048004' }, { group: 'st_1048004' }] },
    skIndexGroupPresent: (group) => group === '1048004' || group === 'st_1048004',
    skIndexGroupDownloaded: (group) => group === '1048004' || group === 'st_1048004',
    skStoryProgramPresent: (asset) => String(asset) === '1048004',
  })
  assert.equal(state(chapter), 'missing', '语音没入库时仍算未下载，保留下载入口')
  assert.equal(state(chapter, { voice: false }), 'ready', '观看只看章包与场景素材，语音缺失不拦播放')
})

test('1067002 空 files 的章节组不阻止就绪，chapter 与所有引用素材组缺一则 missing', () => {
  const chapter = {
    chapterAsset: '1067002',
    episodes: Array.from({ length: 5 }, () => ({ playable: true })),
    assets: {
      bg: ['bg_1067002'],
      bgm: ['BGM_A013'],
      se: ['SE_1067002'],
      ui: ['AE_0181_1', 'AE_0181_2'],
      cutin: ['cutin_1067002'],
      still: ['st_1067002'],
      chara: ['ch_1067002'],
    },
  }
  const requiredGroups = [
    '1067002', 'bg_1067002', 'BGM_A013', 'SE_1067002', 'AE_0181',
    'cutin_1067002', 'st_1067002', 'ch_1067002',
  ]
  const stateWithMissing = (missingGroup) => {
    const index = { entries: requiredGroups
      .filter((group) => group !== missingGroup)
      .map((group) => group === '1067002'
        ? { group, complete: false, files: [] }
        : { group, complete: true, files: [{ path: group + '.asset' }] }) }
    const present = loadFunction('skIndexGroupPresent', { SK_INDEX: index, skIndexGroupCache: null })
    const downloaded = loadFunction('skIndexGroupDownloaded', { SK_INDEX: index, skIndexDownloadedCache: null })
    return loadFunction('skChapterDownloadState', {
      SK_INDEX: index, skIndexGroupPresent: present, skIndexGroupDownloaded: downloaded,
      skStoryProgramPresent: (asset) => String(asset) === '1067002',
    })
  }

  assert.equal(stateWithMissing(null)(chapter), 'ready', 'chapter group 存在即可命中，即使 complete=false 且 files 为空')
  for (const group of requiredGroups) {
    assert.equal(stateWithMissing(group)(chapter), 'missing', `缺少依赖组 ${group} 时状态为 missing`)
  }

  // metadata seed：所有组名都在索引里，但每个条目都没有文件。
  const placeholderIndex = { entries: requiredGroups.map((group) => ({ group, complete: false, files: [] })) }
  const placeholder = loadFunction('skChapterDownloadState', {
    SK_INDEX: placeholderIndex,
    skIndexGroupPresent: loadFunction('skIndexGroupPresent', {
      SK_INDEX: placeholderIndex, skIndexGroupCache: null,
    }),
    skIndexGroupDownloaded: loadFunction('skIndexGroupDownloaded', {
      SK_INDEX: placeholderIndex, skIndexDownloadedCache: null,
    }),
    skStoryProgramPresent: () => true,
  })
  assert.equal(placeholder(chapter), 'missing', 'seed 占位条目不算已下载')

  const character = { storyChapter: chapter, storyEpisodes: chapter.episodes }
  const statusWithMissingBg = loadFunction('skResourceStatusText', {
    skUnitResourceState: loadFunction('skUnitResourceState', {
      SK_STORY_LOAD_STATE: 'loaded',
      skChapterDownloadState: stateWithMissing('bg_1067002'),
      SK_SPLIT: false,
      SK_BOOK_VOICES: null,
      skVoiceStatusError: false,
      skAvailabilityUnit: () => null,
    }),
  })(character, 'story')
  assert.equal(statusWithMissingBg.state, 'partial')
  assert.equal(statusWithMissingBg.label, '5/5 · 素材未下载')
  assert.equal(statusWithMissingBg.shortLabel, '5/5 · 素材未下载', '卡片用单行短标签')
  const aria = loadFunction('skResourceAria', {} )('story', statusWithMissingBg)
  assert.match(aria, /素材未下载/u)
})

test('单集播放要求剧情程序与整章素材都就绪，章节可播放数不把编译过的剧本算进去', () => {
  const playback = (state, episode, program = true) => loadFunction('skEpisodePlaybackState', {
    skChapterDownloadState: () => state,
    skStoryProgramPresent: () => program,
  })({ episodes: [episode] }, episode)

  assert.equal(playback('ready', { chapterAsset: '1001001', playable: true }).playable, true)
  assert.equal(playback('ready', { chapterAsset: '1001001', playable: false }).playable, true,
    '快照里的旧 playable 不影响，以索引里的程序文件为准')
  assert.equal(playback('missing', { chapterAsset: '1001001', playable: true }).playable, false)
  assert.equal(playback('missing', { chapterAsset: '1001001', playable: true }).reason, '素材未下载')
  assert.equal(playback('unknown', { chapterAsset: '1001001', playable: true }).reason, '素材状态未知')
  assert.equal(playback('ready', { chapterAsset: '1001001', playable: true }, false).reason, '缺 story program')
  assert.equal(playback('ready', null).reason, '没有该集')

  assert.match(functionSource('skRenderEpisodes'), /skEpisodePlaybackState\(chapter, episode\)/u)
  assert.match(functionSource('skRenderStage'), /skEpisodePlaybackState\(chapter, episode\)/u)
  assert.match(functionSource('skSelectStory'), /skEpisodePlaybackState\(char && char\.storyChapter, episode\)/u)
  assert.match(functionSource('skRenderDetailStory'), /skEpisodePlaybackState\(char\.storyChapter, episode\)/u)
  assert.match(functionSource('skOpenPlayer'), /skEpisodePlaybackState\(chapter, episode\)/u)
  assert.match(functionSource('skRenderChapters'), /var playable = downloaded/u)
  assert.match(functionSource('skRenderChapters'), /chapter\.episodes\.filter\(function \(item\) \{ return item\.playable; \}\)\.length/u)
  assert.match(functionSource('skRenderChapterSheet'), /var playable = pickerDownloaded/u)
  assert.match(functionSource('skRenderChapterSheet'), /chapter\.episodes\.filter\(function \(item\) \{ return item\.playable; \}\)\.length/u)
})

test('角色卡资源轨把缺口收成一行摘要，齐全时也保留同样的高度', () => {
  const element = () => ({
    children: [], dataset: {}, className: '', id: '', textContent: '', title: '', attributes: {},
    appendChild(child) { this.children.push(child); return child },
    setAttribute(name, value) { this.attributes[name] = String(value) },
  })
  const statuses = {
    portrait: { state: 'ready', label: '已入库' },
    animation: { state: 'ready', label: '已入库' },
    voice: { state: 'ready', label: '已入库' },
    story: {
      state: 'partial', label: '5/5 · 素材未下载',
      shortLabel: '5/5 · 素材未下载', storyAssetsMissing: true,
    },
  }
  const build = loadFunction('skBuildResourceRail', {
    document: { createElement: element },
    skResourceStatusText: (char, kind) => statuses[kind],
    skResourceAria: (kind, status) => `${kind}：${status.label}`,
  })

  const rail = build({ id: '1067002' })
  assert.equal(rail.children.length, 4)
  assert.equal(rail.dataset.summary, '剧情 5/5 · 素材未下载')
  assert.equal(rail.dataset.summaryState, 'partial')
  assert.equal(rail.title, '剧情 5/5 · 素材未下载')

  statuses.story = { state: 'ready', label: '已入库' }
  const complete = build({ id: 'x' })
  assert.equal(complete.dataset.summary, '资源齐全')
  assert.equal(complete.dataset.summaryState, 'ready')
})

test('下载清单哈希过期时给出刷新清单的操作入口', () => {
  const stale = loadFunction('skIsBundleHashMismatch', {})
  assert.equal(stale({ state: 'failed', error: 'RuntimeError: bundle https://x SHA-256 不符:期望 a,实际 b' }), true)
  assert.equal(stale({ state: 'failed', error: 'HTTP 500' }), false)
  assert.equal(stale({ state: 'done', error: null }), false)

  const tasks = functionSource('skRenderTasks')
  assert.match(tasks, /var staleHash = skIsBundleHashMismatch\(task\);/u)
  assert.match(tasks, /官方资源包已更新，本地下载清单里的校验值过期/u)
  assert.match(tasks, /refresh\.textContent = "检查官方更新"/u)
  assert.match(tasks, /refresh\.addEventListener\("click", function \(\) \{ skCheckOfficialUpdate\(\); \}\);/u)
})

test('TSKX 任务抽屉:只拆成功更新摘要，空摘要不渲染空块', () => {
  const parse = loadFunction('skTaskUpdateSummary', { SK_DL_GAME: 'tskx' })
  const task = {
    id: 'update-done',
    game: 'tskx',
    state: 'done',
    scope: { action: 'update', update_mode: 'full' },
    progress: { total: 4, done: 4, percent: 100, message: '本次更新：新增角色 <img src=x>\n变化剧情 第 2 章（未下载）' },
  }
  assert.equal(parse(task), '新增角色 <img src=x>\n变化剧情 第 2 章（未下载）')
  assert.equal(parse({ ...task, progress: { message: '本次更新：  ' } }), '')
  assert.equal(parse({ ...task, state: 'failed' }), null)
  assert.equal(parse({ ...task, state: 'cancelled' }), null)
  assert.equal(parse({ ...task, scope: { action: 'download' } }), null)
  assert.equal(parse({ ...task, progress: null }), null)
  assert.equal(parse(null), null)
  assert.equal(parse([]), null)

  const [row] = renderTskxTasks([task])
  const summary = taskNodesByClass(row, 'sk-task-summary')[0]
  assert.ok(summary, '成功更新显示摘要块')
  assert.equal(summary.getAttribute('aria-live'), null, '轮询重建的摘要行不单独触发播报')
  assert.equal(summary.style.minWidth, undefined, '摘要宽度约束由页面 CSS 管理')
  assert.equal(summary.style.overflowWrap, undefined, '摘要折行由页面 CSS 管理')
  assert.equal(taskNodesByClass(summary, 'sk-task-summary-title')[0].textContent, '本次更新')
  assert.deepEqual(
    taskNodesByClass(summary, 'sk-task-summary-line').map((node) => node.textContent),
    ['新增角色 <img src=x>', '变化剧情 第 2 章（未下载）'],
  )
  assert.equal(taskNodesByClass(row, 'sk-task-msg').length, 0, '摘要不再混在普通进度行')
  const taskRender = functionSource('skRenderTasks')
  const summaryRender = taskRender.slice(
    taskRender.indexOf('var summaryText = skTaskUpdateSummary'),
    taskRender.indexOf('var actions = document.createElement'),
  )
  assert.doesNotMatch(summaryRender, /innerHTML/u, '摘要动态内容使用安全文本节点')

  const [emptyRow] = renderTskxTasks([{ ...task, progress: { ...task.progress, message: '本次更新：  ' } }])
  assert.equal(taskNodesByClass(emptyRow, 'sk-task-summary').length, 0)
})

test('TSKX 抽屉关闭时任务从 running 转 done 仍播报摘要一次', async () => {
  const poller = createTskxTaskPoller()
  const running = {
    id: 'update-1', game: 'tskx', state: 'running',
    scope: { action: 'update', update_mode: 'full' },
    progress: { message: '正在更新' },
  }
  const done = {
    ...running,
    state: 'done',
    progress: { message: '本次更新：新增角色 星见' },
  }

  await poller.poll([running])
  await poller.poll([done])
  poller.flushTimers()

  assert.deepEqual(poller.announcements, ['资源更新 · 完整资源已完成。本次更新：新增角色 星见'])
})

test('TSKX 后续轮询不重复播报同一更新摘要', async () => {
  const poller = createTskxTaskPoller()
  const running = {
    id: 'update-2', game: 'tskx', state: 'running',
    scope: { action: 'update', update_mode: 'full' },
    progress: { message: '正在更新' },
  }
  const done = {
    ...running,
    state: 'done',
    progress: { message: '本次更新：章节目录已更新' },
  }

  await poller.poll([running])
  await poller.poll([done])
  poller.flushTimers()
  await poller.poll([done])
  poller.flushTimers()

  assert.deepEqual(poller.announcements, ['资源更新 · 完整资源已完成。本次更新：章节目录已更新'])
})

test('TSKX 乱序轮询不回退状态或重复播报', async () => {
  const poller = createTskxTaskPoller()
  const running = {
    id: 'update-race', game: 'tskx', state: 'running',
    scope: { action: 'update', update_mode: 'full' },
    progress: { message: '正在更新' },
  }
  await poller.poll([running])

  const resolveOlderPoll = poller.beginPoll()
  const resolveNewerPoll = poller.beginPoll()
  await resolveNewerPoll([{ ...running, state: 'done', progress: { message: '本次更新：目录已更新' } }])
  await resolveOlderPoll([running])
  poller.flushTimers()
  await poller.poll([{ ...running, state: 'done', progress: { message: '本次更新：目录已更新' } }])
  poller.flushTimers()

  assert.deepEqual(poller.announcements, ['资源更新 · 完整资源已完成。本次更新：目录已更新'])
  assert.equal(poller.taskState('update-race'), 'done', '较旧 running 响应不能回退状态基线')
  assert.equal(poller.appliedTasks.at(-1)[0].state, 'done', '较旧 running 响应不能覆盖当前任务列表')
})

test('TSKX 初始历史成功更新仍显示摘要但不自动播报', async () => {
  const poller = createTskxTaskPoller()
  const historical = {
    id: 'update-history', game: 'tskx', state: 'done',
    scope: { action: 'update', update_mode: 'full' },
    progress: { message: '本次更新：新增角色 历史角色' },
  }

  await poller.poll([historical])
  poller.flushTimers()

  assert.deepEqual(poller.announcements, [])
  const [row] = renderTskxTasks([historical])
  assert.equal(taskNodesByClass(row, 'sk-task-summary')[0].textContent, '本次更新新增角色 历史角色')
  assert.match(
    HTML,
    /<div class="sk-task-settings" id="skTaskSettings" hidden>[\s\S]*?name="downloadWorkers"[\s\S]*?name="taskRetentionDays"[\s\S]*?<div class="sk-task-check-row">[\s\S]*?<div class="sk-sheet-body" id="skTaskSheetBody"><\/div>\s*<\/div>\s*<div class="sk-sr-only" id="skTaskAnnouncement" role="status" aria-live="polite" aria-atomic="true"><\/div>/u,
    '设置位于任务 body 前，任务 body 保持空的直接卡片容器，live region 留在轮询重建范围外',
  )
})

test('TSKX 普通采集、失败和取消任务不播报更新摘要', async () => {
  const poller = createTskxTaskPoller()
  await poller.poll([
    { id: 'download-1', game: 'tskx', state: 'running', scope: { action: 'download' }, progress: { message: '下载中' } },
    { id: 'update-failed', game: 'tskx', state: 'running', scope: { action: 'update' }, progress: { message: '正在更新' } },
    { id: 'update-cancelled', game: 'tskx', state: 'running', scope: { action: 'update' }, progress: { message: '正在更新' } },
  ])
  await poller.poll([
    { id: 'download-1', game: 'tskx', state: 'done', scope: { action: 'download' }, progress: { message: '本次更新：普通采集' } },
    { id: 'update-failed', game: 'tskx', state: 'failed', scope: { action: 'update' }, progress: { message: '本次更新：失败摘要' } },
    { id: 'update-cancelled', game: 'tskx', state: 'cancelled', scope: { action: 'update' }, progress: { message: '本次更新：取消摘要' } },
  ])
  poller.flushTimers()

  assert.deepEqual(poller.announcements, [])
})

test('TSKX 更新任务按范围显示基础资料或完整资源标签', () => {
  const label = loadFunction('skDownloadLabel', {
    skTaskTargets: () => ({ ids: [], names: [], story: false }),
  })
  assert.equal(label({ scope: { action: 'update', update_mode: 'full' } }), '资源更新 · 完整资源')
  assert.equal(label({ scope: { action: 'update', update_mode: 'light' } }), '资源更新 · 基础资料')
  assert.equal(label({ scope: { action: 'refresh_index' } }), '官方清单检查')
  assert.equal(label({ scope: { action: 'download', kinds: ['story'] } }), '剧情')
  assert.equal(label({ scope: { action: 'download', kinds: ['story', 'voice', 'bg'] } }), '剧情',
    '剧情任务带语音类别时仍显示剧情')
  assert.equal(label({ scope: { action: 'download', kinds: ['voice'] } }), '语音')
})

test('TSKX 任务目标忽略剧情章节的立绘依赖，单章任务带角色名与跳转', () => {
  const targets = loadFunction('skTaskTargets', {
    SK_BY_ID: { 1001003: { name: 'フィオナ' } },
    skChapterTitleByAsset: () => '',
  })
  const chapter = targets({
    kinds: ['story', 'chara', 'voice'],
    groups: ['1001003', 'ch_1001001', 'ch_1001003', 'st_1001003'],
  })
  assert.deepEqual(Array.from(chapter.ids), ['1001003'],
    '剧情任务只把裸资源名当目标，ch_/st_ 立绘组是依赖')
  assert.deepEqual(Array.from(chapter.names), ['フィオナ'])
  assert.equal(chapter.story, true)
  assert.equal(chapter.storyAsset, '')

  const sprites = targets({
    kinds: ['chara'],
    groups: ['ch_1001003', 'sd_1001003'],
  })
  assert.deepEqual(Array.from(sprites.ids), ['1001003'], '只有立绘组时仍能识别单个角色')
  assert.deepEqual(Array.from(sprites.names), ['フィオナ'])
  assert.equal(sprites.story, false)

  const label = loadFunction('skDownloadLabel', { skTaskTargets: targets })
  assert.equal(label({
    scope: { action: 'download', kinds: ['story', 'chara'], groups: ['1001003', 'ch_1001003'] },
  }), '剧情 · フィオナ')
  assert.equal(label({
    scope: { action: 'download', kinds: ['chara'], groups: ['ch_1001003', 'sd_1001003'] },
  }), '立绘 · フィオナ')
  assert.equal(label({
    scope: {
      action: 'download',
      kinds: ['cutin', 'anim'],
      prefixes: ['Assets/AssetBundles/GachaCharaAnim/HighQuality/general/1001003/'],
    },
  }), '动画 · フィオナ')

  const jump = loadFunction('skTaskJump', { skTaskTargets: targets })({
    state: 'done', scope: { kinds: ['story'], groups: ['1001003', 'ch_1001003'] },
  })
  assert.equal(jump.href, '#/characters/1001003/story')
  assert.equal(jump.label, '查看剧情')

  const chapterTargets = loadFunction('skTaskTargets', {
    SK_BY_ID: {},
    skChapterTitleByAsset: (asset) => (asset === 'StoryEventScenario0001' ? '活动章节' : ''),
  })
  const eventChapter = chapterTargets({
    kinds: ['story'], groups: ['StoryEventScenario0001'],
  })
  assert.equal(eventChapter.ids.length, 0)
  assert.deepEqual(Array.from(eventChapter.names), ['活动章节'])
  assert.equal(eventChapter.story, true)
  assert.equal(eventChapter.storyAsset, 'StoryEventScenario0001')
  const chapterJump = loadFunction('skTaskJump', { skTaskTargets: () => eventChapter })({
    state: 'done', scope: {},
  })
  assert.equal(chapterJump.href, '#/story?storySearch=StoryEventScenario0001')
  assert.equal(chapterJump.label, '查看剧情')
})

test('TSKX 任务卡按本地时间显示时长，进度百分比优先级与范围文本稳定', () => {
  const timeText = loadTaskTimeText()
  const startedAt = '2026-11-16T02:27:00Z'
  const runningNow = Date.parse('2026-11-16T02:30:12Z')
  const startedDate = new Date(startedAt)
  const endedDate = new Date('2026-11-16T02:29:42Z')
  const localStamp = (date) => new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(date)

  assert.equal(timeText({ state: 'running', started_at: startedAt }, runningNow),
    `创建 ${localStamp(startedDate)} · 已耗时 3 分 12 秒`)
  assert.equal(timeText({ state: 'done', started_at: startedAt, ended_at: '2026-11-16T02:29:42Z' }),
    `创建 ${localStamp(startedDate)} → 完成 ${localStamp(endedDate)} · 用时 2 分 42 秒`)
  assert.equal(timeText({ state: 'failed', started_at: startedAt, ended_at: '2026-11-16T02:29:42Z' }),
    `创建 ${localStamp(startedDate)} → 结束 ${localStamp(endedDate)} · 用时 2 分 42 秒`)
  assert.equal(timeText({ state: 'failed', started_at: startedAt }),
    `创建 ${localStamp(startedDate)}`, '服务重启后没有结束时间，不把当前时间算用时长')
  assert.equal(timeText({ state: 'pending' }, runningNow), '刚创建')
  assert.equal(timeText({ state: 'pending', started_at: startedAt }, runningNow), `创建 ${localStamp(startedDate)}`)
  assert.equal(timeText({ state: 'running', started_at: 'bad-date' }, Number.NaN), '刚创建')

  const percent = loadFunction('skTaskProgressPercent')
  const progressText = loadFunction('skTaskProgressText', {
    skLocaleNumber: (value, options) => new Intl.NumberFormat('zh-CN', options).format(value),
  })
  assert.equal(percent({ percent: 12.5, done: 9, total: 10 }), 13, '服务端百分比优先于 done/total')
  assert.equal(percent({ done: 1, total: 4 }), 25)
  assert.equal(percent({ done: 2, total: 0 }), null)
  assert.equal(percent({ percent: null, done: null, total: 4 }), null)
  assert.equal(percent(null), null)
  assert.equal(progressText({ bytesDone: 1048576, bytesTotal: 4194304, done: 3, total: 7 }),
    '已下载 1.0 MB / 4.0 MB · 3 / 7 条')
  assert.equal(progressText({}), '等待进度')
  assert.equal(progressText({ bytesDone: null, done: null, total: 7 }), '等待进度')

  const [row] = renderTskxTasks([{
    id: 'task-time-progress', game: 'tskx', state: 'done',
    scope: { action: 'download', groups: ['voice-a', 'voice-b'] },
    started_at: startedAt, ended_at: '2026-11-16T02:29:42Z',
    progress: { percent: 42, done: 3, total: 7, bytesDone: 1048576, bytesTotal: 4194304, message: '已完成' },
  }])
  assert.equal(taskNodesByClass(row, 'sk-task-time')[0].textContent,
    `创建 ${localStamp(startedDate)} → 完成 ${localStamp(endedDate)} · 用时 2 分 42 秒`)
  assert.equal(taskNodesByClass(row, 'sk-task-pct')[0].textContent, '42%')
  assert.equal(taskNodesByClass(row, 'sk-task-bar')[0].value, 42)
  assert.equal(taskNodesByClass(row, 'sk-task-count')[0].textContent, '已下载 1.0 MB / 4.0 MB · 3 / 7 条')
  assert.equal(taskNodesByClass(row, 'sk-task-scope').length, 0, '普通下载不再列原始技术组名')
  const [updateRow] = renderTskxTasks([{
    id: 'update-range', game: 'tskx', state: 'done', scope: { action: 'update', update_mode: 'light' },
  }])
  assert.equal(taskNodesByClass(updateRow, 'sk-task-scope')[0].textContent, '范围 基础资料')
  assert.match(CSS, /\.sk-task-bar\s*\{[^}]*width:\s*100%/u, '任务进度轨道占满卡片可用宽度')

  const [waitingRow] = renderTskxTasks([{ id: 'waiting', game: 'tskx', state: 'pending' }])
  assert.equal(taskNodesByClass(waitingRow, 'sk-task-bar')[0].value, 0, '未知进度显示为空轨道，不显示不确定动画')
  assert.equal(taskNodesByClass(waitingRow, 'sk-task-pct')[0].textContent, '—')
})

test('TSKX 任务抽屉设置字段、当前保留天数回填与保存反馈在面板内', () => {
  assert.match(HTML, /id="skTaskWorkers" name="downloadWorkers" type="number" min="1" max="32" step="1"/u)
  assert.match(HTML, /id="skTaskWorkers"[^>]*placeholder="16…"/u)
  assert.match(HTML, /<select class="sk-set-input" id="skTaskRetention" name="taskRetentionDays"[\s\S]*?value="3"[\s\S]*?value="7"[\s\S]*?value="30"/u)
  assert.match(HTML, /id="skTaskSettingsHint" role="status" aria-live="polite"/u)
  assert.match(HTML, /<div class="sk-task-setting">\s*<label for="skTaskWorkers">下载并发<\/label>\s*<span class="sk-task-setting-control">/u)
  assert.match(HTML, /<button class="sk-mini-btn" id="skTaskWorkersSave" type="button">保存并发<\/button>/u)
  assert.doesNotMatch(HTML, /<label class="sk-task-setting"[\s\S]*?id="skTaskWorkersSave"/u,
    '操作按钮不嵌套在 label 中')
  assert.match(functionSource('skOpenTaskSheet'), /skLoadSettings\(\)\.then\(skFillTaskSettings\)/u)
  assert.match(functionSource('skFillTaskSettings'), /data-sk-current-retention/u)
  assert.match(functionSource('skFillTaskSettings'), /retentionSelect\.value = String\(retention\)/u)
  assert.match(functionSource('skPostTaskSettings'), /fetch\("\/api\/settings"[\s\S]*method: "POST"/u)
  assert.match(functionSource('skSaveTaskWorkers'), /workers < 1 \|\| workers > 32/u)
  assert.match(functionSource('skSaveTaskWorkers'), /已保存，对之后开始的下载生效/u)
  assert.match(functionSource('skSaveTaskWorkers'), /skSetTaskSettingsHint\("保存失败：/u)
  assert.match(functionSource('skSaveTaskRetention'), /skSetTaskSettingsHint\("保存失败：/u)
})

test('TSKX 远程模式隐藏管理入口，直接触发也不访问管理接口', async () => {
  const dock = { hidden: false }
  const tools = ['story', 'characters'].map((mod) => ({ hidden: false, getAttribute: () => mod }))
  const sync = loadFunction('skSyncManagementTools', {
    skIsLocal: false, $: () => dock, $$: () => tools,
  })
  for (const [mod, detail] of [['story', false], ['characters', false], ['characters', true]]) {
    sync(mod, detail)
    assert.equal(dock.hidden, true)
    assert.ok(tools.every((tool) => tool.hidden))
  }
  const localSync = loadFunction('skSyncManagementTools', {
    skIsLocal: true, $: () => dock, $$: () => tools,
  })
  localSync('story', false)
  assert.equal(dock.hidden, false)
  assert.deepEqual(tools.map((tool) => tool.hidden), [false, true])
  localSync('characters', true)
  assert.equal(dock.hidden, true)
  assert.deepEqual(tools.map((tool) => tool.hidden), [true, false])
  assert.match(CSS, /html\[data-remote="1"\] :is\(\.sk-topbar, \.sk-chapter-dl:not\(\.is-done\)\)/u)
  assert.match(HTML, /id="skTaskSettings" hidden/u)

  const forbidden = () => assert.fail('远程管理入口不应进入请求或打开弹窗')
  const context = { skIsLocal: false, fetch: forbidden, listTasks: forbidden, startTask: forbidden, $: forbidden }
  for (const name of ['skRefreshTasks', 'skOpenTaskSheet', 'skStartDownload', 'skOpenBatchSheet', 'skOpenImport', 'skStartBatchPayloads', 'skRetryTask', 'skOpenSettingsSheet']) {
    await loadFunction(name, context)({})
  }
  for (const name of ['skPostUpdateAction', 'skLoadSettings', 'skPostTaskSettings']) {
    await assert.rejects(loadFunction(name, context)({}), /远程设备只读观看/u)
  }
})

test('任务与语音列表由滚动事件缓存位置，渲染时不读取布局状态', () => {
  const taskRender = functionSource('skRenderTasks')
  const voiceRender = functionSource('skRenderVoiceList')
  assert.match(taskRender, /var scrollTop = skTaskListScrollTop/u)
  assert.match(taskRender, /body\.scrollTop = scrollTop/u)
  assert.match(voiceRender, /list\.scrollTop = skVoiceListScrollTop/u)
  assert.doesNotMatch(taskRender, /\.scrollTop\s*(?!\s*=)/u)
  assert.doesNotMatch(voiceRender, /\.scrollTop\s*(?!\s*=)/u)

  const taskState = { skTaskListScrollTop: 0 }
  const taskScroll = loadHandler('$("#skTaskSheetBody").addEventListener("scroll", function ', taskState)
  taskScroll({ currentTarget: { scrollTop: 216 } })
  assert.equal(taskState.skTaskListScrollTop, 216)

  const voiceState = { skVoiceListScrollTop: 0 }
  const voiceScroll = loadHandler('$("#skVoiceList").addEventListener("scroll", function ', voiceState)
  voiceScroll({ currentTarget: { scrollTop: 384 } })
  assert.equal(voiceState.skVoiceListScrollTop, 384)
})

test('TSKX 并发与保留设置回填、请求体、非法输入和失败回滚符合接口契约', async () => {
  const workers = createTaskElement('input')
  const retention = createTaskElement('select')
  retention.value = '7'
  const fillState = {
    $: (selector) => ({ '#skTaskWorkers': workers, '#skTaskRetention': retention })[selector] || null,
    document: { createElement: createTaskElement },
    skTaskRetentionSavedValue: '7',
  }
  const fill = loadFunction('skFillTaskSettings', fillState)
  fill({ downloadWorkers: 8, taskRetentionDays: 14 })
  assert.equal(workers.value, '8')
  assert.equal(retention.value, '14')
  assert.equal(retention.querySelector('[data-sk-current-retention]').textContent, '14 天（当前）')
  fill({ downloadWorkers: null, taskRetentionDays: null })
  assert.equal(workers.value, '16', '非法旧值回退到已定缺省值')
  assert.equal(retention.value, '7')
  assert.equal(retention.querySelector('[data-sk-current-retention]'), null)

  const requests = []
  const post = loadFunction('skPostTaskSettings', {
    skIsLocal: true,
    fetch(url, options) {
      requests.push({ url, options })
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ downloadWorkers: 8, taskRetentionDays: 14 }) })
    },
    JSON,
  })
  const response = await post({ downloadWorkers: 8 })
  assert.equal(requests[0].url, '/api/settings')
  assert.equal(requests[0].options.method, 'POST')
  assert.equal(requests[0].options.credentials, 'same-origin')
  assert.deepEqual(JSON.parse(requests[0].options.body), { downloadWorkers: 8 })
  assert.equal(response.taskRetentionDays, 14)

  const errorPost = loadFunction('skPostTaskSettings', {
    skIsLocal: true,
    fetch() {
      return Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({ detail: '设置值无效' }) })
    },
    JSON,
  })
  await assert.rejects(errorPost({ taskRetentionDays: 2 }), /设置值无效/u)

  let focused = 0
  workers.value = '0'
  workers.focus = () => { focused += 1 }
  let busy = false
  let message = ''
  let workerCalls = 0
  const saveWorkers = loadFunction('skSaveTaskWorkers', {
    $: (selector) => ({ '#skTaskWorkers': workers })[selector] || null,
    skTaskSettingsBusy: false,
    skSetTaskSettingsHint(value) { message = value },
    skSetTaskSettingsBusy(value) { busy = value; workers.disabled = value },
    skPostTaskSettings() { workerCalls += 1; return Promise.resolve({}) },
    skFillTaskSettings() {},
    Promise,
  })
  await saveWorkers()
  assert.equal(workerCalls, 0)
  assert.equal(focused, 1)
  assert.match(message, /1-32/u)

  retention.value = '30'
  let retentionBusy = false
  const saveRetention = loadFunction('skSaveTaskRetention', {
    $: (selector) => ({ '#skTaskRetention': retention })[selector] || null,
    skTaskSettingsBusy: false,
    skTaskRetentionSavedValue: '7',
    skSetTaskSettingsHint(value) { message = value },
    skSetTaskSettingsBusy(value) { retentionBusy = value; retention.disabled = value },
    skPostTaskSettings: () => Promise.reject(new Error('HTTP 400')),
    skFillTaskSettings() {},
    Promise,
  })
  await saveRetention()
  assert.equal(retention.value, '7', '保存失败时恢复最近一次已知的有效值')
  assert.equal(retentionBusy, false)
  assert.match(message, /保存失败：HTTP 400。请检查设置或本机服务状态后重试。/u)
})

test('TSKX 下载任务使用居中弹窗，列表在弹窗内滚动', () => {
  const rule = CSS.match(/#skTaskSheet\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(rule, /top:\s*50%/u)
  assert.match(rule, /right:\s*auto/u)
  assert.match(rule, /bottom:\s*auto/u)
  assert.match(rule, /left:\s*50%/u)
  assert.match(rule, /transform:\s*translate\(-50%,\s*-50%\)/u)
  assert.match(rule, /border-radius:\s*14px/u)
  assert.doesNotMatch(rule, /border-radius:\s*14px 14px 0 0/u, '不再保留底部抽屉的圆角')
  assert.match(rule, /max-height:\s*min\(86dvh,\s*900px\)/u)
  assert.match(CSS, /@keyframes skDialogIn\s*\{[\s\S]*?translate\(-50%,\s*-50%\)/u)

  const bodyRule = CSS.match(/#skTaskSheet > #skTaskSheetBody\s*\{([^}]*)\}/u)?.[1] || ''
  assert.match(bodyRule, /flex:\s*1 1 auto/u, '任务列表占据弹窗剩余高度')
  assert.match(bodyRule, /padding:\s*12px 20px 20px/u)
})

test('更新任务重试保留游戏范围语义，基础资料不再升级为完整资源', async () => {
  const requests = []
  const messages = []
  const retry = loadFunction('skRetryTask', {
    skIsLocal: true,
    SK_DL_GAME: 'tskx',
    skPostUpdateAction(game, action, payload) {
      requests.push({ game, action, payload })
      return Promise.resolve({})
    },
    toast(message) { messages.push(message) },
    skUpdateDock: null,
    skRefreshTasks() {},
  })

  retry({ game: 'tskx', scope: { action: 'update', update_mode: 'full' } }, false)
  await Promise.resolve()
  assert.deepEqual(JSON.parse(JSON.stringify(requests[0])), { game: 'tskx', action: 'apply', payload: { confirm: 'tskx', mode: 'full' } })
  assert.equal(messages[0], '已按完整资源重新发起更新')

  retry({ game: 'tskx', scope: { action: 'update', update_mode: 'light' } }, false)
  await Promise.resolve()
  assert.deepEqual(JSON.parse(JSON.stringify(requests[1])), { game: 'tskx', action: 'apply', payload: { confirm: 'tskx', mode: 'light' } })
  assert.equal(messages[1], '已按基础资料重新发起更新')

  retry({ game: 'dotabyss', scope: { action: 'update', update_mode: 'light' } }, false)
  await Promise.resolve()
  assert.deepEqual(JSON.parse(JSON.stringify(requests[2])), { game: 'dotabyss', action: 'apply', payload: { confirm: 'dotabyss', mode: 'light' } })
  assert.equal(messages[2], '已按基础资料重新发起更新')

  retry({ game: 'dotabyss', scope: { action: 'update', update_mode: 'full' } }, false)
  await Promise.resolve()
  assert.deepEqual(JSON.parse(JSON.stringify(requests[3])), { game: 'dotabyss', action: 'apply', payload: { confirm: 'dotabyss', mode: 'full' } })
  assert.equal(messages[3], '已按完整资源重新发起更新')
})

test('TSKX 任务抽屉:失败、取消和普通进度消息仍按原样展示', () => {
  const prefix = '本次更新：新增角色 星见'
  const samples = [
    { id: 'failed', state: 'failed', scope: { action: 'update' }, progress: { total: 2, done: 1, percent: 50, message: prefix }, error: '更新失败原因' },
    { id: 'cancelled', state: 'cancelled', scope: { action: 'update' }, progress: { total: 2, done: 1, percent: 50, message: prefix } },
    { id: 'running', state: 'running', scope: { action: 'update' }, progress: { total: 2, done: 1, percent: 50, message: '正在下载剧情资源' } },
  ].map((task) => ({ game: 'tskx', ...task }))

  for (const task of samples) {
    const [row] = renderTskxTasks([task])
    assert.equal(taskNodesByClass(row, 'sk-task-summary').length, 0, task.id + ' 不拆摘要')
    assert.equal(taskNodesByClass(row, 'sk-task-msg')[0].textContent, task.progress.message, task.id + ' 保留原消息')
  }
  const [failedRow] = renderTskxTasks([samples[0]])
  assert.equal(taskNodesByClass(failedRow, 'sk-task-error')[0].textContent, '更新失败原因')
  const failedActions = taskNodesByClass(failedRow, 'sk-task-cancel')
  const retries = failedActions.filter((node) => node.getAttribute('data-sk-action') === 'retry')
  assert.equal(retries.length, 1, '失败的更新任务提供重试')
  assert.equal(retries[0].textContent, '重试更新')
  assert.equal(failedActions.some((node) => node.getAttribute('data-sk-action') === 'rollback'), false,
    '失败更新不再提供回滚入口')
})

test('TSKX 更新摘要使用页面任务列表样式并允许窄屏长文本换行', () => {
  const dockCss = readFileSync(new URL('../../viewer/app/core/game-update-dock.css', import.meta.url), 'utf8')
  const summary = CSS.match(/\.sk-task-summary\s*\{([^}]*)\}/u)?.[1] || ''
  const title = CSS.match(/\.sk-task-summary-title\s*\{([^}]*)\}/u)?.[1] || ''
  const line = CSS.match(/\.sk-task-summary-line\s*\{([^}]*)\}/u)?.[1] || ''

  assert.doesNotMatch(dockCss, /\.gud-task-summary(?:-[\w-]+)?\s*\{/u, '共享更新坞不再承载 TSKX 摘要样式')
  assert.match(summary, /display:\s*grid/u)
  assert.match(summary, /min-width:\s*0/u)
  assert.match(summary, /border-inline-start:\s*2px solid var\(--line-strong\)/u)
  assert.match(title, /font-weight:\s*600/u)
  assert.match(title, /color:\s*var\(--fg\)/u)
  assert.match(line, /min-width:\s*0/u)
  assert.match(line, /overflow-wrap:\s*anywhere/u, '长内容在桌面和窄屏均可折行')
  assert.match(line, /color:\s*var\(--fg-muted\)/u)
  assert.doesNotMatch(summary + title + line, /(?:^|[;\s])width:\s*\d/mu, '摘要不设置固定宽度')
})

test('R18 剧情用章节静帧首帧作封面，切回普通集立即销毁', () => {
  const entries = [
    { key: 'spine/st_1002002/st_1002002.skel', group: 'st_1002002', files: [{ role: 'skel' }] },
    { key: 'spine/st_1002002/st_1002002.atlas', group: 'st_1002002', files: [{ role: 'atlas' }] },
    { key: 'spine/st_1002002/st_1002002.png', group: 'st_1002002', files: [{ role: 'texture' }] },
  ]
  const still = loadFunction('skStillUrls', {
    SK_ASSET_BASE: '/lib/tskx/',
    SK_INDEX: { entries },
    entryUrl: (base, entry, role) => `${base}${entry.key}#${role}`,
  })
  const stillUrls = still('st_1002002')
  assert.equal(stillUrls.skelUrl, '/lib/tskx/spine/st_1002002/st_1002002.skel#skel')
  assert.equal(stillUrls.atlasUrl, '/lib/tskx/spine/st_1002002/st_1002002.atlas#atlas')
  assert.deepEqual(JSON.parse(JSON.stringify(stillUrls.imageUrls)), ['/lib/tskx/spine/st_1002002/st_1002002.png#texture'])
  assert.equal(still(''), null)
  assert.equal(still('st_unknown'), null, '静帧缺骨架时不伪造封面')

  const stillName = loadFunction('skStoryStillName', {})
  assert.equal(
    stillName({ storyChapter: { chapterAsset: '1002002', assets: { still: ['st_1002002'] } } }, { r18: true }),
    'st_1002002',
    '有静帧表时直接用',
  )
  assert.equal(
    stillName({ storyChapter: { chapterAsset: '1004007', assets: { still: [] } } }, { r18: true }),
    'st_1004007',
    '新角色 still 为空时按章节号补出静帧组',
  )
  assert.equal(stillName({ storyChapter: { assets: { still: [] } } }, { r18: true }), '', '推不出章节号时返回空串')

  const mount = functionSource('skMountStoryCover')
  assert.match(mount, /if \(!episode \|\| !episode\.r18 \|\| !char \|\| !char\.storyChapter\) return;/u)
  assert.match(mount, /var name = skStoryStillName\(char, episode\);/u)
  assert.match(mount, /stage\.insertBefore\(box, stage\.firstChild\)/u)
  assert.match(mount, /stage\.classList\.add\("has-cover"\)/u)
  assert.match(mount, /fit:\s*"stage"/u)
  assert.match(mount, /paused:\s*true/u)
  assert.match(mount, /if \(firstCut\) handle\.play\(firstCut, false\);/u)
  assert.match(mount, /handle\.setPaused\(true\)/u)

  const clear = functionSource('skClearStoryCover')
  assert.match(clear, /skStoryCoverToken \+= 1/u)
  assert.match(clear, /skStoryCoverSpine\.destroy/u)
  assert.match(clear, /old\.remove\(\)/u)
  assert.match(clear, /classList\.remove\("has-cover"\)/u)

  const select = functionSource('skSelectStory')
  assert.match(select, /skMountStoryCover\(char, episode\)/u)
  assert.match(select, /skClearStoryCover\(\)/u)
  assert.match(CSS, /\.sk-story-stage \.sk-story-cover-bg\s*\{[^}]*position:\s*absolute[^}]*inset:\s*0/u)
  assert.match(CSS, /\.sk-story-stage \.sk-story-cover-bg::after\s*\{[^}]*linear-gradient\(180deg, rgba\(3, 8, 36, \.62\)/u)

  const detail = functionSource('skRenderDetailStory')
  assert.match(detail, /var stillName = episode\.r18 \? skStoryStillName\(char, episode\) : "";/u)
  assert.match(
    detail,
    /if \(stillName\) \{[\s\S]*?btn\.classList\.add\("has-cover"\)[\s\S]*?item\.classList\.add\("has-cover"\)/u,
    '封面行样式挂到整张卡片上',
  )
  assert.doesNotMatch(detail, /sk-story-download|skDownloadEpisode/u, '封面列表不再渲染逐集下载按钮')
  assert.match(detail, /skMountStoryListCover\(btn, stillName\)/u)
  assert.match(detail, /skClearStoryListCovers\(\);/u)
  assert.match(functionSource('skSelectStory'), /item\.classList\.toggle\("is-active", i === index\)/u)

  const listMount = functionSource('skMountStoryListCover')
  assert.match(listMount, /row\.querySelector\("\.sk-story-cover"\)/u)
  assert.match(listMount, /fit:\s*"stage"/u)
  assert.match(listMount, /paused:\s*true/u)
  assert.match(listMount, /height:\s*40/u, '列表封面按缩略图高度兜底')
  assert.match(functionSource('skClearStoryListCovers'), /skStoryListCovers = \[\]/u)
  assert.match(CSS, /\.sk-story-row\.has-cover\s*\{[^}]*grid-template-columns:\s*76px/u)
  assert.match(
    CSS,
    /\.sk-media-side \.sk-story-row\.has-cover\s*\{[^}]*grid-template-columns:\s*64px[^}]*grid-template-areas:\s*"cover info play"/u,
    '侧栏封面缩成缩略图，标题拿主要宽度',
  )
  assert.match(CSS, /\.sk-media-side \.sk-story-row\.has-cover \.sk-story-cover\s*\{[^}]*width:\s*64px/u)
  assert.match(
    CSS,
    /\.sk-media-side \.sk-story-info strong\s*\{[^}]*display:\s*flex[^}]*overflow:\s*visible/u,
    '侧栏剧情标题按内容换行，不再用行数裁切',
  )
  assert.doesNotMatch(CSS, /\.sk-media-side \.sk-story-info strong\s*\{[^}]*-webkit-line-clamp/u)
  assert.match(CSS, /\.sk-media-side \.sk-story-name\s*\{[^}]*overflow-wrap:\s*anywhere/u)
  assert.doesNotMatch(
    CSS,
    /\.sk-media-side \.sk-story-row\.has-cover \.sk-story-info strong\s*\{[^}]*-webkit-line-clamp/u,
    '封面行标题也完整显示',
  )
  assert.match(CSS, /\.sk-media-side \.sk-story-list\s*\{\s*align-content:\s*start;\s*\}/u, '条目少时不再把行拉满外框')
  assert.match(
    CSS,
    /\.sk-story-stage \.sk-play\s*\{[^}]*position:\s*relative[^}]*z-index:\s*4[^}]*width:\s*62px/u,
    '静帧封面不能盖住舞台播放键',
  )
  assert.match(CSS, /\.sk-story-stage \.sk-story-cover-bg\s*\{[^}]*pointer-events:\s*none/u)
})

test('R18 集统一显示第♥話，场景副标题只留作搜索词', () => {
  const map = loadFunction('skMapEpisode', {
    SK_HSTORY_TITLES: null,
    skChapterTitleText: loadFunction('skChapterTitleText', {}),
    skStoryProgramPresent: () => true,
  })
  const titleText = loadFunction('skEpisodeTitleText', {})

  const r18 = map({
    id: '1067002:adult',
    chapterAsset: '1067002',
    scenarioNo: '第♥話',
    title: '聖沙とリゾートラブラブ寝側位',
    label: 'adult',
    r18: true,
    playable: true,
  })
  assert.equal(r18.t, '第♥話', '列表与舞台只显示话数')
  assert.equal(r18.title, '聖沙とリゾートラブラブ寝側位', '原始副标题保留给搜索')
  assert.equal(titleText(r18), '第♥話')

  const normal = map({ scenarioNo: '第1話', title: '新たな誓い', r18: false })
  assert.equal(titleText(normal), '第1話 · 新たな誓い')
  assert.equal(titleText(map({ scenarioNo: '第1話', title: '', r18: false })), '第1話')

  assert.match(functionSource('skRenderDetailStory'), /var rowTitle = skEpisodeTitleText\(episode\)/u)
  assert.match(functionSource('skSelectStory'), /#skStoryNow"\)\.textContent = skEpisodeTitleText\(episode\)/u)
  assert.match(functionSource('skRenderStage'), /#skStageTitle"\)\.textContent = skEpisodeTitleText\(episode\)/u)
})

test('集标题的占位文案不显示，退回话数', () => {
  const map = loadFunction('skMapEpisode', {
    SK_HSTORY_TITLES: null,
    skChapterTitleText: loadFunction('skChapterTitleText', {}),
    skStoryProgramPresent: () => true,
  })
  const placeholder = map({
    id: 'BossrushEventScenario0003:1',
    chapterAsset: 'BossrushEventScenario0003',
    scenarioNo: '待补全',
    title: '待补全',
    label: '',
    r18: false,
    playable: true,
  })
  assert.equal(placeholder.t, '第1話')
  assert.equal(placeholder.scenarioNo, '')
  assert.equal(placeholder.title, '')
})

test('语音视图每行都有独立播放入口，行高亮与播放态同步', () => {
  assert.doesNotMatch(HTML, /sk-voice-player|skVoicePlay|skWave|skVoiceTime/u, '语音区不再有独立播放框')
  assert.match(HTML, /<div class="sk-voice-filters" id="skVoiceFilters" role="group" aria-label="语音分类"><\/div>/u)
  assert.match(HTML, /<div class="sk-voice-list" id="skVoiceList"><\/div>/u)
  assert.ok(HTML.indexOf('id="skVoiceFilters"') < HTML.indexOf('id="skVoiceList"'))
  assert.doesNotMatch(JS, /skSyncVoiceTime|skRenderWave|skFormatClock|SK_PLAY_SVG_LG|SK_PAUSE_SVG_LG/u,
    '播放框专属的时间轴、波形与大图标逻辑一并删除')

  const detail = functionSource('skRenderDetail')
  assert.match(detail, /skRenderVoiceList\(char\)/u)
  assert.match(detail, /if \(!skDetailChar \|\| skDetailChar\.id !== char\.id\)\s*\{\s*skVoiceCategoryFilter = "all";/u,
    '切换角色时重置分类，同角色重载保留当前分类')
  const voiceList = functionSource('skRenderVoiceList')
  assert.match(voiceList, /pick\.className = "sk-vrow-main"/u)
  assert.match(voiceList, /pick\.setAttribute\("aria-pressed", String\(index === skDetailVoice\)\)/u)
  assert.match(voiceList, /pick\.addEventListener\("click", function \(\) \{ skPlayVoice\(index\); \}\)/u,
    '点击行主按钮直接播放或打断当前语音')
  assert.match(voiceList, /play\.className = "sk-vrow-play"/u)
  assert.match(voiceList, /play\.addEventListener\("click", function \(\) \{ skPlayVoice\(index\); \}\)/u)
  const playVoiceSource = functionSource('skPlayVoice')
  assert.match(playVoiceSource, /if \(!sameTrack\) skSelectVoice\(index\)/u, '切到另一条语音时重新挂载音源')
  assert.match(playVoiceSource, /skAudio\.pause\(\)/u, '正在播放同一条语音时允许暂停')
  assert.match(JS, /row\.classList\.toggle\("is-playing", rowPlaying\)/u)
  assert.match(JS, /button\.setAttribute\("aria-label", rowPlaying \? "暂停这条语音" : "播放这条语音"\)/u)
  assert.match(CSS, /\.sk-vrow-play\s*\{/u)
  assert.match(CSS, /\.sk-vrow\.is-playing/u)
  assert.match(CSS, /#skVoicePanel \.sk-vrow\s*\{[^}]*content-visibility:\s*auto/u)
  assert.doesNotMatch(voiceList, /var scrollTop = list\.scrollTop/u, '渲染不读取布局状态')

  const tracks = [
    { title: '问候', url: '/voice/1.mp3', fileState: 'ready' },
    { title: '缺文件', url: '', fileState: 'broken' },
  ]
  const selected = []
  const toasts = []
  let played = 0
  const audio = { paused: true, src: '', play() { played += 1; this.paused = false; return Promise.resolve() } }
  const playVoice = loadFunction('skPlayVoice', {
    skDetailVoice: -1,
    skAudio: audio,
    skVoiceOf: (index) => tracks[index] || null,
    skSelectVoice: (index) => { selected.push(index); audio.src = tracks[index].url || '' },
    toast: (message) => toasts.push(message),
  })
  playVoice(0)
  assert.deepEqual(selected, [0])
  assert.equal(played, 1)

  playVoice(1)
  assert.equal(played, 1, '缺文件的条目不会调用播放')
  assert.match(toasts.at(-1), /缺少音频文件/u)

  let paused = 0
  const toggleAudio = { paused: false, src: '/voice/1.mp3', play() {}, pause() { paused += 1; this.paused = true } }
  const toggleVoice = loadFunction('skPlayVoice', {
    skDetailVoice: 0,
    skAudio: toggleAudio,
    skVoiceOf: (index) => tracks[index] || null,
    skSelectVoice: () => assert.fail('同一首语音不应重新选择'),
    toast: () => {},
  })
  toggleVoice(0)
  assert.equal(paused, 1, '再次点击同一行会暂停')

  const rows = [0, 1].map((index) => {
    const classes = new Set()
    return {
      classes,
      getAttribute: (name) => (name === 'data-voice-index' ? String(index) : null),
      classList: {
        toggle(name, on) { if (on) classes.add(name); else classes.delete(name) },
      },
    }
  })
  const buttons = rows.map(() => ({
    innerHTML: '',
    attrs: {},
    setAttribute(key, value) { this.attrs[key] = value },
  }))
  rows.forEach((row, index) => { row.querySelector = () => buttons[index] })
  const syncPlayback = loadFunction('skSyncVoicePlayback', {
    skAudio: { paused: false, src: '/voice/2.mp3' },
    skDetailVoice: 1,
    SK_PAUSE_SVG: '<pause>',
    SK_PLAY_SVG: '<play>',
    $: (selector, scope) => (scope ? scope.querySelector(selector) : {}),
    $$: (selector) => (selector === '.sk-vrow' ? rows : []),
  })
  syncPlayback()
  assert.equal(rows[0].classes.has('is-playing'), false)
  assert.equal(rows[1].classes.has('is-playing'), true)
  assert.equal(buttons[0].attrs['aria-label'], '播放这条语音')
  assert.equal(buttons[0].innerHTML, '<play>')
  assert.equal(buttons[1].attrs['aria-label'], '暂停这条语音')
  assert.equal(buttons[1].innerHTML, '<pause>')
})

test('语音分类按标题计数、按分类分组，筛选只重绘列表', () => {
  const category = loadFunction('skVoiceCategory')
  assert.equal(category('ホーム：待機'), 'home')
  assert.equal(category('タイトルコール'), 'greeting')
  assert.equal(category('自己紹介'), 'greeting')
  assert.equal(category('LVアップ'), 'growth')
  assert.equal(category('攻撃ボイス'), 'battle')
  assert.equal(category('vo_c1001001001'), 'other')
  assert.equal(category('ホーム：攻撃'), 'home', '主页前缀的优先级高于战斗词匹配')
  assert.equal(category({ id: 'vo_c1090003_0003', title: '未命名语音（0003）' }), 'greeting')
  assert.equal(category({ id: 'vo_c1090003_0016', title: '未命名语音（0016）' }), 'battle')
  assert.equal(category({ id: 'vo_c1090003_0026', title: '未命名语音（0026）' }), 'battle')
  assert.equal(category({ id: 'vo_c1090003_0045', title: '未命名语音（0045）' }), 'growth')
  assert.equal(category({ id: 'vo_c1090003_0048', title: '未命名语音（0048）' }), 'growth', '登录奖励在主页段里，仍归养成')
  assert.equal(category({ id: 'vo_c1090003_0064', title: '未命名语音（0064）' }), 'growth', '职位决定在主页段里，仍归养成')
  assert.equal(category({ id: 'vo_c1090003_0044_2', title: '未命名语音（0044_2）' }), 'growth')
  assert.equal(category({ id: 'vo_c1090003_0067', title: '未命名语音（0067）' }), 'home')
  assert.equal(category({ id: 'vo_c1090003_0086', title: '未命名语音（0086）' }), 'home')
  assert.equal(category({ id: 'vo_c1090003_0900', title: '未命名语音（0900）' }), 'battle')
  assert.equal(category({ id: 'vo_c1090003_9999', title: '未命名语音（9999）' }), 'other')
  assert.equal(category({ id: 'not-a-voice-id', title: '未命名语音（0016）' }), 'other')
  assert.equal(category({ id: 'vo_c1090003_0016', title: '特殊语音' }), 'other', '有名称但规则不认识时留在其他')
  assert.equal(category({ id: 'vo_c1090003_0016', title: '' }), 'battle', '名称为空时仍按槽位兜底')
  assert.equal(category({ id: 'vo_c1090003_0016' }), 'battle', '缺 title 字段时不能把 undefined 当名称')

  const tracks = [
    { title: 'タイトルコール' },
    { title: '自己紹介' },
    ...Array.from({ length: 16 }, (_, index) => ({ title: `ホーム：セリフ ${index + 1}` })),
    ...Array.from({ length: 30 }, (_, index) => ({ title: `攻撃セリフ ${index + 1}` })),
    ...Array.from({ length: 16 }, (_, index) => ({ title: `LVアップ ${index + 1}` })),
  ].map((track, index) => ({ id: `voice-${index}`, url: '', fileState: 'missing', ...track }))
  assert.equal(tracks.length, 64)

  const view = renderTskxVoiceList({ id: '1001001', voiceTracks: tracks }, 20)
  const chips = taskNodesByClass(view.filters, 'sk-chip')
  assert.deepEqual(chips.map((chip) => [chip.getAttribute('data-sk-voice-category'), chip.textContent]), [
    ['all', '全部 64'],
    ['greeting', '问候 2'],
    ['home', '主页 16'],
    ['battle', '战斗 30'],
    ['growth', '养成 16'],
  ])
  const groups = taskNodesByClass(view.list, 'sk-voice-group')
  assert.deepEqual(groups.map((group) => group.getAttribute('data-sk-voice-group')),
    ['greeting', 'home', 'battle', 'growth'])
  assert.deepEqual(groups.map((group) => taskNodesByClass(group, 'sk-voice-group-title')[0].textContent),
    ['问候 2', '主页 16', '战斗 30', '养成 16'])
  for (const row of taskNodesByClass(view.list, 'sk-vrow')) {
    assert.deepEqual(row.children.map((child) => child.className), ['sk-vrow-main', 'sk-vrow-play'])
  }
  assert.equal(taskNodesByClass(view.list, 'sk-vrow').length, 64)
  const selectedRow = taskNodesByClass(view.list, 'sk-vrow').find((row) => row.getAttribute('data-voice-index') === '20')
  assert.ok(selectedRow.className.split(/\s+/u).includes('is-selected'))
  assert.equal(taskNodesByClass(selectedRow, 'sk-vrow-main')[0].getAttribute('aria-pressed'), 'true')

  view.list.scrollTop = 420
  view.state.skVoiceListScrollTop = 420
  chips.find((chip) => chip.getAttribute('data-sk-voice-category') === 'home').listeners.click()
  assert.equal(view.state.skVoiceCategoryFilter, 'home')
  assert.equal(view.state.skVoiceListScrollTop, 0, '切换分类回到列表顶部')
  assert.equal(view.list.scrollTop, 0, '切换分类不保留上一分类的滚动位置')
  assert.equal(taskNodesByClass(view.list, 'sk-voice-group').length, 1)
  assert.equal(taskNodesByClass(view.list, 'sk-voice-group')[0].getAttribute('data-sk-voice-group'), 'home')
  assert.equal(taskNodesByClass(view.list, 'sk-vrow').length, 16)
  assert.equal(taskNodesByClass(view.list, 'sk-vrow-main').some((button) => button.getAttribute('aria-pressed') === 'true'), false,
    '筛选隐藏当前选中音轨，但不切换选择')
  assert.equal(view.state.skDetailVoice, 20, '过滤分类保留当前播放选择')
  assert.equal(view.state.selectVoiceCalls, 0, '筛选不调用 skSelectVoice，不切歌')

  const raw = renderTskxVoiceList({ id: '1001002', voiceTracks: [
    { id: 'vo_c1001002001', title: 'vo_c1001002001', url: '', fileState: 'missing' },
    { id: 'vo_c1001002002', title: 'vo_c1001002002', url: '', fileState: 'missing' },
  ] })
  assert.deepEqual(taskNodesByClass(raw.filters, 'sk-chip')
    .map((chip) => [chip.getAttribute('data-sk-voice-category'), chip.textContent]), [
    ['all', '全部 2'],
    ['other', '其他 2'],
  ])
})

test('未命名图鉴语音在列表里按槽位段归组，不落进其他', () => {
  const tracks = [
    { id: 'vo_c1090003_0001', title: 'タイトルコール' },
    { id: 'vo_c1090003_0003', title: '未命名语音（0003）' },
    { id: 'vo_c1090003_0016', title: '未命名语音（0016）' },
    { id: 'vo_c1090003_0045', title: '未命名语音（0045）' },
    { id: 'vo_c1090003_0067', title: '未命名语音（0067）' },
  ].map((track) => ({ url: '', fileState: 'missing', ...track }))
  const view = renderTskxVoiceList({ id: '1090003', voiceTracks: tracks })
  const chips = taskNodesByClass(view.filters, 'sk-chip')
  assert.deepEqual(chips.map((chip) => [chip.getAttribute('data-sk-voice-category'), chip.textContent]), [
    ['all', '全部 5'],
    ['greeting', '问候 2'],
    ['home', '主页 1'],
    ['battle', '战斗 1'],
    ['growth', '养成 1'],
  ])
  assert.equal(chips.some((chip) => chip.getAttribute('data-sk-voice-category') === 'other'), false)
  assert.deepEqual(taskNodesByClass(view.list, 'sk-voice-group')
    .map((group) => group.getAttribute('data-sk-voice-group')), ['greeting', 'home', 'battle', 'growth'])
})

test('立绘全屏搬移同一舞台，退出后恢复原位置和触发控件焦点', () => {
  const showcase = createTaskElement('div')
  const trigger = createTaskElement('button')
  const button = createTaskElement('button')
  const home = createTaskElement('div')
  const classes = { toggle() {} }
  const document = { activeElement: trigger }
  const column = { insertBefore(el) { el.parentNode = this; document.activeElement = null } }
  document.body = { classList: classes, appendChild(el) { el.parentNode = this; document.activeElement = null } }
  home.parentNode = showcase.parentNode = column
  showcase.classList = classes
  showcase.getBoundingClientRect = () => ({ width: 480, height: 360 })
  trigger.isConnected = true
  trigger.focus = () => { document.activeElement = trigger }
  button.focus = () => { document.activeElement = button }
  const nodes = { '#skShowcase': showcase, '#skPortraitHome': home, '#skZoomMax': button }
  const setMaximized = loadFunction('skSetPortraitMaximized', {
    $: (selector) => nodes[selector], skShowcaseSpine: {}, skPortraitMaximized: false,
    skPortraitReturnFocus: null, document, window: { requestAnimationFrame: (cb) => cb() },
  })

  setMaximized(true)
  assert.equal(showcase.parentNode, document.body)
  assert.equal(document.activeElement, button)
  assert.equal(home.style.height, '360px')
  const keyHandler = JS.match(/document\.addEventListener\("keydown", function \(event\) \{\r?\n    if \(skPortraitMaximized\)/u)
  assert.ok(keyHandler)
  const onKeyDown = loadHandler(keyHandler[0], { skPortraitMaximized: true, skSetPortraitMaximized: setMaximized })
  const escape = { key: 'Escape', preventDefault() { this.defaultPrevented = true } }
  onKeyDown(escape)
  assert.equal(escape.defaultPrevented, true)
  assert.equal(showcase.parentNode, column)
  assert.equal(home.hidden, true)
  assert.equal(document.activeElement, trigger)
})

test('立绘、动画与剧情播放器各有独立全屏开关，Esc 与 F 可退出', () => {
  assert.match(HTML, /id="skZoomMax"[^>]*aria-label="全屏立绘"/u)
  assert.match(HTML, /id="skAnimFs"[^>]*aria-label="全屏动画"/u)
  assert.match(HTML, /id="skPlayerFs"[^>]*aria-label="全屏播放"/u)
  assert.match(JS, /function skSetAnimMaximized\(on, restoreFocus\)/u)
  assert.match(JS, /function skSetPlayerCinema\(on\)/u)
  assert.match(JS, /\$\("#skAnimFs"\)\.addEventListener\("click"/u)
  assert.match(JS, /skPlayerFs\.addEventListener\("click"/u)
  assert.match(JS, /event\.key === "f" \|\| event\.key === "F"/u)
  assert.match(JS, /if \(skAnimMaximized && event\.key === "Escape"\)/u)
  assert.match(CSS, /\.sk-anim-stage\.is-maximized\s*\{[^}]*position:\s*fixed/u)
  assert.match(CSS, /body\.sk-anim-max\s*\{\s*overflow:\s*hidden/u)
  assert.match(CSS, /\.sk-player\.is-cinema \.sk-player-panel\s*\{[^}]*height:\s*100dvh[^}]*grid-template-rows:\s*minmax\(0,\s*1fr\)/u, '全屏面板只留画面一行')
  assert.match(CSS, /\.sk-player\.is-cinema \.sk-player-brand,\s*\.sk-player\.is-cinema \.sk-player-foot\s*\{[^}]*display:\s*none/u, '全屏隐藏标题与页脚')
  assert.match(CSS, /\.sk-player\.is-cinema \.sk-player-stage\s*\{[^}]*width:\s*min\(100%,\s*calc\(100dvh \* 16 \/ 9\)\)/u, '全屏画面按视口高度反推宽度')
  assert.match(CSS, /\.sk-player\.is-cinema \.sk-player-head\s*\{[^}]*position:\s*absolute/u, '全屏操作退到右上角浮层')
  assert.match(JS, /skPlayerCloseText\.textContent = next \? "退出" : "关闭"/u)
})

test('全幅静帧跳过 Screen 与 EF Multiply 调色层，播放器透传该开关', () => {
  assert.match(
    SPINE_JS,
    /if \(skipFrameBlend\) \{[\s\S]*?if \(mode === 3\) return false[\s\S]*?mode === 2 && \/\^EF\\d\*\$\/iu[\s\S]*?\}/u,
    '跳过全部 Screen 层，只跳过 EF 命名的 Multiply 层，保留人物阴影',
  )
  assert.match(ADV_PLAYER_JS, /skipFrameBlend: options\.skipFrameBlend === true/u, 'put 把开关传给 mountSpine')
  assert.match(ADV_PLAYER_JS, /\/\/ 全幅静帧的 Screen 与 EF Multiply 调色层[\s\S]*?skipFrameBlend: true,/u, 'bgevent 挂载时启用')
})

test('角色卡与详情不再显示阵营、定位、稀有度，切换栏与服装列表补头像', () => {
  const card = functionSource('skBuildCard')
  const detail = functionSource('skRenderDetail')

  assert.doesNotMatch(card, /sk-card-rarity|rarityText/u)
  assert.doesNotMatch(detail, /\["阵营"|\["定位"|\["初始稀有度"/u)
  assert.doesNotMatch(detail, /skCharacterFactRows|skDetailFacts/u, '详情不再渲染图鉴事实')
  assert.match(detail, /var visibleUnitName = skVisibleName\(unit\.unitName\) \|\| ""/u,
    '没有服装名时用单位号占位，不拿角色名顶替')
  assert.match(detail, /if \(visibleUnitName\) \{/u, '有服装名时才另起单位号副行')
  assert.match(detail, /avatar\.className = "sk-outfit-avatar"/u)
  assert.match(detail, /unit\.iconUrl/u)
  assert.match(JS, /class="sk-switch-avatar"[\s\S]*?lead\.iconUrl/u)
  assert.match(JS, /planPortrait\.variant === "m0" \? "校服立绘" : "变身立绘"/u)
  assert.match(CSS, /\.sk-switch-mark img,[\s\S]*?object-fit:\s*cover/u)
  assert.match(CSS, /\.sk-outfit-avatar\s*\{[^}]*width:\s*34px[^}]*height:\s*34px/u)
})

test('剧情播放不等待语音表:首句前只发起后台请求', () => {
  const start = JS.indexOf('async function skOpenPlayer(')
  assert.notEqual(start, -1)
  const attach = JS.indexOf('skPlayer = attachPlayer({', start)
  assert.notEqual(attach, -1)
  const beforeAttach = JS.slice(start, attach)
  assert.doesNotMatch(beforeAttach, /await skEnsureAudioTracks\(\)/u, '不能等语音表再挂播放器')
  assert.match(beforeAttach, /skEnsureAudioTracks\(\)\.catch/u, '语音表改后台取，失败不拦播放')
})
