"""TSKX 单位资格：资源覆盖、客户端记录与同号角色章是独立的证据。"""

import re
from collections.abc import Mapping

from games.tskx.book_rules import character_id_for


_ID = re.compile(r"[1-9][0-9]*")
_CHAPTER = re.compile(r"Assets/Adventure/ImportChara/([1-9][0-9]*)\.chapter\.asset")
_ART_AVATAR = re.compile(
    r"Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*chara_([0-9]{7,})_2_1\.png"
)
_ART_STILL = re.compile(r"Assets/AssetBundles/Stills/st_([0-9]{7,})(?:/|$)")
_ART_SD = (
    re.compile(r"Assets/AssetBundles/CharactersSD/sd_([0-9]{7,})(?:/|\.png$)"),
    re.compile(r"Assets/AssetBundles/Sprites/Chara/(?:[^/]+/)*sd_([0-9]{7,})_[^/]+\.png"),
)
_CLIENT = {"picture-book", "unit-list", "legacy-client"}


def id_set(values):
    if not isinstance(values, list) or any(
        not isinstance(v, str) or not _ID.fullmatch(v) for v in values
    ) or len(set(values)) != len(values):
        return None
    return set(values)


def chapter_units(entries):
    """只读正式 ImportChara 资源键；分组标签、文件存在与否均不是判断依据。"""
    result = set()
    for entry in entries:
        if isinstance(entry, Mapping):
            kind, key = entry.get("kind"), entry.get("key")
        else:
            kind, key = getattr(entry, "kind", None), getattr(entry, "key", None)
        if kind == "story" and isinstance(key, str) and (match := _CHAPTER.fullmatch(key)):
            result.add(match[1])
    return result


def character_art_units(entries, *, official=None):
    """Return official units with both a solo avatar and still/SD artwork.

    ``Thumb_006`` 里混有杂兵图标与少量真实角色头像（例如只有这套图标的
    1004001）。默认不认这套头像；调用方传入官方单位表后，只对表内单位采用，
    再与 still/SD 美术取交集，避免把杂兵收进角色目录。
    """
    official_ids = {str(value) for value in official} if official is not None else None
    avatars = set()
    artwork = set()
    for entry in entries:
        if isinstance(entry, Mapping):
            kind, key = entry.get("kind"), entry.get("key")
        else:
            kind, key = getattr(entry, "kind", None), getattr(entry, "key", None)
        if not isinstance(key, str):
            continue
        if kind == "icon":
            if match := _ART_AVATAR.fullmatch(key):
                unit_id = match[1]
                if "Thumb_006" not in key.split("/") or (
                    official_ids is not None and unit_id in official_ids
                ):
                    avatars.add(unit_id)
            for pattern in _ART_SD[1:]:
                if match := pattern.fullmatch(key):
                    artwork.add(match[1])
        elif kind == "chara":
            if match := _ART_STILL.match(key):
                artwork.add(match[1])
            if match := _ART_SD[0].match(key):
                artwork.add(match[1])
    return avatars & artwork


def chapter_aliases(story):
    aliases = story.get("aliases") if isinstance(story, Mapping) else None
    if not isinstance(aliases, Mapping):
        return {}
    return {src: dst for src, dst in aliases.items() if isinstance(src, str)
            and isinstance(dst, str) and src and dst and src != dst}


def minimal_unit(unit_id, evidence):
    number = int(unit_id)
    return {**({"_catalog_discovered": True}
                if evidence in {"character-chapter", "character-art"} else {}),
            "unitId": number, "illustId": number,
            "characterId": character_id_for(number),
            "characterName": "", "characterNameKana": "", "fullName": "", "unitName": "",
            "rarity": 0, "maxRarity": 0, "attrType": 0, "camp": 0, "campName": "",
            "role": 0, "roleName": "", "attackType": 0, "voices": [], "unitEvidence": evidence}


def _community(source):
    text = str(source or "").strip().casefold()
    return "wiki" in text or "社区" in text or text in {"unit-titles.json", "roster.json", "community"}


def _client_evidence(row, source):
    evidence = row.get("unitEvidence")
    if isinstance(evidence, str) and evidence in _CLIENT:
        return evidence
    # 旧更新给图鉴原行也打过 _catalog_discovered；检查只有客户端表能给的字段。
    if (row.get("isGet") is True or {"isGet", "affiliationList", "profile"} <= row.keys()
            or any(type(row.get(k)) is int and row[k] > 0 for k in ("rarity", "maxRarity"))):
        return "legacy-client"
    # 早期简版离线图鉴没有稀有度。只兼容有来源且未标记为清单发现的图鉴行。
    if (source.get("kind") == "offline-picture-book" and not row.get("_catalog_discovered")
            and not evidence and row.get("unitName") and not _community(row.get("unitNameSource"))):
        return "legacy-client"
    return None


def qualified_rows(
    book, coverage, chapters, aliases, *, character_art: set[str] | None = None,
    discover=False, use_saved_chapters=True,
):
    """按单位逐行鉴别旧来源；新完整清单必须重新证明角色章，不能沿用过期章。"""
    source = book.get("source") if isinstance(book.get("source"), Mapping) else {}
    character_art = character_art or set()
    rows = {}
    blocked_art = set()
    for raw in book.get("units") or []:
        if not isinstance(raw, dict):
            continue
        uid = str(raw.get("unitId"))
        if (not _ID.fullmatch(uid) or uid in aliases or coverage is not None and uid not in coverage):
            continue
        if raw.get("_roster_discovered") or raw.get("implementationStatus") == "not_in_catalog":
            # 独立的章键可以另行证明单位；这条社区记录里的展示字段不能带进目录。
            blocked_art.add(uid)
            continue
        evidence = _client_evidence(raw, source)
        if not evidence and (uid in chapters or use_saved_chapters and raw.get("unitEvidence") == "character-chapter"):
            evidence = "character-chapter"
        if not evidence and uid in character_art and uid not in blocked_art:
            evidence = "character-art"
        if not evidence:
            continue
        row = {**raw, "unitEvidence": evidence}
        if row.get("characterId") is None:
            # 官方新单位只有章或美术佐证时没有角色号；按单位号补上，角色详情
            # 才能把同一角色的不同服装折进一个组，而不是每套服装单独成组。
            row["characterId"] = character_id_for(int(uid))
        row.pop("release", None)
        row.pop("implementationStatus", None)
        for key in ("unitName", "characterName", "characterNameKana", "fullName"):
            if _community(row.get(key + "Source")):
                row[key] = ""
                row.pop(key + "Source", None)
        rows[uid] = row
    if discover and coverage is not None:
        for uid in ((chapters | character_art) & coverage) - aliases.keys() - rows.keys():
            if uid in chapters:
                rows[uid] = minimal_unit(uid, "character-chapter")
            elif uid not in blocked_art:
                rows[uid] = minimal_unit(uid, "character-art")
    return rows
