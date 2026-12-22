"""Screen judge contract: a fast yes or no about screens between inputs, without the agent's model. DecisionsJudge
(desktop.decisions) or none, picked by adapters.build_screen_judge; without one, press_while is not offered and a key on
a changed screen is refused."""

from typing import Protocol


class ScreenJudge(Protocol):
    """False when unsure or unreachable, so the caller keeps its cautious default."""

    async def holds(self, png: bytes, condition: str) -> bool: ...  # the condition, a statement about the screen
    async def same_screen(self, before: bytes, after: bytes) -> bool: ...  # after is before with only motion changed
