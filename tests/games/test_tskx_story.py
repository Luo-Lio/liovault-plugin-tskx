"""剧情解析矩阵：列名、参数、标签、失败封闭、覆盖落盘及真实缓存。"""

from collections import Counter
from copy import deepcopy
import json
from pathlib import Path

import pytest

from core.library import report
from games.tskx import module


HEADER = [
    "Command", "Arg1", "Arg2", "Arg3", "Arg4", "Arg5", "Arg6", "Skin",
    "SpineAnim", "SpineSubAnim", "AnimCompType", "AnimSpd", "WaitType",
    "Text", "PageCtrl", "Voice", "WindowType",
]
KEY = "Adventure/ImportChara/test.chapter.asset"
UNVERIFIED_COMMANDS = [
    "BgEvent", "BgSe", "BgVoice", "StopBgSe", "StopBgVoice", "Param", "BgEventOff",
    "Ambience", "StopAmbience",
]
COMMANDS = [
    "CharacterOff", "Sprite", "Tween", "Se", "Wait", "FadeOut", "Bg", "FadeIn",
    "SpriteOff", "StopBgm", "Selection", "Bgm", "Shake", "EndScenario",
    "WaitCustom", "HideMessageWindow", "ShowMessageWindow", "BgOff", "StopSe",
    "ZoomCamera", "WaitInput", "Jump", "ImageEffect", "ImageEffectOff",
    "ChangeSoundVolume", *UNVERIFIED_COMMANDS,
]


