/* Searchable dropdown for long <select> lists (SVC, PRJ, Master Project).
 *
 * Mark a select with data-search-select.  The select stays in the form, keeps its
 * value, its options and its change events; a one-line box that shows the choice
 * and searches as you type takes its place on screen.  Code that sets select.value
 * directly can call select.refreshSearch() to update the box.
 */
(function () {
    const STYLE = `
        .search-select { position: relative; }
        .search-select-native { position: absolute; left: 0; bottom: 0; width: 100%; height: 1px;
            opacity: 0; pointer-events: none; }
        .search-select-list { position: absolute; z-index: 1080; left: 0; right: 0; top: calc(100% + 4px);
            max-height: 260px; overflow-y: auto; background: #fff; border: 1px solid #e2e8f0;
            border-radius: 10px; box-shadow: 0 8px 24px rgba(15, 23, 42, .12); padding: 4px; }
        .search-select-item { padding: 7px 10px; border-radius: 7px; font-size: 13px; cursor: pointer; }
        .search-select-item:hover, .search-select-item.active { background: #eff6ff; }
        .search-select-empty { padding: 8px 10px; color: #94a3b8; font-size: 13px; }
    `;

    function label(option) {
        return option.textContent.replace(/\s+/g, ' ').trim();
    }

    function enhance(select) {
        if (select.dataset.searchSelectReady) return;
        select.dataset.searchSelectReady = '1';

        const wrapper = document.createElement('div');
        wrapper.className = 'search-select';
        const input = document.createElement('input');
        input.type = 'text';
        input.autocomplete = 'off';
        input.className = select.className.replace('form-select', 'form-control');
        input.setAttribute('style', select.getAttribute('style') || '');
        input.placeholder = select.dataset.placeholder || 'Type to search...';
        const list = document.createElement('div');
        list.className = 'search-select-list';
        list.hidden = true;

        select.parentNode.insertBefore(wrapper, select);
        wrapper.append(input, list, select);
        select.classList.add('search-select-native');
        select.tabIndex = -1;

        function sync() {
            const option = select.selectedOptions[0];
            input.value = option && option.value ? label(option) : '';
            input.disabled = select.disabled;
        }

        function choose(option) {
            select.value = option.value;
            list.hidden = true;
            sync();
            select.dispatchEvent(new Event('change', { bubbles: true }));
        }

        function render(filter) {
            const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
            const items = Array.from(select.options)
                .filter(option => !option.hidden && !option.disabled)
                .filter(option => !option.value || words.every(word => label(option).toLowerCase().includes(word)))
                .map(option => {
                    const item = document.createElement('div');
                    item.className = 'search-select-item' + (option.selected ? ' active' : '');
                    item.textContent = label(option) || '-';
                    item.searchOption = option;
                    // mousedown, not click: the box must not lose focus (and close) first.
                    item.addEventListener('mousedown', event => {
                        event.preventDefault();
                        choose(option);
                    });
                    return item;
                });
            if (!items.some(item => item.searchOption.value)) {
                const empty = document.createElement('div');
                empty.className = 'search-select-empty';
                empty.textContent = 'No matches.';
                items.push(empty);
            }
            list.replaceChildren(...items);
            list.hidden = false;
        }

        input.addEventListener('focus', () => {
            input.select();
            render('');
        });
        input.addEventListener('input', () => render(input.value));
        input.addEventListener('blur', () => {
            list.hidden = true;
            sync();
        });
        input.addEventListener('keydown', event => {
            if (event.key === 'Escape') {
                input.blur();
            } else if (event.key === 'Enter') {
                event.preventDefault();
                const first = Array.from(list.children).find(item => item.searchOption && item.searchOption.value);
                if (first) choose(first.searchOption);
            }
        });
        select.addEventListener('change', sync);
        select.addEventListener('invalid', () => input.focus());
        select.refreshSearch = sync;
        sync();
    }

    window.enhanceSearchSelects = function (root) {
        (root || document).querySelectorAll('select[data-search-select]').forEach(enhance);
    };

    document.addEventListener('DOMContentLoaded', () => {
        const style = document.createElement('style');
        style.textContent = STYLE;
        document.head.appendChild(style);
        window.enhanceSearchSelects();
    });
})();
