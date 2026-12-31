"""Android-only current engine level shortcut; checked, reapplyable UI transform."""

def swap(s,old,new):
    if s.count(old)!=1:raise ValueError('Engine level shortcut seam changed: '+old[:100])
    return s.replace(old,new,1)

CSS=r'''        html.pico-android-clock #pico-footer .android-footer-artwork {
            display: inline-flex; align-items: center; flex-wrap: nowrap; gap: .22rem;
        }
        html.pico-android-clock #pico-footer { position: relative; }
        html.pico-android-clock #pico-footer #androidEngineLevelBtn {
            position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
            display: inline-flex; align-items: center; justify-content: center;
            gap: 6px; width: auto; min-width: 34px; height: 34px; padding: 0 4px;
            white-space: nowrap; color: var(--bs-emphasis-color, #222); touch-action: manipulation;
        }
        html.pico-android-clock #pico-footer #androidEngineLevelBtn svg {
            width: 24px; height: 24px; flex: 0 0 24px; pointer-events: none;
        }
        html.pico-android-clock #pico-footer #androidEngineLevelBtn .android-engine-name {
            flex: 0 0 auto; white-space: nowrap; font-size: inherit; font-weight: 650;
        }
        #androidEngineLevelBtn .android-engine-name[hidden] { display: none !important; }
        html.pico-boox-reading #pico-footer #androidEngineLevelBtn {
            min-width: 50px; height: 50px; padding-inline: 8px;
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
            // The footer opens a dedicated levels-only view. Seed exactly the
            // normal menu's ancestors, using the same fresh, exact catalog that
            // resolved the active engine. Do not navigate through or click those
            // views on the way in, which would expose other engines or select one.
            function _androidCurrentLevelAncestors(settings, catalog, engine) {
                navStack = [showTiles, showEngine];
                var aliases = catalog.filter(function(e) {
                    return e.file === engine.file && (e.profile_id || '') === (engine.profile_id || '');
                });
                var categories = Array.from(new Set(aliases.map(function(e) { return e.category || ''; })));
                var category = categories.indexOf(settings.engine_category) >= 0 ? settings.engine_category :
                    (categories.length === 1 ? categories[0] : '');
                var definition = _engCatDefs.find(function(d) {
                    return d.value === category && d.value !== 'sort' && d.value !== 'info';
                });
                // No fabricated parent when the same engine has indistinguishable
                // category/manufacturer aliases and the active data does not resolve them.
                if (!definition) { updateOverlayBack(); return; }
                navStack.push(function() {
                    showSubpanel('overlay-engine');
                    openEngineCat(category);
                });
                var groups = Array.from(new Set(aliases.filter(function(e) {
                    return e.category === category;
                }).map(function(e) { return e.manufacturer || ''; })));
                var manufacturer = groups.indexOf(settings.engine_manufacturer) >= 0 ? settings.engine_manufacturer :
                    (groups.length === 1 ? groups[0] : '');
                if (manufacturer) {
                    navStack.push(function() {
                        // _showEngineList is also the original manufacturer-click
                        // handler. Reset the shortcut-only CSS and label first.
                        showSubpanel('overlay-engine');
                        document.getElementById('ovl-engine-cat-grid').style.display = 'none';
                        document.getElementById('ovl-engine-cat-back').style.display = '';
                        var label = document.getElementById('ovl-engine-sub-label');
                        label.style.display = '';
                        label.textContent = definition.icon + ' ' + _engineCatLabel(definition);
                        document.getElementById('ovl-engine-sub-panel').style.display = 'flex';
                        _showEngineList(category, manufacturer, false);
                    });
                }
                updateOverlayBack();
            }
            function showAndroidCurrentLevel() {
                var revision = navigationRevision;
                var favoriteRevision = _engFavoriteRevision;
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
                    _engAllData = catalog;
                    if (favoriteRevision !== _engFavoriteRevision) _applyFavoriteIds(_engFavoriteIds);
                    window._picoEngineCatalogsLoaded = true;
                    _androidCurrentLevelAncestors(settings, _engAllData, engine);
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
                    engineShortcut.setAttribute('aria-haspopup','dialog');
                    engineShortcut.innerHTML = "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"24\" height=\"24\" viewBox=\"0 0 24 24\" fill=\"currentColor\"><g transform=\"rotate(0 12 12)\"><rect x=\"6\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"11\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"16\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/></g><g transform=\"rotate(90 12 12)\"><rect x=\"6\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"11\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"16\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/></g><g transform=\"rotate(180 12 12)\"><rect x=\"6\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"11\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"16\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/></g><g transform=\"rotate(270 12 12)\"><rect x=\"6\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"11\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/><rect x=\"16\" y=\"0\" width=\"2\" height=\"4\" rx=\"0.65\" fill=\"currentColor\"/></g><rect x=\"4\" y=\"4\" width=\"16\" height=\"16\" rx=\"2\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/><circle cx=\"12\" cy=\"9.1\" r=\"2.85\"/><path d=\"M10.5 11H13.5Q13.4 14 16.5 15.5V17H7.5V15.5Q10.6 14 10.5 11\"/></svg>" + '<span class="android-engine-name" hidden></span>';
                    engineShortcut.querySelector('svg').setAttribute('aria-hidden','true');
                    engineShortcut.addEventListener('click', function () {
                        open();
                        navigateTo(showAndroidCurrentLevel);
                    });
                    footer.appendChild(engineShortcut);
                    // Preserve the artwork / board theme / volume / version groups.
                    // Measure their real edges; the shortcut is an independent sibling.
                    requestAnimationFrame(function installEngineSettingsLayout() {
                        var nameNode = engineShortcut.querySelector('.android-engine-name');
                        var labels = {en:'Engine Settings',de:'Engine-Einstellungen',nl:'Engine-instellingen',fr:'Réglages du moteur',es:'Ajustes del motor',it:'Impostazioni del motore'};
                        var name = '', lang = 'en', pending = false, refreshing = false, catalog = null, catalogKey = '';
                        if (!boardShortcut || !footerRight || !footer.contains(engineShortcut)) return;
                        function layout() {
                            pending = false;
                            var f = footer.getBoundingClientRect(), r = footerRight.getBoundingClientRect(), art = footerArtwork.getBoundingClientRect();
                            var right = art.width > 0 && !artworkAction.hidden && getComputedStyle(artworkAction).display !== 'none' ? art.left : r.left;
                            var cs = getComputedStyle(footer), innerLeft = f.left + parseFloat(cs.paddingLeft || 0) + footer.clientLeft;
                            var icon = parseFloat(getComputedStyle(engineShortcut).minWidth) || 34;
                            var limit = Math.floor(Math.max(0,right - innerLeft - icon - 8)) + 'px';
                            if (boardShortcut.style.maxWidth !== limit) boardShortcut.style.maxWidth = limit;
                            var left = boardShortcut.getBoundingClientRect().right, gap = right - left;
                            engineShortcut.style.left = ((left + right) / 2 - f.left - footer.clientLeft) + 'px';
                            nameNode.hidden = !name;
                            var whole = engineShortcut.getBoundingClientRect().width;
                            nameNode.hidden = !name || whole > gap - 8;
                        }
                        function schedule() { if (!pending) { pending = true; requestAnimationFrame(layout); } }
                        function caption(settings, entry) {
                            lang = String((settings || {}).language || document.documentElement.lang || navigator.language || 'en').toLowerCase().split('-')[0];
                            name = String(entry && entry.name || (settings || {}).engine_name || '');
                            nameNode.textContent = name;
                            var title = (labels[lang] || labels.en) + (name ? ' — ' + name : '');
                            engineShortcut.title = title; engineShortcut.setAttribute('aria-label',title);
                            schedule();
                        }
                        async function refresh(settings) {
                            if (refreshing) return;
                            refreshing = true;
                            try {
                                if (!settings || !settings.engine_file) {
                                    var rs = await fetch('/info?action=get_current_settings',{cache:'no-store'});
                                    if (!rs.ok) return;
                                    settings = await rs.json();
                                }
                                var key = String(settings.engine_file || '') + '|' + String(settings.engine_profile_id || '');
                                if (!catalog || key !== catalogKey) {
                                    var rc = await fetch('/info?action=get_engines',{cache:'no-store'});
                                    if (!rc.ok) return;
                                    catalog = await rc.json(); catalogKey = key;
                                }
                                var entries = Array.isArray(catalog.engines) ? catalog.engines : [];
                                var entry = _androidExactCurrentEngine(settings,entries);
                                caption(settings,entry);
                            } catch (e) { /* A missing footer label cannot affect the game or picker. */ }
                            finally { refreshing = false; }
                        }
                        engineShortcut.picoRefreshCaption = refresh;
                        if (typeof ResizeObserver === 'function') {
                            var ro = new ResizeObserver(schedule);
                            [footer,boardShortcut,footerArtwork,footerRight,footerVersion].forEach(function(n) { if (n) ro.observe(n); });
                        }
                        new MutationObserver(schedule).observe(footerRight,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','disabled','style']});
                        new MutationObserver(schedule).observe(footerArtwork,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden','disabled','style']});
                        new MutationObserver(schedule).observe(boardShortcut,{childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['hidden']});
                        window.addEventListener('resize',schedule);
                        var timer = setInterval(function() { if (!document.hidden) refresh(); },2000);
                        window.addEventListener('pagehide',function() {clearInterval(timer);},{once:true});
                        caption(window._picoCurrentSettings || {},null);
                        refresh(); schedule();
                    });
'''

