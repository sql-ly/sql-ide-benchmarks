"""Native input per platform. Every timed action goes through here, so every tool is driven the same way."""
from ..config import OS

if OS == "linux":
    from .linux import Input
elif OS == "windows":
    from .windows import Input
else:
    from .macos import Input

__all__ = ["Input"]
