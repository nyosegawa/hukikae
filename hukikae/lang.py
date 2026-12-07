"""What each language needs: which model transcribes it with word times, how its words are matched, what a dub
line's length is counted in and how fast it may be spoken, and how a dub line in it is written and checked.

Only English to Japanese has been checked end to end. The rates of other languages are estimates: 96% of the
syllable rates Pellegrino, Coupé and Marsico (2011, "A cross-language perspective on speech information rate")
measured, the share that Japanese's 7.5 morae per second is of their 7.84, or a guess where they did not measure.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

PARAKEET = "parakeet-tdt-0.6b-v3"
PARAKEET_JA = "parakeet-tdt_ctc-0.6b-ja"
QWEN_ASR = "qwen3-asr-1.7b"

PARAKEET_LANGUAGES = set("bg cs da de el en es et fi fr hr hu it lt lv mt nl pl pt ro ru sk sl sv uk".split())
QWEN_ASR_LANGUAGES = set("ar cs da de el en es fa fi fil fr hi hu id it ja ko mk ms nl pl pt ro ru sv th tr vi yue zh"
                         .split())
ALIGNER_LANGUAGES = set("zh en yue fr de it ja ko pt ru es".split())


@dataclass(frozen=True)
class Language:
    code: str                 # ISO 639-1 (or 639-3 where there is none: yue, fil)
    name: str                 # English name, as Gemini reports it and Qwen3-ForcedAligner takes it
    name_ja: str              # the prompts are written in Japanese
    tts: str | None = None    # Gemini TTS language code, None where it has no voices
    spaced: bool = True       # words are separated by spaces; otherwise lines are matched character by character
    unit: str = "syllable"    # what a dub line's length is counted in: mora, syllable or char
    rate: float = 6.0         # units per second a dub line may hold
    word_sec: float = 1.0     # how long a matched unit lasts against an English word (a character is shorter)

    @property
    def asr(self) -> str:
        """The speech.cpp model that transcribes this language; only the Parakeet models give word times."""
        if self.code == "ja":
            return PARAKEET_JA
        return PARAKEET if self.code in PARAKEET_LANGUAGES else QWEN_ASR

    @property
    def timed(self) -> bool:
        """Whether words get their own times: from Parakeet, or from Qwen3-ForcedAligner after Qwen3-ASR.
        Otherwise they are spread evenly over each stretch of speech."""
        return self.asr != QWEN_ASR or self.code in ALIGNER_LANGUAGES

    @property
    def aligner(self) -> str | None:
        return self.name if self.code in ALIGNER_LANGUAGES else None

    @property
    def check_asr(self) -> str | None:
        """The model that transcribes TTS takes in this language, to compare them with the script."""
        if self.code in QWEN_ASR_LANGUAGES:
            return QWEN_ASR
        return PARAKEET if self.code in PARAKEET_LANGUAGES else None

    @property
    def unit_ja(self) -> str:
        return {"mora": "モーラ", "syllable": "音節", "char": "文字" if self.code in ("zh", "yue") else "音節"}[self.unit]

    @property
    def limit_key(self) -> str:
        """The segment field that tells the script writer how long a dub line may be."""
        return {"mora": "max_mora", "syllable": "max_syllables", "char": "max_chars"}[self.unit]


_L = Language
LANGUAGES = {lang.code: lang for lang in [
    _L("ja", "Japanese", "日本語", "ja-JP", spaced=False, unit="mora", rate=7.5, word_sec=0.35),
    _L("en", "English", "英語", "en-US", rate=5.9),
    _L("es", "Spanish", "スペイン語", "es-ES", rate=7.5),
    _L("fr", "French", "フランス語", "fr-FR", rate=6.9),
    _L("it", "Italian", "イタリア語", "it-IT", rate=6.7),
    _L("de", "German", "ドイツ語", "de-DE", rate=5.7),
    _L("pt", "Portuguese", "ポルトガル語", "pt-BR", rate=7.0),
    _L("ko", "Korean", "韓国語", "ko-KR", unit="char", rate=6.5),
    _L("zh", "Chinese", "中国語", "zh-CN", spaced=False, unit="char", rate=5.0, word_sec=0.5),
    _L("yue", "Cantonese", "広東語", "yue-HK", spaced=False, unit="char", rate=5.0, word_sec=0.5),
    _L("ru", "Russian", "ロシア語", "ru-RU", rate=5.8),
    _L("pl", "Polish", "ポーランド語", "pl-PL"),
    _L("nl", "Dutch", "オランダ語", "nl-NL", rate=5.8),
    _L("el", "Greek", "ギリシャ語", "el-GR", rate=6.5),
    _L("cs", "Czech", "チェコ語", "cs-CZ"),
    _L("uk", "Ukrainian", "ウクライナ語", "uk-UA", rate=5.8),
    _L("ro", "Romanian", "ルーマニア語", "ro-RO", rate=6.5),
    _L("sv", "Swedish", "スウェーデン語"),
    _L("da", "Danish", "デンマーク語"),
    _L("fi", "Finnish", "フィンランド語"),
    _L("hu", "Hungarian", "ハンガリー語"),
    _L("bg", "Bulgarian", "ブルガリア語"),
    _L("hr", "Croatian", "クロアチア語"),
    _L("sk", "Slovak", "スロバキア語"),
    _L("sl", "Slovenian", "スロベニア語"),
    _L("et", "Estonian", "エストニア語"),
    _L("lt", "Lithuanian", "リトアニア語"),
    _L("lv", "Latvian", "ラトビア語"),
    _L("mt", "Maltese", "マルタ語"),
    _L("ar", "Arabic", "アラビア語", "ar-EG", rate=5.5),
    _L("hi", "Hindi", "ヒンディー語", "hi-IN"),
    _L("vi", "Vietnamese", "ベトナム語", "vi-VN", rate=5.0),
    _L("id", "Indonesian", "インドネシア語", "id-ID", rate=6.5),
    _L("tr", "Turkish", "トルコ語", "tr-TR", rate=6.5),
    _L("th", "Thai", "タイ語", "th-TH", spaced=False, rate=5.5, word_sec=0.3),
    _L("fa", "Persian", "ペルシャ語", "fa-IR", rate=5.5),
    _L("fil", "Filipino", "フィリピン語", "fil-PH", rate=6.5),
    _L("ms", "Malay", "マレー語", "ms-MY", rate=6.5),
    _L("mk", "Macedonian", "マケドニア語"),
]}


def get(code: str) -> Language:
    """A language by its code ("ja", "pt") or English name ("Japanese"); a region ("pt-PT", "en-GB") picks the
    TTS voices of that region."""
    base, _, region = code.strip().partition("-")
    lang = LANGUAGES.get(base.lower()) or next((x for x in LANGUAGES.values() if x.name.lower() == code.lower()), None)
    if lang is None:
        raise ValueError(f"unknown language {code!r}; known: {', '.join(sorted(LANGUAGES))}")
    if region:
        lang = Language(**{**lang.__dict__, "tts": f"{lang.code}-{region.upper()}"})
    return lang


TAG_RE = re.compile(r"<[^>]+>")


def letters(text: str) -> str:
    """The letters and digits of text, lower case: no tags, spaces or punctuation."""
    return "".join(c for c in TAG_RE.sub("", text).lower() if unicodedata.category(c)[0] in "LN")


# small kana that join the kana before them into one mora (きゃ, ファ); っ, ん and ー are morae of their own
SMALL_KANA = set("ぁぃぅぇぉゃゅょゎゕゖァィゥェォャュョヮヵヶㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ")


def length(reading: str, lang: Language) -> int:
    """How long a dub line is in its language's unit, counted from its reading: for Japanese the morae of the kana
    reading (each kana but the small ones that join the kana before them; punctuation and tags are not said),
    for syllable languages the syllables written apart with "·" and spaces, for Chinese and Korean the
    characters."""
    if lang.unit == "mora":
        return sum(1 for c in TAG_RE.sub("", reading)
                   if c not in SMALL_KANA and unicodedata.category(c)[0] in "LN")
    if lang.unit == "char":
        return len(letters(reading))
    return sum(1 for piece in re.split(r"[\s·・‧\-]+", TAG_RE.sub("", reading)) if letters(piece))
