# tests/games/test_tskx_export.py
"""TSKX 包导出的音频压缩接线。

``export_entries`` 由 ``collector.unity`` 替换成固定结果,这里只验证
``TskxModule.export_bundle`` 的分流规则:WAV 压成 M4A、Ogg 与其它角色原样、
编码失败进 failures 而不是落盘成未压缩文件。
"""

import io
import math
import struct
import wave

import pytest

import collector.audio
import collector.unity
from collector.audio import AudioToolingError
from collector.unity import ExportResult
from games.tskx.module import (
    BGM_AAC_BITRATE,
    BGV_AAC_BITRATE,
    DEFAULT_AAC_BITRATE,
    SE_AAC_BITRATE,
    VOICE_AAC_BITRATE,
    TskxModule,
    _aac_bitrate,
)

WAV_KEY = "Assets/AssetBundles/Sound/BgVoice/b001_002_0068.ogg"
OGG_KEY = "Assets/AssetBundles/Sound/Se/se_0001.ogg"
TEXT_KEY = "Assets/AssetBundles/Story/chapter_1.chapter.asset"


def _pcm_wav(*, sample_rate: int = 44_100, frames: int = 4_410, channels: int = 1) -> bytes:
    """构造一段真实的 16-bit PCM WAV。"""
    samples = []
    for index in range(frames):
        value = int(10_000 * math.sin(2 * math.pi * 440 * index / sample_rate))
        samples.extend([value] * channels)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return output.getvalue()


def _stub_export(monkeypatch, files, failures=(), not_exportable=(), missing=()):
    """让通用导出器返回固定结果,不解析真实包。"""
    calls = []

    def fake(raw, entries):
        calls.append((raw, entries))
        return ExportResult(list(files), list(failures), list(not_exportable), list(missing))

    monkeypatch.setattr(collector.unity, "export_entries", fake)
    return calls


def test_export_bundle_encodes_wav_audio_to_m4a(monkeypatch):
    """WAV 音轨转成 AAC,落盘名改成 .m4a,资源键不变。"""
    wav = _pcm_wav()
    _stub_export(monkeypatch, [(WAV_KEY, "audio", "b001_002_0068.ogg", wav)])

    result = TskxModule().export_bundle(b"raw", [{"key": WAV_KEY, "role": "audio"}])

    assert [(key, role, name) for key, role, name, _ in result.files] == [
        (WAV_KEY, "audio", "b001_002_0068.m4a")
    ]
    assert result.files[0][3][4:8] == b"ftyp"
    assert len(result.files[0][3]) < len(wav)
    assert result.failures == []
    assert result.not_exportable == []


def test_export_bundle_keeps_ogg_audio_untouched(monkeypatch):
    """已压缩的 Ogg 不再编码,字节与文件名原样保留。"""
    ogg = b"OggS" + b"\x00" * 64
    _stub_export(monkeypatch, [(OGG_KEY, "audio", "se_0001.ogg", ogg)])
    monkeypatch.setattr(
        collector.audio, "encode_aac", lambda *a, **k: pytest.fail("Ogg 不应再次编码")
    )

    result = TskxModule().export_bundle(b"raw", [{"key": OGG_KEY, "role": "audio"}])

    assert result.files == [(OGG_KEY, "audio", "se_0001.ogg", ogg)]


def test_export_bundle_passes_non_audio_through(monkeypatch):
    """文本等非音频角色不经过编码器。"""
    body = "章节正文".encode("utf-8")
    _stub_export(monkeypatch, [(TEXT_KEY, "text", "chapter_1.chapter.asset", body)])
    monkeypatch.setattr(
        collector.audio, "encode_aac", lambda *a, **k: pytest.fail("非音频不应编码")
    )

    result = TskxModule().export_bundle(b"raw", [{"key": TEXT_KEY, "role": "text"}])

    assert result.files == [(TEXT_KEY, "text", "chapter_1.chapter.asset", body)]


