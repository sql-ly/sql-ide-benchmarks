import time

from ..config import HEIGHT, WIDTH


class BaseInput:
    """key("ctrl+shift+Return"), click(x, y), type("text"). `mod` is cmd on macOS and ctrl elsewhere."""
    MOD = "ctrl"
    PARK = (WIDTH - 1, HEIGHT - 1)  # where the pointer waits during startup
    scale = 1.0
    pressed = None  # when the first key or button since it was last cleared went down; timing starts here, not at the pointer move before it
    HOLD = 0.04  # seconds a shortcut stays down; some tools look at the live modifier state when they handle the event

    def key(self, combo):
        names = [self.MOD if k == "mod" else k for k in combo.split("+")]
        down = []
        try:
            for k in names:
                if k is names[-1]:
                    self.mark()
                self._key(k, True)
                down.append(k)
            if len(names) > 1:
                self.flush()  # the press goes out at once, so holding it does not delay what is being timed
                time.sleep(self.HOLD)
        finally:  # also when a press was refused: a Ctrl key left down turns the next Esc into the Start menu
            for k in reversed(down):
                self._key(k, False)
            self.flush()

    def click(self, x, y, button=1, count=1):
        self.move(x, y)
        time.sleep(0.03)
        self.mark()
        for _ in range(count):
            self._button(x, y, button, True)
            self._button(x, y, button, False)
            self.flush()

    def mark(self):
        self.pressed = self.pressed or time.perf_counter_ns()

    def wheel(self, x, y, notches):
        """Scroll down (positive) or up, one wheel notch at a time."""
        self._wheel(x, y, notches)
        self.flush()

    def flush(self):
        pass

    def backdrop(self):
        """Hides everything else on the screen, so that only the tool can change a pixel."""

    def intruders(self):
        """Titles of windows that cover the tool but do not belong to it, such as a chat message that popped up."""
        return []

    def display_info(self):
        return {}

    def display_problems(self):
        """Reasons this display does not meet the 1920x1080 at 100% rule."""
        return []
