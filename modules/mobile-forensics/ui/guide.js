'use strict';
(() => {
  const platforms = ['android', 'ios', 'harmony-next'];
  window.initCaptureGuide = (root, platform = 'android') => {
    const select = value => {
      if (!platforms.includes(value)) value = 'android';
      root.querySelectorAll('[data-guide-platform]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.guidePlatform === value)));
      root.querySelectorAll('[data-guide-section]').forEach(s => s.hidden = s.dataset.guideSection !== value);
    };
    root.querySelectorAll('[data-guide-platform]').forEach(b => b.onclick = () => select(b.dataset.guidePlatform));
    select(platform);
  };
  const standalone = document.querySelector('.guide-standalone #captureGuideContent');
  if (standalone) window.initCaptureGuide(standalone, location.hash.slice(1));
})();
