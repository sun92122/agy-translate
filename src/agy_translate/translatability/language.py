"""Tier 1 language detection and Traditional/Simplified Chinese disambiguation."""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

from lingua import Language, LanguageDetector, LanguageDetectorBuilder
from pydantic import BaseModel, Field

# Curated 1-to-1 Traditional/Simplified pairs; filtering t != s ensures strict disjointness.
_TRAD_SIMP_PAIRS = (
    "體体學学機机網网絡络資资訊讯這这為为與与說说發发經经過过時时進进們们對对圖图論论術术應应實实驗验結结構构計计統统數数據据顯显關关"
    "係系複复雜杂練练習习優优無无從从來来點点題题設设備备動动變变處处譯译語语詞词匯汇檔档頁页碼码類类產产業业電电腦脑軟软條条際际國国"
    "區区塊块層层級级線线強强調调導导師师討讨會会誌志參参獻献錄录總总視视覺觉聽听轉转換换編编壓压縮缩擴扩測测試试評评準准確确誤误損损"
    "權权簡简繁繁萬万專专兩两嚴严個个豐丰舉举義义書书買买爭争雲云億亿僅仅儀仪價价傳传傷伤偽伪餘余兒儿黨党興兴養养內内寫写軍军農农幾几"
    "擊击別别刪删劑剂勁劲勢势醫医華华協协廠厂縣县號号單单營营團团園园圍围圓圆場场堅坚報报壞坏聲声夢梦頭头奮奋獎奖寧宁審审寬宽寶宝尋寻"
    "壽寿將将屬属島岛歲岁幣币帳帐帶带幫帮廣广廳厅廢废開开異异棄弃張张當当歸归態态惡恶愛爱戰战戲戏執执掃扫揚扬揮挥搖摇擬拟擾扰敘叙敵敌"
    "斷断殺杀極极標标樣样檢检欄栏歷历氣气漢汉決决沒没淺浅濟济淨净減减渡渡溫温滅灭滿满演演漸渐潔洁潛潜澤泽激激濃浓濕湿靈灵災灾熱热燈灯"
    "燒烧獨独獲获環环現现畫画畢毕療疗盤盘盡尽監监眾众礙碍禮礼種种稱称積积穩稳窮穷競竞筆笔築筑簽签籌筹紙纸級级紛纷細细終终組组絕绝給给"
    "絲丝綜综綠绿維维綱网緣缘縮缩縱纵績绩織织繪绘繼继續续羅罗聯联聰聪職职腳脚臉脸臺台舊旧節节葉叶藍蓝藥药衛卫補补裝装製制見见觀观規规"
    "觸触訂订訊讯討讨訓训記记許许訪访證证詢询試试詩诗話话該该詳详認认語语課课誰谁談谈請请諸诸講讲謝谢謹谨識识譜谱警警議议護护讀读讓让"
    "貝贝負负財财貢贡貨货責责貴贵費费賀贺賞赏質质購购賽赛贊赞贏赢趙赵趨趋跡迹車车軌轨軟软較较載载輕轻輛辆輝辉輩辈輪轮輯辑輸输辭辞辦办"
    "辯辩運运達达違违遙遥遞递遠远適适遲迟遷迁選选遺遗還还邁迈邊边鄰邻鄉乡釋释針针銀银銅铜鋁铝鋒锋鋼钢錢钱錯错鍵键鎮镇鏡镜鐘钟鐵铁鑑鉴"
    "長长門门閉闭間间聞闻閣阁閱阅閃闪問问陽阳陰阴陣阵階阶陸陆陳陈險险隊队隨随隱隐雙双離离難难霧雾靜静響响頂顶項项順顺須须預预領领頻频"
    "顆颗額额顏颜願愿顧顾風风飛飞飯饭飲饮飾饰館馆馬马駐驻駕驾騎骑驅驱驚惊髮发鬥斗鬧闹鬱郁魚鱼鮮鲜鳥鸟鳴鸣鹽盐麥麦麵面齊齐齒齿齡龄龍龙"
)
_PAIRS = [
    (_TRAD_SIMP_PAIRS[i], _TRAD_SIMP_PAIRS[i + 1])
    for i in range(0, len(_TRAD_SIMP_PAIRS) - 1, 2)
    if _TRAD_SIMP_PAIRS[i] != _TRAD_SIMP_PAIRS[i + 1]
]
_TRAD_ALL = frozenset(t for t, _ in _PAIRS)
_SIMP_ALL = frozenset(s for _, s in _PAIRS)
_TRAD_ONLY = _TRAD_ALL - _SIMP_ALL
_SIMP_ONLY = _SIMP_ALL - _TRAD_ALL

