/* Fade only the engine-arrow shaft near the moving piece, not the marker. */
(() => {
    'use strict';
    if (!document.documentElement.classList.contains('pico-android-viewport')) return;
    const ns = 'http://www.w3.org/2000/svg';
    const selector = 'svg line[marker-end="url(#arrowhead-y)"]';
    const coordinates = ['x1', 'y1', 'x2', 'y2'];
    function install() {
        const board = document.getElementById('board');
        if (!board) return;
        // Keep paint definitions outside Chessground's SVG: it owns and redraws its children.
        const palette = document.createElementNS(ns, 'svg');
        palette.setAttribute('aria-hidden', 'true');
        palette.setAttribute('width', '0');
        palette.setAttribute('height', '0');
        palette.style.cssText = 'position:absolute;pointer-events:none';
        const defs = document.createElementNS(ns, 'defs');
        palette.append(defs);
        document.body.append(palette);
        const paints = new Map();
        let sequence = 0;
        function update() {
            const lines = new Set(board.querySelectorAll(selector));
            for (const [line, gradient] of paints) {
                if (lines.has(line)) continue;
                gradient.remove();
                line.style.removeProperty('--pico-engine-arrow-stroke');
                paints.delete(line);
            }
            for (const line of lines) {
                let gradient = paints.get(line);
                if (!gradient) {
                    gradient = document.createElementNS(ns, 'linearGradient');
                    gradient.id = 'pico-engine-arrow-fade-' + (++sequence);
                    // Horizontal and vertical lines have a degenerate object bounding box.
                    gradient.setAttribute('gradientUnits', 'userSpaceOnUse');
                    for (const [offset, opacity] of [['0%', '.22'], ['22%', '.45'], ['45%', '.85'], ['58%', '1']]) {
                        const stop = document.createElementNS(ns, 'stop');
                        stop.setAttribute('offset', offset);
                        stop.style.stopColor = '#202431';
                        stop.style.stopOpacity = opacity;
                        gradient.append(stop);
                    }
                    defs.append(gradient);
                    paints.set(line, gradient);
                    line.style.setProperty('--pico-engine-arrow-stroke', 'url(#' + gradient.id + ')');
                }
                for (const key of coordinates) gradient.setAttribute(key, line.getAttribute(key));
            }
        }
        new MutationObserver(update).observe(board, {
            subtree: true, childList: true, attributes: true,
            attributeFilter: [...coordinates, 'marker-end'],
        });
        update();
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install, { once: true });
    else install();
})();
