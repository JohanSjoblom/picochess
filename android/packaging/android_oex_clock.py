"""Insert the Android-only OEX import panel into the original engine overlay."""


def patch(source: str) -> str:
    tile_anchor = "                for (var i = _engCatDefs.length; i < 9; i++) {"
    view_anchor = "            function showEngineInfo() {"
    type_anchor = "                    var currentCategory = (window._picoCurrentSettings || {}).engine_category || '';"
    if any(source.count(key) != 1 for key in (tile_anchor, view_anchor, type_anchor)):
        raise ValueError("Original engine overlay changed; review Android OEX panel")
    source = source.replace(type_anchor, "                    btn.dataset.engineCategory = cat.value;\n" + type_anchor)
    source = source.replace(tile_anchor, """                var androidImport = navigator.userAgent.includes('PicoChessAndroid/');
                if (androidImport) {
                    var add = document.createElement('button');
                    add.className = 'pico-tile';
                    add.id = 'ovl-engine-add-oex';
                    var label = document.createElement('span');
                    label.className = 'pico-tile-label';
                    label.textContent = '＋ ' + _oexText().title;
                    add.appendChild(label);
                    add.addEventListener('click', function() { navigateTo(showAndroidOex); });
                    grid.appendChild(add);
                }
                for (var i = _engCatDefs.length + (androidImport ? 1 : 0); i < 9; i++) {""")
    footer = '<span class="footer-version">PicoChess {{ pico_version }}</span>'
    if source.count(footer) != 1:
        raise ValueError("Original PicoChess version footer changed; review Android footer")
    source = source.replace(footer, footer[:-7] + '<span id="picoFooterAndroidVersion"></span></span>' + FOOTER_SCRIPT)
    return source.replace(view_anchor, VIEW + "\n" + view_anchor)


FOOTER_SCRIPT = r"""
        <script>
        (function() {
            var version = navigator.userAgent.match(/(?:^|\s)PicoChessAndroid\/([0-9]+(?:\.[0-9]+)+)(?:[-+][A-Za-z0-9._+-]+)?(?=\s|$)/);
            if (!version) return;
            var androidVersion = document.getElementById('picoFooterAndroidVersion');
            var footer = androidVersion.parentElement;
            var fullPico = footer.firstChild.nodeValue;
            var full = fullPico + ' · Android ' + version[1];
            footer.title = full;
            footer.setAttribute('aria-label', full);
            var slim = window.matchMedia('(max-width: 430px) and (max-aspect-ratio: 9/20) and (orientation: portrait)');
            var fit = function () {
                footer.firstChild.nodeValue = slim.matches ? fullPico.replace(/^PicoChess /, 'Pico ') : fullPico;
                androidVersion.textContent = (slim.matches ? ' · A ' : ' · Android ') + version[1];
            };
            fit();
            if (slim.addEventListener) slim.addEventListener('change', fit);
            else slim.addListener(fit);
        })();
        </script>"""

