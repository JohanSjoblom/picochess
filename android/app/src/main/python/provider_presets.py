"""Candidate pure provider preset compiler. No I/O or host mutation.
Caller MUST get signed asset from installed APK via verified identity/revision.
Untrusted third-party assets receive same generic validator, never exception capabilities.
"""
from android_custom_levels import EngineSchema, LevelError, _canonical_name, _namekey, _optkey
MAX_PROVIDER_LEVELS=128
GROUP_ORDER=("Other","Paper & Concept Engines","Mainframe & Minicomputer Classics","Computational Chess Milestones","Pico Personalities","Old DOS Chess Programs")
MODERN_GROUP_ORDER=("Standard Engines (A–H)","Human-like Engines","Style & Fun Engines","Other Modern Engines")
GROUPS=set(GROUP_ORDER+MODERN_GROUP_ORDER)
# Old provider assets are matched by exact signed content; no label guessing.
_LEGACY_MODERN_GROUPS={('oex:de.molli.picochess.engines.extra:libpatricia51.so', 'a1d7333f4e74a3b56398d9e3a16a7fb4a61bed67ceaac9057c413572cd88472a'): 'Style & Fun Engines', ('oex:de.molli.picochess.engines.gyal.localtest:libgyal.so', '5884ebd154f77a3ff9681eec89c5e913299569d6e09e81e94b4c155d90e1350c'): 'Style & Fun Engines', ('oex:de.molli.picochess.engines.maia1.localtest:libmaia1.so', '14ec85a8f4110994931c6084f1d5c46d2624cfcfc54c4525e2e4516e8a8cb2e3'): 'Human-like Engines', ('oex:de.molli.picochess.maia2:libpico_python_maia2_original.so', '149fd31fd52d886dde87f3325b7b90bfe43299e0908d6868de417a99f545ab53'): 'Human-like Engines', ('oex:de.molli.picochess.maia3:libpico_python_maia3.so', '805b8058b90581eecd78c630e525194a3cfc64b0d1ae01c6e8ee434b543593a2'): 'Human-like Engines', ('oex:de.molli.picochess.matilda:libpico_python_matilda.so', '816bb9459d9316bcd02f2690b7bc7bad61ae5906b325b1ff3575f5ed2d17b871'): 'Human-like Engines', ('oex:de.molli.picochess.engines.modern:librodentiv.so', '08777e9190cacc18f4da04560f76e5924d5567e56baf114d3ebeb8fe4f013249'): 'Style & Fun Engines', ('oex:de.molli.picochess.engines.gyal.localtest:libgyal.so', '10522b3faa70f0d324deffb5e33ed9df516c74a09af7f5fd7d8e8d93245acdc2'): 'Style & Fun Engines'}
# OpenTal 1.1 uses an older signed group-less provider asset (no levels).
_LEGACY_MODERN_GROUPS[('oex:de.molli.picochess.engines.modern:libopental11.so', 'd3eb4f77f639e925d36d2c91efd3af58660edf069e351d25ceda35ec7994d240')] = "Style & Fun Engines"

def modern_group_sort(entry):
    value=entry.get("manufacturer")
    return MODERN_GROUP_ORDER.index(value) if value in MODERN_GROUP_ORDER else len(MODERN_GROUP_ORDER)-1
def special_group_sort(entry):
    value=canonical_group(entry.get("manufacturer","")) or "Other"
    return GROUP_ORDER.index(value) if value in GROUP_ORDER else GROUP_ORDER.index("Other")
