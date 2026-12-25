/* Standards-compliant browser auto-locale initialization + 10-language nav switcher + WAI-ARIA helpers */
(function (globalScope) {
  'use strict';

  var STORAGE_KEY = 'roshi_one_legal_site_lang';
  var SUPPORTED_LOCALES = ['en', 'es', 'fr', 'de', 'pt', 'ar', 'zh', 'ja', 'hi', 'vi'];
  var LOCALE_LABELS = {
    en: 'English',
    es: 'Español',
    fr: 'Français',
    de: 'Deutsch',
    pt: 'Português',
    ar: 'العربية',
    zh: '中文',
    ja: '日本語',
    hi: 'हिन्दी',
    vi: 'Tiếng Việt'
  };

  var STRINGS = {
    en: {
      lang_label: 'Language',
      skip_to_content: 'Skip to main content',
      nav_overview: 'Overview',
      nav_filing: 'Filing & Service',
      nav_monitoring: 'Clerk Monitoring',
      nav_tools: 'MCP Tools',
      nav_cli: 'CLI & Hosts',
      nav_security: 'Vault & Safety',
      lang_switched: 'Language set to'
    },
    es: {
      lang_label: 'Idioma',
      skip_to_content: 'Saltar al contenido principal',
      nav_overview: 'Resumen',
      nav_filing: 'Presentación y Notificación',
      nav_monitoring: 'Monitoreo del Secretario',
      nav_tools: 'Herramientas MCP',
      nav_cli: 'CLI y Hosts',
      nav_security: 'Bóveda y Seguridad',
      lang_switched: 'Idioma cambiado a'
    },
    fr: {
      lang_label: 'Langue',
      skip_to_content: 'Aller au contenu principal',
      nav_overview: 'Aperçu',
      nav_filing: 'Dépôt et Signification',
      nav_monitoring: 'Suivi du Greffe',
      nav_tools: 'Outils MCP',
      nav_cli: 'CLI et Hôtes',
      nav_security: 'Coffre et Sécurité',
      lang_switched: 'Langue définie sur'
    },
    de: {
      lang_label: 'Sprache',
      skip_to_content: 'Zum Hauptinhalt springen',
      nav_overview: 'Übersicht',
      nav_filing: 'Einreichung & Zustellung',
      nav_monitoring: 'Gerichtsüberwachung',
      nav_tools: 'MCP-Werkzeuge',
      nav_cli: 'CLI & Hosts',
      nav_security: 'Tresor & Sicherheit',
      lang_switched: 'Sprache eingestellt auf'
    },
    pt: {
      lang_label: 'Idioma',
      skip_to_content: 'Ir para o conteúdo principal',
      nav_overview: 'Visão Geral',
      nav_filing: 'Protocolo e Citação',
      nav_monitoring: 'Monitoramento Cartorário',
      nav_tools: 'Ferramentas MCP',
      nav_cli: 'CLI e Hosts',
      nav_security: 'Cofre e Segurança',
      lang_switched: 'Idioma definido para'
    },
    ar: {
      lang_label: 'اللغة',
      skip_to_content: 'التخطي إلى المحتوى الرئيسي',
      nav_overview: 'نظرة عامة',
      nav_filing: 'التقديم والتبليغ',
      nav_monitoring: 'مراقبة قلم المحكمة',
      nav_tools: 'أدوات MCP',
      nav_cli: 'سطر الأوامر والمضيفات',
      nav_security: 'الخزنة والأمان',
      lang_switched: 'تم تعيين اللغة إلى'
    },
    zh: {
      lang_label: '语言',
      skip_to_content: '跳至主要内容',
      nav_overview: '概览',
      nav_filing: '提交与送达',
      nav_monitoring: '书记员监控',
      nav_tools: 'MCP 工具',
      nav_cli: 'CLI 与宿主',
      nav_security: '保险库与安全',
      lang_switched: '语言已切换为'
    },
    ja: {
      lang_label: '言語',
      skip_to_content: 'メインコンテンツへ移動',
      nav_overview: '概要',
      nav_filing: '提出と送達',
      nav_monitoring: '書記官監視',
      nav_tools: 'MCP ツール',
      nav_cli: 'CLI とホスト',
      nav_security: '保管庫と安全',
      lang_switched: '言語を変更しました：'
    },
    hi: {
      lang_label: 'भाषा',
      skip_to_content: 'मुख्य सामग्री पर जाएं',
      nav_overview: 'अवलोकन',
      nav_filing: 'दाखिल और तामील',
      nav_monitoring: 'क्लर्क निगरानी',
      nav_tools: 'MCP उपकरण',
      nav_cli: 'CLI और होस्ट',
      nav_security: 'वॉल्ट और सुरक्षा',
      lang_switched: 'भाषा चुनी गई:'
    },
    vi: {
      lang_label: 'Ngôn ngữ',
      skip_to_content: 'Chuyển tới nội dung chính',
      nav_overview: 'Tổng quan',
      nav_filing: 'Nộp & Tống đạt',
      nav_monitoring: 'Giám sát Thư ký',
      nav_tools: 'Công cụ MCP',
      nav_cli: 'CLI & Máy chủ',
      nav_security: 'Kho & An toàn',
      lang_switched: 'Đã chọn ngôn ngữ:'
    }
  };

  function normalizeLocale(tag) {
    if (!tag) return '';
    var cleaned = String(tag).trim().replace(/_/g, '-');
    if (!cleaned) return '';
    try {
      if (typeof Intl !== 'undefined' && typeof Intl.Locale === 'function') {
        var loc = new Intl.Locale(cleaned);
        var base = String(loc.language || '').toLowerCase();
        if (SUPPORTED_LOCALES.indexOf(base) >= 0) return base;
      }
    } catch (_) {}
    var primary = cleaned.toLowerCase().split('-')[0];
    return SUPPORTED_LOCALES.indexOf(primary) >= 0 ? primary : '';
  }

  function detectBrowserLanguages(nav) {
    if (nav) {
      if (Array.isArray(nav.languages) && nav.languages.length) return nav.languages.slice();
      if (nav.language) return [nav.language];
      return [];
    }
    if (typeof navigator !== 'undefined') {
      if (Array.isArray(navigator.languages) && navigator.languages.length) return navigator.languages.slice();
      if (navigator.language) return [navigator.language];
    }
    return [];
  }

  function resolveInitialLocale(opts) {
    var o = opts || {};
    var params = new URLSearchParams(o.search || '');
    var q = normalizeLocale(params.get('lang'));
    if (q) return q;
    var stored = normalizeLocale(o.storageLang);
    if (stored) return stored;
    var langs = Array.isArray(o.navigatorLanguages) ? o.navigatorLanguages : [];
    for (var i = 0; i < langs.length; i++) {
      var cand = normalizeLocale(langs[i]);
      if (cand) return cand;
    }
    return 'en';
  }

  function applyLocale(lang, announceEl, selectEl) {
    var active = SUPPORTED_LOCALES.indexOf(lang) >= 0 ? lang : 'en';
    var dict = STRINGS[active] || STRINGS.en;
    var docEl = document.documentElement;
    if (docEl) {
      docEl.lang = active;
      docEl.dir = active === 'ar' ? 'rtl' : 'ltr';
    }
    var nodes = document.querySelectorAll('[data-i18n]');
    for (var i = 0; i < nodes.length; i++) {
      var k = nodes[i].getAttribute('data-i18n');
      if (k && Object.prototype.hasOwnProperty.call(dict, k)) {
        nodes[i].textContent = dict[k];
      }
    }
    if (selectEl) {
      selectEl.value = active;
      selectEl.setAttribute('aria-label', dict.lang_label || 'Language');
    }
    if (announceEl) {
      announceEl.textContent = (dict.lang_switched || 'Language set to') + ' ' + (LOCALE_LABELS[active] || active);
    }
    return active;
  }

  function initSiteAccessibilityAndLocale() {
    if (typeof document === 'undefined' || !document.documentElement) return;
    var nav = document.querySelector('.site-nav');
    var live = document.getElementById('site-live-status');
    if (!live && document.body) {
      live = document.createElement('div');
      live.id = 'site-live-status';
      live.className = 'sr-only';
      live.setAttribute('aria-live', 'polite');
      live.setAttribute('aria-atomic', 'true');
      document.body.appendChild(live);
    }

    var sel = document.getElementById('site-lang-select');
    if (!sel && nav) {
      sel = document.createElement('select');
      sel.id = 'site-lang-select';
      sel.className = 'site-lang-select';
      sel.setAttribute('aria-label', 'Language');
      for (var i = 0; i < SUPPORTED_LOCALES.length; i++) {
        var code = SUPPORTED_LOCALES[i];
        var opt = document.createElement('option');
        opt.value = code;
        opt.textContent = LOCALE_LABELS[code] || code;
        sel.appendChild(opt);
      }
      nav.appendChild(sel);
    }

    var storageLang = '';
    try {
      storageLang = globalScope.localStorage ? globalScope.localStorage.getItem(STORAGE_KEY) : '';
    } catch (_) {}

    var initial = resolveInitialLocale({
      search: (globalScope.location && globalScope.location.search) || '',
      storageLang: storageLang,
      navigatorLanguages: detectBrowserLanguages(globalScope.navigator)
    });
    applyLocale(initial, null, sel);

    if (sel) {
      sel.addEventListener('change', function () {
        var chosen = normalizeLocale(sel.value) || 'en';
        try {
          if (globalScope.localStorage) globalScope.localStorage.setItem(STORAGE_KEY, chosen);
        } catch (_) {}
        applyLocale(chosen, live, sel);
      });
    }
  }

  globalScope.RoshiOneLegalSiteI18n = {
    SUPPORTED_LOCALES: SUPPORTED_LOCALES,
    LOCALE_LABELS: LOCALE_LABELS,
    normalizeLocale: normalizeLocale,
    detectBrowserLanguages: detectBrowserLanguages,
    resolveInitialLocale: resolveInitialLocale,
    applyLocale: applyLocale
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', initSiteAccessibilityAndLocale);
    } else {
      initSiteAccessibilityAndLocale();
    }
  }
})(typeof globalThis !== 'undefined' ? globalThis : window);
