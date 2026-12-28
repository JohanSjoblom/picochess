"""Private optional rendering of the chosen Narrator Clip; never selects an extra remark."""
import asyncio, copy, hashlib, json, logging, re, unicodedata
from functools import lru_cache
from pathlib import Path
from time import monotonic
LOG = logging.getLogger(__name__)
INDEX = Path(__file__).with_name("narrator_text_index.json")
MODES = ("voice", "text", "both")

def output_mode():
    try:
        from piconarrator import SETTINGS
        values=json.loads(SETTINGS.read_text())
        path=getattr(SETTINGS,"path",None)
        mode = str(values.get("output",_android_output(str(path),statkey(path)) if path is not None else "voice")).strip().lower()
        return mode if mode in MODES else "voice"
    except (OSError,ValueError,TypeError,AttributeError,ImportError):
        return "voice"

@lru_cache(maxsize=3)
def _android_output(path,key):
    from configobj import ConfigObj
    try:
        return str(ConfigObj(path,encoding="utf-8").get("narrator-output","voice")).strip().lower()
    except Exception:
        return "voice"

def voice_prefs(prefs):
    """Stop only a Narrator playback when switching to text; other speech untouched."""
    current=prefs()
    return (bool(current[0] and output_mode()!="text"), *current[1:])

def statkey(path):
    s=Path(path).stat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

@lru_cache(maxsize=2048)
def clip_sha(path,key):
    try:
        h=hashlib.sha256()
        with open(path,"rb") as f:
            while chunk:=f.read(65536): h.update(chunk)
        return h.hexdigest() if statkey(path)==key else None
    except OSError:return None

@lru_cache(maxsize=3)
def load_index(path,key):
    try:
        d=json.loads(Path(path).read_text(encoding="utf-8"))
        if statkey(path)!=key or d.get("schema")!=1:return {}
        return d.get("sha256_text",{}) if isinstance(d.get("sha256_text"),dict) else {}
    except (OSError,ValueError,AttributeError):return {}

def safe_text(text):
    if not isinstance(text,str):return None
    # Strip control characters, not spoken words. No inferred labels/fabricated fallback.
    text=" ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if 0<len(text)<=600 else None

def caption_eligible(entry):
    """Use expected SHA only for candidate eligibility; _safe_path verifies actual bytes before draw."""
    if output_mode()!="text":return True
    try:
        h=entry.get("derived_sha256") or entry.get("source_sha256")
        value=load_index(str(INDEX),statkey(INDEX)).get(h,{})
        return isinstance(value,dict) and safe_text(value.get("text")) is not None
    except (OSError,TypeError,AttributeError):return False

def transcript(path):
    try:
        path=str(Path(path))
        key=clip_sha(path,statkey(path))
        data=load_index(str(INDEX),statkey(INDEX))
        record=data.get(key,{})
        return safe_text(record.get("text")) if isinstance(record,dict) else None
    except (OSError,TypeError,AttributeError):return None

def clock_pages(text,width):
    """Word-aware wrapping like DgtDisplay._convert_pico_string, but no lost characters."""
    # Latin transliteration for physical segmented clocks, full text stays intact for web.
    text=unicodedata.normalize("NFKD",text).encode("ascii","ignore").decode("ascii")
    text=" ".join(text.split())
    pages=[];line=""
    for word in text.split():
        if line and len(line)+1+len(word)>width:pages.append(line);line=""
        while len(word)>width:pages.append(word[:width]);word=word[width:]
        if word:line=(line+" "+word).strip()
    if line:pages.append(line)
    return pages

async def send_selected(talker,clip,prefs):
    """Called exactly once after the ordinary stale/disabled queue gate."""
    if output_mode()=="voice":return True
    try:install_display_hooks()
    except Exception:
        LOG.exception('Narrator text display hook failed')
        return output_mode()!='text'
    def guard():
        try:
            return bool(prefs()[0] and output_mode() in ("text","both") and not talker.low_time and clip.still_current())
        except Exception:return False
    if guard():
        text=await asyncio.to_thread(transcript,clip.path)
        if text and guard():
            # Only DgtDisplay gets the tagged existing text message. No feedback into
            # ordinary PicoTalker / PgnDisplay, and no reuse of PICOTUTOR_MSG markers.
            from dgt.api import Message
            from dgt.display import DgtDisplay
            from utilities import msgdisplay_devices
            m=Message.SHOW_TEXT(text_string=text)
            m.narrator_text_guard=guard
            m.narrator_text_first_deadline=monotonic()+3
            for device in tuple(msgdisplay_devices):
                if isinstance(device,DgtDisplay):
                    await device.add_to_queue(copy.deepcopy(m))
            LOG.info("Narrator text queued topic=%s",clip.category)
        else:
            LOG.info("Narrator text unavailable/stale topic=%s",clip.category)
    # Text-only means deliberately no audio even if transcript isn't yet available.
    return output_mode()!="text"