def test_export_bundle_reports_encoder_failure(monkeypatch):
    """编码失败记进 failures,不写出未压缩文件,同包其它素材照常导出。"""
    wav = _pcm_wav()
    text = b"text"
    _stub_export(
        monkeypatch,
        [
            (WAV_KEY, "audio", "b001_002_0068.ogg", wav),
            (TEXT_KEY, "text", "chapter_1.chapter.asset", text),
        ],
    )

    def broken(*_args, **_kwargs):
        raise AudioToolingError("AAC 编码失败:模拟")

    monkeypatch.setattr(collector.audio, "encode_aac", broken)

    result = TskxModule().export_bundle(b"raw", [{"key": WAV_KEY, "role": "audio"}])

    assert [(key, name) for key, _, name, _ in result.files] == [
        (TEXT_KEY, "chapter_1.chapter.asset")
    ]
    assert result.failures == [f"{WAV_KEY}: AAC 编码失败:模拟"]


MP4_KEY = "Assets/AssetBundles/GachaCharaAnim/gachaMovie/FHD_c1_c2.mp4"
FONT_KEY = "Assets/Fonts/Jost-700-Bold.otf"


class _FakeObject:
    """只带 UnityPy 对象需要的那两个属性。"""

    def __init__(self, kind, tree):
        from types import SimpleNamespace

        self.type = SimpleNamespace(name=kind)
        self._tree = tree

    def read_typetree(self):
        return self._tree


def _fake_environment(objects, streams):
    """构造 UnityPy.load 的替身:对象列表与包内文件流。"""
    from types import SimpleNamespace

    return SimpleNamespace(objects=objects, file=SimpleNamespace(files=streams))


def _fake_stream(data):
    from types import SimpleNamespace

    return SimpleNamespace(bytes=data)


def test_export_bundle_slices_mp4_out_of_the_external_resource(monkeypatch):
    """VideoClip 只记流名/偏移/长度,导出必须切出原始 mp4,不能转码。"""
    import UnityPy

    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"payload-bytes"
    resource = b"HEAD" + mp4 + b"TAIL"
    env = _fake_environment(
        [_FakeObject("VideoClip", {
            "m_Name": "FHD_c1_c2",
            "m_ExternalResources": {
                "m_Source": "archive:/CAB-x/CAB-x.resource",
                "m_Offset": 4,
                "m_Size": len(mp4),
            },
        })],
        {"CAB-x.resource": _fake_stream(resource)},
    )
    monkeypatch.setattr(UnityPy, "load", lambda raw: env)
    calls = _stub_export(monkeypatch, [])

    result = TskxModule().export_bundle(b"raw", [{"key": MP4_KEY, "role": "video"}])

    assert calls[0][1] == []                     # 视频不进通用导出器
    assert result.files == [(MP4_KEY, "video", "FHD_c1_c2.mp4", mp4)]
    assert result.failures == []


def test_export_bundle_rejects_video_bytes_without_ftyp(monkeypatch):
    """切片不是 mp4 时记失败,不把坏字节写进库。"""
    import UnityPy

    env = _fake_environment(
        [_FakeObject("VideoClip", {
            "m_Name": "FHD_c1_c2",
            "m_ExternalResources": {
                "m_Source": "archive:/CAB-x/CAB-x.resource", "m_Offset": 0, "m_Size": 8,
            },
        })],
        {"CAB-x.resource": _fake_stream(b"NOT-AN-MP4-FILE")},
    )
    monkeypatch.setattr(UnityPy, "load", lambda raw: env)
    _stub_export(monkeypatch, [])

    result = TskxModule().export_bundle(b"raw", [{"key": MP4_KEY, "role": "video"}])

    assert result.files == []
    assert result.failures and "魔数不符" in result.failures[0]


