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
    # Tag-specific cancellation: never flush ordinary move audio.
    def checked(old,new):
        nonlocal source
        if source.count(old)!=1:raise SystemExit("Narrator audio queue anchor changed: "+old[:70])
        source=source.replace(old,new,1)
    checked('var backendAudioElement = null;','var backendAudioElement = null;\nvar backendNarratorId = null;')
    checked('    backendAudioPlaying = true;\n    backendAudioElement = new Audio(', '    backendAudioPlaying = true;\n    backendNarratorId = clip.narrator_id || null;\n    backendAudioElement = new Audio(')
    checked('    backendAudioElement.onended = function () {\n        backendAudioPlaying = false;\n        backendAudioElement = null;\n        playNextBackendAudio();\n    };\n    backendAudioElement.onerror = function () {\n        backendAudioPlaying = false;\n        backendAudioElement = null;\n        playNextBackendAudio();\n    };','    var element = backendAudioElement;\n    function done() {\n        if (backendAudioElement !== element) return;\n        backendAudioPlaying = false;\n        backendAudioElement = null;\n        backendNarratorId = null;\n        playNextBackendAudio();\n    }\n    element.onended = done;\n    element.onerror = done;')
    checked('            backendAudioPlaying = false;\n            backendAudioElement = null;\n        });','            done();\n        });')
    checked('function queueBackendAudio(clip) {','function cancelBackendNarrator(id) {\n    if (!id) return;\n    backendAudioQueue = backendAudioQueue.filter(function (c) { return !c || c.narrator_id !== id; });\n    if (backendNarratorId !== id || !backendAudioElement) return;\n    var element = backendAudioElement;\n    backendAudioElement = null;\n    backendNarratorId = null;\n    backendAudioPlaying = false;\n    element.onended = element.onerror = null;\n    element.pause();\n    element.src = "";\n    playNextBackendAudio();\n}\nfunction queueBackendAudio(clip) {\n    if (clip && clip.narrator_cancel) { cancelBackendNarrator(clip.narrator_cancel); return; }')
    path.write_text(source)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("staged_core",type=Path)
    patch(p.parse_args().staged_core)
