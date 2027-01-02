"""Candidate pure provider preset compiler. No I/O or host mutation.
Caller MUST get signed asset from installed APK via verified identity/revision.
Untrusted third-party assets receive same generic validator, never exception capabilities.
"""
from android_custom_levels import EngineSchema, LevelError, _canonical_name, _namekey, _optkey
import hashlib,json,pkgutil
from pathlib import Path

def _load_legacy_policy():
    # Chaquopy installs packaged non-code data alongside this module; loader
    # access also works when the source is tested directly on the desktop.
    raw=pkgutil.get_data(__name__,"legacy-provider-policy.json")
    if raw is None:raw=Path(__file__).with_name("legacy-provider-policy.json").read_bytes()
    if len(raw)>65536 or hashlib.sha256(raw).hexdigest()!=POLICY_SHA256:raise ValueError("Invalid signed build legacy policy")
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get("schema")!=1:raise ValueError("Unsupported legacy policy schema")
    return data
POLICY_SHA256="ee6f1d554de7439f025b6137c2001f8874afba65310589a0c74d2563db84714b"
_POLICY=_load_legacy_policy()

def legacy_display_label(binary,label):
    return next((replacement for b,old,replacement in _POLICY["legacy_display_aliases"] if b==binary and old==label),label)

MAX_PROVIDER_LEVELS=128
GROUP_ORDER=("Other","Paper & Concept Engines","Mainframe & Minicomputer Classics","Computational Chess Milestones","Pico Personalities","Pico Personalities Legacy","Old DOS Chess Programs")
MODERN_GROUP_ORDER=("Standard Engines (A–H)","Human-like Engines","Style & Fun Engines","Other Modern Engines")
GROUPS=set(GROUP_ORDER+MODERN_GROUP_ORDER)
# Old provider assets are matched by exact signed content; no label guessing.
_LEGACY_MODERN_GROUPS = {(a,b):label for a,b,label in _POLICY['legacy_modern_groups']}
# OpenTal 1.1 uses an older signed group-less provider asset (no levels).

def modern_group_sort(entry):
    value=entry.get("manufacturer")
    return MODERN_GROUP_ORDER.index(value) if value in MODERN_GROUP_ORDER else len(MODERN_GROUP_ORDER)-1
def special_group_sort(entry):
    value=canonical_group(entry.get("manufacturer","")) or "Other"
    return GROUP_ORDER.index(value) if value in GROUP_ORDER else GROUP_ORDER.index("Other")
# Exact old signed content correction, not a name-based engine override. This
# only affects group presentation; future signed manifests define their group.
_OLD_GROUP_CORRECTION = tuple(_POLICY['old_group_correction'])
_GIRAFFE_RECLASS = tuple(_POLICY['old_category_correction'])
# Temporary correction for precisely the already-built, signed Randy33 assets.
# Classic and Elite are human-trained, not style/fun; future provider pack
# metadata directly labels both Human-like so no override will be needed then.
_RANDY_LC0_HUMAN_RECLASS = {tuple(x) if isinstance(x,list) else x for x in _POLICY['old_human_group_corrections']}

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
    if (ident,manifest_hash)==_OLD_GROUP_CORRECTION and value=="Computational Chess Milestones":return "Paper & Concept Engines"
    return value if value in GROUPS else ""

