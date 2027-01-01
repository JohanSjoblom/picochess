"""Strict WebAssembly build inputs. The checked-in release policy supplies pins."""
from pathlib import Path, PurePosixPath
import hashlib,json,os,zipfile,re
STARTUP_ASSETS=('dos-runtime/fflate.js','dos-runtime/FFLATE-LICENSE')
OPTIONAL_DOS=('dos-runtime/emulators.js','dos-runtime/EMULATORS-LICENSE','dos-runtime/wdosbox.js','dos-runtime/wdosbox.wasm','dos-runtime/wlibzip.js','dos-runtime/wlibzip.wasm')
RUNTIME=('pyodide/pyodide.js','pyodide/pyodide.asm.js','pyodide/pyodide.asm.wasm','pyodide/pyodide-lock.json','pyodide/python_stdlib.zip','python-chess.zip','dependencies.zip')
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def safe(rel):
    p=PurePosixPath(rel)
    if p.is_absolute() or '..' in p.parts or '\\' in rel or p.as_posix()!=rel:raise ValueError('Unsafe input path '+rel)
    return p
def filepin(root,rel,row):
    p=root/safe(rel)
    if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root.resolve()) or p.stat().st_size!=row['size'] or sha(p)!=row['sha256']:
        raise RuntimeError('Missing/changed build resource '+rel)
    return p
def exact_files(root,paths):
    found={}
    for rel in paths:
        p=root/rel
        if p.is_dir():
            for d,ds,fs in os.walk(p,followlinks=False):
                for n in ds+fs:
                    x=Path(d)/n
                    if x.is_symlink():raise RuntimeError('Build input symlink '+str(x))
                    if x.is_file():found[x.relative_to(root).as_posix()]=x
        elif p.is_file() and not p.is_symlink():found[rel]=p
        else:raise RuntimeError('Build input missing '+str(p))
    return found
def verify_inputs(inputs,engines,manifest):
    if manifest.get('schema')!=1:raise RuntimeError('Unknown build input manifest')
    pins=manifest['runtime']
    if not set(RUNTIME)<=set(pins):raise RuntimeError('Pinned runtime incomplete')
    boot=manifest.get('startup_assets',{})
    if not set(STARTUP_ASSETS)<=set(boot):raise RuntimeError('Missing pinned local ZIP startup runtime')
    if set(boot)-set(STARTUP_ASSETS) not in (set(),set(OPTIONAL_DOS)):raise RuntimeError('Partial/unrecognized DOS runtime')
    actual_boot=exact_files(inputs,('dos-runtime',))
    if set(actual_boot)!=set(boot):raise RuntimeError('Startup runtime file set differs')
    for rel,row in boot.items():filepin(inputs,rel,row)
    # Required SSL package and native dependency used at cold start.
    for pattern in ('pyodide/ssl-', 'pyodide/libopenssl-'):
        if not any(n.startswith(pattern) for n in pins):raise RuntimeError('Missing SSL dependency '+pattern)
    actual=exact_files(inputs,('pyodide','python-chess.zip','dependencies.zip'))
    if set(actual)!=set(pins):raise RuntimeError('Unexpected/missing pinned runtime files')
    for rel,row in pins.items():
        p=filepin(inputs,rel,row)
        if p.suffix in ('.zip','.whl'):
            with zipfile.ZipFile(p) as z:
                if not z.namelist() or z.testzip():raise RuntimeError('Bad runtime archive '+rel)
    epins=manifest.get('engines',{})
    if engines:
        actual=exact_files(engines,[x.name for x in engines.iterdir()])
        if set(actual)!=set(epins):raise RuntimeError('Unexpected/missing optional engine inputs')
        for rel,row in epins.items():filepin(engines,rel,row)
    elif epins:raise RuntimeError('Pinned optional engines need --engines')
    return manifest