# Exact old signed content correction, not a name-based engine override. This
# only affects group presentation; future signed manifests define their group.
_OLD_AJEDRECISTA = ("oex:de.molli.picochess.python.historic:libpico_python_ajedrecista.so", "eafc8b22b6f826b833e9eff52330732bacd297034e1d37bc934a225abb8e9ea2")
_GIRAFFE_RECLASS = ("oex:de.molli.picochess.engines.giraffe:libgiraffe2016.so", "be1f85a2dd01dec393011a412c70b1dac75865ef3c671c03bfe4060b0a3d7594")
# Temporary correction for precisely the already-built, signed Randy33 assets.
# Classic and Elite are human-trained, not style/fun; future provider pack
# metadata directly labels both Human-like so no override will be needed then.
_RANDY_LC0_HUMAN_RECLASS = {
    ('oex:de.molli.picochess.engines.gyal.localtest:libclassic.so', '49e7830faa1795fb820b7afbe35564a8c41d946100a7cfe45ca8642bc8ff37e9'),
    ('oex:de.molli.picochess.engines.gyal.localtest:libelitev2.so', '6bc13dfc496a5b9fd2c683e05aed878b0c42cc8cdbd334ef474b48d77c6aa418'),
}

_MAINFRAME_CANONICAL = "Mainframe & Minicomputer Classics"
_MAINFRAME_DISPLAY = "Mainframe Era Classics"
def display_special_group(value):
    # Stable canonical provider metadata/stored assignments are unchanged.
    return _MAINFRAME_DISPLAY if value in (_MAINFRAME_CANONICAL,_MAINFRAME_DISPLAY) else value

def canonical_group(value, ident=None, manifest_hash=None):
    if not isinstance(value,str):return ""
    if value==_MAINFRAME_DISPLAY:return _MAINFRAME_CANONICAL
    if value=="Style & Fun Engines" and (ident,manifest_hash) in _RANDY_LC0_HUMAN_RECLASS:
        return "Human-like Engines"
    if value=="Paper & Concept":return "Paper & Concept Engines"
    if (ident,manifest_hash)==_OLD_AJEDRECISTA and value=="Computational Chess Milestones":return "Paper & Concept Engines"
    return value if value in GROUPS else ""

STANDARD_ENGINES = {'A': 'a-stockf', 'B': 'oex:de.molli.picochess.engines.standard:libtexel112.so', 'C': 'oex:de.molli.picochess.engines.standard:libarasan261.so', 'D': 'oex:de.molli.picochess.engines.modern:librodentiv.so', 'E': 'oex:de.molli.picochess.engines.standard:libzurichess_nidwalden.so', 'F': 'oex:de.molli.picochess.engines.standard:libwyld20171120.so', 'G': 'oex:de.molli.picochess.engines.standard:libgaljoen0412.so', 'H': 'oex:de.molli.picochess.engines.standard:libsayuri20180523.so'}
_STANDARD_TRUSTED = {('oex:de.molli.picochess.engines.modern:librodentiv.so', '611341885e5acf5c8a5220d34793a86d4cf55fccd00419a02d1a86a7c185b712'), ('oex:de.molli.picochess.engines.modern:librodentiv.so', '08777e9190cacc18f4da04560f76e5924d5567e56baf114d3ebeb8fe4f013249'), ('oex:de.molli.picochess.engines.standard:libwyld20171120.so', '192a91fbbf96e44e75f57820eb731ff29680b40278a387448574c304a0134269'), ('oex:de.molli.picochess.engines.standard:libgaljoen0412.so', '98717ae893d951ad92c65286cf6407bf2321b0a2e7e67bdf9c70aaf39dcef4d5'), ('oex:de.molli.picochess.engines.standard:libarasan261.so', '73aaa97a0aa9c38c418c1cffaccf2e87daf44bd141cf9f545d910febd4e22c7f'), ('oex:de.molli.picochess.engines.standard:libzurichess_nidwalden.so', '75922fd40c312cf5bc95a598ee3163344ed171f6449e2ad9b2efac87791467f2'), ('oex:de.molli.picochess.engines.standard:libsayuri20180523.so', '5c375510422ccb8f51b012e3f5daa567a1f8625077fef153b5a0578998bd35eb'), ('oex:de.molli.picochess.engines.standard:libtexel112.so', '539ac6eb110127e5c50be212fa1e55bd1a09a2249ac5f8214eeb465bae9adb7d')}
def group_for_catalog(category, ident, caps):
    signed=canonical_group(caps.get("provider_group",""),ident,caps.get("provider_hash"))
    if category=="modern":
        # Only exact canonical standard providers are promoted by verified asset hash.
        if (ident,caps.get("provider_hash")) in _STANDARD_TRUSTED:return MODERN_GROUP_ORDER[0]
        if signed in MODERN_GROUP_ORDER[1:]:return signed
        return _LEGACY_MODERN_GROUPS.get((ident,caps.get("provider_hash")),"Other Modern Engines")
    if category=="special":return display_special_group(signed) if signed in GROUP_ORDER else "Other"
    return ""

