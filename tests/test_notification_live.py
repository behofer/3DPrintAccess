"""Does the announcement really leave our process? Listens from a second process.

Off by default, because a running screen reader may speak it:
    set PRINTACCESS_LIVE=1 && pytest tests/test_notification_live.py
"""
import os
import subprocess
import sys

import pytest
import wx

from printaccess import announce

LISTENER = '''
import time, comtypes.client, comtypes
comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U
automation = comtypes.client.CreateObject(U.CUIAutomation8, interface=U.IUIAutomation5)
class Handler(comtypes.COMObject):
    _com_interfaces_ = [U.IUIAutomationNotificationEventHandler]
    def IUIAutomationNotificationEventHandler_HandleNotificationEvent(self, this, sender, kind, processing, text, activity):
        if activity == "3DPrintAccess":
            print(ascii(text), flush=True)
        return 0
handler = Handler()
automation.AddNotificationEventHandler(automation.GetRootElement(), U.TreeScope_Subtree, None, handler)
print("ready", flush=True)
end = time.time() + 5
while time.time() < end:
    comtypes.client.PumpEvents(0.1)
'''


@pytest.mark.skipif(not os.environ.get("PRINTACCESS_LIVE"), reason="may be spoken aloud")
def test_notification_reaches_other_processes():
    listener = subprocess.Popen([sys.executable, "-c", LISTENER], stdout=subprocess.PIPE, text=True)
    assert listener.stdout.readline().strip() == "ready"
    app = wx.App()
    frame = wx.Frame(None, title="3DPrintAccess test")
    frame.ShowWithoutActivating()
    for delay, text in ((1500, "Prüfung eins"), (1600, "Prüfung zwei")):
        wx.CallLater(delay, announce.by_notification, frame.GetHandle(), text)
    wx.CallLater(3000, frame.Destroy)
    app.MainLoop()
    output, _ = listener.communicate(timeout=15)
    assert output.splitlines() == [ascii("Prüfung eins"), ascii("Prüfung zwei")]