def message_live(msg):
    guard=getattr(msg,"narrator_text_guard",None)
    if guard is None:return True
    try:return bool(guard())
    except Exception:return False

async def display_selected(display,message,token):
    import chess
    from dgt.api import Dgt
    from dgt.board import Rev2Info
    from utilities import DispatchDgt
    def current():
        try:return bool(getattr(display,"_narrator_text_token",None) is token and message_live(message) and display.play_move==chess.Move.null() and not display._inside_main_menu())
        except Exception:return False
    async def frame(text,dev,maxtime):
        if not current():return
        valid_until=monotonic()+2
        # wait=True: never delete another component's pending clock or move message.
        m=Dgt.DISPLAY_TEXT(web_text=text if dev=="web" else "",large_text=text[:11],medium_text=text[:8],
            small_text=text[:6],beep=False,maxtime=maxtime,devs={dev},wait=True)
        m.narrator_text_guard=lambda:current() and monotonic()<valid_until
        await DispatchDgt.fire(m)
    if monotonic()>message.narrator_text_first_deadline or not current():return
    text=message.text_string
    await frame(text,"web",min(12,max(3,len(text)/15)))
    if Rev2Info.get_web_only():return
    # Existing Boris/Sargon word-chunk technique. Explicit widths avoid truncation on XL & Pi.
    # Serial clocks support 6 (XL), 8 (DGT3000) or 11 (Revelation), use 6 unless Rev2.
    serial_width=11 if Rev2Info.get_new_rev2_mode() else 6
    pi_width=11 if Rev2Info.get_new_rev2_mode() else 8
    serial=clock_pages(text,serial_width);pi=clock_pages(text,pi_width)
    for i in range(max(len(serial),len(pi))):
        if not current():return
        if i<len(serial):await frame(serial[i],"ser",1.3)
        if i<len(pi):await frame(pi[i],"i2c",1.3)
        for _ in range(13):
            if not current():return
            await asyncio.sleep(.1)

def install_display_hooks():
    """Private runtime hooks; preserve all upstream legacy handlers verbatim."""
    from dgt.display import DgtDisplay
    from dgt.iface import DgtIface
    from dgt.api import Message
    from dispatcher import Dispatcher
    if getattr(DgtDisplay,"_narrator_text_installed",False):return
    old=DgtDisplay._process_message
    passive=tuple(getattr(Message,n) for n in ("DGT_SERIAL_NR","DGT_CLOCK_TIME","CLOCK_TIME","NEW_DEPTH","NEW_SCORE","NEW_PV","WEB_ANALYSIS") if hasattr(Message,n))
    async def handle(self,msg):
        if isinstance(msg,Message.SHOW_TEXT) and hasattr(msg,"narrator_text_guard"):
            task=getattr(self,"_narrator_text_task",None)
            if task and not task.done():task.cancel()
            token=object(); self._narrator_text_token=token
            if message_live(msg):
                self._narrator_text_task=asyncio.create_task(display_selected(self,msg,token))
            return
        if not isinstance(msg,passive):
            self._narrator_text_token=None
            task=getattr(self,"_narrator_text_task",None)
            if task and not task.done():task.cancel()
        return await old(self,msg)
    DgtDisplay._process_message=handle
    # Check before ordinary dispatcher queue handling and again before a delayed maxtime item.
    dispatch=Dispatcher.process_dispatch_message
    async def safe_dispatch(self,msg):
        if message_live(msg):return await dispatch(self,msg)
    Dispatcher.process_dispatch_message=safe_dispatch
    dispatch_delayed=Dispatcher._process_message
    async def safe_delayed(self,msg,dev):
        if message_live(msg):return await dispatch_delayed(self,msg,dev)
    Dispatcher._process_message=safe_delayed
    iface=DgtIface._process_message
    async def safe_iface(self,msg):
        if not message_live(msg):return True
        return await iface(self,msg)
    DgtIface._process_message=safe_iface
    DgtDisplay._narrator_text_installed=True
