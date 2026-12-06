/**
 * Glass Notepad — Main Application Logic
 * Handles UI, events, keyboard shortcuts, and storage integration
 */

(function() {
    'use strict';

    // ===== DOM References =====
    const tabsEl = document.getElementById('tabs');
    const editorEl = document.getElementById('editor');
    const newTabBtn = document.getElementById('newTab');
    const minimizeBtn = document.getElementById('minimize');
    const closeBtn = document.getElementById('closeBtn');
    const noteInfoEl = document.getElementById('noteInfo');
    const charCountEl = document.getElementById('charCount');
    const saveStatusEl = document.getElementById('saveStatus');
    const notepadEl = document.getElementById('notepad');
    const minimizedIndicator = document.getElementById('minimizedIndicator');
    const restoreBtn = document.getElementById('restoreBtn');
    const glassCard = document.querySelector('.glass-card');

    // ===== State =====
    let isMinimized = false;
    let dragOffset = { x: 0, y: 0 };
    let isDragging = false;

    // ===== Initialize =====
    function init() {
        renderTabs();
        bindEvents();
        loadActiveNote();
        setupKeyboardShortcuts();
        setupDrag();
        console.log('[Glass Notepad] Initialized');
    }

    // ===== Render =====
    function renderTabs() {
        const notes = notepadStorage.getAllNotes();
        const activeId = notepadStorage.data.activeNoteId;

        tabsEl.innerHTML = notes.map(note => `
            <button class="tab ${note.id === activeId ? 'active' : ''}"
                    data-id="${note.id}"
                    role="tab"
                    aria-selected="${note.id === activeId}"
                    title="${escapeHtml(note.title)}">
                <span class="tab-title">${escapeHtml(note.title || 'Untitled')}</span>
                ${note.isPinned ? '<span class="pin-icon" aria-hidden="true">📌</span>' : ''}
                <button class="tab-close" data-id="${note.id}" aria-label="Close note">
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                        <line x1="18" y1="6" x2="6" y2="18"></line>
                        <line x1="6" y1="6" x2="18" y2="18"></line>
                    </svg>
                </button>
            </button>
        `).join('');

        // Re-bind tab events
        tabsEl.querySelectorAll('.tab').forEach(tab => {
            tab.addEventListener('click', (e) => {
                if (e.target.closest('.tab-close')) return;
                notepadStorage.setActiveNote(tab.dataset.id);
            });
        });
        tabsEl.querySelectorAll('.tab-close').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                notepadStorage.deleteNote(btn.dataset.id);
            });
        });
    }

    function loadActiveNote() {
        const note = notepadStorage.getActiveNote();
        if (note) {
            editorEl.value = note.content;
            editorEl.dataset.noteId = note.id;
            updateNoteInfo(note);
            updateCharCount(note.content);
            editorEl.focus();
        }
    }

    function updateNoteInfo(note) {
        noteInfoEl.textContent = note.title || 'Untitled';
        if (note.isPinned) {
            noteInfoEl.innerHTML = '📌 ' + escapeHtml(note.title || 'Untitled');
        }
    }

    function updateCharCount(text) {
        const chars = text.length;
        const words = text.trim() ? text.trim().split(/\s+/).length : 0;
        charCountEl.textContent = `${chars} chars • ${words} words`;
    }

    function setSaveStatus(status) {
        saveStatusEl.className = 'save-status';
        switch (status) {
            case 'saving':
                saveStatusEl.textContent = 'Saving...';
                saveStatusEl.classList.add('saving');
                break;
            case 'saved':
                saveStatusEl.textContent = 'Saved';
                break;
            case 'error':
                saveStatusEl.textContent = 'Save failed';
                saveStatusEl.classList.add('error');
                break;
        }
    }

    // ===== Event Binding =====
    function bindEvents() {
        // Storage events
        notepadStorage.subscribe((event, payload) => {
            switch (event) {
                case 'notesChanged':
                    renderTabs();
                    break;
                case 'activeChanged':
                    loadActiveNote();
                    renderTabs();
                    break;
                case 'contentChanged':
                    updateCharCount(payload.content);
                    break;
                case 'save':
                    setSaveStatus('saved');
                    break;
                case 'error':
                    setSaveStatus('error');
                    setTimeout(() => setSaveStatus('saved'), 2000);
                    break;
            }
        });

        // Editor input
        editorEl.addEventListener('input', () => {
            const noteId = editorEl.dataset.noteId;
            if (noteId) {
                notepadStorage.updateNote(noteId, { content: editorEl.value });
                setSaveStatus('saving');
            }
        });

        // Editor title edit (double-click tab title)
        tabsEl.addEventListener('dblclick', (e) => {
            const tab = e.target.closest('.tab');
            const titleEl = e.target.closest('.tab-title');
            if (tab && titleEl) {
                const noteId = tab.dataset.id;
                const note = notepadStorage.getNote(noteId);
                if (note) {
                    editTabTitle(tab, note);
                }
            }
        });

        // New tab
        newTabBtn.addEventListener('click', () => {
            const note = notepadStorage.createNote(`Note ${notepadStorage.data.notes.length + 1}`);
            editorEl.focus();
        });

        // Window controls
        minimizeBtn.addEventListener('click', minimize);
        closeBtn.addEventListener('click', () => {
            if (confirm('Close Glass Notepad? Your notes are autosaved.')) {
                notepadStorage.flush();
                window.close();
            }
        });

        // Minimized indicator
        restoreBtn.addEventListener('click', restore);
        minimizedIndicator.addEventListener('click', (e) => {
            if (e.target !== restoreBtn) restore();
        });

        // Tab keyboard navigation
        tabsEl.addEventListener('keydown', (e) => {
            const tabs = Array.from(tabsEl.querySelectorAll('.tab:not([hidden])'));
            const activeIdx = tabs.findIndex(t => t.classList.contains('active'));
            let nextIdx = activeIdx;

            switch (e.key) {
                case 'ArrowRight':
                    nextIdx = (activeIdx + 1) % tabs.length;
                    break;
                case 'ArrowLeft':
                    nextIdx = (activeIdx - 1 + tabs.length) % tabs.length;
                    break;
                case 'Home':
                    nextIdx = 0;
                    break;
                case 'End':
                    nextIdx = tabs.length - 1;
                    break;
                case 'Delete':
                case 'Backspace':
                    if (tabs[activeIdx]) {
                        notepadStorage.deleteNote(tabs[activeIdx].dataset.id);
                    }
                    return;
                default:
                    return;
            }
            e.preventDefault();
            tabs[nextIdx]?.click();
            tabs[nextIdx]?.focus();
        });
    }

    // ===== Tab Title Inline Edit =====
    function editTabTitle(tab, note) {
        const titleEl = tab.querySelector('.tab-title');
        const currentTitle = note.title;

        const input = document.createElement('input');
        input.type = 'text';
        input.value = currentTitle;
        input.className = 'tab-title-edit';
        input.style.cssText = `
            background: transparent;
            border: 1px solid var(--accent);
            border-radius: 4px;
            color: var(--text-primary);
            font: inherit;
            font-size: 12px;
            padding: 2px 8px;
            outline: none;
            width: max-content;
            max-width: 180px;
        `;

        titleEl.replaceWith(input);
        input.focus();
        input.select();

        const finish = () => {
            const newTitle = input.value.trim() || 'Untitled';
            notepadStorage.updateNote(note.id, { title: newTitle });
            input.replaceWith(titleEl);
            titleEl.textContent = newTitle;
        };

        input.addEventListener('blur', finish);
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') finish();
            if (e.key === 'Escape') {
                input.value = currentTitle;
                finish();
            }
        });
    }

    // ===== Keyboard Shortcuts =====
    function setupKeyboardShortcuts() {
        document.addEventListener('keydown', (e) => {
            // Ctrl/Cmd + N = New note
            if ((e.ctrlKey || e.metaKey) && e.key === 'n') {
                e.preventDefault();
                notepadStorage.createNote(`Note ${notepadStorage.data.notes.length + 1}`);
                editorEl.focus();
            }

            // Ctrl/Cmd + S = Force save
            if ((e.ctrlKey || e.metaKey) && e.key === 's') {
                e.preventDefault();
                notepadStorage.flush().then(() => setSaveStatus('saved'));
            }

            // Ctrl/Cmd + W = Close current note
            if ((e.ctrlKey || e.metaKey) && e.key === 'w') {
                e.preventDefault();
                const activeId = notepadStorage.data.activeNoteId;
                if (notepadStorage.data.notes.length > 1) {
                    notepadStorage.deleteNote(activeId);
                }
            }

            // Ctrl/Cmd + Tab = Next note
            if ((e.ctrlKey || e.metaKey) && e.key === 'Tab' && !e.shiftKey) {
                e.preventDefault();
                cycleTab(1);
            }

            // Ctrl/Cmd + Shift + Tab = Previous note
            if ((e.ctrlKey || e.metaKey) && e.key === 'Tab' && e.shiftKey) {
                e.preventDefault();
                cycleTab(-1);
            }

            // Ctrl/Cmd + 1-9 = Switch to note by index
            if ((e.ctrlKey || e.metaKey) && /^[1-9]$/.test(e.key)) {
                e.preventDefault();
                const notes = notepadStorage.getAllNotes();
                const idx = parseInt(e.key) - 1;
                if (notes[idx]) notepadStorage.setActiveNote(notes[idx].id);
            }

            // Escape = Minimize
            if (e.key === 'Escape' && !isMinimized) {
                minimize();
            }
        });
    }

    function cycleTab(direction) {
        const notes = notepadStorage.getAllNotes();
        const activeId = notepadStorage.data.activeNoteId;
        const currentIdx = notes.findIndex(n => n.id === activeId);
        const nextIdx = (currentIdx + direction + notes.length) % notes.length;
        notepadStorage.setActiveNote(notes[nextIdx].id);
    }

    // ===== Minimize / Restore =====
    function minimize() {
        isMinimized = true;
        glassCard.style.display = 'none';
        minimizedIndicator.hidden = false;
        minimizedIndicator.style.animation = 'slideIn 200ms ease-out';
    }

    function restore() {
        isMinimized = false;
        glassCard.style.display = 'flex';
        minimizedIndicator.hidden = true;
        editorEl.focus();
    }

    // ===== Drag to Move (for minimized indicator) =====
    function setupDrag() {
        let startX, startY;

        minimizedIndicator.addEventListener('mousedown', (e) => {
            if (e.target === restoreBtn) return;
            isDragging = true;
            startX = e.clientX - minimizedIndicator.offsetLeft;
            startY = e.clientY - minimizedIndicator.offsetTop;
            minimizedIndicator.style.cursor = 'grabbing';
            e.preventDefault();
        });

        document.addEventListener('mousemove', (e) => {
            if (!isDragging) return;
            const x = e.clientX - startX;
            const y = e.clientY - startY;
            const maxX = window.innerWidth - minimizedIndicator.offsetWidth;
            const maxY = window.innerHeight - minimizedIndicator.offsetHeight;
            minimizedIndicator.style.left = `${Math.max(0, Math.min(x, maxX))}px`;
            minimizedIndicator.style.top = `${Math.max(0, Math.min(y, maxY))}px`;
            minimizedIndicator.style.right = 'auto';
            minimizedIndicator.style.bottom = 'auto';
        });

        document.addEventListener('mouseup', () => {
            if (isDragging) {
                isDragging = false;
                minimizedIndicator.style.cursor = 'pointer';
            }
        });
    }

    // ===== Utilities =====
    function escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    // ===== Start =====
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    // Expose for debugging
    window.glassNotepad = {
        storage: notepadStorage,
        minimize,
        restore,
        getActiveNote: () => notepadStorage.getActiveNote()
    };
})();