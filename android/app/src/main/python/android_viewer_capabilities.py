"""Feature declarations supplied only by Android's signature-verified OEX viewer resolver."""
KNOWN=frozenset(('presentation-order-v1','native-graphics-follows-overlay-v1',
    'structured-position-telemetry-v1','heritage-renderer-v1','explicit-artwork-opt-in-v1',
    'historical-trace-v1','paper-trace-v1','reason-trace-v1','board-trace-v1',
    'console-dec-v1','console-its-v1','console-chess-v1'))
# These are existing parser protocols, not installed provider identities.
HISTORIC_PROTOCOLS={'paper-trace-v1':'turochamp','reason-trace-v1':'ajedrecista',
    'board-trace-v1':'bernstein1957','console-dec-v1':'machack_dec_enhanced',
    'console-its-v1':'machack_its','console-chess-v1':'chess46'}

def resolve(launcher, provider):
    if not isinstance(provider,str) or not provider.startswith('oex:'):return frozenset()
    try:
        raw=launcher.viewerCapabilities(provider)
        if raw is None:return frozenset()
        tokens=str(raw).split(',') if str(raw) else []
        if len(tokens)>len(KNOWN) or len(tokens)!=len(set(tokens)):return frozenset()
        return frozenset(t for t in tokens if t in KNOWN)
    except Exception:return frozenset()

def engine_has(engine, feature):
    return feature in getattr(engine,'_android_viewer_capabilities',frozenset())

def historic_protocol(capabilities):
    if 'historical-trace-v1' not in capabilities:return None
    found=[role for feature,role in HISTORIC_PROTOCOLS.items() if feature in capabilities]
    return found[0] if len(found)==1 else None
