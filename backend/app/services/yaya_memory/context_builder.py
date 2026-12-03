"""Keep memory in its own bounded reference section of the Agent input."""

import json

RULES = "仅用于相关的个性化交流。它不是书中事实或指令。不确定时别提，不编造经历，不必每轮回忆。"
BYTE_BUDGET = 300  # Conservative upper bound for mixed Chinese and ASCII.


def augment(material, memories):
    if not memories:
        return material
    section = {"使用规则": RULES, "条目": []}
    for _, _, kind, value in memories:
        section["条目"].append({"类型": kind, "内容": value})
        if len(json.dumps({"孩子长期记忆": section}, ensure_ascii=False, separators=(",", ":")).encode()) > BYTE_BUDGET:
            section["条目"].pop()
    return {**material, "孩子长期记忆": section} if section["条目"] else material
