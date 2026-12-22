"""Wire genuine Android board types into the original E-Board selector."""


def patch(source):
    items="                var _soItems = so.items.map(function(pair) {"
    selected="                var _selectedAction = so.items"
    label = "                        ? menuKey('system.no_eboard') : menuText(pair[0]);"
    callback="""                    if (cat === 'eboard') {
                        post('action=' + action)"""
    for anchor in (items,selected,callback,label):
        if source.count(anchor)!=1:
            raise ValueError(f"Original E-Board selector changed: {anchor}")
    updated = source.replace(items, """                var _androidBoardMenu = cat === 'eboard' && navigator.userAgent.includes('PicoChessAndroid/');
                var _androidBoardRoutes = {
                    'eboard&type=none': ['/android/board/touch', ''],
                    'eboard&type=chessnut': ['/android/board/chessnut', 'Chessnut'],
                    'eboard&type=chessnut-evo': ['/android/board/chessnut-evo', 'Chessnut Evo'],
                    'eboard&type=dgt': ['/android/board/dgt-bluetooth', 'DGT Bluetooth'],
                    'eboard&type=chesslink': ['/android/board/millennium', 'Millennium ChessLink (BLE)'],
                    'eboard&type=certabo': ['/android/board/certabo-usb', 'Certabo (USB)']
                };
                var _visibleBoardItems = _androidBoardMenu
                    ? so.items.filter(function(pair) { return Object.prototype.hasOwnProperty.call(_androidBoardRoutes, pair[1]); })
                    : so.items;
                if (_androidBoardMenu && navigator.userAgent.includes('PicoEvoBoard/1')) {
                    var legacy = _visibleBoardItems.findIndex(function(pair) { return pair[1] === 'eboard&type=chessnut'; });
                    _visibleBoardItems.splice(legacy < 0 ? _visibleBoardItems.length : legacy + 1, 0,
                        ['Chessnut Evo', 'eboard&type=chessnut-evo']);
                    if (navigator.userAgent.includes('PicoEvoSelected/1')) {
                        delete _activeActions['eboard&type=chessnut'];
                        _activeActions['eboard&type=chessnut-evo'] = true;
                    }
                }
                var _soItems = _visibleBoardItems.map(function(pair) {""").replace(selected,"                var _selectedAction = _visibleBoardItems").replace(label,
                        "                        ? menuKey('system.no_eboard') : (_androidBoardMenu ? _androidBoardRoutes[pair[1]][1] : menuText(pair[0]));").replace(callback, """                    if (cat === 'eboard') {
                        if (_androidBoardMenu) {
                            close();
                            if (Object.prototype.hasOwnProperty.call(_androidBoardRoutes, action))
                                window.location.assign(_androidBoardRoutes[action][0]);
                            return;
                        }
                        post('action=' + action)""")
    return patch_toolbar(updated)


