"""Publishing adapters. Instagram today; add X/Twitter etc. by implementing Publisher."""

from .base import Publisher, PublishResult
from .instagram import InstagramPublisher

__all__ = ["Publisher", "PublishResult", "InstagramPublisher"]
