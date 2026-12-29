"""Android-only current engine level shortcut; checked, reapplyable UI transform."""

def swap(s,old,new):
    if s.count(old)!=1:raise ValueError('Engine level shortcut seam changed: '+old[:100])
    return s.replace(old,new,1)

CSS=r'''        html.pico-android-clock #pico-footer .android-footer-artwork {
            display: inline-flex; align-items: center; flex-wrap: nowrap; gap: .22rem;
        }
        html.pico-android-clock #pico-footer #androidEngineLevelBtn {
            display: inline-flex; align-items: center; justify-content: center;
            flex: 0 0 34px; width: 34px; height: 34px; padding: 0;
            color: var(--bs-emphasis-color, #222); touch-action: manipulation;
        }
        html.pico-android-clock #androidEngineLevelBtn svg {
            width: 19px; height: 19px; flex: 0 0 19px; pointer-events: none;
        }
        html.pico-boox-reading #pico-footer #androidEngineLevelBtn {
            flex: 0 0 50px; width: 50px; height: 50px;
        }
        html.pico-android-clock #androidEngineLevelBtn:focus-visible {
            outline: 2px solid currentColor; outline-offset: 1px;
        }
        html.pico-android-clock #androidEboardStatus {
            min-width: 0; overflow: hidden; white-space: nowrap; flex-wrap: nowrap;
        }
        html.pico-android-clock #androidEboardStatus .footer-status {
            min-width: 0; overflow: hidden; text-overflow: ellipsis;
            white-space: nowrap; overflow-wrap: normal;
        }
        html.pico-android-clock #androidEboardStatus .footer-battery { flex-shrink: 0; }
        /* The shortcut only shows the active engine's levels; old engine pages retain both columns. */
        #ovl-engine-sub-panel.android-current-level-only #ovl-engine-col { display: none; }
        #ovl-engine-sub-panel.android-current-level-only #ovl-level-col { flex: 1 1 100%; }
        #ovl-engine-sub-panel.android-current-level-only .pico-picker-col-label {
            white-space: normal; line-height: 1.2; text-transform: none;
            font-weight: 700; font-size: .88rem; color: inherit; opacity: 1;
            letter-spacing: .01em;
        }
        @media (max-width: 420px) {
            html.pico-android-clock #pico-footer .android-footer-artwork { gap: .15rem; }
        }
'''

