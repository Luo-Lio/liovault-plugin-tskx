import { loadTskxDirectory, loadTskxCharaTable, loadTskxStoryDoc, loadTskxStoryTitles, pickGalleryClips, unitAnimationVariants, unitBookVoice, unitCutinAssets, unitIcon, unitPortrait, unitTransformAssets, unitUniformPortrait } from "./tskx-catalog.js"
import { animationPayload, batchPayloads, buildDownloadPayload, cancelTask, chapterStoryPayload, chaptersStoryPayload, charaStoryPayload, episodeAssetGroups, isGenerationConflictError, listTasks, normalizeBatchPick, refreshIndexPayload, spritePayload, startTask, voicePayload } from "../../core/downloads.js"
import { fetchJson } from "../../core/config.js"
import { mountGameSwitch } from "../../core/game-switch.js"
import { mountGameUpdateDock } from "../../core/game-update-dock.js"
import { createResourceImport, readSessionLocal } from "../../core/resource-import.js"
import { entryUrl } from "../../core/library-view.js"
import { buildCatalog } from "../../core/story-catalog.js"
import { attachPlayer } from "../../core/adv-player.js"
import { backgroundUrl, loadStory, loadStoryCatalog } from "../../core/story.js"
import { theaterStage } from "../../core/native-stage.js"
import { findNativeEntry, loadNativeUi } from "../../core/nativeui.js"
import { assetResolver, audioResolver } from "../../core/stage-assets.js"
import { mountSpine, spineReady } from "../../core/spine-canvas.js"
import { playerStartIndex } from "../../core/story-start.js"
import { mediaElementEntry, registerPausable } from "../../core/media-session.js"
import { showLaunchNoticeOnce } from "../../core/notice.js"

