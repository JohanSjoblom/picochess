#!/usr/bin/env python3
"""Stage two Android-only switches in a disposable copy of the ORIGINAL web client."""
import argparse
from pathlib import Path

def patch(webroot):
    path=webroot/"web/picoweb/static/js/app.js"
    source=path.read_text()
    edits={
        "function updateWebAudioMuteButtonVisibility() {": """function isPicoChessAndroidAudio() {
    return isLocalWebClient() && navigator.userAgent.includes('PicoChessAndroid/');
}

function updateWebAudioMuteButtonVisibility() {""",
        'if (!isRemoteClient || webAudioMode === "off") {':
            'if ((!isRemoteClient && !isPicoChessAndroidAudio()) || webAudioMode === "off") {',
        'Boolean(enabled) && !isLocalWebClient();':
            'Boolean(enabled) && (!isLocalWebClient() || isPicoChessAndroidAudio());',
        "muteButton.addClass('is-muted is-visible').show();": """if (isPicoChessAndroidAudio()) {
            muteButton.toggleClass('is-muted', isCurrentAudioMuted()).addClass('is-visible').show();
        } else {
            muteButton.addClass('is-muted is-visible').show();
        }""",
        '    setSpeechMuted(true);':
            '    setSpeechMuted(isPicoChessAndroidAudio() ? picoAndroidSessionMuted : true);',
        'var speechMuted = true;\nvar backendAudioMuted = true;': """// The local Android WebView permits audio without a touch gesture.
var picoAndroidSessionMuted = false;
var picoAndroidAppPaused = false;
var speechMuted = !isPicoChessAndroidAudio();
var backendAudioMuted = !isPicoChessAndroidAudio();""",
        'function talk(text) {': """function talk(text) {
    if (picoAndroidAppPaused) return;""",
        'function queueBackendAudio(clip) {': """function queueBackendAudio(clip) {
    if (picoAndroidAppPaused) return;""",
        'function playNextBackendAudio() {': """function playNextBackendAudio() {
    if (picoAndroidAppPaused) return;""",
        'function analyze(position_update) {': """function picoAndroidSetSessionPaused(paused) {
    if (!isPicoChessAndroidAudio() || picoAndroidAppPaused === !!paused) return;
    picoAndroidAppPaused = !!paused;
    if (paused) {
        stopBackendAudioPlayback();
        if (speechAvailable) speechSynthesis.cancel();
        if (window.analysis) stopAnalysis();
    } else if (window.analysis) {
        analyze(true);
    }
}

function analyze(position_update) {
    if (picoAndroidAppPaused) return;""",
        '    var isMuted = !!muted;':
            '    var isMuted = !!muted;\n    if (isPicoChessAndroidAudio()) picoAndroidSessionMuted = isMuted;',

    }
    for old,new in edits.items():
        if source.count(old)!=1:
            raise SystemExit("Audioport: unerwartete Upstream-Änderung in app.js, bitte prüfen.")
        source=source.replace(old,new)
    path.write_text(source)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("staged_core",type=Path)
    patch(p.parse_args().staged_core)
