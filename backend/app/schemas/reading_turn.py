"""Ordered child input. The sender and turn intent come from the authorized route."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, model_validator

CHILD_STICKERS = {
    "happy": "开心", "love": "喜欢", "scared": "害怕", "sad": "难过", "angry": "生气",
    "surprised": "惊讶", "confused": "困惑", "shy": "害羞", "cheer": "加油", "hug": "抱抱",
}
ASSISTANT_STICKERS = {
    "neutral_gentle": "温柔倾听", "happy_smile": "开心微笑", "laugh_happy": "开心大笑",
    "wink_playful": "俏皮眨眼", "encourage_smile": "鼓励", "thinking_soft": "思考",
    "surprised_soft": "惊讶", "comfort_gentle": "安慰", "worried_soft": "担心",
    "sad_soft": "难过", "excited_shine": "期待", "hug_comfort": "抱抱",
}


class TextSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["text"]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    _trimmed: bool = PrivateAttr(default=False)

    @model_validator(mode="wrap")
    @classmethod
    def remember_trimmed_choice(cls, value, handler):
        segment = handler(value)
        if isinstance(value, dict):
            segment._trimmed = value["text"] != segment.text
        return segment


class StickerSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["sticker"]
    sameMessage: Literal[True] | None = None
    sticker_code: Literal["happy", "love", "scared", "sad", "angry", "surprised", "confused", "shy", "cheer", "hug"]


class ReadingInput(BaseModel):
    inputText: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    segments: list[Annotated[TextSegment | StickerSegment, Field(discriminator="type")]] | None = Field(
        default=None, min_length=1, max_length=3)

    @property
    def turn_text(self):
        if not self.segments:
            return self.inputText
        return " ".join(s.text if isinstance(s, TextSegment) else f"〔表情：{CHILD_STICKERS[s.sticker_code]}〕"
                        for s in self.segments)

    def within_text_limit(self):
        return len(self.turn_text) <= 200

    @model_validator(mode="after")
    def validate_segments(self):
        if self.segments is not None:
            stickers = sum(isinstance(s, StickerSegment) for s in self.segments)
            for index, segment in enumerate(self.segments):
                if isinstance(segment, StickerSegment) and segment.sameMessage and (
                        not index or not isinstance(self.segments[index - 1], TextSegment)):
                    raise ValueError("组合表情需紧接同条消息的文字")
            if self.inputText is not None or stickers > 1 or len(self.segments) - stickers > 2 or not self.within_text_limit():
                raise ValueError("每轮最多两段文字和一个表情，合计最多 200 字")
        return self