def patch(source):
    if 'androidEngineLevelBtn' in source:raise ValueError('Engine level shortcut already present')
    source=swap(source,'        #pico-footer .pico-board-design-icon {',CSS+'        #pico-footer .pico-board-design-icon {')
    source=swap(source,'            function showEngine() {',VIEW+'\n            function showEngine() {')
    # Reset dedicated level-only UI whenever an ordinary page (or root) is opened.
    source=swap(source,'            function showSubpanel(id, path) {','            function showSubpanel(id, path) {\n                document.getElementById(\'ovl-engine-sub-panel\').classList.remove(\'android-current-level-only\');\n                var shortcutLabel = document.querySelector(\'#ovl-level-col .pico-picker-col-label[data-android-normal-label]\');\n                if (shortcutLabel) { shortcutLabel.textContent = shortcutLabel.dataset.androidNormalLabel; delete shortcutLabel.dataset.androidNormalLabel; }')
    source=swap(source,'            function applyMenuText(settings) {','            function applyMenuText(settings) {\n                var engineShortcut = document.getElementById(\'androidEngineLevelBtn\');\n                if (engineShortcut && engineShortcut.picoRefreshCaption) engineShortcut.picoRefreshCaption(settings);')
    source=swap(source,'            function populateLevels(file, levels, applyWhenEmpty) {','            function populateLevels(file, levels, applyWhenEmpty, onSelected) {')
    source=swap(source,'                        setTimeout(function() { applyEngine(file, level); }, 180);','                        if (onSelected) onSelected(file, level);\n                        else setTimeout(function() { applyEngine(file, level); }, 180);')
    source=swap(source,'                    footerArtwork.appendChild(artworkAction);',WIRING+'                    footerArtwork.appendChild(artworkAction);')
    return source
