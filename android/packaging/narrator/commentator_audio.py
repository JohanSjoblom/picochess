"""Narrator-only cancellation. Ordinary PicoTalker queue entries stay unchanged."""
import asyncio,logging,subprocess,shutil,uuid,hashlib,json,math,re
from pathlib import Path
from functools import lru_cache
from time import monotonic
LOG=logging.getLogger(__name__)


GAIN_METADATA=Path(__file__).with_name("narrator_gain.json")

def _stat_key(path):
    st=Path(path).stat()
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)

@lru_cache(maxsize=4)
def _load_gain_map(path,stat_key):
    try:
        # Compact private sidecar, no directory scanning. Refresh after atomic replace/edit.
        data=json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema")!=1 or data.get("units")!="dB-absolute-source":
            return {}
        values=data.get("sha256_gain_db",{})
        if not isinstance(values,dict):return {}
        return {key:float(value) for key,value in values.items()
                if re.fullmatch(r"[a-f0-9]{64}",key)
                and isinstance(value,(int,float)) and not isinstance(value,bool)
                and math.isfinite(value) and -60<=value<=12}
    except (OSError,ValueError,TypeError,AttributeError):
        return {}

@lru_cache(maxsize=2048)
def _clip_digest(path,stat_key):
    try:
        with open(path,"rb") as stream:
            digest=hashlib.sha256()
            for chunk in iter(lambda:stream.read(65536),b""):digest.update(chunk)
        # Reject raced file changes; stat-key cache also survives APK/PWA relocation.
        if _stat_key(path)!=stat_key:return None
        return digest.hexdigest()
    except OSError:return None

def narrator_gain_db(path):
    """Absolute per-source gain in dB. Missing/invalid sidecar or SHA uses legacy behavior."""
    try:
        meta=str(GAIN_METADATA)
        values=_load_gain_map(meta,_stat_key(meta))
        if not values:return None
        path=str(Path(path))
        return values.get(_clip_digest(path,_stat_key(path)))
    except (OSError,TypeError):return None

def _original_speed(path,gain_db):
    return gain_db is not None or any(x in str(path) for x in ('/Commentators-PRIVATE-REVIEW/','/private-commentator-banks/','/commentators/'))

def _sox_command(path,speed,gain_db):
    if gain_db is None:return ['play',path,'tempo',str(speed)]
    # SoX's input ReplayGain must not be added to our absolute measurement.
    # Peak bound is already in gain sidecar, and at speed=1 there is no tempo distortion.
    return ['play','--replay-gain','off',path,'gain',str(gain_db)]

def valid(clip,prefs,low_time=False):
    try:return bool(prefs()[0] and not low_time and clip.still_current())
    except Exception:return False

def native_player(talker,clip,prefs,sf,np):
    """Use actual native stream, write in small blocks; abort only current narrator stream if obsolete."""
    live=lambda:valid(clip,prefs,talker.low_time)
    if not live():return True
    try:
        # Distinguish original newly recorded commentary from ordinary move voice settings.
        gain_db=narrator_gain_db(clip.path)
        original=_original_speed(clip.path,gain_db)
        samples,rate=sf.read(clip.path,dtype='float32',always_2d=True)
        if talker.speed_factor!=1 and not original:samples=talker._audiotsm_process(samples)
        effective=gain_db if gain_db is not None else talker._read_replaygain_track_gain(clip.path)
        samples=talker._apply_replaygain_track_gain(samples,effective)
        if not live():return True
        with talker.native_stream_lock:
            if not live():return True
            if not talker._ensure_native_stream(rate,samples.shape[1]):return False
            stream=talker.native_stream
            block=max(1,int(rate*.04))
            for i in range(0,len(samples),block):
                if not live():
                    # No other voice owns this stream while this narrator-only queue item is active.
                    try:stream.abort()
                    except Exception:pass
                    talker._close_native_stream()
                    return True
                stream.write(samples[i:i+block])
            if not live():
                try:stream.abort()
                except Exception:pass
                talker._close_native_stream()
            return True
    except Exception as exc:
        LOG.debug('cancelable native Narrator failure: %s',exc)
        talker._close_native_stream()
        return False

async def local_player(talker,clip,prefs,sf,np,native_available):
    if not valid(clip,prefs,talker.low_time):return False
    if talker.use_native_audio and native_available:
        done=await asyncio.to_thread(native_player,talker,clip,prefs,sf,np)
        if done:return True
    if not valid(clip,prefs,talker.low_time):return False
    # Same SoX route as existing talker, but own process and cancel only that process.
    if not shutil.which('play'):return False
    talker._apply_playback_volume('sox')
    gain_db=await asyncio.to_thread(narrator_gain_db,clip.path)
    if not valid(clip,prefs,talker.low_time):return False
    original=_original_speed(clip.path,gain_db)
    speed=1.0 if original else talker.speed_factor
    process=None
    try:
        process=await asyncio.create_subprocess_exec(*_sox_command(clip.path,speed,gain_db),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        started=monotonic()
        while process.returncode is None and valid(clip,prefs,talker.low_time) and monotonic()-started<120:
            try:await asyncio.wait_for(process.wait(),.05)
            except asyncio.TimeoutError:pass
        return process.returncode==0
    except (OSError,asyncio.CancelledError):return False
    finally:
        if process and process.returncode is None:
            try:process.terminate();await asyncio.wait_for(process.wait(),.25)
            except (ProcessLookupError,asyncio.TimeoutError):
                if process.returncode is None:
                    try:process.kill();await process.wait()
                    except ProcessLookupError:pass

async def web_player(talker,clip,prefs):
    """Tag only Narrator clips and monitor them independently; ordinary WebAudio messages untouched."""
    if not valid(clip,prefs,talker.low_time):return False
    if not talker._should_emit_web_audio() or not talker.web_audio_emitter:return False
    gain_db=await asyncio.to_thread(narrator_gain_db,clip.path)
    if not valid(clip,prefs,talker.low_time):return False
    original=_original_speed(clip.path,gain_db)
    data=await asyncio.to_thread(talker._encode_voice_file_for_web,clip.path,1.0 if original else talker.speed_factor)
    if not data or not valid(clip,prefs,talker.low_time):return False
    tag=uuid.uuid4().hex;data['narrator_id']=tag
    if gain_db is not None:data['gain']=10**(gain_db/20)  # absolute linear source gain, applied once client-side
    talker.web_audio_emitter(data)
    async def monitor():
        try:
            deadline=monotonic()+120
            while valid(clip,prefs,talker.low_time) and monotonic()<deadline:
                await asyncio.sleep(.05)
        finally:
            # Selectively flush current/queued Narrator only. Benign if already finished.
            try:talker.web_audio_emitter({'narrator_cancel':tag})
            except Exception:pass
    task=asyncio.create_task(monitor());tasks=getattr(talker,'_narrator_audio_monitors',None)
    if tasks is None:tasks=set();talker._narrator_audio_monitors=tasks
    tasks.add(task);task.add_done_callback(tasks.discard)
    return True

async def stop_monitors(talker):
    tasks=list(getattr(talker,'_narrator_audio_monitors',()))
    for t in tasks:t.cancel()
    if tasks:await asyncio.gather(*tasks,return_exceptions=True)