def legacy_giraffe_reclassification(launcher,imports):
    ident,digest=_GIRAFFE_RECLASS
    if imports.get(ident)!="modern":return None
    # Java already restricts this reader to the same signed provider identity.
    raw=signed_manifest(launcher,ident)
    if raw is not None and hashlib.sha256(raw.encode("utf-8")).hexdigest()==digest:return ident
    return None

# These capabilities are available only after independently approved signer+content verification.
# This is intentionally not a generic trust bypass for user-installed APKs.
PIONIER="oex:de.molli.picochess.python.historic:libpico_python_pioneer07.so"
# The identical interface also ships as its own signed artwork provider.
PIONIER_ARTWORK="oex:de.molli.picochess.python.pionierartwork:libpico_python_pioneer07.so"
RODENT="oex:de.molli.picochess.engines.modern:librodentiv.so"
MATILDA="oex:de.molli.picochess.matilda:libpico_python_matilda.so"
FAIRY14="oex:de.molli.picochess.engines.fairy14:libfairy14.so"
FAIRY_VARIANTS={"3check","kingofthehill","atomic","racingkings","antichess"}
# Exact same-signer personality provider IDs only. Profile is a closed combo,
# not a path, despite the generic substring filter matching "file".
PERSONALITY_HYBRID_PROFILES={
    "oex:de.molli.picochess.maiapfleger100:libpico_python_carlsen_hybrid.so": {"Calibrated","Style","Direct Style","Fixed Mix"},
    "oex:de.molli.picochess.maiapfleger100:libpico_python_kasparov_hybrid.so": {"Calibrated","Style","Direct Style","Fixed Mix"},
    "oex:de.molli.picochess.maiapfleger100:libpico_python_karpov_hybrid.so": {"Calibrated","Style","Direct Style","Fixed Mix"},

    "oex:de.molli.picochess.maiapfleger100:libpico_python_hort_hybrid.so": {"Calibrated","Style","Direct Style","Fixed Mix"},
    "oex:de.molli.picochess.maiapfleger100:libpico_python_huebner_hybrid.so": {"direct","calibration","both"},
    "oex:de.molli.picochess.maiapfleger100:libpico_python_molli_hybrid.so": {"Calibrated","Style","Direct Style","Fixed Mix"},
}
RODENT_AUTO_ELO = "min(2800, max(800, int(auto / 50 + 1) * 50))"
ARASAN_STANDARD = 'oex:de.molli.picochess.engines.standard:libarasan261.so'
ARASAN_AUTO_ELO = "min(3450, max(1000, int(auto / 50 + 1) * 50))"
PREVIOUS_C_PATRICIA = 'oex:de.molli.picochess.engines.extra:libpatricia51.so'
GALJOEN_STANDARD = "oex:de.molli.picochess.engines.standard:libgaljoen0412.so"
GALJOEN_AUTO_ELO = "min(2600, max(1500, int(auto / 50 + 1) * 50))"
WASP716 = "oex:de.molli.picochess.engines.requested:libwasp716.so"
WASP_AUTO_ELO = "min(3250, max(1500, int(auto / 50 + 1) * 50))"
_EXACT_RANDY_AUTO_RANGE = {
    "oex:de.molli.picochess.engines.requested:libhoney142.so": (1000,3000),
    "oex:de.molli.picochess.engines.randy:libshashchess421.so": (1320,3190),
    "oex:de.molli.picochess.engines.randy:libblackdiamond13b.so": (1000,2900),
    "oex:de.molli.picochess.engines.randy:libbluefish13b.so": (1000,2900),
    "oex:de.molli.picochess.engines.randy:libharmon13b.so": (1000,2900),
    "oex:de.molli.picochess.engines.randy:libokimaguro13b.so": (1000,2900),
}
def exceptional(ident,name,value,option,approved):
    if not approved:return None
    if ident in _EXACT_RANDY_AUTO_RANGE and name=="UCI_Elo" and option["type"]=="spin":
        lo,hi=_EXACT_RANDY_AUTO_RANGE[ident]
        if option["min"]==lo and option["max"]==hi and value==f"min({hi}, max({lo}, int(auto / 50 + 1) * 50))":return value
    if ident==WASP716 and name=="UCI_Elo" and value==WASP_AUTO_ELO and option["type"]=="spin" and option["min"]==1500 and 3250<=option["max"]<=3300:return value
    if ident==ARASAN_STANDARD and name=="UCI_Elo" and value==ARASAN_AUTO_ELO and option["type"]=="spin" and option["min"]==1000 and option["max"]==3450:return value
    if ident==RODENT and name=="UCI_Elo" and value==RODENT_AUTO_ELO and option["type"]=="spin" and option["min"]==800 and option["max"]==2800:return value
    if ident==GALJOEN_STANDARD and name=="UCI_Elo" and value==GALJOEN_AUTO_ELO and option["type"]=="spin" and option["min"]==1500 and option["max"]==2600:return value
    if ident=="oex:de.molli.picochess.engines.standard:libwyld20171120.so" and name in {"RookOpenFileMg","RookOpenFileEg","RookSemiOpenFileMg","RookSemiOpenFileEg"} and option["type"]=="spin" and type(value) is int and option["edit_min"]<=value<=option["edit_max"]:return value
    if name=="Profile" and ident in PERSONALITY_HYBRID_PROFILES and option["type"]=="combo" and isinstance(value,str) and value in PERSONALITY_HYBRID_PROFILES[ident] and value in option["choices"]:return value
    if ident==FAIRY14 and name=="UCI_Variant" and option["type"]=="combo" and isinstance(value,str) and value in FAIRY_VARIANTS and value in option["choices"]:return value
    if ident in {PIONIER,PIONIER_ARTWORK} and name in ("Historical Model","Safety Net") and option["type"]=="check" and type(value) is bool:return value
    if ident==RODENT and name=="Personality" and option["type"]=="combo" and value in option["choices"]:
        # Advertised static bundled combo, not a path accepted from upstream user data.
        if value in ("---","Bosboom.txt") or (isinstance(value,str) and value.isalpha()):return value
    if ident==MATILDA and name=="EngineCmd" and option["type"]=="string" and value in ("auto","<empty>"):return value
    return None

