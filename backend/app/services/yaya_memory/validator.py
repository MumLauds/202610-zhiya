"""Only retain short topics supported by a particular projected event."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ModelKind = Literal["INTEREST", "STORY_PREFERENCE", "INTERACTION_PREFERENCE", "OPEN_TOPIC"]
PERSONAL = re.compile(r"身份证|学校|幼儿园|小区|住址|妈妈叫|爸爸叫|老师叫|我的家|心情|生气|难过|情绪|抑郁|很开心|\d{3}")
EXPLICIT = {
    "INTEREST": r"(?:我)?(?:最喜欢|很喜欢|喜欢|对.+感兴趣|不再喜欢|不喜欢)",
    "STORY_PREFERENCE": r"(?:我)?(?:最喜欢|很喜欢|喜欢|更想读|想看|不再喜欢|不喜欢)",
    "INTERACTION_PREFERENCE": r"(?:我)?(?:希望|喜欢|更喜欢|不喜欢|请|想让芽芽)",
    "OPEN_TOPIC": r"(?:我想|我们|芽芽[，, ]*)?(?:下次|明天|以后)(?:我们|我想|想|请|再|接着|继续|还想|一起)*",
}
SENTENCE = re.compile(r"([^。.!;?]+)([。.!;?]*)")
FUTURE_TOPIC = re.compile(
    r"(?:下次|明天|以后)(?:我们|我|还想|希望|想|再|继续|接着|一起)*"
    r"(?:聊聊|聊|讲讲|讲|读读|读|看看|看)(?P<topic>[\u3400-\u9fff]{1,24})"
)
KEY_CHARS = re.compile(r"[a-zA-Z\u3400-\u9fff][a-zA-Z\u3400-\u9fff0-9 ]{0,47}")


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: ModelKind
    key: str = Field(min_length=1, max_length=48)
    value: str = Field(min_length=1, max_length=60)
    evidence_event_ids: list[int] = Field(min_length=1, max_length=4)
    confidence: float = Field(ge=0, le=1)
    explicit: bool


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    memories: list[Candidate] = Field(max_length=5)


@dataclass(frozen=True)
class Memory:
    kind: str
    key: str
    value: str
    event_ids: tuple[int, ...]
    confidence: float
    status: str


def safe_text(value):
    from app.services.yaya_agent import project_input

    if not value or PERSONAL.search(unicodedata.normalize("NFKC", value)):
        return False
    projected = project_input(value)
    return bool(projected.text and not projected.redacted and projected.text == value)


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def supports_statement(source, value):
    statement = normalize(value).rstrip("。.!").strip()
    for sentence, ending in SENTENCE.findall(normalize(source)):
        if "?" in ending or re.search(r"是否|是不是|为什么|怎么|[吗呢么]\s*$", sentence):
            continue
        if any(statement == clause.strip() for clause in re.split(r"[,、]", sentence)):
            return True
    return False


def future_statement(source, key, fragment):
    # A short provider value may omit the future intent. Recover that intent
    # only from a complete affirmative clause in this same cited event.
    source = normalize(source)
    if re.search(r"如果|假如|也许|可能|说[：:]|[「“]", source):
        return None
    for sentence, ending in SENTENCE.findall(source):
        if "?" in ending:
            continue
        for clause in re.split(r"[,、]", sentence):
            clause = clause.strip()
            match = FUTURE_TOPIC.fullmatch(clause)
            if not match or len(clause) > 60 or fragment not in clause:
                continue
            topic = match["topic"]
            if (key in topic and topic not in {"这个", "那个", "这个话题", "什么", "一下"}
                    and not re.search(r"不要|不想|别聊|慢一点|快一点|[吗呢么]$", topic)
                    and safe_text(clause)):
                return clause
    return None


def interest_clause(source, key, fragment):
    # Qwen can use the whole event as the value for each of two different keys.
    # Narrow it only when every clause is a direct preference in the child's own voice.
    clauses = normalize(source).rstrip("。.!").split(",")
    match = None
    for clause in clauses:
        clause = clause.strip()
        affirmative = re.fullmatch(r"我(?:最|很|更)?喜欢([\u3400-\u9fff]{1,24})", clause)
        if not affirmative:
            return None
        if affirmative[1] == key and (clause in fragment or fragment in clause):
            match = clause
    return match


def validate(candidate, evidence):
    key = normalize(candidate.key)
    value = candidate.value.strip()
    ids = tuple(dict.fromkeys(candidate.evidence_event_ids))
    if (len(ids) != len(candidate.evidence_event_ids) or not KEY_CHARS.fullmatch(key)
            or not safe_text(value) or key not in normalize(value) or not set(ids) <= evidence.keys()):
        return None
    if any(normalize(value) not in normalize(evidence[event_id]["input_text"]) for event_id in ids):
        return None
    kind = candidate.type
    supported = all(supports_statement(evidence[i]["input_text"], value) for i in ids)
    statements = {future_statement(evidence[i]["input_text"], key, normalize(value).rstrip("。.!")) for i in ids}
    if len(statements) == 1 and None not in statements:
        value = statements.pop()
        kind = "OPEN_TOPIC"
        supported = True
    elif kind == "OPEN_TOPIC":
        return None
    elif not supported and kind in {"INTEREST", "STORY_PREFERENCE"}:
        clauses = {interest_clause(evidence[i]["input_text"], key, normalize(value).rstrip("。.!")) for i in ids}
        if len(clauses) == 1 and None not in clauses:
            value = clauses.pop()
            supported = True
    rule = EXPLICIT[kind]
    # The provider's claim of explicitness is insufficient for automatic activation.
    explicit = (candidate.explicit and candidate.confidence >= 0.8
                and re.match(rule, value) is not None
                and not re.search(r"也许|可能|好像|猜|如果|故事里|说[：:]|今天|现在|一次|刚才|为什么", value)
                and supported)
    return Memory(kind, key, value, ids, candidate.confidence, "ACTIVE" if explicit else "PENDING_REVIEW")
