(function () {
    'use strict';

    tinymce.PluginManager.add('producttablemode', function (editor) {
        function selectedTable() {
            return editor.dom.getParent(editor.selection.getNode(), 'table');
        }

        function isManual(table) {
            return table && table.getAttribute('data-table-mode') === 'manual';
        }

        editor.ui.registry.addToggleButton('producttablemode', {
            text: 'Своё оформление',
            tooltip: 'Включить или выключить своё оформление выбранной таблицы',
            onAction: function () {
                const table = selectedTable();
                if (!table) return;
                editor.undoManager.transact(function () {
                    if (isManual(table)) {
                        table.removeAttribute('data-table-mode');
                        table.removeAttribute('data-table-key');
                    } else {
                        table.setAttribute('data-table-mode', 'manual');
                        table.setAttribute('data-table-key', editor.dom.uniqueId('table-') + '-' + Date.now());
                    }
                });
                editor.setDirty(true);
                editor.nodeChanged();
            },
            onSetup: function (api) {
                function refresh() {
                    const table = selectedTable();
                    api.setEnabled(!!table);
                    api.setActive(!!isManual(table));
                }
                editor.on('NodeChange Undo Redo SetContent', refresh);
                refresh();
                return function () {
                    editor.off('NodeChange Undo Redo SetContent', refresh);
                };
            },
        });
    });
})();
