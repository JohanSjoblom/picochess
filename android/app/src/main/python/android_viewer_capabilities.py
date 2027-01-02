"""Feature declarations supplied only by Android's signature-verified OEX viewer resolver."""
KNOWN=frozenset(("native-graphics-follows-overlay-v1","heritage-renderer-v1","explicit-artwork-opt-in-v1"))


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

