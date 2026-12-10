# -*- coding: utf-8 -*-
"""TSKX 剧本目录标题只能使用人读标题段。"""

import pytest

from tools.add_story import extract_title


@pytest.mark.parametrize("title_line", ["第１話", "第１話,,P", "第１話,P"])
def test_extract_title_does_not_use_episode_number_as_title(title_line):
    program = {
        "instructions": [{
            "op": "sprite",
            "args": ["Title", "", "title", "", "", "", "", "", "", "", "", "", title_line],
        }],
    }

    assert extract_title(program) == ""


def test_extract_title_returns_second_human_readable_segment():
    program = {
        "instructions": [{
            "op": "sprite",
            "args": [
                "Title", "", "title", "", "", "", "", "", "", "", "", "",
                "第１話,人間のタイトル,P",
            ],
        }],
    }

    assert extract_title(program) == "人間のタイトル"
