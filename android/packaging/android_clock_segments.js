/* Adapt upstream's unmodified clock-photo renderer to Android's web clock. */
(() => {
    'use strict';
    if (!navigator.userAgent.includes('PicoChessAndroid/')) return;
    function attach() {
        const clock = document.getElementById('DGTClockText');
        if (!clock || typeof renderClockPhotoLCD !== 'function') return;
        function renderSides(sides, values) {
            const sample = document.createElement('div');
            for (let i=0; i<sides.length; i++) {
                const span = document.createElement('span');
                span.className = i===0 ? 'ctime-l' : 'ctime-r';
                span.textContent = values[i];
                sample.append(span);
            }
            renderClockPhotoLCD(sample);
            const rendered = [...sample.querySelectorAll('.lcd-digits')];
            if (rendered.length !== 2) return;
            rendered.forEach((svg, i) => {
                const original = document.createElement('span');
                original.className = 'pico-lcd-original';
                original.textContent = values[i];
                svg.setAttribute('aria-hidden', 'true');
                svg.setAttribute('focusable', 'false');
                // Keep Johan's original segment outlines, but remove their slant.
                for (const shape of svg.querySelectorAll('path[transform]')) {
                    const value = shape.getAttribute('transform');
                    shape.setAttribute('transform', value.replace(/\s*skewX\([^)]*\)/g, ''));
                }
                const ratio = svg.viewBox.baseVal.width / svg.viewBox.baseVal.height;
                svg.style.width = `${ratio*0.88}em`;
                sides[i].replaceChildren(original, svg);
            });
        }
        function paint() {
            const sides = [...clock.querySelectorAll('.ctime-l, .ctime-r')];
            if (sides.length !== 2 || sides.every(side => side.querySelector('.lcd-digits'))) return;
            const values = sides.map(side => side.textContent.replace(/^\s+|\s+$/g, ''));
            if (!values.every(value => /^\d+:\d{2}\.\d{2}$/.test(value))) return;
            renderSides(sides, values);
        }

        // Hidden reference ruler uses the actual seven-segment digit geometry even during messages.
        const header = clock.closest('.pico-clock-header');
        if (header) {
            const ruler = document.createElement('div');
            ruler.className = 'clock-time-row pico-clock-measure';
            ruler.setAttribute('aria-hidden', 'true');
            const left = document.createElement('span'), right = document.createElement('span');
            left.className = 'ctime-l'; right.className = 'ctime-r';
            const middle = document.createElement('i');
            middle.className = 'fa fa-sort';
            ruler.append(left, middle, right);
            renderSides([left, right], ['0:00.00', '0:00.00']);
            for (const original of ruler.querySelectorAll('.pico-lcd-original')) original.remove();
            header.append(ruler);
            function alignControls() {
                const width = clock.getBoundingClientRect().width;
                if (!width) return;
                ruler.style.width = width + 'px';
                // Match the visible clock's content origin as well as its width.
                // The header can have padding in the landscape layout.
                ruler.style.left = (clock.getBoundingClientRect().left -
                    header.getBoundingClientRect().left - header.clientLeft) + 'px';
                // Upstream sets clock font size on its ID, with several viewport-specific rules.
                // Match the live computed size, compensating for Android text zoom on the copy.
                const size = parseFloat(getComputedStyle(clock).fontSize);
                if (size > 0) {
                    const current = parseFloat(getComputedStyle(ruler).fontSize);
                    if (Math.abs(current - size) > .05) {
                        ruler.style.setProperty('font-size', size + 'px', 'important');
                        const reported = parseFloat(getComputedStyle(ruler).fontSize);
                        if (reported > 0 && Math.abs(reported - size) > .05) {
                            ruler.style.setProperty('font-size', (size * size / reported) + 'px', 'important');
                        }
                    }
                }
                const digits = left.querySelector('.lcd-digits');
                if (!digits || !digits.getBoundingClientRect().width) return;
                const inset = digits.getBoundingClientRect().left - ruler.getBoundingClientRect().left;
                header.style.setProperty('--pico-clock-digit-inset', Math.max(0, inset) + 'px');
            }
            const sized = new ResizeObserver(alignControls);
            sized.observe(clock);
            sized.observe(left);
            document.fonts?.ready.then(alignControls);
            alignControls();
        }
        new MutationObserver(paint).observe(clock, {childList:true, characterData:true, subtree:true});
        paint();
    }
    const script = document.createElement('script');
    script.src = '/static/js/clock-photo.js';
    script.addEventListener('load', () => {
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', attach, {once:true});
        } else attach();
    }, {once:true});
    document.head.append(script);
})();
