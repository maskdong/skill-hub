/* Shared Cross-Page State & Dual-Module Navigation Shell for SkillHub v2 */
(function () {
  const STORAGE_KEY = 'skillhub_wizard_draft_v2';
  const THEME_KEY = 'skillhub_theme';

  const INIT_STEPS = [
    { step: 1, title: '扫描目录', href: '/scan.html' },
    { step: 2, title: '选择存放位置', href: '/config.html' },
    { step: 3, title: '选择要导入的 Skill', href: '/organize.html' },
    { step: 4, title: '确认并生效', href: '/apply.html' }
  ];

  const savedTheme = localStorage.getItem(THEME_KEY);
  if (savedTheme === 'light' || savedTheme === 'dark') {
    document.documentElement.setAttribute('data-theme', savedTheme);
  }

  function toggleTheme() {
    const root = document.documentElement;
    const cur = root.getAttribute('data-theme');
    const isDark = cur === 'dark' || (!cur && window.matchMedia('(prefers-color-scheme: dark)').matches);
    const next = isDark ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem(THEME_KEY, next);
  }

  function escapeHtml(s) {
    return String(s || '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  function showToast(msg) {
    let el = document.getElementById('sh-toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'sh-toast';
      el.className = 'toast';
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(window.__shToastTimer);
    window.__shToastTimer = setTimeout(() => el.classList.remove('show'), 2300);
  }

  /**
   * Render top global module bar + optional 4-step sub-bar when inside "技能库初始化"
   * Accepts either step number (1..4) or { module: 'portal'|'vault'|'init', step?: 1..4 }
   */
  function renderNav(arg) {
    const el = document.getElementById('top-nav');
    if (!el) return;

    let mod = 'portal';
    let activeStep = null;
    if (typeof arg === 'number') {
      mod = 'init';
      activeStep = arg;
    } else if (arg && typeof arg === 'object') {
      mod = arg.module || 'portal';
      activeStep = arg.step || null;
    }

    const modules = [
      { id: 'portal', label: '首页', href: '/index.html' },
      { id: 'vault', label: '我的技能库', href: '/vault.html' },
      { id: 'init', label: '技能库初始化', href: '/scan.html' }
    ];

    const modButtons = modules.map(m => {
      const on = m.id === mod;
      return `
        <a href="${m.href}" style="
          padding:6px 15px;border-radius:999px;font-size:12.5px;transition:all 0.15s ease;
          ${on
            ? 'background:var(--card);color:var(--fg);font-weight:600;box-shadow:0 1px 4px rgba(0,0,0,0.08);'
            : 'color:var(--muted);'}
        ">${m.label}</a>
      `;
    }).join('');

    let subBar = '';
    if (mod === 'init' && activeStep) {
      const pills = INIT_STEPS.map((s, idx) => {
        const cls = s.step === activeStep ? 'step-pill active' : (s.step < activeStep ? 'step-pill done' : 'step-pill');
        const num = s.step < activeStep ? '✓' : s.step;
        return `
          ${idx > 0 ? '<span class="step-sep">/</span>' : ''}
          <a href="${s.href}" class="${cls}">
            <span class="mono">${num}</span>
            <span>${s.title}</span>
          </a>
        `;
      }).join('');
      subBar = `
        <div style="width:100%;padding-top:14px;margin-top:4px;border-top:1px solid var(--border);display:flex;align-items:center;justify-content:center">
          <div class="step-nav">${pills}</div>
        </div>
      `;
    }

    el.innerHTML = `
      <a href="/index.html" class="brand-link">
        <span class="brand-mark">S</span>
        <span>SkillHub</span>
      </a>
      <div style="display:inline-flex;align-items:center;gap:2px;padding:4px;border-radius:999px;background:var(--subtle)">
        ${modButtons}
      </div>
      <button class="icon-btn" id="btn-theme" title="切换浅色 / 深色主题">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>
        </svg>
      </button>
      ${subBar}
    `;
    document.getElementById('btn-theme').addEventListener('click', toggleTheme);
  }

  function readDraft() {
    try {
      const raw = sessionStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  function saveDraft(draft) {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(draft));
  }

  function clearDraft() {
    sessionStorage.removeItem(STORAGE_KEY);
  }

  async function loadOrScan(opts = {}) {
    const force = !!opts.force;
    let draft = readDraft();
    const targetVault = opts.vault || (draft && draft.vault) || '';

    if (!force && draft && Array.isArray(draft.items) && (!opts.vault || opts.vault === draft.vault)) {
      return draft;
    }

    const url = targetVault ? '/api/scan?vault=' + encodeURIComponent(targetVault) : '/api/scan';
    const res = await fetch(url);
    const data = await res.json();

    const defaults = (draft && draft.defaults) || {};
    data.harnesses.forEach(h => {
      if (typeof defaults[h.id] !== 'boolean') {
        defaults[h.id] = !!h.defaultOn;
      }
      if (h.isVaultHost) {
        defaults[h.id] = true;
      }
    });

    const prevMap = {};
    if (draft && !opts.resetChoices && Array.isArray(draft.items)) {
      draft.items.forEach(it => { prevMap[it.slug] = it; });
    }

    const items = data.items.map(it => {
      const prev = prevMap[it.slug];
      const targets = {};
      data.harnesses.forEach(h => {
        if (h.isVaultHost) {
          targets[h.id] = true;
        } else if (prev && prev.targets && typeof prev.targets[h.id] === 'boolean') {
          targets[h.id] = prev.targets[h.id];
        } else if (it.inVault) {
          targets[h.id] = it.linkedIn.includes(h.id);
        } else {
          targets[h.id] = !!defaults[h.id] || it.foundIn.includes(h.id);
        }
      });

      const validSources = (it.versions || []).map(v => v.src);
      const chosen = (prev && validSources.includes(prev.chosen)) ? prev.chosen : it.chosen;

      return {
        ...it,
        managed: prev ? prev.managed : it.managed,
        chosen,
        targets
      };
    });

    const presetPaths = ['~/.agents/skills', '~/.gemini/config/skills'];
    const presetMode = presetPaths.includes(data.vault) ? data.vault : 'custom';
    const customVault = presetMode === 'custom' ? data.vault : ((draft && draft.customVault) || '~/personal_code/my-skills');

    const nextDraft = {
      vault: data.vault,
      presetMode,
      customVault,
      harnesses: data.harnesses,
      defaults,
      items,
      summary: data.summary || {}
    };
    saveDraft(nextDraft);
    return nextDraft;
  }

  function catLabel(cat) {
    if (cat === 'custom') return '自建业务';
    if (cat === 'internal') return '内部平台';
    return '社区开源';
  }

  window.SkillHub = {
    renderNav,
    loadOrScan,
    readDraft,
    saveDraft,
    clearDraft,
    escapeHtml,
    showToast,
    catLabel
  };
})();
