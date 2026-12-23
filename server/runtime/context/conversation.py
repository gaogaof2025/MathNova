"""Session-scoped, model-facing history shared by intent routing and tutoring."""

from datetime import datetime

from pydantic import BaseModel

from server.runtime.tools.vision.execution import attached_image_names


RECENT_TURN_LIMIT = 5
SUMMARY_MAX_CHARS = 199


class ConversationTurn(BaseModel):
    turn_id: str
    created_at: datetime
    user_text: str
    assistant_text: str
    route: str = "study"

    def reference_data(self, *, include_study_images: bool = False) -> dict:
        images = attached_image_names(self.user_text)
        user_text = self.user_text.rpartition("---附件---\n")[0].strip() if images else self.user_text
        data = {"user": user_text, "assistant": self.assistant_text,
                "route": self.route, "image_count": len(images)}
        if include_study_images and self.route == "study" and images:
            data["image_names"] = list(images)
        return data


class ConversationHistory(BaseModel):
    summary: str = ""
    recent_history: tuple[ConversationTurn, ...] = ()
    # Only populated if an earlier summary could not be committed.
    pending_history: tuple[ConversationTurn, ...] = ()

    def reference_data(self, *, include_study_images: bool = False) -> dict:
        data = {"summary": self.summary,
                "recent_history": [turn.reference_data(include_study_images=include_study_images)
                                   for turn in self.recent_history]}
        if self.pending_history:
            data["unsummarized_history"] = [turn.reference_data() for turn in self.pending_history]
        return data

    @property
    def contains_sensitive_history(self) -> bool:
        # A merged summary may include emotional content, even if its latest
        # five source turns happen to be study turns.
        return bool(self.summary or any(turn.route != "study" for turn in (*self.pending_history, *self.recent_history)))
