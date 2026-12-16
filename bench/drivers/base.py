import time


class BaseInput:
    """key("ctrl+shift+Return"), click(x, y), type("text"). `mod` is cmd on macOS and ctrl elsewhere."""
    MOD = "ctrl"
    scale = 1.0
    pressed = None  # when the first key or button since it was last cleared went down; timing starts here, not at the pointer move before it
    HOLD = 0.04  # seconds a shortcut stays down; some tools look at the live modifier state when they handle the event

    def key(self, combo):
        names = [self.MOD if k == "mod" else k for k in combo.split("+")]
        for k in names[:-1]:
            self._key(k, True)
        self.mark()
        self._key(names[-1], True)
        if len(names) > 1:
            self.flush()  # the press goes out at once, so holding it does not delay what is being timed
            time.sleep(self.HOLD)
        for k in reversed(names):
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

    def display_info(self):
        return {}

    def display_problems(self):
        """Reasons this display does not meet the 1920x1080 at 100% rule."""
        return []
