'use strict';
(() => {
  const dialog = document.getElementById('captureHelp');
  const body = document.getElementById('captureHelpBody');
  let content = null, loading = null, opener = null;
  async function show(button) {
    opener = button;
    const platform = button.dataset.captureHelp === 'current' ? document.getElementById('sourcePlatform').value : button.dataset.captureHelp;
    if (!dialog.open) dialog.showModal();
    if (!content) {
      body.textContent = '正在打开离线教程…';
      try {
        loading ||= fetch('guide.html').then(async response => {
          if (!response.ok) throw Error('missing guide');
          const parsed = new DOMParser().parseFromString(await response.text(), 'text/html');
          const main = parsed.getElementById('captureGuideContent');
          if (!main) throw Error('invalid guide');
          content = document.importNode(main, true);
          // The desktop host intentionally blocks external navigation. Expose reference URLs as selectable text instead.
          content.querySelectorAll('a[href^="https://"]').forEach(link => {
            link.onclick = e => {
              e.preventDefault();
              let input = link.closest('.guide-ref').querySelector('input');
              if (!input) {
                input = document.createElement('input'); input.readOnly = true;
                input.setAttribute('aria-label', '官方参考地址，复制后在外部浏览器打开');
                link.closest('.guide-ref').append(input);
              }
              input.value = link.href; input.focus(); input.select();
            };
          });
        });
        await loading;
        body.replaceChildren(content);
      } catch {
        loading = null;
        body.textContent = '教程文件未能加载。请确认已完整解压发行包；也可打开 EXE 旁的“手机采集教程.html”。';
        return;
      }
    }
    window.initCaptureGuide(content, platform);
    body.scrollTop = 0;
    if (button.dataset.captureHelp === 'workflow') {
      const workflow = content.querySelector('#guideWorkflow');
      workflow.open = true;
      workflow.scrollIntoView({block:'start'});
    }
  }
  document.querySelectorAll('[data-capture-help]').forEach(button => button.onclick = () => show(button));
  document.getElementById('captureHelpClose').onclick = () => dialog.close();
  dialog.addEventListener('close', () => opener?.focus());
})();