_LANG_MAP: dict[Language, str] = {
    Language.ENGLISH: "en",
    Language.CHINESE: "zh",
    Language.JAPANESE: "ja",
    Language.KOREAN: "ko",
    Language.GERMAN: "de",
    Language.FRENCH: "fr",
    Language.SPANISH: "es",
    Language.PORTUGUESE: "pt",
    Language.ITALIAN: "it",
    Language.RUSSIAN: "ru",
    Language.DUTCH: "nl",
    Language.ARABIC: "ar",
    Language.VIETNAMESE: "vi",
    Language.THAI: "th",
    Language.POLISH: "pl",
    Language.TURKISH: "tr",
    Language.INDONESIAN: "id",
}

_PLACEHOLDER_RE = re.compile(r"\{v\d+\}")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_NON_WORD_RE = re.compile(r"[\d\s\W_]+", re.UNICODE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


class LanguageAnalysis(BaseModel):
    """Aggregated Tier-1 language statistics for a document or section."""

    primary_lang: str | None = None
    target_lang_ratio: float = 0.0
    total_detectable_chars: int = 0
    per_lang_chars: dict[str, int] = Field(default_factory=dict)


def normalize_lang_code(code: str) -> str:
    """Normalize BCP-47 / user-supplied language codes consistently."""
    cleaned = code.strip().replace("_", "-").lower()
    aliases = {
        "zh-tw": "zh-TW",
        "zh-hant": "zh-TW",
        "zh-hk": "zh-TW",
        "zh-mo": "zh-TW",
        "zh-cn": "zh-CN",
        "zh-hans": "zh-CN",
        "zh-sg": "zh-CN",
        "zh": "zh",
        "en-us": "en",
        "en-gb": "en",
        "en": "en",
        "jp": "ja",
        "ja": "ja",
        "ko": "ko",
        "kr": "ko",
    }
    if cleaned in aliases:
        return aliases[cleaned]
    if "-" in cleaned:
        base, region = cleaned.split("-", 1)
        if base in {"en", "ja", "ko", "de", "fr", "es", "pt", "it", "ru", "nl", "ar", "vi", "th"}:
            return base
        return f"{base}-{region.upper()}"
    return cleaned


def detect_chinese_script(text: str) -> str:
    """Disambiguate Traditional Chinese (zh-TW) vs Simplified Chinese (zh-CN)."""
    trad_hits = sum(1 for ch in text if ch in _TRAD_ONLY)
    simp_hits = sum(1 for ch in text if ch in _SIMP_ONLY)
    if trad_hits > simp_hits:
        return "zh-TW"
    if simp_hits > trad_hits:
        return "zh-CN"
    return "zh"


@lru_cache(maxsize=1)
def _get_detector() -> LanguageDetector:
    return LanguageDetectorBuilder.from_languages(*_LANG_MAP.keys()).build()


def _strip_noise(text: str) -> str:
    no_ph = _PLACEHOLDER_RE.sub(" ", text)
    no_url = _URL_RE.sub(" ", no_ph)
    return re.sub(r"\s+", " ", no_url).strip()


def detect_segment_language(text: str) -> str | None:
    """Detect the dominant language of a text segment, or None if too short/non-linguistic."""
    cleaned = _strip_noise(text)
    alpha_chars = _NON_WORD_RE.sub("", cleaned)
    if not alpha_chars:
        return None
    has_cjk = bool(_CJK_RE.search(alpha_chars))
    if (has_cjk and len(alpha_chars) < 4) or (not has_cjk and len(alpha_chars) < 10):
        return None

    detected = _get_detector().detect_language_of(cleaned)
    if detected is None:
        return None
    code = _LANG_MAP.get(detected)
    if code == "zh":
        return detect_chinese_script(cleaned)
    return code


def langs_match(detected: str | None, target: str) -> bool:
    """Return True if detected language satisfies the target language."""
    if detected is None:
        return False
    norm_detected = normalize_lang_code(detected)
    norm_target = normalize_lang_code(target)
    if norm_detected == norm_target:
        return True
    # Only match ambiguous "zh" when script could not be determined.
    return (norm_detected == "zh" and norm_target in {"zh-TW", "zh-CN"}) or (
        norm_target == "zh" and norm_detected in {"zh-TW", "zh-CN"}
    )


def analyze_language_distribution(
    segments: list[str],
    target_lang: str,
) -> LanguageAnalysis:
    """Compute length-weighted language distribution and target_lang_ratio."""
    per_lang_chars: Counter[str] = Counter()
    target_chars = 0
    total_chars = 0

    for seg in segments:
        cleaned = _strip_noise(seg)
        alpha_len = len(_NON_WORD_RE.sub("", cleaned))
        lang = detect_segment_language(cleaned)
        if lang is None or alpha_len == 0:
            continue
        per_lang_chars[lang] += alpha_len
        total_chars += alpha_len
        if langs_match(lang, target_lang):
            target_chars += alpha_len

    if total_chars == 0:
        return LanguageAnalysis()

    primary_lang = per_lang_chars.most_common(1)[0][0]
    ratio = round(target_chars / total_chars, 4)
    return LanguageAnalysis(
        primary_lang=primary_lang,
        target_lang_ratio=ratio,
        total_detectable_chars=total_chars,
        per_lang_chars=dict(per_lang_chars),
    )