def compile_presets(ident,schema,manifest,*,approved=False):
    """Reject whole invalid level, preserve diagnostics. Do NOT choose level or modify catalog.
    expected manifest {version:1,id:...,category:'special'|'modern',group:...,levels:[{name,options,...}]}
    option values are exact JSON typed scalars. No source parsing or coercion in runtime.
    """
    if not isinstance(manifest,dict) or manifest.get("version")!=1 or manifest.get("id")!=ident:
        raise ValueError("provider identity/version mismatch")
    raw=manifest.get("levels")
    if not isinstance(raw,list) or len(raw)>MAX_PROVIDER_LEVELS:raise ValueError("preset count")
    group=canonical_group(manifest.get("group",""),ident)
    catalog={x["name"]:x for x in schema.options}
    resulting={};errors={}
    used=set()
    for row in raw:
        try:
            if not isinstance(row,dict):raise ValueError("invalid level")
            name=_canonical_name(row.get("name"))
            if _namekey(name) in used:raise ValueError("duplicate level")
            used.add(_namekey(name))
            opts=row.get("options")
            if not isinstance(opts,dict) or not opts or len(opts)>64:raise ValueError("options absent/too many")
            display={}
            if "Variant" in opts or "UCI_Variant" in opts:
                if not approved or ident!=FAIRY14 or not isinstance(opts.get("Variant"),str) or opts.get("Variant") not in FAIRY_VARIANTS or opts.get("Variant")!=opts.get("UCI_Variant"):
                    raise ValueError("unsupported or mismatched variant")
            for key,val in opts.items():
                if key=="Variant":display[key]=val;continue
                opt=catalog.get(key)
                if opt is None:raise ValueError("unknown option: "+key)
                # EngineCmd is dangerous due to command execution semantics even if old
                # custom-level policy does not classify the abbreviation as managed.
                special=exceptional(ident,key,val,opt,approved)
                if special is not None:display[key]=special;continue
                if _optkey(key).endswith("cmd"):raise ValueError("command restricted")
                display.update(schema.validate({key:val}))
            resulting[name]={k:("true" if v else "false") if type(v) is bool else str(v) for k,v in display.items()}
        except (ValueError,TypeError,LevelError) as err:
            errors[str(row.get("name","?")) if isinstance(row,dict) else "?"]=str(err)
    return group,resulting,errors