def test_export_bundle_writes_embedded_font_bytes(monkeypatch):
    """Font 的 m_FontData 就是原字体文件,原样落盘,名字沿用清单。"""
    import UnityPy

    font = b"OTTO" + b"\x00" * 28
    env = _fake_environment(
        [_FakeObject("Font", {"m_Name": "Jost-700-Bold", "m_FontData": list(font)})],
        {},
    )
    monkeypatch.setattr(UnityPy, "load", lambda raw: env)
    _stub_export(monkeypatch, [])

    result = TskxModule().export_bundle(b"raw", [{"key": FONT_KEY, "role": "font"}])

    assert result.files == [(FONT_KEY, "font", "Jost-700-Bold.otf", font)]
    assert result.failures == []


def test_export_bundle_rejects_font_bytes_without_magic(monkeypatch):
    """m_FontData 不是 TTF/OTF 时记失败(媒体类数据读错不能静默落盘)。"""
    import UnityPy

    env = _fake_environment(
        [_FakeObject("Font", {"m_Name": "Jost-700-Bold", "m_FontData": [1, 2, 3, 4]})],
        {},
    )
    monkeypatch.setattr(UnityPy, "load", lambda raw: env)
    _stub_export(monkeypatch, [])

    result = TskxModule().export_bundle(b"raw", [{"key": FONT_KEY, "role": "font"}])

    assert result.files == []
    assert result.failures and "魔数不符" in result.failures[0]


def test_export_bundle_keeps_generic_failures(monkeypatch):
    """通用导出器报出的失败与不可导出键原样合并。"""
    _stub_export(
        monkeypatch,
        [],
        failures=["story/x: 未找到 TextAsset 'x'"],
        not_exportable=["cutin/anim.anim"],
    )

    result = TskxModule().export_bundle(b"raw", [{"key": "story/x", "role": "text"}])

    assert result.files == []
    assert result.failures == ["story/x: 未找到 TextAsset 'x'"]
    assert result.not_exportable == ["cutin/anim.anim"]


def test_export_bundle_forwards_missing_objects(monkeypatch):
    """包里不存在的对象走 missing,不能混进 failures 拖垮整轮。"""
    _stub_export(monkeypatch, [], missing=["story/y: 未找到 TextAsset 'y'"])

    result = TskxModule().export_bundle(b"raw", [{"key": "story/y", "role": "text"}])

    assert result.failures == []
    assert result.missing == ["story/y: 未找到 TextAsset 'y'"]


EFFECT_KEY = "Assets/AssetBundles/Adventure/Effects/AE_0010.prefab"


def test_export_bundle_exports_effect_prefab_as_document_and_images(monkeypatch):
    """``Adventure/Effects/AE_*`` 预制体导出粒子文档与贴图,不交给通用导出器。"""
    import collector.effects as effects_module
    from collector.effects import EffectExport
    from games.tskx.module import TSKX_EFFECT_FORMAT

    calls = _stub_export(monkeypatch, files=[(TEXT_KEY, "text", "x.txt", b"text")])
    seen = {}

    def export(raw, effect, **kwargs):
        seen.update(kwargs)
        return EffectExport(b'{"format":"effect"}', (("image-a.png", b"png"),))

    monkeypatch.setattr(effects_module, "export_effect", export)

    result = TskxModule().export_bundle(
        b"raw",
        [
            {"key": TEXT_KEY, "role": "text"},
            {"key": EFFECT_KEY, "role": "prefab"},
        ],
    )

    assert seen.get("format") == TSKX_EFFECT_FORMAT
    assert calls[0][1] == [{"key": TEXT_KEY, "role": "text"}]
    assert (EFFECT_KEY, "effect", "AE_0010.json", b'{"format":"effect"}') in result.files
    assert (EFFECT_KEY, "image", "image-a.png", b"png") in result.files
    assert result.not_exportable == []


def test_export_bundle_marks_empty_effect_not_exportable(monkeypatch):
    """没有可发射粒子的预制体记不可导出,不是失败,也不让代际不完整。"""
    import collector.effects as effects_module
    from collector.effects import EffectEmpty

    _stub_export(monkeypatch, [])

    def empty(raw, effect, **kwargs):
        raise EffectEmpty("没有粒子")

    monkeypatch.setattr(effects_module, "export_effect", empty)

    result = TskxModule().export_bundle(
        b"raw", [{"key": EFFECT_KEY, "role": "prefab"}]
    )

    assert result.files == []
    assert result.failures == []
    assert result.not_exportable == [EFFECT_KEY]


