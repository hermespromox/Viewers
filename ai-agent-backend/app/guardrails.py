import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any


class GuardViolation(RuntimeError):
    pass


@dataclass
class LoopGuard:
    max_steps: int = 24
    max_images: int = 32
    max_cost_usd: float = 0.25
    max_repetitions: int = 3
    steps: int = 0
    images: int = 0
    cost_usd: float = 0.0
    repetitions: Counter[str] = field(default_factory=Counter)

    def record_cost(self, cost_usd: float) -> None:
        if cost_usd < 0:
            raise GuardViolation("cost cannot be negative")
        if self.cost_usd + cost_usd > self.max_cost_usd:
            raise GuardViolation("maximum cost exceeded")
        self.cost_usd += cost_usd

    def record_images(self, images: int = 1) -> None:
        if images < 0:
            raise GuardViolation("image count cannot be negative")
        if self.images + images > self.max_images:
            raise GuardViolation("maximum images exceeded")
        self.images += images

    def record_step(self, tool: str, arguments: dict[str, Any], images: int = 0, cost_usd: float = 0.0) -> None:
        signature = json.dumps([tool, arguments], sort_keys=True, separators=(",", ":"))
        next_repetition = self.repetitions[signature] + 1
        if next_repetition > self.max_repetitions:
            raise GuardViolation("maximum tool repetition exceeded")
        if self.steps + 1 > self.max_steps:
            raise GuardViolation("maximum steps exceeded")
        if self.images + images > self.max_images:
            raise GuardViolation("maximum images exceeded")
        if self.cost_usd + cost_usd > self.max_cost_usd:
            raise GuardViolation("maximum cost exceeded")
        self.steps += 1
        self.images += images
        self.cost_usd += cost_usd
        self.repetitions[signature] = next_repetition
