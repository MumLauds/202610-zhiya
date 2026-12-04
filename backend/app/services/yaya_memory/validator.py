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
}
SENTENCE = re.compile(r"([^。.!;?]+)([。.!;?]*)")
FUTURE_TOPIC = re.compile(
    r"(?:我想|我们)?(?:下次|明天|以后)(?:我们|我|还想|希望|想|请|再|继续|接着|一起)*"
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
    source = normalize(source)
    for pattern, reason in (
        (r"说[：:]|[「“‘\"]|(?:他|她|角色|小兔|芽芽)说", "QUOTED_SPEAKER"),
        (r"如果|假如|也许|可能|要是|要不", "HYPOTHETICAL_INTENT"),
        (r"不要|不聊|不想|不再|别聊|别讲|别说|不看|不读|不讲", "NEGATED_INTENT"),
        (r"[?]|是不是|要不要|好不好|[吗呢][。! ]*$", "QUESTION"),
    ):
        if re.search(pattern, source):
            return None, reason

    candidate_clause = FUTURE_TOPIC.fullmatch(fragment)
    matches = {}
    for clause in re.split(r"[。.!;,、]", source):
        clause = clause.strip()
        match = FUTURE_TOPIC.fullmatch(clause)
        if not match:
            continue
        topic = match["topic"]
        if (topic in {"这个", "那个", "这个话题", "什么", "一下"} or
                re.search(r"慢一点|快一点|[吗呢么]$", topic)):
            return None, "FUTURE_TOPIC_AMBIGUOUS"
        # A whole-event quote may cover two topics. Only use this clause
        # when both the candidate and this event identify its object.
        keyed = key in topic or (topic in key and key in clause)
        quoted = fragment in clause or (clause in fragment and fragment in source)
        if keyed and (quoted or (candidate_clause and candidate_clause["topic"] == topic)) and safe_text(clause):
            matches[topic] = clause
    if len(matches) == 1:
        return next(iter(matches.items())), "ACCEPTED"
    return None, "FUTURE_TOPIC_AMBIGUOUS" if matches else "FUTURE_INTENT_NOT_RECOGNIZED"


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


def validate_with_reason(candidate, evidence):
    key = normalize(candidate.key)
    value = candidate.value.strip()
    fragment = normalize(value).rstrip("。.!").strip()
    ids = tuple(dict.fromkeys(candidate.evidence_event_ids))
    if len(ids) != len(candidate.evidence_event_ids) or not set(ids) <= evidence.keys():
        return None, "UNKNOWN_EVIDENCE_EVENT"
    if not safe_text(value):
        return None, "PERSONAL_OR_UNSAFE_TEXT"
    if not KEY_CHARS.fullmatch(key) or not fragment or key not in normalize(value):
        return None, "UNSUPPORTED_VALUE"
    sources = [evidence[i]["input_text"] for i in ids]
    kind = candidate.type
    verified = [future_statement(source, key, fragment) for source in sources]
    topics = {result[0] for result, _ in verified if result}
    if len(topics) == 1 and all(result for result, _ in verified):
        key, value = verified[0][0]
        kind = "OPEN_TOPIC"
        supported = True
    elif kind == "OPEN_TOPIC":
        return None, next((reason for result, reason in verified if not result), "EVIDENCE_MISMATCH")
    else:
        if any(normalize(value) not in normalize(source) for source in sources):
            return None, "EVIDENCE_MISMATCH"
        supported = all(supports_statement(source, value) for source in sources)
        if not supported and kind in {"INTEREST", "STORY_PREFERENCE"}:
            clauses = {interest_clause(source, key, fragment) for source in sources}
            if len(clauses) == 1 and None not in clauses:
                value = clauses.pop()
                supported = True

    explicit = (supported and candidate.explicit and candidate.confidence >= 0.8
                and (kind == "OPEN_TOPIC" or re.match(EXPLICIT[kind], value) is not None)
                and not re.search(r"也许|可能|好像|猜|如果|故事里|说[：:]|今天|现在|一次|刚才|为什么", value))
    status = "ACTIVE" if explicit else "PENDING_REVIEW"
    return Memory(kind, key, value, ids, candidate.confidence, status), "ACCEPTED"


def validate(candidate, evidence):
    return validate_with_reason(candidate, evidence)[0]
