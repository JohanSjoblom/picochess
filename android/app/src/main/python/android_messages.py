"""Locale for Android-owned messages; English for non-German devices."""
from contextvars import ContextVar

web_language = ContextVar("pico_oex_language", default=None)

def message(launcher, english, german):
    selected = web_language.get()
    if selected is not None:
        return german if selected == "de" else english
    getter = getattr(launcher, "useGermanMessages", None)
    return german if getter and getter() else english
