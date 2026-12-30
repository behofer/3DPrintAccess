"""Does the Windows firewall let the announcements of the printer through to this program? Only reads the rules."""
import sys
from pathlib import Path

import comtypes
import comtypes.client

_INBOUND, _BLOCK = 1, 0
_UDP, _ANY_PROTOCOL = 17, 256
_PUBLIC = 4
PROFILES = (1, 2, 4)          # domain, private, public


def judge(rules, current, program):
    """blocked, missing or open. rules: (program, inbound, enabled, action, protocol, profiles)"""
    result = "missing"
    for path, inbound, enabled, action, protocol, profiles in rules:
        if not (enabled and inbound and path and path.lower() == program.lower() and profiles & current
                and protocol in (_UDP, _ANY_PROTOCOL)):
            continue
        if action == _BLOCK:
            return "blocked"     # blocking rules win
        result = "open"
    return result


def check():
    """(blocked, missing, open or unknown; is the network set to public?). Blocks for a moment, for threads."""
    try:
        comtypes.CoInitialize()
    except OSError:
        return "unknown", False
    try:
        policy = comtypes.client.CreateObject("HNetCfg.FwPolicy2", dynamic=True)
        current = policy.CurrentProfileTypes
        if not any(policy.FirewallEnabled(profile) for profile in PROFILES if profile & current):
            return "open", False
        # In a virtual environment the running program is another one than sys.executable.
        program = str(Path(getattr(sys, "_base_executable", None) or sys.executable).resolve())
        rules = []
        for rule in policy.Rules:
            path = rule.ApplicationName
            if path and path.lower() == program.lower():
                rules.append((path, rule.Direction == _INBOUND, rule.Enabled, rule.Action, rule.Protocol, rule.Profiles))
        return judge(rules, current, program), bool(current & _PUBLIC)
    except Exception:      # late bound COM raises many kinds; this is only a hint for the user
        return "unknown", False
    finally:
        comtypes.CoUninitialize()
