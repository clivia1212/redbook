"""
爆款笔记内容拆解器。

分析维度：
  1. 标题结构（数字钩子/疑问句/情感词/emoji/反差感）
  2. 内容结构（开头Hook / 主体段落 / 行动号召CTA）
  3. 关键词密度
  4. 标签体系
  5. 互动亮点总结
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

# ── 常量词库 ─────────────────────────────────────────────────────────────────
EMOTION_WORDS = [
    "绝了", "太好了", "超级", "必吃", "必去", "强推", "爆款", "神器", "宝藏",
    "yyds", "好用到哭", "闭眼入", "真的绝", "无语", "震惊", "后悔", "相见恨晚",
    "人手一个", "建议收藏", "拯救", "千万别", "踩雷", "避雷", "种草", "安利",
]

CTA_PATTERNS = [
    r"关注我", r"点赞", r"收藏", r"评论", r"分享给", r"私信", r"戳我", r"快来",
    r"一起", r"告诉我", r"有没有", r"你呢", r"怎么样",
]

HOOK_PATTERNS = [
    r"^你是否", r"^为什么", r"^如何", r"^怎么", r"^原来", r"^真的",
    r"^\d+个", r"^\d+种", r"^\d+步", r"^\d+招",
]


@dataclass
class TitleAnalysis:
    has_number: bool          # 含有数字钩子（3个技巧 / 5步学会）
    has_question: bool        # 疑问句
    has_emotion: bool         # 情感词
    has_emoji: bool           # emoji
    has_contrast: bool        # 反差感关键词（千万别 / 没想到）
    emotion_words: list[str]  # 命中的情感词列表
    char_count: int
    score_hint: str           # 标题质量提示


@dataclass
class ContentAnalysis:
    hook: str                 # 开头 Hook（前2句）
    body_paragraphs: int      # 正文段落数
    cta: str                  # 末尾行动号召
    keyword_density: dict[str, int]   # 关键词频次
    structure_tags: list[str] # 结构标签（步骤型/列举型/故事型等）
    word_count: int


@dataclass
class DeconstructResult:
    note_id: str
    title: str
    title_analysis: TitleAnalysis
    content_analysis: ContentAnalysis
    tags: list[str]
    likes: int
    collects: int
    comments: int
    viral_score: float
    success_elements: list[str] = field(default_factory=list)   # 可借鉴要素
    writing_formula: str = ""                                    # 写作公式描述

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["title_analysis"] = asdict(self.title_analysis)
        d["content_analysis"] = asdict(self.content_analysis)
        return d


# ── 主分析函数 ────────────────────────────────────────────────────────────────

def deconstruct(
    note_id: str,
    title: str,
    content: str,
    tags: list[str],
    likes: int = 0,
    collects: int = 0,
    comments: int = 0,
    viral_score: float = 0.0,
) -> DeconstructResult:
    ta = _analyze_title(title)
    ca = _analyze_content(content)
    success = _extract_success_elements(ta, ca, likes, collects, comments)
    formula = _describe_formula(ta, ca)

    return DeconstructResult(
        note_id=note_id,
        title=title,
        title_analysis=ta,
        content_analysis=ca,
        tags=tags,
        likes=likes,
        collects=collects,
        comments=comments,
        viral_score=viral_score,
        success_elements=success,
        writing_formula=formula,
    )


def _analyze_title(title: str) -> TitleAnalysis:
    has_number = bool(re.search(r"\d+\s*[个只步种招件]", title))
    has_question = bool(re.search(r"[？?]", title)) or any(
        re.search(p, title) for p in [r"怎么", r"如何", r"为什么", r"是否"]
    )
    matched_emotion = [w for w in EMOTION_WORDS if w.lower() in title.lower()]
    has_emotion = len(matched_emotion) > 0
    has_emoji = bool(re.search(r"[\U00010000-\U0010ffff]|[\u2600-\u27BF]", title))
    has_contrast = bool(re.search(r"千万别|没想到|居然|竟然|原来|真没想到|没有人告诉你", title))

    hints = []
    if len(title) < 8:
        hints.append("标题偏短，建议20字以上")
    if not has_emoji:
        hints.append("可加emoji提升点击率")
    if not has_emotion and not has_number:
        hints.append("建议加数字或情感词增强吸引力")
    score_hint = "；".join(hints) if hints else "标题结构良好"

    return TitleAnalysis(
        has_number=has_number,
        has_question=has_question,
        has_emotion=has_emotion,
        has_emoji=has_emoji,
        has_contrast=has_contrast,
        emotion_words=matched_emotion,
        char_count=len(title),
        score_hint=score_hint,
    )


def _analyze_content(content: str) -> ContentAnalysis:
    # 清理 HTML 标签
    clean = re.sub(r"<[^>]+>", "", content).strip()
    paragraphs = [p.strip() for p in re.split(r"\n{1,}", clean) if p.strip()]

    hook = " ".join(paragraphs[:2]) if len(paragraphs) >= 2 else (paragraphs[0] if paragraphs else "")
    hook = hook[:100] + ("…" if len(hook) > 100 else "")

    cta = ""
    for p in reversed(paragraphs):
        if any(re.search(pat, p) for pat in CTA_PATTERNS):
            cta = p[:80]
            break

    # 结构识别
    structure_tags = []
    if re.search(r"[①②③④⑤]|\d+\s*[.、。]", clean):
        structure_tags.append("步骤型/列举型")
    if re.search(r"首先|然后|接下来|最后|第一步|第二步", clean):
        structure_tags.append("顺序型")
    if re.search(r"我|我的|我曾经|有一次", clean[:100]):
        structure_tags.append("故事型")
    if not structure_tags:
        structure_tags.append("通用型")

    # 关键词频次
    words = re.findall(r"[\u4e00-\u9fa5]{2,6}", clean)
    freq: dict[str, int] = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1
    top_kw = dict(sorted(freq.items(), key=lambda x: -x[1])[:10])

    return ContentAnalysis(
        hook=hook,
        body_paragraphs=len(paragraphs),
        cta=cta,
        keyword_density=top_kw,
        structure_tags=structure_tags,
        word_count=len(clean),
    )


def _extract_success_elements(
    ta: TitleAnalysis,
    ca: ContentAnalysis,
    likes: int,
    collects: int,
    comments: int,
) -> list[str]:
    elements = []
    if ta.has_number:
        elements.append("✅ 数字钩子标题，提升点击欲望")
    if ta.has_emoji:
        elements.append("✅ 使用 emoji 增强视觉吸引力")
    if ta.has_emotion:
        elements.append(f"✅ 情感词「{'、'.join(ta.emotion_words[:3])}」激发共鸣")
    if ta.has_contrast:
        elements.append("✅ 反差/悬念标题，好奇心驱动点击")
    if ta.has_question:
        elements.append("✅ 疑问句标题，引导用户思考")
    if "步骤型/列举型" in ca.structure_tags:
        elements.append("✅ 步骤/列表结构，易读性强，收藏率高")
    if ca.cta:
        elements.append(f"✅ 末尾有行动号召「{ca.cta[:30]}」，提升评论互动")
    if collects > likes * 0.5:
        elements.append("✅ 收藏率异常高，属于「干货型」内容，推荐模仿")
    if comments > 50:
        elements.append("✅ 高评论量，内容引发讨论，具有争议性或问题性")
    if not elements:
        elements.append("⚠️ 爆款要素不明显，建议结合具体内容深度分析")
    return elements


def _describe_formula(ta: TitleAnalysis, ca: ContentAnalysis) -> str:
    title_part = []
    if ta.has_number:
        title_part.append("数字")
    if ta.has_emotion:
        title_part.append("情感词")
    if ta.has_emoji:
        title_part.append("emoji")
    if ta.has_question:
        title_part.append("疑问")

    content_part = " + ".join(ca.structure_tags)
    if ca.cta:
        content_part += " + CTA引导"

    title_formula = "【" + " + ".join(title_part) + "】" if title_part else "【普通标题】"
    return f"标题公式: {title_formula}  内容公式: {content_part}"
