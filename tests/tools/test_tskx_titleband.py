"""``tools/tskx_titleband.py`` 的单元测试:标题卡文案拆分与规格形状。

不连客户端、不读真包:文案解析是纯函数;规格形状用一份合成文档校验字段契约,
真实导出的取证(6 个文件、5 张图)在交付说明里标明,不进单测。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.tskx_titleband import LABEL_NODES, TITLE_NODES, VARIANTS, parse_title  # noqa: E402


def test_parse_title_三段拆成集数标题与变体() -> None:
    assert parse_title("第１話,フィオナ会長の弱点？,P") == {
        "label": "第１話", "title": "フィオナ会長の弱点？", "variant": "P",
    }
    assert parse_title("第２話,会長のお買い物,B") == {
        "label": "第２話", "title": "会長のお買い物", "variant": "B",
    }


def test_parse_title_未知变体按蓝色套() -> None:
    assert parse_title("第３話,タイトル,z")["variant"] == "B"
    # 两段(没有变体列)也按蓝色套。
    assert parse_title("第４話,タイトル")["variant"] == "B"


def test_parse_title_多余逗号不进入标题() -> None:
    assert parse_title("第５話,タイトル,P,補足") == {
        "label": "第５話", "title": "タイトル", "variant": "P",
    }


@pytest.mark.parametrize("raw", ["", "   ", ",,", ",P", ",タイトル"])
def test_parse_title_缺集数标签时不出卡片(raw: str) -> None:
    assert parse_title(raw) is None


def test_parse_title_只有集数也算合法文案() -> None:
    assert parse_title("第１話") == {"label": "第１話", "title": "", "variant": "B"}
    assert parse_title(" 第１話 , , P ") == {"label": "第１話", "title": "", "variant": "P"}


def test_变体表覆盖预制件的两套文本节点() -> None:
    assert VARIANTS == ("B", "P")
    assert set(LABEL_NODES) == set(VARIANTS)
    assert set(TITLE_NODES) == set(VARIANTS)
    # 两套节点不能重名,否则前端按名字取节点会取错。
    assert LABEL_NODES["B"] != TITLE_NODES["B"]
    assert LABEL_NODES["P"] != TITLE_NODES["P"]
