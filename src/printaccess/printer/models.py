"""What we know about printer models. Untested models are allowed, but the app says so."""

# Start of the serial number -> model name. Only add models that somebody has really tried.
TESTED = {"030": "A1 mini"}


def device_prefix(serial):
    return serial[:3]


def tested_name(serial):
    """Name of a tested model or None."""
    return TESTED.get(device_prefix(serial))