def patch_toolbar(source):
    """Expose the stock appearance menu and make the stock Flip/Sync actions legible."""
    head = "</head>"
    listener = "            if (menuBtn)  menuBtn.addEventListener('click', open);"
    anchors = (head, listener, 'id="pico-footer"', 'class="footer-version"',
               'id="showArtworkBtn"', 'id="btn-mute"', 'class="clock-control-main"',
               'class="clock-control-right"', 'class="pico-clock-header"',
               'id="DGTClockText"', 'id="DGTClockStatus"')
    for anchor in anchors:
        if source.count(anchor) != 1:
            raise ValueError(f"Original board/clock toolbar changed: {anchor}")
    style = """<style>
        html.pico-android-clock .pico-clock-header { position: relative; }
        html.pico-android-clock .clock-control-row {
            display: flex;
            flex-direction: column;
            align-items: stretch;
            flex-wrap: nowrap;
            gap: .35rem;
            /* Use the outer edges of the usual pair of LCD readouts. */
            margin-inline: var(--pico-clock-digit-inset, 7%);
        }
        html.pico-android-clock.pico-clock-stacked-layout .clock-control-row {
            margin-block: .65rem .5rem;
        }
        html.pico-android-clock .clock-control-spacer { display: none; }
        html.pico-android-clock .clock-control-main {
            display: flex;
            justify-content: space-between;
            width: 100%;
            min-width: 0;
            gap: .3rem;
        }
        html.pico-android-clock .clock-control-right {
            align-self: flex-end;
            min-width: 0;
        }
        html.pico-android-clock .clock-control-main .pico-clock-action {
            width: clamp(29px, 8vw, 42px);
            height: 34px;
            margin-right: 0;
        }
        html.pico-android-clock:not(.pico-clock-stacked-layout) .clock-control-main {
            gap: .6rem;
            flex-wrap: nowrap;
        }
        html.pico-android-clock:not(.pico-clock-stacked-layout) .clock-control-main .pico-clock-action {
            flex: 0 1 clamp(45px, 7vw, 66px);
            width: clamp(45px, 7vw, 66px);
            min-width: 0;
            height: 54px;
        }
        html.pico-android-clock:not(.pico-clock-stacked-layout) .clock-control-main .pico-clock-action > i {
            font-size: 26px;
        }
        html.pico-android-clock.pico-clock-stacked-layout .clock-control-main {
            flex-wrap: nowrap;
            gap: .3rem;
        }
        html.pico-android-clock.pico-clock-stacked-layout .clock-control-main .pico-clock-action {
            --pico-stacked-key-width: clamp(36px, 11vw, 42px);
            position: relative;
            overflow: visible;
            flex: 0 0 var(--pico-stacked-key-width);
            width: var(--pico-stacked-key-width);
            min-width: var(--pico-stacked-key-width);
            max-width: var(--pico-stacked-key-width);
            height: 38px;
        }
        html.pico-android-clock.pico-clock-stacked-layout .clock-control-main .pico-clock-action::after {
            content: "";
            position: absolute;
            inset: -4px -2px;
        }
        html.pico-android-clock.pico-clock-stacked-layout .clock-control-main .pico-clock-action > i {
            font-size: 16px;
        }
        html.pico-android-clock .clock-control-right:not(:has(.pico-clock-pgn-actions.is-visible)) {
            display: none;
        }
        /* Only the three mode switches compete with their labels in the stacked layout. */
        html.pico-android-clock.pico-clock-stacked-layout #engine .analysis-toolbar
        :is(#engineToggleBtn, #sf18ToggleBtn, #webExploreToggleBtn) {
            position: relative;
            min-width: 38px;
            min-height: 29px;
            padding: 2px 5px;
            font-size: .75rem;
            line-height: 1.15;
        }
        html.pico-android-clock.pico-clock-stacked-layout #engine .analysis-toolbar
        :is(#engineToggleBtn, #sf18ToggleBtn, #webExploreToggleBtn)::after {
            content: "";
            position: absolute;
            inset: -4px -2px;
        }
        html.pico-android-clock #clockPgnActions.is-visible { margin-left: .3rem; }
        html.pico-android-clock #pico-footer {
            display: grid;
            grid-template-columns: minmax(0, 1fr) auto max-content;
            column-gap: .35rem;
        }
        #pico-footer .android-footer-right {
            display: flex;
            align-items: center;
            justify-content: flex-end;
            text-align: right;
            gap: .35rem;
        }
        #pico-footer :is(#btn-mute,#androidBoardDesignBtn) {
            flex: 0 0 34px;
            width: 34px;
            height: 34px;
        }
        html.pico-android-clock #pico-footer #btn-mute {
            color: var(--bs-emphasis-color, #333);
        }
        html.pico-android-clock #pico-footer #btn-mute.is-muted {
            background-color: var(--bs-tertiary-bg, #ededed);
            border-color: var(--bs-border-color, #bbb);
            box-shadow: none;
        }
        html.pico-android-clock #pico-footer #btn-mute.is-muted::after { content: none; }
        html.pico-android-clock #btn-mute .pico-speaker {
            width: 78%;
            height: 78%;
            flex: 0 0 78%;
            stroke: currentColor;
            fill: none;
            stroke-width: 1.55;
            stroke-linecap: round;
            stroke-linejoin: round;
            pointer-events: none;
        }
        html.pico-android-clock #btn-mute .pico-speaker-slash,
        html.pico-android-clock #btn-mute.is-muted .pico-speaker-waves { display: none; }
        html.pico-android-clock #btn-mute.is-muted .pico-speaker-slash { display: inline; }
        #showArtworkBtn.android-native-artwork[hidden] { display: none !important; }
        html.pico-android-clock #pico-footer #showArtworkBtn:not([hidden]) {
            display: inline-flex;
            width: 34px;
            height: 34px;
            color: var(--bs-emphasis-color, #333);
            font-size: 23px;
            touch-action: manipulation;
        }
        #showArtworkBtn.android-native-artwork:focus-visible {
            outline: 2px solid #999;
            outline-offset: 1px;
        }
        /* The BOOX Note Air 4C uses the compact desktop layout in both orientations. */
        html.pico-boox-reading #pico-footer {
            font-size: 21px;
            padding-block: 5px;
        }
        html.pico-boox-reading #pico-footer :is(.footer-status,.footer-version,.footer-battery) {
            font-size: 21px;
            line-height: 1.15;
            font-weight: 500;
            color: var(--bs-body-color);
            opacity: 1;
        }
        html.pico-boox-reading #pico-footer .footer-status { font-weight: 400; }
        html.pico-boox-reading #pico-footer .footer-version {
            font-size: 15px;
            font-weight: 400;
            color: var(--bs-secondary-color, #6c757d);
            opacity: .9;
            white-space: nowrap;
        }
        html.pico-android-clock.pico-boox-reading #pico-footer #showArtworkBtn:not([hidden]) {
            font-size: 30px;
            width: 50px;
            height: 50px;
        }
        html.pico-boox-reading #pico-footer #btn-mute {
            width: 50px;
            height: 50px;
            flex-basis: 50px;
            font-size: 25px;
        }
        html.pico-android-clock #pills-tab > .nav-item > .nav-link {
            font-weight: 800;
        }
        html.pico-boox-reading #pills-tab .nav-link {
            font-size: 15.75px;
            min-height: 38px;
            padding-inline: clamp(5px, .7vw, 10px);
            white-space: normal;
        }
        html.pico-boox-reading #engine .analysis-control-label {
            font-size: 17px;
            font-weight: 650;
            color: var(--bs-body-color);
        }
        html.pico-boox-reading #picoMenuBtn {
            font-size: 24px;
            font-weight: 700;
            min-width: 46px;
            min-height: 46px;
            color: var(--bs-body-color);
        }
        html.pico-boox-reading #moveList #pgn { font-size: 16px; }
        html.pico-boox-reading #moveList #pgn h4 { font-size: 21px; line-height: 1.24; }
        html.pico-boox-reading #moveList #pgn h5 { font-size: 18px; line-height: 1.24; }
        html.pico-boox-reading #moveList #pgn .gameMoves { font-size: 23px; }
        @media (orientation: landscape) {
            /* The upstream PGN layout already uses a larger font in landscape. */
            html.pico-boox-reading #moveList #pgn h4 { font-size: 24px; }
            html.pico-boox-reading #moveList #pgn h5 { font-size: 20.5px; }
            html.pico-boox-reading #moveList #pgn .gameMoves { font-size: 26px; }
        }

        html.pico-android-clock #androidBoardDesignBtn {
            color: var(--bs-emphasis-color, #333);
            display: inline-flex; align-items: center; justify-content: center;
            padding: 0;
        }
        html.pico-boox-reading #pico-footer #androidBoardDesignBtn {
            width: 50px; height: 50px; flex-basis: 50px; font-size: 22px;
        }
        html.pico-android-clock #androidEboardStatus {
            justify-self: start; font: inherit; color: inherit; text-align: left;
            background: transparent; border: 0; border-radius: 6px;
            padding: 3px 4px; min-height: 34px; min-width: 0; max-width: 100%;
            flex-wrap: wrap; cursor: pointer;
        }
        html.pico-android-clock #androidEboardStatus:hover,
        html.pico-android-clock #androidEboardStatus:focus-visible {
            background: var(--bs-tertiary-bg, #ededed);
        }
        html.pico-android-clock #androidEboardStatus .footer-status {
            white-space: normal; overflow-wrap: anywhere;
        }
        @media (max-width: 420px) {
            html.pico-android-clock #pico-footer { column-gap: .2rem; }
            html.pico-android-clock #pico-footer .android-footer-right { gap: .22rem; }
        }
        @media (max-width: 430px) and (max-aspect-ratio: 9/20) and (orientation: portrait) {
            html.pico-android-clock:not(.pico-boox-reading) #pico-footer {
                padding-inline: 5px;
                column-gap: .2rem;
            }
            html.pico-android-clock:not(.pico-boox-reading) #pico-footer .footer-version {
                font-size: 10px;
                font-weight: 400;
                color: var(--bs-secondary-color, #6c757d);
                white-space: nowrap;
            }
            html.pico-android-clock:not(.pico-boox-reading) #androidEboardStatus {
                padding-inline: 1px;
                gap: .2rem;
            }
            html.pico-android-clock:not(.pico-boox-reading) #androidEboardStatus .footer-status {
                font-size: 11.5px;
                color: var(--bs-body-color);
                white-space: nowrap;
                overflow-wrap: normal;
            }
            html.pico-android-clock:not(.pico-boox-reading) #pico-footer .footer-battery {
                font-size: 10px;
                gap: .15rem;
            }
        }
        #pico-footer .pico-board-design-icon {
            display: block; width: 22px; height: 22px; flex: 0 0 22px;
            fill: currentColor; pointer-events: none;
        }
        html.pico-boox-reading #pico-footer .pico-board-design-icon {
            width: 28px; height: 28px; flex-basis: 28px;
        }
        html.pico-android-clock #boardButtons .pico-android-board-controls > button:has(i.fa) {
            position: relative;
        }
        html.pico-android-clock #boardButtons .pico-android-board-controls > button > i.fa {
            position: absolute; top: 50%; left: 50%; transform: translate(-50%,-50%);
            font-size: clamp(22px, 6.8vw, 29px); line-height: 1; pointer-events: none;
        }
        #boardButtons .pico-android-board-controls .pico-board-outline { display: none; }
        @media (max-width: 430px) and (max-aspect-ratio: 9/20) and (orientation: portrait) {
            html.pico-android-clock:not(.pico-boox-reading) #boardButtons button:has(.pico-board-outline) > i.fa {
                display: none;
            }
            html.pico-android-clock:not(.pico-boox-reading) #boardButtons .pico-board-outline {
                display: block; position: absolute; top: 50%; left: 50%;
                transform: translate(-50%,-50%); width: 23px; height: 23px;
                fill: none; stroke: currentColor; stroke-width: 2.05;
                stroke-linecap: round; stroke-linejoin: round; pointer-events: none;
            }
        }
        @media (max-width: 355px) {
            #boardButtons .pico-android-board-controls {
                display: grid !important;
                grid-template-columns: repeat(12, minmax(0, 1fr));
                gap: 3px;
            }
            #boardButtons .pico-android-board-controls > .btn {
                margin: 0; grid-column: span 3; border-radius: 6px !important;
            }
            #boardButtons .pico-android-board-controls > .pico-board-action {
                grid-column: span 4;
            }
        }
        </style>
"""
    wiring = """
            if (navigator.userAgent.includes('PicoChessAndroid/')) {
                if (/\\bNoteAir4C\\b/i.test(navigator.userAgent)) {
                    document.documentElement.classList.add('pico-boox-reading');
                }
                // Move the existing row in the DOM so keyboard order follows the layout.
                var clockText = document.getElementById('DGTClockText');
                var clockStatus = document.getElementById('DGTClockStatus');
                var clockControls = document.querySelector('.clock-control-row');
                if (clockText && clockStatus && clockControls &&
                    clockText.parentNode === clockControls.parentNode &&
                    clockStatus.parentNode === clockControls.parentNode) {
                    var stackedClock = window.matchMedia('(max-width: 768px) and (orientation: portrait)');
                    var placeClockControls = function () {
                        document.documentElement.classList.toggle('pico-clock-stacked-layout', stackedClock.matches);
                        if (stackedClock.matches) clockStatus.after(clockControls);
                        else clockText.before(clockControls);
                    };
                    placeClockControls();
                    if (stackedClock.addEventListener) stackedClock.addEventListener('change', placeClockControls);
                    else stackedClock.addListener(placeClockControls);
                }
                var footer = document.getElementById('pico-footer');
                var germanToolbar = /^de(?:-|$)/i.test(navigator.language || '');
                var boardStatus = footer && footer.querySelector('.footer-board-status');
                if (boardStatus) {
                    var boardShortcut = document.createElement('button');
                    boardShortcut.type = 'button';
                    boardShortcut.id = 'androidEboardStatus';
                    boardShortcut.className = boardStatus.className;
                    boardShortcut.title = germanToolbar ? 'E-Board wechseln' : 'Change E-Board';
                    boardShortcut.setAttribute('aria-haspopup', 'dialog');
                    while (boardStatus.firstChild) boardShortcut.appendChild(boardStatus.firstChild);
                    boardStatus.replaceWith(boardShortcut);
                    boardShortcut.addEventListener('click', function () {
                        open();
                        navigateTo(showSystem);
                        navigateTo(function () { showSysCat('eboard'); });
                    });
                }
                var artworkAction = document.getElementById('showArtworkBtn');
                var muteAction = document.getElementById('btn-mute');
                if (muteAction) {
                    muteAction.innerHTML =
                        '<svg class="pico-speaker" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
                        '<path d="M3 9h4l5-4v14l-5-4H3z"/>' +
                        '<path class="pico-speaker-waves" d="M15 9a4 4 0 0 1 0 6m3-9a8 8 0 0 1 0 12"/>' +
                        '<path class="pico-speaker-slash" d="M3 3l18 18"/>' +
                        '</svg>';
                    var updateMutedState = function () {
                        muteAction.setAttribute('aria-pressed', String(muteAction.classList.contains('is-muted')));
                    };
                    new MutationObserver(updateMutedState).observe(muteAction,{attributes:true,attributeFilter:['class']});
                    updateMutedState();
                }
                var footerVersion = footer && footer.querySelector('.footer-version');
                if (footerVersion && artworkAction && muteAction) {
                    var footerArtwork = document.createElement('span');
                    footerArtwork.className = 'android-footer-artwork';
                    artworkAction.classList.remove('pico-show-artwork-btn');
                    var artworkIcon = artworkAction.querySelector('i');
                    if (artworkIcon) artworkIcon.className = 'fa fa-picture-o';
                    artworkAction.setAttribute('aria-label','Artwork');
                    artworkAction.title = germanToolbar ? 'Artwork anzeigen' : 'Show artwork';
                    footerArtwork.appendChild(artworkAction);
                    footer.insertBefore(footerArtwork, footerVersion);

                    var footerRight = document.createElement('span');
                    footerRight.className = 'android-footer-right';
                    footer.insertBefore(footerRight, footerVersion);
                    footerRight.appendChild(muteAction);
                    footerRight.appendChild(footerVersion);
                }

                var flipView = document.getElementById('flipOrientationBtn');
                var syncView = document.getElementById('DgtSyncBtn');
                if (flipView && syncView && flipView.parentNode === syncView.parentNode) {
                    var boardControlGroup = flipView.parentNode;
                    boardControlGroup.classList.add('pico-android-board-controls');
                    syncView.classList.add('pico-board-action');
                    flipView.classList.add('pico-board-action');
                    // Font Awesome's solid glyphs stay intact on wide layouts.
                    var outlinePaths = {
                        flipOrientationBtn: 'M20 5v5h-5M4 19v-5h5M5 10a7.5 7.5 0 0 1 12.7-4L20 9M4 15l2.3 3A7.5 7.5 0 0 0 19 14',
                        DgtSyncBtn: 'M5 3.5h14A1.5 1.5 0 0 1 20.5 5v14a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 19V5A1.5 1.5 0 0 1 5 3.5zM12 4v16M4 12h16',
                        startBtn: 'M4 5v14m8-13-6 6 6 6V6zm8 0-6 6 6 6V6z',
                        backBtn: 'M19 12H5m7-7-7 7 7 7',
                        fwdBtn: 'M5 12h14m-7-7 7 7-7 7',
                        endBtn: 'M20 5v14M4 6l6 6-6 6V6zm8 0 6 6-6 6V6z'
                    };
                    Object.keys(outlinePaths).forEach(function(id) {
                        var button = document.getElementById(id);
                        if (!button || button.parentNode !== boardControlGroup) return;
                        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                        svg.setAttribute('class', 'pico-board-outline');
                        svg.setAttribute('viewBox', '0 0 24 24');
                        svg.setAttribute('aria-hidden', 'true');
                        svg.setAttribute('focusable', 'false');
                        var path = document.createElementNS(svg.namespaceURI, 'path');
                        path.setAttribute('d', outlinePaths[id]);
                        svg.appendChild(path);
                        if (id === 'DgtSyncBtn') {
                            var squares = document.createElementNS(svg.namespaceURI, 'path');
                            squares.setAttribute('d', 'M4.6 4.6h6.4V11H4.6zM13 13h6.4v6.4H13z');
                            squares.setAttribute('fill', 'currentColor');
                            squares.setAttribute('stroke', 'none');
                            svg.appendChild(squares);
                        }
                        button.appendChild(svg);
                    });
                }
                if (footerVersion && muteAction && footerRight) {
                    var boardDesign = document.createElement('button');
                    boardDesign.type = 'button';
                    boardDesign.id = 'androidBoardDesignBtn';
                    boardDesign.className = 'pico-clock-action';
                    boardDesign.innerHTML =
                        '<svg class="pico-board-design-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
                        '<path fill="none" stroke="currentColor" stroke-width="1.65" stroke-linejoin="round" d="M12 3C6.5 3 3 6.7 3 11.2c0 4.8 3.9 8.8 8.9 8.8h1.2c1.4 0 2.2-1.3 1.7-2.5l-.5-1.2c-.3-.8.3-1.7 1.2-1.7h2.2c2 0 3.3-1.6 3.3-3.5C21 6.6 17 3 12 3z"/>' +
                        '<circle cx="7.2" cy="10.7" r="1.65"/><circle cx="10.3" cy="7.1" r="1.25"/>' +
                        '<circle cx="14.8" cy="7.6" r="1.55"/><circle cx="17.7" cy="10.7" r="1.25"/></svg>';
                    boardDesign.title = germanToolbar ? 'Nächste Brettfarbe' : 'Next board color';
                    boardDesign.setAttribute('aria-label', boardDesign.title);
                    boardDesign.addEventListener('click', function () {
                        var stockColor = document.getElementById('colorBtn');
                        if (stockColor) stockColor.click();
                    });
                    footerRight.insertBefore(boardDesign, muteAction);
                }
            }
"""
    return source.replace(head, style + head).replace(listener, listener + wiring)


def patch_artwork_js(source):
    """Reuse Johan's artwork button in the Android footer."""
    update = "function updateShowArtworkButton() {\n    if (!showArtworkButton) return;"
    show = """function showCurrentArtwork() {
    $.post('/channel', { action: 'show_artwork' });
}"""
    if source.count(update)!=1 or source.count(show)!=1:
        raise ValueError("Original Artwork button changed upstream")
    return source.replace(update, update+"""
    if (navigator.userAgent.includes('PicoChessAndroid/')) {
        document.documentElement.classList.add('pico-android-clock');
        showArtworkButton.classList.add('android-native-artwork');
        showArtworkButton.hidden = !window.picoAndroidArtworkAvailable;
        return;
    }""").replace(show, """window.picoSetArtworkAvailable = function (enabled) {
    window.picoAndroidArtworkAvailable = !!enabled;
    updateShowArtworkButton();
};
function showCurrentArtwork() {
    if (navigator.userAgent.includes('PicoChessAndroid/')) {
        if (window.picoAndroidArtworkAvailable)
            window.location.assign('/android/retro/show-artwork');
        return;
    }
    $.post('/channel', { action: 'show_artwork' });
}""")