def grid(rows, columns=None, name="g"):
    """构造手写表；Args: 数据行、表头、名称；Returns: grid；Raises: 无；复杂度 O(单元格数)。"""
    cells = [list(HEADER if columns is None else columns), *deepcopy(rows)]
    return {
        "name": name, "headerRow": 0,
        "rows": [{"rowIndex": i, "strings": values} for i, values in enumerate(cells)],
        "textLength": sum(len(s.encode("utf-16-le")) // 2 for row in cells for s in row),
    }


def asset(grids):
    """创建显式资源键与诊断接收器；Args: 表列表；Returns: StoryAsset；Raises: 无；复杂度 O(1)。"""
    return module.StoryAsset(KEY, {"importGridList": grids})


def test_empty_chapter_has_only_fixed_fields_and_is_not_playable():
    """捕获空章被误判可播；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    source = asset([])
    assert module.TskxModule().build_story(source) == {
        "schema": 1, "game": "tskx", "key": KEY, "instructions": [],
    }
    assert source.coverage.not_playable[KEY] == {"empty_chapter"}


@pytest.mark.parametrize("command", COMMANDS)
def test_each_recognized_command_preserves_every_named_column(command):
    """捕获指令漏列、错位或丢条件；Args: 已识别命令；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    values = [command, "target", "condition", "Chara1", "-250", "10", ".5",
              "face1", "wait", "weapon_0", "Keep", "1.2", "NoWait", "台词", "P", "v1", "w1"]
    rows = [values]
    if command in ("Jump", "Selection"):
        rows.append(["*target"])
    source = asset([grid(rows)])
    instruction = module.TskxModule().build_story(source)["instructions"][0]
    expected = ["target", "condition", "Chara1", "-250", "10", 0.5,
                "face1", "wait", "weapon_0", "Keep", "1.2", "NoWait", "台词", "P", "v1", "w1"]
    if command == "Bg":
        expected = ["target", 0.5, "condition", "Chara1", "-250", "10",
                    "face1", "wait", "weapon_0", "Keep", "1.2", "NoWait", "台词", "P", "v1", "w1"]
    elif command == "Wait":
        expected = [0.5, "target", "condition", "Chara1", "-250", "10",
                    "face1", "wait", "weapon_0", "Keep", "1.2", "NoWait", "台词", "P", "v1", "w1"]
    assert instruction == {"op": command.lower(), "args": expected, "line": 1}


@pytest.mark.parametrize("commands", [
    [], ["BgSe"], ["BgSe", "BgSe"], ["StopBgVoice", "BgEvent", "BgSe", "BgEvent"],
    list(reversed(UNVERIFIED_COMMANDS)),
])
def test_unverified_semantics_keep_instructions_and_report_one_sorted_command_set(commands):
    """捕获语义未验证命令被漏报、重复报告或阻断产物；Args: 0/1/多命令；Returns: 无；Raises: 断言失败；复杂度 O(命令数)。"""
    source = asset([grid([["WaitInput"], *[[command] for command in commands]])])
    result = module.TskxModule().build_story(source)
    assert result["instructions"] == [
        {"op": command.lower(), "args": [""] * 16, "line": line}
        for line, command in enumerate(["WaitInput", *commands], 1)
    ]
    expected_issues = [{"key": KEY, "grid": "", "line": None,
                        "reason": "command_semantics_unverified", "commands": sorted(set(commands))}] if commands else []
    assert source.coverage.issues == expected_issues
    assert source.coverage.not_playable == ({KEY: {"command_semantics_unverified"}} if commands else {})


def test_unverified_command_sets_are_chapter_scoped_even_with_shared_coverage():
    """捕获跨表漏汇总与跨章接收器串数据；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    coverage = report.StoryCoverage()
    chapters = [
        ("first", [grid([["BgVoice"], ["BgSe"]], name="a"), grid([["Param"], ["BgVoice"]], name="b")]),
        ("second", [grid([["BgEvent"]])]),
        ("third", [grid([["WaitInput"]])]),
    ]
    for key, grids in chapters:
        source = module.StoryAsset(key, {"importGridList": grids}, coverage)
        assert module.TskxModule().build_story(source)["key"] == key
    issues = [issue for issue in coverage.issues if issue["reason"] == "command_semantics_unverified"]
    assert issues == [
        {"key": "first", "grid": "", "line": None, "reason": "command_semantics_unverified",
         "commands": ["BgSe", "BgVoice", "Param"]},
        {"key": "second", "grid": "", "line": None, "reason": "command_semantics_unverified", "commands": ["BgEvent"]},
    ]
    assert coverage.not_playable == {
        "first": {"grid_order_unverified", "command_semantics_unverified"},
        "second": {"command_semantics_unverified"},
    }


def test_unverified_semantics_are_reported_alongside_fatal_errors():
    """捕获致命问题提前遮蔽语义诊断；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    source = asset([grid([["BgSe"], ["Mystery"]])])
    with pytest.raises(module.StoryParseError) as caught:
        module.TskxModule().build_story(source)
    assert [issue["reason"] for issue in caught.value.issues] == ["unknown_command"]
    assert caught.value.diagnostic_program["instructions"] == [{"op": "bgse", "args": [""] * 16, "line": 1}]
    assert {issue["reason"] for issue in source.coverage.issues} == {"unknown_command", "command_semantics_unverified"}
    assert source.coverage.not_playable[KEY] == {"unknown_command", "command_semantics_unverified"}


def test_text_keeps_speaker_voice_staging_and_empty_cells():
    """捕获空 Command 被当空行及台词附带立绘丢失；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["", "サーシャ-制服", "", "Chara1", "0", "", ".5",
                           "face1", "wait", "weapon_0", "", "", "", "台词", "", "v1"]])])
    assert module.TskxModule().build_story(source)["instructions"] == [{
        "op": "text", "args": ["サーシャ-制服", "台词", "v1", "", "Chara1", "0", "", 0.5,
                                 "face1", "wait", "weapon_0", "", "", "", "", ""], "line": 1,
    }]


@pytest.mark.parametrize("row,op,args", [
    ([""], "text", [""] * 16),
    ([], "text", [""] * 16),
    (["WaitInput"], "waitinput", [""] * 16),
    (["*start"], "label", ["start"]),
])
def test_short_and_empty_rows_have_explicit_normalization(row, op, args):
    """捕获长度 0/1 的行错位或静默消失；Args: 行与期望；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    assert module.TskxModule().build_story(asset([grid([row])]))["instructions"] == [
        {"op": op, "args": args, "line": 1},
    ]


@pytest.mark.parametrize("duration,expected", [(".5", 0.5), ("0", 0.0), ("", ""), ("12345", 12345.0)])
def test_duration_boundaries(duration, expected):
    """捕获 0 与空值混淆及小数漏解析；Args: 时长与期望；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    result = module.TskxModule().build_story(asset([grid([["Wait", "", "", "", "", "", duration]])]))
    assert result["instructions"] == [{"op": "wait", "args": [expected] + [""] * 15, "line": 1}]
    assert type(result["instructions"][0]["args"][0]) is type(expected)


@pytest.mark.parametrize("duration", ["bad", "NaN", "inf", "1e999"])
def test_invalid_duration_fails_with_original_line(duration):
    """捕获非数值及非有限时长被放行；Args: 非法时长；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    source = asset([grid([["Wait", "", "", "", "", "", duration]])])
    source.book["importGridList"][0]["rows"][1]["rowIndex"] = 92
    with pytest.raises(module.StoryParseError, match="92"):
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == "invalid_duration"


@pytest.mark.parametrize("duration,value", [("-1", -1.0), ("-.5", -0.5)])
def test_negative_duration_is_kept_and_flagged(duration, value):
    """捕获负时长被取绝对值/归零/判致命；Args: 负时长；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    source = asset([grid([["Tween", "", "", "", "", "", duration]])])
    result = module.TskxModule().build_story(source)
    assert result["instructions"] == [{"op": "tween", "args": [""] * 5 + [value] + [""] * 10, "line": 1}]
    assert source.coverage.issues == [{"key": KEY, "grid": "g", "line": 1,
                                       "reason": "negative_duration", "op": "tween", "value": duration}]
    assert source.coverage.not_playable == {KEY: {"negative_duration"}}


@pytest.mark.parametrize("columns,row,want", [
    (HEADER[:-1], ["WaitInput"], {"op": "waitinput", "args": [""] * 16, "line": 1}),
    (["Text", "Voice", "Command", "Arg6", "Arg1", ""], ["文", "v", "", ".5", "名", ""],
     {"op": "text", "args": ["名", "文", "v", "", "", "", "", 0.5] + [""] * 8, "line": 1}),
    (["Command", "", "Arg1", "Arg6"], ["Bg", "", "bg1", ".5"],
     {"op": "bg", "args": ["bg1", 0.5] + [""] * 14, "line": 1}),
])
def test_column_names_control_mapping_not_positions(columns, row, want):
    """捕获硬编码列号、空列及 16 列表头拒绝；Args: 手写表头、行和期望；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    assert module.TskxModule().build_story(asset([grid([row], columns)]))["instructions"] == [want]


@pytest.mark.parametrize("tail", [[], [""], ["", ""], [""] * 239])
def test_empty_tail_cells_are_diagnostic_only(tail):
    """捕获边界行长误报或空填充阻断产物；Args: 0/1/多空尾列；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["Bg", "bg1"] + [""] * 15 + tail])])
    source.book["importGridList"][0]["rows"][1]["rowIndex"] = 83
    result = module.TskxModule().build_story(source)
    assert result["instructions"] == [{"op": "bg", "args": ["bg1"] + [""] * 15, "line": 83}]
    assert source.coverage.issues == ([{"key": KEY, "grid": "g", "line": 83,
                                       "reason": "row_padding", "row_columns": 17 + len(tail)}] if tail else [])
    # 空填充不含信息，只如实记录，不得把"不可播"这个信号稀释掉。
    assert source.coverage.not_playable == {}


@pytest.mark.parametrize("tail", [["extra"], ["extra", ""], ["", "extra"], ["", "extra", ""],
                                  [""] * 238 + ["extra"], [" "]])
def test_nonempty_tail_cells_remain_fatal_and_preserve_raw_columns(tail):
    """捕获首/中/尾溢出值或空格被静默吞掉；Args: 非空尾列；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["Bg", "bg1"] + [""] * 15 + tail])])
    with pytest.raises(module.StoryParseError) as caught:
        module.TskxModule().build_story(source)
    result = caught.value.diagnostic_program
    assert result["instructions"] == [{"op": "bg", "args": ["bg1"] + [""] * 15, "line": 1}]
    issue = source.coverage.issues[0]
    assert (issue["reason"], issue["line"], issue["header_columns"], issue["row_columns"]) == (
        "row_overflow", 1, 17, 17 + len(tail),
    )
    assert issue["nonempty_columns"][:2] == [
        {"index": 0, "name": "Command", "value": "Bg"}, {"index": 1, "name": "Arg1", "value": "bg1"},
    ]
    assert issue["extra_nonempty_columns"] == [
        {"index": 17 + index, "name": "", "value": value} for index, value in enumerate(tail) if value
    ]
    assert source.coverage.not_playable[KEY] == {"row_overflow"}


