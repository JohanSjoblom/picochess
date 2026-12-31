"""Reapplyable, strict iOS template/bridge additions. No private dependencies."""

OPEN = r"""
            // PWA direct current-engine page. Fresh authoritative file identity, never
            // clicking a menu path and never applying an engine on opening.
            function resolveShortcutEngine(settings, data) {
                var candidates = (data.engines || []).filter(function(eng) {
                    return Boolean(settings.engine_file) && eng.file === settings.engine_file;
                });
                if (!candidates.length) return null;
                // The original new_engine API accepts a file, not a profile
                // ID. Distinct profiles sharing that exact file cannot be
                // addressed safely. Do not select either one by display name.
                // A favorite with the same profile ID is merely an alias.
                var id = candidates[0].profile_id;
                if (candidates.length > 1 && (!id || candidates.some(function(e) {
                    return e.profile_id !== id;
                }))) return null;
                return candidates.find(function(e) {
                    return e.category === settings.engine_category && e.manufacturer === settings.engine_manufacturer;
                }) || candidates.find(function(e) {
                    return e.category === settings.engine_category;
                }) || candidates.find(function(e) {
                    return e.category !== 'favorites';
                }) || candidates[0];
            }

            // The focused picker is independent of the normal two-column engine list.
            // Back, however, must follow the actual category/manufacturer hierarchy.
            // A favorite is an alias only when the exact file AND profile identify one
            // canonical catalog entry; otherwise retain the real Favorites category.
            function shortcutNavigationEntry(entry, data) {
                if (entry.category !== 'favorites' || !entry.profile_id) return entry;
                var canonical = (data.engines || []).filter(function(e) {
                    return e.category !== 'favorites' && e.file === entry.file && e.profile_id === entry.profile_id;
                });
                return canonical.length === 1 ? canonical[0] : entry;
            }

            function setShortcutNavigationParents(entry, data) {
                var routeEntry = shortcutNavigationEntry(entry, data);
                var category = routeEntry.category;
                var manufacturer = routeEntry.manufacturer || '';
                navStack = [showTiles, showEngine];
                if (['modern', 'retro', 'special', 'favorites'].indexOf(category) !== -1) {
                    if (manufacturer) {
                        navStack.push(function() { openEngineCat(category); });
                        navStack.push(function() { openEngineCat(category, manufacturer); });
                    } else {
                        navStack.push(function() { openEngineCat(category, ''); });
                    }
                }
                updateOverlayBack();
                return routeEntry;
            }

            function showCurrentEngineLevel() {
                var revision = navigationRevision;
                showSubpanel('overlay-engine');
                document.getElementById('ovl-engine-cat-grid').style.display = 'none';
                document.getElementById('ovl-engine-cat-back').style.display = '';
                var label = document.getElementById('ovl-engine-sub-label');
                label.style.display = '';
                label.textContent = menuText('Engine');
                document.getElementById('ovl-engine-sub-panel').style.display = 'flex';
                var list = document.getElementById('ovl-engine-list');
                var levelsColumn = document.getElementById('ovl-level-col');
                delete list.dataset.engineCategory;
                list.textContent = menuText('Loading…');
                levelsColumn.style.display = 'none';
                document.getElementById('ovl-level-list').textContent = '';
                Promise.all([
                    fetch('/info?action=get_current_settings').then(function(r) { if (!r.ok) throw Error('settings'); return r.json(); }),
                    fetch('/info?action=get_engines').then(function(r) { if (!r.ok) throw Error('catalog'); return r.json(); })
                ]).then(function(results) {
                    if (revision !== navigationRevision) return;
                    var settings = results[0] || {};
                    var data = results[1] || {};
                    window._picoCurrentSettings = settings;
                    applyMenuText(settings);
                    var entry = resolveShortcutEngine(settings, data);
                    if (!entry) {
                        showEngineInfo();
                        return;
                    }
                    var routeEntry = setShortcutNavigationParents(entry, data);
                    if (!Array.isArray(entry.levels) || !entry.levels.length) {
                        showEngineInfo();
                        return;
                    }
                    var cat = _engCatDefs.find(function(def) { return def.value === routeEntry.category; });
                    var name = entry.name || entry.file;
                    var path = ['Engine', cat ? _engineCatLabel(cat) : routeEntry.category, routeEntry.manufacturer, name].filter(Boolean).join(' > ');
                    setOverlayPath(path);
                    label.textContent = name;
                    list.textContent = '';
                    var heading = document.createElement('div');
                    heading.className = 'pico-picker-item selected';
                    var strong = document.createElement('strong');
                    strong.textContent = name;
                    heading.appendChild(strong);
                    list.appendChild(heading);
                    // Existing picker UI and current-level highlight; intercept
                    // only this shortcut's selection to avoid stale engine identity.
                    populateLevels(entry.file, entry.levels, false, function(file, level) {
                        if (revision !== navigationRevision) return;
                        Promise.all([
                            fetch('/info?action=get_current_settings').then(function(r) { if (!r.ok) throw Error('settings'); return r.json(); }),
                            fetch('/info?action=get_engines').then(function(r) { if (!r.ok) throw Error('catalog'); return r.json(); })
                        ]).then(function(fresh) {
                            if (revision !== navigationRevision) return;
                            var now = fresh[0] || {};
                            var current = resolveShortcutEngine(now, fresh[1] || {});
                            if (!current || current.file !== file || current.profile_id !== entry.profile_id ||
                                !Array.isArray(current.levels) || current.levels.indexOf(level) === -1) {
                                showCurrentEngineLevel();
                                return;
                            }
                            if (now.engine_level === level) { close(); return; }
                            applyEngine(file, level);
                        }).catch(function() {
                            if (revision === navigationRevision) showCurrentEngineLevel();
                        });
                    });
                }).catch(function() {
                    if (revision === navigationRevision) showEngineInfo();
                });
            }

            window.picoOpenCurrentEngineLevel = function() {
                open();
                navigateTo(showCurrentEngineLevel);
                // A very fast Back during loading has a real, safe parent too.
                // The authoritative catalog request adds category/manufacturer parents.
                navStack = [showTiles, showEngine];
                updateOverlayBack();
            };

"""
ICON = r"""
    // Directly open the native menu controller's current-engine level picker.
    // If an older/incompatible core does not offer the hook, expose no button.
    if (typeof window.picoOpenCurrentEngineLevel === 'function') {
      const shortcut=button('pwaEngineLevelShortcut','Engine level',
        '<path d="M3 19h11M4 17h10c0-3-1-5-4-7l-4 2-3-3L8 4l1-2 2 3c3 0 5 2 6 5M8 7h.01"/><circle cx="18" cy="16" r="3"/><path d="M18 11.5v1.5m0 6v1.5m-4.5-4.5H15m6 0h1.5m-7.7-3.2 1.1 1.1m4.2 4.2 1.1 1.1m0-6.4-1.1 1.1m-4.2 4.2-1.1 1.1"/>',
        () => window.picoOpenCurrentEngineLevel());
      group.prepend(shortcut);
      const names={en:'Engine level',de:'Engine-Stufe',nl:'Engine-niveau',fr:'Niveau du moteur',es:'Nivel del motor',it:'Livello del motore'};
      const syncLabel=lang=>{const key=String(lang||document.documentElement.lang||'en').toLowerCase().split('-')[0];
        const value=names[key]||names.en;shortcut.title=value;shortcut.setAttribute('aria-label',value);};
      syncLabel(window._picoCurrentSettings?.language);
      if(parent!==window&&typeof parent.picoBrowserSubscribe==='function')
        parent.picoBrowserSubscribe(msg=>{if(msg.event==='SystemInfo')syncLabel(msg.msg?.language||window._picoCurrentSettings?.language);});
      fetch('/info?action=get_current_settings').then(r=>r.ok?r.json():{}).then(s=>syncLabel(s.language)).catch(()=>{});
    }
"""
CSS = r"""
      #pico-footer .pwa-footer-actions #pwaEngineLevelShortcut { color:var(--bs-body-color,#181818); }
      #pico-footer #pwaEngineLevelShortcut svg { width:19px; height:19px; stroke-width:1.7; }
      #pico-footer .footer-board-status { overflow:hidden; }
      #pico-footer .footer-status { min-width:0; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
      #pico-footer .footer-battery { flex-shrink:0; }
      @media (max-width:390px) {
        #pico-footer[data-pwa-quick-toolbar] { padding-left:6px; padding-right:6px; gap:3px; }
        #pico-footer .footer-board-status { gap:3px; }
        #pico-footer .footer-version { font-size:10px; }
        #pico-footer .pwa-footer-actions { gap:3px; }
      }
"""