STANDARD_ENGINES = _POLICY['standard_slots']
_STANDARD_TRUSTED = {tuple(x) if isinstance(x,list) else x for x in _POLICY['standard_verified']}
# Only exact, previously signed manifest content and an existing signed group.
# Group presentation does not grant capabilities or grant engine trust.
_LEGACY_PERSONALITY_MANIFESTS = frozenset(_POLICY['legacy_personality_manifest_hashes'])
def group_for_catalog(category, ident, caps):
    signed=canonical_group(caps.get("provider_group",""),ident,caps.get("provider_hash"))
    if category=="modern":
        # Only exact canonical standard providers are promoted by verified asset hash.
        if (ident,caps.get("provider_hash")) in _STANDARD_TRUSTED:return MODERN_GROUP_ORDER[0]
        if signed in MODERN_GROUP_ORDER[1:]:return signed
        return _LEGACY_MODERN_GROUPS.get((ident,caps.get("provider_hash")),"Other Modern Engines")
    if category=="special" and signed=="Pico Personalities" and caps.get("provider_hash") in _LEGACY_PERSONALITY_MANIFESTS:
        return "Pico Personalities Legacy"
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
PIONIER = _POLICY['historical_model_provider']
# The identical interface also ships as its own signed artwork provider.
PIONIER_ARTWORK = _POLICY['historical_model_artwork_provider']
RODENT = _POLICY['personality_combo_provider']
MATILDA = _POLICY['empty_command_provider']
FAIRY14 = _POLICY['variant_provider']
FAIRY_VARIANTS = {tuple(x) if isinstance(x,list) else x for x in _POLICY['variants']}
# Exact same-signer personality provider IDs only. Profile is a closed combo,
# not a path, despite the generic substring filter matching "file".
PERSONALITY_HYBRID_PROFILES = {a:set(vals) for a,vals in _POLICY['legacy_closed_profile_choices'].items()}
RODENT_AUTO_ELO = _POLICY['personality_auto_elo_formula']
ARASAN_STANDARD = _POLICY['standard_elo_provider']
ARASAN_AUTO_ELO = _POLICY['standard_auto_elo_formula']
PREVIOUS_C_PATRICIA = _POLICY['previous_slot_c_provider']
GALJOEN_STANDARD = _POLICY['standard_bounded_elo_provider']
GALJOEN_AUTO_ELO = _POLICY['standard_bounded_auto_elo_formula']
WASP716 = _POLICY['variable_elo_provider']
WASP_AUTO_ELO = _POLICY['variable_auto_elo_formula']
_EXACT_RANDY_AUTO_RANGE = {a:tuple(b) for a,b in _POLICY['legacy_elo_ranges'].items()}
def exceptional(ident,name,value,option,approved):
    if not approved:return None
    if name=="UCI_Elo" and option["type"]=="spin" and type(option.get("min")) is int and type(option.get("max")) is int:
        lo,hi=option["min"],option["max"]
        if 0<=lo<=hi<=10000 and value==f"min({hi}, max({lo}, int(auto / 50 + 1) * 50))":return value
    for rule in _POLICY["legacy_option_rules"]:
        if ident not in rule["providers"] or name not in rule["names"] or option["type"]!=rule["type"]:continue
        if "min_eq" in rule and option.get("min")!=rule["min_eq"]:continue
        if "max_range" in rule and not rule["max_range"][0]<=option.get("max",-1)<=rule["max_range"][1]:continue
        if "values" in rule and value in rule["values"]:return value
        kind=rule.get("value_kind")
        if kind=="bounded_integer" and type(value) is int and option["edit_min"]<=value<=option["edit_max"]:return value
        if kind=="boolean" and type(value) is bool:return value
        if kind=="closed_combo" and isinstance(value,str) and value in option["choices"] and (value in rule.get("allowed_values",()) or rule.get("allow_alpha") and value.isalpha()):return value
    if name=="Profile" and option["type"]=="combo" and isinstance(value,str):
        allowed=PERSONALITY_HYBRID_PROFILES.get(hashlib.sha256(ident.encode("utf-8")).hexdigest())
        # Approved signed providers may advertise this fixed, path-free profile vocabulary.
        if allowed is None:
            closed={"Calibrated","Style","Direct Style","Fixed Mix"}
            choices=option.get("choices",())
            if choices and set(choices)<=closed:allowed=closed
        if allowed is not None and value in allowed and value in option["choices"]:return value
    if name=="UCI_Variant" and option["type"]=="combo" and isinstance(value,str) and value in FAIRY_VARIANTS and value in option["choices"]:return value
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
                if not approved or not isinstance(opts.get("Variant"),str) or opts.get("Variant") not in FAIRY_VARIANTS or opts.get("Variant")!=opts.get("UCI_Variant"):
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
    for rule in _POLICY["schema_overrides"]:
        if ident!=rule["provider"]:continue
        if schema.identity!=rule["identity"]:raise ValueError("Legacy engine identity changed")
        rows=[];found=False
        for row in schema.options:
            if row["name"]==rule["name"]:
                if row["type"]!=rule["type"] or row["min"]!=rule["min_eq"] or not rule["max_range"][0]<=row["max"]<=rule["max_range"][1]:
                    raise ValueError("Legacy engine option schema changed")
                row={**row,**rule["replace"]};found=True
            rows.append(row)
        if not found:raise ValueError("Legacy engine option absent")
        schema=EngineSchema._build(schema.profile_id,schema.revision,schema.identity,tuple(rows))
    return schema

def replace_generated_levels(ident,caps):
    raw=caps.get("provider_levels")
    if caps.get("provider_errors") or not caps.get("provider_signature") or not isinstance(raw,(list,tuple)) or not raw:return False
    if caps.get("provider_replace_generated") is True:return True
    for rule in _POLICY["legacy_catalog_replacements"]:
        if ident!=rule["provider"]:continue
        if rule.get("require_standard_hash") and (ident,caps.get("provider_hash")) not in _STANDARD_TRUSTED:continue
        if "level_count" in rule and len(raw)==rule["level_count"]:return True
        if "levels" in rule and list(raw)==rule["levels"]:return True
    return False

def legacy_slot_fallback(slot):
    return _POLICY["legacy_slot_fallbacks"].get(str(slot))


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
    return dict(provider_group=group,provider_levels=list(presets),provider_revision=revision,provider_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),provider_signature=schema.signature,
                provider_errors=errors,
                provider_replace_generated=(manifest.get("replace_generated") is True and bool(presets) and not errors))

# Exact Randy Dec7 LC0 original profiles carry PicoChess's managed Analysis=false.
# The same-signer Java asset reader already gates these manifests; match full
# signed text as an additional constraint, not a generic managed-option bypass.
_RANDY_LC0_NO_ANALYSIS = {tuple(x) if isinstance(x,list) else x for x in _POLICY['legacy_no_analysis_manifest_hashes']}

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
