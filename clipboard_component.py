"""Streamlit v2 bidirectional component for clipboard screenshot & content pasting."""

from __future__ import annotations

from typing import Any

import streamlit as st

_CLIPBOARD_HTML = """
<div class="paste-zone" id="paste-zone" tabindex="0" role="region" aria-label="Clipboard paste area">
  <div class="paste-main">
    <div class="paste-icon" aria-hidden="true">📋</div>
    <div class="paste-copy">
      <div class="paste-title">
        Paste a screenshot or clipboard content
        <span class="kbd-hint" id="kbd-hint">Ctrl+V</span>
      </div>
      <div class="paste-subtitle" id="paste-status">
        Take a screenshot, switch back here, and press Ctrl+V (or Cmd+V) anywhere on the page — or drop an image here.
      </div>
    </div>
  </div>
  <button type="button" class="paste-btn" id="paste-btn">
    Paste from Clipboard
  </button>
</div>
"""

_CLIPBOARD_CSS = """
.paste-zone {
  box-sizing: border-box;
  width: 100%;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.85rem;
  padding: 1rem 1.15rem;
  border: 2px dashed var(--st-border-color, rgba(128, 128, 128, 0.45));
  border-radius: 0.75rem;
  background: var(--st-secondary-background-color, rgba(128, 128, 128, 0.08));
  color: var(--st-text-color, inherit);
  font-family: var(--st-font, sans-serif);
  transition: border-color 140ms ease, background-color 140ms ease, transform 140ms ease;
  outline: none;
}

.paste-zone:hover,
.paste-zone:focus-visible,
.paste-zone.is-dragover {
  border-color: var(--st-primary-color, #ff4b4b);
  background: color-mix(in srgb, var(--st-primary-color, #ff4b4b) 7%, transparent);
}

.paste-zone.is-busy {
  opacity: 0.8;
}

.paste-main {
  display: flex;
  align-items: center;
  gap: 0.85rem;
  min-width: 220px;
  flex: 1 1 280px;
}

.paste-icon {
  font-size: 1.65rem;
  line-height: 1;
  flex-shrink: 0;
}

.paste-copy {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.paste-title {
  font-size: 0.96rem;
  font-weight: 600;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
}

.kbd-hint {
  font-size: 0.75rem;
  font-weight: 600;
  padding: 0.1rem 0.45rem;
  border-radius: 0.35rem;
  border: 1px solid var(--st-border-color, rgba(128, 128, 128, 0.4));
  background: var(--st-background-color, rgba(255, 255, 255, 0.08));
}

.paste-subtitle {
  font-size: 0.82rem;
  opacity: 0.82;
  line-height: 1.35;
}

.paste-subtitle.is-error {
  color: var(--st-primary-color, #ff4b4b);
  opacity: 1;
}

.paste-btn {
  appearance: none;
  border: 1px solid var(--st-primary-color, #ff4b4b);
  background: var(--st-primary-color, #ff4b4b);
  color: #ffffff;
  font-family: inherit;
  font-size: 0.85rem;
  font-weight: 600;
  padding: 0.5rem 0.9rem;
  border-radius: 0.5rem;
  cursor: pointer;
  white-space: nowrap;
  transition: filter 120ms ease, transform 120ms ease;
}

.paste-btn:hover {
  filter: brightness(1.08);
}

.paste-btn:active {
  transform: scale(0.98);
}
"""