def one(source, before, after):
    if source.count(before) != 1:
        raise ValueError("Engine shortcut patch anchor missing or ambiguous: " + before[:100])
    return source.replace(before, after, 1)


def patch_clock(source):
    if "window.picoOpenCurrentEngineLevel =" not in source:
        source = one(
            source,
            "            function populateLevels(file, levels, applyWhenEmpty) {",
            OPEN + "            function populateLevels(file, levels, applyWhenEmpty, selectionCallback) {",
        )
        source = one(
            source,
            "setTimeout(function() { applyEngine(file, level); }, 180);",
            "setTimeout(function() { (selectionCallback || applyEngine)(file, level); }, 180);",
        )
    elif "function setShortcutNavigationParents(" not in source:
        # Upgrade exactly the earlier shortcut, without copying private template data.
        start = "\n            // PWA direct current-engine page. Fresh authoritative file identity, never"
        end = "            function populateLevels(file, levels, applyWhenEmpty, selectionCallback) {"
        if source.count(start) != 1 or source.count(end) != 1:
            raise ValueError("Previous shortcut block missing or ambiguous")
        a = source.index(start)
        b = source.index(end, a)
        source = source[:a] + OPEN + source[b:]
    if "function openEngineCat(cat, shortcutGroup)" not in source:
        source = one(
            source,
            "            function openEngineCat(cat) {",
            "            function openEngineCat(cat, shortcutGroup) {",
        )
        anchor = "                        var isCurrentCategory = settings.engine_category === cat;"
        back_branch = """                        // Optional shortcut parent: show the ordinary list, never auto-open levels.
                        // Always use the fresh catalog; a vanished group falls back to the category.
                        if (shortcutGroup !== undefined) {
                            var groupExists = shortcutGroup && _engAllData.some(function(eng) {
                                return eng.category === cat && eng.manufacturer === shortcutGroup;
                            });
                            if (groupExists) _showEngineList(cat, shortcutGroup, false);
                            else if (hasManufacturers) _showManufacturerList(cat);
                            else _showEngineList(cat, '', false);
                            return;
                        }
"""
        source = one(source, anchor, back_branch + anchor)
    return source


def patch_bridge(source):
    if "button('pwaEngineLevelShortcut'" in source:
        return source
    source = one(
        source,
        "    // Preserve original status and battery; expose the PWA's real board settings.",
        ICON + "    // Preserve original status and battery; expose the PWA's real board settings.",
    )
    return one(
        source,
        "      #pico-footer .pwa-footer-actions #btn-mute .pwa-mute-slash { display:none; }",
        CSS + "      #pico-footer .pwa-footer-actions #btn-mute .pwa-mute-slash { display:none; }",
    )