def test_tail_repeating_the_text_column_is_diagnostic_only():
    """捕获把「表尾多留一份改写稿」当成致命溢出、整章拒绝编译；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(单元格数)。"""
    # 真实形态取自 SubjugationEventScenario0005 / Subjugation000501 第 44 行:
    # 第 14 行文本是「…ましょう」,第 19 列多留了一份「…なさい」的改写稿。
    text = "「目に見える動きだけでなく、相手の考えも読むように心がけましょう。俯瞰するとは物理的にではなく、神の視点から状況を見ること」"
    revised = "「目に見える動きだけでなく、相手の考えも読むように心がけなさい。俯瞰するとは物理的にではなく、神の視点から状況を見ること」"
    row = ["", "キリカ-戦闘服", "", "", "", "", "", "face1", "", "", "", "", "",
           text, "", "a012_005_000010", "", "", revised]
    source = asset([grid([row])])
    result = module.TskxModule().build_story(source)
    instruction = result["instructions"][0]
    assert instruction["op"] == "text"
    assert instruction["args"][1] == text
    assert [issue["reason"] for issue in source.coverage.issues] == ["row_overflow_duplicate_text"]
    assert KEY not in source.coverage.not_playable


def test_tail_with_an_unrelated_value_stays_fatal():
    """捕获把可能整体右移的行当成重复台词放行；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(单元格数)。"""
    row = ["", "キリカ-戦闘服", "", "", "", "", "", "face1", "", "", "", "", "",
           "台词", "", "a012_005_000010", "", "", "a012_005_000011"]
    source = asset([grid([row])])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert source.coverage.not_playable[KEY] == {"row_overflow"}