VIEW = r"""            function _oexText() {
                var lang = (window._picoCurrentSettings || {}).language || document.documentElement.lang;
                return String(lang || '').toLowerCase().startsWith('de') ? {
                    title:'Engine hinzufügen / verwalten', loading:'Installierte OEX-Pakete werden gesucht …',
                    search:'OEX-Engine suchen', group:'Einordnen unter', add:'Hinzufügen',
                    trusted:'Nur Pakete importieren, denen du vertraust. Eine Engine wird erst bei der Auswahl zum Gegner.',
                    imported:'Hinzugefügt', unavailable:'Nicht startbereit', failed:'OEX-Änderung fehlgeschlagen',
                    empty:'Keine installierten kompatiblen OEX-Pakete gefunden.',
                    noMatches:'Keine passenden Engines.', done:'Hinzugefügt. Die laufende Engine bleibt unverändert.',
                    working:'UCI-Start wird geprüft …', timeout:'Keine Antwort innerhalb der Prüfzeit. Bitte erneut versuchen.',
                    refresh:'Liste neu laden', openGroup:'Engine-Gruppe öffnen',
                    manage:'Verwalten', move:'Verschieben nach', remove:'Aus PicoChess entfernen',
                    moved:'Verschoben. Die laufende Engine bleibt unverändert.',
                    removed:'Aus PicoChess entfernt. Das Android-Paket bleibt installiert.',
                    saving:'Engine-Liste wird gespeichert …', rejectedPresets:'Nicht verfügbare Level'
                } : {
                    title:'Add / manage engines', loading:'Looking for installed OEX packages …',
                    search:'Search installed OEX engines', group:'Add to', add:'Add',
                    trusted:'Import only engine packages you trust. Adding an engine does not make it the current opponent.',
                    imported:'Added', unavailable:'Cannot run', failed:'OEX change failed',
                    empty:'No installed compatible OEX packages found.',
                    noMatches:'No matching engines.', done:'Added. Your current opponent is unchanged.',
                    working:'Checking UCI startup …', timeout:'No response within the time limit. Please retry.',
                    refresh:'Reload list', openGroup:'Open engine group',
                    manage:'Manage', move:'Move to', remove:'Remove from PicoChess',
                    moved:'Moved. Your current opponent is unchanged.',
                    removed:'Removed from PicoChess. The Android package remains installed.',
                    saving:'Saving engine list …', rejectedPresets:'Unavailable levels'
                };
            }

            var _androidOex = {engines:[], hasList:false, scanning:null, pending:null, result:null, paint:null, editing:null};

            async function _oexRequest(options, timeout, strings) {
                var controller = new AbortController();
                var timer = setTimeout(function() { controller.abort(); }, timeout);
                try {
                    var r = await fetch('/android/oex', Object.assign({cache:'no-store', signal:controller.signal}, options));
                    var body;
                    try { body = await r.json(); }
                    catch (e) {
                        if (controller.signal.aborted) throw e;
                        throw new Error('HTTP ' + r.status);
                    }
                    if (!r.ok || !body.ok) throw new Error(body.error || 'HTTP ' + r.status);
                    return body;
                } catch (e) {
                    if (controller.signal.aborted) throw new Error(strings.timeout);
                    throw e;
                } finally {
                    clearTimeout(timer);
                }
            }

            function showAndroidOex() {
                var strings = _oexText();
                var revision = navigationRevision;
                var list = document.getElementById('ovl-engine-list');
                var levels = document.getElementById('ovl-level-col');
                setOverlayPath('Engine > ' + strings.title);
                document.getElementById('ovl-engine-cat-grid').style.display = 'none';
                document.getElementById('ovl-engine-cat-back').style.display = '';
                var title = document.getElementById('ovl-engine-sub-label');
                title.textContent = strings.title + ' · Android OEX';
                title.style.display = '';
                document.getElementById('ovl-engine-sub-panel').style.display = 'flex';
                levels.style.display = 'none';
                document.getElementById('ovl-level-list').textContent = '';
                delete list.dataset.engineCategory;
                list.textContent = '';

                var notice = document.createElement('p');
                notice.textContent = strings.trusted;
                list.appendChild(notice);
                var field = document.createElement('input');
                field.type = 'search';
                field.id = 'pico-oex-query';
                field.className = 'pico-picker-item';
                field.placeholder = strings.search;
                field.setAttribute('aria-label', strings.search);
                list.appendChild(field);
                var label = document.createElement('label');
                label.textContent = strings.group + ' ';
                var category = document.createElement('select');
                category.id = 'pico-oex-category';
                category.className = 'pico-picker-item';
                ['modern', 'special'].forEach(function(key) {
                    var option = document.createElement('option');
                    option.value = key;
                    option.textContent = _engineCatLabel({value:key, fallbackLabel:key === 'modern' ? 'Modern' : 'Special'});
                    category.appendChild(option);
                });
                label.appendChild(category);
                list.appendChild(label);
                var state = document.createElement('p');
                state.id = 'pico-oex-status';
                state.setAttribute('role','status');
                state.textContent = strings.loading;
                list.appendChild(state);
                var rows = document.createElement('div');
                rows.id = 'pico-oex-results';
                list.appendChild(rows);
                var model = _androidOex;
                var refresh = document.createElement('button');
                refresh.type = 'button';
                refresh.className = 'pico-picker-item';
                refresh.id = 'pico-oex-refresh';
                refresh.textContent = strings.refresh;
                label.after(refresh);

                var openGroup = document.createElement('button');
                openGroup.type = 'button';
                openGroup.className = 'pico-picker-item';
                openGroup.id = 'pico-oex-open-group';
                openGroup.textContent = strings.openGroup;
                state.after(openGroup);
                openGroup.addEventListener('click', function() {
                    var group = model.result && model.result.category;
                    if (group && revision === navigationRevision) {
                        navigateTo(function() { openEngineCat(group); });
                    }
                });

                function notify() {
                    if (model.paint) model.paint();
                }
                function scan() {
                    if (model.scanning || model.pending) return;
                    model.result = null;
                    model.editing = null;
                    model.scanning = _oexRequest({}, 13000, strings)
                        .then(function(data) {
                            model.hasList = true;
                            model.engines = data.engines || [];
                        })
                        .catch(function(error) { model.result = {error:error.message}; })
                        .finally(function() { model.scanning = null; notify(); });
                    notify();
                }
                async function changeEngine(engine, action, group) {
                    if (model.pending || model.scanning || revision !== navigationRevision) return;
                    model.pending = {id:engine.id, name:engine.name, action:action};
                    model.result = null;
                    notify();
                    try {
                        var result = await _oexRequest({method:'POST',
                            headers:{'Content-Type':'application/json'},
                            body:JSON.stringify({id:engine.id,action:action,category:group})}, 28000, strings);
                        engine.category = result.category;
                        engine.presetErrors = result.presetErrors || {};
                        model.result = {id:engine.id, category:result.category, action:action};
                        model.editing = null;
                        if (action === 'remove' && engine.missing) {
                            model.engines = model.engines.filter(function(e) { return e.id !== engine.id; });
                        }
                    } catch (error) {
                        model.result = {id:engine.id, error:error.message};
                    } finally {
                        model.pending = null;
                        notify();
                    }
                }
                function redraw() {
                    if (revision !== navigationRevision) return;
                    rows.textContent = '';
                    var query = field.value.trim().toLocaleLowerCase();
                    refresh.disabled = Boolean(model.pending || model.scanning);
                    openGroup.hidden = !(model.result && model.result.category) || Boolean(model.pending);
                    state.textContent = model.pending ? model.pending.name + ': ' + (model.pending.action === 'add' ? strings.working : strings.saving) :
                        model.result && model.result.error ? strings.failed + ': ' + model.result.error :
                        model.result && model.result.action === 'remove' ? strings.removed :
                        model.result && model.result.action === 'move' ? strings.moved :
                        model.result && model.result.category ? strings.done :
                        model.scanning ? strings.loading :
                        model.hasList && !model.engines.length ? strings.empty : '';
                    var visible = model.engines.filter(function(engine) {
                        return (engine.name + ' ' + engine.package).toLocaleLowerCase().includes(query);
                    });
                    if (query && !visible.length) {
                        rows.textContent = strings.noMatches;
                        return;
                    }
                    visible.forEach(function(engine) {
                        var button = document.createElement('button');
                        button.type = 'button';
                        button.className = 'pico-picker-item';
                        button.dataset.oexId = engine.id;
                        button.disabled = Boolean((engine.error && !engine.category) || model.pending || model.scanning);
                        if (model.pending && model.pending.id === engine.id) button.setAttribute('aria-busy','true');
                        var name = document.createElement('strong');
                        name.textContent = engine.name;
                        button.appendChild(name);
                        var detail = document.createElement('span');
                        detail.style.display = 'block';
                        detail.style.overflowWrap = 'anywhere';
                        detail.textContent = model.pending && model.pending.id === engine.id ? (model.pending.action === 'add' ? strings.working : strings.saving) :
                            model.result && model.result.id === engine.id && model.result.error ? model.result.error :
                            engine.category ? strings.imported + ' · ' + _engineCatLabel({value:engine.category})
                                + (engine.error ? ' · ' + strings.unavailable : '') + ' · ' + strings.manage :
                            engine.error ? strings.unavailable + ' · ' + engine.error :
                            strings.add + ' · ' + engine.package;
                        button.appendChild(detail);
                        if (engine.presetErrors && Object.keys(engine.presetErrors).length) {
                            var rejected = document.createElement('span');
                            rejected.style.display = 'block';
                            rejected.textContent = strings.rejectedPresets + ': ' +
                                Object.entries(engine.presetErrors).map(function(pair){return pair[0] + ' (' + pair[1] + ')';}).join('; ');
                            button.appendChild(rejected);
                        }
                        rows.appendChild(button);
                        button.addEventListener('click', function() {
                            if (model.pending || model.scanning || revision !== navigationRevision) return;
                            if (engine.category) {
                                model.editing = model.editing === engine.id ? null : engine.id;
                                model.result = null;
                                redraw();
                            } else {
                                changeEngine(engine, 'add', category.value);
                            }
                        });
                        if (engine.category && model.editing === engine.id) {
                            var actions = document.createElement('div');
                            actions.style.display = 'flex';
                            actions.style.flexWrap = 'wrap';
                            actions.style.gap = '6px';
                            var moveTo = engine.category === 'modern' ? 'special' : 'modern';
                            var move = document.createElement('button');
                            move.type = 'button';
                            move.className = 'pico-picker-item';
                            move.dataset.oexAction = 'move';
                            move.textContent = strings.move + ' ' + _engineCatLabel({value:moveTo});
                            move.disabled = Boolean(model.pending || model.scanning);
                            move.addEventListener('click', function() { changeEngine(engine, 'move', moveTo); });
                            actions.appendChild(move);
                            var remove = document.createElement('button');
                            remove.type = 'button';
                            remove.className = 'pico-picker-item';
                            remove.dataset.oexAction = 'remove';
                            remove.textContent = strings.remove;
                            remove.disabled = Boolean(model.pending || model.scanning);
                            remove.addEventListener('click', function() { changeEngine(engine, 'remove', ''); });
                            actions.appendChild(remove);
                            rows.appendChild(actions);
                        }
                    });
                }
                field.addEventListener('input', redraw);
                refresh.addEventListener('click', scan);
                model.paint = redraw;
                redraw();
                if (!model.hasList && !model.result) scan();
            }
"""