(function () {
  "use strict";

  var root = document.documentElement;
  var skIsLocal = false;
  var SK_THEME_KEY = "sk-theme";
  var SK_MOTION_KEY = "cg-motion";

  function $(selector, context) {
    return (context || document).querySelector(selector);
  }

  function $$(selector, context) {
    return Array.prototype.slice.call((context || document).querySelectorAll(selector));
  }

  function readStore(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  function writeStore(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) {}
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  var toastEl = $("#toast");
  var toastTimer = null;
  var toastHideTimer = null;

  function toast(message) {
    if (!toastEl) return;
    window.clearTimeout(toastTimer);
    window.clearTimeout(toastHideTimer);
    toastEl.textContent = message;
    toastEl.hidden = false;
    window.requestAnimationFrame(function () { toastEl.classList.add("is-on"); });
    toastTimer = window.setTimeout(function () {
      toastEl.classList.remove("is-on");
      toastHideTimer = window.setTimeout(function () { toastEl.hidden = true; }, 220);
    }, 2600);
  }

  function lockBody(locked) {
    document.body.classList.toggle("is-locked", !!locked);
  }

  var themeBtn = $("#themeBtn");
  var themeTimer = null;

  function applyTheme(theme) {
    var next = theme === "dark" ? "dark" : "light";
    root.classList.add("is-theming");
    root.setAttribute("data-theme", next);
    if (themeBtn) {
      themeBtn.setAttribute("aria-pressed", String(next === "light"));
      themeBtn.setAttribute("aria-label", next === "light" ? "切换到深色" : "切换到浅色");
    }
    writeStore(SK_THEME_KEY, next);
    var themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) themeMeta.setAttribute("content", next === "dark" ? "#17152a" : "#f2ebdf");
    window.clearTimeout(themeTimer);
    themeTimer = window.setTimeout(function () { root.classList.remove("is-theming"); }, 460);
  }

  var initialTheme = readStore(SK_THEME_KEY);
  applyTheme(initialTheme === "dark" ? "dark" : "light");

  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      applyTheme(root.getAttribute("data-theme") === "light" ? "dark" : "light");
    });
  }

  var gameSwitchBtn = $("#gameSwitchBtn");
  var gameSwitchMenu = $("#gameSwitchMenu");
  var gameSwitchItems = [];
  if (gameSwitchMenu) {
    mountGameSwitch(gameSwitchMenu, "tskx", {
      item: "game-switch-item",
      icon: "game-switch-icon",
      copy: "game-switch-copy"
    }).then(function (items) {
      gameSwitchItems = items;
    });
  }

  function skOpenGameMenu() {
    if (!gameSwitchMenu || !gameSwitchMenu.hidden) return;
    gameSwitchMenu.hidden = false;
    gameSwitchBtn.setAttribute("aria-expanded", "true");
    if (gameSwitchItems[0]) gameSwitchItems[0].focus();
  }

  function skCloseGameMenu(restoreFocus) {
    if (!gameSwitchMenu || gameSwitchMenu.hidden) return;
    gameSwitchMenu.hidden = true;
    gameSwitchBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) gameSwitchBtn.focus();
  }

  if (gameSwitchBtn && gameSwitchMenu) {
    gameSwitchBtn.addEventListener("click", function () {
      if (gameSwitchMenu.hidden) skOpenGameMenu();
      else skCloseGameMenu(false);
    });
    gameSwitchBtn.addEventListener("keydown", function (event) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        skOpenGameMenu();
      }
    });
    gameSwitchMenu.addEventListener("keydown", function (event) {
      var index = gameSwitchItems.indexOf(document.activeElement);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        if (!gameSwitchItems.length) return;
        event.preventDefault();
        var step = event.key === "ArrowDown" ? 1 : -1;
        gameSwitchItems[(index + step + gameSwitchItems.length) % gameSwitchItems.length].focus();
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseGameMenu(true);
        return;
      }
      if (event.key === "Tab") skCloseGameMenu(false);
    });
    document.addEventListener("click", function (event) {
      if (gameSwitchMenu.hidden) return;
      if (event.target.closest && (event.target.closest("#gameSwitchMenu") || event.target.closest("#gameSwitchBtn"))) return;
      skCloseGameMenu(false);
    });
  }

  var savedMotion = readStore(SK_MOTION_KEY);
  if (savedMotion === "off" ||
      (!savedMotion && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) {
    root.setAttribute("data-motion", "off");
  }

  function parseHash() {
    var raw = window.location.hash.replace(/^#\/?/, "");
    var parts = raw.split("/").filter(Boolean);
    if (parts[0] === "g" && parts[1] === "shining-knight") parts = parts.slice(2);
    if (parts[0] === "characters") {
      var view = parts[2] || "portrait";
      if (view !== "animation" && view !== "voice" && view !== "story") view = "portrait";
      return { name: "game", slug: "shining-knight", module: "characters", id: parts[1] || null, view: view };
    }
    return { name: "game", slug: "shining-knight", module: "story", id: null };
  }


  /* ============================================================
     闪耀星骑士 · 星图档案
     数据来自本机 derived/tskx 文档与代际索引；缺失素材按缺口显示。
     ============================================================ */
  var SK_SLUG = "shining-knight";
  var SK_FAV_KEY = "cg-fav-shining-knight";
  var SK_VIEW_KEY = "cg-sk-view";

  var skApp = $("#skApp");
  var skStory = $("#skStory");
  var skCharacters = $("#skCharacters");
  var skRoster = $("#skRoster");
  var skCharDetail = $("#skCharDetail");
  var skTabs = $$(".sk-tab");
  var skSearch = $("#skSearch");
  var skGrid = $("#skGrid");  var skEmpty = $("#skEmpty");
  var skResults = $("#skResults");
  var skRosterStats = $("#skRosterStats");
  var skChapterSearch = $("#skChapterSearch");
  var skChapterSheetSearch = $("#skChapterSheetSearch");
  var skChapterPagination = $("#skChapterPagination");
  var skChapterSheetPagination = $("#skChapterSheetPagination");
  var skSortDirBtn = $("#skSortDir");
  var skSortDirLabel = $("#skSortDirLabel");
  var skFavOnlyBtn = $("#skFavOnly");
  var skFavOnlyCount = $("#skFavOnlyCount");
  var skFilterBtn = $("#skFilterBtn");
  var skFilterCount = $("#skFilterCount");
  var skInlineFilters = $("#skInlineFilters");
  var skFilterSheet = $("#skFilterSheet");
  var skSheetScrim = $("#skSheetScrim");
  var skFilterBody = $("#skFilterBody");
  var skFilterApply = $("#skFilterApply");
  var skChapterPicker = $("#skChapterPicker");
  var skChapterSheet = $("#skChapterSheet");
  var skChapterScrim = $("#skChapterScrim");
  var skChapterLastFocus = null;
  var skPrevChar = $("#skPrevChar");
  var skNextChar = $("#skNextChar");
  var skDetailDrawerToggle = $("#skDetailDrawerToggle");
  var skDlStory = $("#skDlStory");
  var skDlStoryMenu = $("#skDlStoryMenu");
  var skSwitchBtn = $("#skSwitchBtn");
  var skSwitchPop = $("#skSwitchPop");
  var skSwitchList = $("#skSwitchList");
  var skSwitchSearch = $("#skSwitchSearch");
  var skSwitchCount = $("#skSwitchCount");
  var skSwitchEmpty = $("#skSwitchEmpty");
  var skSwitchNow = $("#skSwitchNow");
  var skSwitchMark = $("#skSwitchMark");
  var skPlayerEl = $("#skPlayer");
  var skPlayerStage = $("#skPlayerStage");
  var skPlayerTitle = $("#skPlayerTitle");
  var skPlayerMeta = $("#skPlayerMeta");
  var skPlayerLoading = $("#skPlayerLoading");
  var skPlayerError = $("#skPlayerError");
  var skPlayerStatus = $("#skPlayerStatus");
  var skPlayerClose = $("#skPlayerClose");
  var skPlayerCloseText = $("#skPlayerCloseText");
  var skPlayerFs = $("#skPlayerFs");
  var skPlayerFsText = $("#skPlayerFsText");
  var skAnimScrim = $("#skAnimScrim");
  var skAnimFs = $("#skAnimFs");
  var skAnimHome = $("#skAnimHome");

  var SK_STAR_SVG = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.6l2.2 4.6 5 .7-3.6 3.5.9 5-4.5-2.4-4.5 2.4.9-5L2.8 7.9l5-.7z"/></svg>';
  var SK_PLAY_SVG = '<svg width="9" height="9" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path d="M7.4 4.6 15.2 10l-7.8 5.4Z"/></svg>';
  var SK_PAUSE_SVG = '<svg width="9" height="9" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><rect x="5.4" y="4.4" width="3.2" height="11.2" rx=".8"/><rect x="11.4" y="4.4" width="3.2" height="11.2" rx=".8"/></svg>';
  var SK_DL_SVG = '<svg width="11" height="11" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 3.2v9.2M6.4 9l3.6 3.6L13.6 9M4 16h12"/></svg>';
  var SK_DONE_SVG = '<svg width="11" height="11" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.4 10.4 8.1 14.1 15.6 6.2"/></svg>';
  var SK_STORY_PAGE_SIZE = 8;

  var SK_STORY_TITLES = new Map();
  var SK_CATALOG = null;
  var SK_NATIVE_SPEC = null;
  var SK_NATIVE_ENTRY = null;
  var SK_ASSETS = null;
  var SK_AUDIO = null;
  // 官方 ADV 名表(derived/tskx/chara-table);没有再退回服装后缀启发式。
  var SK_CHARA_TABLE = null;
  // 章节标题卡的派生规格(derived/tskx/titleband);没有就退化为不画标题卡。
  var SK_TITLEBAND = null;
  var skPlayer = null;
  var skPlayerToken = 0;
  var skPlayerFocus = null;
  // theaterStage 的返回值(含 fit),全屏旋转后要靠它重算缩放。
  var skPlayerStaged = null;
  var SK_PLAYER_INERT = [];

  var SK_CHARS = [];
  var SK_BY_ID = {};
  var SK_CHARACTER_GROUPS = [];
  var skSpriteGroupEntries = null;
  var skSpriteGroupCache = null;
  var skFavSet = new Set();
  var skShowcaseSpine = null;
  var skShowcaseToken = 0;
  var skShowcaseUnit = null;
  var skShowcaseVariant = -1;
  var skPortraitMaximized = false;
  var skPortraitReturnFocus = null;
  var skAnimMaximized = false;
  var skAnimReturnFocus = null;
  var skPlayerCinema = false;
  var skAnimSpine = null;
  // 变身组合播放时，m0（裸体层）叠在 m1（着装层）上面；单独播放仍是 null。
  var skAnimSpineTop = null;
  var skAnimTopLayer = null;
  var skAnimToken = 0;
  var skAnimUnit = null;
  // 当前挂载的骨架键（tf:m1 / tf:m0+m1 / tf:m0 / bc / ex），换源时才重建 WebGL。
  var skAnimMountKey = "";
  var skAnimReady = false;
  var skAnimPending = null;
  var skAnimSources = null;
  var skGalleryPhase = "idle";
  var skGalleryClips = { idle: "", cut: "", cuts: [], outro: "" };
  var skGalleryTopClips = { idle: "", cut: "", cuts: [], outro: "" };
  var skGalleryRows = [];
  var skGalleryLastRow = null;
  var skGalleryActiveKey = "";
  var skGallerySpeed = 1;
  var SK_BOOK = null;
  var SK_STORY_DOC = null;
  var SK_STORY_LOAD_STATE = "idle";
  var SK_STORY_LOAD_ERROR = "";
  var skStoryLoadPromise = null;
  var SK_INDEX = null;
  var SK_AVAILABILITY = null;
  // 基础索引里的剧情程序条目常常来自 seed 快照，files 为空；按需下载的
  // overlay 补上文件后，用这个集合判断某一章是否真的可以进入播放。
  var SK_STORY_PROGRAM_SET = null;
  // 下载 R18 单集时要读取整章剧本程序，按章节缓存 Promise。
  var SK_EPISODE_PROGRAMS = new Map();
  var SK_ASSET_BASE = "";
  // 观看层拆分索引:base 索引不含语音,图鉴语音与播放语音按需另取。
  var SK_SPLIT = false;
  var SK_GENERATION = "";
  var SK_VIEW_BASE = "";
  var SK_BOOK_VOICES = null;
  var skBookVoicesLoading = null;
  var skVoiceStatusError = false;
  var SK_AUDIO_TRACKS = null;
  var skAudioTracksLoading = null;
  var skDetailToken = 0;
  var skVoiceCategoryFilter = "all";
  var skVoiceListScrollTop = 0;
  var SK_OFFICIAL_UNIT_IDS = null;
  var SK_STORY = { main: [], event: [], chara: [] };
  // 第♥話副标题(攻略 Wiki 快照);没导入时为空表,界面仍只显示话数。
  var SK_HSTORY_TITLES = null;

  function skPad2(n) { return n < 10 ? "0" + n : String(n); }
  function skPad3(n) { return n < 10 ? "00" + n : n < 100 ? "0" + n : String(n); }
  function skLocaleNumber(value, options) {
    return new Intl.NumberFormat("zh-CN", options).format(value);
  }

  function skCatalogUnitName(unit) {
    var characterName = String(unit && unit.characterName || "").trim();
    if (characterName && characterName.toLowerCase() !== "undefined") return characterName;
    var fullName = String(unit && unit.fullName || "").trim();
    if (fullName && fullName.toLowerCase() !== "undefined") return fullName;
    var id = unit && (unit.unitId != null ? unit.unitId : unit.id);
    return "新单位 " + (id == null || String(id).trim() === "" ? "未知" : String(id));
  }

  function skVisibleName(value) {
    return String(value == null ? "" : value).replace(/\s*《[^《》]*》\s*$/u, "").trim();
  }

  function skOptionalFactText(value) {
    if (typeof value !== "string") return "";
    var text = value.trim();
    if (!text || /^(?:未记录|undefined|null|none|n\/a|unknown|-)$/iu.test(text)) return "";
    return text;
  }

  function skParseOfficialUnitIds(book) {
    var source = book && book.source && typeof book.source === "object" ? book.source : null;
    if (!source || !Object.prototype.hasOwnProperty.call(source, "officialUnitIds")) return null;
    var values = source.officialUnitIds;
    if (!Array.isArray(values)) throw new Error("官方单位资格名单格式错误");
    var ids = new Set();
    for (var i = 0; i < values.length; i++) {
      var value = values[i];
      if (typeof value !== "string" || !/^[1-9][0-9]*$/u.test(value) || ids.has(value)) {
        throw new Error("官方单位资格名单格式错误");
      }
      ids.add(value);
    }
    return ids;
  }

  function skMapEpisode(episode) {
    // 无名集(如第♥話)显示话数;母数据没给标题就不借别的集的。
    // 第♥話在剧本里没有 Title 卡,标题只在亲爱度一览里出现;本机导入了
    // 攻略 Wiki 的副标题快照时补上,没有就照旧只显示话数。
    var subtitle = skChapterTitleText(episode.title || "", episode.chapterAsset);
    if (!subtitle && episode.r18 === true && SK_HSTORY_TITLES) {
      subtitle = SK_HSTORY_TITLES.get(String(episode.chapterAsset || "")) || "";
    }
    // 派生目录里的占位文案不能当集标题；没有真标题时退回话数。
    var scenarioNo = skChapterTitleText(episode.scenarioNo || "", episode.chapterAsset);
    var label = skChapterTitleText(episode.label || "", episode.chapterAsset);
    // R18 集不展示场景副标题：封面与长标题抢宽度，列表里怎么排都挤。
    // title 仍保留原始副标题供搜索，界面统一显示话数。
    var display = episode.r18 === true ? "第♥話" : (subtitle || scenarioNo || label || "第1話");
    // seed 目录里的 playable 是快照时的状态；按需下载不会重写 story.json，
    // 所以以当前索引里是否真有程序文件为准。
    var ready = skStoryProgramPresent(episode.chapterAsset);
    return {
      id: episode.id,
      t: display,
      d: ready ? "本机" : "缺",
      playable: ready,
      chapterAsset: episode.chapterAsset,
      scenarioNo: scenarioNo,
      title: subtitle,
      label: label,
      advId: episode.advId || null,
      r18: episode.r18 === true
    };
  }

  /** 剧情集的显示标题：R18 集统一显示话数，不与场景副标题拼接。 */
  function skEpisodeTitleText(episode) {
    if (!episode) return "";
    if (episode.r18 === true) return "第♥話";
    return (episode.scenarioNo && episode.t !== episode.scenarioNo ? episode.scenarioNo + " · " : "") + (episode.t || "");
  }

  /** ADV 说话人优先使用角色名,缺失时保留图鉴全名作为识别键。 */
  function skBuildRoleAliases(units) {
    var aliases = new Map();
    (Array.isArray(units) ? units : []).forEach(function (unit) {
      if (!unit || !unit.unitId) return;
      var alias = String(unit.characterName || unit.fullName || "").trim();
      if (alias) aliases.set(String(unit.unitId), alias);
    });
    return aliases;
  }

  function skEpisodeOrder(episode) {
    var normalized = String(episode.scenarioNo || "").replace(/[０-９]/gu, function (char) {
      return String.fromCharCode(char.charCodeAt(0) - 0xfee0);
    });
    var match = /(\d+)/u.exec(normalized);
    return match ? Number(match[1]) : 9999;
  }

  function skCatalogTitle(asset) {
    if (!SK_STORY_TITLES || typeof SK_STORY_TITLES.get !== "function") return "";
    var meta = SK_STORY_TITLES.get(String(asset || ""));
    return meta && meta.title ? String(meta.title).trim() : "";
  }

  /** 把代际内的相对路径拼成同源地址(逐段编码,不猜结构)。 */
  function skAssetUrl(path) {
    return SK_ASSET_BASE + String(path).split("/").map(encodeURIComponent).join("/");
  }

  function skVoiceTracks(unit) {
    var rows = (unit.voices || []).filter(function (voice) {
      return voice && voice.id && voice.name;
    });
    // 拆分索引不收录未下载的语音；索引合并了增量清单后，已经下载的语音
    // 可以直接按完整键查到。查不到时保持 pending，等图鉴语音表补齐。
    return rows.map(function (voice) {
      var hit = SK_INDEX ? unitBookVoice(SK_INDEX, unit.unitId, voice.id, SK_ASSET_BASE) : null;
      return {
        id: String(voice.id),
        title: String(voice.name),
        url: hit && hit.url ? hit.url : "",
        fileState: hit ? (hit.url ? "ready" : "broken") : (SK_SPLIT ? "pending" : "missing"),
        condition: voice.condition || null
      };
    });
  }

  /** 图鉴语音表到位后,把每个单位的语音地址补上(可重复调用)。 */
  function skPatchVoiceTracks() {
    SK_CHARS.forEach(function (char) {
      var byUnit = (SK_BOOK_VOICES && SK_BOOK_VOICES[String(char.numericId)]) || null;
      char.voiceTracks = (char.voiceTracks || []).map(function (track) {
        var path = byUnit ? byUnit[String(track.id)] : "";
        // 图鉴语音表来自上一份完整索引；按需下载写入的语音条目只存在于
        // 观看层增量清单里，再按完整键查一次，避免刚下完仍显示未入库。
        var hit = !path && SK_INDEX
          ? unitBookVoice(SK_INDEX, char.numericId, track.id, SK_ASSET_BASE)
          : null;
        var url = path ? skAssetUrl(path) : (hit && hit.url ? hit.url : "");
        return Object.assign({}, track, {
          url: url,
          fileState: url ? "ready"
            : (hit ? "broken" : (SK_SPLIT ? "missing" : track.fileState))
        });
      });
    });
  }

  /**
   * 按需取图鉴语音表(角色详情用)。加载失败时可重试,不把失败结果缓存住。
   * @returns {Promise<void>} 就绪后 resolve。
   */
  function skEnsureBookVoices() {
    if (!SK_SPLIT || SK_BOOK_VOICES) return Promise.resolve();
    if (skBookVoicesLoading) return skBookVoicesLoading;
    skBookVoicesLoading = fetchJson(SK_VIEW_BASE + "bookvoices.json").then(function (doc) {
      if (!doc || doc.generation !== SK_GENERATION || !doc.units) {
        throw new Error("图鉴语音表与当前代际不匹配");
      }
      SK_BOOK_VOICES = doc.units;
      skPatchVoiceTracks();
      // 批量面板可能先于语音表打开；数据到位后重算一次，已下载的语音
      // 才会变成不可勾选。
      if (typeof skRenderBatch === "function" && $("#skBatchSheet") && !$("#skBatchSheet").hidden) {
        skRenderBatch();
      }
    }).catch(function (error) {
      skBookVoicesLoading = null;
      throw error;
    });
    return skBookVoicesLoading;
  }

  /**
   * 按需取播放用的语音表(开始播放剧情时才要)。失败同样不缓存。
   * @returns {Promise<void>} 就绪后 resolve。
   */
  function skEnsureAudioTracks() {
    if (!SK_SPLIT || SK_AUDIO_TRACKS) return Promise.resolve();
    if (skAudioTracksLoading) return skAudioTracksLoading;
    skAudioTracksLoading = fetchJson(SK_VIEW_BASE + "audio.json").then(function (doc) {
      if (!doc || doc.generation !== SK_GENERATION || !Array.isArray(doc.tracks)) {
        throw new Error("语音表与当前代际不匹配");
      }
      var map = {};
      doc.tracks.forEach(function (row) {
        if (row && row.length === 2) map[String(row[0])] = skAssetUrl(row[1]);
      });
      SK_AUDIO_TRACKS = map;
    }).catch(function (error) {
      skAudioTracksLoading = null;
      throw error;
    });
    return skAudioTracksLoading;
  }

  /** 播放层按名字取音频:先查背景音效,再查按需加载的语音表。 */
  function skAudioOf(name) {
    if (!name) return null;
    var hit = SK_AUDIO ? SK_AUDIO(String(name)) : null;
    if (hit) return hit;
    return SK_AUDIO_TRACKS ? (SK_AUDIO_TRACKS[String(name)] || null) : null;
  }

  // 官方目录缓存对没有标题卡的章节写的是占位文案;它不能盖掉派生文档里的真标题。
  function skChapterTitleText(value, asset) {
    if (typeof value !== "string") return "";
    var title = value.trim();
    if (!title || title === "待补全" || title === "未下载" || title === "标题待补全") return "";
    return title !== String(asset || "").trim() ? title : "";
  }

  function skMapChapter(chapter, label, desc, owner) {
    var episodes = (chapter.episodes || []).slice().sort(function (left, right) {
      return skEpisodeOrder(left) - skEpisodeOrder(right) || String(left.label || "").localeCompare(String(right.label || ""), "en");
    }).map(skMapEpisode);
    var asset = chapter.chapterAsset || (episodes[0] && episodes[0].chapterAsset) || "";
    var fallback = chapter.completionStatus === "download-pending" || chapter.catalogOnly
      ? "未下载"
      : "待补全";
    var title = skChapterTitleText(label, asset)
      || skChapterTitleText(chapter.chapterName, asset)
      || skChapterTitleText(chapter.title, asset)
      || (chapter.completionStatus || chapter.catalogOnly ? fallback : "标题待补全");
    return {
      id: asset || label,
      no: chapter.chapterNo ? String(chapter.chapterNo) : "",
      label: title,
      title: title,
      owner: owner || "",
      desc: desc || (episodes.length + " 集"),
      done: 0,
      episodes: episodes,
      asset: asset,
      assets: chapter.assets || {},
      parts: Array.isArray(chapter.parts) ? chapter.parts.slice() : [],
      eventId: chapter.eventId || (episodes[0] && episodes[0].eventId) || null,
      bannerId: chapter.bannerId || ""
    };
  }

  /** 用固定分隔符拼接非空片段，避免出现「 · 」「，，」这类空壳。 */
  function skJoinText(parts, separator) {
    return parts.filter(function (part) { return Boolean(part); }).join(separator);
  }

  /**
   * 未归类活动章的兜底名称：优先官方目录标题，其次派生文档标题，都没有时明确标记待补全。
   * @param {string} asset - 章节资源名。
   * @param {string} [fallback] - 派生文档里的章节标题。
   * @returns {string} 官方目录标题、派生标题或待补全文案。
   */
  function skEventChapterName(asset, fallback) {
    var actual = skChapterTitleText(skCatalogTitle(asset), asset);
    if (actual) return actual;
    return skChapterTitleText(fallback, asset) || "标题待补全";
  }

  /**
   * 活动资源名对应的目录分类。首页事件、讨伐战、Boss Rush 这类章节没有
   * 活动号，又常常一资源一集；按类别合并成一条，避免目录被单集条目挤满。
   * @param {string} asset - 章节资源名。
   * @returns {{key: string, label: string}|null} 分类；不属于已知类别时返回 null。
   */
  function skEventCategory(asset) {
    var rules = [
      [/^HomeEventScenario\d+$/iu, "home", "首页事件"],
      [/^StoryEventScenario\d+$/iu, "story", "活动剧情"],
      [/^BossrushEventScenario\d+$/iu, "bossrush", "Boss Rush"],
      [/^SubjugationEventScenario\d+$/iu, "subjugation", "讨伐战"],
      [/^ItemEventScenario\d+$/iu, "item", "道具事件"],
      [/^SpEventScenario\d+$/iu, "sp", "特别剧情"]
    ];
    for (var i = 0; i < rules.length; i++) {
      if (rules[i][0].test(String(asset || ""))) {
        return { key: rules[i][1], label: rules[i][2] };
      }
    }
    return null;
  }

  /**
   * 把没有活动号的章节按类别合并。同一类别下的多个 chapterAsset 保留在
   * parts 里，播放仍按每集自己的 chapterAsset 取程序，下载整类时合并提交。
   * @param {object[]} chapters - story.json 的 chapters 行。
   * @returns {object[]} 合并后的活动行；每行带 parts。
   */
  function skGroupUnknownEventChapters(chapters) {
    var rows = [];
    var byKey = Object.create(null);
    (chapters || []).forEach(function (chapter) {
      if (!chapter || chapter.area !== "event" || chapter.eventId) return;
      var asset = String(chapter.chapterAsset || "");
      if (!asset) return;
      var category = skEventCategory(asset);
      var key = category ? "category:" + category.key : "asset:" + asset;
      var group = byKey[key];
      if (!group) {
        group = {
          key: key,
          eventName: category ? category.label : skEventChapterName(asset, chapter.title),
          bannerId: chapter.bannerId || "",
          episodes: [],
          parts: []
        };
        byKey[key] = group;
        rows.push(group);
      }
      if (!group.parts.some(function (part) { return part.asset === asset; })) {
        group.parts.push({ asset: asset, assets: chapter.assets || {} });
      }
      (chapter.episodes || []).forEach(function (episode) {
        group.episodes.push(episode);
      });
    });
    return rows.map(function (group) {
      var seen = Object.create(null);
      var episodes = group.episodes.filter(function (episode) {
        var id = String(episode && (episode.id || (episode.chapterAsset + ":" + episode.label)) || "");
        if (!id) return false;
        if (seen[id]) return false;
        seen[id] = true;
        return true;
      });
      var single = group.parts.length === 1 ? group.parts[0].asset : "";
      return {
        eventId: null,
        eventName: group.eventName,
        bannerId: group.bannerId,
        episodeCount: episodes.length,
        playable: episodes.some(function (episode) { return episode && episode.playable === true; }),
        episodes: episodes,
        parts: group.parts,
        chapterAsset: single || "event-group-" + group.key.replace(/[^\w-]+/gu, "-")
      };
    });
  }

  /**
   * 拆分母数据里没有活动号的「未归类」桶，作为缺少 chapters 时的兜底。
   * @param {object} item - event.events 的一行。
   * @returns {object[]} 按类别合并后的活动行；不可拆时返回原行。
   */
  function skSplitUnknownEvent(item) {
    if (!item || item.eventId || !Array.isArray(item.episodes) || !item.episodes.length) return [item];
    var chapters = [];
    var byAsset = Object.create(null);
    item.episodes.forEach(function (episode) {
      var asset = String(episode && episode.chapterAsset || "");
      if (!byAsset[asset]) {
        byAsset[asset] = { area: "event", chapterAsset: asset, assets: {}, bannerId: item.bannerId || "", episodes: [] };
        chapters.push(byAsset[asset]);
      }
      byAsset[asset].episodes.push(episode);
    });
    var grouped = skGroupUnknownEventChapters(chapters);
    return grouped.length ? grouped : [item];
  }

  function skBuildStoryDocs() {
    var main = ((SK_STORY_DOC.main && SK_STORY_DOC.main.parts) || []).map(function (part, partIndex) {
      var partNo = Number(part.partNumber);
      // 母数据允许部号为 null(未编号的主线章节);不要拼出「第 null 部」。
      var unnumbered = !Number.isFinite(partNo) || partNo <= 0;
      var supplemental = !unnumbered && partNo > 900;
      var displayNo = unnumbered || supplemental ? "" : String(partNo);
      return {
        id: "p" + (partIndex + 1),
        no: displayNo,
        label: unnumbered ? "其他章节" : supplemental ? "补录" : "第 " + partNo + " 部",
        chapters: (part.chapters || []).slice().sort(function (left, right) {
          return Number(left.chapterNo) - Number(right.chapterNo);
        }).map(function (chapter) {
          var actual = skChapterTitleText(skCatalogTitle(chapter.chapterAsset), chapter.chapterAsset);
          var chapterLabel = actual
            || skChapterTitleText(chapter.chapterName, chapter.chapterAsset)
            || skChapterTitleText(chapter.title, chapter.chapterAsset)
            || (chapter.completionStatus === "download-pending" || chapter.catalogOnly
              ? "未下载"
              : chapter.completionStatus ? "待补全" : "标题待补全");
          return skMapChapter(chapter, chapterLabel, chapter.episodeCount + " 集 · " + chapter.chapterAsset);
        })
      };
    });
    var eventRows = [];
    var unknownChapters = ((SK_STORY_DOC.chapters) || []).filter(function (chapter) {
      return chapter && chapter.area === "event" && !chapter.eventId;
    });
    var unknownRows = skGroupUnknownEventChapters(unknownChapters);
    unknownRows.forEach(function (row) { eventRows.push(row); });
    ((SK_STORY_DOC.event && SK_STORY_DOC.event.events) || []).forEach(function (item) {
      if (!item.eventId) {
        // chapters 已经列出未归类章节时按类别合并；只有旧库缺 chapters 才退回拆桶。
        if (!unknownRows.length) skSplitUnknownEvent(item).forEach(function (part) { eventRows.push(part); });
        return;
      }
      eventRows.push(item);
    });
    var event = eventRows.sort(function (left, right) {
      return Number(left.eventId) - Number(right.eventId);
    }).map(function (item) {
      var actual = skChapterTitleText(skCatalogTitle(item.chapterAsset), item.chapterAsset);
      // 没有活动号的条目是母数据里的未归类桶，不能拿角色名冒充活动标题。
      var eventLabel = actual
        || skChapterTitleText(item.eventName, item.chapterAsset)
        || skChapterTitleText(item.title, item.chapterAsset)
        || "标题待补全";
      var eventDesc = item.episodeCount + " 集" + (item.eventId ? " · 活动 " + item.eventId : "");
      return skMapChapter(item, eventLabel, eventDesc);
    });
    SK_STORY = { main: main, event: event, chara: [] };
  }

  function skRefreshFavSet() {
    skFavSet = new Set();
    try {
      var raw = readStore(SK_FAV_KEY);
      var parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) {
        parsed.forEach(function (id) {
          if (SK_BY_ID[id] && skIsRosterEligible(SK_BY_ID[id])) skFavSet.add(id);
        });
      }
    } catch (e) {
      skFavSet = new Set();
    }
  }

  function skUnitRosterFields(unit) {
    var fields = {};
    if (!unit) return fields;
    if (unit._roster_discovered === true) fields._roster_discovered = true;
    if (Object.prototype.hasOwnProperty.call(unit, "implementationStatus")) {
      fields.implementationStatus = unit.implementationStatus;
    }
    return fields;
  }

  /**
   * 把按需下载写入的增量观看条目覆盖到基础索引上。
   *
   * 增量清单只含本次导出的素材与剧情程序，key 与基础索引一致；同 key 的文件
   * 记录以增量清单为准。清单缺失、代际不符或格式损坏时保持基础索引，不把
   * 半份数据混进页面。
   * @returns {Promise<boolean>} 实际合并了条目时返回 true。
   */
  async function skApplyViewOverlay() {
    if (!SK_INDEX || !Array.isArray(SK_INDEX.entries) || !SK_GENERATION) return false;
    var doc;
    try {
      doc = await fetchJson(SK_VIEW_BASE + "overlay.json");
    } catch (error) {
      return false;
    }
    if (!doc || doc.schema !== 1 || doc.game !== "tskx" ||
        doc.generation !== SK_GENERATION || !Array.isArray(doc.entries)) {
      return false;
    }
    var byKey = new Map();
    SK_INDEX.entries.forEach(function (entry) {
      if (entry && typeof entry.key === "string" && entry.key) byKey.set(entry.key, entry);
    });
    doc.entries.forEach(function (entry) {
      if (!entry || typeof entry.key !== "string" || !entry.key) return;
      if (!Array.isArray(entry.files)) entry.files = [];
      var previous = byKey.get(entry.key);
      if (previous && Array.isArray(previous.files) && previous.files.length) {
        var merged = [];
        var seen = Object.create(null);
        previous.files.concat(entry.files).forEach(function (file) {
          if (!file || typeof file.path !== "string" || !file.path || seen[file.path]) return;
          seen[file.path] = true;
          merged.push(file);
        });
        entry.files = merged;
      }
      byKey.set(entry.key, entry);
    });
    SK_INDEX.entries = Array.from(byKey.values());
    // 条目换了，按组/按文件建立的缓存与剧情程序集合都必须重建。
    skIndexGroupCache = null;
    skIndexDownloadedCache = null;
    skSpriteGroupEntries = null;
    skSpriteGroupCache = null;
    SK_STORY_PROGRAM_SET = null;
    if (SK_INDEX.counts && typeof SK_INDEX.counts === "object") {
      SK_INDEX.counts.entries = SK_INDEX.entries.length;
      if (typeof SK_INDEX.counts.viewEntries === "number") {
        SK_INDEX.counts.viewEntries = SK_INDEX.entries.length;
      }
    }
    return true;
  }

  /** 安排一次观看层软刷新；同一轮多个任务完成只刷一次。 */
  function skScheduleViewRefresh(delay) {
    if (skViewRefreshTimer !== null) return;
    skViewRefreshTimer = window.setTimeout(function () {
      skViewRefreshTimer = null;
      void skRefreshViewData();
    }, delay === undefined ? 400 : delay);
  }

  /** @returns {void} 停止本页任务完成轮询。 */
  function skStopViewPoll() {
    if (skViewPollTimer !== null) {
      window.clearInterval(skViewPollTimer);
      skViewPollTimer = null;
    }
  }

  /** @returns {void} 任务面板关掉后仍继续轮询，直到本页发起的任务结束。 */
  function skStartViewPoll() {
    if (skViewPollTimer !== null) return;
    skViewPollTimer = window.setInterval(function () {
      if (!skPendingViewTasks.size) {
        skStopViewPoll();
        return;
      }
      skRefreshTasks();
    }, 2000);
  }

  /**
   * 把增量观看清单重新合并进当前页面，不整页重载。
   *
   * 任务每完成一个就写到 `derived/view/overlay.json`；这里重读清单、重建
   * 角色与目录缓存，再把当前路由重新渲染一遍。正在播放的剧情不受影响：
   * 播放器持有自己的程序与舞台，刷新只更新它背后的页面。
   * @returns {Promise<void>} 刷新结束。
   */
  async function skRefreshViewData() {
    if (skViewRefreshRunning) {
      skViewRefreshQueued = true;
      return;
    }
    skViewRefreshRunning = true;
    try {
      var merged = await skApplyViewOverlay();
      if (!merged) return;
      var storyCatalogPromise = loadStoryCatalog(SK_INDEX, SK_ASSET_BASE);
      SK_CATALOG = buildCatalog(SK_INDEX);
      // 标题表是可选文档：读取失败时保留旧表，角色与语音仍要刷新。
      var storyTitles = await storyCatalogPromise.catch(function () { return null; });
      if (storyTitles) SK_STORY_TITLES = storyTitles;
      var roleAliases = skBuildRoleAliases(SK_BOOK.units || []);
      SK_ASSETS = assetResolver(SK_INDEX, SK_ASSET_BASE, SK_CATALOG, SK_STORY_TITLES, undefined, roleAliases, SK_CHARA_TABLE);
      SK_AUDIO = audioResolver(SK_INDEX, SK_ASSET_BASE);
      skBuildCharsFromBook();
      if (skDetailChar) skDetailChar = SK_BY_ID[String(skDetailChar.id)] || skDetailChar;
      if (SK_STORY_LOAD_STATE === "loaded" && SK_STORY_DOC) {
        skAttachCharacterStories();
        skBuildStoryDocs();
      }
      skRefreshStoryViews();
    } catch (error) {
      // 清单只写了一半或服务暂时不可达时保留当前页面，下一次任务完成再试。
    } finally {
      skViewRefreshRunning = false;
      if (skViewRefreshQueued) {
        skViewRefreshQueued = false;
        skScheduleViewRefresh(200);
      }
    }
  }

  /**
   * 按当前目录与索引重建角色对象。
   *
   * 启动与增量下载共用：索引合并了新条目后，语音、立绘与演出入口都要按
   * 新文件表重算，不能沿用启动时缓存的 `voiceTracks` 与 `gallery`。
   * @returns {void}
   */
  function skBuildCharsFromBook() {
    // 校服按角色共用一套；同一角色有多个单位时取单位号最小的一套，
    // 保证不同服装的详情页落到同一份 m0。
    var characterUnits = {};
    (SK_BOOK.characters || []).forEach(function (character) {
      if (character && character.characterId != null && Array.isArray(character.unitIds)) {
        characterUnits[String(character.characterId)] = character.unitIds.slice();
      }
    });

    SK_CHARS = SK_BOOK.units.map(function (unit) {
      var icon = unitIcon(SK_INDEX, unit.unitId);
      var iconUrl = icon ? entryUrl(SK_ASSET_BASE, icon, "texture") : "";
      var portrait = unitPortrait(SK_INDEX, unit.unitId, SK_ASSET_BASE);
      var uniformPortrait = unitUniformPortrait(
        SK_INDEX,
        characterUnits[String(unit.characterId)] || [unit.unitId],
        SK_ASSET_BASE
      );
      // 单位自己就只有 m0 时，主立绘就是校服，不再列第二个重复按钮。
      if (portrait && uniformPortrait && portrait.urls.skel === uniformPortrait.urls.skel) {
        uniformPortrait = null;
      }
      var portraits = [];
      if (portrait) portraits.push(portrait);
      if (uniformPortrait) portraits.push(uniformPortrait);
      // 图鉴演出分四类:普通攻击 1/2 用 bc_ 骨架,EX 用 ex_ 骨架,抽卡与
      // 变身用 tf_ 骨架。有完整 adult 版时统一用 X 版，缺件才回退普通版。
      var gallery = {
        bc: unitCutinAssets(SK_INDEX, unit.unitId, SK_ASSET_BASE, "bc"),
        ex: unitCutinAssets(SK_INDEX, unit.unitId, SK_ASSET_BASE, "ex"),
        tf: unitAnimationVariants(SK_INDEX, unit.unitId, SK_ASSET_BASE),
        transform: unitTransformAssets(SK_INDEX, unit.unitId, SK_ASSET_BASE)
      };
      var voices = skVoiceTracks(unit);
      var birthday = skOptionalFactText(unit.birthday);
      return {
        id: String(unit.unitId),
        numericId: unit.unitId,
        characterId: unit.characterId,
        ...skUnitRosterFields(unit),
        // 官方清单发现的新单位:剧情没下载前没有名字,用编号占位;
        // 下载后重跑 import_offline 会补上真名。
        name: skCatalogUnitName(unit),
        fullName: unit.fullName || skCatalogUnitName(unit),
        unitName: unit.unitName,
        sign: skOptionalFactText(unit.guardianStar),
        birthday: birthday,
        cv: skOptionalFactText(unit.cv),
        illust: portraits.length || 1,
        portraits: portraits,
        uniformPortrait: uniformPortrait,
        voices: voices.length,
        motif: Number(unit.unitId) % 8,
        rot: (Number(unit.unitId) * 37) % 360,
        iconUrl: iconUrl,
        portrait: portrait,
        gallery: gallery,
        voiceTracks: voices,
        storyChapter: null,
        storyEpisodes: []
      };
    });
    SK_BY_ID = {};
    SK_CHARS.forEach(function (item) { SK_BY_ID[item.id] = item; });
    SK_CHARACTER_GROUPS = skBuildCharacterGroups();
  }

  async function skBoot(sessionReady) {
    try {
      // 首屏的几份目录互不依赖，先一起发出去；拆分索引与可选派生文档的
      // 失败照旧回退，不拖死整页。
      var directoryPromise = loadTskxDirectory("/lib");
      var manifestPromise = fetchJson("/lib/manifest.json");
      var viewPromise = fetchJson("/lib/derived/tskx/view/index.json").catch(function () { return null; });
      var availabilityPromise = fetchJson("/lib/derived/tskx/view/availability.json").catch(function () { return null; });
      var charaTablePromise = loadTskxCharaTable("/lib").catch(function () { return null; });
      var storyTitlesPromise = loadTskxStoryTitles("/lib").catch(function () { return null; });
      var titlebandPromise = fetchJson("/lib/derived/tskx/titleband/spec.json").catch(function () { return null; });

      var catalog = await directoryPromise;
      SK_BOOK = catalog.book;
      SK_OFFICIAL_UNIT_IDS = skParseOfficialUnitIds(SK_BOOK);
      var manifest = await manifestPromise;
      var game = (manifest.games || []).find(function (item) { return item.id === "tskx"; });
      if (!game || !game.generation) throw new Error("库清单里没有激活的 TSKX 资料");
      SK_ASSET_BASE = "/lib/tskx/";
      // 观看层拆分索引:先试按需分片,拿不到再退回完整索引。
      SK_GENERATION = String(game.generation || "");
      SK_VIEW_BASE = "/lib/derived/tskx/view/";
      SK_INDEX = null;
      SK_SPLIT = false;
      if (SK_GENERATION) {
        var view = await viewPromise;
        if (view && view.generation === SK_GENERATION && Array.isArray(view.entries)) {
          SK_INDEX = view;
          SK_SPLIT = true;
        }
      }
      if (!SK_INDEX) {
        // 观看层分片落后于清单时（例如下载刚发布新代际），退回该代际的完整索引，
        // 不让代际号对不上直接把页面卡在骨架。
        var fallbackIndex = game.index || ("tskx/index/" + SK_GENERATION + ".json");
        SK_INDEX = await fetchJson("/lib/" + String(fallbackIndex).replace(/^\/+/u, ""));
      }
      // 按需下载只写增量观看清单，不再为每章重建整份索引；这里把增量条目
      // 覆盖到基础索引上，文件路径与代际坐标保持不变。
      await skApplyViewOverlay();
      SK_AVAILABILITY = null;
      var availability = await availabilityPromise;
      var availabilityUnits = availability && availability.units;
      var availabilityValid = availability && availability.schema === 1 && availability.game === "tskx" &&
        availability.source && typeof availability.source === "object" && !Array.isArray(availability.source) &&
        availabilityUnits && typeof availabilityUnits === "object" && !Array.isArray(availabilityUnits) &&
        Object.keys(availabilityUnits).every(function (id) {
          var unit = availabilityUnits[id];
          return /^\d+$/.test(id) && unit && typeof unit === "object" && !Array.isArray(unit) &&
            ["sprite", "cutin", "anim", "voice", "story"].every(function (kind) {
              return typeof unit[kind] === "boolean";
            });
        });
      if (availabilityValid) SK_AVAILABILITY = availability;
      var storyCatalogPromise = loadStoryCatalog(SK_INDEX, SK_ASSET_BASE);
      SK_CATALOG = buildCatalog(SK_INDEX);
      SK_STORY_TITLES = await storyCatalogPromise;
      // 派生表损坏或读取失败:退回后缀启发式,不拖死整页。
      SK_CHARA_TABLE = await charaTablePromise;
      var roleAliases = skBuildRoleAliases(SK_BOOK.units || []);
      // 第♥話副标题是可选快照:没有文件时保持空表,不影响整页启动。
      SK_HSTORY_TITLES = await storyTitlesPromise;
      SK_ASSETS = assetResolver(SK_INDEX, SK_ASSET_BASE, SK_CATALOG, SK_STORY_TITLES, undefined, roleAliases, SK_CHARA_TABLE);
      SK_AUDIO = audioResolver(SK_INDEX, SK_ASSET_BASE);
      SK_TITLEBAND = null;
      var band = await titlebandPromise;
      if (band && band.root && band.sprites && band.texts) {
        SK_TITLEBAND = { spec: band, base: "/lib/derived/tskx/titleband/" };
      }
      skBuildCharsFromBook();

      // 阵营与定位筛选已随页面改版下线。
      skRefreshFavSet();
      skRenderFilterControls();

      var initialRoute = parseHash();
      if (!window.location.hash) {
        var lastView = readStore("cg-sk-view");
        if (lastView === "characters") {
          initialRoute = { name: "game", slug: "tskx", module: "characters", id: null };
        }
      }
      var canonicalHash = "#/" + initialRoute.module + (initialRoute.id
        ? "/" + initialRoute.id + (initialRoute.view && initialRoute.view !== "portrait" ? "/" + initialRoute.view : "")
        : "");
      if (window.location.hash !== canonicalHash) {
        try {
          window.history.replaceState(null, "", canonicalHash);
        } catch (e) {
          window.location.hash = canonicalHash;
        }
      }
      skRenderRoute(initialRoute);
      if (initialRoute.module === "characters" && !initialRoute.id) skScheduleStoryWarmup();
      if (SK_SPLIT) {
        skEnsureBookVoices().then(function () {
          skVoiceStatusError = false;
          skRefreshVoiceResourceCards("语音资源状态已更新");
        }).catch(function (voiceError) {
          skVoiceStatusError = true;
          skRefreshVoiceResourceCards("", "语音下载状态读取失败：" + (voiceError && voiceError.message ? voiceError.message : String(voiceError)));
        });
      }
      if (await sessionReady) {
        skRefreshTasks();
        skOpenBatchFromQuery();
        skOpenImportFromQuery();
      }
    } catch (error) {
      var title = $("#skStageTitle");
      var sub = $("#skStageSub");
      if (title) title.textContent = "无法读取本机目录";
      if (sub) sub.textContent = error instanceof Error ? error.message : String(error);
      if (typeof console !== "undefined" && console.error) console.error(error);
      // 导入不要求本机已有代际:启动失败时仍按 `?import=1` 打开导入。
      if (await sessionReady) skOpenImportFromQuery();
    }
  }

  var initialStoryUrlState = skReadStoryUrlState();
  var skState = {
    arc: initialStoryUrlState.arc,
    part: initialStoryUrlState.part,
    chapter: "m1",
    episode: 0,
    chapterQ: initialStoryUrlState.query,
    chapterPage: initialStoryUrlState.page,
    favOnly: false,
    download: "all",
    q: "",
    sortDir: "asc"
  };
  var skCharsDirty = true;
  var skPrevRoute = null;
  var skDetailChar = null;
  var skDetailView = "portrait";
  var skDetailVariant = 0;
  var skDetailVoice = 0;
  var skDetailStory = 0;
  var skPanelsMinHeight = 0;
  var skStoryCoverSpine = null;
  var skStoryCoverToken = 0;
  // 角色剧情列表里的 R18 静帧缩略图;换角色或离开详情时统一销毁,避免 WebGL 上下文累积。
  var skStoryListCovers = [];
  var skReturnScroll = 0;
  var skReturnId = null;
  var skSheetLastFocus = null;
  var skAudio = new Audio();
  registerPausable(mediaElementEntry(skAudio));
  ["play", "pause", "ended", "timeupdate", "loadedmetadata"].forEach(function (eventName) {
    skAudio.addEventListener(eventName, function () {
      skSyncVoicePlayback();
    });
  });

  /* ---------- story rendering ---------- */
  function skPartsForArc() {
    if (skState.arc === "event") {
      return [{ id: "ev", no: "", label: "活动剧情", chapters: SK_STORY.event }];
    }
    return SK_STORY.main;
  }

  function skCurrentPart() {
    var parts = skPartsForArc();
    if (skState.arc === "main" && skState.part) {
      for (var selectedIndex = 0; selectedIndex < parts.length; selectedIndex++) {
        var selectedPart = parts[selectedIndex];
        if (selectedPart.id !== skState.part) continue;
        for (var selectedChapter = 0; selectedChapter < selectedPart.chapters.length; selectedChapter++) {
          if (selectedPart.chapters[selectedChapter].id === skState.chapter) return selectedPart;
        }
        if (selectedPart.chapters.length) {
          skState.chapter = selectedPart.chapters[0].id;
          skState.episode = 0;
          return selectedPart;
        }
      }
    }
    for (var i = 0; i < parts.length; i++) {
      for (var j = 0; j < parts[i].chapters.length; j++) {
        if (parts[i].chapters[j].id === skState.chapter) return parts[i];
      }
    }
    // 当前章节不在这一分类里时回到第一个有章节的部;不假设 parts[0] 一定有内容。
    for (var k = 0; k < parts.length; k++) {
      if (parts[k].chapters.length) {
        skState.part = parts[k].id;
        skState.chapter = parts[k].chapters[0].id;
        skState.episode = 0;
        return parts[k];
      }
    }
    skState.part = parts[0] ? parts[0].id : "";
    skState.chapter = "";
    skState.episode = 0;
    return parts[0] || { id: "", no: "", label: "", chapters: [] };
  }

  function skCurrentChapter() {
    var part = skCurrentPart();
    for (var i = 0; i < part.chapters.length; i++) {
      if (part.chapters[i].id === skState.chapter) return part.chapters[i];
    }
    if (!part.chapters.length) {
      skState.chapter = "";
      skState.episode = 0;
      return null;
    }
    skState.chapter = part.chapters[0].id;
    skState.episode = 0;
    return part.chapters[0];
  }

  function skClampPage(page, totalPages) {
    var pages = Math.max(1, Number(totalPages) || 1);
    var requested = Number(page);
    if (!Number.isFinite(requested)) requested = 1;
    return Math.min(pages, Math.max(1, Math.floor(requested)));
  }

  function skReadStoryUrlState() {
    var params = new URLSearchParams(window.location.search);
    var page = Number(params.get("storyPage"));
    var arc = params.get("storyArc");
    if (arc !== "event") arc = "main";
    return {
      query: params.get("storySearch") || "",
      page: Number.isSafeInteger(page) && page > 0 ? page : 1,
      arc: arc,
      part: params.get("storyPart") || "p1"
    };
  }

  function skWriteStoryUrlState() {
    var url = new URL(window.location.href);
    var arc = skState.arc || "main";
    if (arc === "main") url.searchParams.delete("storyArc");
    else url.searchParams.set("storyArc", arc);
    if (arc === "main" && skState.part && skState.part !== "p1") {
      url.searchParams.set("storyPart", skState.part);
    } else url.searchParams.delete("storyPart");
    if (skState.chapterQ) url.searchParams.set("storySearch", skState.chapterQ);
    else url.searchParams.delete("storySearch");
    if (skState.chapterPage > 1) url.searchParams.set("storyPage", String(skState.chapterPage));
    else url.searchParams.delete("storyPage");
    var next = url.pathname + url.search + url.hash;
    if (next !== window.location.pathname + window.location.search + window.location.hash) {
      window.history.replaceState(window.history.state, "", next);
    }
  }

  function skStoryPageData(items, page, pageSize) {
    var rows = Array.isArray(items) ? items : [];
    var size = Number.isSafeInteger(pageSize) && pageSize > 0 ? pageSize : SK_STORY_PAGE_SIZE;
    var totalPages = Math.max(1, Math.ceil(rows.length / size));
    var currentPage = skClampPage(page, totalPages);
    var start = (currentPage - 1) * size;
    var end = Math.min(start + size, rows.length);
    return {
      items: rows.slice(start, end),
      page: currentPage,
      totalPages: totalPages,
      start: start,
      end: end,
      total: rows.length
    };
  }

  function skFilteredChapters(chapters) {
    var query = String(skState.chapterQ || "").trim().toLocaleLowerCase();
    var rows = Array.isArray(chapters) ? chapters : [];
    if (!query) return rows.slice();
    return rows.filter(function (chapter) {
      var episodes = (chapter.episodes || []).map(function (episode) {
        return [episode.t, episode.title, episode.scenarioNo, episode.r18 ? "R18" : ""].join(" ");
      }).join(" ");
      var searchText = [chapter.id, chapter.no, chapter.label, chapter.title, chapter.owner,
        chapter.desc, chapter.asset, episodes].join(" ").toLocaleLowerCase();
      return searchText.indexOf(query) !== -1;
    });
  }

  var skIndexGroupCache = null;
  /** 资源组里是否真有文件；seed 快照会把全部组写进索引但 files 为空。 */
  var skIndexDownloadedCache = null;

  /**
   * 已编译剧情程序的章节集合。
   *
   * 拆分索引不含 `ext`，只保留 key、tags 与 files；章节身份从
   * `story/<章节>.json` 的 key 还原。files 为空表示 seed 只登记过入口，
   * 这一章还不能播放。
   * @returns {Set<string>} 可播放的章节资源名集合。
   */
  function skStoryProgramChapters() {
    if (!SK_STORY_PROGRAM_SET) {
      SK_STORY_PROGRAM_SET = new Set();
      ((SK_INDEX && SK_INDEX.entries) || []).forEach(function (entry) {
        if (!entry || !Array.isArray(entry.tags) ||
            entry.tags.indexOf("story-program") === -1) return;
        if (!Array.isArray(entry.files) || entry.files.length === 0) return;
        var key = String(entry.key || "");
        if (key.indexOf("story/") !== 0 || key.slice(-5) !== ".json") return;
        SK_STORY_PROGRAM_SET.add(key.slice(6, -5));
      });
    }
    return SK_STORY_PROGRAM_SET;
  }

  /**
   * 这一章是否已经有可读取的剧情程序。
   * @param {string} asset - 章节资源名。
   * @returns {boolean} 有程序文件时返回 true。
   */
  function skStoryProgramPresent(asset) {
    var name = String(asset || "");
    if (!name) return false;
    return skStoryProgramChapters().has(name);
  }

  /**
   * 索引里是否存在这个资源组。下载完成的章节及其场景素材都会在观看层索引
   * 留下条目，因此用它判断「已下载」，不再让用户重复提交同一章。
   *
   * 同一套 Spine 骨架在场景里摆多份时，剧本把实例写成 AE_0181_1 / AE_0181_2，
   * 索引里只有骨架组 AE_0181。这里只在 AE_ 前缀、且去掉尾部实例序号后的基组
   * 确实存在时才算命中；bg_、SE_、vo_ 等末尾数字是独立资源组，不能同样回退。
   * @param {string} group - 资源组名(章节号、bg_*、SE_* 等)。
   * @returns {boolean} 有入口时返回 true。
   */
  function skIndexGroupPresent(group) {
    if (!group) return false;
    if (!skIndexGroupCache) {
      skIndexGroupCache = Object.create(null);
      ((SK_INDEX && SK_INDEX.entries) || []).forEach(function (entry) {
        if (entry && typeof entry.group === "string") skIndexGroupCache[entry.group] = true;
      });
    }
    var name = String(group);
    if (skIndexGroupCache[name]) return true;
    if (name.indexOf("AE_") !== 0) return false;
    var base = name.replace(/_\d+$/u, "");
    return base !== name && Boolean(skIndexGroupCache[base]);
  }

  /**
   * 资源组是否真的已下载。seed 快照会把全部素材组写进索引，只留组名、文件表为空；
   * 不能拿这种占位条目当已下载。章节包入口本身允许没有文件，场景素材与语音则必须
   * 至少有一个文件，或条目已标记 complete。
   * @param {string} group - 资源组名。
   * @returns {boolean} 有实际文件或标记完成时返回 true。
   */
  function skIndexGroupDownloaded(group) {
    if (!group) return false;
    if (!skIndexDownloadedCache) {
      skIndexDownloadedCache = Object.create(null);
      ((SK_INDEX && SK_INDEX.entries) || []).forEach(function (entry) {
        if (!entry || typeof entry.group !== "string") return;
        var files = Array.isArray(entry.files) ? entry.files : [];
        if (files.length || entry.complete === true) skIndexDownloadedCache[entry.group] = true;
      });
    }
    var name = String(group);
    if (skIndexDownloadedCache[name]) return true;
    if (name.indexOf("AE_") !== 0) return false;
    var base = name.replace(/_\d+$/u, "");
    return base !== name && Boolean(skIndexDownloadedCache[base]);
  }

  /** 当前单位是否在真实角色资源组中；批量请求仍限定在 spritePayload 的 ch/sd/st 范围。 */
  function skHasDownloadableSpriteGroup(char) {
    if (!char) return false;
    var id = String(char.id || "");
    if (!/^\d+$/u.test(id)) return false;
    var availability = typeof SK_AVAILABILITY === "undefined" ? null : SK_AVAILABILITY;
    var availabilityUnit = availability && availability.units && availability.units[id];
    if (availabilityUnit) return availabilityUnit.sprite === true;
    if (!SK_INDEX || !Array.isArray(SK_INDEX.entries)) return false;
    var entries = SK_INDEX.entries;
    if (skSpriteGroupEntries !== entries) {
      skSpriteGroupEntries = entries;
      skSpriteGroupCache = Object.create(null);
      entries.forEach(function (entry) {
        if (!entry || entry.kind !== "chara" || typeof entry.key !== "string" || !entry.key ||
            typeof entry.group !== "string" || !/^(?:ch|sd|st)_\d+$/u.test(entry.group)) return;
        skSpriteGroupCache[entry.group] = true;
      });
    }
    return Boolean(skSpriteGroupCache["ch_" + id] || skSpriteGroupCache["sd_" + id] || skSpriteGroupCache["st_" + id]);
  }

  /**
   * 把章节的章节包、场景素材与语音组拆开。合并后的活动行有多个 parts，
   * 每个 part 各自带 assets；这里统一去重，供下载状态与批量判定共用。
   * @param {object} chapter - skMapChapter 产出的章节。
   * @returns {{chapterGroups: string[], groups: string[], voiceGroups: string[]}} 去重后的资源组。
   */
  function skChapterAssetGroups(chapter) {
    var parts = Array.isArray(chapter && chapter.parts) && chapter.parts.length
      ? chapter.parts
      : [{ asset: chapter && (chapter.asset || chapter.chapterAsset || chapter.id), assets: chapter && chapter.assets || {} }];
    var chapterGroups = [];
    var groups = [];
    var voiceGroups = [];
    parts.forEach(function (part) {
      var asset = String(part && (part.asset || part.chapterAsset) || "");
      if (asset && chapterGroups.indexOf(asset) === -1) chapterGroups.push(asset);
      var assets = part && part.assets ? part.assets : {};
      ["bg", "bgm", "se", "ui", "cutin", "still", "chara"].forEach(function (kind) {
        (Array.isArray(assets[kind]) ? assets[kind] : []).forEach(function (name) {
          if (name && groups.indexOf(String(name)) === -1) groups.push(String(name));
        });
      });
      ["voice", "bgvoice"].forEach(function (kind) {
        (Array.isArray(assets[kind]) ? assets[kind] : []).forEach(function (name) {
          if (name && voiceGroups.indexOf(String(name)) === -1) voiceGroups.push(String(name));
        });
      });
    });
    return { chapterGroups: chapterGroups, groups: groups, voiceGroups: voiceGroups };
  }

  /**
   * 角色剧情章节里还有哪些语音没入库。图鉴语音只能覆盖官方语音轨，剧情语音
   * 必须按章节素材组查；批量判定与剧情状态都用这一份口径。
   * @param {object} char - 角色。
   * @returns {boolean} 有缺失语音时返回 true。
   */
  function skStoryVoiceMissing(char) {
    var chapter = char && char.storyChapter;
    if (!chapter) return false;
    var voiceGroups = skChapterAssetGroups(chapter).voiceGroups;
    return voiceGroups.some(function (name) { return !skIndexGroupDownloaded(name); });
  }

  /**
   * 章节的下载状态。剧情程序全部可播放、章节包、场景素材组与剧情语音都在
   * 索引里才算已下载；语音缺一部分也允许再下一次整章补齐。索引还没加载时
   * 返回 unknown，此时保留下载入口，不把「不知道」误判成「已下载」。
   * @param {object} chapter - skMapChapter 产出的章节。
   * @param {{voice?: boolean}} [options] - ``voice: false`` 时忽略剧情语音，仅供播放判定。
   * @returns {"ready"|"missing"|"unknown"} 下载状态。
   */
  function skChapterDownloadState(chapter, options) {
    if (!chapter) return "unknown";
    if (!SK_INDEX || !Array.isArray(SK_INDEX.entries)) return "unknown";
    var requireVoice = !options || options.voice !== false;
    var plan = skChapterAssetGroups(chapter);
    var chapterGroups = plan.chapterGroups;
    var groups = plan.groups;
    var voiceGroups = plan.voiceGroups;
    if (!chapterGroups.length && !groups.length && !voiceGroups.length) return "unknown";
    // 剧情程序必须真有文件：seed 的 story-program 条目只有入口，playable
    // 仍是快照里的 false，不能拿来当已下载。
    if (chapterGroups.some(function (group) { return !skStoryProgramPresent(group); })) return "missing";
    // 章节包在索引里有一条入口就算已下载，它本身常常不带 files；场景素材
    // 必须真有文件，否则 metadata seed 的占位条目会把整章误判为已下载。
    if (chapterGroups.some(function (group) { return !skIndexGroupPresent(group); })) return "missing";
    if (groups.some(function (group) { return !skIndexGroupDownloaded(group); })) return "missing";
    if (requireVoice && voiceGroups.some(function (group) { return !skIndexGroupDownloaded(group); })) return "missing";
    return "ready";
  }

  /**
   * 单集能否真正进入播放。剧情程序、场景素材或章节包任一缺失都不能承诺
   * 可播放；语音缺失不拦播放。
   * @param {object} chapter - skMapChapter 产出的章节。
   * @param {object} episode - skMapEpisode 产出的剧集。
   * @returns {{playable: boolean, reason: string}} 播放判定与不可播放原因。
   */
  function skEpisodePlaybackState(chapter, episode) {
    if (!episode) return { playable: false, reason: "没有该集" };
    if (!skStoryProgramPresent(episode.chapterAsset)) {
      return { playable: false, reason: "缺 story program" };
    }
    var state = skChapterDownloadState(chapter, { voice: false });
    if (state === "missing") {
      // 只下载 R18 话时，章级状态会因为普通话的素材与语音缺失而报 missing；
      // 章包与剧情程序都在时仍放行该 R18 集，缺的素材由播放层逐项提示。
      if (episode.r18 === true) {
        var chapterGroups = skChapterAssetGroups(chapter).chapterGroups;
        var bundleReady = chapterGroups.length > 0 && !chapterGroups.some(function (group) {
          return !skIndexGroupPresent(group);
        });
        if (bundleReady) return { playable: true, reason: "" };
      }
      return { playable: false, reason: "素材未下载" };
    }
    if (state === "unknown") return { playable: false, reason: "素材状态未知" };
    return { playable: true, reason: "" };
  }

  /**
   * R18 封面用的静帧名。新角色从资源包导入时 assets.still 可能为空，
   * 但静帧组本身已经下载；按章节号补出 st_<章节号>，找不到骨架时自然不显示。
   * @param {object} char - 当前角色。
   * @param {object} episode - 当前剧集。
   * @returns {string} 静帧组名；推不出来时返回空串。
   */
  function skStoryStillName(char, episode) {
    var chapter = char && char.storyChapter;
    var stills = (chapter && chapter.assets && Array.isArray(chapter.assets.still))
      ? chapter.assets.still
      : [];
    if (stills.length) return String(stills[0]);
    if (episode && episode.r18 === false) return "";
    var asset = chapter && (chapter.chapterAsset || chapter.characterId);
    return asset ? "st_" + String(asset) : "";
  }

  /**
   * 剧情静帧(st_*)的骨架三件套。R18 封面用整张 CG 的首帧，不再另找截图。
   * @param {string} name - 静帧名，如 st_1002002。
   * @returns {{skelUrl: string, atlasUrl: string, imageUrls: string[]}|null}
   */
  function skStillUrls(name) {
    if (!name) return null;
    var skel = null;
    var atlas = null;
    var textures = [];
    ((SK_INDEX && SK_INDEX.entries) || []).forEach(function (entry) {
      if (entry.group !== name) return;
      (entry.files || []).forEach(function (file) {
        if (file.role === "skel") skel = entry;
        else if (file.role === "atlas") atlas = entry;
        else if (file.role === "texture") textures.push(entry);
      });
    });
    if (!skel || !atlas || !textures.length) return null;
    try {
      return {
        skelUrl: entryUrl(SK_ASSET_BASE, skel, "skel"),
        atlasUrl: entryUrl(SK_ASSET_BASE, atlas, "atlas"),
        imageUrls: textures.map(function (entry) { return entryUrl(SK_ASSET_BASE, entry, "texture"); })
      };
    } catch (error) {
      return null;
    }
  }

  /**
   * 章节分页的固定槽位：总页数超过 7 时始终保留 7 个页码位，
   * 首尾、当前页与相邻页优先，其余用省略号占位，避免翻页时行宽跳动。
   * @param {number} page - 当前页。
   * @param {number} totalPages - 总页数。
   * @returns {(number|string)[]} 页码或 `gap`。
   */
  function skPaginationSlots(page, totalPages) {
    var total = Math.max(1, Number(totalPages) || 1);
    var current = skClampPage(page, total);
    if (total <= 7) {
      var all = [];
      for (var i = 1; i <= total; i++) all.push(i);
      return all;
    }
    if (current <= 4) return [1, 2, 3, 4, 5, "gap", total];
    if (current >= total - 3) return [1, "gap", total - 4, total - 3, total - 2, total - 1, total];
    return [1, "gap", current - 1, current, current + 1, "gap", total];
  }

  function skRenderChapterPagination(nav, pageData, onPage) {
    nav.textContent = "";
    nav.hidden = pageData.totalPages <= 1;
    if (nav.hidden) return;

    function addButton(label, target, ariaLabel, disabled, current) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.setAttribute("data-page", String(target));
      button.setAttribute("aria-label", ariaLabel);
      button.title = ariaLabel;
      if (disabled) button.disabled = true;
      if (current) button.setAttribute("aria-current", "page");
      button.addEventListener("click", function () { onPage(target); });
      nav.appendChild(button);
    }

    function addGap() {
      var gap = document.createElement("span");
      gap.className = "sk-pagination-gap";
      gap.setAttribute("aria-hidden", "true");
      gap.textContent = "…";
      nav.appendChild(gap);
    }

    addButton("‹", pageData.page - 1, "上一页", pageData.page <= 1, false);
    skPaginationSlots(pageData.page, pageData.totalPages).forEach(function (slot) {
      if (slot === "gap") addGap();
      else addButton(String(slot), slot, "第 " + slot + " 页", false, slot === pageData.page);
    });
    addButton("›", pageData.page + 1, "下一页", pageData.page >= pageData.totalPages, false);
  }

  function skMoveStoryPage(page, sourceNav) {
    if (page === skState.chapterPage) return;
    skState.chapterPage = page;
    skRenderStory();
    var nav = sourceNav === skChapterSheetPagination ? skChapterSheetPagination : skChapterPagination;
    var target = nav.querySelector('button[data-page="' + page + '"]');
    if (target) target.focus({ preventScroll: true });
  }

  function skSetChapterSearch(value) {
    skState.chapterQ = String(value || "");
    skState.chapterPage = 1;
    if (skChapterSearch) skChapterSearch.value = skState.chapterQ;
    if (skChapterSheetSearch) skChapterSheetSearch.value = skState.chapterQ;
    skRenderStory();
  }

  /**
   * 选第一个有章节的分类与部:主线 → 活动。
   * 本代只有部分剧情时主线可能为空,不能直接取 chapters[0]。
   * @returns {boolean} 找到可选章节时为 true。
   */
  function skPickInitialArc() {
    var arcs = ["main", "event"];
    for (var i = 0; i < arcs.length; i++) {
      skState.arc = arcs[i];
      var parts = skPartsForArc();
      var part = null;
      for (var j = 0; j < parts.length; j++) {
        if (parts[j].chapters && parts[j].chapters.length) {
          part = parts[j];
          break;
        }
      }
      if (!part) continue;
      skState.part = part.id;
      skState.chapter = part.chapters[0].id;
      skState.episode = 0;
      return true;
    }
    skState.arc = "main";
    skState.part = "";
    skState.chapter = "";
    skState.episode = 0;
    return false;
  }

  function skPartLabel(part) {
    if (part.label) return part.label;
    return Number(part.no) > 0 ? "第 " + Number(part.no) + " 部" : "其他章节";
  }

  function skSelectChapter(part, chapter) {
    var focused = document.activeElement;
    var focusedContainer = focused && focused.parentElement;
    var keepPartFocus = Boolean(focused && focused.classList && focused.classList.contains("sk-part"));
    var keepChapterFocus = Boolean(focused && focused.classList && focused.classList.contains("sk-chapter"));
    skState.part = part.id;
    skState.chapter = chapter.id;
    skState.episode = 0;
    skRenderStory();
    if (keepPartFocus) {
      var activePart = focusedContainer && $(".sk-part.is-active", focusedContainer);
      if (activePart) activePart.focus({ preventScroll: true });
    } else if (keepChapterFocus) {
      var activeChapter = $$(".sk-chapter", $("#skChapterList")).find(function (button) {
        return button.dataset.chapter === chapter.id;
      });
      if (activeChapter) activeChapter.focus({ preventScroll: true });
    }
  }

  function skRenderParts() {
    var box = $("#skPartList");
    var cap = $("#skChapterCap");
    skRenderPartButtons(box);
    cap.hidden = false;
    if (skState.arc !== "main") {
      cap.textContent = "活动剧情";
      return;
    }

    var current = skCurrentPart();
    if (!current.chapters.length) {
      cap.textContent = "本代没有主线剧情";
      return;
    }
    cap.textContent = skPartLabel(current);
  }

  function skRenderPartButtons(box) {
    var isMain = skState.arc === "main";
    box.textContent = "";
    box.hidden = !isMain;
    if (!isMain) return;
    var current = skCurrentPart();
    SK_STORY.main.forEach(function (part) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-part" + (part.id === current.id ? " is-active" : "");
      btn.setAttribute("aria-pressed", String(part.id === current.id));
      btn.setAttribute("aria-label", skPartLabel(part) + "，" + part.chapters.length + " 章");

      var no = document.createElement("span");
      no.className = "sk-part-no";
      no.textContent = part.label;

      var name = document.createElement("span");
      name.className = "sk-part-name";
      name.textContent = part.chapters.length + " 章";

      btn.appendChild(no);
      btn.appendChild(name);
      btn.addEventListener("click", function () {
        if (!part.chapters.length) return;
        if (part.id === skState.part) return;
        skState.chapterQ = "";
        skState.chapterPage = 1;
        if (skChapterSearch) skChapterSearch.value = "";
        if (skChapterSheetSearch) skChapterSheetSearch.value = "";
        skSelectChapter(part, part.chapters[0]);
      });
      box.appendChild(btn);
    });
  }

  function skRenderChapters() {
    var box = $("#skChapterList");
    var part = skCurrentPart();
    box.textContent = "";
    if (skChapterSearch) skChapterSearch.value = skState.chapterQ;
    if (skChapterSheetSearch) skChapterSheetSearch.value = skState.chapterQ;
    if (!part.chapters.length) {
      skState.chapterPage = 1;
      var empty = document.createElement("p");
      empty.className = "sk-empty";
      empty.textContent = "本代没有可选的剧情章节；导入剧情后会出现在这里。";
      box.appendChild(empty);
      $("#skChapterFoot").textContent =
        "0 " + (skState.arc === "main" ? "章" : "期") + " · 0 集";
      skChapterPagination.hidden = true;
      return;
    }
    var filtered = skFilteredChapters(part.chapters);
    var pageData = skStoryPageData(filtered, skState.chapterPage, SK_STORY_PAGE_SIZE);
    skState.chapterPage = pageData.page;
    if (!pageData.items.length) {
      var noMatch = document.createElement("p");
      noMatch.className = "sk-empty";
      noMatch.textContent = skState.chapterQ.trim() ? "没有匹配的剧情章节。" : "没有可显示的剧情章节。";
      box.appendChild(noMatch);
    }
    pageData.items.forEach(function (chapter, index) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-chapter" + (chapter.id === skState.chapter ? " is-active" : "");
      btn.dataset.chapter = chapter.id;
      btn.setAttribute("aria-pressed", String(chapter.id === skState.chapter));

      var idx = document.createElement("span");
      idx.className = "sk-chapter-idx";
      idx.textContent = String(pageData.start + index + 1).padStart(2, "0");

      var downloaded = skChapterDownloadState(chapter) === "ready";
      if (downloaded) btn.classList.add("is-downloaded");

      var name = document.createElement("span");
      name.className = "sk-chapter-name";
      name.textContent = chapter.label;

      var meta = document.createElement("span");
      meta.className = "sk-chapter-meta";
      // 整章素材没齐时集数仍显示，但可播放数记 0，避免把编译过的剧本
      // 当成已经能完整演出。
      var playable = downloaded
        ? chapter.episodes.filter(function (item) { return item.playable; }).length
        : 0;
      var episodeCount = chapter.episodes.length;
      var progress = document.createElement("progress");
      progress.className = "sk-mini-bar";
      progress.setAttribute("max", String(Math.max(1, episodeCount)));
      progress.setAttribute("value", String(playable));
      progress.setAttribute("aria-hidden", "true");
      meta.appendChild(document.createTextNode(episodeCount + " 集 "));
      meta.appendChild(progress);
      meta.appendChild(document.createTextNode(" " + playable + "/" + episodeCount));

      var dl = document.createElement("span");
      dl.className = "sk-chapter-dl";
      dl.title = downloaded ? "该章已下载" : "下载本章剧情素材(整章一个包)";
      dl.setAttribute("aria-label", downloaded ? "已下载 " + chapter.title : "下载 " + chapter.title);
      if (downloaded) {
        dl.classList.add("is-done");
        dl.innerHTML = SK_DONE_SVG;
      } else {
        dl.setAttribute("role", "button");
        dl.setAttribute("tabindex", "-1");
        dl.innerHTML = SK_DL_SVG;
      }

      btn.appendChild(idx);
      btn.appendChild(name);
      btn.appendChild(meta);
      btn.appendChild(dl);
      btn.addEventListener("click", function (event) {
        if (skIsLocal && event.target && event.target.closest && event.target.closest(".sk-chapter-dl")) {
          event.stopPropagation();
          skDownloadChapter(chapter);
          return;
        }
        if (skState.chapter === chapter.id) return;
        skSelectChapter(part, chapter);
      });
      box.appendChild(btn);
    });

    var kind = skState.arc === "main" ? "章" : "期";
    var range = pageData.total ? (pageData.start + 1) + "–" + pageData.end : "0";
    $("#skChapterFoot").textContent = "显示 " + range + " / " + pageData.total + " " + kind;
    skRenderChapterPagination(skChapterPagination, pageData, function (page) {
      skMoveStoryPage(page, skChapterPagination);
    });

    var active = $(".sk-chapter.is-active", box);
    if (active && box.clientHeight > 0) {
      var boxRect = box.getBoundingClientRect();
      var activeRect = active.getBoundingClientRect();
      if (activeRect.top < boxRect.top) {
        box.scrollTop += activeRect.top - boxRect.top - 4;
      } else if (activeRect.bottom > boxRect.bottom) {
        box.scrollTop += activeRect.bottom - boxRect.bottom + 4;
      }
    }
  }

  function skRenderPicker(chapter) {
    var part = skCurrentPart();
    var kicker = skState.arc === "main"
      ? skPartLabel(part)
      : "活动剧情 · " + SK_STORY.event.length + " 期";
    $("#skPickerKicker").textContent = kicker;
    var value = chapter ? chapter.title : "没有可选的章节";
    $("#skPickerValue").textContent = value;
    $("#skChapterPicker").setAttribute("aria-label", "选择剧情章节，当前 " + kicker + " · " + value);
    $("#skChapterSheetNote").textContent = skState.arc === "main"
      ? "主线 · " + SK_STORY.main.reduce(function (sum, item) { return sum + item.chapters.length; }, 0) + " 章"
      : "活动 · " + SK_STORY.event.length + " 期";
  }

  function skRenderChapterSheet() {
    var body = $("#skChapterSheetBody");
    var partList = $("#skChapterSheetPartList");
    body.textContent = "";
    skRenderPartButtons(partList);
    var part = skCurrentPart();
    if (skChapterSheetSearch) skChapterSheetSearch.value = skState.chapterQ;
    var filtered = skFilteredChapters(part.chapters);
    var pageData = skStoryPageData(filtered, skState.chapterPage, SK_STORY_PAGE_SIZE);
    skState.chapterPage = pageData.page;
    if (!part.chapters.length || !pageData.items.length) {
      var empty = document.createElement("p");
      empty.className = "sk-empty";
      empty.textContent = !part.chapters.length
        ? "本代没有可选的剧情章节。"
        : skState.chapterQ.trim() ? "没有匹配的剧情章节。" : "没有可显示的剧情章节。";
      body.appendChild(empty);
      skRenderChapterPagination(skChapterSheetPagination, pageData, function (page) {
        skMoveStoryPage(page, skChapterSheetPagination);
      });
      return;
    }
    var group = document.createElement("div");
    group.className = "sk-pick-group";
    var head = document.createElement("h3");
    head.textContent = skState.arc === "main" ? skPartLabel(part) : "活动剧情";
    group.appendChild(head);

    pageData.items.forEach(function (chapter, index) {
      var current = chapter.id === skState.chapter;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-pick";
      btn.setAttribute("aria-current", String(current));

      var no = document.createElement("span");
      no.className = "sk-pick-no";
      no.textContent = String(pageData.start + index + 1).padStart(2, "0");

      var text = document.createElement("span");
      text.className = "sk-pick-text";
      var name = document.createElement("span");
      name.className = "sk-pick-name";
      name.textContent = chapter.label;
      var meta = document.createElement("span");
      meta.className = "sk-pick-meta";
      var pickerDownloaded = skChapterDownloadState(chapter) === "ready";
      var playable = pickerDownloaded
        ? chapter.episodes.filter(function (item) { return item.playable; }).length
        : 0;
      meta.textContent = pickerDownloaded
        ? chapter.episodes.length + " 集 · 可播放 " + playable + "/" + chapter.episodes.length
        : chapter.episodes.length + " 集 · 素材未下载";
      text.appendChild(name);
      text.appendChild(meta);

      var tick = document.createElement("span");
      tick.className = "sk-pick-tick";
      tick.innerHTML = current
        ? '<svg class="od-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4.8 10.4 8.2 13.8 15.2 6.4" /></svg>'
        : "";

      btn.appendChild(no);
      btn.appendChild(text);
      btn.appendChild(tick);
      btn.addEventListener("click", function () {
        skSelectChapter(part, chapter);
        skCloseChapterSheet(true);
      });
      group.appendChild(btn);
    });
    body.appendChild(group);
    skRenderChapterPagination(skChapterSheetPagination, pageData, function (page) {
      skMoveStoryPage(page, skChapterSheetPagination);
    });
  }

  function skRenderEpisodes(chapter) {
    $("#skChapterTitle").textContent = chapter.title;
    $("#skChapterDesc").textContent = chapter.desc;
    $("#skChapterProgress").textContent = chapter.episodes.length + " 集";

    var list = $("#skEpisodeList");
    list.textContent = "";
    chapter.episodes.forEach(function (episode, index) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-ep" + (index === skState.episode ? " is-active" : "");
      btn.setAttribute("aria-pressed", String(index === skState.episode));
      btn.dataset.episode = String(index);
      var number = document.createElement("span");
      number.className = "sk-ep-no";
      number.textContent = skPad2(index + 1);
      var title = document.createElement("span");
      title.className = "sk-ep-title";
      var titleText = document.createElement("span");
      titleText.className = "sk-ep-name";
      titleText.textContent = episode.t;
      title.appendChild(titleText);
      if (episode.r18) {
        var badge = document.createElement("em");
        badge.className = "sk-r18-badge";
        badge.textContent = "R18";
        title.appendChild(badge);
      }
      var duration = document.createElement("span");
      duration.className = "sk-ep-dur";
      duration.textContent = episode.d;
      var state = document.createElement("span");
      state.className = "sk-ep-state";
      var playback = skEpisodePlaybackState(chapter, episode);
      state.textContent = playback.playable ? "可播放" : playback.reason;
      btn.appendChild(number);
      btn.appendChild(title);
      btn.appendChild(duration);
      btn.appendChild(state);
      btn.addEventListener("click", function () {
        skState.episode = index;
        skRenderStory();
      });

      list.appendChild(btn);
    });

    var activeEp = $(".sk-ep.is-active", list);
    if (activeEp && list.clientHeight > 0) {
      var listRect = list.getBoundingClientRect();
      var epRect = activeEp.getBoundingClientRect();
      if (epRect.top < listRect.top) {
        list.scrollTop += epRect.top - listRect.top - 4;
      } else if (epRect.bottom > listRect.bottom) {
        list.scrollTop += epRect.bottom - listRect.bottom + 4;
      }
    }
  }

  function skRenderStage(chapter) {
    var episode = chapter.episodes[skState.episode] || chapter.episodes[0];
    var part = skCurrentPart();
    var playback = skEpisodePlaybackState(chapter, episode);
    $("#skStageChapter").textContent = skState.arc === "main"
      ? skPartLabel(part) + " · " + chapter.title
      : chapter.title;
    $("#skStageTitle").textContent = skEpisodeTitleText(episode);
    $("#skStageSub").textContent = playback.playable
      ? skJoinText([episode.scenarioNo, "共 " + chapter.episodes.length + " 集"], " · ")
      : playback.reason + " · 不可播放";
    $("#skStageDur").textContent = chapter.episodes.length + " 集";
    $("#skStageBar").style.width = "0%";
    var play = $("#skStagePlay");
    play.setAttribute("aria-disabled", String(!playback.playable));
    play.setAttribute("aria-label", playback.playable ? "播放 " + chapter.title : playback.reason + "，暂不可播放");
    play.dataset.chapter = chapter.asset || "";
    play.dataset.playable = String(playback.playable);
  }

  function skRenderStoryLoading() {
    var failed = SK_STORY_LOAD_STATE === "error";
    var status = failed ? "剧情目录读取失败" : "剧情目录读取中";
    var detail = failed
      ? "读取失败：" + (SK_STORY_LOAD_ERROR || "未知错误") + "。离开后重新进入剧情可重试。"
      : "正在读取剧情目录。";
    $$("[data-sk-arc]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.getAttribute("data-sk-arc") === skState.arc));
    });
    $("#skPartList").textContent = "";
    $("#skChapterList").textContent = "";
    skChapterPagination.hidden = true;
    $("#skChapterCap").textContent = status;
    $("#skChapterFoot").textContent = status;
    $("#skPickerKicker").textContent = status;
    $("#skPickerValue").textContent = detail;
    $("#skChapterPicker").setAttribute("aria-label", status + "，" + detail);
    $("#skChapterTitle").textContent = status;
    $("#skChapterDesc").textContent = detail;
    $("#skChapterProgress").textContent = "—";
    var list = $("#skEpisodeList");
    list.textContent = "";
    var empty = document.createElement("p");
    empty.className = "sk-empty";
    empty.textContent = status + (failed ? "。" : "…");
    list.appendChild(empty);
    $("#skStageChapter").textContent = skState.arc === "main" ? "主线剧情" : "活动剧情";
    $("#skStageTitle").textContent = status;
    $("#skStageSub").textContent = detail;
    $("#skStageDur").textContent = "—";
    $("#skStageBar").style.width = "0%";
    var play = $("#skStagePlay");
    play.setAttribute("aria-disabled", "true");
    play.setAttribute("aria-label", status);
    play.dataset.chapter = "";
    play.dataset.playable = "false";
  }

  function skRenderStory() {
    if (SK_STORY_LOAD_STATE !== "loaded") {
      skRenderStoryLoading();
      return;
    }
    $$("[data-sk-arc]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.getAttribute("data-sk-arc") === skState.arc));
    });
    var chapter = skCurrentChapter();
    skRenderParts();
    skRenderChapters();
    if (!skChapterSheet.hidden) skRenderChapterSheet();
    skRenderPicker(chapter);
    skWriteStoryUrlState();
    if (!chapter) {
      skRenderEmptyStory();
      return;
    }
    skRenderEpisodes(chapter);
    skRenderStage(chapter);
  }

  /**
   * 本代没有章节时的可读空态:清掉旧的选集与播放台信息,不抛异常。
   * @returns {void}
   */
  function skRenderEmptyStory() {
    $("#skChapterTitle").textContent = "本代没有可选的剧情章节";
    $("#skChapterDesc").textContent = "这一代只导入了部分资源；导入剧情后章节会出现在这里。";
    $("#skChapterProgress").textContent = "0 集";
    var list = $("#skEpisodeList");
    list.textContent = "";
    var empty = document.createElement("p");
    empty.className = "sk-empty";
    empty.textContent = "没有可播放的剧集。";
    list.appendChild(empty);
    $("#skStageChapter").textContent = skState.arc === "main"
      ? "主线剧情"
      : "活动剧情";
    $("#skStageTitle").textContent = "没有可播放的剧情";
    $("#skStageSub").textContent = "本机代际只有部分资源；导入剧情后会出现在这里。";
    $("#skStageDur").textContent = "0 集";
    $("#skStageBar").style.width = "0%";
    var play = $("#skStagePlay");
    play.setAttribute("aria-disabled", "true");
    play.setAttribute("aria-label", "没有可播放的剧情");
    play.dataset.chapter = "";
    play.dataset.playable = "false";
  }

  $$("[data-sk-arc]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var arc = btn.getAttribute("data-sk-arc");
      if (skState.arc === arc) return;
      var previousArc = skState.arc;
      skState.arc = arc;
      var first = skPartsForArc()[0];
      // 角色/活动分类可能没有章节;没有可选项时留在原分类,不让渲染崩掉。
      if (!first || !first.chapters.length) {
        skState.arc = previousArc;
        return;
      }
      skState.part = first.id;
      skState.chapter = first.chapters[0].id;
      skState.episode = 0;
      skState.chapterPage = 1;
      skRenderStory();
    });
  });

  if (skChapterSearch) {
    skChapterSearch.addEventListener("input", function () {
      skSetChapterSearch(skChapterSearch.value);
    });
  }
  if (skChapterSheetSearch) {
    skChapterSheetSearch.addEventListener("input", function () {
      skSetChapterSearch(skChapterSheetSearch.value);
    });
  }

  /* ---------- favourites ---------- */
  function skRosterChars() {
    return SK_CHARS.filter(skIsRosterEligible);
  }

  function skFavoriteCount() {
    return skRosterChars().filter(function (unit) { return skFavSet.has(unit.id); }).length;
  }

  function skSyncFav() {
    skFavOnlyCount.textContent = String(skFavoriteCount());
    $$("[data-fav-id]").forEach(function (btn) {
      var id = btn.getAttribute("data-fav-id");
      var char = SK_BY_ID[id];
      var on = skFavSet.has(id);
      btn.setAttribute("aria-pressed", String(on));
      var label = char ? char.name + (char.unitName ? " · " + char.unitName : "") : "角色";
      btn.setAttribute("aria-label", (on ? "取消收藏 " : "收藏 ") + label);
    });
    skFavOnlyBtn.setAttribute("aria-label",
      (skState.favOnly ? "显示全部服装" : "只看收藏") + "，当前收藏 " + skFavoriteCount() + " 套服装");
  }

  function skSyncFavOnly() {
    skFavOnlyBtn.setAttribute("aria-pressed", String(skState.favOnly));
    skSyncFav();
  }

  function skToggleFav(id) {
    var char = SK_BY_ID[id];
    if (!char || !skIsRosterEligible(char)) return;
    var on;
    var label = char.name + (char.unitName ? " · " + char.unitName : "");
    if (skFavSet.has(id)) {
      skFavSet.delete(id);
      on = false;
      toast("已取消收藏「" + label + "」");
    } else {
      skFavSet.add(id);
      on = true;
      toast("已收藏「" + label + "」");
    }
    writeStore(SK_FAV_KEY, JSON.stringify(Array.from(skFavSet)));
    skSyncFav();

    if (skState.favOnly) {
      var keepFocus = !skCharDetail.hidden ? false :
        !!(document.activeElement && document.activeElement.classList && document.activeElement.classList.contains("sk-fav"));
      skRenderCharacters(false);
      if (keepFocus) {
        var again = skGrid.querySelector('.sk-fav[data-fav-id="' + id + '"]');
        if (again) again.focus();
        else if (!on) skFavOnlyBtn.focus();
      }
    }
  }

  /* ---------- character filters and sorting ---------- */
  function skActiveFilterCount() {
    return skState.download && skState.download !== "all" ? 1 : 0;
  }

  /**
   * 一套服装是否已经下全。与名册统计同一口径：四类资源都是 ready 或 none。
   * @param {object} char - 单位。
   * @returns {boolean} 没有缺口时返回 true。
   */
  function skUnitDownloaded(char) {
    if (!char) return false;
    return ["portrait", "animation", "voice", "story"].every(function (kind) {
      var state = skUnitResourceState(char, kind);
      return state === "ready" || state === "none";
    });
  }

  function skUnitResourceState(char, kind) {
    if (!char) return "missing";
    var availability = skAvailabilityUnit(char);
    if (kind === "portrait") {
      if (char.portrait) return "ready";
      return availability && availability.sprite === true ? "missing" : "none";
    }
    if (kind === "animation") {
      var gallery = char.gallery || {};
      var hasCutin = Boolean(gallery.bc || gallery.ex);
      var hasTransform = Boolean(gallery.tf && gallery.tf.length);
      // bc/ex 与 tf 是两套资源，只到一套仍算缺包；两套都有才算演出已入库。
      if (!hasCutin && !hasTransform) {
        return availability && (availability.cutin === true || availability.anim === true) ? "missing" : "none";
      }
      return hasCutin && hasTransform ? "ready" : "missing";
    }
    if (kind === "story") {
      if (SK_STORY_LOAD_STATE !== "loaded") {
        return SK_STORY_LOAD_STATE === "error" ? "unknown" : "pending";
      }
      var episodes = Array.isArray(char.storyEpisodes) ? char.storyEpisodes : [];
      // 官方声明的章包和本机未编译的章节都算缺口。
      if (!char.storyChapter) return availability && availability.story === true ? "missing" : "none";
      if (!episodes.length) return "missing";
      var chapterState = typeof skChapterDownloadState === "function"
        ? skChapterDownloadState(char.storyChapter)
        : "unknown";
      if (chapterState === "ready") return "ready";
      var playable = episodes.filter(function (episode) { return episode && episode.playable === true; }).length;
      if (playable === episodes.length) return chapterState === "unknown" ? "unknown" : "partial";
      return playable ? "partial" : "missing";
    }
    if (kind === "voice") {
      var tracks = Array.isArray(char.voiceTracks) ? char.voiceTracks : [];
      var storyVoiceGroups = skChapterAssetGroups(char.storyChapter || {}).voiceGroups;
      var storyVoiceMissing = skStoryVoiceMissing(char);
      if (!tracks.length) {
        return (availability && availability.voice === true) || storyVoiceGroups.length
          ? "missing" : "none";
      }
      if (skVoiceStatusError) return "unknown";
      if (SK_SPLIT && !SK_BOOK_VOICES) return "pending";
      var ready = tracks.filter(function (track) { return track.fileState === "ready"; }).length;
      var pending = tracks.some(function (track) { return track.fileState === "pending"; });
      if (ready === tracks.length) return storyVoiceMissing ? "partial" : "ready";
      if (ready) return "partial";
      if (pending) return "pending";
      return "missing";
    }
    return "unknown";
  }

  function skAvailabilityUnit(char) {
    if (!char || typeof SK_AVAILABILITY === "undefined" || !SK_AVAILABILITY || !SK_AVAILABILITY.units) return null;
    var unit = SK_AVAILABILITY.units[String(char.id)];
    return unit && typeof unit === "object" ? unit : null;
  }

  /** 资源轨的可见文案:能给出数量的就用数量,避免满屏含糊的「部分」。 */
  function skResourceStatusText(char, kind) {
    var state = skUnitResourceState(char, kind);
    if (state === "partial") {
      if (kind === "voice") {
        var tracks = char.voiceTracks || [];
        var ready = tracks.filter(function (track) { return track.fileState === "ready"; }).length;
        if (tracks.length && ready === tracks.length && skStoryVoiceMissing(char)) {
          return { state: state, label: "剧情语音缺", shortLabel: "剧情语音缺" };
        }
        return { state: state, label: ready + "/" + tracks.length };
      }
      if (kind === "story") {
        var episodes = char.storyEpisodes || [];
        var playable = episodes.filter(function (episode) { return episode && episode.playable === true; }).length;
        var allPlayable = episodes.length > 0 && playable === episodes.length;
        var count = playable + "/" + episodes.length;
        // 剧本都编译过、素材却没齐时只能算「缺素材」，不能说可播放。
        return {
          state: state,
          label: allPlayable ? count + " · 素材未下载" : count,
          // 卡片只放得下一行；完整说明留在 aria-label 与 title 里。
          shortLabel: allPlayable ? count + " · 素材未下载" : count,
          storyAssetsMissing: allPlayable
        };
      }
    }
    var labels = { ready: "已入库", partial: "部分", missing: "未入库", pending: "读取中…", unknown: "未知", none: "无" };
    return { state: state, label: labels[state] };
  }

  function skResourceAria(kind, status) {
    var names = { portrait: "立绘", animation: "动画", voice: "语音", story: "剧情" };
    if (status.state === "none") return names[kind] + "：该服装没有这项资源";
    if (status.state === "missing") return names[kind] + "：未入库";
    if (kind === "story" && status.storyAssetsMissing) return names[kind] + "：" + status.label;
    if (status.state === "partial") return names[kind] + "：" + status.label + " 可用";
    if (status.state === "pending") return names[kind] + "：读取中";
    if (status.state === "unknown") return names[kind] + "：读取失败";
    return names[kind] + "：已入库";
  }

  /**
   * 名册头部的实时统计。已下载 = 这套服装的四类资源都没有缺口；
   * 本代没有该类资源(none)不算缺口，避免把「没有动画」误报成未下载。
   * @returns {{groups: number, outfits: number, downloaded: number, missing: number}}
   */
  function skRosterSummary() {
    var chars = skRosterChars();
    var summary = {
      groups: skBuildCharacterGroups(chars).length,
      outfits: chars.length,
      downloaded: 0,
      missing: 0
    };
    chars.forEach(function (char) {
      var complete = ["portrait", "animation", "voice", "story"].every(function (kind) {
        var state = skUnitResourceState(char, kind);
        return state === "ready" || state === "none";
      });
      if (complete) summary.downloaded += 1;
      else summary.missing += 1;
    });
    return summary;
  }

  function skSyncRosterStats() {
    if (!skRosterStats) return;
    var summary = skRosterSummary();
    skRosterStats.innerHTML =
      "<span><strong>" + summary.groups + "</strong> 位角色</span>" +
      "<span><strong>" + summary.outfits + "</strong> 套服装</span>" +
      '<span class="sk-roster-downloaded"><strong>' + summary.downloaded + "</strong> 套已下载</span>" +
      '<span class="sk-roster-missing"><strong>' + summary.missing + "</strong> 套未下载</span>";
  }

  /**
   * 同步详情页三个单独下载按钮的可用状态。
   *
   * 已入库的轨道不再提供下载：立绘按 `portrait` 判定，语音要求每条都有本机文件，
   * 剧情沿用整章下载状态。`none` 表示这一代没有该类资源，同样不必下载。
   * @param {object} char - 当前详情单位。
   * @returns {void}
   */
  function skSyncDetailDownloads(char) {
    if (!char) return;
    var sprites = $("#skDlSprites");
    if (sprites) {
      var portraitReady = skUnitResourceState(char, "portrait") === "ready";
      sprites.disabled = portraitReady;
      sprites.title = portraitReady ? "该角色立绘已下载" : "下载该角色的立绘与静帧";
      sprites.setAttribute("aria-label", portraitReady ? "立绘已下载" : "下载角色立绘");
    }
    var animation = $("#skDlAnimation");
    if (animation) {
      var animationState = skUnitResourceState(char, "animation");
      var animationDone = animationState === "ready";
      var animationNone = animationState === "none";
      animation.disabled = animationDone || animationNone;
      animation.title = animationDone ? "该角色动画已下载" : (animationNone ? "该角色没有动画资源" : "下载该角色的动画");
      animation.setAttribute("aria-label", animationDone ? "动画已下载" : (animationNone ? "没有动画资源" : "下载角色动画"));
    }
    var voice = $("#skDlVoice");
    if (voice) {
      var voiceState = skUnitResourceState(char, "voice");
      var voiceDone = voiceState === "ready";
      var voiceNone = voiceState === "none";
      voice.disabled = voiceDone || voiceNone;
      voice.title = voiceDone ? "该角色语音已下载" : (voiceNone ? "该角色没有语音资源" : "下载该角色语音");
      voice.setAttribute("aria-label", voiceDone ? "语音已下载" : (voiceNone ? "没有语音资源" : "下载角色语音"));
    }
    var story = $("#skDlStory");
    if (story) {
      var chapter = char.storyChapter;
      var storyLoading = SK_STORY_LOAD_STATE !== "loaded";
      var hasStory = !storyLoading && !!(chapter && (chapter.chapterAsset || chapter.asset));
      var storyReady = hasStory && skChapterDownloadState(chapter) === "ready";
      var hasR18 = skCharHasR18(char);
      story.disabled = !hasStory || storyReady;
      story.title = storyLoading ? "剧情目录读取中"
        : !hasStory ? "该角色没有剧情章节" : (storyReady ? "该角色剧情已下载" : "下载该角色的剧情整章包");
      story.setAttribute("aria-label", storyLoading ? "剧情目录读取中"
        : storyReady ? "剧情已下载" : "下载角色剧情");
      var chapterOption = $("#skDlStoryAll");
      if (chapterOption) {
        chapterOption.disabled = !hasStory || storyReady;
        chapterOption.title = storyLoading ? "剧情目录读取中"
          : storyReady ? "该角色剧情已下载" : "下载完整剧情章节包";
      }
      var r18Option = $("#skDlStoryR18");
      if (r18Option) {
        r18Option.disabled = !hasStory || !hasR18 || storyReady;
        r18Option.title = storyLoading ? "剧情目录读取中"
          : !hasStory ? "该角色没有剧情章节"
          : storyReady ? "该角色剧情已下载"
            : hasR18 ? "与整章剧情相同：章节包和场景素材共用，不能按集拆包" : "该角色没有 R18 话";
      }
    }
  }

  function skFilteredList() {
    var q = skState.q.trim().toLowerCase();
    var list = skRosterChars().filter(function (char) {
      if (skState.favOnly && !skFavSet.has(char.id)) return false;
      if (skState.download === "downloaded" && !skUnitDownloaded(char)) return false;
      if (skState.download === "missing" && skUnitDownloaded(char)) return false;
      if (q) {
        var hay = [char.id, char.name, char.fullName, char.unitName, char.cv].join(" ").toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    });

    var direction = skState.sortDir === "desc" ? -1 : 1;
    list.sort(function (a, b) {
      return String(a.id).localeCompare(String(b.id), "en") * direction;
    });

    return list;
  }

  function skSyncFilterUi() {
    var active = skActiveFilterCount();
    skFilterCount.hidden = active === 0;
    skFilterCount.textContent = String(active);

    $$("[data-sk-filter]").forEach(function (btn) {
      var key = btn.getAttribute("data-sk-filter");
      var value = btn.getAttribute("data-sk-value");
      btn.setAttribute("aria-pressed", String(skState[key] === value));
    });

    skFilterApply.textContent = "查看 " + skFilteredList().length + " 套服装";
    skSyncFavOnly();
    skSyncRosterStats();
  }

  /**
   * 角色列表的筛选入口：下载状态在桌面内联显示，手机走筛选面板。
   * @returns {void}
   */
  function skRenderFilterControls() {
    skBuildDownloadFilters(skInlineFilters);
    skBuildDownloadFilters(skFilterBody);
    if (skFilterBtn) skFilterBtn.hidden = false;
    skInlineFilters.hidden = false;
    skSyncFilterUi();
  }

  /**
   * 在一处容器里生成「全部 / 已下载 / 未下载」三个筛选项。
   * @param {HTMLElement} container - 内联栏或手机筛选面板。
   * @returns {void}
   */
  function skBuildDownloadFilters(container) {
    if (!container) return;
    container.textContent = "";
    var row = document.createElement("div");
    row.className = "sk-filter-row";
    var label = document.createElement("span");
    label.className = "sk-filter-label";
    label.textContent = "下载";
    row.appendChild(label);
    [["all", "全部"], ["downloaded", "已下载"], ["missing", "未下载"]].forEach(function (pair) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-chip";
      btn.setAttribute("data-sk-filter", "download");
      btn.setAttribute("data-sk-value", pair[0]);
      btn.textContent = pair[1];
      btn.addEventListener("click", function () {
        skState.download = pair[0];
        skRenderCharacters(true);
      });
      row.appendChild(btn);
    });
    container.appendChild(row);
  }

  function skBuildResourceRail(char) {
    var rail = document.createElement("span");
    rail.className = "sk-resource-rail";
    rail.id = "skResourceRail-" + char.id;
    rail.setAttribute("role", "list");
    rail.setAttribute("aria-label", "资源下载状态");
    // 四类资源固定压成一行状态点，缺口另占一行摘要；两类都保持单行，
    // 同一网格行里的卡片不会因为某套服装缺资源而被撑高。
    var gaps = [];
    var summaryState = "ready";
    var summaryRank = 0;
    var stateRank = { missing: 1, pending: 2, partial: 3, unknown: 4 };
    [["portrait", "立绘"], ["animation", "动画"], ["voice", "语音"], ["story", "剧情"]]
      .forEach(function (pair) {
        var status = skResourceStatusText(char, pair[0]);
        var item = document.createElement("span");
        item.className = "sk-resource";
        item.dataset.state = status.state;
        item.dataset.kind = pair[0];
        if (status.storyAssetsMissing) item.dataset.storyAssetsMissing = "true";
        item.setAttribute("role", "listitem");
        var aria = skResourceAria(pair[0], status);
        item.setAttribute("aria-label", aria);
        item.title = aria.replace("：", " · ");

        var label = document.createElement("span");
        label.className = "sk-resource-name";
        label.textContent = pair[1];
        var value = document.createElement("span");
        value.className = "sk-resource-value";
        value.textContent = status.shortLabel || status.label;
        item.appendChild(label);
        item.appendChild(value);
        rail.appendChild(item);

        if (status.state !== "ready" && status.state !== "none") {
          gaps.push(pair[1] + " " + (status.shortLabel || status.label));
          if ((stateRank[status.state] || 0) > summaryRank) {
            summaryRank = stateRank[status.state] || 0;
            summaryState = status.state;
          }
        }
      });
    rail.dataset.summary = gaps.length ? gaps.join(" · ") : "资源齐全";
    rail.dataset.summaryState = summaryState;
    rail.title = gaps.length ? gaps.join("，") : "四类资源均已入库";
    return rail;
  }

  function skIsUnimplemented(char) {
    if (!char) return false;
    var id = String(char.id);
    if (Object.prototype.hasOwnProperty.call(char, "implementationStatus")) {
      return char.implementationStatus === "not_in_catalog";
    }
    // Legacy fallback: only unannotated g0083 book data verified against the official
    // main+voice catalog hash a6efbc1e3f706a0189633ed19b101743. Recheck on catalog changes.
    return SK_GENERATION === "g0083" && ["600102", "1004002", "1020003"].indexOf(id) !== -1;
  }

  function skIsRosterEligible(char) {
    if (!char || char.id == null) return false;
    // 完整名单只确认资源存在，不能恢复旧名册行的展示字段。
    if (char._roster_discovered === true) return false;
    if (SK_OFFICIAL_UNIT_IDS !== null) return SK_OFFICIAL_UNIT_IDS.has(String(char.id));
    return !skIsUnimplemented(char);
  }

  function skBuildCard(char) {
    if (!char) return document.createElement("article");
    var unimplemented = skIsUnimplemented(char);
    var unimplementedReason = "当前官方客户端资源目录未收录";
    var card = document.createElement("article");
    card.className = "sk-card";
    card.dataset.id = char.id;
    card.dataset.cardId = char.id;
    card.setAttribute("role", "listitem");
    var cardLabel = char.name + (char.unitName ? " · " + char.unitName : "") +
      (unimplemented ? "，未实装，" + unimplementedReason : "");
    card.setAttribute("aria-label", cardLabel);

    var hit = document.createElement("button");
    hit.type = "button";
    hit.className = "sk-card-hit";
    hit.setAttribute("aria-label", "查看 " + cardLabel + " 的角色档案");
    hit.setAttribute("aria-describedby", "skResourceRail-" + char.id);
    if (unimplemented) hit.title = unimplementedReason;

    var portrait = document.createElement("span");
    portrait.className = "sk-portrait p" + char.motif + (char.iconUrl ? "" : " is-missing");
    if (!char.iconUrl) {
      portrait.innerHTML = '<span class="sk-pid" aria-hidden="true">' + char.id + "</span>";
    }
    if (char.iconUrl) {
      // 总览卡用方形图鉴头像，不在这里挂 Spine：295 套服装同时挂 WebGL 上下文
      // 会触发浏览器上限，反而整片变空。立绘留给详情页。
      portrait.innerHTML += '<img class="sk-card-img" src="' + escapeHtml(char.iconUrl) + '" alt="" width="128" height="128" loading="lazy" decoding="async" />';
    }
    portrait.innerHTML += '<span class="sk-asset-status"' + (char.iconUrl ? ' hidden' : '') + '>' +
      escapeHtml(char.iconUrl || char.portrait ? "图鉴头像未入库" : "头像与立绘均未入库") + "</span>";
    var cardImage = $(".sk-card-img", portrait);
    if (cardImage) {
      cardImage.addEventListener("error", function () {
        cardImage.hidden = true;
        var imageStatus = $(".sk-asset-status", portrait);
        if (imageStatus) {
          imageStatus.hidden = false;
          imageStatus.textContent = char.portrait
            ? "图鉴头像读取失败 · 立绘已入库"
            : "图鉴头像读取失败 · 立绘也未入库";
        }
      }, { once: true });
    }
    if (unimplemented) {
      var implementationTag = document.createElement("span");
      implementationTag.className = "sk-ptag";
      implementationTag.textContent = "未实装";
      implementationTag.title = unimplementedReason;
      implementationTag.setAttribute("aria-label", "未实装，" + unimplementedReason);
      portrait.appendChild(implementationTag);
    }

    var body = document.createElement("span");
    body.className = "sk-card-body";
    var title = document.createElement("span");
    title.className = "sk-card-title";
    var name = document.createElement("span");
    name.className = "sk-card-name";
    name.textContent = skVisibleName(char.name) || ("新单位 " + char.id);
    title.appendChild(name);
    var meta = document.createElement("span");
    meta.className = "sk-card-meta";
    meta.textContent = skVisibleName(char.unitName) || "新服装（待补称号）";
    meta.title = meta.textContent;
    body.appendChild(title);
    body.appendChild(meta);
    body.appendChild(skBuildResourceRail(char));

    hit.appendChild(portrait);
    hit.appendChild(body);
    hit.addEventListener("click", function () {
      skReturnScroll = window.scrollY;
      skReturnId = char.id;
      window.location.hash = "#/characters/" + char.id;
    });

    var fav = document.createElement("button");
    fav.type = "button";
    fav.className = "sk-fav";
    fav.setAttribute("data-fav-id", char.id);
    var favorite = skFavSet.has(char.id);
    fav.setAttribute("aria-pressed", String(favorite));
    fav.setAttribute("aria-label", (favorite ? "取消收藏 " : "收藏 ") + cardLabel);
    fav.innerHTML = SK_STAR_SVG;
    fav.addEventListener("click", function (event) {
      event.stopPropagation();
      skToggleFav(char.id);
    });

    card.appendChild(hit);
    card.appendChild(fav);
    return card;
  }

  function skRenderCharacters(reset) {
    var list = skFilteredList();
    var fragment = document.createDocumentFragment();

    list.forEach(function (char) { fragment.appendChild(skBuildCard(char)); });
    skGrid.textContent = "";
    skGrid.appendChild(fragment);

    skGrid.hidden = list.length === 0;
    skEmpty.hidden = list.length !== 0;
    var filtering = Boolean(skState.q.trim() || skState.favOnly || skState.download !== "all");
    skResults.hidden = !filtering;
    skResults.textContent = filtering ? "筛选出 " + list.length + " 套服装" : "";

    skSyncFilterUi();
    skSyncSortUi();
    skCharsDirty = false;
  }

  function skRefreshVoiceResourceCards(message, errorMessage) {
    if (skCharacters.hidden || skRoster.hidden) return false;
    var active = document.activeElement;
    var focusedCard = active && active.closest ? active.closest(".sk-card") : null;
    var cardId = focusedCard && focusedCard.dataset.cardId;
    var selector = active && active.classList && active.classList.contains("sk-fav") ? ".sk-fav" : ".sk-card-hit";
    skRenderCharacters(false);
    if (skDetailChar) skSyncDetailDownloads(skDetailChar);
    if (cardId) {
      var nextCard = $$(".sk-card", skGrid).find(function (card) { return card.dataset.cardId === cardId; });
      var target = nextCard && $(selector, nextCard);
      if (target) target.focus({ preventScroll: true });
    }
    if (message) toast(message);
    if (errorMessage) toast(errorMessage);
    return true;
  }

  /** 刷新剧情目录到达后受影响的角色资源轨，保留列表滚动与仍可见的焦点。 @returns {void} */
  function skRefreshStoryResourceCards() {
    if (skRoster.hidden || skCharacters.hidden) return;
    var focused = document.activeElement;
    var focusedCard = focused && focused.closest ? focused.closest(".sk-card") : null;
    var focusedId = focusedCard && focusedCard.dataset.cardId;
    var focusSelector = focused && focused.classList && focused.classList.contains("sk-fav")
      ? ".sk-fav"
      : ".sk-card-hit";
    if (skState.download !== "all") {
      var scrollTop = window.scrollY;
      skRenderCharacters(false);
      window.scrollTo({ top: scrollTop, behavior: "auto" });
      if (focusedId) {
        var focusedNext = $$(".sk-card", skGrid).find(function (card) { return card.dataset.cardId === focusedId; });
        var focusTarget = focusedNext && $(focusSelector, focusedNext);
        if (focusTarget) focusTarget.focus({ preventScroll: true });
      }
      return;
    }
    $$(".sk-card", skGrid).forEach(function (card) {
      var char = SK_BY_ID[card.dataset.cardId];
      var rail = $(".sk-resource-rail", card);
      if (!char || !rail || !rail.parentNode) return;
      rail.parentNode.replaceChild(skBuildResourceRail(char), rail);
    });
    skSyncFilterUi();
  }

  skSearch.addEventListener("input", function () {
    skState.q = skSearch.value;
    skCharsDirty = true;
    skRenderCharacters(true);
  });

  skFavOnlyBtn.addEventListener("click", function () {
    skState.favOnly = !skState.favOnly;
    skRenderCharacters(true);
  });

  $("#skResetFilters").addEventListener("click", function () {
    skState.favOnly = false;
    skState.download = "all";
    skState.q = "";
    skSearch.value = "";
    skRenderCharacters(true);
  });

  /* sort: 只按编号排序, 按钮同时显示排序键与方向 */
  function skSyncSortUi() {
    var direction = skState.sortDir === "desc" ? "降序" : "升序";
    if (skSortDirBtn) {
      skSortDirBtn.setAttribute("data-dir", skState.sortDir);
      skSortDirBtn.setAttribute("aria-label", "当前按编号" + direction + "，点击切换为" + (skState.sortDir === "desc" ? "升序" : "降序"));
    }
    if (skSortDirLabel) skSortDirLabel.textContent = direction;
  }

  function skToggleSortDir() {
    skState.sortDir = skState.sortDir === "desc" ? "asc" : "desc";
    skSyncSortUi();
    skRenderCharacters(true);
  }

  if (skSortDirBtn) {
    skSortDirBtn.addEventListener("click", skToggleSortDir);
  }

  /* ---------- mobile filter sheet ---------- */
  function skOpenFilter() {
    skSheetLastFocus = document.activeElement;
    skSyncFilterUi();
    skFilterSheet.hidden = false;
    skSheetScrim.hidden = false;
    lockBody(true);
    window.setTimeout(function () { $("#skFilterClose").focus(); }, 30);
  }

  function skCloseFilter(restoreFocus) {
    if (skFilterSheet.hidden) return;
    var target = skSheetLastFocus;
    skFilterSheet.hidden = true;
    skSheetScrim.hidden = true;
    skSheetLastFocus = null;
    lockBody(!skChapterSheet.hidden);
    if (restoreFocus && target && target.focus) target.focus();
  }

  skFilterBtn.addEventListener("click", skOpenFilter);
  $("#skFilterClose").addEventListener("click", function () { skCloseFilter(true); });
  skSheetScrim.addEventListener("click", function () { skCloseFilter(false); });
  $("#skFilterApply").addEventListener("click", function () { skCloseFilter(true); });
  $("#skFilterReset").addEventListener("click", function () {
    skState.favOnly = false;
    skState.download = "all";
    skRenderCharacters(true);
  });

  /* ---------- mobile chapter picker (部 → 章) ---------- */
  function skOpenChapterSheet() {
    if (!skChapterSheet.hidden) return;
    skChapterLastFocus = document.activeElement;
    skRenderChapterSheet();
    skChapterSheet.hidden = false;
    skChapterScrim.hidden = false;
    skChapterPicker.setAttribute("aria-expanded", "true");
    lockBody(true);
    var current = $("#skChapterSheetBody [aria-current='true']");
    if (current && current.scrollIntoView) current.scrollIntoView({ block: "center" });
    window.setTimeout(function () { $("#skChapterClose").focus(); }, 30);
  }

  function skCloseChapterSheet(restoreFocus) {
    if (skChapterSheet.hidden) return;
    var target = skChapterLastFocus;
    skChapterSheet.hidden = true;
    skChapterScrim.hidden = true;
    skChapterLastFocus = null;
    skChapterPicker.setAttribute("aria-expanded", "false");
    lockBody(!skFilterSheet.hidden);
    if (restoreFocus && target && target.focus) target.focus({ preventScroll: true });
  }

  skChapterPicker.addEventListener("click", skOpenChapterSheet);
  $("#skChapterClose").addEventListener("click", function () { skCloseChapterSheet(true); });
  skChapterScrim.addEventListener("click", function () { skCloseChapterSheet(true); });

  /* ---------- character detail ---------- */
  /** @param {object[]} skins - 骨架皮肤名。@returns {string[]} 按数字排好的 faceN。 */
  function skFaceSkins(skins) {
    return (skins || []).filter(function (name) {
      return /^face\d+$/u.test(name);
    }).sort(function (left, right) {
      return Number(left.slice(4)) - Number(right.slice(4));
    });
  }

  /** @returns {void} 清空表情与缩放控件,但不销毁骨架。 */
  function skResetPortraitTools() {
    var showcase = $("#skShowcase");
    if (showcase) showcase.classList.remove("has-faces");
    var faceBar = $("#skFaceBar");
    var faceList = $("#skFaceList");
    if (faceList) faceList.textContent = "";
    if (faceBar) faceBar.hidden = true;
    var faceLabel = $("#skFaceLabel");
    if (faceLabel) faceLabel.textContent = "表情";
    var zoom = $("#skZoom");
    if (zoom) zoom.hidden = true;
    var reset = $("#skZoomReset");
    if (reset) {
      reset.textContent = "100%";
      reset.disabled = true;
    }
    var zoomOut = $("#skZoomOut");
    var zoomIn = $("#skZoomIn");
    if (zoomOut) zoomOut.disabled = true;
    if (zoomIn) zoomIn.disabled = true;
  }

  /** @returns {void} 把缩放百分比与按钮禁用状态同步到页面。 */
  function skSyncZoomUi() {
    var zoom = $("#skZoom");
    if (!zoom) return;
    var viewer = skShowcaseSpine;
    if (!viewer || !viewer.ready) {
      zoom.hidden = true;
      return;
    }
    zoom.hidden = false;
    var view = viewer.view;
    var percent = Math.round(view.scale * 100);
    var reset = $("#skZoomReset");
    if (reset) {
      reset.textContent = percent >= 600 ? "MAX" : percent + "%";
      reset.disabled = view.scale === 1 && view.panX === 0 && view.panY === 0;
    }
    var zoomOut = $("#skZoomOut");
    var zoomIn = $("#skZoomIn");
    if (zoomOut) zoomOut.disabled = view.scale <= 0.7501;
    if (zoomIn) zoomIn.disabled = view.scale >= 5.999;
  }

  /**
   * 绑定立绘手势:滚轮/双指缩放、单指或鼠标拖动平移。
   * 监听器挂在每次新建的 slot 上,slot 被替换后随节点一起回收。
   * @param {HTMLElement} slot - 骨架容器。@param {object} viewer - mountSpine 句柄。
   * @returns {void}
   */
  function skBindPortraitGestures(slot, viewer) {
    function anchorAt(clientX, clientY) {
      var rect = slot.getBoundingClientRect();
      return {
        x: clientX - rect.left - rect.width / 2,
        y: clientY - rect.top - rect.height / 2
      };
    }
    slot.addEventListener("wheel", function (event) {
      if (!skShowcaseSpine || skShowcaseSpine !== viewer) return;
      event.preventDefault();
      var anchor = anchorAt(event.clientX, event.clientY);
      // deltaY > 0 是向下滚,按缩小处理;指数衰减让触控板的小增量也顺滑。
      viewer.zoomBy(Math.exp(-event.deltaY * 0.0015), anchor.x, anchor.y);
      skSyncZoomUi();
    }, { passive: false });

    var pointers = new Map();
    var pinch = null;
    slot.addEventListener("pointerdown", function (event) {
      if (!skShowcaseSpine || skShowcaseSpine !== viewer) return;
      if (event.pointerType === "mouse" && event.button !== 0) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      try { slot.setPointerCapture(event.pointerId); } catch (e) {}
      slot.classList.add("is-dragging");
      if (pointers.size === 2) {
        var pair = Array.from(pointers.values());
        pinch = {
          distance: Math.max(1, Math.hypot(pair[0].x - pair[1].x, pair[0].y - pair[1].y)),
          scale: viewer.view.scale,
          cx: (pair[0].x + pair[1].x) / 2,
          cy: (pair[0].y + pair[1].y) / 2
        };
      }
    });
    slot.addEventListener("pointermove", function (event) {
      var previous = pointers.get(event.pointerId);
      if (!previous || !skShowcaseSpine || skShowcaseSpine !== viewer) return;
      pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (pinch && pointers.size >= 2) {
        var pair = Array.from(pointers.values());
        var distance = Math.max(1, Math.hypot(pair[0].x - pair[1].x, pair[0].y - pair[1].y));
        var cx = (pair[0].x + pair[1].x) / 2;
        var cy = (pair[0].y + pair[1].y) / 2;
        var anchor = anchorAt(cx, cy);
        viewer.zoomTo(pinch.scale * (distance / pinch.distance), anchor.x, anchor.y);
        viewer.panBy(cx - pinch.cx, cy - pinch.cy);
        pinch.cx = cx;
        pinch.cy = cy;
        skSyncZoomUi();
        return;
      }
      viewer.panBy(event.clientX - previous.x, event.clientY - previous.y);
      skSyncZoomUi();
    });
    function release(event) {
      if (!pointers.has(event.pointerId)) return;
      pointers.delete(event.pointerId);
      try { slot.releasePointerCapture(event.pointerId); } catch (e) {}
      if (pointers.size < 2) pinch = null;
      if (!pointers.size) slot.classList.remove("is-dragging");
    }
    slot.addEventListener("pointerup", release);
    slot.addEventListener("pointercancel", release);
    slot.addEventListener("dblclick", function () {
      if (!skShowcaseSpine || skShowcaseSpine !== viewer) return;
      viewer.resetView();
      skSyncZoomUi();
    });
  }

  /**
   * 骨架就绪后补表情按钮与缩放控件。皮肤列表来自真实骨架,
   * 不假设固定张数(多数单位 9 张,个别单位 8 或 10 张)。
   * @param {object} char - 角色。@param {object} viewer - mountSpine 句柄。
   * @param {number} token - 挂载令牌。@param {HTMLElement} slot - 骨架容器。
   * @returns {void}
   */
  function skShowcaseReady(char, viewer, token, slot) {
    if (token !== skShowcaseToken || skShowcaseSpine !== viewer) return;
    var faces = skFaceSkins(viewer.skins);
    var showcase = $("#skShowcase");
    if (showcase) showcase.classList.toggle("has-faces", faces.length > 0);
    var faceBar = $("#skFaceBar");
    var faceList = $("#skFaceList");
    if (faceBar && faceList) {
      faceList.textContent = "";
      faceBar.hidden = faces.length === 0;
      var current = faces.indexOf("face1") >= 0 ? "face1" : (faces[0] || "");
      faces.forEach(function (name, index) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sk-face-btn";
        btn.textContent = skPad2(index + 1);
        btn.setAttribute("aria-label", "切换表情 " + skPad2(index + 1));
        btn.setAttribute("aria-pressed", String(name === current));
        btn.addEventListener("click", function () {
          if (!skShowcaseSpine || skShowcaseSpine !== viewer) return;
          if (!viewer.setFace(name)) return;
          $$(".sk-face-btn", faceList).forEach(function (item) {
            item.setAttribute("aria-pressed", String(item === btn));
          });
          var label = $("#skFaceLabel");
          if (label) label.textContent = "表情 " + skPad2(index + 1);
        });
        faceList.appendChild(btn);
      });
    }
    var label = $("#skFaceLabel");
    if (label) label.textContent = "表情";
    skSyncZoomUi();
    skBindPortraitGestures(slot, viewer);
  }

  /**
   * 打开/关闭立绘最大化。最大化时沿用同一个骨架实例,只切换容器布局,
   * 不另开 WebGL 上下文;容器尺寸变化由 ResizeObserver 重新 fit。
   * @param {boolean} on - 是否最大化。@param {boolean} [restoreFocus=true] - 关闭时是否还原焦点。
   * @returns {void}
   */
  function skSetPortraitMaximized(on, restoreFocus) {
    var showcase = $("#skShowcase");
    var button = $("#skZoomMax");
    if (!showcase || !button) return;
    var next = Boolean(on);
    if (next && !skShowcaseSpine) return;
    if (next === skPortraitMaximized) return;
    // 详情页有 transform 动画,position:fixed 会被祖先的包含块困在栏里。
    // 最大化时把整个容器挂到 body,关闭时插回占位符之后。
    var home = $("#skPortraitHome");
    // 占位尺寸要在切换成 fixed 之前取，否则会按全屏宽度撑开文档。
    var homeRect = next && home ? showcase.getBoundingClientRect() : null;
    if (next) skPortraitReturnFocus = document.activeElement;
    skPortraitMaximized = next;
    showcase.classList.toggle("is-maximized", next);
    document.body.classList.toggle("sk-portrait-max", next);
    if (next) {
      if (home && homeRect) {
        home.style.width = homeRect.width + "px";
        home.style.height = homeRect.height + "px";
        home.hidden = false;
      }
      if (showcase.parentNode !== document.body) document.body.appendChild(showcase);
    } else if (home && home.parentNode && showcase.parentNode === document.body) {
      home.parentNode.insertBefore(showcase, home.nextSibling);
      home.hidden = true;
      home.style.width = "";
      home.style.height = "";
    }
    button.setAttribute("aria-pressed", String(next));
    button.setAttribute("aria-label", next ? "退出全屏立绘" : "全屏立绘");
    if (next) {
      window.requestAnimationFrame(function () {
        if (skPortraitMaximized) button.focus({ preventScroll: true });
      });
      return;
    }
    var target = skPortraitReturnFocus;
    skPortraitReturnFocus = null;
    if (restoreFocus !== false && target && target.focus && target.isConnected) {
      target.focus({ preventScroll: true });
    }
  }

  /**
   * 打开/关闭图鉴动画全屏。与立绘一样只移动同一个舞台，重建 WebGL 会丢播放进度。
   * @param {boolean} on - 是否全屏。@param {boolean} [restoreFocus=true] - 关闭时是否还原焦点。
   * @returns {void}
   */
  function skSetAnimMaximized(on, restoreFocus) {
    var stage = $("#skAnimStage");
    var button = $("#skAnimFs");
    var home = $("#skAnimHome");
    if (!stage || !button) return;
    var next = Boolean(on);
    if (next === skAnimMaximized) return;
    var homeRect = next && home ? stage.getBoundingClientRect() : null;
    skAnimMaximized = next;
    stage.classList.toggle("is-maximized", next);
    if (skAnimScrim) skAnimScrim.hidden = !next;
    document.body.classList.toggle("sk-anim-max", next);
    if (next) {
      if (home && homeRect) {
        home.style.width = homeRect.width + "px";
        home.style.height = homeRect.height + "px";
        home.hidden = false;
      }
      if (stage.parentNode !== document.body) document.body.appendChild(stage);
      skAnimReturnFocus = document.activeElement;
      window.requestAnimationFrame(function () {
        button.focus({ preventScroll: true });
      });
    } else {
      if (home && home.parentNode && stage.parentNode === document.body) {
        home.parentNode.insertBefore(stage, home.nextSibling);
        home.hidden = true;
        home.style.width = "";
        home.style.height = "";
      }
      var target = skAnimReturnFocus;
      skAnimReturnFocus = null;
      if (restoreFocus !== false && target && target.focus && target.isConnected) {
        target.focus({ preventScroll: true });
      }
    }
    button.setAttribute("aria-pressed", String(next));
    button.setAttribute("aria-label", next ? "退出全屏动画" : "全屏动画");
  }

  /**
   * 剧情播放器的全屏形态：填满视口、隐藏页脚，标题栏保留退出入口。
   * 横屏时交给系统全屏（地址栏与状态栏一起收掉），竖屏时把画面转 90° 铺满。
   * @param {boolean} on - 是否全屏。
   * @returns {void}
   */
  function skSetPlayerCinema(on) {
    if (!skPlayerEl) return;
    var next = Boolean(on);
    skPlayerCinema = next;
    skPlayerEl.classList.toggle("is-cinema", next);
    if (skPlayerFs) {
      skPlayerFs.setAttribute("aria-pressed", String(next));
      skPlayerFs.setAttribute("aria-label", next ? "退出全屏播放" : "全屏播放");
    }
    if (skPlayerFsText) skPlayerFsText.textContent = next ? "取消全屏" : "全屏";
    if (skPlayerCloseText) skPlayerCloseText.textContent = next ? "退出" : "关闭";
    if (next) {
      skSyncPlayerRotate();
      skEnterNativeFullscreen(skPlayerEl);
      return;
    }
    skPlayerEl.classList.remove("is-rotated");
    // 退出全屏后高度交回 JS(fit 写内联高度),否则非全屏下的 frame 会缺高度。
    // 同样推两帧 + 一次延时:退出系统全屏时视口尺寸会跳回,一帧内量到的可能是全屏值。
    if (skPlayerStaged && typeof skPlayerStaged.fit === "function") {
      var refitNormal = function () {
        if (skPlayerStaged && !skPlayerCinema) skPlayerStaged.fit(true, false);
      };
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(refitNormal);
      });
      window.setTimeout(refitNormal, 120);
    }
    skExitNativeFullscreen();
  }

  /**
   * 读取系统全屏元素，兼容旧版 WebKit 前缀。
   * @returns {Element|null} 当前处于系统全屏的元素；不在全屏时为 null。
   */
  function skFullscreenElement() {
    return document.fullscreenElement
      || document.webkitFullscreenElement
      || document.msFullscreenElement
      || null;
  }

  /**
   * 竖屏时给播放器打上 is-rotated，让 16:9 画面转 90° 铺满视口长边。
   *
   * 只在确实竖着的时候才转：已经横屏或锁横屏成功后画面本来就铺满，
   * 再转一次反而变成竖着的一条。锁横屏是异步的，这里先按当前方向判一次，
   * 成功后由 skOnPlayerFullscreenChange 复核。
   * @returns {void}
   */
  function skSyncPlayerRotate() {
    if (!skPlayerEl) return;
    var portrait = window.matchMedia("(orientation: portrait)").matches;
    skPlayerEl.classList.toggle("is-rotated", portrait);
    // 旋转是 transform,不改布局盒,ResizeObserver 不会通知;这里主动重算一次缩放。
    // 推两帧:第一帧 class 刚写下去、布局尺寸还没生效,第二帧才量得到全屏下的宽度。
    // 第二个参数:全屏下 frame 高度一律由 CSS 的 aspect-ratio 决定(fit 不写内联高度),
    // 旋转与否都一样——横屏不旋转时写内联高度同样会盖掉 CSS。
    // 再补一次 120ms 后的重算:系统全屏生效时视口尺寸会再跳一次,两帧内量到的可能是旧值。
    if (skPlayerStaged && typeof skPlayerStaged.fit === "function") {
      var refit = function () {
        if (skPlayerStaged && skPlayerCinema) skPlayerStaged.fit(true, true);
      };
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(refit);
      });
      window.setTimeout(refit, 120);
    }
  }

  /**
   * 请求系统全屏并尝试把方向锁成横屏；任一步失败都静默降级。
   *
   * 为什么要静默：全屏与方向锁在 iOS Safari、微信内置浏览器和部分 Android 浏览器上
   * 根本不存在，失败是常态而不是异常。降级后画面仍由 is-cinema + is-rotated 撑满，
   * 只是地址栏不收起、方向不跟着变，不该因此弹错误打断观看。
   * @param {HTMLElement} el - 要进入全屏的元素。
   * @returns {void}
   */
  function skEnterNativeFullscreen(el) {
    if (!el || skFullscreenElement()) return;
    var request = el.requestFullscreen
      || el.webkitRequestFullscreen
      || el.msRequestFullscreen;
    if (typeof request !== "function") return;
    var pending;
    try {
      pending = request.call(el);
    } catch (error) {
      return;
    }
    if (!pending || typeof pending.then !== "function") return;
    pending.then(function () {
      // 方向锁只在已经进入系统全屏后才有权限，失败（含不支持）一律忽略。
      var orientation = window.screen && window.screen.orientation;
      if (!orientation || typeof orientation.lock !== "function") return;
      return orientation.lock("landscape").catch(function () {});
    }).catch(function () {});
  }

  /**
   * 退出系统全屏并解除方向锁；本来就不在全屏时什么都不做。
   * @returns {void}
   */
  function skExitNativeFullscreen() {
    var orientation = window.screen && window.screen.orientation;
    if (orientation && typeof orientation.unlock === "function") {
      try { orientation.unlock(); } catch (error) {}
    }
    if (!skFullscreenElement()) return;
    var exit = document.exitFullscreen
      || document.webkitExitFullscreen
      || document.msExitFullscreen;
    if (typeof exit !== "function") return;
    try {
      var pending = exit.call(document);
      if (pending && typeof pending.catch === "function") pending.catch(function () {});
    } catch (error) {}
  }

  /**
   * 系统全屏状态变化时把播放器拉回一致状态。
   *
   * 两个方向都要处理：用户按 Esc 或用系统手势退出全屏时，浏览器会先吃掉按键，
   * 页面里的 keydown 收不到，只能靠这个事件把 is-cinema 与按钮文案撤掉；
   * 锁横屏成功后方向变了，is-rotated 要跟着撤掉，否则横屏下画面会被转成竖条。
   * @returns {void}
   */
  function skOnPlayerFullscreenChange() {
    if (!skPlayerEl || skPlayerEl.hidden) return;
    if (!skFullscreenElement()) {
      if (skPlayerCinema) skSetPlayerCinema(false);
      return;
    }
    if (skPlayerCinema) skSyncPlayerRotate();
  }


  function skApplyShowcase(char, variant) {
    skDetailVariant = variant;
    var showcase = $("#skShowcase");
    var portrait = (char.portraits && char.portraits[variant]) || char.portrait || null;
    // 同一角色、同一套衣服重渲染(语音表晚到)时不要重载骨架,否则表情与缩放会被重置。
    if (skShowcaseUnit === char.id && skShowcaseVariant === variant && skShowcaseSpine && skShowcaseSpine.ready) {
      $$(".sk-variant", $("#skPortraitVariants")).forEach(function (btn, index) {
        btn.setAttribute("aria-pressed", String(index === variant));
      });
      return;
    }
    skSetPortraitMaximized(false, false);
    skShowcaseToken += 1;
    var token = skShowcaseToken;
    skShowcaseVariant = variant;
    if (skShowcaseSpine && skShowcaseSpine.destroy) skShowcaseSpine.destroy();
    skShowcaseSpine = null;
    skShowcaseUnit = null;
    skResetPortraitTools();
    var old = $("#skShowcaseImg");
    if (old) old.remove();
    var oldSlot = $("#skShowcaseSpine");
    if (oldSlot) oldSlot.remove();
    var oldStatus = $("#skShowcaseStatus");
    if (oldStatus) oldStatus.remove();

    showcase.className = "sk-portrait sk-showcase p" + ((char.motif + variant) % 8);
    showcase.style.setProperty("--rot", ((char.rot + variant * 47) % 360) + "deg");

    var urls = portrait && portrait.urls;
    if (urls && spineReady()) {
      var uniform = portrait.variant === "m0";
      var slot = document.createElement("span");
      slot.id = "skShowcaseSpine";
      slot.className = "sk-showcase-spine";
      slot.setAttribute("role", "img");
      slot.setAttribute("aria-label", char.name + (uniform ? " 校服立绘" : " 变身立绘"));
      showcase.appendChild(slot);
      window.requestAnimationFrame(function () {
        if (token !== skShowcaseToken || !slot.isConnected) return;
        try {
          var viewer = mountSpine({
            doc: document,
            container: slot,
            skelUrl: urls.skel,
            atlasUrl: urls.atlas,
            imageUrls: urls.images,
            height: 460,
            prefer: ["wait", "idle", "stand"]
          });
          skShowcaseSpine = viewer;
          if (viewer.booted && typeof viewer.booted.then === "function") {
            viewer.booted.then(function () {
              skShowcaseReady(char, viewer, token, slot);
            }).catch(function () {
              if (token !== skShowcaseToken) return;
              if (skShowcaseSpine === viewer && viewer.destroy) viewer.destroy();
              skShowcaseSpine = null;
              skShowcaseUnit = null;
              if (slot.isConnected) slot.remove();
              skResetPortraitTools();
              skShowcaseFallback(char, showcase);
            });
          }
        } catch (error) {
          if (skShowcaseSpine && skShowcaseSpine.destroy) skShowcaseSpine.destroy();
          skShowcaseSpine = null;
          if (slot.isConnected) slot.remove();
          skShowcaseFallback(char, showcase);
        }
      });
      $("#skVariantLabel").textContent = (uniform ? "校服立绘 · " : "变身立绘 · ") +
        String(portrait.variant || "Spine").toUpperCase();
    } else {
      skShowcaseFallback(char, showcase);
      $("#skVariantLabel").textContent = char.iconUrl ? "图鉴头像 · 128px" : "变身立绘未入库";
    }
    skShowcaseUnit = char.id;
    $$(".sk-variant", $("#skPortraitVariants")).forEach(function (btn, index) {
      btn.setAttribute("aria-pressed", String(index === variant));
    });
  }

  function skShowcaseFallback(char, showcase) {
    var status = document.createElement("span");
    status.id = "skShowcaseStatus";
    status.className = "sk-asset-status";
    if (char.iconUrl) {
      var img = document.createElement("img");
      img.id = "skShowcaseImg";
      img.className = "sk-showcase-img";
      img.src = char.iconUrl;
      img.alt = char.name + " 图鉴头像（变身立绘未入库）";
      img.width = 128;
      img.height = 128;
      img.decoding = "async";
      img.addEventListener("error", function () {
        img.hidden = true;
        status.textContent = "图鉴头像读取失败 · 资料待补";
      }, { once: true });
      showcase.appendChild(img);
      status.textContent = "变身立绘不可用 · 显示图鉴头像";
    } else {
      status.textContent = "变身立绘未入库";
    }
    showcase.appendChild(status);
  }



  /** @param {string} text - 舞台左下角的当前片段。@returns {void} */
  function skGalleryTag(text) {
    var tag = $("#skAnimTag");
    if (tag) tag.textContent = text;
  }

  /** @returns {boolean} 系统是否要求减少动态效果。 */
  function skPrefersReducedMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  /**
   * @param {object|null} row - 演出行。
   * @returns {string} 行的稳定键,用于 aria-pressed 与换源判断。
   */
  function skGalleryRowKey(row) {
    if (!row) return "";
    return [row.source, row.variant || "", row.action, row.index || ""].join(":");
  }

  /** @param {string} key - 行的稳定键。@returns {void} */
  function skGalleryMarkRow(key) {
    skGalleryActiveKey = key;
    $$(".sk-clip-row", $("#skAnimList")).forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(btn.getAttribute("data-clip-key") === key));
    });
  }

  /** @param {boolean} busy - 是否显示载入态。@param {string} [text] - 载入文案。@returns {void} */
  function skGalleryBusy(busy, text) {
    var status = $("#skAnimStatus");
    if (status) {
      status.hidden = !busy;
      if (busy && text) status.textContent = text;
    }
    var play = $("#skAnimPlay");
    if (play && busy) play.setAttribute("aria-disabled", "true");
    var skip = $("#skAnimSkip");
    if (skip && busy) skip.hidden = true;
  }

  /** @returns {void} 显示跳过键,隐藏播放大键。 */
  function skGalleryShowSkip() {
    var play = $("#skAnimPlay");
    var skip = $("#skAnimSkip");
    if (play) play.hidden = true;
    if (skip) skip.hidden = false;
  }

  /** @returns {void} 恢复播放大键。 */
  function skGalleryShowPlay() {
    var play = $("#skAnimPlay");
    var skip = $("#skAnimSkip");
    if (play) {
      play.hidden = false;
      play.setAttribute("aria-disabled", String(!skGalleryHeroRow()));
    }
    if (skip) skip.hidden = true;
  }

  /** @returns {void} 把当前速度同步到按钮。 */
  function skGallerySyncSpeed() {
    var group = $("#skAnimSpeed");
    if (group) group.hidden = !skAnimSpine;
    var label = $("#skAnimSpeedLabel");
    if (label) label.textContent = "速度 " + (skGallerySpeed === 1 ? "1×" : skGallerySpeed + "×");
    $$(".sk-speed-btn", $("#skAnimSpeed")).forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(Number(btn.getAttribute("data-speed")) === skGallerySpeed));
    });
  }

  /**
   * 设置图鉴演出速度。只改播放时间倍率，不裁动画、不改默认值。
   * @param {number|string} value - 目标倍率。
   * @returns {void}
   */
  function skGallerySetSpeed(value) {
    var speed = Number(value);
    if (!Number.isFinite(speed) || speed <= 0) return;
    skGallerySpeed = Math.min(4, Math.max(0.1, speed));
    if (skAnimSpine && skAnimSpine.setSpeed) skAnimSpine.setSpeed(skGallerySpeed);
    if (skAnimSpineTop && skAnimSpineTop.setSpeed) skAnimSpineTop.setSpeed(skGallerySpeed);
    skGallerySyncSpeed();
  }

  /** @returns {void} 回到当前骨架的待机循环,恢复播放按钮。 */
  function skGalleryIdleSame() {
    skGalleryDestroyTop();
    skGalleryPhase = "idle";
    skGalleryShowPlay();
    if (!skAnimSpine) return;
    // 挂载时是定格状态,回到待机要解除;减少动态效果时保持首帧。
    if (skAnimSpine.setPaused) skAnimSpine.setPaused(skPrefersReducedMotion());
    if (skGalleryClips.idle) skAnimSpine.play(skGalleryClips.idle, true);
    skGalleryTag(skGalleryClips.idle ? "待机 · " + skGalleryClips.idle : "演出结束");
  }

  /**
   * 首个 tf 演出行(也是大播放键默认重播的演出)。
   * 有 m0 的单位是变身动画行，只有 m1 时是抽卡行。
   * @returns {object|null} 演出行。
   */
  function skGalleryHeroRow() {
    var rows = skGalleryRows || [];
    return rows.find(function (row) { return row.source === "tf" && row.action === "transform"; })
      || rows.find(function (row) { return row.source === "bc" && row.index === 1; })
      || rows.find(function (row) { return row.action === "ex"; })
      || rows.find(function (row) { return row.action === "idle"; })
      || null;
  }

  /**
   * 待机行:优先变身骨架(它的 wait_45F 就是图鉴默认循环),
   * 没有 tf 时退回攻击骨架。
   * @returns {object|null} 演出行。
   */
  function skGalleryIdleRow() {
    var sources = skAnimSources || {};
    if (sources.tf && sources.tf.length) {
      return { source: "tf", action: "idle", variant: sources.tf[0].variant, label: "待机", meta: "tf · wait_45F" };
    }
    if (sources.bc) return { source: "bc", action: "idle", label: "待机", meta: "bc · wait_45F" };
    if (sources.ex) return { source: "ex", action: "idle", label: "待机", meta: "ex · 待机" };
    return null;
  }

  /** @returns {object|null} 初次进入详情页要挂的待机行。 */
  function skGalleryDefaultRow() {
    return (skGalleryRows || []).find(function (row) { return row.action === "idle"; }) || skGalleryHeroRow();
  }

  /**
   * @param {object} row - 演出行。
   * @returns {{key: string, variant: string, urls: object}|null} 已入库的骨架地址。
   */
  function skGalleryUrlsFor(row) {
    if (!row || !skAnimSources) return null;
    if (row.source === "tf") {
      var variants = skAnimSources.tf || [];
      var hit = variants.find(function (item) { return item.variant === row.variant; });
      return hit ? { key: "tf:" + hit.variant, variant: hit.variant, urls: hit.urls } : null;
    }
    var cut = skAnimSources[row.source];
    return cut ? { key: row.source, variant: "", urls: cut.urls } : null;
  }

  /**
   * 取变身的裸体层与着装层地址。
   *
   * 官方把 m0（裸体）叠在 m1（着装）上，两层同播同一个 cut；m0 的 `tf_mask`
   * 裁剪附件在 2.5 秒后把整层裁掉，画面就露出下面的衣服。单独播 m0 只能看到
   * 裸体段，2.5 秒后还会空白。
   * @param {object} row - tf m0 行。
   * @returns {{key: string, nude: object, clothed: object, layer: string}|null}
   */
  function skGalleryTransformPair(row) {
    if (!row || row.source !== "tf" || row.variant !== "m0" || !skAnimSources) return null;
    var pair = skAnimSources.transform;
    if (!pair || !pair.nude || !pair.clothed) return null;
    return {
      key: "tf:m0+m1:" + pair.layer,
      nude: pair.nude,
      clothed: pair.clothed,
      layer: pair.layer
    };
  }

  /** @returns {void} 销毁组合播放的裸体层，保留着装层。 */
  function skGalleryDestroyTop() {
    if (skAnimSpineTop && skAnimSpineTop.destroy) skAnimSpineTop.destroy();
    skAnimSpineTop = null;
    skGalleryTopClips = { idle: "", cut: "", cuts: [], outro: "" };
    if (skAnimTopLayer && skAnimTopLayer.parentNode) skAnimTopLayer.remove();
    skAnimTopLayer = null;
    // 剩下的主骨架是 m1，组合键不再成立，下次点变身要重新叠层。
    if (skAnimMountKey.indexOf("tf:m0+m1") === 0) skAnimMountKey = "tf:m1";
  }

  /**
   * @returns {void} 播放 EX 的第一段。
   *
   * 客户端把整套 EX 拆成 `cut_1..cut_5` 按帧衔接，图鉴只看开场第一段；
   * 把五段依次播完会变成五次互不相干的起手动作。
   */
  function skGalleryPlayEx() {
    if (!skAnimSpine) return;
    var cut = skGalleryClips.cut;
    if (!cut) {
      skGalleryTag("该骨架没有 EX 分段");
      skGalleryIdleSame();
      return;
    }
    skGalleryPhase = "ex";
    if (skAnimSpine.setPaused) skAnimSpine.setPaused(false);
    skAnimSpine.play(cut, false);
    skGalleryShowSkip();
    skGalleryTag("EX · " + cut);
  }

  /** @param {number} index - 1 或 2。@returns {void} */
  function skGalleryPlayAttack(index) {
    if (!skAnimSpine) return;
    var cut = skGalleryClips.cuts[index - 1] || "";
    if (!cut) {
      skGalleryTag("该骨架没有 cut_" + index);
      skGalleryIdleSame();
      return;
    }
    skGalleryPhase = "attack";
    if (skAnimSpine.setPaused) skAnimSpine.setPaused(false);
    skAnimSpine.play(cut, false);
    skGalleryShowSkip();
    skGalleryTag("攻击 " + index + " · " + cut);
  }

  /** @param {object} [row] - 当前 tf 行,用于区分抽卡、变身与服装变化。@returns {void} */
  function skGalleryPlayTransform(row) {
    if (!skAnimSpine) return;
    var cut = skGalleryClips.cut;
    if (!cut) {
      skGalleryTag("该骨架没有可播放的动画");
      skGalleryIdleSame();
      return;
    }
    skGalleryPhase = "cut";
    skAnimSpine.play(cut, false);
    if (skAnimSpineTop) {
      // 两层都从 0 起播，m0 在 2.5 秒用裁剪把自己藏起来，露出 m1 的服装。
      var topCut = skGalleryTopClips.cut || cut;
      if (skAnimSpineTop.play) skAnimSpineTop.play(topCut, false);
      if (skAnimSpineTop.setPaused) skAnimSpineTop.setPaused(false);
    }
    if (skAnimSpine.setPaused) skAnimSpine.setPaused(false);
    skGalleryShowSkip();
    skGalleryTag((row && row.label ? row.label : "演出") + " · " + cut);
  }

  /** @returns {void} 只播收尾段。 */
  function skGalleryPlayOutro() {
    skGalleryDestroyTop();
    if (!skAnimSpine || !skGalleryClips.outro) {
      skGalleryIdleSame();
      return;
    }
    skGalleryPhase = "outro";
    if (skAnimSpine.setPaused) skAnimSpine.setPaused(false);
    skAnimSpine.play(skGalleryClips.outro, false);
    skGalleryShowSkip();
    skGalleryTag("收尾 · " + skGalleryClips.outro);
  }

  /** @returns {void} 回到首选待机骨架(变身优先),没有就停在当前骨架待机。 */
  function skGalleryReturnToIdle() {
    var row = (skGalleryRows || []).find(function (item) { return item.action === "idle"; }) || null;
    if (row && row.source !== "ex") {
      skGalleryRun(row, true);
      return;
    }
    skGalleryIdleSame();
  }

  /**
   * 动画播放完成的回调。待机本身在循环,complete 会反复触发,不能在这里
   * 重播;攻击播完停在当帧,EX/变身按各自规则收尾。
   * @param {number} token - 挂载令牌。
   * @returns {void}
   */
  function skGalleryComplete(token) {
    if (token !== skAnimToken || !skAnimSpine) return;
    if (skGalleryPhase === "idle" || skGalleryPhase === "loading") return;
    if (skGalleryPhase === "ex") {
      // EX 只播第一段,播完直接回待机,不再续下一段。
      skGalleryReturnToIdle();
      return;
    }
    if (skGalleryPhase === "cut" && skGalleryClips.outro) {
      skGalleryPlayOutro();
      return;
    }
    skGalleryIdleSame();
  }

  /** @returns {void} 按 bc/ex/tf 资源生成四类演出按钮。 */
  function skGalleryBuildRows() {
    var list = $("#skAnimList");
    if (!list) return;
    list.textContent = "";
    skGalleryRows = [];
    var sources = skAnimSources || {};
    if (sources.bc) {
      skGalleryRows.push({
        source: "bc", action: "attack", index: 1, label: "攻击 1",
        meta: "bc · cut_1", x: Boolean(sources.bc.x)
      });
      skGalleryRows.push({
        source: "bc", action: "attack", index: 2, label: "攻击 2",
        meta: "bc · cut_2", x: Boolean(sources.bc.x)
      });
    }
    if (sources.ex) {
      skGalleryRows.push({
        source: "ex", action: "ex", label: "EX 演出",
        meta: "ex · 第一段", x: Boolean(sources.ex.x)
      });
    }
    var tfRows = sources.tf || [];
    var transformItem = tfRows.find(function (item) { return item.variant === "m0"; });
    var gachaItem = tfRows.find(function (item) { return item.variant === "m1"; });
    // m0 必须叠在 m1 上组合播放；组合可用时抽卡行与变身底层是同一段动画，不再单列。
    // 只有 m1（或 m0 缺件）的单位保留抽卡行，避免整类演出消失。
    var shownTf = sources.transform && transformItem ? [transformItem] : (gachaItem ? [gachaItem] : []);
    shownTf.forEach(function (item) {
      var isGacha = item.variant === "m1";
      var isTransform = item.variant === "m0";
      var label = isGacha ? "抽卡动画"
        : isTransform ? (item.x ? "变身动画" : "服装变化")
        : "演出 · " + String(item.variant || "").toUpperCase();
      var meta = isTransform
        ? (sources.transform ? "tf · m0+m1 · cut_N" : "tf · " + item.variant + " · cut_N")
        : "tf · " + item.variant + " · cut_N → cut_out";
      skGalleryRows.push({
        source: "tf", action: "transform", variant: item.variant,
        label: label, meta: meta, x: Boolean(item.x)
      });
    });
    var idleRow = skGalleryIdleRow();
    if (idleRow) skGalleryRows.push(idleRow);
    skGalleryRows.forEach(function (row, index) {
      row.key = skGalleryRowKey(row);
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-media-row sk-clip-row";
      btn.setAttribute("data-clip-key", row.key);
      btn.setAttribute("aria-pressed", "false");
      btn.innerHTML =
        '<span class="sk-media-no">' + skPad2(index + 1) + "</span>" +
        '<span class="sk-media-title"><span class="sk-media-label">' + escapeHtml(row.label) + "</span>" +
        (row.x ? '<em class="sk-x-badge">X版</em>' : "") + "</span>" +
        '<span class="sk-media-meta">' + escapeHtml(row.meta || "") + "</span>" +
        '<span class="sk-media-play">' + SK_PLAY_SVG + "</span>";
      btn.addEventListener("click", function () { skGalleryRun(row); });
      list.appendChild(btn);
    });
    if (!skGalleryRows.length) {
      var empty = document.createElement("p");
      empty.className = "sk-hint";
      empty.textContent = "该单位没有可播放的图鉴演出。";
      list.appendChild(empty);
    }
  }

  /**
   * 执行一行演出:按需换骨架,就绪后播放对应动作。
   * @param {object} row - 演出行。
   * @param {boolean} [silent] - 初次进入时只更新舞台,不算用户点击。
   * @returns {void}
   */
  function skGalleryRun(row, silent) {
    if (!row) return;
    if (!skGalleryUrlsFor(row)) {
      skGalleryTag("本机未入库");
      return;
    }
    var token = ++skAnimToken;
    // silent 用于初次进入和自动回待机:不覆盖"上一次用户点的演出",
    // 这样大播放键仍然重播攻击/EX/变身,而不是待机。
    if (!silent) skGalleryLastRow = row;
    skGalleryMarkRow(row.key);
    skGalleryBusy(true, "载入演出骨架…");
    skGalleryAttach(row, token, function () {
      if (token !== skAnimToken || !skAnimSpine) return;
      if (row.action === "attack") skGalleryPlayAttack(row.index);
      else if (row.action === "ex") skGalleryPlayEx();
      else if (row.action === "transform") skGalleryPlayTransform(row);
      else skGalleryIdleSame();
    });
  }

  /**
   * @param {HTMLElement} container - 图层容器。
   * @param {object} urls - 骨架三件套地址。
   * @param {object} row - 演出行。
   * @param {Function|null} onComplete - 播放完成回调。
   * @returns {object} mountSpine 句柄。
   */
  function skGalleryMountSpine(container, urls, row, onComplete) {
    return mountSpine({
      doc: document,
      container: container,
      skelUrl: urls.skel,
      atlasUrl: urls.atlas,
      imageUrls: urls.images,
      height: 360,
      fit: "stage",
      stageWidth: 1280,
      stageHeight: 720,
      // 先定格,等 booted 拿到动画名再播目标段,避免骨架先循环默认动作。
      paused: true,
      prefer: row.action === "idle" ? ["wait_45F", "wait_45", "wait"] : [],
      onComplete: onComplete || null
    });
  }

  /**
   * 挂载失败时统一收尾。
   * @param {number} token - 挂载令牌。
   * @param {HTMLElement|null} slot - 舞台容器。
   * @param {HTMLElement|null} status - 状态行。
   * @param {string} message - 状态文案。
   * @returns {void}
   */
  function skGalleryFailMount(token, slot, status, message) {
    if (token !== skAnimToken) return;
    skGalleryDestroyTop();
    if (skAnimSpine && skAnimSpine.destroy) skAnimSpine.destroy();
    skAnimSpine = null;
    skAnimMountKey = "";
    skAnimReady = false;
    skAnimPending = null;
    if (slot && slot.isConnected) slot.textContent = "";
    if (status) {
      status.hidden = false;
      status.textContent = message;
    }
    skGalleryTag(message.indexOf("渲染") >= 0 ? "渲染失败" : "读取失败");
    skGalleryShowPlay();
    skGallerySyncSpeed();
  }

  /**
   * 挂载或复用某个演出骨架。同一骨架只切换动画,不重建 WebGL。
   * 变身动画行叠两层：m1 着装层在下，m0 裸体层在上，同播一个 cut。
   * @param {object} row - 演出行。
   * @param {number} token - 调用方的挂载令牌。
   * @param {Function} onReady - 骨架解析完成后的动作。
   * @returns {void}
   */
  function skGalleryAttach(row, token, onReady) {
    var target = skGalleryUrlsFor(row);
    if (!target) return;
    var pair = skGalleryTransformPair(row);
    var key = pair ? pair.key : target.key;
    if (skAnimSpine && skAnimMountKey === key) {
      if (!skAnimReady) {
        // 骨架还在解析:挂起最新一次请求,等 booted 拿到动画名再执行。
        // 直接调 onReady 会因为 skGalleryClips 仍是空串而静默不播。
        skAnimPending = onReady;
        return;
      }
      skGalleryBusy(false);
      skGallerySyncSpeed();
      onReady();
      return;
    }
    skGalleryDestroyTop();
    if (skAnimSpine && skAnimSpine.destroy) skAnimSpine.destroy();
    skAnimSpine = null;
    skAnimMountKey = "";
    skAnimReady = false;
    skAnimPending = null;
    skGalleryClips = { idle: "", cut: "", cuts: [], outro: "" };
    skGalleryTopClips = { idle: "", cut: "", cuts: [], outro: "" };
    skGalleryPhase = "loading";
    var slot = $("#skAnimSpine");
    var status = $("#skAnimStatus");
    var stage = $("#skAnimStage");
    if (stage) stage.classList.remove("is-empty");
    if (slot) {
      slot.hidden = false;
      slot.textContent = "";
    }
    window.requestAnimationFrame(function () {
      if (token !== skAnimToken || !slot || !slot.isConnected) return;
      try {
        if (pair) {
          var clothedLayer = document.createElement("div");
          clothedLayer.className = "sk-anim-layer";
          var nudeLayer = document.createElement("div");
          nudeLayer.className = "sk-anim-layer";
          slot.appendChild(clothedLayer);
          slot.appendChild(nudeLayer);
          skAnimTopLayer = nudeLayer;
          var clothedViewer = skGalleryMountSpine(clothedLayer, pair.clothed, row, function () {
            if (skAnimSpine === clothedViewer) skGalleryComplete(skAnimToken);
          });
          var nudeViewer = skGalleryMountSpine(nudeLayer, pair.nude, row, null);
          skAnimSpine = clothedViewer;
          skAnimSpineTop = nudeViewer;
          skAnimMountKey = key;
          if (clothedViewer.setSpeed) clothedViewer.setSpeed(skGallerySpeed);
          if (nudeViewer.setSpeed) nudeViewer.setSpeed(skGallerySpeed);
          skGallerySyncSpeed();
          Promise.all([clothedViewer.booted, nudeViewer.booted]).then(function () {
            // 挂载期间可能已经换了骨架或又点了一次同一行,令牌已递增;
            // 这里按实例判断,旧实例的回调直接丢弃。
            if (skAnimSpine !== clothedViewer) return;
            skAnimReady = true;
            skGalleryClips = pickGalleryClips(clothedViewer.animations);
            skGalleryTopClips = pickGalleryClips(nudeViewer.animations);
            if (!skGalleryTopClips.cut) {
              // 裸体层没有 cut_N：撤掉上层，退回单层着装动画，至少不会挡住画面。
              if (nudeViewer.destroy) nudeViewer.destroy();
              skAnimSpineTop = null;
              if (skAnimTopLayer && skAnimTopLayer.parentNode) skAnimTopLayer.remove();
              skAnimTopLayer = null;
              skAnimMountKey = "tf:m1";
            }
            skGalleryBusy(false);
            var count = $("#skAnimCount");
            if (count) {
              var label = row.source === "tf"
                ? row.label + " / " + (skAnimSpineTop ? "M0+M1" : "M1")
                : row.source === "ex"
                  ? "EX / 第一段"
                  : "攻击 / BC";
              count.textContent = label + " · " + clothedViewer.animations.length + " CLIPS";
            }
            var pending = skAnimPending;
            skAnimPending = null;
            if (pending) pending();
            else onReady();
          }).catch(function () {
            skGalleryFailMount(token, slot, status, "演出骨架读取失败 · 资源可能不完整");
          });
          return;
        }
        var viewer = skGalleryMountSpine(slot, target.urls, row, function () {
          if (skAnimSpine === viewer) skGalleryComplete(skAnimToken);
        });
        skAnimSpine = viewer;
        skAnimMountKey = target.key;
        if (viewer.setSpeed) viewer.setSpeed(skGallerySpeed);
        skGallerySyncSpeed();
        viewer.booted.then(function () {
          // 挂载期间可能已经换了骨架或又点了一次同一行,令牌已递增;
          // 这里按实例判断,旧实例的回调直接丢弃。
          if (skAnimSpine !== viewer) return;
          skAnimReady = true;
          skGalleryClips = pickGalleryClips(viewer.animations);
          skGalleryBusy(false);
          var count = $("#skAnimCount");
          if (count) {
            var label = row.source === "tf"
              ? row.label + " / " + String(target.variant || "").toUpperCase()
              : row.source === "ex"
                ? "EX / 第一段"
                : "攻击 / BC";
            count.textContent = label + " · " + viewer.animations.length + " CLIPS";
          }
          var pending = skAnimPending;
          skAnimPending = null;
          if (pending) pending();
          else onReady();
        }).catch(function () {
          skGalleryFailMount(token, slot, status, "演出骨架读取失败 · 资源可能不完整");
        });
      } catch (error) {
        skGalleryFailMount(token, slot, status, "演出渲染失败 · 当前浏览器可能不支持 WebGL");
      }
    });
  }

  /** @returns {void} 销毁图鉴动画播放器并恢复占位状态。 */
  function skGalleryClear() {
    skAnimToken += 1;
    skGalleryDestroyTop();
    if (skAnimSpine && skAnimSpine.destroy) skAnimSpine.destroy();
    skAnimSpine = null;
    skAnimMountKey = "";
    skAnimReady = false;
    skAnimPending = null;
    skAnimUnit = null;
    skAnimSources = null;
    skGalleryPhase = "idle";
    skGalleryRows = [];
    skGalleryLastRow = null;
    skGalleryActiveKey = "";
    skGallerySpeed = 1;
    skGallerySyncSpeed();
    skGalleryClips = { idle: "", cut: "", cuts: [], outro: "" };
    skGalleryTopClips = { idle: "", cut: "", cuts: [], outro: "" };
    var slot = $("#skAnimSpine");
    if (slot) {
      slot.textContent = "";
      slot.hidden = true;
    }
    var list = $("#skAnimList");
    if (list) list.textContent = "";
    var status = $("#skAnimStatus");
    if (status) {
      status.hidden = false;
      status.textContent = "读取本机图鉴动画…";
    }
    var play = $("#skAnimPlay");
    if (play) {
      play.hidden = false;
      play.setAttribute("aria-disabled", "true");
    }
    var skip = $("#skAnimSkip");
    if (skip) skip.hidden = true;
    var count = $("#skAnimCount");
    if (count) count.textContent = "GALLERY ANIM / —";
    skGalleryTag("等待骨架");
  }

  /**
   * 挂载单位自己的图鉴动画。资源侧已经按 bc/ex/tf 分好,
   * 这里负责建四类演出行、挂首选待机骨架。
   * @param {object} char - 角色。
   * @returns {void}
   */
  function skGalleryMount(char) {
    if (skAnimUnit === char.id && skAnimSpine) return;
    skGalleryClear();
    skAnimUnit = char.id;
    skAnimSources = char.gallery || null;
    skGalleryBuildRows();
    var stage = $("#skAnimStage");
    var slot = $("#skAnimSpine");
    if (stage) stage.classList.remove("is-empty");
    var row = skGalleryDefaultRow();
    if (!row || !spineReady()) {
      if (slot) slot.hidden = true;
      var status = $("#skAnimStatus");
      if (status) {
        status.hidden = false;
        status.textContent = row
          ? "Spine 运行时未加载，无法预览图鉴动画"
          : "该单位没有可用的图鉴动画骨架";
      }
      skGalleryTag(row ? "运行时未加载" : "本机未入库");
      return;
    }
    skGalleryRun(row, true);
  }

  /** @returns {void} 离开角色详情时释放立绘与动画的 WebGL 上下文。 */
  function skDetailTeardown() {
    skShowcaseToken += 1;
    if (skShowcaseSpine && skShowcaseSpine.destroy) skShowcaseSpine.destroy();
    skShowcaseSpine = null;
    skShowcaseUnit = null;
    skShowcaseVariant = -1;
    skSetPortraitMaximized(false, false);
    skSetAnimMaximized(false, false);
    skResetPortraitTools();
    var slot = $("#skShowcaseSpine");
    if (slot) slot.remove();
    var img = $("#skShowcaseImg");
    if (img) img.remove();
    var status = $("#skShowcaseStatus");
    if (status) status.remove();
    skGalleryClear();
    skClearStoryCover();
    skClearStoryListCovers();
    skResetDetailPanelsHeight();
  }

  function skSyncVoicePlayback() {
    var playing = Boolean(skAudio && !skAudio.paused && skAudio.src);
    $$(".sk-vrow", $("#skVoiceList")).forEach(function (row) {
      var rowPlaying = playing && Number(row.getAttribute("data-voice-index")) === skDetailVoice;
      row.classList.toggle("is-playing", rowPlaying);
      var button = $(".sk-vrow-play", row);
      if (button) {
        button.innerHTML = rowPlaying ? SK_PAUSE_SVG : SK_PLAY_SVG;
        button.setAttribute("aria-label", rowPlaying ? "暂停这条语音" : "播放这条语音");
      }
    });
  }

  function skSelectVoice(index) {
    var char = skDetailChar;
    var tracks = char && char.voiceTracks ? char.voiceTracks : [];
    var track = tracks[index];
    if (!track) {
      skDetailVoice = -1;
      if (skAudio) {
        skAudio.pause();
        skAudio.removeAttribute("src");
        skAudio.load();
      }
      skSyncVoicePlayback();
      return;
    }
    skDetailVoice = index;
    if (skAudio) {
      skAudio.pause();
      if (track.url) skAudio.src = track.url;
      else {
        skAudio.removeAttribute("src");
        skAudio.load();
      }
    }
    $$(".sk-vrow", $("#skVoiceList")).forEach(function (btn) {
      var selected = Number(btn.getAttribute("data-voice-index")) === index;
      btn.classList.toggle("is-selected", selected);
      var pick = $(".sk-vrow-main", btn);
      if (pick) pick.setAttribute("aria-pressed", String(selected));
    });
    skSyncVoicePlayback();
  }

  function skVoiceOf(index) {
    var tracks = skDetailChar && skDetailChar.voiceTracks ? skDetailChar.voiceTracks : [];
    return tracks[index] || null;
  }

  function skPlayVoice(index) {
    var track = skVoiceOf(index);
    if (!track) return;
    if (!track.url || !skAudio) {
      toast(track.fileState === "broken"
        ? "该语音条目存在，但本机缺少音频文件。"
        : "该语音文件尚未入库；没有用其它音频替代。");
      return;
    }
    var sameTrack = skDetailVoice === index && skAudio.src;
    if (!sameTrack) skSelectVoice(index);
    if (skAudio.paused) {
      skAudio.play().catch(function () { toast("无法播放该语音文件。"); });
    } else {
      skAudio.pause();
    }
  }

  function skClearStoryCover() {
    skStoryCoverToken += 1;
    if (skStoryCoverSpine && skStoryCoverSpine.destroy) {
      try { skStoryCoverSpine.destroy(); } catch (error) {}
    }
    skStoryCoverSpine = null;
    var old = $("#skStoryCoverBg");
    if (old) old.remove();
    var stage = $(".sk-story-stage");
    if (stage) stage.classList.remove("has-cover");
  }

  /** 释放角色剧情列表里的 R18 静帧缩略图。 @returns {void} */
  function skClearStoryListCovers() {
    skStoryListCovers.forEach(function (handle) {
      if (handle && handle.destroy) {
        try { handle.destroy(); } catch (error) {}
      }
    });
    skStoryListCovers = [];
  }

  /**
   * 在 R18 选集行里定格同一张静帧。列表与舞台各用一块小画布，
   * 切走角色时由 skClearStoryListCovers 统一销毁。
   * @param {HTMLElement} row - 选集按钮。
   * @param {string} name - 静帧组名。
   * @returns {void}
   */
  function skMountStoryListCover(row, name) {
    var box = row ? row.querySelector(".sk-story-cover") : null;
    if (!box || !name || !spineReady()) return;
    var urls = skStillUrls(name);
    if (!urls) return;
    try {
      var handle = mountSpine({
        doc: document,
        container: box,
        atlasUrl: urls.atlasUrl,
        skelUrl: urls.skelUrl,
        imageUrls: urls.imageUrls,
        fit: "stage",
        paused: true,
        height: 40,
        skipFrameBlend: true
      });
      skStoryListCovers.push(handle);
      handle.booted.then(function () {
        var animations = handle.animations || [];
        var firstCut = animations.filter(function (item) { return /^cut_/i.test(item); })[0];
        if (firstCut) handle.play(firstCut, false);
        handle.setPaused(true);
      }).catch(function () {});
    } catch (error) {}
  }

  /**
   * R18 没有单独的封面图，直接用该章静帧(st_*)骨架的首帧定格。
   * 骨架只在这个 cg 封面里跑一次，切到普通剧集立刻销毁，不常驻 WebGL 上下文。
   * @param {object} char - 当前角色。
   * @param {object} episode - 选中的剧集。
   * @returns {void}
   */
  function skMountStoryCover(char, episode) {
    skClearStoryCover();
    if (!episode || !episode.r18 || !char || !char.storyChapter) return;
    var name = skStoryStillName(char, episode);
    var stage = $(".sk-story-stage");
    if (!name || !stage || !spineReady()) return;
    var urls = skStillUrls(name);
    if (!urls) return;
    var token = skStoryCoverToken;
    var box = document.createElement("div");
    box.id = "skStoryCoverBg";
    box.className = "sk-story-cover-bg";
    box.setAttribute("data-r18-cover", "stage");
    box.setAttribute("aria-hidden", "true");
    stage.insertBefore(box, stage.firstChild);
    stage.classList.add("has-cover");
    try {
      var handle = mountSpine({
        doc: document,
        container: box,
        atlasUrl: urls.atlasUrl,
        skelUrl: urls.skelUrl,
        imageUrls: urls.imageUrls,
        fit: "stage",
        paused: true,
        height: 320,
        skipFrameBlend: true
      });
      skStoryCoverSpine = handle;
      handle.booted.then(function () {
        if (token !== skStoryCoverToken || skStoryCoverSpine !== handle) return;
        var animations = handle.animations || [];
        var firstCut = animations.filter(function (item) { return /^cut_/i.test(item); })[0];
        if (firstCut) handle.play(firstCut, false);
        handle.setPaused(true);
      }).catch(function () {});
    } catch (error) {
      box.remove();
      stage.classList.remove("has-cover");
      skStoryCoverSpine = null;
    }
  }

  function skSelectStory(index) {
    var char = skDetailChar;
    var episodes = char && char.storyEpisodes ? char.storyEpisodes : [];
    var episode = episodes[index];
    if (!episode) {
      skClearStoryCover();
      $("#skStoryKicker").textContent = "STORY 00 / 00";
      $("#skStoryNow").textContent = "本机没有该角色的剧情章节";
      $("#skStoryTime").textContent = "—";
      var emptyPlay = $(".sk-story-stage .sk-play");
      if (emptyPlay) {
        emptyPlay.dataset.chapter = "";
        emptyPlay.dataset.playable = "false";
        emptyPlay.setAttribute("aria-disabled", "true");
      }
      return;
    }
    skDetailStory = index;
    skMountStoryCover(char, episode);
    var playback = skEpisodePlaybackState(char && char.storyChapter, episode);
    $("#skStoryKicker").textContent = "STORY " + skPad2(index + 1) + " / " + skPad2(episodes.length);
    $("#skStoryNow").textContent = skEpisodeTitleText(episode);
    $("#skStoryTime").textContent = playback.playable ? "可播放" : playback.reason;
    var storyBar = $("#skStoryBar");
    if (storyBar) storyBar.style.width = "0%";
    var play = $(".sk-story-stage .sk-play");
    if (play) {
      play.dataset.chapter = episode.chapterAsset || "";
      play.dataset.playable = String(playback.playable);
      play.setAttribute("aria-disabled", String(!playback.playable));
      play.setAttribute("aria-label", playback.playable ? "播放该角色剧情" : playback.reason + "，暂不可播放");
    }
    $$(".sk-story-row", $("#skStoryList")).forEach(function (btn, i) {
      btn.setAttribute("aria-pressed", String(i === index));
    });
    $$(".sk-story-item", $("#skStoryList")).forEach(function (item, i) {
      item.classList.toggle("is-active", i === index);
    });
  }

  /* ---------- in-page story player ---------- */
  function skPlayerShowError(message) {
    if (!skPlayerError) return;
    skPlayerError.textContent = message;
    skPlayerError.hidden = false;
  }

  function skLoadNativeStage() {
    if (SK_NATIVE_SPEC) return Promise.resolve();
    var entry = findNativeEntry(SK_INDEX);
    if (!entry) throw new Error("本代际没有原生 UI 规格；先重新生成代际。");
    SK_NATIVE_ENTRY = entry;
    return loadNativeUi(SK_INDEX, SK_ASSET_BASE).then(function (spec) {
      SK_NATIVE_SPEC = spec;
    });
  }

  function skSetPageInert(on) {
    if (on) {
      ["#skApp", "body > header", "body > footer"].forEach(function (selector) {
        var node = $(selector);
        if (!node || node.hasAttribute("inert")) return;
        node.setAttribute("inert", "");
        SK_PLAYER_INERT.push(node);
      });
      return;
    }
    SK_PLAYER_INERT.splice(0).forEach(function (node) {
      node.removeAttribute("inert");
    });
  }

  function skClosePlayer(restoreFocus) {
    if (!skPlayerEl || skPlayerEl.hidden) return;
    skPlayerToken += 1;
    if (skPlayer) {
      skPlayer.destroy();
      skPlayer = null;
    }
    if (skPlayerStage) skPlayerStage.replaceChildren();
    // 舞台已从 DOM 摘掉,留着引用会让旋转重算去量一个不存在的 frame。
    skPlayerStaged = null;
    skPlayerEl.hidden = true;
    if (skPlayerError) {
      skPlayerError.hidden = true;
      skPlayerError.textContent = "";
    }
    if (skPlayerLoading) skPlayerLoading.hidden = true;
    if (skPlayerStatus) skPlayerStatus.textContent = "等待舞台就绪";
    skSetPlayerCinema(false);
    lockBody(!skFilterSheet.hidden || !skChapterSheet.hidden);
    skSetPageInert(false);
    var target = skPlayerFocus;
    skPlayerFocus = null;
    if (restoreFocus && target && target.focus) {
      try { target.focus({ preventScroll: true }); } catch (e) {}
    }
  }

  /**
   * 在页面内打开整章原生舞台，并从用户选中的单集起点开始。
   *
   * 旧实现跳 /play 且只传章节资源，丢掉了集号；这里直接复用剧场页的
   * theaterStage + attachPlayer，把选中集的 label/标题卡解析成 startAt。
   */
  async function skOpenPlayer(chapter, episode, episodeIndex, trigger) {
    var chapterAsset = chapter && (episode && episode.chapterAsset ? episode.chapterAsset : chapter.asset);
    var playback = chapter
      ? skEpisodePlaybackState(chapter, episode)
      : { playable: false, reason: "该集缺少 story program" };
    if (!chapter || !chapterAsset || !playback.playable) {
      toast(playback.reason + "，暂不可播放。");
      return;
    }
    if (!skPlayerEl) {
      toast("页面里没有播放器容器。");
      return;
    }
    skCloseFilter(false);
    skCloseChapterSheet(false);
    skCloseCharSwitch(false);
    if (skAudio && !skAudio.paused) skAudio.pause();
    // 同一页面只有一块舞台。续播或用户重新点播时,先销毁上一集的计时器和音频,
    // 否则旧实例会在后台继续自动推进。
    if (!skPlayerEl.hidden) skClosePlayer(false);
    skPlayerFocus = trigger && trigger.focus ? trigger : document.activeElement;
    skPlayerEl.hidden = false;
    lockBody(true);
    skSetPageInert(true);
    skPlayerTitle.textContent = chapter.title || "剧情播放";
    var metaLabel = skEpisodeTitleText(episode);
    skPlayerMeta.textContent = metaLabel + (episode.r18 ? " · R18" : "");
    skPlayerStage.replaceChildren();
    skPlayerError.hidden = true;
    skPlayerError.textContent = "";
    skPlayerLoading.hidden = false;
    skPlayerStatus.textContent = "正在读取剧本…";
    window.requestAnimationFrame(function () {
      try { skPlayerEl.focus({ preventScroll: true }); } catch (e) {}
    });

    var token = ++skPlayerToken;
    try {
      await skLoadNativeStage();
      if (token !== skPlayerToken) return;
      skPlayerStatus.textContent = "正在装载原生舞台…";
      var program = await loadStory(SK_INDEX, SK_ASSET_BASE, { chapter: chapterAsset });
      if (token !== skPlayerToken) return;
      if (!program) throw new Error("这一章还没有编译好的剧本程序。");

      var staged = theaterStage({
        doc: document,
        spec: SK_NATIVE_SPEC,
        entry: SK_NATIVE_ENTRY,
        assetBase: SK_ASSET_BASE
      });
      staged.frame.classList.add("sk-player-frame");
      skPlayerStage.appendChild(staged.frame);
      // 留一份给全屏旋转用:转 90° 后布局盒不变,ResizeObserver 收不到通知,
      // 得由 skSyncPlayerRotate 主动重算一次缩放,否则画面按旋转前的宽度定格被拉长。
      skPlayerStaged = staged;

      var speakers = program.instructions
        .filter(function (instruction) {
          return instruction.op === "text" && /^Chara\d+$/iu.test(String((instruction.args || [])[4] || "").trim());
        })
        .map(function (instruction) { return String((instruction.args || [])[0] || ""); });
      skPlayerStatus.textContent = "正在解析角色立绘…";
      try {
        await SK_ASSETS.prime(speakers);
      } catch (error) {
        if (token !== skPlayerToken) return;
        skPlayerStatus.textContent = "角色立绘解析失败，继续播放正文";
      }
      if (token !== skPlayerToken) return;
      // 语音表不挡首句:标题卡与首帧先上屏,2MB 语音表在后台补齐;
      // 首句前通常有 4.5 至 5.5 秒停顿,足够取回。失败只影响语音,不拦播放。
      void skEnsureAudioTracks().catch(function () {
        SK_AUDIO_TRACKS = null;
      });

      var ordinal = Number.isInteger(episodeIndex) ? episodeIndex : (chapter.episodes ? chapter.episodes.indexOf(episode) : 0);
      var startAt = playerStartIndex(program, episode, ordinal);
      skPlayer = attachPlayer({
        doc: document,
        stage: staged.stage,
        registry: staged.registry,
        spec: SK_NATIVE_SPEC,
        program: program,
        backgroundOf: function (name) { return backgroundUrl(SK_INDEX, SK_ASSET_BASE, name); },
        audioOf: skAudioOf,
        assets: SK_ASSETS,
        startAt: startAt,
        autoStart: true,
        titleBand: SK_TITLEBAND,
        onStatus: function (text) {
          if (token === skPlayerToken) skPlayerStatus.textContent = text;
        }
        // 不接 onEnd:一集播完(自动或快进)都停在本章结束,由用户挑下一集。
        // 此前的自动连播会把整章几集接连闪过,被当成"播完直接跳到最后一集"。
      });
      skPlayerLoading.hidden = true;
    } catch (error) {
      if (token !== skPlayerToken) return;
      skPlayerLoading.hidden = true;
      skPlayerStatus.textContent = "没能打开这一集";
      skPlayerShowError(error instanceof Error ? error.message : String(error));
      if (typeof console !== "undefined" && console.error) console.error(error);
    }
  }

  if (skPlayerEl) {
    if (skPlayerClose) skPlayerClose.addEventListener("click", function () { skClosePlayer(true); });
    skPlayerEl.addEventListener("click", function (event) {
      if (event.target === skPlayerEl) skClosePlayer(true);
    });
  }

  // 系统全屏状态由浏览器单方面改写（Esc、系统手势、锁横屏成功），页面必须跟着同步。
  ["fullscreenchange", "webkitfullscreenchange"].forEach(function (type) {
    document.addEventListener(type, skOnPlayerFullscreenChange);
  });
  // 方向变化时复核旋转标记：锁横屏成功或用户手动转屏后，画面不该再竖着放。
  window.addEventListener("orientationchange", function () {
    if (skPlayerCinema) skSyncPlayerRotate();
  });

  document.addEventListener("keydown", function (event) {
    if (!skPlayerEl || skPlayerEl.hidden || event.defaultPrevented) return;
    var state = skPlayer && skPlayer.state;
    if (event.key === "Escape") {
      if (state && (state.configOpen || state.backlogOpen || state.menuOpen)) return;
      event.preventDefault();
      if (skPlayerCinema) {
        skSetPlayerCinema(false);
        return;
      }
      skClosePlayer(true);
      return;
    }
    if (event.key === "f" || event.key === "F") {
      if (state && (state.configOpen || state.backlogOpen || state.menuOpen)) return;
      var active = event.target;
      if (active && active.closest && active.closest("input, textarea, select, [contenteditable='true']")) return;
      event.preventDefault();
      skSetPlayerCinema(!skPlayerCinema);
      return;
    }
    if (event.key !== " " && event.key !== "Spacebar" && event.key !== "Enter") return;
    if (!skPlayer) return;
    if (state && (state.configOpen || state.backlogOpen || state.menuOpen)) return;
    var target = event.target;
    var control = target && target.closest ? target.closest("button, a, input, select, textarea, [contenteditable='true'], [role='button']") : null;
    if (control) return;
    event.preventDefault();
    skPlayer.advance();
  });

  function skFindCharIndex(id) {
    for (var i = 0; i < SK_CHARS.length; i++) {
      if (SK_CHARS[i].id === id) return i;
    }
    return -1;
  }

  function skBuildCharacterGroups(chars) {
    var groups = [];
    var byKey = Object.create(null);
    (Array.isArray(chars) ? chars : SK_CHARS).filter(skIsRosterEligible).forEach(function (char) {
      var key = char.characterId == null || String(char.characterId) === ""
        ? "unit:" + char.id
        : "character:" + String(char.characterId);
      var group = byKey[key];
      if (!group) {
        group = { key: key, name: char.name, units: [] };
        byKey[key] = group;
        groups.push(group);
      }
      group.units.push(char);
    });
    groups.forEach(function (group) {
      group.units.sort(function (left, right) { return Number(left.id) - Number(right.id); });
    });
    groups.sort(function (left, right) {
      return Number(left.units[0] && left.units[0].id) - Number(right.units[0] && right.units[0].id);
    });
    return groups;
  }

  /** 按单位号挂载剧情，官方有章包但本机未收录时补一个空章节。 */
  function skAttachCharacterStories() {
    var byUnit = Object.create(null);
    ((SK_STORY_DOC && SK_STORY_DOC.chapters) || []).forEach(function (chapter) {
      if (chapter && chapter.area === "chara") byUnit[String(chapter.characterId)] = chapter;
    });
    var mapped = Object.create(null);
    SK_CHARACTER_GROUPS.forEach(function (group) {
      group.units.forEach(function (unit) {
        var chapter = byUnit[unit.id];
        if (!chapter) return;
        var key = String(chapter.chapterAsset || chapter.characterId);
        if (!mapped[key]) {
          mapped[key] = (chapter.episodes || []).slice().sort(function (left, right) {
            return skEpisodeOrder(left) - skEpisodeOrder(right) ||
              String(left.label || "").localeCompare(String(right.label || ""), "en");
          }).map(skMapEpisode);
        }
        unit.storyChapter = chapter;
        unit.storyEpisodes = mapped[key];
      });
    });
    SK_CHARACTER_GROUPS.forEach(function (group) {
      group.units.forEach(function (unit) {
        var availability = skAvailabilityUnit(unit);
        if (unit.storyChapter || !availability || availability.story !== true) return;
        unit.storyChapter = {
          chapterAsset: String(unit.id),
          characterId: String(unit.id),
          assets: {},
          episodes: [],
        };
        if (!Array.isArray(unit.storyEpisodes)) unit.storyEpisodes = [];
      });
    });
  }

  /**
   * 图鉴语音分组。优先按官方日文名判断；新单位只有清单语音、官方图鉴没有
   * 名称时，名称为「未命名语音（后缀）」，再按固定槽位段归类。
   *
   * 槽位段由现有日文名验证：0005–0039 战斗，0040–0046 养成，0047–0086
   * 主页（其中 0048 登录奖励、0064 职位决定归养成），0087–0092 战斗，
   * 0093 主页，0900–0901 战斗；0001–0002 是标题呼叫与自我介绍，
   * 0003–0004 紧接其后、按位置归问候。名称保持未命名标记，不按槽位伪造
   * 日文名；有名称但规则不认识时留在「其他」，不按槽位硬分。
   *
   * @param {string|object} titleOrTrack - 语音名，或带 id/title 的语音条目。
   * @returns {string} greeting/home/battle/growth/other。
   */
  function skVoiceCategory(titleOrTrack) {
    var isTrack = Boolean(titleOrTrack) && typeof titleOrTrack === "object";
    var name = String((isTrack ? titleOrTrack.title : titleOrTrack) || "");
    if (name.indexOf("ホーム：") === 0) return "home";
    if (name === "タイトルコール" || name === "自己紹介") return "greeting";
    if (/^(?:ログインボーナス|LVアップ|上限解放|親愛度LVアップ|スキルLVアップ|変身演出|キャラクター編成|役職決定)/u.test(name)) return "growth";
    if (/(?:攻撃|行動開始|ユニゾン|EXスキル|ランブル|戦闘|被ダメージ|スタン|敵撃破|フィニッシュ|レディー|ゴー|ロケットスタート|チャージ)/u.test(name)) return "battle";
    if (!isTrack) return "other";
    if (name && name.indexOf("未命名语音") !== 0) return "other";
    var match = /^vo_c\d{7}_(\d{3,4})(?:_\d+)?$/u.exec(String(titleOrTrack.id || ""));
    if (!match) return "other";
    var suffix = Number(match[1]);
    if (suffix === 48 || suffix === 64) return "growth";
    if (suffix >= 1 && suffix <= 4) return "greeting";
    if (suffix >= 5 && suffix <= 39) return "battle";
    if (suffix >= 40 && suffix <= 46) return "growth";
    if (suffix >= 47 && suffix <= 86) return "home";
    if (suffix >= 87 && suffix <= 92) return "battle";
    if (suffix === 93) return "home";
    if (suffix >= 900 && suffix <= 901) return "battle";
    return "other";
  }

  function skEnsureStoryDoc() {
    if (SK_STORY_LOAD_STATE === "loaded") return Promise.resolve(SK_STORY_DOC);
    if (skStoryLoadPromise) return skStoryLoadPromise;
    SK_STORY_LOAD_STATE = "loading";
    SK_STORY_LOAD_ERROR = "";
    var request = loadTskxStoryDoc("/lib").then(function (doc) {
      try {
        SK_STORY_DOC = doc;
        skAttachCharacterStories();
        skBuildStoryDocs();
        if (!skCurrentChapter()) skPickInitialArc();
        SK_STORY_LOAD_STATE = "loaded";
        try { skRefreshStoryViews(); } catch (renderError) {
          if (typeof console !== "undefined" && console.error) console.error(renderError);
        }
        return doc;
      } catch (error) {
        SK_STORY_DOC = null;
        SK_STORY_LOAD_STATE = "error";
        SK_STORY_LOAD_ERROR = error instanceof Error ? error.message : String(error);
        skStoryLoadPromise = null;
        try { skRefreshStoryViews(); } catch (renderError) {
          if (typeof console !== "undefined" && console.error) console.error(renderError);
        }
        return null;
      }
    }, function (error) {
      SK_STORY_LOAD_STATE = "error";
      SK_STORY_LOAD_ERROR = error instanceof Error ? error.message : String(error);
      skStoryLoadPromise = null;
      try { skRefreshStoryViews(); } catch (renderError) {
        if (typeof console !== "undefined" && console.error) console.error(renderError);
      }
      return null;
    });
    skStoryLoadPromise = request;
    return request;
  }

  /** 剧情路由/详情立即读取；纯角色总览在首屏后延迟预热一次。 */
  function skScheduleStoryWarmup() {
    var warm = function () {
      if (SK_STORY_LOAD_STATE === "idle") skEnsureStoryDoc();
    };
    // 页面有常驻动画时 requestIdleCallback 可能长期不回调，角色卡的剧情状态
    // 会一直停在「读取中」；用固定延迟保证首屏之后一定发起。
    window.setTimeout(warm, 1000);
  }

  function skRefreshStoryViews() {
    // 批量面板打开时，剧情/语音文档到位会改变可勾选状态，重算一次。
    if (typeof skRenderBatch === "function" && $("#skBatchSheet") && !$("#skBatchSheet").hidden) {
      skRenderBatch();
    }
    if (!skStory.hidden) {
      skRenderStory();
      return;
    }
    if (!skCharDetail.hidden && skDetailChar) {
      if (skDetailView === "story") skRenderDetailStory(skDetailChar, skDetailStory);
      skSyncDetailDownloads(skDetailChar);
      return;
    }
    if (!skRoster.hidden && !skCharacters.hidden) skRefreshStoryResourceCards();
  }

  function skCharacterGroupFor(char) {
    if (!char) return null;
    var key = char.characterId == null || String(char.characterId) === ""
      ? "unit:" + char.id
      : "character:" + String(char.characterId);
    for (var i = 0; i < SK_CHARACTER_GROUPS.length; i++) {
      if (SK_CHARACTER_GROUPS[i].key === key) return SK_CHARACTER_GROUPS[i];
    }
    return null;
  }

  function skNavigateDetailUnit(id) {
    if (id === null || id === undefined || String(id) === "") return;
    var char = SK_BY_ID[String(id)];
    if (!char || !skIsRosterEligible(char)) return;
    var view = skDetailView === "animation" || skDetailView === "voice" || skDetailView === "story"
      ? skDetailView
      : "portrait";
    window.location.hash = "#/characters/" + encodeURIComponent(String(id)) + "/" + view;
  }

  /** 只允许在当前角色组内切换服装；路由单位号承载服装选择。 */
  function skSelectDetailOutfit(id) {
    if (!skDetailChar) return;
    var target = SK_BY_ID[String(id)];
    var currentGroup = skCharacterGroupFor(skDetailChar);
    if (!target || !currentGroup || skCharacterGroupFor(target) !== currentGroup) return;
    skNavigateDetailUnit(target.id);
  }

  /** 通过详情子路由切换视图，保留当前单位号。 */
  function skNavigateDetailView(view) {
    if (!skDetailChar) return;
    var selected = view === "animation" || view === "voice" || view === "story" ? view : "portrait";
    var hash = "#/characters/" + encodeURIComponent(String(skDetailChar.id)) + "/" + selected;
    if (window.location.hash === hash) skSyncDetailPanels(selected);
    else window.location.hash = hash;
  }

  function skSyncDetailPanels(view) {
    var selected = view === "animation" || view === "voice" || view === "story" ? view : "portrait";
    skDetailView = selected;
    if (selected !== "portrait") skSetPortraitMaximized(false, false);
    if (selected !== "animation") skSetAnimMaximized(false, false);
    var panels = $(".sk-detail-panels");
    var before = panels ? panels.offsetHeight : 0;
    $$('[data-sk-detail-panel]').forEach(function (panel) {
      panel.hidden = panel.dataset.skDetailPanel !== selected;
    });
    $$('[data-sk-detail-view]').forEach(function (link) {
      if (link.dataset.skDetailView === selected) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    // 四个视图高度不同，页面变短时浏览器会把滚动位置夹回去，表现为切换时整页上下滑动；
    // 面板区按见过的最大高度撑住，切换视图不再改变页面长度。
    if (panels) {
      skPanelsMinHeight = Math.max(skPanelsMinHeight, before, panels.offsetHeight);
      panels.style.minHeight = skPanelsMinHeight + "px";
    }
    return selected;
  }

  function skResetDetailPanelsHeight() {
    skPanelsMinHeight = 0;
    var panels = $(".sk-detail-panels");
    if (panels) panels.style.minHeight = "";
  }

  function skSyncDetailLinks(charId) {
    if (charId === null || charId === undefined || String(charId) === "") return;
    $$('[data-sk-detail-view]').forEach(function (link) {
      link.setAttribute("href", "#/characters/" + encodeURIComponent(String(charId)) + "/" + link.dataset.skDetailView);
    });
  }

  function skUpdateCharSwitch(char) {
    var group = skCharacterGroupFor(char);
    var index = SK_CHARACTER_GROUPS.indexOf(group);
    if (index < 0) return;
    var total = SK_CHARACTER_GROUPS.length;
    var prev = SK_CHARACTER_GROUPS[(index - 1 + total) % total];
    var next = SK_CHARACTER_GROUPS[(index + 1) % total];
    skSwitchNow.textContent = skVisibleName(char.name) || char.name;
    skSwitchMark.textContent = char.iconUrl ? "" : "✦";
    if (char.iconUrl) {
      var markImage = document.createElement("img");
      markImage.src = char.iconUrl;
      markImage.alt = "";
      markImage.width = 24;
      markImage.height = 24;
      markImage.decoding = "async";
      skSwitchMark.appendChild(markImage);
    }
    skPrevChar.disabled = skNextChar.disabled = total < 2;
    skPrevChar.setAttribute("aria-label", "上一个角色" + (total > 1 ? "：" + prev.name : ""));
    skNextChar.setAttribute("aria-label", "下一个角色" + (total > 1 ? "：" + next.name : ""));
    skSwitchBtn.title = char.name;
    skSwitchBtn.setAttribute("aria-label", "切换角色，当前 " + char.name);
  }

  function skStepChar(step) {
    if (!skDetailChar || SK_CHARACTER_GROUPS.length < 2) return;
    var group = skCharacterGroupFor(skDetailChar);
    var index = SK_CHARACTER_GROUPS.indexOf(group);
    if (index < 0) return;
    var next = SK_CHARACTER_GROUPS[(index + step + SK_CHARACTER_GROUPS.length) % SK_CHARACTER_GROUPS.length];
    var target = next && next.units && next.units[0];
    if (!target || target.id === skDetailChar.id) return;
    skCloseCharSwitch(false);
    skNavigateDetailUnit(target.id);
  }

  function skScrollSwitchCurrent() {
    if (skSwitchPop.hidden || skSwitchSearch.value.trim()) return;
    var current = skSwitchList.querySelector('.sk-switch-item[aria-selected="true"]');
    if (!current) return;
    var listRect = skSwitchList.getBoundingClientRect();
    var itemRect = current.getBoundingClientRect();
    skSwitchList.scrollTop += itemRect.top - listRect.top - (skSwitchList.clientHeight - itemRect.height) / 2;
  }

  function skRenderSwitchList() {
    var q = skSwitchSearch.value.trim().toLowerCase();
    var currentGroup = skCharacterGroupFor(skDetailChar);
    var items = SK_CHARACTER_GROUPS.filter(function (group) {
      if (!q) return true;
      var unitText = group.units.map(function (unit) {
        return [unit.id, unit.unitName, unit.cv].join(" ");
      }).join(" ");
      var hay = (group.name + " " + unitText).toLowerCase();
      return hay.indexOf(q) !== -1;
    });

    skSwitchList.textContent = "";
    skSwitchList.hidden = !items.length;
    skSwitchEmpty.hidden = Boolean(items.length);
    if (items.length) {
      var tabStop = items.indexOf(currentGroup) !== -1 ? currentGroup : items[0];
      var fragment = document.createDocumentFragment();
      items.forEach(function (group) {
        var lead = group.units[0];
        var current = group === currentGroup;
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sk-switch-item";
        btn.tabIndex = group === tabStop ? 0 : -1;
        btn.setAttribute("role", "option");
        btn.setAttribute("data-char-id", lead.id);
        btn.setAttribute("aria-selected", String(current));
        btn.setAttribute("aria-label", group.name + "，" + group.units.length + " 套服装" + (current ? "，当前角色" : ""));
        btn.innerHTML =
          '<span class="sk-switch-avatar" aria-hidden="true">' +
            (lead.iconUrl
              ? '<img src="' + escapeHtml(lead.iconUrl) + '" alt="" width="40" height="40" loading="lazy" decoding="async" />'
              : escapeHtml(skPad3(SK_CHARACTER_GROUPS.indexOf(group) + 1))) +
          "</span>" +
          '<span class="sk-switch-item-name">' + escapeHtml(skVisibleName(group.name)) + "</span>" +
          '<span class="sk-switch-item-school">' + escapeHtml(group.units.length + " 套服装") + "</span>";
        fragment.appendChild(btn);
      });
      skSwitchList.appendChild(fragment);
    }
    skSwitchCount.textContent = items.length + " 个角色";
  }

  function skOpenCharSwitch() {
    if (!skSwitchPop.hidden) return;
    skSwitchSearch.value = "";
    skRenderSwitchList();
    if (window.matchMedia && window.matchMedia("(max-width: 700px)").matches) {
      var anchor = skSwitchBtn.getBoundingClientRect();
      var room = window.innerHeight - anchor.bottom - 20;
      skSwitchPop.style.maxHeight = Math.max(180, Math.min(420, room)) + "px";
    } else {
      skSwitchPop.style.maxHeight = "";
    }
    skSwitchPop.hidden = false;
    skSwitchBtn.setAttribute("aria-expanded", "true");
    window.requestAnimationFrame(function () {
      if (skSwitchPop.hidden) return;
      var finePointer = window.matchMedia && window.matchMedia("(pointer: fine)").matches;
      if (finePointer) {
        skSwitchSearch.focus({ preventScroll: true });
      } else {
        var current = skSwitchList.querySelector('.sk-switch-item[aria-selected="true"]') || skSwitchList.querySelector(".sk-switch-item");
        if (current) current.focus({ preventScroll: true });
        else skSwitchPop.focus({ preventScroll: true });
      }
      skScrollSwitchCurrent();
    });
  }

  function skCloseCharSwitch(restoreFocus) {
    if (!skSwitchPop || skSwitchPop.hidden) return;
    skSwitchPop.hidden = true;
    skSwitchBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus) skSwitchBtn.focus({ preventScroll: true });
  }

  /**
   * 打开角色详情:拆分索引下先渲染,图鉴语音表到位后再补语音并重渲染。
   * @param {object} char - SK_CHARS 里的角色。
   */
  function skOpenDetail(char, view) {
    var token = ++skDetailToken;
    skSyncDetailPanels(view);
    skRenderDetail(char);
    if (!SK_SPLIT) return;
    skEnsureBookVoices().then(function () {
      if (token !== skDetailToken || skDetailChar !== char || skCharDetail.hidden) return;
      skRenderDetail(char);
    }).catch(function () {
      // 语音表拿不到就保持"未入库"状态,不伪造地址。
    });
  }

  function skRenderDetailStory(char, selectedIndex) {
    var storyList = $("#skStoryList");
    var storyHint = $("#skStoryListHint");
    var episodes = Array.isArray(char.storyEpisodes) ? char.storyEpisodes : [];
    skClearStoryCover();
    skClearStoryListCovers();
    storyList.textContent = "";
    if (SK_STORY_LOAD_STATE !== "loaded") {
      var failed = SK_STORY_LOAD_STATE === "error";
      var status = failed ? "剧情目录读取失败" : "剧情目录读取中";
      $("#skStoryCount").textContent = failed ? "未知" : "读取中";
      if (storyHint) {
        storyHint.textContent = failed ? "目录读取失败" : "剧情目录读取中";
        storyHint.classList.toggle("is-ready", false);
      }
      var storyPending = document.createElement("p");
      storyPending.className = "sk-hint";
      storyPending.textContent = failed
        ? "读取失败：" + (SK_STORY_LOAD_ERROR || "未知错误") + "。重新进入角色详情可重试。"
        : "剧情目录读取中…";
      storyList.appendChild(storyPending);
      skSelectStory(-1);
      skDetailStory = Number.isSafeInteger(selectedIndex) && selectedIndex >= 0 ? selectedIndex : 0;
      $("#skStoryKicker").textContent = status;
      $("#skStoryNow").textContent = status;
      $("#skStoryTime").textContent = "—";
      return;
    }

    $("#skStoryCount").textContent = episodes.length + " 话";
    var storyDownloaded = skChapterDownloadState(char.storyChapter) === "ready";
    if (storyHint) {
      storyHint.textContent = episodes.length ? (storyDownloaded ? "已下载" : "点击切换") : "";
      storyHint.classList.toggle("is-ready", Boolean(episodes.length && storyDownloaded));
    }
    if (episodes.length) {
      episodes.forEach(function (episode, index) {
        var rowTitle = skEpisodeTitleText(episode)
          || (episode.r18 ? "第♥話" : "第 " + skPad2(index + 1) + " 话");
        var item = document.createElement("div");
        item.className = "sk-story-item";
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sk-story-row";
        btn.setAttribute("aria-pressed", "false");
        var stillName = episode.r18 ? skStoryStillName(char, episode) : "";
        if (stillName) {
          btn.classList.add("has-cover");
          item.classList.add("has-cover");
        }
        var leadHtml = stillName
          ? '<span class="sk-story-cover" data-r18-cover aria-hidden="true"><span class="sk-story-cover-no">' + skPad2(index + 1) + "</span></span>"
          : '<span class="sk-story-no">' + skPad2(index + 1) + "</span>";
        var playback = skEpisodePlaybackState(char.storyChapter, episode);
        btn.innerHTML =
          leadHtml +
          '<span class="sk-story-info"><strong><span class="sk-story-name">' + escapeHtml(rowTitle) + '</span>' + (episode.r18 ? ' <em class="sk-r18-badge">R18</em>' : "") + "</strong>" + (playback.playable ? "" : "<span>" + playback.reason + "</span>") + "</span>" +
          '<span class="sk-story-dur">' + (playback.playable ? "可播放" : "—") + "</span>" +
          '<span class="sk-story-play">' + SK_PLAY_SVG + "</span>";
        btn.addEventListener("click", function () { skSelectStory(index); });
        item.appendChild(btn);
        storyList.appendChild(item);
        if (stillName) skMountStoryListCover(btn, stillName);
      });
      var activeIndex = Number.isSafeInteger(selectedIndex) && selectedIndex >= 0 ? selectedIndex : 0;
      skSelectStory(Math.min(activeIndex, episodes.length - 1));
    } else {
      var storyEmpty = document.createElement("p");
      storyEmpty.className = "sk-hint";
      var storyAsset = char.storyChapter && (char.storyChapter.chapterAsset || char.storyChapter.asset);
      var storyBundleReady = storyAsset && typeof skIndexGroupPresent === "function"
        && skIndexGroupPresent(String(storyAsset));
      storyEmpty.textContent = storyAsset
        ? (storyBundleReady
          ? "剧情章节包已下载，等待剧情编译；编译后会显示分集。"
          : "剧情章节尚未下载，点击上方「剧情」下载整章包。")
        : "本机没有该角色的剧情章节。";
      storyList.appendChild(storyEmpty);
      skSelectStory(-1);
    }
  }

  function skRenderVoiceList(char) {
    var list = $("#skVoiceList");
    var filters = $("#skVoiceFilters");
    var tracks = Array.isArray(char.voiceTracks) ? char.voiceTracks : [];
    var categories = [
      { id: "greeting", label: "问候" },
      { id: "home", label: "主页" },
      { id: "battle", label: "战斗" },
      { id: "growth", label: "养成" },
      { id: "other", label: "其他" },
    ];
    var grouped = {};
    categories.forEach(function (category) { grouped[category.id] = []; });
    tracks.forEach(function (track, index) {
      var category = skVoiceCategory(track);
      grouped[category].push({ track: track, index: index });
    });

    if (skVoiceCategoryFilter !== "all"
      && (!grouped[skVoiceCategoryFilter] || !grouped[skVoiceCategoryFilter].length)) {
      skVoiceCategoryFilter = "all";
    }
    $("#skVoiceCount").textContent = skLocaleNumber(tracks.length) + " 条";
    filters.textContent = "";
    [{ id: "all", label: "全部", count: tracks.length }]
      .concat(categories.filter(function (category) {
        return grouped[category.id].length > 0;
      }).map(function (category) {
        return { id: category.id, label: category.label, count: grouped[category.id].length };
      }))
      .forEach(function (category) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "sk-chip";
        button.setAttribute("data-sk-voice-category", category.id);
        button.setAttribute("aria-pressed", String(skVoiceCategoryFilter === category.id));
        button.textContent = category.label + " " + skLocaleNumber(category.count);
        button.addEventListener("click", function () {
          skVoiceCategoryFilter = category.id;
          skVoiceListScrollTop = 0;
          skRenderVoiceList(char);
          list.scrollTop = 0;
          var buttons = filters.querySelectorAll("[data-sk-voice-category]");
          for (var buttonIndex = 0; buttonIndex < buttons.length; buttonIndex += 1) {
            if (buttons[buttonIndex].getAttribute("data-sk-voice-category") === category.id) {
              buttons[buttonIndex].focus({ preventScroll: true });
              break;
            }
          }
        });
        filters.appendChild(button);
      });

    list.textContent = "";
    if (!tracks.length) {
      var empty = document.createElement("p");
      empty.className = "sk-hint";
      empty.textContent = "图鉴没有可显示的语音条目。";
      list.appendChild(empty);
      skVoiceListScrollTop = 0;
      list.scrollTop = 0;
      skSyncVoicePlayback();
      return;
    }

    categories.forEach(function (category) {
      var items = grouped[category.id];
      if (!items.length || (skVoiceCategoryFilter !== "all" && skVoiceCategoryFilter !== category.id)) return;
      var group = document.createElement("section");
      group.className = "sk-voice-group";
      group.setAttribute("data-sk-voice-group", category.id);
      var heading = document.createElement("h4");
      heading.className = "sk-voice-group-title";
      heading.textContent = category.label + " " + skLocaleNumber(items.length);
      group.appendChild(heading);
      var grid = document.createElement("div");
      grid.className = "sk-voice-grid";
      items.forEach(function (item) {
        var track = item.track;
        var index = item.index;
        var row = document.createElement("div");
        row.className = "sk-vrow";
        row.setAttribute("data-voice-index", String(index));
        row.classList.toggle("is-selected", index === skDetailVoice);
        var voiceState = track.url ? "本机" : track.fileState === "pending" ? "读取中" : track.fileState === "broken" ? "缺文件" : "未入库";

        var pick = document.createElement("button");
        pick.type = "button";
        pick.className = "sk-vrow-main";
        pick.setAttribute("aria-pressed", String(index === skDetailVoice));
        pick.setAttribute("aria-label", "选择第 " + (index + 1) + " 条语音 " + track.title);
        pick.innerHTML =
          '<span class="sk-vrow-no">' + skPad2(index + 1) + "</span>" +
          '<span class="sk-vrow-title">' + escapeHtml(track.title) + "</span>" +
          '<span class="sk-vrow-dur">' + voiceState + "</span>";
        pick.addEventListener("click", function () { skPlayVoice(index); });

        var play = document.createElement("button");
        play.type = "button";
        play.className = "sk-vrow-play";
        play.setAttribute("aria-disabled", String(!track.url));
        play.setAttribute("aria-label", track.url ? "播放这条语音" : voiceState);
        play.innerHTML = SK_PLAY_SVG;
        play.addEventListener("click", function () { skPlayVoice(index); });

        row.appendChild(pick);
        row.appendChild(play);
        grid.appendChild(row);
      });
      group.appendChild(grid);
      list.appendChild(group);
    });
    list.scrollTop = skVoiceListScrollTop;
    skSyncVoicePlayback();
  }

  function skRenderDetail(char) {
    skCloseCharSwitch(false);
    skClearStoryCover();
    skClearStoryListCovers();
    if (!skDetailChar || skDetailChar.id !== char.id) {
      skVoiceCategoryFilter = "all";
      skVoiceListScrollTop = 0;
      skResetDetailPanelsHeight();
    }
    skDetailChar = char;
    skSyncDetailLinks(char.id);
    $("#skDetailCode").textContent = "TSKX / " + char.id;
    $("#skDetailName").textContent = skVisibleName(char.name) || ("新单位 " + char.id);
    $("#skDetailSub").textContent = skVisibleName(char.unitName) || "单位 " + char.id;
    $("#skDetailSub").hidden = false;
    skUpdateCharSwitch(char);

    $("#skDetailFav").setAttribute("data-fav-id", char.id);
    $("#skShowcaseId").textContent = char.id;

    var outfitList = $("#skVariants");
    var group = skCharacterGroupFor(char);
    var outfits = group && group.units.length ? group.units : [char];
    // 同一角色要么每套都有头像，要么都不显示；只给一部分会看成漏画。
    var showOutfitAvatars = outfits.every(function (unit) { return Boolean(unit.iconUrl); });
    outfitList.textContent = "";
    $("#skOutfitCount").textContent = "共 " + outfits.length + " 套";
    outfits.forEach(function (unit) {
      var selected = unit.id === char.id;
      var visibleUnitName = skVisibleName(unit.unitName) || "";
      var label = visibleUnitName || ("单位 " + unit.id);
      var button = document.createElement("button");
      button.type = "button";
      button.className = "sk-outfit-option" + (showOutfitAvatars ? "" : " no-avatar");
      button.setAttribute("data-unit-id", unit.id);
      button.setAttribute("aria-pressed", String(selected));
      button.setAttribute("aria-label", label + (visibleUnitName ? "，单位 " + unit.id : "") +
        (selected ? "，当前服装" : ""));

      var copy = document.createElement("span");
      copy.className = "sk-outfit-copy";
      var name = document.createElement("span");
      name.className = "sk-outfit-name";
      name.textContent = label;
      copy.appendChild(name);
      if (visibleUnitName) {
        var id = document.createElement("span");
        id.className = "sk-outfit-id";
        id.textContent = unit.id;
        copy.appendChild(id);
      }
      if (showOutfitAvatars) {
        var avatar = document.createElement("span");
        avatar.className = "sk-outfit-avatar";
        avatar.setAttribute("aria-hidden", "true");
        var image = document.createElement("img");
        image.src = unit.iconUrl;
        image.alt = "";
        image.width = 40;
        image.height = 40;
        image.loading = "lazy";
        image.decoding = "async";
        avatar.appendChild(image);
        button.appendChild(avatar);
      }
      button.appendChild(copy);
      button.addEventListener("click", function () { skSelectDetailOutfit(unit.id); });
      outfitList.appendChild(button);
    });

    var variants = $("#skPortraitVariants");
    variants.textContent = "";
    var variantCount = Math.max(1, char.illust || 1);
    var portraitCount = $("#skPortraitCount");
    if (portraitCount) portraitCount.textContent = variantCount + " 项";
    // 校服立绘是角色共用资源，单位图鉴头像画的是变身服装；两者不是同一张图。
    // 版本选择只列名称与序号，不再拿头像冒充立绘缩略图。
    var variantPlan = [];
    for (var v = 0; v < variantCount; v++) {
      var planPortrait = char.portraits && char.portraits[v] ? char.portraits[v] : null;
      variantPlan.push({
        portrait: planPortrait,
        label: planPortrait
          ? (planPortrait.variant === "m0" ? "校服立绘" : "变身立绘")
          : "图鉴头像"
      });
    }
    variantPlan.forEach(function (item, index) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sk-variant";
      btn.setAttribute("aria-pressed", String(index === 0));
      btn.setAttribute("aria-label", item.portrait ? "查看" + item.label : "查看图鉴头像");
      btn.innerHTML =
        '<span class="sk-variant-no">' + skPad2(index + 1) + "</span>" +
        '<span class="sk-variant-label">' + item.label + "</span>" +
        '<span class="sk-variant-state">当前</span>';
      btn.addEventListener("click", function () { skApplyShowcase(char, index); });
      variants.appendChild(btn);
    });
    skApplyShowcase(char, 0);

    skGalleryMount(char);

    skRenderVoiceList(char);
    skSelectVoice(char.voiceTracks.length ? 0 : -1);

    skRenderDetailStory(char);

    skSyncDetailDownloads(char);
    skSyncFav();
  }

  $("#skDetailFav").addEventListener("click", function () {
    if (skDetailChar) skToggleFav(skDetailChar.id);
  });

  $("#skZoomIn").addEventListener("click", function () {
    if (!skShowcaseSpine) return;
    skShowcaseSpine.zoomBy(1.25, 0, 0);
    skSyncZoomUi();
  });
  $("#skZoomOut").addEventListener("click", function () {
    if (!skShowcaseSpine) return;
    skShowcaseSpine.zoomBy(0.8, 0, 0);
    skSyncZoomUi();
  });
  $("#skZoomReset").addEventListener("click", function () {
    if (!skShowcaseSpine) return;
    skShowcaseSpine.resetView();
    skSyncZoomUi();
  });
  $("#skZoomMax").addEventListener("click", function () {
    skSetPortraitMaximized(!skPortraitMaximized, true);
  });
  $("#skAnimFs").addEventListener("click", function () {
    skSetAnimMaximized(!skAnimMaximized, true);
  });
  if (skAnimScrim) {
    skAnimScrim.addEventListener("click", function () {
      skSetAnimMaximized(false, true);
    });
  }
  if (skPlayerFs) {
    skPlayerFs.addEventListener("click", function () {
      skSetPlayerCinema(!skPlayerCinema);
      window.requestAnimationFrame(function () {
        if (skPlayerEl) skPlayerEl.focus({ preventScroll: true });
      });
    });
  }
  $("#skAnimPlay").addEventListener("click", function () {
    // 大播放键重播上一次选中的演出;停在待机时播默认演出(变身优先)。
    var row = skGalleryLastRow && skGalleryLastRow.action !== "idle" ? skGalleryLastRow : skGalleryHeroRow();
    if (row) skGalleryRun(row);
  });
  $("#skAnimSkip").addEventListener("click", function () {
    if (skGalleryPhase === "ex") skGalleryReturnToIdle();
    else skGalleryIdleSame();
  });
  $$("#skAnimSpeed .sk-speed-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      skGallerySetSpeed(btn.getAttribute("data-speed"));
    });
  });

  $("#skDlSprites").addEventListener("click", function () {
    if (!skDetailChar) return;
    skStartDownload(spritePayload(SK_DL_GAME, skDetailChar.id), "立绘 · " + skDetailChar.name);
  });
  $("#skDlAnimation").addEventListener("click", function () {
    if (!skDetailChar) return;
    skStartDownload(animationPayload(SK_DL_GAME, skDetailChar.id), "动画 · " + skDetailChar.name);
  });
  $("#skDlVoice").addEventListener("click", function () {
    if (!skDetailChar) return;
    skStartDownload(voicePayload(SK_DL_GAME, skDetailChar.id), "语音 · " + skDetailChar.name);
  });

  function skStoryDownloadMenuItems() {
    if (!skDlStoryMenu) return [];
    return $$('[role="menuitem"]', skDlStoryMenu).filter(function (item) { return !item.disabled; });
  }

  function skOpenStoryDownloadMenu() {
    if (!skDlStory || !skDlStoryMenu || skDlStory.disabled || !skDlStoryMenu.hidden) return;
    skDlStoryMenu.hidden = false;
    skDlStory.setAttribute("aria-expanded", "true");
    var items = skStoryDownloadMenuItems();
    if (items[0]) items[0].focus();
  }

  function skCloseStoryDownloadMenu(restoreFocus) {
    if (!skDlStoryMenu) return;
    skDlStoryMenu.hidden = true;
    if (skDlStory) {
      skDlStory.setAttribute("aria-expanded", "false");
      if (restoreFocus) skDlStory.focus();
    }
  }

  function skStoryDownloadMenuKeydown(event) {
    var items = skStoryDownloadMenuItems();
    if (event.key === "Escape") {
      event.preventDefault();
      skCloseStoryDownloadMenu(true);
      return;
    }
    if (!items.length) return;
    var index = items.indexOf(document.activeElement);
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      var step = event.key === "ArrowDown" ? 1 : -1;
      items[(index + step + items.length) % items.length].focus();
    } else if (event.key === "Home") {
      event.preventDefault();
      items[0].focus();
    } else if (event.key === "End") {
      event.preventDefault();
      items[items.length - 1].focus();
    }
  }

  function skStoryDownloadOutsideClick(event) {
    if (!skDlStoryMenu || skDlStoryMenu.hidden) return;
    var target = event.target;
    if ((skDlStoryMenu.contains && skDlStoryMenu.contains(target)) ||
        (skDlStory && skDlStory.contains && skDlStory.contains(target))) return;
    skCloseStoryDownloadMenu(false);
  }

  function skStoryDownloadFocusOut(event) {
    if (!skDlStoryMenu || skDlStoryMenu.hidden) return;
    if (!event.relatedTarget || !skDlStoryMenu.contains(event.relatedTarget)) skCloseStoryDownloadMenu(false);
  }

  if (skDlStory && skDlStoryMenu) {
    skDlStory.addEventListener("click", function () {
      if (skDlStoryMenu.hidden) skOpenStoryDownloadMenu();
      else skCloseStoryDownloadMenu(false);
    });
    skDlStory.addEventListener("keydown", function (event) {
      if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
      event.preventDefault();
      skOpenStoryDownloadMenu();
      if (event.key === "ArrowUp") {
        var items = skStoryDownloadMenuItems();
        if (items.length) items[items.length - 1].focus();
      }
    });
    skDlStoryMenu.addEventListener("keydown", skStoryDownloadMenuKeydown);
    skDlStoryMenu.addEventListener("focusout", skStoryDownloadFocusOut);
    document.addEventListener("click", skStoryDownloadOutsideClick);
    $$("[data-sk-story-download]", skDlStoryMenu).forEach(function (item) {
      item.addEventListener("click", function () {
        var kind = item.getAttribute("data-sk-story-download");
        skCloseStoryDownloadMenu(true);
        void skDownloadCharacterStory(kind);
      });
    });
  }

  // 折叠状态只在横屏断点生效；竖屏和桌面始终保留角色和服装入口。
  var skDetailDrawerCollapsed = true;
  function skSyncDetailDrawer() {
    if (!skDetailDrawerToggle || !skDetailDrawerToggle.closest) return;
    var rail = skDetailDrawerToggle.closest(".sk-detail-switchrail");
    if (!rail) return;
    rail.classList.toggle("is-collapsed", skDetailDrawerCollapsed);
    skDetailDrawerToggle.setAttribute("aria-expanded", String(!skDetailDrawerCollapsed));
  }
  if (skDetailDrawerToggle) {
    skDetailDrawerToggle.addEventListener("click", function () {
      skDetailDrawerCollapsed = !skDetailDrawerCollapsed;
      if (skDetailDrawerCollapsed) skCloseCharSwitch(false);
      skSyncDetailDrawer();
    });
    skSyncDetailDrawer();
  }

  skPrevChar.addEventListener("click", function () { skStepChar(-1); });
  skNextChar.addEventListener("click", function () { skStepChar(1); });

  $$('[data-sk-detail-view]').forEach(function (link) {
    link.addEventListener("click", function (event) {
      event.preventDefault();
      skNavigateDetailView(link.dataset.skDetailView);
    });
  });

  skSwitchBtn.addEventListener("click", function () {
    if (skSwitchPop.hidden) skOpenCharSwitch();
    else skCloseCharSwitch(false);
  });

  skSwitchSearch.addEventListener("input", skRenderSwitchList);

  skSwitchList.addEventListener("click", function (event) {
    var item = event.target.closest ? event.target.closest(".sk-switch-item") : null;
    if (!item) return;
    var id = item.getAttribute("data-char-id");
    if (!id) return;
    skCloseCharSwitch(false);
    if (item.getAttribute("aria-selected") === "true") {
      var name = $("#skDetailName");
      if (name) name.focus({ preventScroll: true });
      return;
    }
    skNavigateDetailUnit(id);
  });

  skSwitchPop.addEventListener("keydown", function (event) {
    if (event.key === "Tab") {
      window.setTimeout(function () {
        if (!skSwitchPop.contains(document.activeElement)) skCloseCharSwitch(false);
      }, 0);
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    var items = $$(".sk-switch-item", skSwitchList);
    if (!items.length) return;
    var index = items.indexOf(document.activeElement);
    event.preventDefault();
    var current = items.find(function (item) { return item.tabIndex === 0; });
    var step = event.key === "ArrowDown" ? 1 : -1;
    var next = index === -1 ? current || items[0] : items[(index + step + items.length) % items.length];
    if (current) current.tabIndex = -1;
    next.tabIndex = 0;
    next.focus({ preventScroll: true });
    next.scrollIntoView({ block: "nearest" });
  });

  document.addEventListener("click", function (event) {
    if (skSwitchPop.hidden) return;
    if (event.target.closest && (event.target.closest("#skSwitchPop") || event.target.closest("#skSwitchBtn"))) return;
    skCloseCharSwitch(false);
  });

  /* ---------- focus containment ---------- */
  function skTrapFocus(container, event) {
    if (event.key !== "Tab") return;
    var items = $$('a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])', container)
      .filter(function (el) { return el.offsetParent !== null; });
    if (!items.length) return;
    var first = items[0];
    var last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  document.addEventListener("keydown", function (event) {
    if (skPortraitMaximized) {
      if (event.key === "Escape") {
        event.preventDefault();
        skSetPortraitMaximized(false, true);
      } else {
        skTrapFocus($("#skShowcase"), event);
      }
      return;
    }
    if (skAnimMaximized && event.key === "Escape") {
      event.preventDefault();
      skSetAnimMaximized(false, true);
      return;
    }
    if (!skSwitchPop.hidden && event.key === "Escape") {
      event.preventDefault();
      skCloseCharSwitch(true);
      return;
    }
    if (!$("#skSettingsSheet").hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseSettingsSheet(true);
        return;
      }
      skTrapFocus($("#skSettingsSheet"), event);
      return;
    }
    if (!$("#skBatchSheet").hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseBatchSheet(true);
        return;
      }
      skTrapFocus($("#skBatchSheet"), event);
      return;
    }
    if (!$("#skTaskSheet").hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseTaskSheet(true);
        return;
      }
      skTrapFocus($("#skTaskSheet"), event);
      return;
    }
    if (!skChapterSheet.hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseChapterSheet(true);
        return;
      }
      skTrapFocus(skChapterSheet, event);
      return;
    }
    if (!skFilterSheet.hidden) {
      if (event.key === "Escape") {
        event.preventDefault();
        skCloseFilter(true);
        return;
      }
      skTrapFocus(skFilterSheet, event);
      return;
    }
  });

  document.addEventListener("click", function (event) {
    var soon = event.target.closest ? event.target.closest("[data-sk-soon]") : null;
    if (!soon) return;
    event.preventDefault();
    toast(soon.getAttribute("data-sk-msg") || "该控件尚未接入本机播放。");
  });

  $("#skStagePlay").addEventListener("click", function () {
    var chapter = skCurrentChapter();
    var episode = chapter && chapter.episodes ? chapter.episodes[skState.episode] : null;
    var playback = chapter
      ? skEpisodePlaybackState(chapter, episode)
      : { playable: false, reason: "该集缺少 story program" };
    if (!playback.playable) {
      toast(playback.reason + "，暂不可播放。");
      return;
    }
    void skOpenPlayer(chapter, episode, skState.episode, this);
  });

  var skStoryPlay = $(".sk-story-stage .sk-play");
  if (skStoryPlay) {
    skStoryPlay.addEventListener("click", function () {
      var episode = skDetailChar && skDetailChar.storyEpisodes ? skDetailChar.storyEpisodes[skDetailStory] : null;
      var sourceChapter = skDetailChar && skDetailChar.storyChapter;
      var playback = skEpisodePlaybackState(sourceChapter, episode);
      if (!playback.playable) {
        toast(playback.reason + "，暂不可播放。");
        return;
      }
      var asset = episode.chapterAsset || skStoryPlay.dataset.chapter || "";
      // 角色详情的播放入口只拿当前这一集,但续播需要整组单集;
      // 把 storyEpisodes 一并交给播放器,否则自动模式会在第 1 集末尾停住。
      var episodes = skDetailChar && skDetailChar.storyEpisodes ? skDetailChar.storyEpisodes : [episode];
      var chapter = {
        id: asset,
        asset: asset,
        assets: sourceChapter && sourceChapter.assets ? sourceChapter.assets : {},
        parts: sourceChapter && Array.isArray(sourceChapter.parts) ? sourceChapter.parts : [],
        // 大标题是角色名,不是第一章的标题——标题卡跟着下面那行小字走。
        title: (skDetailChar && skDetailChar.name ? skDetailChar.name + " · 角色剧情" : "角色剧情"),
        episodes: episodes
      };
      void skOpenPlayer(chapter, episode, skDetailStory, this);
    });
  }

  /* ---------- 素材下载(同源 /api,B-08) ---------- */
  var SK_DL_GAME = "tskx";
  var SK_DL_STATE_TEXT = { pending: "等待", running: "下载中", done: "已完成", failed: "失败", cancelled: "已取消" };
  var SK_BATCH_KEY = "cg-batch-picks-shining-knight";
  var SK_BATCH_CHAPTER_KEY = "cg-batch-chapters-shining-knight";
  var API_MAX_BODY = 64 * 1024;
  // 脚本一执行就记下批量入口:启动流程会先规范化 hash(顺带清掉 query)。
  var skBatchQueryPending = false;
  try {
    skBatchQueryPending = new URLSearchParams(window.location.search).get("batch") === "1";
  } catch (e) {
    skBatchQueryPending = false;
  }
  // 导入入口同样要在启动流程清掉 query 之前记下;导入不要求本机已有代际。
  var skImportQueryPending = false;
  try {
    skImportQueryPending = new URLSearchParams(window.location.search).get("import") === "1";
  } catch (e) {
    skImportQueryPending = false;
  }
  var skImportDialog = null;
  var skDlPollTimer = null;
  var skDlTasks = [];
  var skDlTaskRefreshSequence = 0;
  var skDlTaskAppliedRefreshSequence = 0;
  // 本页发起的任务：每完成一个就重新合并增量观看清单，完成一个能看一个。
  // 只记录本页发起的，避免别人后台任务完成时打断当前播放。
  var skPendingViewTasks = new Set();
  var skViewPollTimer = null;
  var skViewRefreshTimer = null;
  var skViewRefreshRunning = false;
  var skViewRefreshQueued = false;
  var skTaskUpdateAnnouncementState = {
    initialized: false,
    taskStates: new Map(),
    announcedUpdateTaskIds: new Set(),
    queue: [],
    timer: null,
  };
  var skUpdateDock = null;
  var skBatchPicks = {};
  var skBatchChapterPicks = {};
  var skBatchSource = [];
  var skBatchQuery = "";
  var skBatchMode = "units";
  var skBatchCollapsed = {};
  var skBatchSubmitting = false;
  var skBatchPreparing = false;
  var skBatchSummaryRevision = 0;
  var skBatchLastFocus = null;
  var skTaskLastFocus = null;

  /** 在剧情目录里按章节资源名找标题；活动行会有多个 parts。 */
  function skChapterTitleByAsset(asset) {
    var target = String(asset || "");
    if (!target || typeof SK_STORY === "undefined" || !SK_STORY) return "";
    function scan(list) {
      for (var i = 0; i < (list || []).length; i += 1) {
        var item = list[i];
        if (!item) continue;
        if (Array.isArray(item.chapters) && item.chapters.length) {
          var nested = scan(item.chapters);
          if (nested) return nested;
          continue;
        }
        var parts = Array.isArray(item.parts) && item.parts.length ? item.parts : [item];
        for (var j = 0; j < parts.length; j += 1) {
          var part = parts[j] || {};
          var name = String(part.asset || part.chapterAsset || part.id || "");
          if (name === target) return String(item.title || part.title || target);
        }
      }
      return "";
    }
    return scan(SK_STORY.main) || scan(SK_STORY.event) || scan(SK_STORY.chara);
  }

  /**
   * 从任务范围反解角色与章节。批量任务只用来判断「是否单一目标」，
   * 不在标题里展开整串名字。
   * @param {object} scope - 任务 scope。
   * @returns {{ids: string[], names: string[], story: boolean}} 去重后的目标。
   */
  function skTaskTargets(scope) {
    var directIds = [];
    var dependencyIds = [];
    var chapterNames = [];
    var storyAsset = "";
    var story = false;
    function addId(list, id) {
      var key = String(id || "");
      if (!/^\d+$/u.test(key)) return;
      if (list.indexOf(key) !== -1) return;
      list.push(key);
    }
    function addName(list, name) {
      var text = String(name || "").trim();
      if (text && list.indexOf(text) === -1) list.push(text);
    }
    var kinds = Array.isArray(scope.kinds) ? scope.kinds : [];
    if (kinds.indexOf("story") !== -1) story = true;
    (Array.isArray(scope.groups) ? scope.groups : []).forEach(function (raw) {
      var group = String(raw || "");
      var sprite = /^(?:ch|sd|st)_(\d+)$/u.exec(group);
      if (sprite) {
        addId(dependencyIds, sprite[1]);
        return;
      }
      if (/^\d{7}$/u.test(group)) {
        addId(directIds, group);
        return;
      }
      var title = skChapterTitleByAsset(group);
      if (title) {
        story = true;
        addName(chapterNames, title);
        if (!storyAsset) storyAsset = group;
      }
    });
    (Array.isArray(scope.prefixes) ? scope.prefixes : []).forEach(function (raw) {
      var match = String(raw || "").match(/(?:^|\/)(\d{7})(?:\/|$)/u);
      if (match) addId(directIds, match[1]);
    });
    // 剧情任务里的 ch_/sd_/st_ 组是章节引用的立绘依赖，不是下载目标。
    // 只有没有直接资源名时，才用它们判断单个角色；批量任务仍会得到多个 id。
    var ids = directIds.length ? directIds : (story ? [] : dependencyIds);
    var names = [];
    ids.forEach(function (id) {
      var char = typeof SK_BY_ID !== "undefined" && SK_BY_ID ? SK_BY_ID[id] : null;
      if (char && char.name) addName(names, char.name);
    });
    chapterNames.forEach(function (name) { addName(names, name); });
    return { ids: ids, names: names, story: story, storyAsset: storyAsset };
  }

  function skDownloadLabel(task) {
    var scope = task.scope || {};
    if (scope.action === "update") {
      if (scope.update_mode === "full") return "资源更新 · 完整资源";
      if (scope.update_mode === "light") return "资源更新 · 基础资料";
      return "资源更新";
    }
    if (scope.action === "refresh_index") {
      return "官方清单检查";
    }
    var kinds = scope.kinds || [];
    // 剧情任务也会带 voice 类别，标题仍应以剧情为主。
    var kindText = kinds.indexOf("story") >= 0 ? "剧情"
      : kinds.indexOf("anim") >= 0 ? "动画"
        : kinds.indexOf("cutin") >= 0 ? "演出"
          : kinds.indexOf("chara") >= 0 ? "立绘"
            : kinds.indexOf("voice") >= 0 ? "语音" : (kinds.join("/") || "素材");
    var targets = skTaskTargets(scope);
    // 只有单一目标的单独下载才带角色/章节名；批量任务只显示资源类型。
    if (targets.ids.length === 1 && targets.names.length) {
      return kindText + " · " + targets.names[0];
    }
    if (targets.ids.length === 0 && targets.names.length === 1) {
      return kindText + " · " + targets.names[0];
    }
    return kindText;
  }

  /**
   * 完成后的跳转目标；只有单一角色/章节任务给入口。
   * @param {object} task - 任务快照。
   * @returns {{href: string, label: string}|null} 跳转地址与文案。
   */
  function skTaskJump(task) {
    if (!task || task.state !== "done") return null;
    var targets = skTaskTargets(task.scope || {});
    if (targets.ids.length !== 1) {
      if (targets.ids.length === 0 && targets.names.length === 1 && targets.story) {
        var search = targets.storyAsset || targets.names[0];
        return { href: "#/story?storySearch=" + encodeURIComponent(search), label: "查看剧情" };
      }
      return null;
    }
    var id = targets.ids[0];
    var kinds = task.scope && Array.isArray(task.scope.kinds) ? task.scope.kinds : [];
    var story = kinds.indexOf("story") !== -1 || targets.story;
    return {
      href: "#/characters/" + encodeURIComponent(id) + (story ? "/story" : ""),
      label: story ? "查看剧情" : "查看角色"
    };
  }

  function skActiveTaskCount(tasks) {
    return (tasks || skDlTasks).filter(function (task) {
      return task.state === "pending" || task.state === "running";
    }).length;
  }

  function skUpdateTaskBadge(tasks) {
    var badge = $("#skTaskCount");
    var active = skActiveTaskCount(tasks);
    badge.textContent = String(active);
    badge.hidden = active === 0;
  }

  function skAnnounceTaskUpdateCompletions(tasks) {
    var state = skTaskUpdateAnnouncementState;
    tasks = (tasks || []).filter(function (task) {
      return task && task.game === SK_DL_GAME;
    });
    if (!state.initialized) {
      tasks.forEach(function (task) {
        if (task.id === undefined || task.id === null || !String(task.id).trim()) return;
        state.taskStates.set(String(task.id), task.state);
      });
      state.initialized = true;
      return;
    }

    var messages = [];
    tasks.forEach(function (task) {
      if (task.id === undefined || task.id === null || !String(task.id).trim()) return;
      var id = String(task.id);
      var previousState = state.taskStates.get(id);
      var wasTracked = state.taskStates.has(id);
      if (wasTracked && previousState !== "done" && task.state === "done"
        && !state.announcedUpdateTaskIds.has(id)) {
        var summary = skTaskUpdateSummary(task);
        if (summary) {
          state.announcedUpdateTaskIds.add(id);
          messages.push(skDownloadLabel(task) + "已完成。本次更新：" + summary);
        }
      }
      state.taskStates.set(id, task.state);
    });
    if (!messages.length) return;

    state.queue.push.apply(state.queue, messages);
    if (state.timer !== null) return;
    var scheduleNext = function (delay) {
      state.timer = window.setTimeout(function () {
        state.timer = null;
        var region = $("#skTaskAnnouncement");
        if (!region) {
          state.queue.length = 0;
          return;
        }
        if (!state.queue.length) {
          region.textContent = "";
          return;
        }
        var message = state.queue.shift();
        region.textContent = "";
        state.timer = window.setTimeout(function () {
          state.timer = null;
          region.textContent = message;
          scheduleNext(1500);
        }, 50);
      }, delay);
    };
    scheduleNext(0);
  }

  function skRefreshTasks() {
    if (!skIsLocal) return Promise.resolve();
    var refreshSequence = ++skDlTaskRefreshSequence;
    return listTasks().then(function (tasks) {
      if (refreshSequence < skDlTaskAppliedRefreshSequence) return;
      skDlTaskAppliedRefreshSequence = refreshSequence;
      var gameTasks = (tasks || []).filter(function (task) {
        return task && task.game === SK_DL_GAME;
      });
      skAnnounceTaskUpdateCompletions(gameTasks);
      skCheckViewReload(gameTasks);
      skDlTasks = gameTasks;
      skUpdateTaskBadge(gameTasks);
      if (skUpdateDock) skUpdateDock.setTasks(gameTasks);
      if ($("#skTaskSheet") && !$("#skTaskSheet").hidden) skRenderTasks(gameTasks);
    }).catch(function () { /* 服务不可达:保持现状,下轮轮询再试 */ });
  }

  /**
   * 每完成一个本页任务就软刷新一次观看层。
   *
   * 按需下载只写 `derived/view/overlay.json`，不改基础索引；重读这份清单再
   * 重建角色与目录即可让新素材立即可播。不再等整批任务结束，也不再整页重载。
   * @param {object[]} tasks - 当前游戏任务快照。
   * @returns {void}
   */
  function skCheckViewReload(tasks) {
    if (!skPendingViewTasks.size) return;
    var byId = Object.create(null);
    (tasks || []).forEach(function (task) {
      if (task && task.id !== undefined && task.id !== null) byId[String(task.id)] = task;
    });
    var doneAny = false;
    Array.from(skPendingViewTasks).forEach(function (id) {
      var task = byId[id];
      if (!task) return;
      var state = String(task.state || "");
      if (state === "pending" || state === "running") return;
      skPendingViewTasks.delete(id);
      if (state === "done") doneAny = true;
    });
    if (!skPendingViewTasks.size) skStopViewPoll();
    if (doneAny) skScheduleViewRefresh(400);
  }

  /**
   * 任务是不是「另一个任务先发布了同一代际」导致的失败。
   *
   * 采集任务的版本号在下载前就算好，两个任务同时跑会撞号，后发布的那个报
   * 「版本化索引已存在且内容不同」。这不是数据损坏，重发一次就会拿到下一个编号。
   * @param {object} task - 任务快照。
   * @returns {boolean} 是代际撞号失败时返回 true。
   */
  function skIsGenerationConflict(task) {
    return Boolean(task) && task.state === "failed" && isGenerationConflictError(task.error);
  }

  /**
   * 下载清单里的 SHA-256 与官方 CDN 当前内容不一致。
   *
   * 官方换了资源包但本地清单还是旧版时会出现;这不是库损坏,刷新清单后
   * 重新下载即可,直接把长串哈希报错丢给用户没有可操作性。
   * @param {object} task - 任务快照。
   * @returns {boolean} 是哈希过期失败时返回 true。
   */
  function skIsBundleHashMismatch(task) {
    return Boolean(task) && task.state === "failed" && /SHA-256 不符/u.test(String(task.error || ""));
  }

  /**
   * POST 一个游戏更新动作（apply / refresh-manifest）。
   *
   * 更新任务与采集任务走不同入口：更新范围由服务端按 update_mode 重建，
   * 不能把 scope 当普通采集重发。
   * @param {string} game - 游戏 id。
   * @param {string} action - apply 或 refresh-manifest。
   * @param {object} payload - 请求体。
   * @returns {Promise<object|null>} 响应 JSON；空正文返回 null。
   */
  function skPostUpdateAction(game, action, payload) {
    if (!skIsLocal) return Promise.reject(new Error("远程设备只读观看"));
    return fetch("/api/update/games/" + encodeURIComponent(game) + "/" + action, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
      credentials: "same-origin",
    }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (body) {
          var reason = String(body || "").trim().split("\n")[0].replace(/^\d{3}\s+/, "");
          throw new Error(reason || "HTTP " + response.status);
        });
      }
      return response.json().catch(function () { return null; });
    });
  }

  /**
   * 用同一个范围重发任务。
   * @param {object} task - 失败的任务快照（含 scope）。
   * @returns {void}
   */
  function skRetryTask(task) {
    if (!skIsLocal) return;
    var scope = Object.assign({ game: task.game }, task.scope || {});
    var game = task.game || SK_DL_GAME;

    if (scope.action === "update") {
      var mode = scope.update_mode === "full" ? "full"
        : scope.update_mode === "light" ? "light" : "";
      if (!mode) {
        toast("任务缺少更新范围，无法重试");
        return;
      }
      skPostUpdateAction(game, "apply", { confirm: game, mode: mode }).then(function () {
        var modeLabel = mode === "full" ? "完整资源" : "基础资料";
        toast("已按" + modeLabel + "重新发起更新");
        if (skUpdateDock) skUpdateDock.refresh();
        skRefreshTasks();
      }).catch(function (error) {
        toast(error && error.message ? error.message : "重试失败");
      });
      return;
    }

    if (scope.action === "refresh_index") {
      skPostUpdateAction(game, "refresh-manifest", { confirm: game }).then(function () {
        toast("已重新检查官方清单");
        if (skUpdateDock) skUpdateDock.refresh();
        skRefreshTasks();
      }).catch(function (error) {
        toast(error && error.message ? error.message : "重试失败");
      });
      return;
    }

    var payload;
    try {
      delete scope.action;
      payload = buildDownloadPayload(scope);
    } catch (error) {
      toast(error && error.message ? error.message : "重试失败");
      return;
    }
    startTask(payload).then(function () {
      toast("已重新发起下载");
      skRefreshTasks();
    }).catch(function (error) {
      toast(error && error.message ? error.message : "重试失败");
    });
  }

  function skTaskUpdateSummary(task) {
    if (!task || typeof task !== "object" || Array.isArray(task)
      || task.game !== SK_DL_GAME || task.state !== "done"
      || !task.scope || typeof task.scope !== "object" || Array.isArray(task.scope)
      || task.scope.action !== "update"
      || !task.progress || typeof task.progress !== "object" || Array.isArray(task.progress)
      || typeof task.progress.message !== "string") return null;
    var message = task.progress.message.trim();
    var prefix = "本次更新：";
    if (!message.startsWith(prefix)) return null;
    return message.slice(prefix.length).trim();
  }

  function skTaskParseTime(value) {
    if (typeof value !== "string" || !value) return null;
    var date = new Date(value);
    return Number.isFinite(date.getTime()) ? date : null;
  }

  function skTaskStampText(value) {
    var date = skTaskParseTime(value);
    if (!date) return "";
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).format(date);
  }

  function skTaskDurationText(startValue, endValue, nowValue) {
    var start = skTaskParseTime(startValue);
    var end = endValue ? skTaskParseTime(endValue) : new Date(
      typeof nowValue === "number" && Number.isFinite(nowValue) ? nowValue : Date.now()
    );
    if (!start || !end) return "";
    var seconds = Math.max(0, Math.round((end.getTime() - start.getTime()) / 1000));
    if (seconds < 60) return skLocaleNumber(seconds) + " 秒";
    var minutes = Math.floor(seconds / 60);
    if (minutes < 60) return skLocaleNumber(minutes) + " 分 " + skLocaleNumber(seconds % 60) + " 秒";
    var hours = Math.floor(minutes / 60);
    return skLocaleNumber(hours) + " 小时 " + skLocaleNumber(minutes % 60) + " 分";
  }

  function skTaskTimeText(task, nowValue) {
    task = task || {};
    var started = skTaskStampText(task.started_at);
    if (task.state === "pending") return started ? "创建 " + started : "刚创建";
    if (task.state === "running") {
      var running = skTaskDurationText(task.started_at, null, nowValue);
      return (started ? "创建 " + started : "刚创建") + (running ? " · 已耗时 " + running : "");
    }
    var ended = skTaskStampText(task.ended_at);
    var duration = task.ended_at ? skTaskDurationText(task.started_at, task.ended_at) : "";
    var closed = task.state === "done" ? "完成" : "结束";
    return (started ? "创建 " + started : "创建时间未知") + (ended ? " → " + closed + " " + ended : "")
      + (duration ? " · 用时 " + duration : "");
  }

  function skTaskProgressPercent(progress) {
    if (!progress || typeof progress !== "object" || Array.isArray(progress)) return null;
    var percent = progress.percent;
    if (typeof percent === "number" && Number.isFinite(percent)) {
      return Math.round(Math.max(0, Math.min(100, percent)));
    }
    var done = progress.done;
    var total = progress.total;
    if (typeof done !== "number" || typeof total !== "number"
      || !Number.isFinite(done) || !Number.isFinite(total) || total <= 0) return null;
    return Math.round(Math.max(0, Math.min(100, done / total * 100)));
  }

  function skTaskProgressText(progress) {
    if (!progress || typeof progress !== "object" || Array.isArray(progress)) return "等待进度";
    var details = [];
    var bytesDone = progress.bytesDone;
    var bytesTotal = progress.bytesTotal;
    if (typeof bytesDone === "number" && Number.isFinite(bytesDone) && bytesDone >= 0) {
      var megabyteFormat = { minimumFractionDigits: 1, maximumFractionDigits: 1 };
      details.push("已下载 " + skLocaleNumber(bytesDone / 1048576, megabyteFormat) + " MB"
        + (typeof bytesTotal === "number" && Number.isFinite(bytesTotal) && bytesTotal > 0
          ? " / " + skLocaleNumber(bytesTotal / 1048576, megabyteFormat) + " MB"
          : ""));
    }
    var done = progress.done;
    var total = progress.total;
    if (typeof done === "number" && Number.isFinite(done) && done >= 0
      && typeof total === "number" && Number.isFinite(total) && total > 0) {
      details.push(skLocaleNumber(done) + " / " + skLocaleNumber(total) + " 条");
    }
    return details.join(" · ") || "等待进度";
  }

  function skTaskRangeText(task) {
    var scope = task && task.scope && typeof task.scope === "object" && !Array.isArray(task.scope)
      ? task.scope : {};
    // 普通下载的范围已经由标题里的角色/章节名或资源类型表达,不再列原始组名。
    if (scope.action === "update") {
      return "范围 " + (scope.update_mode === "light" ? "基础资料" : "完整资源");
    }
    if (scope.action === "refresh_index") return "范围 官方清单";
    return "";
  }

  function skRenderTasks(tasks) {
    var body = $("#skTaskSheetBody");
    var active = document.activeElement;
    var restoreTask = body.contains(active) ? (active.getAttribute("data-sk-task") || "") : "";
    var restoreAction = restoreTask ? (active.getAttribute("data-sk-action") || "") : "";
    var scrollTop = skTaskListScrollTop;
    tasks = (tasks || []).filter(function (task) {
      return task && task.game === SK_DL_GAME;
    });
    body.textContent = "";
    if (!tasks.length) {
      var empty = document.createElement("p");
      empty.className = "sk-hint";
      empty.textContent = "还没有下载任务。用章节行的下载按钮、角色详情的下载区或批量下载起任务。";
      body.appendChild(empty);
      skTaskListScrollTop = 0;
      body.scrollTop = 0;
      return;
    }
    tasks.slice().reverse().forEach(function (task) {
      var row = document.createElement("div");
      row.className = "sk-task-row is-" + task.state;
      var head = document.createElement("div");
      head.className = "sk-task-head";
      var label = document.createElement("span");
      label.className = "sk-task-label";
      label.textContent = skDownloadLabel(task);
      head.appendChild(label);
      var state = document.createElement("span");
      state.className = "sk-task-state";
      state.textContent = SK_DL_STATE_TEXT[task.state] || task.state;
      head.appendChild(state);
      row.appendChild(head);
      var time = document.createElement("div");
      time.className = "sk-task-time";
      time.textContent = skTaskTimeText(task);
      row.appendChild(time);

      var summaryText = task.progress ? skTaskUpdateSummary(task) : null;
      var pct = skTaskProgressPercent(task.progress);
      var line = document.createElement("div");
      line.className = "sk-task-progress";
      var progress = document.createElement("progress");
      progress.className = "sk-task-bar";
      progress.max = 100;
      progress.value = pct === null ? 0 : pct;
      progress.setAttribute("aria-hidden", "true");
      line.appendChild(progress);
      var percent = document.createElement("span");
      percent.className = "sk-task-pct";
      percent.textContent = pct === null ? "—" : skLocaleNumber(pct) + "%";
      line.appendChild(percent);
      row.appendChild(line);

      var meta = document.createElement("div");
      meta.className = "sk-task-meta";
      var count = document.createElement("span");
      count.className = "sk-task-count";
      count.textContent = skTaskProgressText(task.progress);
      meta.appendChild(count);
      var range = skTaskRangeText(task);
      if (range) {
        var scope = document.createElement("span");
        scope.className = "sk-task-scope";
        scope.textContent = range;
        meta.appendChild(scope);
      }
      if (task.progress && summaryText === null) {
        var message = document.createElement("span");
        message.className = "sk-task-msg";
        message.textContent = task.progress.message || "";
        meta.appendChild(message);
      }
      row.appendChild(meta);

      if (summaryText) {
        var summary = document.createElement("div");
        summary.className = "sk-task-summary";
        summary.setAttribute("role", "group");
        summary.setAttribute("aria-label", "本次更新摘要");
        var summaryTitle = document.createElement("strong");
        summaryTitle.className = "sk-task-summary-title";
        summaryTitle.textContent = "本次更新";
        summary.appendChild(summaryTitle);
        summaryText.split(/\r\n?|\n/u).forEach(function (text) {
          if (!text.trim()) return;
          var summaryLine = document.createElement("div");
          summaryLine.className = "sk-task-summary-line";
          summaryLine.textContent = text;
          summary.appendChild(summaryLine);
        });
        if (summary.childElementCount > 1) row.appendChild(summary);
      }
      var actions = document.createElement("div");
      actions.className = "sk-task-actions";
      var isUpdate = Boolean(task.scope) && task.scope.action === "update";
      var isRefresh = Boolean(task.scope) && task.scope.action === "refresh_index";
      if (task.error) {
        var conflict = skIsGenerationConflict(task);
        var staleHash = skIsBundleHashMismatch(task);
        var err = document.createElement("p");
        err.className = "sk-task-error";
        err.textContent = staleHash
          ? "官方资源包已更新，本地下载清单里的校验值过期：先检查官方更新刷新清单，再重试下载。"
          : (conflict
            ? "另一个下载任务正在写这批数据，本次没有入库：等它结束后重试即可。"
            : task.error);
        row.appendChild(err);
        if (staleHash) {
          var refresh = document.createElement("button");
          refresh.type = "button";
          refresh.className = "sk-task-cancel";
          refresh.textContent = "检查官方更新";
          refresh.addEventListener("click", function () { skCheckOfficialUpdate(); });
          actions.appendChild(refresh);
        }
        if (isUpdate || conflict || isRefresh) {
          var retry = document.createElement("button");
          retry.type = "button";
          retry.className = "sk-task-cancel";
          retry.setAttribute("data-sk-task", String(task.id));
          retry.setAttribute("data-sk-action", "retry");
          retry.textContent = "重新下载";
          if (isUpdate) retry.textContent = "重试更新";
          else if (isRefresh) retry.textContent = "重新检查清单";
          retry.addEventListener("click", function () { skRetryTask(task); });
          actions.appendChild(retry);
        }
      }
      if (task.state === "pending" || task.state === "running") {
        var cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "sk-task-cancel";
        cancel.setAttribute("data-sk-task", String(task.id));
        cancel.setAttribute("data-sk-action", "cancel");
        cancel.textContent = "取消";
        cancel.addEventListener("click", function () {
          cancelTask(task.id).then(function () { return skRefreshTasks(); })
            .catch(function (error) { toast(error && error.message ? error.message : "取消失败"); });
        });
        actions.appendChild(cancel);
      }
      // 单个角色/章节的任务完成后给一个直接入口；批量任务没有单一目标，不显示。
      var jump = skTaskJump(task);
      if (jump) {
        var open = document.createElement("button");
        open.type = "button";
        open.className = "sk-task-cancel";
        open.setAttribute("data-sk-task", String(task.id));
        open.setAttribute("data-sk-action", "jump");
        open.textContent = jump.label;
        open.addEventListener("click", function () {
          skCloseTaskSheet(false);
          window.location.hash = jump.href;
        });
        actions.appendChild(open);
      }
      if (actions.childElementCount) row.appendChild(actions);
      body.appendChild(row);
    });
    if (restoreTask) {
      var buttons = body.querySelectorAll("[data-sk-task]");
      for (var i = 0; i < buttons.length; i += 1) {
        if (buttons[i].getAttribute("data-sk-task") === restoreTask
          && buttons[i].getAttribute("data-sk-action") === restoreAction) {
          if (!buttons[i].disabled) buttons[i].focus({ preventScroll: true });
          break;
        }
      }
    }
    body.scrollTop = scrollTop;
  }

  function skOpenTaskSheet() {
    if (!skIsLocal) return;
    var sheet = $("#skTaskSheet");
    if (sheet.hidden === false) return;
    skTaskLastFocus = document.activeElement;
    sheet.hidden = false;
    $("#skTaskScrim").hidden = false;
    skSetTaskSettingsHint("");
    skLoadSettings().then(skFillTaskSettings).catch(function (error) {
      skSetTaskSettingsHint("读取设置失败：" + (error && error.message ? error.message : "服务不可达")
        + "。重新打开任务面板重试。", "error");
    });
    skRefreshTasks();
    if (!skDlPollTimer) {
      skDlPollTimer = window.setInterval(skRefreshTasks, 2000);
    }
    window.setTimeout(function () { $("#skTaskClose").focus(); }, 30);
  }

  function skCloseTaskSheet(restoreFocus) {
    var sheet = $("#skTaskSheet");
    if (sheet.hidden) return;
    var target = skTaskLastFocus;
    sheet.hidden = true;
    $("#skTaskScrim").hidden = true;
    skTaskLastFocus = null;
    if (skDlPollTimer) {
      window.clearInterval(skDlPollTimer);
      skDlPollTimer = null;
    }
    lockBody(!skFilterSheet.hidden || !skChapterSheet.hidden || !$("#skBatchSheet").hidden);
    if (restoreFocus && target && target.focus) target.focus({ preventScroll: true });
  }

  /**
   * 起一个下载任务;成功后默认直接打开任务面板,失败保留 toast。
   * @param {object} payload - buildDownloadPayload 的产出。
   * @param {string} label - 失败时附加在 toast 里的范围说明。
   * @param {{openTasks?: boolean, rejectOnError?: boolean}} [opts] - `openTasks: false` 时只提交;
   *   `rejectOnError: true` 时把失败交给调用方处理(批量串行用)。
   * @returns {Promise<string|undefined>} `rejectOnError` 时返回任务 id,其它调用只表示提交结束。
   */
  function skStartDownload(payload, label, opts) {
    if (!skIsLocal) return Promise.resolve();
    var openTasks = !opts || opts.openTasks !== false;
    // 按需下载只写增量观看清单；官方清单检查与更新任务仍走完整代际发布。
    if (payload && typeof payload === "object" && !Array.isArray(payload) && !payload.action) {
      payload = Object.assign({}, payload, { overlay: true });
    }
    return startTask(payload).then(function (taskId) {
      if (taskId !== undefined && taskId !== null) {
        skPendingViewTasks.add(String(taskId));
        skStartViewPoll();
      }
      skRefreshTasks();
      if (openTasks) skOpenTaskSheet();
      return opts && opts.rejectOnError ? taskId : undefined;
    }).catch(function (error) {
      if (opts && opts.rejectOnError) throw error;
      toast((error && error.message ? error.message : "起任务失败") + " · " + label);
    });
  }

  function skCheckOfficialUpdate() {
    skStartDownload(refreshIndexPayload(SK_DL_GAME), "官方清单检查");
  }

  function skDownloadChapter(chapter) {
    var parts = Array.isArray(chapter.parts) && chapter.parts.length
      ? chapter.parts.map(function (part) {
        return { asset: String(part && (part.asset || part.chapterAsset) || ""), assets: part && part.assets ? part.assets : {} };
      }).filter(function (part) { return /^\w+$/.test(part.asset); })
      : [{ asset: String(chapter.asset || chapter.id || ""), assets: chapter.assets || {} }];
    parts = parts.filter(function (part) { return Boolean(part.asset); });
    if (!parts.length) {
      toast("该章节没有可下载的资源名。");
      return;
    }
    if (skChapterDownloadState(chapter) === "ready") {
      toast("该章已下载，无需重复下载。");
      return;
    }
    var payload = parts.length > 1
      ? chaptersStoryPayload(SK_DL_GAME, parts)
      : chapterStoryPayload(SK_DL_GAME, parts[0].asset, parts[0].assets);
    skStartDownload(payload, "剧情 · " + (chapter.title || parts[0].asset));
  }

  function skEpisodeChapterAsset(chapter, episode) {
    return String(episode && episode.chapterAsset || chapter && (chapter.asset || chapter.chapterAsset || chapter.id) || "");
  }

  function skLoadEpisodeProgram(asset) {
    var key = String(asset || "");
    if (!/^\w+$/u.test(key)) return Promise.reject(new Error("章节资源名不合法"));
    if (!SK_EPISODE_PROGRAMS.has(key)) {
      var pending = loadStory(SK_INDEX, SK_ASSET_BASE, { chapter: key }).then(function (program) {
        if (!program) throw new Error("这一章还没有编译好的剧本程序");
        return program;
      }).catch(function (error) {
        SK_EPISODE_PROGRAMS.delete(key);
        throw error;
      });
      SK_EPISODE_PROGRAMS.set(key, pending);
    }
    return SK_EPISODE_PROGRAMS.get(key);
  }

  /** 角色详情的集列表按话数排序过，下载时换回章节原始下标。 */
  function skChapterEpisodeIndex(chapter, episode) {
    var list = chapter && Array.isArray(chapter.episodes) ? chapter.episodes : [];
    var scenarioNo = String(episode && episode.scenarioNo || "");
    var label = String(episode && episode.label || "");
    for (var index = 0; index < list.length; index += 1) {
      var row = list[index] || {};
      if (String(row.scenarioNo || "") === scenarioNo && String(row.label || "") === label) return index;
    }
    return -1;
  }

  /** 为所选集读取整章程序,但只保留该集引用的场景与语音组。 */
  function skEpisodeStoryItems(chapter, indexes) {
    var episodes = chapter && Array.isArray(chapter.episodes) ? chapter.episodes : [];
    if (!episodes.length) return Promise.reject(new Error("集列表为空"));
    var selected = Array.isArray(indexes) ? indexes.slice() : [indexes];
    var grouped = [];
    var byAsset = Object.create(null);
    selected.forEach(function (index) {
      if (!Number.isInteger(index) || index < 0 || index >= episodes.length) return;
      var episode = episodes[index];
      var asset = skEpisodeChapterAsset(chapter, episode);
      if (!/^\w+$/u.test(asset)) return;
      var group = byAsset[asset];
      if (!group) {
        group = { asset: asset, selected: [] };
        byAsset[asset] = group;
        grouped.push(group);
      }
      if (group.selected.indexOf(index) === -1) group.selected.push(index);
    });
    if (!grouped.length) return Promise.reject(new Error("没有选中可下载的单集"));

    return Promise.all(grouped.map(function (group) {
      var scopedEpisodes = [];
      var localIndexes = [];
      episodes.forEach(function (episode, index) {
        if (skEpisodeChapterAsset(chapter, episode) !== group.asset) return;
        if (group.selected.indexOf(index) !== -1) localIndexes.push(scopedEpisodes.length);
        scopedEpisodes.push(episode);
      });
      var part = Array.isArray(chapter.parts)
        ? chapter.parts.find(function (item) { return String(item && (item.asset || item.chapterAsset) || "") === group.asset; })
        : null;
      var shared = part && part.assets ? part.assets
        : (group.asset === String(chapter.asset || chapter.chapterAsset || "") ? chapter.assets : {});
      return skLoadEpisodeProgram(group.asset).then(function (program) {
        return {
          asset: group.asset,
          assets: episodeAssetGroups(program, scopedEpisodes, localIndexes, shared || {})
        };
      });
    }));
  }

  function skStoryAssetsFromItems(items) {
    var assets = {};
    (items || []).forEach(function (item) {
      var groups = item && item.assets ? item.assets : {};
      Object.keys(groups).forEach(function (kind) {
        if (!Array.isArray(assets[kind])) assets[kind] = [];
        (Array.isArray(groups[kind]) ? groups[kind] : []).forEach(function (name) {
          if (assets[kind].indexOf(name) === -1) assets[kind].push(name);
        });
      });
    });
    return assets;
  }

  /**
   * 角色剧情的整章下载。R18 话与普通话共用同一个章节包，但可以按所选 R18 集
   * 裁剪随附的场景与语音素材；整章入口仍带齐全部素材与剧情语音。
   * @param {"story"|"r18"} kind - 下载入口。
   * @returns {Promise<void>} 任务提交完成。
   */
  function skDownloadCharacterStory(kind) {
    var char = skDetailChar;
    var chapter = char && char.storyChapter;
    var asset = chapter && (chapter.chapterAsset || chapter.asset || chapter.id);
    if (!char || !chapter || !asset) {
      toast("该角色没有剧情章节可下载。");
      return Promise.resolve();
    }
    if (kind !== "r18") {
      return Promise.resolve(skStartDownload(
        charaStoryPayload(SK_DL_GAME, asset, chapter.assets),
        "剧情整章 · " + char.name
      ));
    }
    if (!skCharHasR18(char)) {
      toast("该角色没有 R18 话。");
      return Promise.resolve();
    }
    var indexes = [];
    (Array.isArray(char.storyEpisodes) ? char.storyEpisodes : []).forEach(function (episode) {
      if (!episode || episode.r18 !== true) return;
      var chapterIndex = skChapterEpisodeIndex(chapter, episode);
      if (chapterIndex >= 0 && indexes.indexOf(chapterIndex) === -1) indexes.push(chapterIndex);
    });
    if (!indexes.length) {
      toast("该角色没有可下载的 R18 话。");
      return Promise.resolve();
    }
    return skEpisodeStoryItems(chapter, indexes).then(function (items) {
      var payload = charaStoryPayload(SK_DL_GAME, asset, skStoryAssetsFromItems(items));
      return skStartDownload(payload, "仅 R18 · " + char.name);
    }).catch(function () {
      toast("章节程序尚未就绪，R18 与整章共用章节包，已改为下载整章。");
      return skStartDownload(
        charaStoryPayload(SK_DL_GAME, asset, chapter.assets),
        "剧情整章 · " + char.name
      );
    });
  }

  /** 该角色是否有 R18 话(决定批量/详情里的 R18 入口是否可用)。 */
  function skCharHasR18(char) {
    return Boolean(char && Array.isArray(char.storyEpisodes) &&
      char.storyEpisodes.some(function (episode) { return episode && episode.r18 === true; }));
  }

  function skCharHasAnimation(char) {
    var gallery = char && char.gallery;
    return Boolean(gallery && (gallery.bc || gallery.ex || (Array.isArray(gallery.tf) && gallery.tf.length) || gallery.transform));
  }

  function skHasAvailableAnimation(char) {
    var availability = skAvailabilityUnit(char);
    return Boolean(availability && (availability.cutin === true || availability.anim === true));
  }

  function skBatchChapterCanPick(chapter) {
    // 章节脚本随 metadata seed 一起入库，素材未下载时 playable 全为 false；
    // 批量勾选只认章节 asset 与条目，单章下载本身不要求 playable。
    var asset = skBatchChapterAsset(chapter);
    return Boolean(asset && /^\w+$/u.test(asset) && Array.isArray(chapter && chapter.episodes) &&
      chapter.episodes.some(function (episode) { return Boolean(episode); }));
  }

  function skBatchCanPick(char, kind) {
    if (!char || (typeof skIsRosterEligible === "function" && !skIsRosterEligible(char))) return false;
    var state;
    if (kind === "sprites") {
      return skHasDownloadableSpriteGroup(char) && skUnitResourceState(char, "portrait") !== "ready";
    }
    if (kind === "voice") {
      state = skUnitResourceState(char, "voice");
      var availability = typeof SK_AVAILABILITY === "undefined" ? null : SK_AVAILABILITY;
      var availabilityUnit = availability && availability.units && availability.units[String(char.id)];
      var hasAvailableVoice = Boolean(availabilityUnit && availabilityUnit.voice === true);
      var hasVoiceTracks = Array.isArray(char.voiceTracks) && char.voiceTracks.length > 0;
      return (hasVoiceTracks || hasAvailableVoice) && state !== "ready" && (state !== "none" || hasAvailableVoice);
    }
    if (kind === "animation") {
      state = skUnitResourceState(char, "animation");
      return state !== "ready" && state !== "none";
    }
    if (kind === "story" || kind === "r18") {
      state = skUnitResourceState(char, "story");
      var episodes = Array.isArray(char.storyEpisodes) ? char.storyEpisodes : [];
      var hasEpisodes = episodes.some(function (episode) {
        return episode && (kind !== "r18" || episode.r18 === true);
      });
      var availability = skAvailabilityUnit(char);
      var chapterOnly = kind === "story" && availability && availability.story === true && episodes.length === 0;
      var asset = char.storyChapter && (char.storyChapter.chapterAsset || char.storyChapter.asset || char.storyChapter.id);
      return Boolean((hasEpisodes || chapterOnly) && /^\w+$/u.test(String(asset || "")) && state !== "ready" && state !== "none");
    }
    return false;
  }

  function skNormalizeBatchPick(char, source) {
    if (!char || (typeof skIsRosterEligible === "function" && !skIsRosterEligible(char))) {
      return { voice: false, sprites: false, animation: false, story: false, r18: false };
    }
    var pick = normalizeBatchPick(source, skCharHasR18(char));
    ["voice", "sprites", "animation", "story", "r18"].forEach(function (kind) {
      if (pick[kind] && !skBatchCanPick(char, kind)) pick[kind] = false;
    });
    if ((pick.story || pick.r18) && !skBatchCanPick(char, "sprites")) pick.sprites = false;
    // 先勾演出或语音时,归一化结果里的 sprites=false 只是「本次没选」,不是
    // 用户显式跳过;之后勾整章或 R18 必须重新按可下载性决定是否连带立绘。
    if ((pick.story || pick.r18) && skBatchCanPick(char, "sprites")) pick.sprites = true;
    return pick;
  }

  function skBatchPickList() {
    var rows = [];
    skBatchSource.forEach(function (char) {
      if (typeof skIsRosterEligible === "function" && !skIsRosterEligible(char)) return;
      var pick = normalizeBatchPick(skBatchPicks[char.id], skCharHasR18(char));
      ["voice", "sprites", "animation", "story", "r18"].forEach(function (kind) {
        if (pick[kind] && !skBatchCanPick(char, kind)) pick[kind] = false;
      });
      if (!(pick.voice || pick.sprites || pick.animation || pick.story || pick.r18)) return;
      var row = {
        id: char.id,
        voice: Boolean(pick.voice),
        sprites: false,
        animation: Boolean(pick.animation),
        story: Boolean(pick.story),
        r18: Boolean(pick.r18),
        assets: char.storyChapter && char.storyChapter.assets ? char.storyChapter.assets : {},
      };
      if (skBatchCanPick(char, "sprites")) row.sprites = Boolean(pick.sprites);
      rows.push(row);
    });
    return rows;
  }

  /** 当前搜索词下可见的单位;全选只作用于这些结果。 */
  function skBatchVisibleChars() {
    var q = skBatchQuery.trim().toLowerCase();
    return skBatchSource.filter(function (char) {
      if (typeof skIsRosterEligible === "function" && !skIsRosterEligible(char)) return false;
      if (!q) return true;
      var hay = (char.id + " " + char.name + " " + char.fullName + " " + char.unitName).toLowerCase();
      return hay.indexOf(q) !== -1;
    });
  }

  function skBatchChapterAsset(chapter) {
    // 合并后的活动行跨多个 chapterAsset，批量弹层按单章提交会漏包；整类下载走目录里的下载按钮。
    if (Array.isArray(chapter && chapter.parts) && chapter.parts.length > 1) return "";
    return String(chapter && (chapter.asset || chapter.id) || "");
  }

  function skBatchChapterGroups() {
    var groups = [];
    (SK_STORY.main || []).forEach(function (part, index) {
      if (part && Array.isArray(part.chapters) && part.chapters.length) {
        groups.push({ id: "main-" + String(part.id || index), label: part.label || ("主线第 " + (index + 1) + " 部"), chapters: part.chapters });
      }
    });
    if (Array.isArray(SK_STORY.event) && SK_STORY.event.length) {
      groups.push({ id: "event", label: "活动剧情", chapters: SK_STORY.event });
    }
    return groups;
  }

  function skBatchAllChapters() {
    var chapters = [];
    skBatchChapterGroups().forEach(function (group) {
      group.chapters.forEach(function (chapter) {
        var asset = skBatchChapterAsset(chapter);
        if (asset && /^\w+$/u.test(asset)) chapters.push(chapter);
      });
    });
    return chapters;
  }

  function skBatchVisibleChapters() {
    var q = skBatchQuery.trim().toLowerCase();
    var visible = [];
    skBatchChapterGroups().forEach(function (group) {
      group.chapters.forEach(function (chapter) {
        var asset = skBatchChapterAsset(chapter);
        if (!asset || !/^\w+$/u.test(asset)) return;
        var hay = [asset, chapter.id, chapter.title, chapter.label, chapter.owner, chapter.desc].join(" ").toLowerCase();
        if (!q || hay.indexOf(q) !== -1) visible.push(chapter);
      });
    });
    return visible;
  }

  function skBatchSelectedChapters() {
    return skBatchAllChapters().filter(function (chapter) {
      if (!skBatchChapterCanPick(chapter) || skChapterDownloadState(chapter) === "ready") return false;
      return Boolean(skBatchChapterPicks[skBatchChapterAsset(chapter)]);
    }).map(function (chapter) {
      return { asset: skBatchChapterAsset(chapter), assets: chapter.assets || {} };
    });
  }

  function skBatchR18ScopedRows(rows) {
    var pending = [];
    (rows || []).forEach(function (row) {
      if (!row || !row.r18 || row.story) return;
      var char = SK_BY_ID[String(row.id)];
      var chapter = char && char.storyChapter;
      if (!chapter) return;
      var indexes = [];
      (Array.isArray(char.storyEpisodes) ? char.storyEpisodes : []).forEach(function (episode) {
        if (!episode || episode.r18 !== true) return;
        var chapterIndex = skChapterEpisodeIndex(chapter, episode);
        if (chapterIndex >= 0 && indexes.indexOf(chapterIndex) === -1) indexes.push(chapterIndex);
      });
      if (!indexes.length) return;
      // 单集素材读不到时保留整章素材，不让批量提交因为一个角色失败。
      pending.push(skEpisodeStoryItems(chapter, indexes).then(function (items) {
        row.assets = skStoryAssetsFromItems(items);
      }).catch(function () { /* 保留整章素材 */ }));
    });
    return Promise.all(pending).then(function () { return rows; });
  }

  /**
   * 批量选择转任务。`scopeR18` 只在真正提交时打开：仅 R18 的角色要读整章
   * 程序裁剪素材，逐项读程序不适合每次勾选都跑一遍。
   * @param {boolean} [scopeR18] - 是否把仅 R18 的选择裁剪到所选单集。
   * @returns {Promise<object[]>} 任务 payload 列表。
   */
  function skBatchPayloads(scopeR18) {
    if (skBatchMode === "chapters") {
      var chapters = skBatchSelectedChapters();
      return Promise.resolve(chapters.length ? [chaptersStoryPayload(SK_DL_GAME, chapters)] : []);
    }
    var rows = skBatchPickList();
    var ready = scopeR18 ? skBatchR18ScopedRows(rows) : Promise.resolve(rows);
    return ready.then(function (scoped) {
      return batchPayloads(SK_DL_GAME, scoped);
    });
  }

  function skJsonUtf8Bytes(payload) {
    return new TextEncoder().encode(JSON.stringify(payload)).byteLength;
  }

  function skUpdateBatchSummary() {
    if (skBatchSubmitting || skBatchPreparing) return;
    var revision = ++skBatchSummaryRevision;
    var summary = $("#skBatchSummary");
    var picks = skBatchMode === "units" ? skBatchPickList() : [];
    var chapterCount = skBatchMode === "chapters" ? skBatchSelectedChapters().length : 0;
    var start = $("#skBatchStart");
    start.disabled = true;
    summary.textContent = picks.length || chapterCount ? "正在准备下载清单…" : "未勾选任何内容";
    var payloadPromise;
    try {
      payloadPromise = skBatchPayloads();
    } catch (error) {
      summary.textContent = error && error.message ? error.message : "选择范围无效";
      return;
    }
    Promise.resolve(payloadPromise).then(function (payloads) {
      if (revision !== skBatchSummaryRevision || skBatchSubmitting || skBatchPreparing) return;
      var payloadBytes = payloads.map(skJsonUtf8Bytes);
      var overLimit = payloadBytes.some(function (payloadBytes) { return payloadBytes > API_MAX_BODY; });
      var maxBytes = payloadBytes.reduce(function (max, size) { return Math.max(max, size); }, 0);
      var text;
      if (skBatchMode === "chapters") {
        text = chapterCount ? chapterCount + " 个章节 · 1 个整章任务" : "未勾选任何可下载章节";
      } else {
        var counts = { voice: 0, sprites: 0, animation: 0, story: 0, r18: 0 };
        picks.forEach(function (pick) {
          if (pick.voice) counts.voice += 1;
          if (pick.sprites) counts.sprites += 1;
          if (pick.animation) counts.animation += 1;
          if (pick.story) counts.story += 1;
          if (pick.r18) counts.r18 += 1;
        });
        text = picks.length
          ? "语音 " + counts.voice + " · 立绘 " + counts.sprites + " · 角色演出 " + counts.animation + " · 剧情 " + counts.story + (counts.r18 ? " · 含 R18 章节 " + counts.r18 : "") + " · " + payloads.length + " 个分类任务"
          : "未勾选任何可下载内容";
      }
      if (payloads.length) text += " · 最大请求体 " + (maxBytes / 1024).toFixed(1) + " / 64 KiB";
      if (overLimit) text += " · 请求体超过 64 KiB，请减少选择";
      summary.textContent = text;
      start.disabled = payloads.length === 0 || overLimit;
    }).catch(function (error) {
      if (revision !== skBatchSummaryRevision || skBatchSubmitting || skBatchPreparing) return;
      summary.textContent = error && error.message ? error.message : "下载清单准备失败";
      start.disabled = true;
    });
  }

  /** 绘制一个具体服装单位行;动画选项读取本机资源或官方可下载项。 */
  function skRenderBatchUnitRow(char) {
    var hasR18 = skCharHasR18(char);
    var row = document.createElement("div");
    row.className = "sk-batch-row sk-batch-unit-row";
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", skJoinText([char.name, char.unitName, char.id], "，"));

    var name = document.createElement("span");
    name.className = "sk-batch-name";
    var mainName = document.createElement("strong");
    mainName.textContent = skVisibleName(char.unitName) || ("单位 " + char.id);
    var subName = document.createElement("span");
    subName.textContent = char.id;
    name.appendChild(mainName);
    name.appendChild(subName);

    var options = document.createElement("span");
    options.className = "sk-batch-opts";
    var boxes = {};
    var texts = {};
    var labels = {};

    function sync() {
      var pick = skNormalizeBatchPick(char, skBatchPicks[char.id]);
      if (skBatchPicks[char.id]) skBatchPicks[char.id] = pick;
      var locked = Boolean(pick.story || pick.r18);
      var canVoice = skBatchCanPick(char, "voice");
      var canSprites = skBatchCanPick(char, "sprites");
      var canAnimation = skBatchCanPick(char, "animation");
      var canStory = skBatchCanPick(char, "story");
      var canR18 = skBatchCanPick(char, "r18");
      Object.keys(boxes).forEach(function (key) { boxes[key].checked = Boolean(pick[key]); });
      boxes.voice.disabled = skBatchSubmitting || !canVoice;
      boxes.story.disabled = skBatchSubmitting || !canStory;
      boxes.r18.disabled = skBatchSubmitting || !canR18;
      boxes.sprites.disabled = locked || skBatchSubmitting || !canSprites;
      boxes.animation.disabled = skBatchSubmitting || !canAnimation;
      labels.voice.classList.toggle("is-disabled", !canVoice);
      labels.voice.title = canVoice ? "" : "语音已下载或该单位没有可下载语音";
      labels.sprites.classList.toggle("is-locked", locked);
      labels.sprites.classList.toggle("is-disabled", !canSprites);
      labels.sprites.title = locked
        ? "剧情与含 R18 章节会连带下载立绘，不能单独取消"
        : (canSprites ? "" : "立绘已下载或该单位没有可下载立绘");
      texts.sprites.textContent = locked ? "剧情含立绘" : "立绘";
      boxes.sprites.setAttribute("aria-label", char.name + (locked ? "，剧情含立绘" : "，立绘"));
      labels.animation.classList.toggle("is-disabled", !canAnimation);
      var animationHint = "";
      if (!canAnimation) {
        animationHint = skUnitResourceState(char, "animation") === "ready" ? "角色演出已下载" : "该单位没有可下载的角色演出";
      }
      labels.animation.title = animationHint;
      boxes.animation.setAttribute("aria-label", char.name + "，" + char.unitName + "，角色演出" + (animationHint ? "（" + animationHint + "）" : ""));
      labels.story.classList.toggle("is-disabled", !canStory);
      labels.story.title = canStory ? "" : "剧情已下载或该单位没有可下载剧情";
      labels.r18.classList.toggle("is-disabled", !canR18);
      labels.r18.title = !hasR18 ? "该角色没有 R18 话" : (canR18 ? "" : "含 R18 的剧情已下载");
    }

    function onToggle(key, checked) {
      if (skBatchSubmitting) return;
      var current = Object.assign({}, skBatchPicks[char.id]);
      current[key] = checked;
      if (key === "story" && checked) current.r18 = false;
      if (key === "r18" && checked) current.story = false;
      skBatchPicks[char.id] = normalizeBatchPick(current, hasR18);
      sync();
      skUpdateBatchSummary();
      skSaveBatchPicks();
    }

    [["voice", "语音"], ["sprites", "立绘"], ["animation", "角色演出"], ["story", "整章剧情"], ["r18", "仅 R18"]].forEach(function (pair) {
      var key = pair[0];
      var label = document.createElement("label");
      label.className = "sk-batch-opt";
      var box = document.createElement("input");
      box.type = "checkbox";
      box.setAttribute("aria-label", char.name + "，" + pair[1]);
      var text = document.createElement("span");
      text.textContent = pair[1];
      if (key === "r18" && !hasR18) {
        box.disabled = true;
        box.setAttribute("aria-label", char.name + "，" + char.unitName + "，仅 R18（该角色没有 R18 话）");
        label.classList.add("is-disabled");
        label.title = "该角色没有 R18 话";
      }
      box.addEventListener("change", function () { onToggle(key, box.checked); });
      label.appendChild(box);
      label.appendChild(text);
      options.appendChild(label);
      boxes[key] = box;
      texts[key] = text;
      labels[key] = label;
    });

    row.appendChild(name);
    row.appendChild(options);
    sync();
    return row;
  }

  function skBatchCharacterGroups(chars) {
    var groups = [];
    var byId = new Map();
    var eligible = typeof skIsRosterEligible === "function" ? skIsRosterEligible : function () { return true; };
    (chars || []).filter(eligible).forEach(function (char) {
      var key = char.characterId == null || char.characterId === "" ? "unit:" + char.id : String(char.characterId);
      var group = byId.get(key);
      if (!group) {
        group = { key: key, name: char.name || char.fullName || ("角色 " + key), units: [] };
        byId.set(key, group);
        groups.push(group);
      }
      group.units.push(char);
    });
    return groups;
  }

  function skRenderBatchCharacterGroup(group, index) {
    var section = document.createElement("section");
    section.className = "sk-batch-character";
    var headingId = "skBatchCharacterHeading-" + index;
    section.setAttribute("aria-labelledby", headingId);
    var listId = "skBatchUnits-" + index;
    var collapsed = Boolean(skBatchCollapsed[group.key]);
    var head = document.createElement("h3");
    head.className = "sk-batch-character-head";
    head.id = headingId;
    var toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "sk-batch-group-toggle";
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-controls", listId);
    toggle.setAttribute("aria-label", group.name + "，" + group.units.length + " 个服装单位");
    var title = document.createElement("strong");
      title.textContent = skVisibleName(group.name) || group.name;
    var count = document.createElement("span");
    count.textContent = group.units.length + " 个单位";
    var caret = document.createElement("span");
    caret.className = "sk-batch-group-caret";
    caret.setAttribute("aria-hidden", "true");
    caret.textContent = "⌄";
    toggle.appendChild(title);
    toggle.appendChild(count);
    toggle.appendChild(caret);
    var unitList = document.createElement("div");
    unitList.className = "sk-batch-unit-list";
    unitList.id = listId;
    unitList.hidden = collapsed;
    group.units.forEach(function (char) { unitList.appendChild(skRenderBatchUnitRow(char)); });
    toggle.addEventListener("click", function () {
      skBatchCollapsed[group.key] = !skBatchCollapsed[group.key];
      var isExpanded = !skBatchCollapsed[group.key];
      toggle.setAttribute("aria-expanded", String(isExpanded));
      unitList.hidden = !isExpanded;
    });
    head.appendChild(toggle);
    section.appendChild(head);
    section.appendChild(unitList);
    return section;
  }

  function skRenderBatchChapter(chapter) {
    var asset = skBatchChapterAsset(chapter);
    var downloaded = skChapterDownloadState(chapter) === "ready";
    if (downloaded) delete skBatchChapterPicks[asset];
    var row = document.createElement("label");
    row.className = "sk-batch-chapter" + (downloaded ? " is-downloaded" : "");
    var box = document.createElement("input");
    box.type = "checkbox";
    box.disabled = skBatchSubmitting || downloaded;
    box.checked = !downloaded && Boolean(skBatchChapterPicks[asset]);
    box.setAttribute("aria-label", downloaded
      ? "已下载，" + (chapter.title || chapter.label || asset) + "，" + asset
      : "选择章节，" + (chapter.title || chapter.label || asset) + "，" + asset);
    box.addEventListener("change", function () {
      if (skBatchSubmitting || downloaded) return;
      if (box.checked) skBatchChapterPicks[asset] = true;
      else delete skBatchChapterPicks[asset];
      skSaveBatchChapters();
      skUpdateBatchSummary();
    });
    var text = document.createElement("span");
    text.className = "sk-batch-chapter-copy";
    var title = document.createElement("strong");
    title.textContent = chapter.title || chapter.label || asset;
    var meta = document.createElement("span");
    meta.textContent = downloaded ? "已下载" : skJoinText([chapter.desc, asset], " · ");
    text.appendChild(title);
    text.appendChild(meta);
    row.appendChild(box);
    row.appendChild(text);
    if (Array.isArray(chapter.episodes) && chapter.episodes.some(function (episode) { return episode && episode.r18 === true; })) {
      var badge = document.createElement("span");
      badge.className = "sk-batch-r18-badge";
      badge.textContent = "含 R18 话 · 整章包";
      row.appendChild(badge);
    }
    return row;
  }

  function skRenderBatchChapterGroup(group) {
    var section = document.createElement("section");
    section.className = "sk-batch-chapter-group";
    var heading = document.createElement("h3");
    heading.textContent = group.label;
    var list = document.createElement("div");
    list.className = "sk-batch-chapter-list";
    group.chapters.forEach(function (chapter) { list.appendChild(skRenderBatchChapter(chapter)); });
    section.appendChild(heading);
    section.appendChild(list);
    return section;
  }

  function skBatchVisibleChapterGroups() {
    var visible = new Set(skBatchVisibleChapters().map(skBatchChapterAsset));
    return skBatchChapterGroups().map(function (group) {
      return {
        label: group.label,
        chapters: group.chapters.filter(function (chapter) { return visible.has(skBatchChapterAsset(chapter)); }),
      };
    }).filter(function (group) { return group.chapters.length > 0; });
  }

  function skRenderBatch() {
    var body = $("#skBatchSheetBody");
    body.textContent = "";
    if (skBatchMode === "chapters") {
      var visibleChapterGroups = skBatchVisibleChapterGroups();
      var visibleChapterCount = visibleChapterGroups.reduce(function (total, group) { return total + group.chapters.length; }, 0);
      $("#skBatchSheetNote").textContent = "全部 " + skBatchAllChapters().length + " 个章节" +
        (skBatchQuery.trim() ? " · 匹配 " + visibleChapterCount + " 个" : "") + " · 多选后合并成一个整章任务";
      if (!visibleChapterCount) {
        var chapterEmpty = document.createElement("p");
        chapterEmpty.className = "sk-hint sk-batch-empty";
        chapterEmpty.textContent = skBatchAllChapters().length ? "没有匹配的章节；换个关键词或清空搜索。" : "当前没有可批量下载的剧情章节。";
        body.appendChild(chapterEmpty);
      }
      visibleChapterGroups.forEach(function (group) { body.appendChild(skRenderBatchChapterGroup(group)); });
    } else {
      var visible = skBatchVisibleChars();
      var groups = skBatchCharacterGroups(visible);
      $("#skBatchSheetNote").textContent = "全部 " + skBatchSource.length + " 个单位" +
        (skBatchQuery.trim() ? " · 匹配 " + visible.length + " 个" : "") + " · 按角色折叠展示服装单位";
      if (!visible.length) {
        var empty = document.createElement("p");
        empty.className = "sk-hint sk-batch-empty";
        empty.textContent = "没有匹配的角色或单位；换个关键词或清空搜索。";
        body.appendChild(empty);
      }
      groups.forEach(function (group, index) { body.appendChild(skRenderBatchCharacterGroup(group, index)); });
    }
    skUpdateBatchSummary();
  }

  /** 角色勾选落盘:只存当前角色表里的 id,换库/换代后陈旧项自然清掉。 */
  function skSaveBatchPicks() {
    var clean = {};
    skBatchSource.forEach(function (char) {
      var pick = skBatchPicks[char.id];
      if (pick && (pick.voice || pick.sprites || pick.animation || pick.story || pick.r18)) clean[char.id] = pick;
    });
    try { writeStore(SK_BATCH_KEY, JSON.stringify(clean)); } catch (e) {}
  }

  function skLoadBatchPicks() {
    var restored = {};
    try {
      var raw = readStore(SK_BATCH_KEY);
      var doc = raw ? JSON.parse(raw) : null;
      if (doc && typeof doc === "object") {
        skRosterChars().forEach(function (char) {
          if (doc[char.id]) {
            var pick = normalizeBatchPick(doc[char.id], skCharHasR18(char));
            if (!skCharHasAnimation(char) && !skHasAvailableAnimation(char)) pick.animation = false;
            if (pick.voice || pick.sprites || pick.animation || pick.story || pick.r18) restored[char.id] = pick;
          }
        });
      }
    } catch (e) { /* 损坏的存储当没存过 */ }
    return restored;
  }

  function skSaveBatchChapters() {
    var valid = new Set(skBatchAllChapters().map(skBatchChapterAsset));
    var clean = Object.keys(skBatchChapterPicks).filter(function (asset) {
      return valid.has(asset) && skBatchChapterPicks[asset];
    });
    try { writeStore(SK_BATCH_CHAPTER_KEY, JSON.stringify(clean)); } catch (e) {}
  }

  function skLoadBatchChapters() {
    var restored = {};
    try {
      var raw = readStore(SK_BATCH_CHAPTER_KEY);
      var doc = raw ? JSON.parse(raw) : [];
      var valid = new Set(skBatchAllChapters().map(skBatchChapterAsset));
      if (Array.isArray(doc)) doc.forEach(function (asset) {
        var id = String(asset);
        if (valid.has(id)) restored[id] = true;
      });
    } catch (e) { /* 损坏的存储当没存过 */ }
    return restored;
  }

  function skSyncBatchMode() {
    var chapters = skBatchMode === "chapters";
    $$('[data-sk-batch-mode]').forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.dataset.skBatchMode === skBatchMode));
      button.disabled = skBatchSubmitting;
    });
    $$('[data-sk-batch-tools]').forEach(function (tools) {
      tools.hidden = tools.dataset.skBatchTools !== skBatchMode;
    });
    $$(".sk-batch-all").forEach(function (button) { button.disabled = skBatchSubmitting; });
    Array.prototype.forEach.call($("#skBatchSheetBody").querySelectorAll("input"), function (input) {
      if (skBatchSubmitting) input.disabled = true;
    });
    var search = $("#skBatchSearch");
    search.disabled = skBatchSubmitting;
    search.placeholder = chapters ? "搜索章节名、角色或资源编号…" : "搜索角色、服装单位或编号…";
    search.setAttribute("aria-label", chapters ? "搜索批量下载剧情章节" : "搜索批量下载角色和单位");
    $("#skBatchExplain").textContent = chapters
      ? "多选章节会合并成一个整章任务，场景素材随章附带。R18 话在章节包内，包内包含普通话；章节脚本不能从整章 bundle 中拆分。"
      : "剧情整章包包含全部话与剧情语音；R18 与普通话共用同一个章节包和场景素材，不能按集拆包，仅 R18 下载只带入 R18 话的场景与语音。图鉴语音可单独下载。已下载的语音、立绘、剧情、R18 与角色演出不可再勾选。";
  }

  function skSetBatchMode(mode) {
    if (skBatchSubmitting) return;
    skBatchMode = mode === "chapters" ? "chapters" : "units";
    skBatchQuery = "";
    $("#skBatchSearch").value = "";
    skSyncBatchMode();
    skRenderBatch();
  }

  function skOpenBatchSheet(mode) {
    if (!skIsLocal) return;
    var sheet = $("#skBatchSheet");
    if (sheet.hidden === false) return;
    skBatchLastFocus = document.activeElement;
    // 批量面板列全部可见名册单位与章节,不受当前页面筛选影响。
    skBatchSource = skRosterChars();
    skBatchPicks = skLoadBatchPicks();
    skBatchChapterPicks = skLoadBatchChapters();
    skBatchCollapsed = {};
    skBatchMode = mode === "chapters" ? "chapters" : "units";
    skBatchQuery = "";
    $("#skBatchSearch").value = "";
    skSyncBatchMode();
    sheet.hidden = false;
    $("#skBatchScrim").hidden = false;
    lockBody(true);
    skRenderBatch();
    window.setTimeout(function () { $("#skBatchClose").focus(); }, 30);
  }

  function skCloseBatchSheet(restoreFocus) {
    var sheet = $("#skBatchSheet");
    if (sheet.hidden) return;
    var target = skBatchLastFocus;
    sheet.hidden = true;
    $("#skBatchScrim").hidden = true;
    skBatchLastFocus = null;
    lockBody(!skFilterSheet.hidden || !skChapterSheet.hidden || !$("#skTaskSheet").hidden);
    if (restoreFocus && target && target.focus) target.focus({ preventScroll: true });
  }

  /** 数据就绪后按 `?batch=1` 自动打开批量面板,并清掉 query。 */
  function skOpenBatchFromQuery() {
    if (!skBatchQueryPending) return;
    skBatchQueryPending = false;
    skOpenBatchSheet();
    try {
      window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    } catch (e) { /* 清不掉 query 也不影响面板 */ }
  }

  /**
   * 打开资源包导入;不要求本机已有代际,新库也能先导入再浏览。
   * 导入完成后任务面板显示进度。
   * @returns {void}
   */
  function skOpenImport() {
    if (!skIsLocal) return;
    if (!skImportDialog) {
      skImportDialog = createResourceImport({
        game: SK_DL_GAME,
        onStarted: function () {
          // 导入任务交给页面自己的任务抽屉;任务面板打不开不影响导入本身。
          try {
            skOpenTaskSheet();
          } catch (e) {}
        }
      });
    }
    if (skImportDialog) skImportDialog.open();
  }

  /** 按 `?import=1` 打开导入;数据加载完成与启动失败都会走这里。 */
  function skOpenImportFromQuery() {
    if (!skImportQueryPending) return;
    skImportQueryPending = false;
    skOpenImport();
    try {
      window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    } catch (e) { /* 清不掉 query 也不影响弹窗 */ }
  }

  /**
   * 顺序提交全部 payload，但不等待任务终态。
   *
   * 服务端按游戏串行执行任务；一次提交完，前一个完成后一个自动开始。这样
   * 页面可以在每个任务完成时立刻软刷新，不必等整批结束。提交失败（例如
   * HTTP 409 代际冲突）时停止后续提交，已提交的任务保持原样。
   * @param {object[]} payloads - 每类任务一个 payload。
   * @param {(payload: object) => Promise<string>} postTask - 提交单个 payload。
   * @returns {Promise<string[]>} 已提交的任务 id。
   */
  function skSubmitBatchPayloads(payloads, postTask) {
    var results = [];
    function submitAt(index) {
      if (index >= payloads.length) return Promise.resolve(results);
      return Promise.resolve().then(function () {
        return postTask(payloads[index]);
      }).then(function (taskId) {
        results.push(taskId);
        return submitAt(index + 1);
      });
    }
    return submitAt(0);
  }

  function skStartBatchPayloads(payloads) {
    if (!skIsLocal || skBatchSubmitting || !payloads.length) return;
    var payloadBytes = payloads.map(skJsonUtf8Bytes);
    if (payloadBytes.some(function (payloadBytes) { return payloadBytes > API_MAX_BODY; })) {
      $("#skBatchSummary").textContent = "请求体超过 64 KiB，请减少选择";
      $("#skBatchStart").disabled = true;
      return;
    }
    skBatchSubmitting = true;
    $("#skBatchSheet").setAttribute("aria-busy", "true");
    var startButton = $("#skBatchStart");
    startButton.disabled = true;
    startButton.textContent = "处理中…";
    startButton.setAttribute("aria-busy", "true");
    skSyncBatchMode();
    var submitted = [];
    var summary = $("#skBatchSummary");
    return skSubmitBatchPayloads(payloads, function (payload) {
      summary.textContent = "提交 " + (submitted.length + 1) + " / " + payloads.length + " 类任务：" + skDownloadLabel({ scope: payload });
      var batchOptions = { openTasks: false };
      batchOptions.rejectOnError = true;
      return skStartDownload(payload, skDownloadLabel({ scope: payload }), batchOptions).then(function (taskId) {
        if (taskId !== undefined && taskId !== null) submitted.push(String(taskId));
        return taskId;
      });
    }).then(function () {
      skRefreshTasks();
      skCloseBatchSheet(false);
      skOpenTaskSheet();
      toast(submitted.length + " 类任务已提交，完成一个就能看一个");
    }).catch(function (error) {
      skRefreshTasks();
      var message = error && error.message ? error.message : "批量下载失败";
      if (submitted.length) {
        skCloseBatchSheet(false);
        skOpenTaskSheet();
        toast("已提交 " + submitted.length + " 类任务；" + message + "，后续未提交");
      } else {
        toast(message + "；后续批量提交已停止");
      }
    }).then(function () {
      skBatchSubmitting = false;
      $("#skBatchSheet").removeAttribute("aria-busy");
      startButton.textContent = "开始下载";
      startButton.removeAttribute("aria-busy");
      skSyncBatchMode();
      if (!$("#skBatchSheet").hidden) skRenderBatch();
    });
  }

  $("#skTasksBtn").addEventListener("click", skOpenTaskSheet);
  $("#skTaskCheckBtn").addEventListener("click", function () {
    skCheckOfficialUpdate();
  });
  $("#skTasksBtnStory").addEventListener("click", skOpenTaskSheet);
  $("#skTaskClose").addEventListener("click", function () { skCloseTaskSheet(true); });
  $("#skTaskScrim").addEventListener("click", function () { skCloseTaskSheet(true); });

  $("#skBatchBtn").addEventListener("click", function () { skOpenBatchSheet("units"); });
  $("#skBatchBtnStory").addEventListener("click", function () { skOpenBatchSheet("chapters"); });
  $("#skBatchClose").addEventListener("click", function () { skCloseBatchSheet(true); });
  $("#skBatchScrim").addEventListener("click", function () { skCloseBatchSheet(true); });
  $$('[data-sk-batch-mode]').forEach(function (button) {
    button.addEventListener("click", function () { skSetBatchMode(button.dataset.skBatchMode); });
  });
  $("#skBatchSearch").addEventListener("input", function () {
    if (skBatchSubmitting) return;
    skBatchQuery = this.value || "";
    skRenderBatch();
  });

  $$(".sk-batch-all").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (skBatchSubmitting) return;
      var mode = btn.dataset.skBatchAll;
      if (skBatchMode === "chapters") {
        skBatchVisibleChapters().forEach(function (chapter) {
          var asset = skBatchChapterAsset(chapter);
          if (mode === "clear") delete skBatchChapterPicks[asset];
          else if (mode === "chapters" && skChapterDownloadState(chapter) !== "ready") {
            skBatchChapterPicks[asset] = true;
          }
        });
        skSaveBatchChapters();
        skRenderBatch();
        return;
      }
      skBatchVisibleChars().forEach(function (char) {
        if (mode === "clear") {
          skBatchPicks[char.id] = {};
          return;
        }
        var hasR18 = skCharHasR18(char);
        if (mode === "r18" && !hasR18) return;
        if (mode === "animation" && !skCharHasAnimation(char) && !skHasAvailableAnimation(char)) return;
        if (!skBatchCanPick(char, mode)) return;
        var current = Object.assign({}, skBatchPicks[char.id]);
        current[mode] = true;
        if (mode === "story") current.r18 = false;
        if (mode === "r18") current.story = false;
        skBatchPicks[char.id] = normalizeBatchPick(current, hasR18);
      });
      skSaveBatchPicks();
      skRenderBatch();
    });
  });

  $("#skBatchStart").addEventListener("click", function () {
    if (skBatchSubmitting) return;
    Promise.resolve().then(function () { return skBatchPayloads(true); }).then(function (payloads) {
      var payloadBytes = payloads.map(skJsonUtf8Bytes);
      if (payloadBytes.some(function (payloadBytes) { return payloadBytes > API_MAX_BODY; })) {
        $("#skBatchSummary").textContent = "请求体超过 64 KiB，请减少选择";
        $("#skBatchStart").disabled = true;
        return;
      }
      if (!payloads.length) return;
      if (skBatchMode === "units") {
        skSaveBatchPicks();
      } else {
        skSaveBatchChapters();
      }
      return skStartBatchPayloads(payloads);
    }).catch(function (error) {
      toast(error && error.message ? error.message : "批量选择无效");
    });
  });

  /* ---------- 设置 ---------- */
  var skSettingsLastFocus = null;

  function skLoadSettings() {
    if (!skIsLocal) return Promise.reject(new Error("远程设备只读观看"));
    return fetch("/api/settings", { cache: "no-store", credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      });
  }

  function skSetTaskSettingsHint(message, state) {
    var hint = $("#skTaskSettingsHint");
    hint.textContent = message;
    hint.className = "sk-task-settings-hint" + (state ? " is-" + state : "");
  }

  function skFillTaskSettings(doc) {
    doc = doc && typeof doc === "object" && !Array.isArray(doc) ? doc : {};
    var workersInput = $("#skTaskWorkers");
    var workers = doc.downloadWorkers;
    workersInput.value = typeof workers === "number" && Number.isInteger(workers) && workers >= 1 && workers <= 32
      ? String(workers) : "16";

    var retentionSelect = $("#skTaskRetention");
    var oldCurrent = retentionSelect.querySelector("[data-sk-current-retention]");
    if (oldCurrent) oldCurrent.remove();
    var retention = doc.taskRetentionDays;
    if (typeof retention !== "number" || !Number.isInteger(retention) || retention < 3 || retention > 365) retention = 7;
    if ([3, 7, 30].indexOf(retention) < 0) {
      var option = document.createElement("option");
      option.value = String(retention);
      option.textContent = retention + " 天（当前）";
      option.setAttribute("data-sk-current-retention", "true");
      retentionSelect.appendChild(option);
    }
    retentionSelect.value = String(retention);
    skTaskRetentionSavedValue = String(retention);
  }

  var skTaskSettingsBusy = false;
  var skTaskRetentionSavedValue = "7";
  var skTaskListScrollTop = 0;

  function skSetTaskSettingsBusy(busy) {
    skTaskSettingsBusy = Boolean(busy);
    $("#skTaskWorkers").disabled = skTaskSettingsBusy;
    $("#skTaskWorkersSave").disabled = skTaskSettingsBusy;
    $("#skTaskRetention").disabled = skTaskSettingsBusy;
  }

  function skPostTaskSettings(patch) {
    if (!skIsLocal) return Promise.reject(new Error("远程设备只读观看"));
    return fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(patch),
      credentials: "same-origin",
    }).then(function (response) {
      if (!response.ok) {
        return response.json().catch(function () { return null; }).then(function (detail) {
          throw new Error(detail && detail.detail ? detail.detail : "HTTP " + response.status);
        });
      }
      return response.json();
    });
  }

  function skSaveTaskWorkers() {
    var input = $("#skTaskWorkers");
    var workers = Number(input.value);
    if (skTaskSettingsBusy) return Promise.resolve();
    if (!Number.isInteger(workers) || workers < 1 || workers > 32) {
      skSetTaskSettingsHint("下载并发必须是 1-32 的整数。", "error");
      input.focus();
      return Promise.resolve();
    }
    skSetTaskSettingsHint("正在保存…");
    skSetTaskSettingsBusy(true);
    return skPostTaskSettings({ downloadWorkers: workers }).then(function (doc) {
      skFillTaskSettings(doc);
      skSetTaskSettingsHint("已保存，对之后开始的下载生效", "success");
    }).catch(function (error) {
      skSetTaskSettingsHint("保存失败：" + (error && error.message ? error.message : "服务不可达")
        + "。请检查设置或本机服务状态后重试。", "error");
    }).then(function () {
      skSetTaskSettingsBusy(false);
    });
  }

  function skSaveTaskRetention() {
    var select = $("#skTaskRetention");
    var days = Number(select.value);
    if (skTaskSettingsBusy) return Promise.resolve();
    if (!Number.isInteger(days) || days < 3 || days > 365) {
      skSetTaskSettingsHint("任务记录保留天数无效，请重新选择。", "error");
      select.focus();
      return Promise.resolve();
    }
    skSetTaskSettingsHint("正在保存…");
    skSetTaskSettingsBusy(true);
    return skPostTaskSettings({ taskRetentionDays: days }).then(function (doc) {
      skFillTaskSettings(doc);
      skSetTaskSettingsHint("已保存，任务记录保留 " + days + " 天。", "success");
    }).catch(function (error) {
      select.value = skTaskRetentionSavedValue;
      skSetTaskSettingsHint("保存失败：" + (error && error.message ? error.message : "服务不可达")
        + "。请检查设置或本机服务状态后重试。", "error");
    }).then(function () {
      skSetTaskSettingsBusy(false);
    });
  }

  function skFillSettings(doc) {
    $("#skSetPort").value = String(doc.port || "");
    $("#skSetLan").checked = Boolean(doc.lanEnabled);
    $("#skSetLanAddr").value = doc.lanAddress || "0.0.0.0";
    skRenderLanUrl(doc);
  }

  $("#skVoiceList").addEventListener("scroll", function (event) {
    skVoiceListScrollTop = event.currentTarget.scrollTop;
  }, { passive: true });
  $("#skTaskSheetBody").addEventListener("scroll", function (event) {
    skTaskListScrollTop = event.currentTarget.scrollTop;
  }, { passive: true });
  $("#skTaskWorkersSave").addEventListener("click", skSaveTaskWorkers);
  $("#skTaskRetention").addEventListener("change", skSaveTaskRetention);

  function skRenderLanUrl(doc) {
    var url = $("#skSettingsLanUrl");
    if (doc.lanEnabled) {
      var addr = doc.lanAddress === "0.0.0.0" ? "<本机IP>" : doc.lanAddress;
      url.textContent = "局域网访问:http://" + addr + ":" + doc.port + "/";
    } else {
      url.textContent = "局域网访问:未开启";
    }
  }

  function skOpenSettingsSheet() {
    if (!skIsLocal) return;
    var sheet = $("#skSettingsSheet");
    if (sheet.hidden === false) return;
    skSettingsLastFocus = document.activeElement;
    sheet.hidden = false;
    $("#skSettingsScrim").hidden = false;
    $("#skSettingsHint").textContent = "";
    skLoadSettings().then(skFillSettings).catch(function (error) {
      $("#skSettingsHint").textContent = "读取设置失败:" + (error && error.message ? error.message : "服务不可达");
    });
    lockBody(true);
    window.setTimeout(function () { $("#skSettingsClose").focus(); }, 30);
  }

  function skCloseSettingsSheet(restoreFocus) {
    var sheet = $("#skSettingsSheet");
    if (sheet.hidden) return;
    var target = skSettingsLastFocus;
    sheet.hidden = true;
    $("#skSettingsScrim").hidden = true;
    skSettingsLastFocus = null;
    lockBody(!skFilterSheet.hidden || !skChapterSheet.hidden || !$("#skBatchSheet").hidden || !$("#skTaskSheet").hidden);
    if (restoreFocus && target && target.focus) target.focus({ preventScroll: true });
  }

  $("#skSettingsBtn").addEventListener("click", skOpenSettingsSheet);
  $("#skSettingsClose").addEventListener("click", function () { skCloseSettingsSheet(true); });
  $("#skSettingsScrim").addEventListener("click", function () { skCloseSettingsSheet(true); });
  $("#skSetLan").addEventListener("change", function () {
    skRenderLanUrl({
      port: Number($("#skSetPort").value) || 0,
      lanEnabled: $("#skSetLan").checked,
      lanAddress: $("#skSetLanAddr").value || "0.0.0.0",
    });
  });

  $("#skSettingsSave").addEventListener("click", function () {
    if (!skIsLocal) return;
    var port = Number($("#skSetPort").value);
    var lanAddress = ($("#skSetLanAddr").value || "0.0.0.0").trim();
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      $("#skSettingsHint").textContent = "端口必须是 1-65535 的整数。";
      return;
    }
    fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ port: port, lanEnabled: $("#skSetLan").checked, lanAddress: lanAddress }),
      credentials: "same-origin",
    }).then(function (response) {
      if (!response.ok) {
        return response.json().then(function (detail) {
          throw new Error(detail && detail.detail ? detail.detail : "HTTP " + response.status);
        });
      }
      return response.json();
    }).then(function (doc) {
      $("#skSettingsHint").textContent = "已保存。";
      skFillSettings(doc);
      if (doc.port !== port || doc.lanEnabled !== $("#skSetLan").checked) {
        // 端口/绑定变了:服务已重绑,旧地址可能失效。
        $("#skSettingsHint").textContent = "已保存,服务已按新设置重新监听。";
      }
    }).catch(function (error) {
      $("#skSettingsHint").textContent = "保存失败:" + (error && error.message ? error.message : "服务不可达");
    });
  });

  /* ---------- route handling ---------- */
  function skSyncManagementTools(mod, isDetail) {
    $$("[data-sk-tool]").forEach(function (button) {
      button.hidden = !skIsLocal || button.getAttribute("data-sk-tool") !== mod;
    });
    // 更新坞只在剧情总览与角色总览出现，角色详情不重复展示检查更新。
    $("#skUpdateDock").hidden = !skIsLocal || isDetail;
  }

  function skRenderRoute(route) {
    if (skPlayerEl && !skPlayerEl.hidden) skClosePlayer(false);
    if (!SK_BOOK) return;
    if (skAudio && !skAudio.paused) skAudio.pause();
    route = route || parseHash();
    skCloseCharSwitch(false);
    var mod = route.module === "characters" ? "characters" : "story";
    var prev = skPrevRoute;
    var prevDetail = !!(prev && prev.module === "characters" && prev.id);
    var isDetail = mod === "characters" && !!route.id;
    var sameDetail = Boolean(isDetail && prevDetail && prev.id === route.id);

    if (route.id && mod !== "characters") {
      window.location.replace("#/story");
      return;
    }
    if (route.id && (!SK_BY_ID[route.id] || !skIsRosterEligible(SK_BY_ID[route.id]))) {
      window.location.replace("#/characters");
      return;
    }

    root.setAttribute("data-route", "game");
    skTabs.forEach(function (tab) {
      if (tab.getAttribute("data-sk-tab") === mod) tab.setAttribute("aria-current", "page");
      else tab.removeAttribute("aria-current");
    });

    skStory.hidden = mod !== "story";
    skCharacters.hidden = mod !== "characters";
    var charPageHead = $("#skPageHeadCharacters");
    if (charPageHead) charPageHead.hidden = isDetail;
    skSyncManagementTools(mod, isDetail);

    if (mod === "story") {
      skRoster.hidden = false;
      skDetailTeardown();
      skCharDetail.hidden = true;
      document.title = "剧情 · 闪耀星骑士";
      skCloseFilter(false);
      skCloseChapterSheet(false);
      skEnsureStoryDoc();
      skRenderStory();
    } else if (isDetail) {
      var char = SK_BY_ID[route.id];
      skRoster.hidden = true;
      skCharDetail.hidden = false;
      document.title = skVisibleName(char.name) + " · 角色 · 闪耀星骑士";
      skCloseFilter(false);
      skCloseChapterSheet(false);
      skEnsureStoryDoc();
      skOpenDetail(char, route.view);
    } else {
      skRoster.hidden = false;
      skDetailTeardown();
      skCharDetail.hidden = true;
      document.title = "角色档案 · 闪耀星骑士";
      skCloseFilter(false);
      skCloseChapterSheet(false);
      if (skCharsDirty) skRenderCharacters(false);
      skSyncFilterUi();
    }

    var entered = !prev;
    var head = $(".site-head");
    var headH = head ? head.offsetHeight : 58;
    var navEl = $(".sk-nav");
    var navH = navEl ? navEl.offsetHeight : 0;
    var stickyH = headH + navH + 10;
    if (isDetail && !sameDetail) {
      var lastAligned = null;
      var alignDetail = function () {
        if (skCharDetail.hidden) return;
        if (lastAligned !== null && Math.abs(window.scrollY - lastAligned) > 40) return;
        var headNow = $(".site-head");
        var navNow = $(".sk-nav");
        var offset = (headNow ? headNow.offsetHeight : headH) + (navNow ? navNow.offsetHeight : navH) + 10;
        var top = skCharDetail.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({ top: Math.max(0, top), behavior: "auto" });
        lastAligned = window.scrollY;
      };
      window.requestAnimationFrame(function () {
        var name = $("#skDetailName");
        if (name) name.focus({ preventScroll: true });
        window.setTimeout(alignDetail, 0);
        window.setTimeout(alignDetail, 320);
        if (document.fonts && document.fonts.ready) {
          document.fonts.ready.then(function () { window.setTimeout(alignDetail, 0); });
        }
      });
    } else if (!isDetail && prevDetail && mod === "characters") {
      window.requestAnimationFrame(function () {
        if (skReturnId) {
          window.scrollTo({ top: skReturnScroll, behavior: "auto" });
          var card = skGrid.querySelector('.sk-card[data-id="' + skReturnId + '"] .sk-card-hit');
          if (card) {
            card.focus({ preventScroll: true });
            return;
          }
        }
        var top = skCharacters.getBoundingClientRect().top + window.scrollY - stickyH;
        window.scrollTo({ top: Math.max(0, top), behavior: "auto" });
      });
    } else if (entered) {
      window.scrollTo({ top: 0, behavior: "auto" });
    } else if (prev.module !== mod) {
      var nav = $(".sk-nav");
      if (nav) {
        var navTop = nav.offsetTop - headH - 6;
        window.scrollTo({ top: Math.max(0, navTop), behavior: "auto" });
      }
    }

    writeStore(SK_VIEW_KEY, mod);
    skPrevRoute = route;
  }

  /* ---------- 键盘：/ 聚焦搜索，方向键在目录、选集与角色卡之间移动 ---------- */
  function skTypingTarget(node) {
    if (!node || !node.tagName) return false;
    var tag = node.tagName.toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" || node.isContentEditable === true;
  }

  function skLayerOpen() {
    if (skPlayerEl && !skPlayerEl.hidden) return true;
    return ["skSettingsSheet", "skBatchSheet", "skTaskSheet", "skChapterSheet", "skFilterSheet", "skSwitchPop"]
      .some(function (id) {
        var layer = document.getElementById(id);
        return Boolean(layer) && !layer.hidden;
      });
  }

  document.addEventListener("keydown", function (event) {
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
    if (skTypingTarget(event.target) || skLayerOpen()) return;
    var input = skStory.hidden ? skSearch : skChapterSearch;
    if (!input || input.offsetParent === null) return;
    event.preventDefault();
    input.focus();
    input.select();
  });

  /* 上下按实际排版找相邻行，列数变化时不用同步改这里。 */
  function skRowNeighbour(items, index, down) {
    var current = items[index].getBoundingClientRect();
    var step = down ? 1 : -1;
    var start = -1;
    var rowTop = 0;
    for (var i = index + step; i >= 0 && i < items.length; i += step) {
      var rect = items[i].getBoundingClientRect();
      if (down ? rect.top > current.top + 4 : rect.top < current.top - 4) {
        start = i;
        rowTop = rect.top;
        break;
      }
    }
    if (start === -1) return null;
    var best = null;
    var bestDistance = Infinity;
    for (var j = start; j >= 0 && j < items.length; j += step) {
      var rowRect = items[j].getBoundingClientRect();
      if (Math.abs(rowRect.top - rowTop) > 4) break;
      var distance = Math.abs(rowRect.left - current.left);
      if (distance < bestDistance) {
        bestDistance = distance;
        best = items[j];
      }
    }
    return best;
  }

  function skRovingArrows(container, selector) {
    if (!container) return;
    container.addEventListener("keydown", function (event) {
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      var key = event.key;
      if (key !== "ArrowUp" && key !== "ArrowDown" && key !== "ArrowLeft" && key !== "ArrowRight") return;
      var current = event.target.closest ? event.target.closest(selector) : null;
      if (!current || !container.contains(current)) return;
      var items = Array.prototype.filter.call(container.querySelectorAll(selector), function (item) {
        return !item.hidden && item.offsetParent !== null;
      });
      var index = items.indexOf(current);
      if (index === -1) return;
      var target = null;
      if (key === "ArrowDown" || key === "ArrowUp") target = skRowNeighbour(items, index, key === "ArrowDown");
      else target = items[key === "ArrowRight" ? index + 1 : index - 1];
      if (!target) return;
      event.preventDefault();
      target.focus();
    });
  }

  skRovingArrows($("#skChapterList"), ".sk-chapter");
  skRovingArrows($("#skEpisodeList"), ".sk-ep");
  skRovingArrows(skGrid, ".sk-card-hit");

  /* ---------- 窄屏维护区折叠 ---------- */
  /**
   * 窄屏把「更新坞 + 批量下载/下载任务」收成一行，点开才展开。
   *
   * 本机模式下这两块占 113px，把放映台和剧集列表挤到首屏 63% 以下；手机上
   * 要看的是内容而不是维护入口。桌面宽度下按钮本身 display:none，逻辑照跑也无害。
   * @returns {void}
   */
  function skInitToolsToggle() {
    var toggle = $("#skToolsToggle");
    var topbar = $(".sk-topbar");
    if (!toggle || !topbar) return;
    var text = $("#skToolsToggleText");

    function syncState() {
      // 状态点跟随更新坞：有更新可装或出错时点亮，收起状态下也看得到。
      var dock = $("#skUpdateDock");
      var dockState = dock && dock.firstElementChild ? dock.firstElementChild.dataset.state : "";
      var next = "idle";
      if (dockState === "error") next = "error";
      else if (dockState === "available" || dockState === "update") next = "available";
      toggle.dataset.state = next;
      if (text) {
        text.textContent = next === "error" ? "资源维护 · 状态读取失败"
          : next === "available" ? "资源维护 · 有可用更新"
          : "资源维护";
      }
    }

    toggle.addEventListener("click", function () {
      var expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!expanded));
      topbar.classList.toggle("is-collapsed", expanded);
    });

    // 远程只读时整块维护区都不该出现，折叠按钮一并隐藏。
    toggle.hidden = !skIsLocal;
    topbar.classList.add("is-collapsed");
    syncState();

    // 更新坞是异步渲染的，状态点要跟着它变；只在展开时才需要重算，收起时也保持同步。
    var dock = $("#skUpdateDock");
    if (dock && typeof MutationObserver === "function") {
      new MutationObserver(syncState).observe(dock, {
        childList: true, subtree: true, attributes: true, attributeFilter: ["data-state"],
      });
    }
  }

  window.addEventListener("hashchange", function () { skRenderRoute(); });
  var sessionReady = readSessionLocal().then(function (local) {
    skIsLocal = local;
    root.dataset.remote = local ? "0" : "1";
    if (!local) return false;
    skSyncManagementTools(skStory.hidden ? "characters" : "story", !skCharDetail.hidden);
    $("#skDetailDownloads").hidden = false;
    $("#skTaskSettings").hidden = false;
    skUpdateDock = mountGameUpdateDock({
      game: SK_DL_GAME,
      container: $("#skUpdateDock"),
      onTasks: skOpenTaskSheet,
      onBatch: function () { skOpenBatchSheet(skStory && !skStory.hidden ? "chapters" : "units"); },
      onImport: skOpenImport,
      local: local,
    });
    return true;
  });
  // 折叠入口要等会话结果才知道该不该露出（远程只读时整块维护区都不出现）。
  // 单独挂在这句之后:启动段会被测试整段抽出来在沙箱里跑,
  // 那段里不能出现本文件其它函数的调用。注释里也别写出那两个字样,正则会把它算进去。
  skBoot(sessionReady).then(function () {
    void showLaunchNoticeOnce("tskx", { title: "闪耀星骑士", message: "本页只读取本机资源库；剧情、语音与立绘按已下载内容显示，缺文件会直接标出。剧情播放器是自制实现，可能与官方客户端有细微差异。R18 封面跟随主页的遮罩设置。", tone: "info", timeout: 10000 });
  });
  sessionReady.then(function () { skInitToolsToggle(); });
})();
