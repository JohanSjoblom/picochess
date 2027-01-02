"""Insert a one-time Android MAME folder setup into the genuine Retro picker."""


def patch(text):
    def once(old, new):
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f"Original engine overlay changed; review Android Retro setup: {old}")
        text = text.replace(old, new)
    empty = "&& !_engAllData.some(function(eng) { return eng.category === cat.value; });"
    once(empty, "&& !(cat.value === 'retro' && _isAndroidRetro())\n                        "+empty)
    # Once the Android provider reports the current valid grants, use ordinary
    # PicoChess group, engine, level and favorite rows.
    anchor = "            function openEngineCat(cat) {"
    once(anchor, VIEW + "\n" + anchor)
    start = text.index(anchor)
    end = text.index("            function showEngine() {", start)
    section = text[start:end]
    old = "                Promise.all(["
    close = "                ])\n                    .then(function(results)"
    if section.count(old) != 1 or section.count(close) != 1:
        raise ValueError("Original Retro picker load changed")
    section = section.replace(old, "                (_isAndroidRetro() && cat === 'retro' ? _loadAndroidRetro() : Promise.resolve()).then(function() { return Promise.all([").replace(
        close, "                ]); })\n                    .then(function(results)")
    text = text[:start] + section + text[end:]
    once("                if (!filtered.length) { _showEmptyEngineList(listEl); return; }",
         """                if (_isAndroidRetro() && cat === 'retro' && !manufacturer) _addAndroidRetroSetup(listEl);
                if (!filtered.length) {
                    if (!_isAndroidRetro() || cat !== 'retro') _showEmptyEngineList(listEl);
                    return;
                }""")
    once("                var manufacturers = [];",
         """                if (_isAndroidRetro() && cat === 'retro') _addAndroidRetroSetup(listEl);
                var manufacturers = [];""")
    return text


VIEW = r"""            function _isAndroidRetro() {
                return navigator.userAgent.includes('PicoChessAndroid/');
            }
            var _androidRetroState = {ok:false};
            var _androidRetroRequest = null;
            async function _loadAndroidRetro() {
                if (_androidRetroRequest) return _androidRetroRequest;
                var c = new AbortController();
                var timer = setTimeout(function() { c.abort(); }, 11500);
                _androidRetroRequest = fetch('/android/retro', {cache:'no-store', signal:c.signal})
                    .then(function(r) { if (!r.ok) throw new Error('Retro'); return r.json(); })
                    .then(function(s) { _androidRetroState = s; })
                    .catch(function() { _androidRetroState = {ok:false}; })
                    .finally(function() { clearTimeout(timer); _androidRetroRequest = null; });
                return _androidRetroRequest;
            }
            function _addAndroidRetroSetup(list) {
                var state = _androidRetroState;
                var lang = String((window._picoCurrentSettings || {}).language || document.documentElement.lang || '');
                var de = /^de(?:$|-|_)/i.test(lang);
                var container = document.createElement('div');
                container.id = 'android-retro-setup';
                var button = function(label, url) {
                    var b = document.createElement('a');
                    b.href = url;
                    b.className = 'pico-picker-item';
                    b.textContent = label;
                    container.appendChild(b);
                    return b;
                };
                if (state.installed) {
                    var roms = button(state.configured ? (de ? 'ROM-Ordner ändern' : 'Change ROM folder')
                        : (de ? 'ROM-Ordner auswählen' : 'Choose ROM folder'), '/android/retro/choose-roms');
                    roms.id = 'android-retro-roms';
                    var artwork = button(state.hasArtworkFolder ? (de ? 'Artwork-Ordner ändern' : 'Change artwork folder')
                        : (de ? 'Artwork-Ordner auswählen (optional)' : 'Choose artwork folder (optional)'), '/android/retro/choose-artwork');
                    artwork.id = 'android-retro-artwork';
                }
                var hint = document.createElement('p');
                hint.setAttribute('role','status');
                hint.textContent = !state.ok ? (de ? 'Retro-Einrichtung konnte nicht geladen werden.' : 'Could not load Retro setup.')
                    : !state.installed ? (de ? 'Der integrierte MAME-Kern fehlt in dieser Version.' : 'This build does not include the built-in MAME core.')
                    : state.status === 'storage-unavailable' ? (de ? 'PicoChess kann den gespeicherten ROM-Ordner nicht lesen. Bitte wähle ihn erneut.' : 'PicoChess cannot read the saved ROM folder. Choose it again.')
                    : !state.configured ? (de ? 'Wähle den Ordner mit deinen ROM-Archiven, nicht eine einzelne Datei. PicoChess liest die Ordner nur.' : 'Choose the folder containing your ROM archives, not an individual file. PicoChess only reads these folders.')
                    : !state.count ? (de ? 'Keine passenden ROM-Sätze gefunden. Prüfe den Ordner und ob die nötigen Eltern- und BIOS-ROMs enthalten sind.' : 'No matching ROM sets found. Check the folder and any required parent and BIOS ROMs.')
                    : (de ? 'PicoChess verwendet den integrierten MAME-Kern. Deine ROM- und Artwork-Ordner bleiben unverändert.' : 'PicoChess uses its built-in MAME core. Your ROM and artwork folders are not changed.');
                container.appendChild(hint);
                list.appendChild(container);
                window._androidRetroActive = container;
            }
            window.addEventListener('picoRetroFoldersChanged', function() {
                var active = window._androidRetroActive;
                if (active && active.isConnected && active.offsetParent !== null) openEngineCat('retro');
            });
"""