@pytest.mark.parametrize("columns,reason", [
    (["Command", "Bogus"], "unknown_header"),
    (["Command", "Arg1", "Arg1"], "duplicate_header"),
    (["Text"], "missing_command_header"),
    ([], "missing_command_header"),
])
def test_unknown_or_ambiguous_header_is_fail_closed(columns, reason):
    """捕获未知表头猜读和重复列覆盖；Args: 表头与原因；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["WaitInput"]], columns, "bad-grid")])
    with pytest.raises(module.StoryParseError, match="bad-grid") as caught:
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == reason
    assert caught.value.diagnostic_program["instructions"] == []
    if reason == "unknown_header":
        assert source.coverage.issues[0]["column"] == "Bogus"


def test_unknown_commands_are_all_reported_and_never_emitted():
    """捕获未知指令跳过或只报首条而遗漏后续表；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    source = asset([grid([["UnknownEvent"], ["Mystery"], ["WaitInput"]])])
    with pytest.raises(module.StoryParseError, match="UnknownEvent.*1") as caught:
        module.TskxModule().build_story(source)
    assert [(x["command"], x["line"]) for x in source.coverage.issues] == [("UnknownEvent", 1), ("Mystery", 2)]
    assert caught.value.diagnostic_program["instructions"] == [
        {"op": "waitinput", "args": [""] * 16, "line": 3},
    ]


def test_bad_header_does_not_hide_raw_row_overflow():
    """捕获坏表头遮蔽长行诊断；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(单元格数)。"""
    source = asset([grid([["WaitInput", "opaque", "extra"]], ["Command", "Bad"])])
    with pytest.raises(module.StoryParseError) as caught:
        module.TskxModule().build_story(source)
    assert {issue["reason"] for issue in source.coverage.issues} == {"unknown_header", "row_overflow"}
    assert caught.value.diagnostic_program["instructions"] == []
    assert source.coverage.issues[1]["extra_nonempty_columns"] == [{"index": 2, "name": "", "value": "extra"}]


def test_bad_header_does_not_hide_row_padding():
    """捕获坏表头下的空尾列被误记为致命溢出；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["WaitInput", "opaque", ""]], ["Command", "Bad"])])
    with pytest.raises(module.StoryParseError) as caught:
        module.TskxModule().build_story(source)
    assert [issue["reason"] for issue in caught.value.issues] == ["unknown_header"]
    assert {issue["reason"] for issue in source.coverage.issues} == {"unknown_header", "row_padding"}
    assert caught.value.diagnostic_program["instructions"] == []


def test_header_only_grid_is_also_an_empty_chapter():
    """捕获只有表头的章被误判可播；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([])])
    assert module.TskxModule().build_story(source)["instructions"] == []
    assert source.coverage.not_playable[KEY] == {"empty_chapter"}


