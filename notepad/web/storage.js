/**
 * Glass Notepad Storage Layer
 * Handles localStorage persistence with autosave, migration, and corruption recovery
 */

const STORAGE_KEY = 'glass-notepad-data';
const STORAGE_VERSION = 1;
const AUTOSAVE_DELAY = 800; // ms

class NotepadStorage {
    constructor() {
        this.data = this.load();
        this.saveTimeout = null;
        this.listeners = new Set();
        this.isSaving = false;
    }

    /**
     * Load data from localStorage with migration & recovery
     */
    load() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY);
            if (!raw) return this.getDefaultData();

            const parsed = JSON.parse(raw);

            // Migration from older versions
            if (!parsed.version || parsed.version < STORAGE_VERSION) {
                return this.migrate(parsed);
            }

            // Validate structure
            if (!this.validate(parsed)) {
                console.warn('[Notepad] Invalid data structure, recovering...');
                return this.recover(parsed);
            }

            return parsed;
        } catch (e) {
            console.error('[Notepad] Load failed, using defaults:', e);
            return this.getDefaultData();
        }
    }

    /**
     * Default data structure
     */
    getDefaultData() {
        const now = Date.now();
        const id = this.generateId();
        return {
            version: STORAGE_VERSION,
            notes: [{
                id,
                title: 'Note 1',
                content: '',
                createdAt: now,
                updatedAt: now,
                isPinned: false
            }],
            activeNoteId: id,
            settings: {
                autoSave: true,
                showCharCount: true,
                fontSize: 14
            }
        };
    }

    /**
     * Validate data structure
     */
    validate(data) {
        return data &&
               Array.isArray(data.notes) &&
               data.notes.length > 0 &&
               data.notes.every(n => n.id && typeof n.title === 'string' && typeof n.content === 'string') &&
               data.activeNoteId &&
               data.notes.some(n => n.id === data.activeNoteId);
    }

    /**
     * Recover from corrupted data
     */
    recover(corrupted) {
        const notes = [];
        let activeId = null;

        if (corrupted.notes && Array.isArray(corrupted.notes)) {
            corrupted.notes.forEach((n, i) => {
                if (n && typeof n === 'object') {
                    const id = n.id || this.generateId();
                    notes.push({
                        id,
                        title: n.title || `Note ${i + 1}`,
                        content: n.content || '',
                        createdAt: n.createdAt || Date.now(),
                        updatedAt: n.updatedAt || Date.now(),
                        isPinned: !!n.isPinned
                    });
                    if (!activeId || n.id === corrupted.activeNoteId) {
                        activeId = id;
                    }
                }
            });
        }

        if (notes.length === 0) {
            return this.getDefaultData();
        }

        return {
            version: STORAGE_VERSION,
            notes,
            activeNoteId: activeId || notes[0].id,
            settings: corrupted.settings || this.getDefaultData().settings
        };
    }

    /**
     * Migrate old data format
     */
    migrate(oldData) {
        // v0 -> v1: add version, settings, timestamps
        const now = Date.now();
        const notes = (oldData.notes || []).map((n, i) => ({
            id: n.id || this.generateId(),
            title: n.title || `Note ${i + 1}`,
            content: n.content || n.text || '',
            createdAt: n.createdAt || now,
            updatedAt: n.updatedAt || now,
            isPinned: !!n.isPinned
        }));

        if (notes.length === 0) {
            notes.push(this.getDefaultData().notes[0]);
        }

        return {
            version: STORAGE_VERSION,
            notes,
            activeNoteId: oldData.activeNoteId || notes[0].id,
            settings: { ...this.getDefaultData().settings, ...oldData.settings }
        };
    }

    /**
     * Save to localStorage
     */
    save() {
        if (this.isSaving) return Promise.resolve();

        this.isSaving = true;
        try {
            this.data.version = STORAGE_VERSION;
            localStorage.setItem(STORAGE_KEY, JSON.stringify(this.data));
            this.notify('save');
        } catch (e) {
            console.error('[Notepad] Save failed:', e);
            this.notify('error', e);
        } finally {
            this.isSaving = false;
        }
        return Promise.resolve();
    }

    /**
     * Debounced autosave
     */
    scheduleSave() {
        if (!this.data.settings.autoSave) return;

        clearTimeout(this.saveTimeout);
        this.saveTimeout = setTimeout(() => this.save(), AUTOSAVE_DELAY);
    }

    /**
     * Force immediate save
     */
    flush() {
        clearTimeout(this.saveTimeout);
        return this.save();
    }

    /**
     * Generate unique ID
     */
    generateId() {
        return `note_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;
    }

    /* ===== Public API ===== */

    getAllNotes() {
        return [...this.data.notes].sort((a, b) => {
            // Pinned first, then by updatedAt desc
            if (a.isPinned !== b.isPinned) return b.isPinned - a.isPinned;
            return b.updatedAt - a.updatedAt;
        });
    }

    getActiveNote() {
        return this.data.notes.find(n => n.id === this.data.activeNoteId) || this.data.notes[0];
    }

    getNote(id) {
        return this.data.notes.find(n => n.id === id);
    }

    createNote(title = 'Untitled') {
        const now = Date.now();
        const id = this.generateId();
        const note = {
            id,
            title,
            content: '',
            createdAt: now,
            updatedAt: now,
            isPinned: false
        };
        this.data.notes.push(note);
        this.data.activeNoteId = id;
        this.scheduleSave();
        this.notify('notesChanged');
        return note;
    }

    updateNote(id, updates) {
        const note = this.data.notes.find(n => n.id === id);
        if (!note) return null;

        const prevTitle = note.title;
        Object.assign(note, updates, { updatedAt: Date.now() });
        this.scheduleSave();

        if (updates.title && updates.title !== prevTitle) {
            this.notify('notesChanged');
        } else {
            this.notify('contentChanged', note);
        }
        return note;
    }

    deleteNote(id) {
        const idx = this.data.notes.findIndex(n => n.id === id);
        if (idx === -1) return false;

        const wasActive = this.data.activeNoteId === id;
        this.data.notes.splice(idx, 1);

        if (wasActive) {
            // Switch to most recent note
            this.data.activeNoteId = this.data.notes.length > 0
                ? this.data.notes[0].id
                : null;
        }

        // Ensure at least one note exists
        if (this.data.notes.length === 0) {
            const newNote = this.createNote();
            this.data.activeNoteId = newNote.id;
        }

        this.scheduleSave();
        this.notify('notesChanged');
        return true;
    }

    setActiveNote(id) {
        if (!this.data.notes.some(n => n.id === id)) return false;
        this.data.activeNoteId = id;
        this.notify('activeChanged', this.getActiveNote());
        return true;
    }

    togglePin(id) {
        const note = this.data.notes.find(n => n.id === id);
        if (!note) return null;
        note.isPinned = !note.isPinned;
        note.updatedAt = Date.now();
        this.scheduleSave();
        this.notify('notesChanged');
        return note;
    }

    updateSettings(settings) {
        this.data.settings = { ...this.data.settings, ...settings };
        this.save();
        this.notify('settingsChanged', this.data.settings);
    }

    getSettings() {
        return { ...this.data.settings };
    }

    /* ===== Event System ===== */

    subscribe(fn) {
        this.listeners.add(fn);
        return () => this.listeners.delete(fn);
    }

    notify(event, payload) {
        this.listeners.forEach(fn => {
            try { fn(event, payload); } catch (e) { console.error('[Notepad] Listener error:', e); }
        });
    }

    /* ===== Export/Import ===== */

    exportJSON() {
        return JSON.stringify(this.data, null, 2);
    }

    importJSON(json) {
        try {
            const parsed = JSON.parse(json);
            if (this.validate(parsed)) {
                this.data = parsed;
                this.save();
                this.notify('notesChanged');
                return true;
            }
            return false;
        } catch {
            return false;
        }
    }

    clearAll() {
        this.data = this.getDefaultData();
        this.save();
        this.notify('notesChanged');
    }
}

// Singleton instance
window.notepadStorage = new NotepadStorage();