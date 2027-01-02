"""Android portrait viewport without changing Johans menus."""
from pathlib import Path
def patch_clock(source):
    anchor = "</head>"
    if source.count(anchor) != 1:
        raise ValueError("Original clock head changed")
    style = """<script>
        if (navigator.userAgent.includes('PicoChessAndroid/')) {
            document.documentElement.classList.add('pico-android-viewport');
        }
        </script>
        <style>
        .pico-android-viewport :is(#DGTClockText,.pico-clock-measure) .lcd-digits,
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-matrix {
            display: inline-block; height: 0.88em; max-width: 100%; vertical-align: middle;
            fill: currentColor;
        }
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-matrix {
            filter: contrast(1.22);
        }
        .pico-android-viewport #DGTClockText { min-height: 1.16em !important; }
        .pico-android-viewport .pico-clock-measure {
            position: absolute;
            left: 0;
            top: 0;
            visibility: hidden;
            pointer-events: none;
        }
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-message {
            text-align: center;
            display: block;
            width: 100%;
            min-width: 0;
            max-width: 100%;
            overflow: hidden;
            font-size: clamp(23px, 7.5vw, 34px);
            line-height: 1.02;
            letter-spacing: normal;
            white-space: nowrap;
        }
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-long-message {
            font-size: clamp(12px, 5vw, 19px);
        }
        .pico-android-viewport #DGTClockText .pico-clock-move { display: contents; }
        .pico-android-viewport #DGTClockText .pico-lcd-move {
            font-size: clamp(23px, 7.5vw, 34px);
            line-height: 1;
        }
        /* Bolder LCD text without losing the dot pattern: a .88-unit dot
           on a 1-unit grid still has a visible gap after this stroke. */
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-matrix path {
            stroke: currentColor;
            stroke-width: .05;
        }
        .pico-android-viewport .pico-lcd-track { display: inline-block; max-width: 100%; }
        .pico-android-viewport .pico-lcd-wrap > .pico-lcd-track {
            display: block;
            white-space: normal;
            overflow-wrap: anywhere;
        }
        .pico-android-viewport .pico-lcd-measure > .pico-lcd-track {
            display: inline-block;
            width: max-content;
            max-width: none;
            white-space: nowrap;
        }
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-token {
            display: inline-block; vertical-align: middle; max-width: 100%;
        }
        .pico-android-viewport :is(#DGTClockText,#DGTClockStatus) .pico-lcd-original {
            position: absolute; width: 1px; height: 1px; padding: 0;
            overflow: hidden; clip-path: inset(50%); white-space: nowrap;
        }
        /* Upstream uses the yellow Chessground brush for the pending computer move.
           Dark ink with a light outline separates its tip from the last-move square,
           including on grayscale e-ink displays. Other brushes stay unchanged. */
        .pico-android-viewport #board svg line[marker-end="url(#arrowhead-y)"] {
            stroke: var(--pico-engine-arrow-stroke, #202431);
            filter: drop-shadow(1px 0 0 #fff) drop-shadow(-1px 0 0 #fff)
                    drop-shadow(0 1px 0 #fff) drop-shadow(0 -1px 0 #fff);
        }
        .pico-android-viewport #board svg marker[id="arrowhead-y"] > path {
            fill: #202431;
            /* Chessground stops the shaft one stroke width before the target.
               Its reference point is (2.05, 2.01); the tip must be 1 unit ahead. */
            d: path("M0,0 V4 L3.05,2.01 Z");
        }
        html.pico-android-viewport ::-webkit-scrollbar { width: 12px !important; height: 12px !important; }
        html.pico-android-viewport ::-webkit-scrollbar-track,
        html.pico-android-viewport ::-webkit-scrollbar-thumb { border-radius: 6px !important; }
        html.pico-android-viewport ::-webkit-scrollbar-thumb { border-width: 2px !important; }
        @media (max-width: 768px) and (min-height: 580px) and (orientation: portrait) {
            html.pico-android-viewport, html.pico-android-viewport body {
                height: 100%; margin: 0; overflow: hidden !important;
                overscroll-behavior: none;
            }
            html.pico-android-viewport body {
                display: flex; flex-direction: column;
            }
            .pico-android-viewport body > .scroll-portrait {
                flex: 1 1 0; min-height: 0; overflow: hidden !important;
            }
            .pico-android-viewport body > #pico-footer { flex: 0 0 auto; }
            .pico-android-viewport .scroll-portrait > .container-fluid,
            .pico-android-viewport .scroll-portrait > .container-fluid > .row {
                height: 100%; min-height: 0;
            }
            .pico-android-viewport .scroll-portrait > .container-fluid > .row > .col:first-child {
                flex: 0 0 auto !important;
            }
            .pico-android-viewport #col-info {
                flex: 1 1 0 !important; min-height: 0; overflow: hidden;
            }
            .pico-android-viewport #right-panel { height: 100% !important; min-height: 0; }
            .pico-android-viewport #right-panel > #row-clock {
                flex: 0 0 auto; margin-top: 0 !important;
            }
            /* The left cell in upstream is an empty alignment spacer, not a control. */
            .pico-android-viewport .clock-control-row {
                display: flex; flex-wrap: wrap; justify-content: center;
                gap: 0.3rem;
            }
            .pico-android-viewport .clock-control-spacer { display: none; }
            .pico-android-viewport .clock-control-main,
            .pico-android-viewport .clock-control-right {
                flex-wrap: wrap; justify-content: center; gap: 0.3rem;
                min-width: 0; max-width: 100%;
            }
            .pico-android-viewport .clock-control-main .pico-clock-action {
                width: clamp(2.5rem, 11.85vw, 2.85rem);
            }
            .pico-android-viewport :is(#DGTClockText,.pico-clock-measure) {
                min-height: 2rem;
                font-size: clamp(1.6rem, 8.15vw, 2.25rem) !important;
                font-weight: 700 !important;
                line-height: 1.15 !important;
                overflow-wrap: anywhere;
            }
            .pico-android-viewport :is(#DGTClockText,.pico-clock-measure) :is(.ctime-l, .ctime-r) {
                font-weight: 700;
                font-variant-numeric: tabular-nums;
                white-space: nowrap;
            }
            .pico-android-viewport #DGTClockText .ctime-inactive { opacity: 0.72; }
            .pico-android-viewport #DGTClockStatus {
                font-size: 1.05rem !important;
                font-weight: 600;
                overflow-wrap: anywhere;
            }
            .pico-android-viewport #right-panel > #row-movelist {
                flex: 0 1 clamp(48px, 11vh, 105px) !important;
                min-height: 0 !important; overflow: hidden;
            }
            .pico-android-viewport #right-panel > #row-tabs,
            .pico-android-viewport #row-tabs > #data,
            .pico-android-viewport #data > .card-body {
                flex: 1 1 0 !important;
                min-height: 0 !important; overflow: hidden !important;
            }
            .pico-android-viewport #data > .card-body { height: auto !important; }
            .pico-android-viewport #pills-tabContent,
            .pico-android-viewport #pills-tabContent > .tab-pane {
                min-height: 0; overflow: hidden !important;
            }
            .pico-android-viewport #engine > .scroll_engine,
            .pico-android-viewport #tutor > .scroll_obooklist,
            .pico-android-viewport #book > .book-scroll {
                height: 100% !important; max-height: none !important;
                min-height: 0; overflow-y: auto;
            }
            .pico-android-viewport #book > .book-scroll { overflow: hidden; }
            .pico-android-viewport #book .book-scroll > #currentBookContainer { flex: 0 0 auto; }
            .pico-android-viewport #book .book-table-scroll { overflow-y: auto; }
            .pico-android-viewport #pills-tabContent > #games {
                overflow-y: auto !important;
                overscroll-behavior-y: contain;
            }
            /* Let the tab own scrolling, not the original fixed-height DataTables wrapper. */
            .pico-android-viewport #games #GameTable_wrapper {
                min-height: 0;
                max-height: none;
                height: auto;
                overflow: visible;
            }
            .pico-android-viewport .scroll_engine,
            .pico-android-viewport .book-table-scroll,
            .pico-android-viewport .scroll_obooklist,
            .pico-android-viewport .scroll_movelist,
            .pico-android-viewport .pico-picker-col,
            .pico-android-viewport .pico-subpanel-list { overscroll-behavior-y: contain; }
        }
        </style>
"""
    renderer = Path(__file__).with_name("android_clock_segments.js").read_text()
    messages = Path(__file__).with_name("android_clock_messages.js").read_text()
    arrow = Path(__file__).with_name("android_arrow_contrast.js").read_text()
    scripts = "".join("<script>" + script + "</script>" for script in (renderer, messages, arrow))
    return source.replace(anchor, style + scripts + anchor)