VIEW=r'''            function _androidCurrentLevelText(settings) {
                var lang = String((settings || {}).language || document.documentElement.lang || navigator.language || '').toLowerCase();
                return lang.startsWith('de') ? {title:'Engine-Stufe',loading:'Aktuelle Engine wird ermittelt …',empty:'Diese Engine hat keine auswählbaren Stufen.',unavailable:'Die aktuelle Engine konnte nicht eindeutig ermittelt werden.',changed:'Die Engine wurde inzwischen gewechselt. Bitte erneut öffnen.',menu:'Engine-Menü öffnen'} : {title:'Engine level',loading:'Finding the current engine …',empty:'This engine has no selectable levels.',unavailable:'The current engine could not be identified unambiguously.',changed:'The engine has changed. Please open again.',menu:'Open engine menu'};
            }
            // File is the exact authoritative catalog identity. Favorites are
            // aliases of the same engine, not another engine or another level list.
            function _androidExactCurrentEngine(settings, catalog) {
                var file = settings && settings.engine_file;
                if (typeof file !== 'string' || !file) return null;
                var matches = (catalog || []).filter(function(e) { return e.file === file; });
                // The current server derives category by matching the file; it
                // is not an authoritative profile ID if multiple profiles share
                // that file. Never guess across categories either. Use a true
                // active profile ID only when the server explicitly supplies it.
                if (typeof settings.engine_profile_id === 'string' && settings.engine_profile_id) {
                    matches = matches.filter(function(e) { return e.profile_id === settings.engine_profile_id; });
                }
                if (!matches.length) return null;
                var identity = matches[0];
                var exactLevels = JSON.stringify(Array.isArray(identity.levels) ? identity.levels : []);
                if (!matches.every(function(e) { return (e.profile_id || '') === (identity.profile_id || '') && JSON.stringify(Array.isArray(e.levels) ? e.levels : []) === exactLevels; })) return null;
                var preferred = matches.filter(function(e) { return e.category === settings.engine_category && (e.manufacturer || '') === (settings.engine_manufacturer || ''); });
                if (preferred.length) matches = preferred;
                else {
                    var category = matches.filter(function(e) { return e.category === settings.engine_category; });
                    if (category.length) matches = category;
                }
                var first = matches[0];
                var levelsKey = JSON.stringify(Array.isArray(first.levels) ? first.levels : []);
                if (!matches.every(function(e) { return (e.profile_id || '') === (first.profile_id || '') && JSON.stringify(Array.isArray(e.levels) ? e.levels : []) === levelsKey; })) return null;
                return first;
            }
            function showAndroidCurrentLevel() {
                var revision = navigationRevision;
                var panel = document.getElementById('ovl-engine-sub-panel');
                var list = document.getElementById('ovl-engine-list');
                var levels = document.getElementById('ovl-level-col');
                var subtitle = document.getElementById('ovl-engine-sub-label');
                var strings = _androidCurrentLevelText(window._picoCurrentSettings || {});
                showSubpanel('overlay-engine');
                document.getElementById('ovl-engine-cat-grid').style.display = 'none';
                document.getElementById('ovl-engine-cat-back').style.display = '';
                subtitle.style.display = '';
                subtitle.textContent = strings.title;
                panel.style.display = 'flex';
                panel.classList.remove('android-current-level-only');
                delete list.dataset.engineCategory;
                levels.style.display = 'none';
                document.getElementById('ovl-level-list').textContent = '';
                list.textContent = strings.loading;
                setOverlayPath('Engine > ' + strings.title);
                function active() { return revision === navigationRevision && overlay.classList.contains('open'); }
                function status(text) {
                    if (!active()) return;
                    panel.classList.remove('android-current-level-only');
                    levels.style.display = 'none';
                    document.getElementById('ovl-level-list').textContent = '';
                    list.textContent = '';
                    var message = document.createElement('p');
                    message.setAttribute('role','status'); message.textContent = text;
                    list.appendChild(message);
                    var menu = document.createElement('button');
                    menu.type = 'button'; menu.className = 'pico-picker-item'; menu.textContent = strings.menu;
                    menu.addEventListener('click',function() { if (active()) navigateTo(showEngine); });
                    list.appendChild(menu);
                }
                Promise.all([
                    fetch('/info?action=get_current_settings',{cache:'no-store'}).then(function(r) { if (!r.ok) throw new Error('settings'); return r.json(); }),
                    fetch('/info?action=get_engines',{cache:'no-store'}).then(function(r) { if (!r.ok) throw new Error('engines'); return r.json(); })
                ]).then(function(results) {
                    if (!active()) return;
                    var settings = results[0] || {};
                    strings = _androidCurrentLevelText(settings);
                    var catalog = Array.isArray(results[1] && results[1].engines) ? results[1].engines : [];
                    var engine = _androidExactCurrentEngine(settings,catalog);
                    window._picoCurrentSettings = settings;
                    applyMenuText(settings);
                    if (!engine) {
                        subtitle.textContent = settings.engine_name || strings.title;
                        setOverlayPath('Engine > ' + strings.title);
                        status(strings.unavailable); return;
                    }
                    var name = engine.name || settings.engine_name || strings.title;
                    subtitle.textContent = name;
                    setOverlayPath('Engine > ' + strings.title + ' > ' + name);
                    if (!Array.isArray(engine.levels) || !engine.levels.length) { status(strings.empty); return; }
                    list.textContent = '';
                    panel.classList.add('android-current-level-only');
                    var selecting = false;
                    populateLevels(engine.file,engine.levels,false,function(file,level) {
                        // Explicit click only. Revalidate live identity before
                        // calling the usual existing engine-level POST. Never
                        // reselect a current level or apply a stale engine.
                        if (!active() || selecting || file !== engine.file || engine.levels.indexOf(level) < 0) return;
                        selecting = true;
                        fetch('/info?action=get_current_settings',{cache:'no-store'}).then(function(r) { if (!r.ok) throw new Error('settings'); return r.json(); }).then(function(now) {
                            if (!active()) return;
                            if (!now || now.engine_file !== engine.file || (settings.engine_profile_id && now.engine_profile_id !== settings.engine_profile_id) || (settings.engine_name && now.engine_name && now.engine_name !== settings.engine_name)) {
                                status(strings.changed); return;
                            }
                            if (String(now.engine_level || '') === String(level)) { close(); return; }
                            applyEngine(file,level);
                        }).catch(function() { status(strings.unavailable); }).finally(function() { selecting = false; });
                    });
                    var levelLabel = levels.querySelector('.pico-picker-col-label');
                    if (levelLabel) {
                        levelLabel.dataset.androidNormalLabel = levelLabel.textContent;
                        levelLabel.textContent = name + ' · ' + strings.title;
                    }
                }).catch(function() { status(strings.unavailable); });
            }
'''

