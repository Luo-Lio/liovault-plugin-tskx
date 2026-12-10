from __future__ import annotations

from types import SimpleNamespace
from dataclasses import replace

from core.library.schema import IndexEntry
from games.tskx.import_package import merge_book, scan


def _icon(unit_id: str) -> IndexEntry:
    return IndexEntry(
        key=f"Assets/AssetBundles/Sprites/Chara/Thumb_001/chara_{unit_id}_2_1.png",
        kind="icon",
        group=f"chara_{unit_id}_2_1",
        tags=[],
        files=[],
        source_bundles=[],
        depends_on=[],
        complete=True,
        ext={},
    )


class _Reader:
    derived = {"book": "derived/book.json", "story": "derived/story.json"}

    def __init__(self, book: dict):
        self.documents = {
            "derived/book.json": book,
            "derived/story.json": {
                "schema": 1,
                "source": {"game": "tskx"},
                "chapters": [],
                "episodes": [],
                "libraryOnly": [],
                "main": {"parts": []},
                "event": {"events": []},
                "chara": {"characters": []},
            },
        }

    def read_json(self, path: str, _label: str) -> dict:
        return self.documents[path]


def _book(units: list[dict], official_ids=None) -> dict:
    source = {"game": "tskx"}
    if official_ids is not None:
        source["officialUnitIds"] = official_ids
    return {
        "schema": 1,
        "source": source,
        "units": units,
        "characters": [],
        "camps": [],
    }


def test_scan_limits_candidates_to_valid_official_unit_ids():
    book = _book([
        {"unitId": 1001001, "characterName": "Official", "unitEvidence": "picture-book"},
        {"unitId": 600102, "characterName": "Community", "_roster_discovered": True},
    ], ["1001001"])

    result = scan(_Reader(book), SimpleNamespace(entries=[]))

    assert [row["id"] for row in result["characters"]] == ["1001001"]


def test_empty_official_coverage_is_authoritative_for_scan():
    book = _book([
        {"unitId": 1001001, "characterName": "No longer official", "_catalog_discovered": True},
    ], [])

    result = scan(_Reader(book), SimpleNamespace(entries=[]))

    assert result["characters"] == []


def test_scan_without_valid_official_coverage_drops_roster_and_non_catalog_units():
    book = _book([
        {"unitId": 1001001, "characterName": "Regular", "unitEvidence": "picture-book"},
        {"unitId": 600102, "characterName": "Community", "_roster_discovered": True},
        {
            "unitId": 1001003,
            "characterName": "Not official",
            "_catalog_discovered": True,
            "implementationStatus": "not_in_catalog",
        },
    ], ["1001001", "unknown"])

    result = scan(_Reader(book), SimpleNamespace(entries=[]))

    assert [row["id"] for row in result["characters"]] == ["1001001"]


def test_merge_book_uses_local_official_coverage_and_preserves_it():
    package = _book([
        {"unitId": 1001001, "characterName": "Official", "_catalog_discovered": True, "isGet": True},
        {"unitId": 1001002, "characterName": "Unlisted", "_catalog_discovered": True},
        {"unitId": 1001003, "characterName": "Not official", "_catalog_discovered": True,
         "implementationStatus": "not_in_catalog"},
    ], ["bad-id"])
    local = _book([
        {"unitId": 600102, "characterName": "Community", "_roster_discovered": True},
    ], ["1001001"])

    result = merge_book(package, local, [_icon("1001001"), _icon("1001002"), _icon("1001003")])

    assert result["units"] == []  # 旧本机册只有社区行，不能由旧包扩大资格。
    assert result["source"]["officialUnitIds"] == ["1001001"]


def test_merge_book_prefers_current_local_official_coverage():
    package = _book([
        {"unitId": 1001001, "characterName": "Stale package", "_catalog_discovered": True},
        {"unitId": 1001002, "characterName": "Current official", "_catalog_discovered": True, "rarity": 3},
    ], ["1001001"])
    local = _book([
        {"unitId": 1001002, "characterName": "Current official", "_catalog_discovered": True, "rarity": 3},
    ], ["1001002"])

    result = merge_book(
        package, local, [_icon("1001001"), _icon("1001002")]
    )

    assert [row["unitId"] for row in result["units"]] == [1001002]
    assert result["source"]["officialUnitIds"] == ["1001002"]


