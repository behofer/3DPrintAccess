"""Automatic monitoring: fetches pictures, asks the AI, speaks the result and pauses if the user allowed that.

Never opens a window by itself and never asks: the user may be away or typing somewhere else. Everything that needs
an answer is settled when the monitoring is switched on.
"""
import threading
import time
from dataclasses import replace

import wx

from .. import monitor, vision
from ..i18n import t
from ..printer import control, status
from ..printer.camera import CameraError
from . import pictures


class Watcher:
    def __init__(self, window):
        self._window = window
        self.settings = monitor.load_settings()
        self.monitor = monitor.Monitor(self.settings.minutes)
        self._without_camera = None      # connection that has already been reported
        self._note = None                # last result for the status list
        self._pause_note = None

    # --- news from the main window ---

    def on_connection(self):
        self.monitor.forget()
        self._note = self._pause_note = None

    def on_status(self, old, new):
        run = self.monitor.run
        self.monitor.on_status(old, new)
        if new.state != "PAUSE":
            self._pause_note = None
        if self.monitor.last is None and self.monitor.run != run:
            self._note = None

    def lines(self):
        """For the status list."""
        if not self.settings.enabled:
            return []
        result = [self._pause_note] if self._pause_note else []
        key = "monitor.status_pause" if self.settings.pause else "monitor.status"
        result.append(t(key, minutes=self.settings.minutes))
        if self._note:
            result.append(self._note)
        return result

    def change(self, settings):
        self.settings = settings
        monitor.save_settings(settings)
        self.monitor.minutes = settings.minutes
        self.monitor.forget()      # a check at once shows whether everything works
        self._note = None
        self._without_camera = None

    # --- checking ---

    def tick(self):
        """Called every second."""
        window = self._window
        if not self.settings.enabled or not self.monitor.due(window.status):
            return
        if not hasattr(window.connection, "snapshot"):
            if self._without_camera is not window.connection:
                self._without_camera = window.connection
                window.say(t("monitor.no_camera"))
            return
        config = vision.load_config()     # may have been changed since the last check
        if not (config.key or config.local) or not monitor.consent_given(config):
            self.settings = replace(self.settings, enabled=False)
            monitor.save_settings(self.settings)
            window.say(t("monitor.stopped_key" if monitor.consent_given(config) else "monitor.stopped_consent"))
            window.show_status()
            return
        check, connection, current = self.monitor.begin(), window.connection, window.status
        threading.Thread(target=self._work, args=(check, connection, config, current), daemon=True).start()

    def _work(self, check, connection, config, current):
        """On a background thread."""
        verdict, problem = None, None
        try:
            picture = connection.snapshot()
            sent = pictures.crop(picture) if config.crop else picture
            verdict = vision.check(config, sent, status.summary(current), self._window.drawings(connection, current))
        except CameraError:
            problem = t("vision.error.camera")
        except vision.VisionError as error:
            problem = t(error.args[0], **error.args[1])
        except Exception:
            wx.CallAfter(lambda: self._window and self._failed(check, t("monitor.unexpected")))
            raise
        if problem:
            wx.CallAfter(lambda: self._window and self._failed(check, problem))
        else:
            wx.CallAfter(lambda: self._window and self._answered(check, verdict))

    def _failed(self, check, problem):
        if check is not self.monitor.checking:
            return
        text = t("monitor.failed", problem=problem)
        self._remember(text)
        if self.monitor.failed(check):
            self._window.say(text)
        else:
            self._window.log(text)
        self._window.show_status()

    def _remember(self, text):
        self._note = t("monitor.last", time=time.strftime("%H:%M"), text=text)

    def _answered(self, check, verdict):
        window, outcome = self._window, self.monitor.answered(check, verdict)
        if outcome == "stale":
            return
        text = f"{t(f'monitor.kind.{verdict.kind}')} {verdict.text}".strip()
        self._remember(text)
        if outcome == "look_again":
            window.log(t("monitor.look_again", text=text))
        elif outcome in ("problem", "still_problem"):
            paused = self._pause(check)
            if paused:
                self._pause_note = t("monitor.paused_note", time=time.strftime("%H:%M"), text=verdict.text)
                window.say(t("monitor.paused", text=verdict.text))
            elif outcome == "problem":
                window.say(t("monitor.problem", text=verdict.text))
            else:       # the long text is known, it is still in the history
                window.log(text)
                window.speak(t("monitor.still_problem"))
        elif outcome == "news":
            window.say(t("monitor.result", text=text))
        else:
            window.log(t("monitor.result", text=text))
            if outcome == "blind":
                window.say(t("monitor.blind"))
        window.show_status()

    def _pause(self, check):
        """True if the command was sent. Silent: no questions, and no other command gets replaced."""
        window = self._window
        if not (self.settings.pause and self.monitor.may_pause(check, window.status)
                and control.PAUSE.possible(window.status) and window.controller.pending is None and window.job is None):
            return False
        try:
            window.controller.start(control.PAUSE)
        except control.NotConnected:
            return False
        self.monitor.paused = True
        return True
