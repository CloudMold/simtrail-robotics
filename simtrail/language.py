"""Local bilingual grounding for ordered landmark visits. No network or model download.

On first use we fit character n-gram TF-IDF vectors on the original labelled examples
below. Navigation phrases are structural. Only the landmark name goes to the classifier.
An open-set rejection gate keeps unsupported or ambiguous clauses out of the simulator.
"""

from collections import Counter, defaultdict
from functools import lru_cache
from math import log, sqrt
import re
import unicodedata


COMPILER = "local-tfidf-v1"
# Each phrase independently labels an example, in English or Chinese. All are original.
# The model learns discriminative words, characters and phrase fragments from this corpus.
EXAMPLES = {
    "blue": (
        "blue", "blue station", "blue beacon", "blue marker", "blue checkpoint",
        "azure station", "cobalt waypoint", "ocean blue target", "azure beacon",
        "蓝", "蓝站", "蓝色站点", "蓝色信标", "蓝色路标", "蓝色目标点", "蓝色检查点", "海蓝信标",
    ),
    "amber": (
        "amber", "amber station", "amber beacon", "amber marker", "amber waypoint",
        "yellow station", "yellow target", "gold checkpoint", "gold beacon",
        "黄", "黄站", "黄色站点", "黄色信标", "黄色目标点", "黄色检查点", "琥珀色路标", "金色路标",
    ),
    "home": (
        "home", "home station", "base", "home base", "base station", "start",
        "start point", "starting point", "charging dock", "charging station",
        "家", "起点", "基地", "原点", "充电站", "充电基地", "出发点", "初始位置",
    ),
}

_HAN = r"[\u3400-\u9fff]"
_ENGLISH_PREFIX = re.compile(
    r"^(?:(?:first|please|firstly)\s+)*(?:(?:drive|go|travel|move|navigate|head|proceed|return)"
    r"(?:\s+(?:back|over))?(?:\s+(?:to|toward|towards))?\s+|(?:reach|visit|approach)\s+)?"
    r"(?:(?:the|our)\s+)?"
)
_CHINESE_PREFIX = re.compile(
    r"^(?:请|先|首先)*(?:前往|移动到|行驶到|走到|去往|回到|返回|到达|访问|拜访|驶向|去|到|回)?"
)
_ORDER = re.compile(r"\b(?:and then|after that|then|next|finally|and)\b|然后|接下来|接着|随后|最后|再|并且")
_TRAILING_ORDER = re.compile(r"(?:\b(?:then|next|finally|and|after that)|然后|接下来|接着|随后|最后|再|并且)$")
_BOUNDARY = re.compile(r"[,;、.。!\n]+")


def _tokens(text):
    return re.findall(r"[a-z]+|" + _HAN, text)


def _features(text):
    # Include word unigrams, especially useful for discriminating short station names.
    compact = "^" + text.replace(" ", "_") + "$"
    counts = Counter("w:" + token for token in _tokens(text))
    for width in (2, 3):
        counts.update(compact[index:index + width] for index in range(len(compact) - width + 1))
    return counts


def _unit_vector(text, idf):
    weighted = {k: (1 + log(n)) * idf[k] for k, n in _features(text).items() if k in idf}
    norm = sqrt(sum(w * w for w in weighted.values()))
    return {k: w / norm for k, w in weighted.items()} if norm else {}


@lru_cache(maxsize=1)
def _fit():
    rows = [(goal, phrase) for goal, phrases in EXAMPLES.items() for phrase in phrases]
    classes = defaultdict(set)
    feature_classes = defaultdict(set)
    documents = Counter()
    for goal, phrase in rows:
        for token in _tokens(phrase):
            classes[token].add(goal)
        features = _features(phrase).keys()
        documents.update(features)
        for feature in features:
            feature_classes[feature].add(goal)
    # Shared endings such as "station" identify a place but not its colour. Downweight
    # features observed in several labels while retaining their corpus-wide rarity.
    idf = {
        term: (1 + log((len(rows) + 1) / (frequency + 1))) *
        (0.25 + log(len(EXAMPLES) / len(feature_classes[term])))
        for term, frequency in documents.items()
    }
    return classes, idf, [(goal, phrase, _unit_vector(phrase, idf)) for goal, phrase in rows]


def _ground(clause):
    name = _CHINESE_PREFIX.sub("", _ENGLISH_PREFIX.sub("", clause)).strip()
    classes, idf, examples = _fit()
    terms = _tokens(name)
    # A similarity score alone would happily interpret "blue and dance" as "blue".
    # Require every part of the destination to be in vocabulary and to agree on a class.
    if not terms or "".join(terms) != name.replace(" ", "") or any(t not in classes for t in terms):
        raise ValueError(f"Unsupported instruction / 暂不支持这条指令: {clause}")
    evidence = {next(iter(classes[t])) for t in terms if len(classes[t]) == 1}
    if len(evidence) != 1:
        raise ValueError(f"Ambiguous destination / 目的地不明确: {clause}")
    vec = _unit_vector(name, idf)
    best = {}
    for goal, phrase, sample in examples:
        similarity = sum(weight * sample.get(key, 0) for key, weight in vec.items())
        if goal not in best or best[goal][0] < similarity:
            best[goal] = (similarity, phrase)
    first, second, *_ = sorted(best, key=lambda key: best[key][0], reverse=True)
    score, example = best[first]
    margin = score - best[second][0]
    if first not in evidence or score < 0.42 or margin < 0.10:
        raise ValueError(f"Uncertain destination / 无法可靠识别目的地: {clause}")
    return {"text": clause, "goal": first, "score": round(score, 3),
            "margin": round(margin, 3), "example": example}


def compile_prompt(text: str) -> dict:
    """Compile a visit sequence or reject it in full. Scores are cosine similarities."""
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        raise ValueError("Give a mission of 1–500 characters / 请输入 1–500 个字符")
    normalized = unicodedata.normalize("NFKC", text).casefold().strip()
    # Questions, alternatives, unsupported qualifiers and negations must not become a visit.
    if _TRAILING_ORDER.search(normalized.rstrip(" ,;、.。!\n")):
        raise ValueError("Missing destination after sequence word / 顺序词后缺少目的地")
    separated = _ORDER.sub(",", normalized)
    clauses = [" ".join(c.split()) for c in _BOUNDARY.split(separated) if c.strip()]
    if not 1 <= len(clauses) <= 6:
        raise ValueError("Choose 1–6 visits / 每次任务支持 1–6 个目的地")
    steps = [_ground(clause) for clause in clauses]
    return {"goals": [step["goal"] for step in steps], "compiler": COMPILER, "steps": steps}
