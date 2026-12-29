"""Main window: a status list, a history list and a menu. Native controls only."""
import shutil
import threading
import time
from pathlib import Path

import wx
import wx.adv

from .. import __version__, announce, slicing, vision
from ..i18n import number, t
from ..printer import control, credentials, filament, status
from ..printer.camera import CameraError
from ..printer.connection import PrinterConnection
from ..printer.models import tested_name
from ..printer.simulator import PracticePrinter
from ..printer.start import remote_name, start_action
from ..printer.upload import UploadError
from ..profiles import FALLBACK_MATERIALS, Library
from .announcement_test import AnnouncementTestDialog
from .filament_dialog import FilamentDialog
from .slice_dialog import PRINT, SAVE, ResultDialog, SliceDialog
from .vision_dialogs import DescriptionDialog, VisionSettingsDialog, crop

HISTORY_LIMIT = 500
CHECK_MS = 1000
QUESTION_DELAY_MS = 400     # let the announcement start before the window opens
NAVIGATION_KEYS = (wx.WXK_UP, wx.WXK_DOWN, wx.WXK_LEFT, wx.WXK_RIGHT, wx.WXK_HOME, wx.WXK_END,
                   wx.WXK_PAGEUP, wx.WXK_PAGEDOWN)


class MainWindow(wx.Frame):
    def __init__(self):
        super().__init__(None, title=t("app.name"), size=(720, 520))
        self.connection = None
        self.controller = None
        self.status = None
        self.job = None          # filament change started by this app
        self.asking = False      # a question to the user is open
        self.unasked = None      # code of a printer question that still has to be shown
        self.busy = None         # text of a running background task (slicing, copying)
        self._untested_accepted = False
        self.library = Library()
        threading.Thread(target=self.library.preload, daemon=True).start()   # reads thousands of files
        self._build_menu()

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        # Screen readers take the name of a list from the label created directly before it.
        sizer.Add(wx.StaticText(panel, label=t("main.status")), 0, wx.LEFT | wx.TOP, 8)
        self.status_list = wx.ListBox(panel, choices=[t("main.not_connected")])
        self.status_list.SetSelection(0)
        self.lines = self.status_list.GetStrings()
        self.status_list.Bind(wx.EVT_KEY_DOWN, self._on_list_key)
        self.status_list.Bind(wx.EVT_KILL_FOCUS, self._on_list_left)
        sizer.Add(self.status_list, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(panel, label=t("main.history")), 0, wx.LEFT, 8)
        self.history = wx.ListBox(panel)
        sizer.Add(self.history, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        self.status_list.SetFocus()
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _event: self._check_overdue(), self.timer)
        self.timer.Start(CHECK_MS)

    def _build_menu(self):
        bar = wx.MenuBar()
        for title, entries in (
            ("menu.printer", (("menu.connect", self.connect), ("menu.practice", self.practice),
                              ("menu.speak_status", self.speak_status), ("menu.disconnect", self.disconnect),
                              ("menu.exit", self.Close))),
            ("menu.print", (("menu.pause", self.pause), ("menu.resume", self.resume),
                            ("menu.answer", self.answer), ("menu.cancel", self.cancel))),
            ("menu.model", (("menu.slice", self.slice_model), ("menu.print_file", self.print_sliced_file))),
            ("menu.filament", (("menu.load", self.load_filament), ("menu.unload", self.unload_filament))),
            ("menu.camera", (("menu.describe", self.describe_picture), ("menu.vision", self.set_up_vision))),
            ("menu.help", (("menu.test", self.test_announcements), ("menu.about", self.about))),
        ):
            menu = wx.Menu()
            for label, action in entries:
                item = menu.Append(wx.ID_ANY, t(label))
                self.Bind(wx.EVT_MENU, lambda _event, action=action: action(), item)
            bar.Append(menu, t(title))
        self.SetMenuBar(bar)

    # --- speaking -----------------------------------------------------------

    def say(self, *texts):
        """Announce texts and keep them in the history."""
        for text in texts:
            self.history.Append(f"{time.strftime('%H:%M')} {text}")
            if self.history.GetCount() > HISTORY_LIMIT:
                self.history.Delete(0)
        if texts:
            self.speak(" ".join(texts))   # one piece: a second Windows notification would replace the first

    def speak(self, text):
        try:
            if announce.app_in_foreground():
                window = wx.GetActiveWindow() or self
                announce.by_notification(window.GetHandle(), text)
            else:
                wx.adv.NotificationMessage(t("app.name"), text, self).Show()
        except OSError:
            pass   # the text is still in the window

    def speak_status(self):
        if self.status is None:
            self.speak(t("main.not_connected") if self.connection is None else t("main.connecting"))
            return
        self._show_status()
        self.speak(status.summary(self.status))

    # --- printer ------------------------------------------------------------

    def connect(self):
        try:
            printers = credentials.load()
        except credentials.CredentialsError as error:
            self.say(t(error.args[0]))
            return
        chosen = printers[0]
        if len(printers) > 1:
            names = [self._printer_name(printer.serial) for printer in printers]
            with wx.SingleChoiceDialog(self, t("main.choose"), t("main.choose_title"), names) as dialog:
                if dialog.ShowModal() != wx.ID_OK:
                    return
                chosen = printers[dialog.GetSelection()]
        self._use(lambda *callbacks: PrinterConnection(chosen, *callbacks))
        self.say(t("main.connecting"))

    @staticmethod
    def _printer_name(serial):
        model, end = tested_name(serial), serial[-4:]
        return t("main.printer_tested", model=model, end=end) if model else t("main.printer_untested", end=end)

    def practice(self):
        self._use(lambda report, reply, _problem: PracticePrinter(report, reply))
        self.say(t("main.practice_started"))

    def _use(self, create):
        self._drop_connection()
        connection = None

        # Everything arrives on a background thread. Late news of an old connection is ignored.
        def on_window_thread(handler):
            return lambda value: wx.CallAfter(
                lambda: self and connection is self.connection and handler(value))

        self.connection = connection = create(*map(on_window_thread,
                                                   (self._on_report, self._on_reply, self._on_problem)))
        self.controller = control.Controller(connection.send)
        connection.start()

    def _drop_connection(self):
        connection, self.connection, self.status = self.connection, None, None
        self.controller, self.job, self._untested_accepted = None, None, False
        if connection:
            connection.close()

    def disconnect(self):
        self._drop_connection()
        self._set_lines([t("main.not_connected")])
        self.say(t("main.disconnected"))

    def _on_report(self, raw):
        old, self.status = self.status, status.parse(raw, self.connection.serial)
        self.controller.on_status(self.status)
        news = status.changes(old, self.status)
        self._show_status()
        self.say(*news)
        if self.job and self.job.ended(self.status):
            self._finish_filament()
        self._notice_question(old)

    def _notice_question(self, old):
        """Open the question of the printer by itself, as soon as the user is in this app."""
        known = old.codes if old else ()
        for code in self.status.codes:
            if code in control.ANSWERABLE and code not in known:
                self.unasked = code
        if self.unasked not in self.status.codes:
            self.unasked = None
        if self.unasked and announce.app_in_foreground():
            wx.CallLater(QUESTION_DELAY_MS, self._show_question)

    def _on_activate(self, event):
        event.Skip()
        if event.GetActive() and self.unasked:
            wx.CallLater(QUESTION_DELAY_MS, self._show_question)

    def _show_question(self):
        """Only if the user is in the main window: never on top of another dialog."""
        if not self or not self.unasked or self.asking or not self.IsEnabled() or not announce.app_in_foreground():
            return
        self.unasked = None
        self.answer()

    def _on_reply(self, reply):
        problem = self.controller.on_reply(reply)
        if problem:
            self.say(t(problem))
            if self.job and not self.job.started:
                self.job = None

    def _check_overdue(self):
        action = self.controller and self.controller.overdue()
        if action:
            self.say(t("control.overdue.nozzle_off" if action is filament.NOZZLE_OFF else "control.overdue"))
            if self.job and not self.job.started:
                self.job = None
        if self.job and self.job.overdue():
            self.say(t("change.overdue"))

    def _on_problem(self, key):
        self.status = None
        self._set_lines([t(key)])
        self.say(t(key))

    def _show_status(self):
        self._set_lines(status.lines(self.status))

    def _set_lines(self, lines):
        self.lines = lines
        self._refresh_lines(keep_selected=self.status_list.HasFocus())

    def _refresh_lines(self, keep_selected):
        """Change only what differs, so that the reading position stays.

        Every change of the selected line makes the screen reader speak it, in between our own
        announcements. While the user is in the list this line waits until the next arrow key.
        """
        box, lines = self.status_list, self.lines
        kept = box.GetSelection() if keep_selected else wx.NOT_FOUND
        for index, line in enumerate(lines):
            if index >= box.GetCount():
                box.Append(line)
            elif index != kept and box.GetString(index) != line:
                box.SetString(index, line)
        while box.GetCount() > len(lines):
            box.Delete(box.GetCount() - 1)
        if box.GetSelection() == wx.NOT_FOUND:
            box.SetSelection(0)

    def _on_list_key(self, event):
        event.Skip()
        if event.GetKeyCode() in NAVIGATION_KEYS:
            wx.CallAfter(lambda: self and self._refresh_lines(keep_selected=False))

    def _on_list_left(self, event):
        event.Skip()
        wx.CallAfter(lambda: self and self._refresh_lines(keep_selected=self.status_list.HasFocus()))

    # --- control ------------------------------------------------------------

    def pause(self):
        self._act(control.PAUSE)   # no question: often urgent, and it can be undone

    def resume(self):
        if self.status and set(self.status.codes) & set(control.ANSWERABLE):
            self.answer()   # with an open question the printer would stop again at once
            return
        self._act(control.RESUME, lambda: self._confirm("resume"))

    def cancel(self):
        if self.status and filament.ABORT_CHANGE.possible(self.status):
            self._abort_filament()
            return
        self._act(control.CANCEL, lambda: self._confirm("cancel", job=self.status.job or t("ask.unnamed_job")))

    def answer(self):
        self.unasked = None
        codes = self.status.codes if self.status else ()
        if control.FILAMENT_VISIBLE in codes:
            choice = self._ask(t("ask.filament.text"), t("ask.filament.yes"), t("ask.filament.no"),
                               t("ask.later"))
            if choice != wx.ID_CANCEL:
                self._act(control.CONFIRM_FILAMENT if choice == wx.ID_YES else control.PUSH_AGAIN)
        elif control.FILAMENT_EMPTY in codes:
            self._act(control.FILAMENT_INSERTED, lambda: self._confirm("inserted"))
        else:
            self.speak(t("control.nothing_to_answer") if self.status else t("control.no_printer"))

    # --- filament -------------------------------------------------------------

    def _choose_materials(self, kind):
        """(old, new) or None"""
        with FilamentDialog(self, kind, self.library.materials(self._printer_profile()), self.status.loaded_type) as dialog:
            return dialog.choice() if dialog.ShowModal() == wx.ID_OK else None

    def unload_filament(self):
        # Material does not matter for this check
        if not self._possible(filament.unload(FALLBACK_MATERIALS[0])):
            return
        chosen = self._choose_materials("unload")
        if chosen:
            old, _new = chosen
            if self._act(filament.unload(old), lambda: self._confirm("unload", temperature=old.hot)):
                self.job = filament.Job("unload", old)

    def load_filament(self):
        if not self._possible(filament.load(*FALLBACK_MATERIALS, True)):
            return
        chosen = self._choose_materials("load")
        if chosen and self.status:
            old, new = chosen
            action = filament.load(old, new, self.status.new_protocol)
            temperature = filament.purge_temperature(old, new)
            if self._act(action, lambda: self._confirm("load", name=new.label, temperature=temperature)):
                self.job = filament.Job("load", new)

    def _finish_filament(self):
        job, self.job = self.job, None
        result = job.result(self.status)
        self.say(t(f"change.result.{result}"))
        try:
            if result == "loaded":
                self.connection.send(filament.material_command(job.material))
            if filament.NOZZLE_OFF.possible(self.status) and not filament.NOZZLE_OFF.successful(self.status):
                self.controller.start(filament.NOZZLE_OFF)
        except control.NotConnected:
            self.say(t("control.overdue.nozzle_off"))

    def _abort_filament(self):
        if self._act(filament.ABORT_CHANGE, lambda: self._confirm("abort_change")):
            if self.job:
                self.job.aborted = True
            try:
                self.controller.start(filament.NOZZLE_OFF)
            except control.NotConnected:
                self.say(t("control.overdue.nozzle_off"))

    # --- slicing and printing -----------------------------------------------------

    def _in_background(self, busy, work, done):
        """Run work() on a thread, then done(result) here. Expected errors become announcements."""
        def run():
            try:
                result = work()
            except (slicing.SliceError, vision.VisionError) as error:
                key, values = error.args
                wx.CallAfter(lambda: self and finish(lambda: self._show_error(t(key, **values))))
            except CameraError:
                wx.CallAfter(lambda: self and finish(lambda: self.say(t("vision.error.camera"))))
            except UploadError:
                wx.CallAfter(lambda: self and finish(lambda: self.say(t("error.upload"))))
            except Exception:
                wx.CallAfter(lambda: self and finish(lambda: self.say(t("error.unexpected"))))
                raise
            else:
                wx.CallAfter(lambda: self and finish(lambda: done(result)))

        def finish(action):
            self.busy = None
            action()
        self.busy = busy
        self.say(busy)
        threading.Thread(target=run, daemon=True).start()

    def _is_busy(self):
        if self.busy:
            self.speak(self.busy)
        return bool(self.busy)

    def _show_error(self, text):
        """The first line is spoken and kept, technical details are only in the dialog."""
        self.say(text.splitlines()[0])
        wx.MessageBox(text, t("app.name"), wx.OK | wx.ICON_ERROR, self)

    def _choose_file(self, title, pattern):
        with wx.FileDialog(self, t(title), wildcard=t(pattern),
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            return Path(dialog.GetPath()) if dialog.ShowModal() == wx.ID_OK else None

    def _printer_profile(self):
        """Profile name of the connected printer or None."""
        if not self.connection or not self.status:
            return None
        return self.library.printer_name(self.connection.model_id, self.status.nozzle_diameter)

    def slice_model(self):
        if self._is_busy():
            return
        source = self._choose_file("slice.choose_model", "slice.model_files")
        if source is None:
            return
        with SliceDialog(self, source, self.library, self._printer_profile()) as dialog:
            job = dialog.job if dialog.ShowModal() == wx.ID_OK else None
        if job:
            self._in_background(t("slice.running", file=source.name), lambda: slicing.run(job, self.library),
                                self._show_result)

    def print_sliced_file(self):
        if self._is_busy():
            return
        file = self._choose_file("print.choose_file", "print.files")
        if file:
            self._in_background(t("print.reading", file=file.name), lambda: slicing.inspect(file), self._show_result)

    @staticmethod
    def result_lines(sliced):
        """Problems first."""
        lines = []
        if sliced.missing:
            lines.append(t("print.warning", text=t("result.missing", count=sliced.missing)))
        if sliced.outside:
            lines.append(t("print.warning", text=t("result.outside")))
        lines += [t("result.warning", text=text) for text in sliced.warnings]
        if sliced.minutes is not None:
            lines.append(t("result.time", duration=status.duration_text(sliced.minutes)))
        if sliced.grams is not None:
            lines.append(t("result.weight", grams=number(sliced.grams)))
        if sliced.layers:
            lines.append(t("result.layers", layers=sliced.layers))
        lines.append(t("result.parts", count=sliced.parts))
        if sliced.size:
            lines.append(t("result.size", width=number(sliced.size[0]), depth=number(sliced.size[1]),
                           height=number(sliced.size[2])))
        if sliced.plates > 1:
            lines.append(t("result.plates", count=sliced.plates))
        lines.append(t("result.printer", printer=sliced.printer))
        lines.append(t("result.filament", type=sliced.filament_type))
        return lines

    def _show_result(self, sliced):
        lines = self.result_lines(sliced)
        self.say(t("result.ready", file=sliced.file.name), lines[0].rstrip(".") + ".")
        while True:   # after saving, the result is still there to be printed
            with ResultDialog(self, lines) as dialog:
                choice = dialog.ShowModal()
            if choice == SAVE:
                self._save(sliced.file)
            else:
                break
        if choice == PRINT:
            self._print(sliced)

    def _save(self, file):
        with wx.FileDialog(self, t("result.save_title"), defaultFile=file.name, wildcard=t("print.files"),
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            target = Path(dialog.GetPath())
        try:
            if target != file:
                shutil.copyfile(file, target)
            self.say(t("result.saved", file=target.name))
        except OSError as error:
            self.say(t("error.file", details=error.strerror or "-"))

    def print_warnings(self, sliced):
        """Everything that does not fit together. The user decides anyway."""
        warnings = []
        printer = self._printer_profile()
        if printer and printer != sliced.printer:
            warnings.append(t("print.wrong_printer", file=sliced.printer, printer=printer))
        loaded = self.status.loaded_type
        if loaded and sliced.filament_type and loaded != sliced.filament_type:
            warnings.append(t("print.wrong_filament", file=sliced.filament_type, loaded=loaded))
        if self.status.filament_present is False:
            warnings.append(t("print.no_filament"))
        if sliced.missing:
            warnings.append(t("result.missing", count=sliced.missing))
        if sliced.outside:
            warnings.append(t("result.outside"))
        return warnings

    def _print(self, sliced):
        try:
            action = start_action(sliced.file)
        except (OSError, KeyError, ValueError):
            self.say(t("error.not_sliced"))
            return
        if self._is_busy() or not self._possible(action) or not self._accept_untested():
            return
        if not self._possible(action):   # the connection may be gone after the warning
            return
        warnings = "".join(f"{t('print.warning', text=text)}\n\n" for text in self.print_warnings(sliced))
        duration = status.duration_text(sliced.minutes) if sliced.minutes is not None else "?"
        if not self._confirm("start_print", warnings=warnings, job=action.command["subtask_name"], duration=duration):
            return
        if not self._possible(action):
            return
        connection = self.connection
        self._in_background(t("print.uploading"),
                            lambda: connection.upload(sliced.file, remote_name(sliced.file)),
                            lambda _result: connection is self.connection and self._act(action))

    # --- sending ----------------------------------------------------------------

    def _act(self, action, confirm=None):
        """Check, warn, check again (the printer goes on while a question is open), send. True if sent."""
        connection = self.connection
        if not self._possible(action):
            return False
        if not self._accept_untested():
            return False
        if confirm and not (self._possible(action) and confirm()):
            return False
        if connection is not self.connection or not self._possible(action):
            return False
        try:
            self.controller.start(action)
        except control.NotConnected:
            self.say(t("control.no_printer"))
            return False
        self.say(t(f"control.sent.{action.name}"))
        return True

    def _accept_untested(self):
        """Warn once per connection. The user decides."""
        connection = self.connection
        if not self.status.tested and not self._untested_accepted:
            if not self._confirm("untested"):
                return False
            self._untested_accepted = connection is self.connection
        return connection is self.connection

    def _possible(self, action):
        if self.status is None:
            self.speak(t("control.no_printer"))
        elif self.job and action.name in ("load", "unload"):   # also between sending and the first step
            self.speak(t("control.not_now.changing"))
        elif action.possible(self.status):
            return True
        elif self.status.change_step is not None:
            self.speak(t("control.not_now.changing"))
        elif action.code:
            self.speak(t("control.already_answered"))
        else:
            self.speak(t(f"control.not_now.{action.name}", state=status.state_text(self.status)))
        return False

    def _confirm(self, question, **values):
        return self._ask(t(f"ask.{question}.text", **values), t(f"ask.{question}.yes"),
                         t(f"ask.{question}.no")) == wx.ID_OK

    def _ask(self, text, yes, no, later=None):
        """Buttons say what they do. The safe button has the focus and is also Escape."""
        style = wx.ICON_WARNING | wx.CANCEL | wx.CANCEL_DEFAULT | (wx.YES_NO if later else wx.OK)
        with wx.MessageDialog(self, text, t("app.name"), style) as dialog:
            if later:
                dialog.SetYesNoCancelLabels(yes, no, later)
            else:
                dialog.SetOKCancelLabels(yes, no)
            self.asking = True
            try:
                return dialog.ShowModal()
            finally:
                self.asking = False

    # --- camera -------------------------------------------------------------------

    def set_up_vision(self):
        with VisionSettingsDialog(self, vision.load_config()) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return False
        self.say(t("vision.saved"))
        return True

    def describe_picture(self):
        if self._is_busy():
            return
        if self.status is None:
            self.speak(t("control.no_printer"))
            return
        if not hasattr(self.connection, "snapshot"):
            self.speak(t("vision.practice"))
            return
        config = vision.load_config()
        if not config.key and not config.local:
            if not self.set_up_vision():
                return
            config = vision.load_config()
        if not vision.consent_given(config):
            if not self._confirm("vision", host=config.host):
                return
            vision.remember_consent(config)
        if self.status is None:
            self.speak(t("control.no_printer"))
            return
        connection, summary = self.connection, status.summary(self.status)
        question = control.FILAMENT_VISIBLE in self.status.codes

        def work():
            picture = connection.snapshot()
            sent = crop(picture) if config.crop else picture
            return sent, vision.describe(config, sent, summary, question)
        self._in_background(t("vision.running"), work, self._show_description)

    def _show_description(self, result):
        picture, text = result
        # The dialog reads the text itself. From the background only the first sentence is announced.
        self.say(t("vision.ready") if announce.app_in_foreground() else f"{t('vision.ready')} {text}")
        with DescriptionDialog(self, text) as dialog:
            save = dialog.ShowModal() == wx.ID_SAVEAS
        if not save:
            return
        with wx.FileDialog(self, t("vision.save_picture").replace("&", ""), defaultFile="3dprintaccess.jpg",
                           wildcard="JPEG|*.jpg", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            target = Path(dialog.GetPath())
        try:
            target.write_bytes(picture)
            self.say(t("result.saved", file=target.name))
        except OSError as error:
            self.say(t("error.file", details=error.strerror or "-"))

    # --- help and exit --------------------------------------------------------

    def test_announcements(self):
        with AnnouncementTestDialog(self) as dialog:
            dialog.ShowModal()

    def about(self):
        wx.MessageBox(t("app.about", version=__version__), t("app.about_title"), wx.OK | wx.ICON_INFORMATION, self)

    def _on_close(self, event):
        if self.job and event.CanVeto() and not self._confirm("quit"):
            event.Veto()
            return
        self.timer.Stop()
        self._drop_connection()
        event.Skip()
