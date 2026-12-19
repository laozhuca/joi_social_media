from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..models import Draft


@dataclass
class PublishResult:
    media_id: str
    permalink: str | None = None


class Publisher(ABC):
    platform: str

    @abstractmethod
    def publish(self, draft: Draft) -> PublishResult: ...
