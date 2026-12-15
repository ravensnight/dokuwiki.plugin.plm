document.addEventListener('alpine:init', () => {
    Alpine.data('plmCreateAdmin', (context) => new PlmManager(context));
    Alpine.data('plmCreateBom', (context) => new BomControl(context));

    // Close any open column filter dropdown (.col-filter details) when the
    // click lands outside of it. The native <details> toggle only handles
    // clicks on its own summary; everything else needs this. Registered once
    // (document-level) so it survives SPA view swaps and needs no state to
    // sync with the native open property.
    document.addEventListener('click', (e) => {
        document.querySelectorAll('.col-filter details[open]').forEach(det => {
            if (!det.contains(e.target)) det.open = false;
        });
    });
});