# Runtime adapters. Java asset reader requires same signer as host. Revision and
# exact manifest hash are checked again against the actual startup process.
import hashlib,json

def signed_manifest(launcher,ident):
    """Read only the Java signature-gated asset; avoid logging its content."""
    read=getattr(launcher,"providerPresetConfig",None)
    if not read:return None
    raw=read(ident)
    if raw is None:return None
    raw=str(raw)
    if len(raw.encode("utf-8"))>65536:raise ValueError("provider metadata too large")
    return raw

def catalog_revision(launcher,ident):
    """Cheap installation fingerprint, not the content signature of user levels."""
    read = getattr(launcher,"legacyEngineRevision",None) or getattr(launcher,"engineRevision",None)
    revision = read(ident) if read else None
    return str(revision) if revision else None

def provider_catalog_changed(launcher,ident,caps):
    """Refresh after install changes even without a signed provider asset."""
    current = catalog_revision(launcher,ident)
    if current and current != caps.get("catalog_revision"):
        return True
    cached=caps.get("provider_hash")
    raw=signed_manifest(launcher,ident)
    if raw is None:return bool(cached)
    if not cached or hashlib.sha256(raw.encode("utf-8")).hexdigest()!=cached:return True
    return str(launcher.engineRevision(ident))!=caps.get("provider_revision")
PROVIDER_MARKER="PicoChess_AndroidProviderPreset"
def provider_schema(ident,revision,protocol):
    schema=EngineSchema.from_protocol("provider-preset",revision,protocol)
    if ident!=WASP716:return schema
    # Wasp's real upper reported Elo varies 3255/3256 by process. Use the
    # highest safe common 50-point step, only for this signed provider schema.
    if schema.identity!={"name":"Wasp 7.16","author":"John Stanback"}:raise ValueError("Wasp identity changed")
    rows=[];found=False
    for row in schema.options:
        if row["name"]=="UCI_Elo":
            if row["type"]!="spin" or row["min"]!=1500 or not 3250<=row["max"]<=3300:raise ValueError("Wasp Elo schema changed")
            row={**row,"max":3250,"edit_max":3250,"default":3250};found=True
        rows.append(row)
    if not found:raise ValueError("Wasp Elo option absent")
    return EngineSchema._build(schema.profile_id,schema.revision,schema.identity,tuple(rows))