def verify_selected(www,catalog,manifest,with_library=False):
    default={'engine/stockfish.js':['engine/stockfish.js','engine/stockfish.wasm']}
    closure={**default,**manifest.get('engine_dependencies',{})}
    extern=manifest.get('library_engines',{})
    for e in catalog:
        k=e['kind'];worker=e.get('worker')
        # All locally packaged engines, not merely JS entrypoints, must have
        # an explicit transitive closure. The given paths must be present.
        if k=='wasm' and isinstance(worker,str) and (www/safe(worker)).is_file():
            deps=closure.get(worker)
            if not isinstance(deps,list) or worker not in deps or len(deps)<2:raise RuntimeError('Dependency closure missing '+e['id'])
            for rel in deps:
                p=www/safe(rel)
                if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(www.resolve()):raise RuntimeError('Missing engine dependency '+str(rel))
                # Optional imported files must correspond to exact pinned build inputs.
                if worker!='engine/stockfish.js' and rel.startswith('engine/'):
                    pin=manifest.get('engines',{}).get(rel.removeprefix('engine/'))
                    if not pin or sha(p)!=pin['sha256'] or p.stat().st_size!=pin['size']:raise RuntimeError('Unpinned engine dependency '+rel)
        elif not with_library and k=='python' and e.get('id')=='pgn_engine':
            # Only the existing upstream replay worker and user-owned/archived
            # games are local in the neutral build. No external library plan,
            # optional private levels/assets, or another Python engine is implied.
            archive=['last_game.pgn','picochess_game_1.pgn','picochess_game_2.pgn','picochess_game_3.pgn','games.pgn']
            if (worker!='pgn-worker.js' or e.get('file')!='pgn_engine/pgn_engine' or
                e.get('profileFile')!='historic/pgn_engine.uci' or e.get('level')!='Last Game' or
                e.get('pgnReplay')!={'protocol':'pgn-replay-v1','optionalGames':[],'archiveFiles':archive}):
                raise RuntimeError('Invalid neutral PGN engine declaration')
            deps=('pgn-worker.js','own-files.js','private-media.js','historic/pgn_engine.py',
                  'historic/pgn-adapter.py','historic/audio_sync.py','historic/pgn_engine.uci',
                  'pgn-catalog.json','pyodide/pyodide.js','pyodide/pyodide.asm.wasm','python-chess.zip')
            for rel in deps:
                p=www/safe(rel)
                if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(www.resolve()):
                    raise RuntimeError('Missing neutral PGN dependency '+rel)
            import configparser
            profiles=configparser.ConfigParser()
            profiles.read_string((www/'historic/pgn_engine.uci').read_text())
            expected=['Last Game','SaveGame1','SaveGame2','SaveGame3','All Games']
            if profiles.sections()!=expected:
                raise RuntimeError('Unexpected neutral PGN profiles')
            for label,name in zip(expected,archive):
                options={'analysis':'false','pgn_game_file':'/upstream/games/'+name,'max_guess':'0','think_time':'1'}
                if label=='All Games':options['game_sequence']='backward'
                if dict(profiles[label])!=options:
                    raise RuntimeError('Unexpected neutral PGN profile options '+label)
            if json.loads((www/'pgn-catalog.json').read_text())!={'games':[],'audio':[]}:
                raise RuntimeError('Private PGN media forbidden in neutral build')
        elif k in ('wasm','python','retro','dos'):
            # No inference from catalogue presence. An explicit external
            # asset plan is required for library variants. Such entries aren't
            # declared offline until device package or user-owned files exist.
            if k=='retro' and not with_library:
                for rel in ('retro-runtime/mmchess.js','retro-runtime/mmchess.wasm'):
                    if not (www/rel).is_file():raise RuntimeError('Incomplete MAME runtime')
                continue
            if k=='dos' and not with_library:
                for rel in (*STARTUP_ASSETS,*OPTIONAL_DOS,worker):
                    if not isinstance(rel,str) or not (www/safe(rel)).is_file():raise RuntimeError('Incomplete DOS runtime')
                continue
            eplan=extern.get(e['id'])
            if not with_library or not isinstance(eplan,list) or not eplan:raise RuntimeError('Missing explicit library asset plan for '+e['id'])
            for x in eplan:
                if not isinstance(x,dict) or not x.get('path') or not isinstance(x.get('sha256'),str) or len(x['sha256'])!=64 or not isinstance(x.get('size'),int) or x['size']<1:
                    raise RuntimeError('Invalid library dependency pin for '+e['id'])
        else:raise RuntimeError('Unsupported catalog engine kind '+str(k))


def cache_metadata(www):
    """Generated PWA metadata only, no filename guessing or obsolete SW regex."""
    www=Path(www)
    marker=json.loads((www/'version.json').read_text())['version']
    if not isinstance(marker,str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9._-]+)?',marker):raise ValueError('Invalid PWA version')
    cfg=(www/'sw-config.js').read_text()
    v=re.search(r"const VERSION = '([^']+)';",cfg)
    cache=re.search(r'const CACHE="([^"\r\n]+)";',cfg)
    files=re.search(r'const FILES=(\[.*?\]);',cfg)
    hashes=re.search(r'const EXACT_STATIC_HASH=(\{.*?\});',cfg)
    if not v or v[1]!=marker or not cache or not files or not hashes:raise ValueError('Missing/inconsistent generated service-worker manifest')
    names=json.loads(files[1]);pins=json.loads(hashes[1])
    if not isinstance(names,list) or not names or not isinstance(pins,dict) or len(names)!=len(set(names)) or set(names)!=set(pins):raise ValueError('Incomplete/duplicate cache file table')
    for name in names:
        if not isinstance(name,str) or not name.startswith('/') or not re.fullmatch(r'[0-9a-f]{64}',pins.get(name,'')):raise ValueError('Invalid cache pin')
        safe(name[1:])
    return {'version':marker,'cache':cache[1],'files':names,'hashes':pins}


def verify_startup_refs(www,cached):
    """Every required HTML startup dependency must exist and be precached.
    No unbounded requests to a dead server before the local UI can load.
    """
    from html.parser import HTMLParser
    from urllib.parse import urlsplit
    class StartRefs(HTMLParser):
        def __init__(self):super().__init__();self.refs=[]
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if tag in ('script','img') and a.get('src'):self.refs.append(a['src'])
            if tag=='link' and a.get('href') and set(a.get('rel','').split())&{'stylesheet','manifest','icon','apple-touch-icon','preload','modulepreload'}:self.refs.append(a['href'])
    parser=StartRefs();parser.feed((www/'index.html').read_text());cache={n.lstrip('/') for n in cached}
    for url in parser.refs:
        u=urlsplit(url)
        if u.scheme or u.netloc:raise RuntimeError('Startup HTML requires remote asset '+url)
        rel=u.path.removeprefix('./').lstrip('/')
        file=www/safe(rel)
        if rel not in cache or not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(www.resolve()):raise RuntimeError('Missing cached startup HTML asset '+rel)
    return sorted(set(parser.refs))