@pytest.mark.parametrize("tail", [[], [""] * 3])
def test_unnamed_nonempty_cell_is_not_silently_dropped(tail):
    """捕获无名列数据因尾部空填充被放行；Args: 空尾列；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    source = asset([grid([["WaitInput", "opaque", *tail]], ["Command", ""])])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    unnamed = next(issue for issue in source.coverage.issues if issue["reason"] == "unnamed_column_data")
    assert unnamed["nonempty_columns"] == [{"index": 1, "name": "", "value": "opaque"}]
    assert KEY in source.coverage.not_playable


def test_text_length_counts_header_all_columns_and_utf16_units():
    """捕获只数台词或漏表头；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(单元格数)。"""
    source = asset([grid([["", "😀"]], ["Command", "Text"])])
    source.book["importGridList"][0]["textLength"] = 13  # Command 7、Text 4、代理对 2。
    result = module.TskxModule().build_story(source)
    assert result["instructions"][0]["args"][:3] == ["", "😀", ""]
    assert source.coverage.text_lengths == [{"key": KEY, "grid": "g", "expected": 13, "actual": 13, "matches": True}]


@pytest.mark.parametrize("declared", [0, 1, None, -1])
def test_text_length_mismatch_or_missing_is_fatal(declared):
    """捕获长度对账被忽略；Args: 错误声明；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    source = asset([grid([["WaitInput"]])])
    source.book["importGridList"][0]["textLength"] = declared
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == "text_length_mismatch"
    assert source.coverage.text_lengths[0]["matches"] is False


@pytest.mark.parametrize("count", [1, 2, 4])
def test_duplicate_labels_and_targets_are_scoped_to_their_grid(count):
    """捕获跨 grid 标签冲突与跳转误绑；Args: 表数；Returns: 无；Raises: 断言失败；复杂度 O(表数)。"""
    source = asset([grid([["*same"], ["Jump", "*same"], ["Selection", "same"]], name=f"g{i}") for i in range(count)])
    result = module.TskxModule().build_story(source)
    expected = {f"g{i}#same" for i in range(count)} if count > 1 else {"same"}
    for op in ("label", "jump", "selection"):
        assert {ins["args"][0] for ins in result["instructions"] if ins["op"] == op} == expected
    assert all(ins["line"] in (1, 2, 3) for ins in result["instructions"])
    assert ("grid_order_unverified" in source.coverage.not_playable.get(KEY, set())) is (count > 1)


def test_unique_cross_grid_target_resolves_without_claiming_playback_order():
    """捕获唯一跨表目标漏解析；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    source = asset([grid([["Jump", "*destination"]], name="a"), grid([["*destination"]], name="b")])
    result = module.TskxModule().build_story(source)
    assert {(ins["op"], ins["args"][0]) for ins in result["instructions"]} == {("jump", "destination"), ("label", "destination")}
    assert source.coverage.not_playable[KEY] == {"grid_order_unverified"}


@pytest.mark.parametrize("grids,reason", [
    ([grid([["Jump", "missing"]])], "unresolved_label"),
    ([grid([["*"]])], "empty_label"),
    ([grid([["*same"], ["*same"]])], "duplicate_label"),
    ([grid([["Jump", "same"]], name="a"), grid([["*same"]], name="b"), grid([["*same"]], name="c")], "ambiguous_label"),
    ([grid([["*a"]], name="g"), grid([["*b"]], name="g")], "duplicate_grid"),
])
def test_bad_label_resolution_is_fail_closed(grids, reason):
    """捕获缺失、歧义与重复标签；Args: 表与原因；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    source = asset(deepcopy(grids))
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert reason in {issue["reason"] for issue in source.coverage.issues}


@pytest.mark.parametrize("bad", ["", {}, [], 0])
def test_invalid_carrier_is_explicitly_rejected(bad):
    """捕获无资源键输入伪装为空章；Args: 非法载体；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    with pytest.raises(TypeError):
        module.TskxModule().build_story(bad)


def test_none_keeps_legacy_missing_asset_failure():
    """保护 M1 注册探针的 None 调用；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    with pytest.raises(NotImplementedError):
        module.TskxModule().build_story(None)


def test_parser_does_not_mutate_book_and_line_is_original_row_index():
    """捕获原始表被改写或行号被重编号；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(表大小)。"""
    source = asset([grid([["WaitInput"]])])
    source.book["importGridList"][0]["rows"][1]["rowIndex"] = 123
    original = deepcopy(source.book)
    assert module.TskxModule().build_story(source)["instructions"][0]["line"] == 123
    assert source.book == original