def read_signed_presets(launcher,ident,revision,protocol):
    raw=signed_manifest(launcher,ident)
    if raw is None:return None
    if str(launcher.engineRevision(ident)) != revision:raise ValueError("provider revision changed")
    manifest=json.loads(raw)
    # Some genuine legacy UCI engines lack an id name (e.g. Kaissa).
    # Group-only metadata changes presentation, not any engine option.
    if (isinstance(manifest,dict) and manifest.get("version")==1
            and manifest.get("id")==ident and manifest.get("levels")==[]):
        group = canonical_group(manifest.get("group",""),ident,hashlib.sha256(raw.encode("utf-8")).hexdigest())
        return dict(provider_group=group,provider_levels=[],provider_revision=revision,
                    provider_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),provider_signature=None)
    schema=provider_schema(ident,revision,protocol)
    group,presets,errors=compile_presets(ident,schema,manifest,approved=True)
    group=canonical_group(group,ident,hashlib.sha256(raw.encode("utf-8")).hexdigest())
    return dict(provider_group=group,provider_levels=list(presets),provider_revision=revision,provider_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),provider_signature=schema.signature)

# Exact Randy Dec7 LC0 original profiles carry PicoChess's managed Analysis=false.
# The same-signer Java asset reader already gates these manifests; match full
# signed text as an additional constraint, not a generic managed-option bypass.
_RANDY_LC0_NO_ANALYSIS = {
    ('oex:de.molli.picochess.engines.randy:libdragontooth03.so', 'd124816e1eedde62043f51a0e23d68b14845d01a6965c5b3b4a0077ea0f9cbfc'),
    ('oex:de.molli.picochess.engines.gyal.localtest:libgyal.so', 'c7048dfe3114cc423ebf12a92785c52dadf7424f08dc4855c59112c6d008f636'),
    ('oex:de.molli.picochess.engines.gyal.localtest:libclassic.so', '49e7830faa1795fb820b7afbe35564a8c41d946100a7cfe45ca8642bc8ff37e9'),
    ('oex:de.molli.picochess.engines.gyal.localtest:libelitev2.so', '6bc13dfc496a5b9fd2c683e05aed878b0c42cc8cdbd334ef474b48d77c6aa418'),
    ('oex:de.molli.picochess.engines.gyal.localtest:libmaiarandy.so', '35674854e2c0e23196d29ee3187d8c210136da927b5ada94d7c8ec0dc6cccba4'),
    ('oex:de.molli.picochess.engines.gyal.localtest:liblc0maia3.so', 'c02ef2e272cb5636cd4e2fd74f5de9c662e80e3cb9fbf5369ed5bb8aa3b538bf'),
}

def resolve_provider_preset(launcher,ident,revision,protocol,name,caps):
    if str(launcher.engineRevision(ident)) != revision:raise ValueError("provider revision changed")
    raw=signed_manifest(launcher,ident)
    if raw is None:raise ValueError("provider metadata unavailable")
    if len(raw.encode("utf-8"))>65536 or hashlib.sha256(raw.encode("utf-8")).hexdigest()!=caps.get("provider_hash"):
        raise ValueError("provider metadata changed")
    if str(launcher.engineRevision(ident)) != revision:raise ValueError("provider revision changed")
    schema=provider_schema(ident,revision,protocol)
    if schema.signature!=caps.get("provider_signature"):raise ValueError("schema changed")
    _,presets,_=compile_presets(ident,schema,json.loads(raw),approved=True)
    if name not in presets:raise ValueError("preset unavailable")
    if (ident,caps.get("provider_hash")) in _RANDY_LC0_NO_ANALYSIS:
        # The core consumes this PicoChess pseudo-option; never send it as a
        # model path or grant arbitrary provider control over managed options.
        return {**presets[name], "Analysis": "false"}
    return presets[name]