WIRING=r'''                    var engineShortcut = document.createElement('button');
                    engineShortcut.type = 'button';
                    engineShortcut.id = 'androidEngineLevelBtn';
                    engineShortcut.className = 'pico-clock-action';
                    engineShortcut.title = _androidCurrentLevelText(window._picoCurrentSettings || {}).title;
                    engineShortcut.setAttribute('aria-label',engineShortcut.title);
                    engineShortcut.setAttribute('aria-haspopup','dialog');
                    engineShortcut.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 19h11M4 17h10c0-3-1-5-4-7l-4 2-3-3L8 4l1-2 2 3c3 0 5 2 6 5M8 7h.01"/><circle cx="18" cy="16" r="3"/><path d="M18 11.5v1.5m0 6v1.5m-4.5-4.5H15m6 0h1.5m-7.7-3.2 1.1 1.1m4.2 4.2 1.1 1.1m0-6.4-1.1 1.1m-4.2 4.2-1.1 1.1"/></svg>';
                    engineShortcut.addEventListener('click', function () {
                        engineShortcut.title = _androidCurrentLevelText(window._picoCurrentSettings || {}).title;
                        engineShortcut.setAttribute('aria-label',engineShortcut.title);
                        open();
                        navigateTo(showAndroidCurrentLevel);
                    });
                    footerArtwork.appendChild(engineShortcut);
'''

def patch(source):
    if 'androidEngineLevelBtn' in source:raise ValueError('Engine level shortcut already present')
    source=swap(source,'        #pico-footer .pico-board-design-icon {',CSS+'        #pico-footer .pico-board-design-icon {')
    source=swap(source,'            function showEngine() {',VIEW+'\n            function showEngine() {')
    # Reset dedicated level-only UI whenever an ordinary page (or root) is opened.
    source=swap(source,'            function showSubpanel(id, path) {','            function showSubpanel(id, path) {\n                document.getElementById(\'ovl-engine-sub-panel\').classList.remove(\'android-current-level-only\');\n                var shortcutLabel = document.querySelector(\'#ovl-level-col .pico-picker-col-label[data-android-normal-label]\');\n                if (shortcutLabel) { shortcutLabel.textContent = shortcutLabel.dataset.androidNormalLabel; delete shortcutLabel.dataset.androidNormalLabel; }')
    source=swap(source,'            function applyMenuText(settings) {','            function applyMenuText(settings) {\n                var engineShortcut = document.getElementById(\'androidEngineLevelBtn\');\n                if (engineShortcut) { engineShortcut.title = _androidCurrentLevelText(settings).title; engineShortcut.setAttribute(\'aria-label\', engineShortcut.title); }')
    source=swap(source,'            function populateLevels(file, levels, applyWhenEmpty) {','            function populateLevels(file, levels, applyWhenEmpty, onSelected) {')
    source=swap(source,'                        setTimeout(function() { applyEngine(file, level); }, 180);','                        if (onSelected) onSelected(file, level);\n                        else setTimeout(function() { applyEngine(file, level); }, 180);')
    source=swap(source,'                    footerArtwork.appendChild(artworkAction);',WIRING+'                    footerArtwork.appendChild(artworkAction);')
    return source
