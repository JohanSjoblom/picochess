"""Replace the Pi's wrapper probe with the verified embedded artwork capability."""
import re


def patch(source):
    check = (rb'if "/mame/" in (self\.state\.engine_file|old_file) and '
             rb'self\.state\.dgtmenu\.get_engine_rdisplay\(\)(:\n +\w+_art =)')
    source, found = re.subn(check, rb'if "/mame/" in \1 and '
        rb'self.state.dgtmenu.get_engine_rdisplay() and not self.android_embedded_retro(\1)\2', source)
    if found != 5:
        raise ValueError("Upstream retro wrapper selection changed")

    def opened(match):
        indent = match[1]
        notify = b"True" if len(indent) == 12 else b"False"
        return match[0] + indent + b"await self.android_update_retro_artwork(notify=" + notify + b")\n"

    source, found = re.subn(rb'(?m)^( +)await self\.engine\.open_engine\(\)\n', opened, source)
    if found != 6:
        raise ValueError("Upstream retro engine startup paths changed")
    return source
