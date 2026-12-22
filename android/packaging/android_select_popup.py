"""Avoid the Evo Android WebView native select-dialog crash (resource ID 0).

Keep the existing select element and all its value/change semantics. Only the
single-choice popup is rendered in the same web page on Android.
"""
SCRIPT = r"""
<script>
(function () {
    if (!navigator.userAgent.includes('PicoChessAndroid/')) return;
    if (window.picoAndroidSelectInstalled) return;
    window.picoAndroidSelectInstalled = true;
    var active = null;
    var pending = null;
    function singleSelect(event) {
        var node = event.target;
        var select = node && node.closest && node.closest('select');
        return select && !select.disabled && !select.multiple && select.size <= 1 ? select : null;
    }
    function closePicker(restoreFocus) {
        if (!active) return;
        var previous = active;
        active = null;
        previous.overlay.remove();
        if (restoreFocus && previous.select.isConnected) previous.select.focus({preventScroll:true});
    }
    function openPicker(select) {
        if (active && active.select === select) return;
        closePicker(false);
        var overlay = document.createElement('div');
        overlay.className = 'pico-android-select-overlay';
        overlay.style.cssText = 'position:fixed;inset:0;z-index:2147483645;background:rgba(0,0,0,.4);display:flex;align-items:center;justify-content:center;padding:16px;box-sizing:border-box';
        var panel = document.createElement('div');
        panel.setAttribute('role','dialog');
        panel.setAttribute('aria-modal','true');
        panel.setAttribute('aria-label',select.getAttribute('aria-label') || 'Choose value');
        panel.style.cssText = 'background:var(--settings-surface,var(--pico-menu-panel,#fff));color:var(--settings-text,#222);width:min(90vw,440px);max-height:70vh;overflow:auto;border-radius:12px;padding:8px;box-shadow:0 6px 24px #0005';
        active = {select:select,overlay:overlay};
        var openedAt = performance.now();
        var selectedButton = null;
        Array.from(select.options).forEach(function(option,index) {
            var button = document.createElement('button');
            button.type = 'button';
            button.textContent = option.textContent || option.label || option.value;
            button.disabled = option.disabled || (option.parentElement && option.parentElement.disabled);
            button.setAttribute('aria-pressed',String(index === select.selectedIndex));
            button.style.cssText = 'display:block;width:100%;margin:2px 0;padding:12px;text-align:left;font:inherit;border:1px solid #aaa;border-radius:6px;color:inherit;background:var(--settings-button-bg,transparent)';
            if (index === select.selectedIndex) {
                button.style.borderColor = '#3979bb';
                button.style.fontWeight = 'bold';
                selectedButton = button;
            }
            button.addEventListener('click',function(event){
                event.stopPropagation();
                // Ignore the delayed compatibility click from the opening touch.
                if (performance.now() - openedAt < 300) return;
                if (button.disabled || !select.isConnected) { closePicker(false); return; }
                var changed = select.selectedIndex !== index;
                select.selectedIndex = index;
                closePicker(true);
                if (changed) {
                    select.dispatchEvent(new Event('input',{bubbles:true}));
                    select.dispatchEvent(new Event('change',{bubbles:true}));
                }
            });
            panel.appendChild(button);
        });
        var cancel = document.createElement('button');
        cancel.type = 'button'; cancel.textContent = '×';
        cancel.setAttribute('aria-label','Cancel');
        cancel.style.cssText = 'display:block;width:100%;padding:10px;margin-top:8px;font:inherit;color:inherit';
        cancel.addEventListener('click',function(){if(performance.now()-openedAt>=300) closePicker(true);});
        panel.appendChild(cancel);
        overlay.appendChild(panel);
        overlay.addEventListener('click',function(event){if(event.target === overlay && performance.now()-openedAt>=300) closePicker(true);});
        document.body.appendChild(overlay);
        // Focusing the existing select would invoke a WebView popup; focus only
        // the in-page button and leave the underlying value entirely unchanged.
        if (selectedButton) selectedButton.focus({preventScroll:true});
        else cancel.focus({preventScroll:true});
    }
    function suppress(event) {
        if (singleSelect(event)) { event.preventDefault(); event.stopImmediatePropagation(); }
    }
    // Chromium normally opens a native SelectPopup via the pointer/mouse
    // press. Cancel it before the native side processes it.
    document.addEventListener('pointerdown',suppress,true);
    document.addEventListener('mousedown',suppress,true);
    document.addEventListener('pointerup',function(event){
        var select = singleSelect(event);
        if (!select) return;
        event.preventDefault(); event.stopImmediatePropagation();
        clearTimeout(pending);
        // Some WebViews retarget the compatibility click to a newly mounted
        // overlay. Let the original click finish before adding our dialog.
        pending=setTimeout(function(){pending=null;if(select.isConnected && !document.hidden)openPicker(select);},180);
    },true);
    document.addEventListener('click',function(event){
        var select = singleSelect(event);
        if (!select) return;
        event.preventDefault(); event.stopImmediatePropagation();
        clearTimeout(pending); pending=null; openPicker(select);
    },true);
    document.addEventListener('keydown',function(event){
        if (event.key === 'Escape' && active) {
            event.preventDefault(); closePicker(true); return;
        }
        var select = singleSelect(event);
        if (select && ['Enter',' ','ArrowDown','ArrowUp'].includes(event.key)) {
            event.preventDefault(); event.stopImmediatePropagation(); openPicker(select);
        }
    },true);
    // App switches dismiss the popup, but not the INI form or game session.
    document.addEventListener('visibilitychange',function(){
        if(document.hidden){clearTimeout(pending);pending=null;closePicker(false);}
    });
})();
</script>
"""
def patch(source: str) -> str:
    anchor = "</body>"
    if source.count(anchor) != 1 or "picoAndroidSelectInstalled" in source:
        raise ValueError("Unexpected upstream HTML layout for Android select popup")
    return source.replace(anchor, SCRIPT + "\n" + anchor)