def test_merge_book_keeps_local_official_fields_over_package_roster_row():
    package = _book([
        {
            "unitId": 1001001,
            "characterName": "Community name",
            "unitName": "Community title",
            "_roster_discovered": True,
        },
    ], ["1001001"])
    local = _book([
        {
            "unitId": 1001001,
            "characterName": "Local official name",
            "unitName": "Local official title",
            "unitEvidence": "picture-book",
            "_catalog_discovered": True,
        },
    ], ["1001001"])

    result = merge_book(package, local, [_icon("1001001")])

    assert result["units"] == [{**local["units"][0], "characterId": 1}]


def test_merge_book_does_not_use_package_roster_fields_without_local_unit_row():
    package = _book([
        {
            "unitId": 1001001,
            "characterName": "Community name",
            "unitName": "Community title",
            "_roster_discovered": True,
        },
    ], ["1001001"])
    local = _book([], ["1001001"])

    result = merge_book(package, local, [_icon("1001001")])

    assert result["units"] == []
    assert result["source"]["officialUnitIds"] == ["1001001"]


def test_empty_local_coverage_takes_precedence_over_package_coverage():
    package = _book([
        {"unitId": 1001001, "characterName": "No longer official", "_catalog_discovered": True},
    ], ["1001001"])
    local = _book([
        {"unitId": 1001001, "characterName": "Stale local", "_catalog_discovered": True},
    ], [])

    result = merge_book(package, local, [_icon("1001001")])

    assert result["units"] == []
    assert result["source"]["officialUnitIds"] == []


def test_package_evidence_cannot_broaden_explicit_local_qualification():
    ids = ["1001001", "1001002", "1001003"]
    local = _book([{"unitId": 1001001, "isGet": True}], ids)
    local["source"]["qualifiedUnitIds"] = ["1001001"]
    package = _book([
        {"unitId": 1001001, "characterName": "社区", "_roster_discovered": True},
        {"unitId": 1001002, "isGet": True},
        {"unitId": 1001003, "_catalog_discovered": True, "voices": [{"id": "test"}]},
    ], ids)
    result = merge_book(package, local, [_icon(i) for i in ids])
    assert [r["unitId"] for r in result["units"]] == [1001001]
    assert "社区" not in str(result)
    assert result["source"]["qualifiedUnitIds"] == ["1001001"]
    assert [r["id"] for r in scan(_Reader(package), SimpleNamespace(entries=[]))["characters"]] == ["1001002"]


def test_package_can_recover_exact_chapter_missing_from_old_book_but_not_an_alias():
    ids = ["234501", "234502", "234503"]
    entries = [replace(_icon(i), key=f"Assets/Adventure/ImportChara/{i}.chapter.asset", kind="story", group=i)
               for i in ids]
    book = _book([], ids)
    reader = _Reader(book)
    reader.documents["derived/story.json"]["aliases"] = {"234501": "234502"}
    scan_ids = [r["id"] for r in scan(reader, SimpleNamespace(entries=entries))["characters"]]
    assert set(scan_ids) == {"234502", "234503"}
    assert {str(r["unitId"]) for r in merge_book(book, None, entries, aliases={"234501": "234502"})["units"]} == set(scan_ids)


def test_missing_coverage_does_not_promote_roster_row_using_partial_index():
    uid = "123456"
    chapter = replace(_icon(uid), key=f"Assets/Adventure/ImportChara/{uid}.chapter.asset", kind="story", group=uid)
    book = _book([{"unitId": int(uid), "_roster_discovered": True, "characterName": "社区"}])
    assert merge_book(book, None, [chapter])["units"] == []


def test_old_package_cannot_enlarge_pre_migration_local_qualified_range():
    ids = ["123401", "123402", "123403"]
    local = _book([{"unitId": 123401, "isGet": True}], ids)
    package = _book([{"unitId": 123402, "isGet": True}], ids)
    chapter = replace(_icon(ids[2]), key=f"Assets/Adventure/ImportChara/{ids[2]}.chapter.asset", kind="story", group=ids[2])
    merged = merge_book(package, local, [_icon(ids[1]), chapter])
    assert merged["source"]["qualifiedUnitIds"] == [ids[0]]
    assert [r["unitId"] for r in merged["units"]] == [123401]