def test_export_bundle_reports_effect_failure(monkeypatch):
    """特效解析失败进 failures,不产出半套文件。"""
    import collector.effects as effects_module
    from collector.effects import EffectError

    _stub_export(monkeypatch, [])

    def broken(raw, effect, **kwargs):
        raise EffectError("缺根节点")

    monkeypatch.setattr(effects_module, "export_effect", broken)

    result = TskxModule().export_bundle(
        b"raw", [{"key": EFFECT_KEY, "role": "prefab"}]
    )

    assert result.files == []
    assert result.failures == [f"{EFFECT_KEY}: 缺根节点"]


def test_export_bundle_leaves_other_prefabs_to_generic_exporter(monkeypatch):
    """非 ``AE_*`` 的预制体(窗口、UI)仍按原路径交给通用导出器。"""
    import collector.effects as effects_module

    key = "Assets/AssetBundles/Adventure/Effects/TitleBand.prefab"
    calls = _stub_export(monkeypatch, [], not_exportable=[key])
    monkeypatch.setattr(
        effects_module,
        "export_effect",
        lambda raw, effect, **kwargs: (_ for _ in ()).throw(AssertionError("不该导出")),
    )

    result = TskxModule().export_bundle(b"raw", [{"key": key, "role": "prefab"}])

    assert calls[0][1] == [{"key": key, "role": "prefab"}]
    assert result.not_exportable == [key]


@pytest.mark.parametrize(
    ("key", "want"),
    [
        ("Assets/AssetBundles/Sound/Bgm/bgm_1.ogg", BGM_AAC_BITRATE),
        ("Assets/AssetBundles/Sound/Se/se_1.ogg", SE_AAC_BITRATE),
        ("Assets/AssetBundles/Sound/BgVoice/b1.ogg", BGV_AAC_BITRATE),
        ("Assets/AssetBundles/Sound/Voice/1001001/vo_c1_0001.ogg", VOICE_AAC_BITRATE),
        ("Assets/AssetBundles/Sound/Voice/ImportChara/1001001/a1.ogg", VOICE_AAC_BITRATE),
        ("Assets/AssetBundles/Sound/Other/unknown.ogg", DEFAULT_AAC_BITRATE),
    ],
)
def test_aac_bitrate_matches_source_format(key, want):
    """BGM 用高质量码率,语音压到与源 Vorbis 同量级。"""
    assert _aac_bitrate(key) == want


def test_export_bundle_gives_bgm_more_bits_than_voice(monkeypatch):
    """同一段立体声 WAV:BGM 键按 160 kbps 编码,语音键按 64 kbps。"""
    wav = _pcm_wav(sample_rate=44_100, frames=44_100, channels=2)
    voice_key = "Assets/AssetBundles/Sound/Voice/1001001/vo_c1001001_0001.ogg"
    bgm_key = "Assets/AssetBundles/Sound/Bgm/bgm40001.ogg"
    _stub_export(monkeypatch, [(voice_key, "audio", "vo.ogg", wav), (bgm_key, "audio", "bgm.ogg", wav)])

    result = TskxModule().export_bundle(b"raw", [
        {"key": voice_key, "role": "audio"},
        {"key": bgm_key, "role": "audio"},
    ])

    sizes = {key: len(data) for key, _, _, data in result.files}
    assert sizes[bgm_key] > sizes[voice_key] * 1.5


def test_export_bundle_handles_audio_name_without_extension(monkeypatch):
    """原文件名没有扩展名时补 .m4a,不留下无后缀文件。"""
    wav = _pcm_wav()
    key = "Assets/AssetBundles/Sound/BgVoice/plain"
    _stub_export(monkeypatch, [(key, "audio", "plain", wav)])

    result = TskxModule().export_bundle(b"raw", [{"key": key, "role": "audio"}])

    assert [name for _, _, name, _ in result.files] == ["plain.m4a"]
