"""Keep memory in its own bounded reference section of the Agent input."""

import json
import re

from .retriever import BOOK_REQUEST, RECALL_REQUEST, TOPIC_RECALL, stable_terms
from .validator import FUTURE_TOPIC, normalize

RULES = "仅用于回忆和推荐；页面事实只取自本页证据。"
BYTE_BUDGET = 300  # Conservative upper bound for mixed Chinese and ASCII.


def augment(material, memories):
    if not memories:
        return material
    section = {"使用规则": RULES, "来源": "历史共读", "条目": []}
    for _, _, kind, value in memories:
        section["条目"].append({"类型": kind, "内容": value})
        if len(json.dumps({"孩子长期记忆": section}, ensure_ascii=False, separators=(",", ":")).encode()) > BYTE_BUDGET:
            section["条目"].pop()
    return {**material, "孩子长期记忆": section} if section["条目"] else material


def grounded_reply(reply, followup, question, entries, quotes):
    """Return a verified replacement, or None to keep a page-supported reply."""
    personal = next((item for item in entries if item["类型"] in
                     {"INTEREST", "STORY_PREFERENCE", "INTERACTION_PREFERENCE", "OPEN_TOPIC"}), None)
    if personal and personal["类型"] == "OPEN_TOPIC" and TOPIC_RECALL.search(question):
        statement = personal["内容"]
        verified = FUTURE_TOPIC.fullmatch(normalize(statement).rstrip("。.!"))
        if verified:
            # Keep the provider's own recollection when it only attributes the
            # verified topic to the earlier plan. Do not add unverified page facts.
            topic = re.escape(verified["topic"])
            recall = rf"(?:记得(?:呀|啊|哦|呢)?[，,！!。 ]*)?(?:你|我们|咱们)?(?:上次|之前)?(?:说过|说好|约好|想|说)?(?:了|要|想)?(?:下次|以后|再|一起|继续|接着|要|想)*(?:聊聊|聊|讲讲|讲|看|读)(?:的是|的)?{topic}(?:呢|呀|哦)?[。！! ]*"
            if not followup and re.fullmatch(recall, reply):
                return None
        return f"你上次说过「{statement}」。"
    if personal and (BOOK_REQUEST.search(question) or RECALL_REQUEST.search(question)):
        memory = f'之前共读时记下了「{personal["内容"]}」。'
        if BOOK_REQUEST.search(question):
            return memory + "我们可以找一本相关的绘本。"
        return memory
    # A memory-bearing turn may quote this page. Unsupported paraphrases (including
    # follow-up questions that presuppose a setting) cannot become story evidence.
    sentences = {part.strip() for quote in quotes for part in re.split(r"[。！？.!?]", quote) if part.strip()}
    if not followup and reply.rstrip("。！？.!?").strip() in sentences:
        return None
    # If the draft embellished the scene, read the matching sentence from the page.
    # Limit the match to a subject in the question; never quote the memory as evidence.
    subjects = set(stable_terms(question))
    for quote in quotes:
        if subjects.intersection(stable_terms(quote)) and len(quote) <= 80:
            return f"这一页写着「{quote}」。"
    return "这一页还没有说清楚，我们一起看看吧。"