@pytest.mark.parametrize("key,book,coverage", [
    ("", {"importGridList": []}, "valid"),
    (None, {"importGridList": []}, "valid"),
    (KEY, None, "valid"),
    (KEY, {}, "valid"),
    (KEY, {"importGridList": None}, "valid"),
    (KEY, {"importGridList": {}}, "valid"),
    (KEY, {"importGridList": []}, None),
])
def test_carrier_field_boundaries_are_validated(key, book, coverage):
    """捕获载体字段的空值、null 与错类型；Args: 非法字段；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    receiver = report.StoryCoverage() if coverage == "valid" else coverage
    with pytest.raises(TypeError):
        module.TskxModule().build_story(module.StoryAsset(key, book, receiver))


@pytest.mark.parametrize("raw", [None, [], {}, {"name": "", "rows": []}, {"name": "g", "rows": None}])
def test_bad_grid_structure_is_reported(raw):
    """捕获坏表结构被假装为空表；Args: 非法表；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    source = asset([raw])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == "invalid_grid"


@pytest.mark.parametrize("row", [None, {}, {"rowIndex": -1, "strings": []},
                                {"rowIndex": True, "strings": []}, {"rowIndex": 1, "strings": None},
                                {"rowIndex": 1, "strings": [None]}])
def test_bad_row_structure_is_reported(row):
    """捕获坏行与 null 单元格被隐式转字符串；Args: 非法行；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    table = grid([])
    table["rows"].append(row)
    source = asset([table])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == "invalid_grid"


@pytest.mark.parametrize("header_row", [None, -1, True, 2, 9999])
def test_invalid_header_row_index_is_fail_closed(header_row):
    """捕获负数索引回绕及坏表头下标；Args: 非法下标；Returns: 无；Raises: 断言失败；复杂度 O(列数)。"""
    table = grid([["WaitInput"]])
    table["headerRow"] = header_row
    source = asset([table])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    assert source.coverage.issues[0]["reason"] == "invalid_header_row"


def test_header_need_not_be_first_row_and_zero_line_is_preserved():
    """捕获表头下标与 rowIndex 混用；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    table = grid([["Command", "Arg6"], ["Wait", ".5"]], columns=["metadata"])
    table["headerRow"] = 1
    table["rows"][2]["rowIndex"] = 0
    result = module.TskxModule().build_story(asset([table]))
    assert result["instructions"] == [{"op": "wait", "args": [0.5] + [""] * 15, "line": 0}]


