"""Android-only editor in the original Engine picker, without replacing level selection."""
ROW = "                row.appendChild(star);\n                return row;"
ANCHOR = "            function _drawFavoriteStar(star, starred) {"


def patch(source: str) -> str:
    if source.count(ROW) != 1 or source.count(ANCHOR) != 1:
        raise ValueError("Original Engine picker changed; review Android Engine Options")
    return source.replace(ROW, ROW.replace("                return row;", ROW_ACTION + "\n                return row;")).replace(ANCHOR, VIEW + "\n" + ANCHOR)


ROW_ACTION = r"""                if (eng.profile_id && !eng.profile_id.startsWith('mame/') && navigator.userAgent.includes('PicoChessAndroid/')) {
                    var opts = document.createElement('button');
                    var optionsTitle = _engineOptionText().title;
                    opts.type = 'button';
                    opts.className = 'pico-engine-favorite pico-engine-options';
                    opts.textContent = '⚙';
                    opts.title = optionsTitle;
                    opts.setAttribute('aria-label', optionsTitle + ': ' + engName);
                    opts.addEventListener('click', function(ev) {
                        ev.stopPropagation();
                        navigateTo(function() { _showAndroidEngineOptions(eng); });
                    });
                    row.appendChild(opts);
                }"""


VIEW = r"""            function _engineOptionText() {
                var lang = (window._picoCurrentSettings || {}).language || document.documentElement.lang;
                return /^de(?:$|-|_)/i.test(String(lang || '')) ? {
                    title:'Engine-Optionen', loading:'Engine-Optionen werden gelesen …',
                    error:'Engine-Optionen konnten nicht geladen werden.', name:'Levelname',
                    newLevel:'Neues Level', edit:'Vorhandenes eigenes Level bearbeiten',
                    save:'Als Level speichern', update:'Level aktualisieren', saving:'Wird gespeichert …',
                    saved:'Gespeichert. Dieses Level wurde nicht aktiviert.',
                    none:'Die Engine meldet keine speicherbaren Optionen.',
                    locked:'Von PicoChess verwaltet; nicht speicherbar.',
                    button:'Einmaliger Befehl; nicht als Level speicherbar.',
                    failed:'Das Level konnte nicht gespeichert werden.', on:'An', off:'Aus',
                    note:'Nur geänderte Werte werden gespeichert. Die laufende Engine bleibt unverändert.', deviceLimit:'Android-Limit', stale:'Engine geändert, bitte neu speichern',
                    recover:'Die gespeicherten Werte sind geladen. Prüfe sie und aktualisiere das Level für diese Engine-Version.',
                    unavailable:'Diese früheren Werte sind hier nicht mehr gültig oder verfügbar:',
                    acknowledge:'Ich habe die früheren Werte geprüft. Nicht mehr unterstützte Werte dürfen beim Aktualisieren entfallen.',
                    duplicate:'Dieses Level gibt es bereits. Wähle es oben unter „Vorhandenes eigenes Level bearbeiten“, prüfe die Werte und wähle „Level aktualisieren“.'
                } : {
                    title:'Engine Options', loading:'Reading engine options…',
                    error:'Engine options could not be loaded.', name:'Level name',
                    newLevel:'New level', edit:'Edit an existing custom level',
                    save:'Save as Level', update:'Update Level', saving:'Saving…',
                    saved:'Saved. This level has not been activated.',
                    none:'The engine reports no savable options.',
                    locked:'Managed by PicoChess; cannot be saved.',
                    button:'One-time command; cannot be saved in a level.',
                    failed:'The level could not be saved.', on:'On', off:'Off',
                    note:'Only changed values are saved. The running engine is unchanged.', deviceLimit:'Android limit', stale:'Engine changed; save again to restore',
                    recover:'The saved values have been loaded. Review them and update the level for this engine version.',
                    unavailable:'These previous values are no longer valid or available:',
                    acknowledge:'I have reviewed the previous values. Updating may remove values that are no longer supported.',
                    duplicate:'This level already exists. Select it above in Edit an existing custom level, review the values and choose Update Level.'
                };
            }

            async function _engineOptionRequest(profile, method, data) {
                var controller = new AbortController();
                var timer = setTimeout(function() { controller.abort(); }, 32000);
                try {
                    var cfg = {method:method, cache:'no-store', signal:controller.signal};
                    if (data) {
                        cfg.headers = {'Content-Type':'application/json'};
                        cfg.body = JSON.stringify(data);
                    }
                    var url = '/android/engine-options' + (method === 'GET'
                        ? '?profile_id=' + encodeURIComponent(profile) : '');
                    var response = await fetch(url, cfg);
                    var body = await response.json();
                    if (!response.ok || !body.ok) {
                        var error = new Error();
                        error.userMessage = typeof body.error === 'string' ? body.error : '';
                        error.code = body.code;
                        throw error;
                    }
                    return body;
                } finally {
                    clearTimeout(timer);
                }
            }

            function _engineOptionField(form, option, words) {
                var type = String(option.type || '').toLowerCase();
                var value = option.name.toLowerCase() === 'threads' && option.type === 'spin'
                    && option.min <= 1 && option.max >= 1 ? 1 : option.default;
                var managed = Boolean(option.readonly || option.read_only || option.managed
                    || option.savable === false || option.editable === false);
                var writable = !managed && ['check','spin','combo','string'].includes(type);
                var label = document.createElement('label');
                label.style.display = 'block';
                label.style.marginBottom = '.65rem';
                var title = document.createElement('strong');
                title.textContent = option.name + ' (' + type + ')';
                label.appendChild(title);
                var input;
                var convert = function(v) { return v === undefined || v === null ? '' : String(v); };
                if (type === 'button') {
                    var note = document.createElement('span');
                    note.textContent = ' · ' + words.button;
                    label.appendChild(note);
                } else {
                    if (type === 'combo') {
                        input = document.createElement('select');
                        var choices = option.choices || option.variants || option.vars || option.var || [];
                        choices.forEach(function(v) {
                            var item = document.createElement('option');
                            item.value = String(v);
                            item.textContent = String(v);
                            input.appendChild(item);
                        });
                    } else {
                        input = document.createElement('input');
                        input.type = type === 'check' ? 'checkbox' : (type === 'spin' ? 'number' : 'text');
                        if (type === 'spin') {
                            input.step = '1';
                            var editMin = Number.isFinite(option.edit_min) ? option.edit_min : option.min;
                            var editMax = Number.isFinite(option.edit_max) ? option.edit_max : option.max;
                            if (Number.isFinite(editMin)) input.min = String(editMin);
                            if (Number.isFinite(editMax)) input.max = String(editMax);
                            input.required = writable;
                            var range = document.createElement('span');
                            range.textContent = ' · ' + option.min + ' – ' + option.max;
                            if (editMax !== option.max) range.textContent += ' · ' + words.deviceLimit + ': ' + editMax;
                            label.appendChild(range);
                        }
                    }
                    input.style.display = 'block';
                    input.disabled = !writable;
                    label.appendChild(input);
                    if (!writable) {
                        var reason = document.createElement('span');
                        reason.textContent = option.reason === 'device_limit' ? words.deviceLimit : words.locked;
                        label.appendChild(reason);
                    }
                }
                form.appendChild(label);
                function set(v) {
                    if (!input) return;
                    if (type === 'check') input.checked = v === true || /^(?:true|1)$/i.test(String(v));
                    else input.value = convert(v);
                }
                function read() {
                    if (type === 'check') return input.checked;
                    if (type === 'spin') return Number(input.value);
                    return input.value;
                }
                set(value);
                return {name:option.name, writable:writable, set:set, read:read, fallback:value,
                        type:type, base:writable ? read() : null};
            }

            async function _showAndroidEngineOptions(engine) {
                var words = _engineOptionText();
                var list = document.getElementById('ovl-engine-list');
                var levelsColumn = document.getElementById('ovl-level-col');
                var previous = navigationRevision;
                levelsColumn.style.display = 'none';
                document.getElementById('ovl-level-list').textContent = '';
                delete list.dataset.engineCategory;
                list.textContent = '';
                setOverlayPath('Engine > ' + words.title);
                var caption = document.createElement('strong');
                caption.textContent = String(engine.name || engine.profile_id);
                list.appendChild(caption);
                var status = document.createElement('p');
                status.setAttribute('role','status');
                status.textContent = words.loading;
                list.appendChild(status);
                var isCurrent = function() { return previous === navigationRevision && status.parentNode === list; };
                var payload;
                try {
                    payload = await _engineOptionRequest(engine.profile_id, 'GET');
                } catch (e) {
                    if (isCurrent()) status.textContent = e.userMessage || words.error;
                    return;
                }
                if (!isCurrent()) return;
                var form = document.createElement('form');
                var selector = document.createElement('select');
                selector.setAttribute('aria-label',words.edit);
                var fresh = document.createElement('option');
                fresh.textContent = words.newLevel;
                fresh.value = '';
                selector.appendChild(fresh);
                var levels = Array.isArray(payload.levels) ? payload.levels :
                    Object.entries(payload.levels || {}).map(function(pair) {
                        return {name:pair[0], options:pair[1]};
                    });
                levels.forEach(function(level,index) {
                    var item = document.createElement('option');
                    item.value = String(index);
                    item.textContent = String(level.name) + (level.stale ? ' · ' + words.stale : '');
                    selector.appendChild(item);
                });
                form.appendChild(selector);
                var nameLabel = document.createElement('label');
                nameLabel.textContent = words.name;
                nameLabel.style.display = 'block';
                var name = document.createElement('input');
                name.type = 'text';
                name.required = true;
                name.maxLength = 48;
                nameLabel.appendChild(name);
                form.appendChild(nameLabel);
                var unavailable = document.createElement('div');
                unavailable.style.display = 'none';
                unavailable.setAttribute('role','note');
                form.appendChild(unavailable);
                var fields = (payload.options || []).map(function(o) { return _engineOptionField(form,o,words); });
                var writable = fields.some(function(f) { return f.writable; });
                status.textContent = writable ? words.note : words.none;
                var submit = document.createElement('button');
                submit.type = 'submit';
                submit.className = 'pico-picker-item';
                submit.textContent = words.save;
                submit.disabled = !writable;
                form.appendChild(submit);
                var acknowledge = null;
                var update = function() {
                    var level = selector.value === '' ? null : levels[Number(selector.value)];
                    name.value = level ? level.name : '';
                    name.readOnly = Boolean(level);
                    submit.textContent = level ? words.update : words.save;
                    fields.forEach(function(f) {
                        if (!f.writable) return;
                        var map = (level && level.options) || {};
                        f.set(Object.prototype.hasOwnProperty.call(map,f.name) ? map[f.name] : f.fallback);
                    });
                    status.textContent = level && level.stale ? words.recover : (writable ? words.note : words.none);
                    unavailable.textContent = '';
                    unavailable.style.display = 'none';
                    acknowledge = null;
                    var old = level && Array.isArray(level.unavailable_options) ? level.unavailable_options : [];
                    if (old.length) {
                        unavailable.style.display = 'block';
                        var note = document.createElement('p');
                        note.textContent = words.unavailable;
                        unavailable.appendChild(note);
                        old.forEach(function(item) {
                            var row = document.createElement('p');
                            row.textContent = String(item.name) + ': ' +
                                (Object.prototype.hasOwnProperty.call(item,'value') ? String(item.value) : '—');
                            unavailable.appendChild(row);
                        });
                        var approval = document.createElement('label');
                        acknowledge = document.createElement('input');
                        acknowledge.type = 'checkbox';
                        acknowledge.required = true;
                        approval.appendChild(acknowledge);
                        var copy = document.createElement('span');
                        copy.textContent = ' ' + words.acknowledge;
                        approval.appendChild(copy);
                        unavailable.appendChild(approval);
                    }
                };
                selector.addEventListener('change', update);
                form.addEventListener('submit', async function(ev) {
                    ev.preventDefault();
                    if (submit.disabled || (acknowledge && !acknowledge.checked) || !form.reportValidity()) return;
                    if (!name.value.trim()) {
                        name.value = '';
                        name.reportValidity();
                        return;
                    }
                    var selected = selector.value === '' ? null : levels[Number(selector.value)];
                    var values = Object.create(null);
                    fields.forEach(function(f) {
                        if (!f.writable) return;
                        var value = f.read();
                        // Retain a saved explicit value even when it happens to equal
                        // the current engine default; the next engine update may change that default.
                        var map = (selected && selected.options) || {};
                        if (value !== f.base || (Object.prototype.hasOwnProperty.call(map,f.name) && value === map[f.name])) {
                            values[f.name] = value;
                        }
                    });
                    submit.disabled = true;
                    status.textContent = words.saving;
                    try {
                        var req = {profile_id:engine.profile_id,name:name.value.trim(),options:values};
                        if (selected) req.replace = true;
                        if (typeof payload.signature === 'string') req.signature = payload.signature;
                        await _engineOptionRequest(engine.profile_id, 'POST', req);
                        if (!isCurrent()) return;
                        status.textContent = words.saved;
                    } catch (e) {
                        if (isCurrent()) {
                            status.textContent = e.code === 'level_exists' ? words.duplicate : (e.userMessage || words.failed);
                            submit.disabled = false;
                        }
                    }
                });
                list.appendChild(form);
            }
"""

