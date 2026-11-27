document.addEventListener('alpine:init', () => {
    Alpine.data('plmCreateAdmin', (context) => new PlmManager(context));
    Alpine.data('plmCreateBom', (context) => new BomControl(context));        
});
