"""文本规范化、内容摘要与「引文必须是原文子串」的唯一实现。

契约: docs/contracts.md §0「文本规范化（quote / span 的唯一口径）」
  raw_text 存库前: NFC 归一 + \\r\\n → \\n + 去掉行尾空白
  此后所有 quote 必须是缓冲区逐字子串，span = [start, end) 是 0 基字符偏移
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

_SPACE_RE = re.compile(r"[ \t\u3000]+")

# 字数上限：schema §4.2 的 quote maxLength
QUOTE_MAX_LEN = 120
QUOTE_MIN_LEN = 6


def normalize_text(text: str) -> str:
    """入库前规范化：NFC、统一换行、去掉行尾空白。"""

    if not isinstance(text, str):
        raise TypeError("text must be str")
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def content_hash(normalized_text: str) -> str:
    """``sha256:<64 hex>``（schema.sql content_hash 格式约束）。"""

    digest = hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def sha256_hex(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_span(text: str, quote: str) -> tuple[int, int] | None:
    """引文在原文中的 [start, end)；非子串返回 None。"""

    if not quote:
        return None
    index = text.find(quote)
    if index < 0:
        return None
    return index, index + len(quote)


def is_substring(text: str, quote: str) -> bool:
    return bool(quote) and quote in text


def line_bounds(text: str, index: int) -> tuple[int, int]:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    if end == -1:
        end = len(text)
    return start, end


def quote_window(
    text: str,
    index: int,
    needle_len: int,
    *,
    max_len: int = QUOTE_MAX_LEN,
    min_len: int = QUOTE_MIN_LEN,
) -> str:
    """取 ``text[index:]`` 附近的一段**原文切片**作为引文（保证是逐字子串）。

    优先取命中所在整行；行长超过 ``max_len`` 时以命中位置为中心截断；
    行长不足 ``min_len`` 时向两侧扩到下界。返回值一定是 ``text`` 的子串。
    """

    if not text:
        return ""
    index = max(0, min(index, len(text) - 1))
    start, end = line_bounds(text, index)
    snippet = text[start:end].strip()
    if len(snippet) > max_len:
        rel = max(0, index - start)
        window = max(needle_len, max_len)
        left = max(0, min(rel - (window - needle_len) // 2, len(snippet) - window))
        snippet = snippet[left : left + window].strip()
    if len(snippet) < min_len:
        pad = max(min_len, needle_len)
        left = max(0, index - (pad - needle_len) // 2)
        right = min(len(text), left + pad)
        snippet = text[left:right].strip()
    if len(snippet) > max_len:
        snippet = snippet[:max_len]
    return snippet


def fold(text: str) -> str:
    """大小写/全角/空白折叠，用于技能名与关键词比较（不用于 span 计算）。"""

    text = unicodedata.normalize("NFKC", text or "")
    text = _SPACE_RE.sub(" ", text)
    return text.strip().lower()


def search_case_insensitive(haystack: str, needle: str) -> int:
    """大小写不敏感查找，返回原文下标（ASCII/CJK 下 lower() 不改变长度）。"""

    if not needle:
        return -1
    return haystack.lower().find(needle.lower())


# 「简历明确未使用/不满足」的段落标记：命中这些行的技能不得计入命中（rubric 附录 A 精神）
NEGATION_MARKERS = (
    "未使用",
    "未涉及",
    "未做过",
    "未接触",
    "未参与",
    "不具备",
    "不熟悉",
    "没有使用",
    "无相关",
    "暂无",
    "尚未",
)


def split_negated(text: str) -> tuple[str, str]:
    """把原文拆成 (正向文本, 否定文本)。

    rubric 要求「简历明确不满足」判 fail、「未使用」不得当命中；这里把带否定标记的
    整行抽出来，正向文本用于命中判定，否定文本用于判 fail。两者都是原文行的拼接，
    因此从任一侧取出的引文仍然是 ``raw_text`` 的逐字子串。
    """

    positive: list[str] = []
    negated: list[str] = []
    for line in text.split("\n"):
        if any(marker in line for marker in NEGATION_MARKERS):
            negated.append(line)
        else:
            positive.append(line)
    return "\n".join(positive), "\n".join(negated)
