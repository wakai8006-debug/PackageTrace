'use strict';
// scrcpy 4.1 has session/config/key flags in bits 63/62/61 respectively.
(function () {
  const el = id => document.getElementById(id);
  const canvas = el('mirrorCanvas'), context = canvas.getContext('2d', {alpha: false});
  const displaySize = el('mirrorDisplaySize'), displayPanel = el('mirrorPanel');
  try {
    const saved = localStorage.getItem('mobile.mirror.displaySize');
    if (['standard', 'large', 'extra'].includes(saved)) displaySize.value = saved;
  } catch (_) {}
  displayPanel.dataset.displaySize = displaySize.value;
  displaySize.onchange = () => {
    displayPanel.dataset.displaySize = displaySize.value;
    try { localStorage.setItem('mobile.mirror.displaySize', displaySize.value); } catch (_) {}
    fitExpanded();
  };
  let session = null, aborter = null, decoder = null, generation = 0, pending = false;
  let rendered = false, usable = false, sps = null, codec = '', waitingKey = true;
  let streamWidth = 0, streamHeight = 0, pointer = null, move = null, moveTimer = null;
  let commands = [], sending = false, statusPolling = false, frames = 0, lastError = '';
  let previewHidden = false;
  const keyMap = {Enter: 'enter', Backspace: 'backspace', Delete: 'delete', Tab: 'tab', Escape: 'back',
    ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down'};

  function active() { return session && ['connecting', 'live'].includes(session.state); }
  function paintState() {
    const live = session?.state === 'live';
    const caps=session?.capabilities||window.mobileCapabilities?.()||{control:true,displayPower:true};
    usable = !!(live && rendered && caps.control && !session.readOnly && !session.controlBlocked);
    el('mirrorState').textContent = session ? ({connecting: '连接中', live: previewHidden ? '后台采集中' : rendered ? '实时' : '等待画面', error: '连接中断', stopped: '已断开'}[session.state] || session.state) : '未投屏';
    el('mirrorState').classList.toggle('is-live', !!(live && rendered));
    el('mirrorStart').disabled = pending || (!!active() && !previewHidden);
    el('mirrorStart').textContent = active() && previewHidden ? '恢复预览' : '开始投屏';
    el('mirrorStop').textContent = session?.captureActive ? '关闭预览' : '断开';
    el('mirrorStop').classList.toggle('hidden', !active() || previewHidden);
    el('mirrorStop').disabled = pending;
    el('mirrorQuality').disabled = pending || !!active() || !caps.control;
    el('mirrorControl').disabled=!caps.control;
    el('mirrorHint').textContent=caps.scrollControl?'翻页专用控制已连接，在“自动翻页采集”中试翻并开始；画面点按与系统按键尚不提供。':caps.control?'熄屏采集请使用“手机熄屏”；自动翻页时暂停手动控制。':'外部投屏为只读采集。请在手机或原投屏软件中操作，保持原窗口打开；熄屏可能导致投屏中断。';
    el('device').disabled = pending || !!active() || !!window.activeCaptureDevice || !!window.activeChatDevice;
    el('mirrorCanvas').classList.toggle('can-control', usable);
    document.querySelectorAll('[data-phone-key], #mirrorRotate, #mirrorSend, #mirrorScreenOff, #mirrorScreenOn').forEach(b => b.disabled = !usable);
    el('sourceToggle').disabled=pending||!!active()||!!window.activeCaptureDevice||!!window.activeChatDevice;
    window.activeMirrorDevice = active() ? session.serial : '';
    if (active()) el('mirrorControl').checked = !!caps.control && !session.readOnly;
    const detail = previewHidden && active() ? '预览已关闭 · 电脑采集仍在运行'
      : !active() ? (lastError || session?.message || '实时预览不会自动保存为证据文件')
      : session.controlBlocked ? '自动滚屏采集中 · 已暂停手动控制'
        : rendered ? `${session.deviceName || session.serial} · ${streamWidth} × ${streamHeight} · ${session.readOnly ? '只读预览' : '可操作'}`
          : session.message;
    el('mirrorDetail').textContent = detail;
    window.mobileMirrorStatus={state:session?.state,rendered:rendered&&!previewHidden,serial:session?.serial};
    window.mobileJourney?.update();
  }

  function resetVideo() {
    generation++; aborter?.abort(); aborter = null;
    if (decoder && decoder.state !== 'closed') decoder.close();
    decoder = null; sps = null; codec = ''; waitingKey = true; rendered = false; usable = false;
    frames = 0; pointer = null; move = null; clearTimeout(moveTimer); commands = [];
    canvas.classList.add('hidden'); el('mirrorEmpty').classList.remove('hidden');
    context.clearRect(0, 0, canvas.width, canvas.height);
  }

  async function refresh() {
    if (statusPolling) return;
    statusPolling = true;
    try {
      const result = await api('mirror');
      if (session && result.session?.id !== session.id) resetVideo();
      session = result.session;
      if (session && !active() && aborter) resetVideo();
      if (session?.controlBlocked && pointer !== null) release();
      if (active() && !previewHidden && !aborter && !pending) attach();
      paintState();
    } catch (error) { if (active()) fail('投屏服务连接失败：' + error.message); }
    finally { statusPolling = false; }
  }

  async function fail(message) {
    const id = session?.id;
    previewHidden = true;
    lastError = message; resetVideo();
    if (session) session = {...session, state: 'error', message};
    paintState(); notice(message);
    if (id) { try { await api(`mirror/${id}/stop`, {}); } catch (_) {} }
  }

  async function start() {
    if (!window.VideoDecoder || !window.EncodedVideoChunk) throw Error('当前 WebView2 不支持实时画面解码，请更新 WebView2 Runtime');
    pending = true; lastError = ''; paintState();
    try {
      previewHidden = false;
      if (!active()) session = (await api('mirror', {serial: serial(), quality: Number(el('mirrorQuality').value), readOnly: !el('mirrorControl').checked})).session;
      attach();
    } finally { pending = false; paintState(); }
  }

  function attach() {
    resetVideo();
    const current = generation;
    aborter = new AbortController();
    readVideo(session.id, current, aborter.signal).catch(error => {
      if (current === generation && error.name !== 'AbortError') fail(error.message);
    });
  }

  async function stop() {
    const id = session?.id; previewHidden = true; resetVideo(); pending = true; paintState();
    try { if (id) session = (await api(`mirror/${id}/stop`, {})).session; }
    finally { pending = false; await refresh(); }
  }

  function avcCodec(data) {
    for (let i = 0; i + 7 < data.length; i++) {
      let n = -1;
      if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1) n = i + 3;
      else if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 0 && data[i + 3] === 1) n = i + 4;
      if (n >= 0 && (data[n] & 31) === 7)
        return 'avc1.' + Array.from(data.slice(n + 1, n + 4), b => b.toString(16).padStart(2, '0')).join('');
    }
    return '';
  }

  async function configure(data, current) {
    const nextCodec = avcCodec(data);
    if (!nextCodec) { // Some encoders split SPS and PPS across config packets.
      if (!sps) throw Error('手机没有返回可识别的 H.264 配置');
      const combined = new Uint8Array(sps.length + data.length); combined.set(sps); combined.set(data, sps.length); sps = combined;
      return;
    }
    sps = data.slice(); codec = nextCodec; waitingKey = true;
    const config = {codec, optimizeForLatency: true, hardwareAcceleration: 'no-preference'};
    const support = await VideoDecoder.isConfigSupported(config);
    if (current !== generation) return;
    if (!support.supported) throw Error('电脑无法解码此手机画面，请降低清晰度或更新 WebView2');
    if (decoder && decoder.state !== 'closed') decoder.close();
    decoder = new VideoDecoder({
      output(frame) {
        try {
          if (current !== generation) return;
          // Session dimensions are the control coordinate space, including rotation.
          const resized = canvas.width !== streamWidth || canvas.height !== streamHeight;
          if (resized) { canvas.width = streamWidth; canvas.height = streamHeight; }
          context.drawImage(frame, 0, 0, canvas.width, canvas.height);
          if (!rendered || resized) { rendered = true; canvas.classList.remove('hidden'); el('mirrorEmpty').classList.add('hidden'); paintState(); }
          frames++;
        } finally { frame.close(); }
      },
      error(error) { if (current === generation) fail('画面解码失败，请重连或选择“流畅”：' + error.message); }
    });
    decoder.configure(config);
  }

  async function readVideo(id, current, signal) {
    const response = await fetch(`/api/mobile/mirror/${id}/stream`, {signal});
    if (!response.ok) { const error = await response.json(); throw Error(error.detail || '无法连接画面流'); }
    const reader = response.body.getReader();
    let buffer = new Uint8Array(), initialized = false;
    try {
      while (current === generation) {
        const {value, done} = await reader.read();
        if (done) {
          const result = await api('mirror');
          throw Error(result.session?.message || '手机画面连接已断开');
        }
        if (buffer.length + value.length > 16 * 1024 * 1024) throw Error('画面缓存超过限制，请降低清晰度');
        const joined = new Uint8Array(buffer.length + value.length); joined.set(buffer); joined.set(value, buffer.length); buffer = joined;
        let offset = 0;
        if (!initialized) {
          if (buffer.length < 4) continue;
          if (String.fromCharCode(...buffer.slice(0, 4)) !== 'h264') throw Error('画面协议不匹配');
          initialized = true; offset = 4;
        }
        while (current === generation && buffer.length - offset >= 12) {
          const header = new DataView(buffer.buffer, buffer.byteOffset + offset, 12);
          const high = header.getUint32(0), low = header.getUint32(4), size = header.getUint32(8);
          if (high & 0x80000000) {
            if (low < 1 || low > 8192 || size < 1 || size > 8192) throw Error('手机画面尺寸无效');
            release(); streamWidth = low; streamHeight = size; sps = null; waitingKey = true;
            if (decoder && decoder.state !== 'closed') decoder.reset();
            el('mirrorPanel').style.setProperty('--screen-ratio', String(streamWidth / streamHeight));
            el('mirrorPanel').classList.toggle('landscape', streamWidth > streamHeight);
            fitExpanded();
            offset += 12; continue;
          }
          if (size <= 0 || size > 8 * 1024 * 1024) throw Error('手机画面包大小无效');
          if (buffer.length - offset < size + 12) break;
          let data = buffer.slice(offset + 12, offset + 12 + size); offset += size + 12;
          if (high & 0x40000000) { await configure(data, current); continue; }
          const key = !!(high & 0x20000000);
          if (!decoder || decoder.state !== 'configured' || (waitingKey && !key)) continue;
          if (decoder.decodeQueueSize > 12) throw Error('画面解码跟不上，请选择“流畅”后重连');
          if (key && sps) { const framed = new Uint8Array(sps.length + data.length); framed.set(sps); framed.set(data, sps.length); data = framed; }
          waitingKey = false;
          decoder.decode(new EncodedVideoChunk({type: key ? 'key' : 'delta', timestamp: (high & 0x1fffffff) * 4294967296 + low, data}));
        }
        buffer = buffer.slice(offset);
      }
    } finally { await reader.cancel().catch(() => {}); reader.releaseLock(); }
  }

  function send(event) {
    if (!session || (!usable && event.type !== 'release')) return;
    if (commands.length > 32) { release(); notice('操作过快，请等待手机响应'); return; }
    commands.push({id: session.id, event}); drain();
  }
  async function drain() {
    if (sending) return;
    sending = true;
    try {
      while (commands.length) {
        const item = commands.shift();
        if (item.id !== session?.id || (item.event.type !== 'release' && !usable)) continue;
        try { await api(`mirror/${item.id}/control`, item.event); }
        catch (error) { commands = []; pointer = null; move = null; notice(error.message); await refresh(); break; }
      }
    } finally { sending = false; }
  }
  function point(e) {
    const rect = canvas.getBoundingClientRect();
    return {x: Math.max(0, Math.min(streamWidth - 1, Math.floor((e.clientX - rect.left) / rect.width * streamWidth))),
      y: Math.max(0, Math.min(streamHeight - 1, Math.floor((e.clientY - rect.top) / rect.height * streamHeight))), width: streamWidth, height: streamHeight};
  }
  function flushMove() { clearTimeout(moveTimer); moveTimer = null; if (move) { const event = move; move = null; send(event); } }
  function release() {
    pointer = null; move = null; clearTimeout(moveTimer); moveTimer = null;
    commands = commands.filter(c => c.event.type !== 'touch');
    if (session && active()) { commands.push({id: session.id, event: {type: 'release'}}); drain(); }
  }
  canvas.onpointerdown = e => {
    if (!usable || e.button !== 0) return;
    e.preventDefault(); canvas.focus({preventScroll: true}); pointer = e.pointerId;
    canvas.setPointerCapture(e.pointerId); send({type: 'touch', action: 0, ...point(e)});
  };
  canvas.onpointermove = e => {
    if (pointer !== e.pointerId || !usable) return;
    move = {type: 'touch', action: 2, ...point(e)};
    if (!moveTimer) moveTimer = setTimeout(flushMove, 35);
  };
  canvas.onpointerup = e => {
    if (pointer !== e.pointerId) return;
    flushMove(); send({type: 'touch', action: 1, ...point(e)}); pointer = null;
    if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
  };
  canvas.onpointercancel = release;
  canvas.onlostpointercapture = () => { if (pointer !== null) release(); };
  canvas.oncontextmenu = e => { e.preventDefault(); send({type: 'key', key: 'back'}); };
  canvas.addEventListener('wheel', e => {
    if (!usable) return;
    e.preventDefault(); send({type: 'scroll', horizontal: Math.max(-4, Math.min(4, -e.deltaX / 120)), vertical: Math.max(-4, Math.min(4, -e.deltaY / 120)), ...point(e)});
  }, {passive: false});
  canvas.onkeydown = e => {
    if (!usable || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (keyMap[e.key]) { e.preventDefault(); send({type: 'key', key: keyMap[e.key]}); }
    else if (e.key.length === 1) { e.preventDefault(); send({type: 'text', text: e.key}); }
  };
  canvas.onblur = release;
  window.addEventListener('blur', release);
  document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
  document.querySelectorAll('[data-phone-key]').forEach(b => b.onclick = () => send({type: 'key', key: b.dataset.phoneKey}));
  el('mirrorRotate').onclick = () => send({type: 'rotate'});
  el('mirrorScreenOff').onclick = () => { send({type: 'displayPower', on: false}); notice('已请求手机熄屏。电脑画面与录制继续；请使用“手机亮屏”恢复屏幕。'); };
  el('mirrorScreenOn').onclick = () => send({type: 'displayPower', on: true});
  el('mirrorSend').onclick = () => { const text = el('mirrorText').value; if (text) send({type: 'text', text}); };
  el('mirrorText').onkeydown = e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); el('mirrorSend').click(); } };
  el('mirrorStart').onclick = async e => { await action(start)(e); paintState(); };
  el('mirrorStop').onclick = async e => { await action(stop)(e); paintState(); };
  el('mirrorControl').onchange = action(async () => {
    if (!session || !active()) return;
    release(); session = (await api(`mirror/${session.id}/mode`, {readOnly: !el('mirrorControl').checked})).session; paintState();
  });
  function fitExpanded() {
    const panel = el('mirrorPanel');
    if (panel.classList.contains('expanded')) {
      const body = el('mirrorBody'), style = getComputedStyle(body);
      const stacked = style.gridTemplateColumns.trim().split(/\s+/).length === 1;
      const controls = stacked ? panel.querySelector('.mirror-actions').offsetHeight + parseFloat(style.rowGap || '0') : 0;
      panel.style.setProperty('--mirror-height', `${Math.max(120, body.clientHeight - controls - 2)}px`);
    }
    else panel.style.removeProperty('--mirror-height');
  }
  const displayObserver = new ResizeObserver(fitExpanded);
  displayObserver.observe(el('mirrorBody'));
  displayObserver.observe(el('mirrorPanel').querySelector('.mirror-actions'));
  function expand(expanded) {
    release();
    el('mirrorPanel').classList.toggle('expanded', expanded);
    document.body.classList.toggle('mirror-open', expanded);
    el('mirrorExpand').textContent = expanded ? '收起' : '放大';
    el('mirrorExpand').setAttribute('aria-label', expanded ? '收起实时画面' : '放大实时画面');
    displaySize.disabled = expanded;
    displaySize.title = expanded ? '展开时自动适应窗口，收起后可调整显示尺寸' : '仅调整显示大小，不改变采集分辨率';
    fitExpanded();
  }
  el('mirrorExpand').onclick = () => expand(!el('mirrorPanel').classList.contains('expanded'));
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && e.target !== canvas && el('mirrorPanel').classList.contains('expanded')) expand(false);
  });
  window.addEventListener('pagehide', () => { if (session && active()) fetch(`/api/mobile/mirror/${session.id}/stop`, {method: 'POST', keepalive: true}).catch(() => {}); });
  refresh(); setInterval(refresh, 1200);
})();