def test_label_payload_and_namespace_collision_are_rejected():
    """捕获标签附带字段被吞及拼接后标签重名；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    source = asset([grid([["*b#x", "payload"]], name="a"), grid([["*b#x"]], name="z"),
                    grid([["*x"]], name="a#b"), grid([["*x"]], name="y")])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    reasons = {issue["reason"] for issue in source.coverage.issues}
    assert "unsupported_label_fields" in reasons
    assert "label_collision" in reasons


def test_ops_extension_exists_for_story_only_and_matches_source_columns():
    """捕获只有剧情时漏扩展及参数声明偏移；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(指令数)。"""
    ext = module.build_viewer_ext([{"key": KEY, "kind": "story"}])
    assert ext["pictureBook"] == {"groups": []}
    assert set(ext["ops"]) == {c.lower() for c in COMMANDS} | {"text", "label"}
    assert ext["ops"]["bg"]["args"][:2] == ["Arg1", "Arg6"]
    assert ext["ops"]["text"]["args"][:3] == ["Arg1", "Text", "Voice"]
    assert ext["ops"]["wait"]["types"][0] == "number|empty-string"
    assert ext["ops"]["selection"]["types"][0] == "label"
    assert ext["ops"]["label"] == {"args": ["label"], "types": ["label"]}
    ext["ops"]["sprite"]["args"].clear()
    assert len(module.TskxModule().build_viewer_ext([{"key": KEY, "kind": "story"}])["ops"]["sprite"]["args"]) == 16


def test_ops_types_and_positions_describe_the_actual_instruction_values():
    """捕获扩展数据与实际参数偏离；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(指令数 × 列数)。"""
    ext = module.build_viewer_ext([{"key": KEY, "kind": "story"}])
    rows = [[command, "target", "c2", "c3", "c4", "c5", ".5", "c7", "c8", "c9", "c10", "c11", "c12", "c13", "c14", "c15", "c16"]
            for command in COMMANDS]
    rows.extend([["*target"], ["", "speaker", "c2", "c3", "c4", "c5", ".5", "c7", "c8", "c9", "c10", "c11", "c12", "text", "c14", "voice", "c16"]])
    program = module.TskxModule().build_story(asset([grid(rows)]))
    for instruction, row in zip(program["instructions"], rows, strict=True):
        declaration = ext["ops"][instruction["op"]]
        assert len(declaration["args"]) == len(declaration["types"]) == len(instruction["args"])
        for field_name, field_type, actual in zip(declaration["args"], declaration["types"], instruction["args"], strict=True):
            if field_name == "label":
                assert actual == "target" and field_type == "label"
            elif field_name == "Arg6":
                assert actual == 0.5 and field_type == "number|empty-string"
            else:
                assert actual == row[HEADER.index(field_name)]


def test_story_coverage_merges_existing_not_playable_and_keeps_schema_one(tmp_path):
    """捕获解析问题未落盘、旧字段丢失或不可播键未合并；Args: 临时目录；Returns: 无；Raises: 断言失败；复杂度 O(报告大小)。"""
    source = asset([grid([["Bogus"]], name="a"), grid([["WaitInput"]], name="b")])
    with pytest.raises(module.StoryParseError):
        module.TskxModule().build_story(source)
    path = report.write_coverage_report(tmp_path / "reports/coverage.json", "tskx", "g1", [], [], [], 0,
                                      ["existing", KEY], story_coverage=source.coverage)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["schema"] == 1
    assert doc["not_playable"] == sorted(["existing", KEY])
    assert doc["not_playable_reasons"][KEY] == ["grid_order_unverified", "unknown_command"]
    assert doc["story_issues"] == source.coverage.issues
    assert len(doc["story_text_lengths"]) == 2


@pytest.mark.parametrize("row,columns,reason,details,blocking", [
    (["BgSe"], ["Command"], "command_semantics_unverified", {"commands": ["BgSe"]}, True),
    (["WaitInput", ""], ["Command"], "row_padding", {"row_columns": 2}, False),
])
def test_nonfatal_diagnostics_are_serialized_without_losing_programs(tmp_path, row, columns, reason, details, blocking):
    """捕获新增非致命诊断在报告里漏失或误标不可播；Args: 临时目录、行、表头及期望；Returns: 无；Raises: 断言失败；复杂度 O(报告大小)。"""
    source = asset([grid([row], columns)])
    assert len(module.TskxModule().build_story(source)["instructions"]) == 1
    path = report.write_coverage_report(tmp_path / "coverage.json", "tskx", "", [], [], [], 0, [],
                                       story_coverage=source.coverage)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["story_issues"] == [{"key": KEY, "grid": "" if reason == "command_semantics_unverified" else "g",
                                    "line": None if reason == "command_semantics_unverified" else 1,
                                    "reason": reason, **details}]
    assert doc["not_playable_reasons"] == ({KEY: [reason]} if blocking else {})
    assert doc["not_playable"] == ([KEY] if blocking else [])


@pytest.fixture(scope="module")
def real_story_assets():
    """读取缓存并显式关联章节键与 book；Args: 无；Returns: 剧情载体列表；Raises: 缺缓存 skip，坏包原错；复杂度 O(bundle 大小)。"""
    path = (
        Path(__file__).resolve().parents[3]
        / "data/cache/tskx/bundle/2df5c5b8613a37397a852e06700ea300.bundle"
    )
    if not path.is_file():
        pytest.skip("缺真实剧情缓存 2df5c5b8613a37397a852e06700ea300.bundle")
    import UnityPy

    env = UnityPy.load(path.read_bytes())
    trees = {obj.path_id: obj.read_typetree() for obj in env.objects if obj.type.name == "MonoBehaviour"}
    keys = {}
    for key, obj in env.container.items():
        chapter = trees[obj.path_id]
        if key.endswith(".chapter.asset"):
            for pointer in chapter["dataList"]:
                assert pointer["m_FileID"] == 0
                keys.setdefault(pointer["m_PathID"], []).append(key)
    coverage = report.StoryCoverage()
    return [module.StoryAsset(sorted(keys[pid])[0], tree, coverage)
            for pid, tree in trees.items() if "importGridList" in tree]


def test_real_bundle_returns_every_chapter_with_complete_instructions_and_diagnostics(real_story_assets, tmp_path):
    """真实矩阵捕获漏表、丢指令及误判空填充；Args: 缓存载体、临时目录；Returns: 无；Raises: 断言失败；复杂度 O(单元格数)。"""
    coverage = real_story_assets[0].coverage
    programs = [module.TskxModule().build_story(source) for source in real_story_assets]
    chapter_count = len(programs)
    assert chapter_count == len(real_story_assets) >= 288
    # 官方包可能补充文本长度记录;这里只保留历史下限,避免把合法新增条目误判为回归。
    assert len(coverage.text_lengths) >= 1438
    assert all(item["matches"] for item in coverage.text_lengths)
    reasons = Counter(issue["reason"] for issue in coverage.issues)
    assert reasons["unknown_header"] == 0
    assert reasons["unknown_command"] == 0
    assert reasons["row_overflow"] == 0  # 独立扫描原表：此 bundle 的超出部分全部为空。
    padding = [issue for issue in coverage.issues if issue["reason"] == "row_padding"]
    # 数值随官方剧情包版本走：2026-11-02 换包后由 9,553 涨到 10,543；2026-11-13
    # 官方在同一包内新增 1004007、1122002 两章后升到 11,193（章节 292 → 294，
    # 行数与指令数同比增加）。2026-11-23 下载 1069003 后同一包新增 5 集 753 条，
    # bgevent/bgvoice/stopbgvoice 各多 6/3/1 条，总指令 223,076 → 223,829。
    # 2026-12-01 官方清单 `3148268e` 再换剧情包：章节 294 → 298，padding 11,193 →
    # 11,861，总指令 223,829 → 226,314。上游再更新时按同一口径重量，不要放宽成区间。
    assert len(padding) == 11861 > 0
    assert sum(item["row_columns"] in (253, 256) for item in padding) == 58
    assert reasons["command_semantics_unverified"] == chapter_count
    unverified_names = {command.lower() for command in UNVERIFIED_COMMANDS}
    unverified_ops = Counter(instruction["op"] for program in programs for instruction in program["instructions"]
                             if instruction["op"] in unverified_names)
    assert unverified_ops == {"bgevent": 1710, "bgse": 1692, "bgvoice": 1023, "stopbgse": 388,
                              "stopbgvoice": 386, "param": 2, "bgeventoff": 2}
    assert sum(len(program["instructions"]) for program in programs) == 226314  # 全部数据行，无静默丢行。
    assert all(set(program) == {"schema", "game", "key", "instructions"} for program in programs)
    assert len(coverage.not_playable) == chapter_count
    assert sum("grid_order_unverified" in reasons for reasons in coverage.not_playable.values()) == chapter_count
    assert sum("command_semantics_unverified" in reasons for reasons in coverage.not_playable.values()) == chapter_count
    # 空填充只记录、不标不可播：未实测语义与 grid 顺序才是阻断项。
    assert sum("row_padding" in reasons for reasons in coverage.not_playable.values()) == 0
    output = report.write_coverage_report(tmp_path / "coverage.json", "tskx", "", [], [], [], 0, [], story_coverage=coverage)
    assert len(json.loads(output.read_text(encoding="utf-8"))["not_playable"]) == chapter_count


def test_grid_key_orders_by_number_not_text():
    """捕获序号跨位数时按字典序排序；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(1)。"""
    names = ["a.xls:Ch2", "a.xls:Ch10", "a.xls:Ch1"]
    assert sorted(names, key=module._story_grid_key) == ["a.xls:Ch1", "a.xls:Ch2", "a.xls:Ch10"]


def test_grids_follow_sheet_number_not_lexicographic_order():
    """捕获表顺序被字典序颠倒导致指令流乱序；Args: 无；Returns: 无；Raises: 断言失败；复杂度 O(行数)。"""
    # 字典序会把 Ch100200210 排在 Ch10020022 之前，数值顺序相反。
    early = grid([["Wait", "", "", "", "", "", "0.5"]], name="s.xls:Ch10020022")
    late = grid([["Wait", "", "", "", "", "", "0.25"]], name="s.xls:Ch100200210")
    program = module.TskxModule().build_story(asset([late, early]))
    assert [item["args"][0] for item in program["instructions"]] == [0.5, 0.25]
