// Skill Forge page script (injected by scripts/forge_record.py).
// Describes the element acted on; NEVER reads the value of a text field.
(() => {
  if (window.__kuralRec) return; window.__kuralRec = true;
  const IMPLICIT = {BUTTON:'button', A:'link', SELECT:'combobox', TEXTAREA:'textbox',
                    H1:'heading', H2:'heading', H3:'heading', OUTPUT:'status',
                    TD:'cell', TH:'columnheader', DD:'definition', P:'paragraph'};
  const roleOf = el => {
    const r = el.getAttribute('role'); if (r) return r;
    if (el.tagName === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox' || t === 'radio') return t;
      if (t === 'submit' || t === 'button') return 'button';
      return 'textbox';
    }
    return IMPLICIT[el.tagName] || null;
  };
  const clean = s => (s || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const labelOf = el => {
    if (el.labels && el.labels.length) {
      // Label text without the control's own text.
      const l = el.labels[0].cloneNode(true);
      l.querySelectorAll('input,select,textarea').forEach(n => n.remove());
      return clean(l.textContent);
    }
    return clean(el.getAttribute('aria-label'));
  };
  const nameOf = el => {
    const a = el.getAttribute('aria-label'); if (a) return clean(a);
    const by = el.getAttribute('aria-labelledby');
    if (by) return clean(by.split(/\s+/).map(i => (document.getElementById(i)||{}).textContent||'').join(' '));
    const lab = labelOf(el); if (lab) return lab;
    if (el.tagName === 'INPUT' && (el.type === 'submit' || el.type === 'button')) return clean(el.value);
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') return '';
    return clean(el.textContent);
  };
  const describe = el => {
    const role = roleOf(el), name = nameOf(el);
    const same = [...document.querySelectorAll('*')].filter(o => roleOf(o) === role && nameOf(o) === name).length;
    return {role, name, label: labelOf(el), placeholder: clean(el.getAttribute('placeholder')),
            password: el.tagName === 'INPUT' && el.type === 'password', unique: same === 1};
  };
  const send = (kind, el) => window.__kuralCapture(kind, describe(el));
  document.addEventListener('change', e => {
    const el = e.target;
    if (!(el instanceof HTMLElement)) return;
    if (el.tagName === 'SELECT') send('select', el);
    else if (el.tagName === 'INPUT' && (el.type === 'checkbox' || el.type === 'radio')) send('check', el);
    else if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') send('fill', el);
  }, true);
  document.addEventListener('click', e => {
    const t = e.target instanceof Element ? e.target : null; if (!t) return;
    if (e.altKey) { e.preventDefault(); e.stopPropagation();
      send('extract', t.closest('[role],[aria-label]') || t); return; }
    const c = t.closest('button,a,[role=button],[role=link],input[type=submit],input[type=button]');
    if (c) send('click', c);
  }, true);
})();