_CLIPBOARD_JS = """
export default function(component) {
  const { data, setTriggerValue, parentElement } = component;
  const zone = parentElement.querySelector('#paste-zone');
  const statusEl = parentElement.querySelector('#paste-status');
  const btn = parentElement.querySelector('#paste-btn');
  const kbdHint = parentElement.querySelector('#kbd-hint');

  const isMac = typeof navigator !== 'undefined' && /Mac|iPod|iPhone|iPad/i.test(navigator.platform || '');
  if (kbdHint) {
    kbdHint.textContent = isMac ? '⌘V' : 'Ctrl+V';
  }

  const defaultHint = data && data.hint
    ? data.hint
    : `Take a screenshot, switch here, and press ${isMac ? 'Cmd+V' : 'Ctrl+V'} anywhere — or drop an image here.`;

  const setStatus = (msg, isError = false) => {
    if (!statusEl) return;
    statusEl.textContent = msg;
    statusEl.classList.toggle('is-error', isError);
  };

  setStatus(defaultHint, false);

  const sendImageBlob = (blob, fallbackName = 'screenshot.png') => {
    if (!blob) return;
    zone?.classList.add('is-busy');
    setStatus('Reading pasted image...');
    const reader = new FileReader();
    reader.onload = () => {
      zone?.classList.remove('is-busy');
      const name = (blob.name && typeof blob.name === 'string') ? blob.name : fallbackName;
      setStatus(`Captured ${name}`);
      setTriggerValue('pasted', {
        kind: 'image',
        mime: blob.type || 'image/png',
        name,
        size: blob.size || 0,
        dataUrl: reader.result,
        ts: Date.now(),
      });
    };
    reader.onerror = () => {
      zone?.classList.remove('is-busy');
      setStatus('Failed to read image from clipboard.', true);
    };
    reader.readAsDataURL(blob);
  };

  const isEditableTarget = (el) => {
    if (!el) return false;
    const tag = (el.tagName || '').toUpperCase();
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || Boolean(el.isContentEditable);
  };

  const onWindowPaste = (e) => {
    // Allow normal pasting inside text inputs (e.g., URL box or editable markdown).
    const active = document.activeElement;
    if (isEditableTarget(e.target) || isEditableTarget(active)) {
      return;
    }

    const dt = e.clipboardData;
    if (!dt) return;

    // Prefer image items/files first (screenshots & copied images).
    if (dt.items) {
      for (const item of dt.items) {
        if (item.type && item.type.startsWith('image/')) {
          const blob = item.getAsFile();
          if (blob) {
            e.preventDefault();
            sendImageBlob(blob, 'screenshot.png');
            return;
          }
        }
      }
    }

    if (dt.files && dt.files.length > 0) {
      for (const file of dt.files) {
        if (file.type && file.type.startsWith('image/')) {
          e.preventDefault();
          sendImageBlob(file, file.name || 'screenshot.png');
          return;
        }
      }
    }

    const html = dt.getData('text/html');
    if (html && html.trim()) {
      e.preventDefault();
      setStatus('Captured clipboard HTML snippet');
      setTriggerValue('pasted', {
        kind: 'html',
        mime: 'text/html',
        text: html,
        ts: Date.now(),
      });
      return;
    }

    const text = dt.getData('text/plain');
    if (text && text.trim()) {
      e.preventDefault();
      setStatus('Captured clipboard text');
      setTriggerValue('pasted', {
        kind: 'text',
        mime: 'text/plain',
        text,
        ts: Date.now(),
      });
    }
  };

  const onButtonClick = async () => {
    if (!navigator.clipboard || !navigator.clipboard.read) {
      setStatus(`Direct clipboard button isn't available in this browser — press ${isMac ? 'Cmd+V' : 'Ctrl+V'} anywhere instead.`, true);
      zone?.focus();
      return;
    }

    try {
      zone?.classList.add('is-busy');
      setStatus('Reading clipboard...');
      const items = await navigator.clipboard.read();
      for (const item of items) {
        const imageType = item.types.find((t) => t.startsWith('image/'));
        if (imageType) {
          const blob = await item.getType(imageType);
          sendImageBlob(blob, 'screenshot.png');
          return;
        }
      }
      for (const item of items) {
        if (item.types.includes('text/html')) {
          const blob = await item.getType('text/html');
          const html = await blob.text();
          zone?.classList.remove('is-busy');
          if (html.trim()) {
            setStatus('Captured clipboard HTML snippet');
            setTriggerValue('pasted', {
              kind: 'html',
              mime: 'text/html',
              text: html,
              ts: Date.now(),
            });
            return;
          }
        }
        if (item.types.includes('text/plain')) {
          const blob = await item.getType('text/plain');
          const text = await blob.text();
          zone?.classList.remove('is-busy');
          if (text.trim()) {
            setStatus('Captured clipboard text');
            setTriggerValue('pasted', {
              kind: 'text',
              mime: 'text/plain',
              text,
              ts: Date.now(),
            });
            return;
          }
        }
      }
      zone?.classList.remove('is-busy');
      setStatus('Clipboard is empty or has no supported image/text.', true);
    } catch (err) {
      zone?.classList.remove('is-busy');
      setStatus(`Clipboard access blocked — press ${isMac ? 'Cmd+V' : 'Ctrl+V'} anywhere on the page instead.`, true);
    }
  };

  const onDragOver = (e) => {
    e.preventDefault();
    zone?.classList.add('is-dragover');
  };

  const onDragLeave = () => {
    zone?.classList.remove('is-dragover');
  };

  const onDrop = (e) => {
    e.preventDefault();
    zone?.classList.remove('is-dragover');
    const files = e.dataTransfer?.files;
    if (!files || files.length === 0) return;
    const imageFile = Array.from(files).find((f) => f.type && f.type.startsWith('image/'));
    if (imageFile) {
      sendImageBlob(imageFile, imageFile.name || 'dropped-image.png');
    } else {
      setStatus('Drop an image here, or use the file uploader below for documents.', true);
    }
  };

  window.addEventListener('paste', onWindowPaste);
  if (btn) btn.onclick = onButtonClick;
  if (zone) {
    zone.addEventListener('dragover', onDragOver);
    zone.addEventListener('dragleave', onDragLeave);
    zone.addEventListener('drop', onDrop);
  }

  return () => {
    window.removeEventListener('paste', onWindowPaste);
    if (btn) btn.onclick = null;
    if (zone) {
      zone.removeEventListener('dragover', onDragOver);
      zone.removeEventListener('dragleave', onDragLeave);
      zone.removeEventListener('drop', onDrop);
    }
  };
}
"""

_COMPONENT_NAME = "clipboard_paste_zone"
_clipboard_component = None


def _register_clipboard_component():
    return st.components.v2.component(
        _COMPONENT_NAME,
        html=_CLIPBOARD_HTML,
        css=_CLIPBOARD_CSS,
        js=_CLIPBOARD_JS,
    )


def clipboard_paste_zone(*, key: str = "clipboard_paste", hint: str | None = None) -> dict[str, Any] | None:
    """Render the clipboard paste zone and return any newly pasted payload."""
    global _clipboard_component
    data = {"hint": hint} if hint else None

    if _clipboard_component is None:
        _clipboard_component = _register_clipboard_component()

    try:
        result = _clipboard_component(
            key=key,
            data=data,
            on_pasted_change=lambda: None,
        )
    except ValueError as exc:
        if "is not registered" not in str(exc):
            raise
        # Re-register when a fresh Streamlit runtime/AppTest creates a new registry.
        _clipboard_component = _register_clipboard_component()
        result = _clipboard_component(
            key=key,
            data=data,
            on_pasted_change=lambda: None,
        )
    return result.get("pasted")
