// Real Chromium H.264 encoder/decoder; synthetic device only, no ADB or private data.
const {chromium} = require('playwright');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..'), ui = path.join(root, process.env.MOBILE_UI_RELEASE || '', 'modules/mobile-forensics/ui');
let session = null, client = null, orientation = 0, clips = [], controls = [], modeRequests = [], timer;
let devices = [{serial:'FIXTURE',state:'device',model:'合成画面 · 非真实手机',connection:'shared'}];
let jobs=[];
const header = (high, low, size) => {const b = Buffer.alloc(12);b.writeUInt32BE(high,0);b.writeUInt32BE(low,4);b.writeUInt32BE(size,8);return b;};
const json = (res, value) => {res.setHeader('Content-Type','application/json');res.end(JSON.stringify(value));};
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://fixture'); let text = '';
  for await (const chunk of req) text += chunk;
  const body = text ? JSON.parse(text) : {};
  if (url.pathname === '/api/mobile/status') return json(res, {adbPath:'fixture-adb',dataRoot:'isolated-test',settings:{}});
  if (url.pathname === '/api/mobile/devices') return json(res, devices);
  if (url.pathname === '/api/mobile/chats') return json(res, []);
  if (url.pathname === '/api/mobile/jobs') return json(res, jobs);
  if (url.pathname === '/api/mobile/jobs/RECORD/stop') {jobs[0].status='done';jobs[0].message='电脑录屏已结束并保存';session.captureActive=false;return json(res,jobs[0]);}
  if (url.pathname === '/api/mobile/mirror') {
    if (req.method === 'POST') session = {id:'test-session',serial:'FIXTURE',deviceName:'合成画面',state:'live',readOnly:body.readOnly,quality:body.quality,width:360,height:640,message:'已连接'};
    return json(res,{available:true,version:'4.1',session});
  }
  if (url.pathname.endsWith('/stream')) {
    client = res; res.setHeader('Content-Type','application/octet-stream');res.write('h264');
    let index = 0, current = -1;
    const videoTimer = setInterval(() => {
      if (!client || res.destroyed) return;
      const clip = clips[orientation];
      if (current !== orientation) {
        current = orientation; index = 0;
        res.write(header(0x80000000, clip.width, clip.height));
        res.write(header(0x40000000, 0, clip.config.length));res.write(Buffer.from(clip.config));
      }
      const frame = clip.chunks[index++ % clip.chunks.length];
      const bytes = Buffer.from(frame.data);
      res.write(header(frame.type === 'key' ? 0x20000000 : 0, (index * 66666) >>> 0, bytes.length));
      // Deliberately fragment a frame to exercise the incremental stream parser.
      res.write(bytes.subarray(0, 7)); res.write(bytes.subarray(7));
    }, 65);
    timer=videoTimer;videoTimer.unref();req.on('close', () => clearInterval(videoTimer));
    return;
  }
  if (url.pathname.endsWith('/control')) {controls.push(body);return json(res,{ok:true});}
  if (url.pathname.endsWith('/mode')) {modeRequests.push(body);session.readOnly=body.readOnly;return json(res,{session});}
  if (url.pathname.endsWith('/stop')) {if(session?.captureActive)return json(res,{session});if(session)session.state='stopped';clearInterval(timer);client?.end();client=null;return json(res,{session});}
  const filename = path.join(ui, url.pathname === '/' ? 'index.html' : path.basename(url.pathname));
  if (!fs.existsSync(filename)) {res.statusCode=404;res.end();return;}
  res.setHeader('Content-Type', filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : 'text/html');
  res.end(fs.readFileSync(filename));
});

(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1260,height:1050}}), errors=[];
    page.on('pageerror', e=>errors.push(e.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    
    clips = await page.evaluate(async()=>{
      const result=[];
      for (const [width,height] of [[360,640],[640,360],[360,800]]) {
        const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;const ctx=canvas.getContext('2d'),chunks=[];
        const encoder=new VideoEncoder({output:chunk=>{const data=new Uint8Array(chunk.byteLength);chunk.copyTo(data);chunks.push({type:chunk.type,data:Array.from(data)});},error:e=>{throw e;}});
        encoder.configure({codec:'avc1.42001f',width,height,bitrate:800000,framerate:15,avc:{format:'annexb'},latencyMode:'realtime'});
        for(let i=0;i<12;i++) {
          ctx.fillStyle='#142338';ctx.fillRect(0,0,width,height);ctx.fillStyle='#7fd4d0';ctx.fillRect(25+i*7,70,width-150,120);
          ctx.fillStyle='#ffffff';ctx.font='24px sans-serif';ctx.fillText('Synthetic device',25,45);ctx.fillText('Frame '+i,25,230);
          ctx.strokeStyle='#c0a9ff';ctx.lineWidth=4;ctx.beginPath();ctx.arc(width/2,height*.65,45,0,Math.PI*2);ctx.stroke();
          const frame=new VideoFrame(canvas,{timestamp:i*66666});encoder.encode(frame,{keyFrame:i===0});frame.close();
        }
        await encoder.flush();encoder.close();
        const data=chunks[0].data,starts=[];
        for(let i=0;i<data.length-4;i++)if(data[i]===0&&data[i+1]===0&&(data[i+2]===1||(data[i+2]===0&&data[i+3]===1))){const n=i+(data[i+2]===1?3:4);starts.push({i,n});i=n-1;}
        const config=[];
        starts.forEach((s,i)=>{if([7,8].includes(data[s.n]&31))config.push(...data.slice(s.i,starts[i+1]?.i??data.length));});
        if(!config.length)throw Error('Encoder did not emit SPS/PPS');result.push({width,height,config,chunks});
      }
      return result;
    });
    fs.mkdirSync(path.join(root,'.test-data'),{recursive:true});
    fs.writeFileSync(path.join(root,'.test-data/mirror-clips.json'),JSON.stringify(clips));
    await page.locator('#device').selectOption('FIXTURE');
    await page.locator('#journeyUseDevice').click();await page.locator('#mirrorStart').click();
    await page.waitForFunction(()=>document.querySelector('#mirrorState').textContent==='实时');
    await page.waitForFunction(()=>!document.querySelector('#journeyContinue').disabled);await page.locator('#journeyContinue').click();
    await page.locator('[data-tab="capture"]').click();await page.locator('.phone-control-more summary').click();
    assert.equal(await page.locator('#mirrorCanvas').getAttribute('width'),'360');
    assert.equal(await page.locator('#mirrorStart').isDisabled(),true);
    await page.locator('#mirrorCanvas').scrollIntoViewIfNeeded();
    const box=await page.locator('#mirrorCanvas').boundingBox();
    await page.mouse.move(box.x+box.width*.25,box.y+box.height*.4);await page.mouse.down();
    await page.mouse.move(box.x+box.width*.65,box.y+box.height*.7,{steps:6});await page.mouse.up();
    await page.mouse.wheel(0,120);await page.locator('#mirrorCanvas').press('Enter');
    await page.locator('#mirrorText').fill('中文粘贴测试');await page.locator('#mirrorSend').click();
    await page.waitForTimeout(350);
    assert(controls.some(e=>e.type==='touch'&&e.action===0&&Math.abs(e.x-90)<=1&&e.height===640));
    assert(controls.some(e=>e.type==='touch'&&e.action===1));
    assert(controls.some(e=>e.type==='scroll'&&e.vertical===-1));
    assert(controls.some(e=>e.type==='key'&&e.key==='enter'));
    assert(controls.some(e=>e.type==='text'&&e.text==='中文粘贴测试'));
    console.log('PASS actual H.264 decode, pointer scaling/drag/wheel, keyboard and Unicode paste');
    await page.locator('#mirrorControl').uncheck();
    await page.waitForFunction(()=>document.querySelector('[data-phone-key="home"]').disabled);
    assert(modeRequests.some(r=>r.readOnly===true));
    await page.locator('#mirrorControl').check();
    orientation=1;
    await page.waitForFunction(()=>document.querySelector('#mirrorCanvas').width===640);
    await page.locator('#mirrorCanvas').click({position:{x:20,y:20}});
    await page.waitForTimeout(150);
    assert(controls.some(e=>e.type==='touch'&&e.width===640&&e.height===360));
    session.controlBlocked=true;
    await page.waitForFunction(()=>document.querySelector('[data-phone-key="home"]').disabled);
    assert.match(await page.locator('#mirrorDetail').textContent(),/自动滚屏/);
    session.controlBlocked=false;
    await page.waitForFunction(()=>!document.querySelector('[data-phone-key="home"]').disabled);
    console.log('PASS read-only mode, orientation change, and automatic-capture control lock');
    async function checkAspect(width,height,label) {
      const geometry=await page.evaluate(()=>{
        const rect=id=>{const r=document.getElementById(id).getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height};};
        const actions=document.querySelector('.mirror-actions'),a=actions.getBoundingClientRect();
        return {screen:rect('mirrorCanvas'),stage:rect('mirrorStage'),body:rect('mirrorBody'),actions:{x:a.x,y:a.y,width:a.width,height:a.height,scrollHeight:actions.scrollHeight,clientHeight:actions.clientHeight},viewport:{width:innerWidth,height:innerHeight}};
      });
      const r=geometry.screen;
      assert(Math.abs(r.width/r.height-width/height)<.002,label+': screen aspect ratio');
      assert(Math.abs(r.width-geometry.stage.width)<1&&Math.abs(r.height-geometry.stage.height)<1,label+': no oversized dark surround');
      assert(r.x>=0&&r.x+r.width<=geometry.viewport.width+1,label+': screen fits width');
      const a=geometry.actions;
      if(a.x>=r.x+r.width){
        assert(Math.abs(a.y-r.y)<1,label+': control rail aligned to phone top');
        assert(Math.abs(a.height-r.height)<1,label+': control rail matches rendered phone height');
      }else{
        assert(a.y>=r.y+r.height,label+': narrow/landscape controls below phone');
        assert(a.height<=Math.min(360,geometry.viewport.height*.4)+1,label+': stacked controls bounded');
      }
      return geometry;
    }
    await checkAspect(640,360,'landscape');
    orientation=2;await page.waitForFunction(()=>document.querySelector('#mirrorCanvas').height===800);
    await checkAspect(360,800,'20:9 phone');
    await page.screenshot({path:path.join(root,'.test-data/mobile-mirror-portrait.png'),fullPage:true});
    assert((await page.locator('.mirror-actions').boundingBox()).width>=230,'control rail has room for labels');
    for(const button of await page.locator('.phone-keys button').all())assert((await button.boundingBox()).height>=41,'comfortable phone buttons');
    for(const size of ['standard','extra','large']){
      await page.locator('#mirrorDisplaySize').selectOption(size);await checkAspect(360,800,'display size '+size);
      if(size==='standard'){
        const geometry=await checkAspect(360,800,'overflowing rail');assert(geometry.actions.scrollHeight>geometry.actions.clientHeight);
        await page.locator('#mirrorText').fill('面板内滚动测试');await page.locator('#mirrorSend').click();
        assert(await page.locator('.mirror-actions').evaluate(e=>e.scrollTop>0),'lower controls reachable by scrolling within rail');
        await page.screenshot({path:path.join(root,'.test-data/mobile-controls-fitted.png'),fullPage:true});
      }
      await page.locator('.phone-control-more summary').click();await checkAspect(360,800,'collapsed rail '+size);
      await page.locator('.phone-control-more summary').click();await checkAspect(360,800,'opened rail '+size);
    }
    for(const viewport of [{width:1260,height:1050},{width:1024,height:768},{width:820,height:900},{width:480,height:720}]) {
      await page.setViewportSize(viewport);
      await page.waitForTimeout(80);await checkAspect(360,800,'resized portrait '+viewport.width);
      await page.locator('#mirrorExpand').click();assert.match(await page.locator('#mirrorPanel').getAttribute('class'),/expanded/);
      await page.waitForTimeout(80);const expanded=await checkAspect(360,800,'expanded portrait '+viewport.width);
      assert(expanded.screen.y+expanded.screen.height<=viewport.height+1,'expanded image fits height');
      const before=controls.length;
      await page.mouse.click(expanded.screen.x+expanded.screen.width*.3,expanded.screen.y+expanded.screen.height*.6);
      await page.waitForTimeout(120);
      assert(controls.slice(before).some(e=>e.type==='touch'&&e.action===0&&Math.abs(e.x-108)<=2&&Math.abs(e.y-480)<=2),'scaled pointer remains accurate');
      if(viewport.width===1260)await page.screenshot({path:path.join(root,'.test-data/mobile-mirror-expanded.png')});
      await page.locator('#mirrorExpand').click();
    }
    await page.setViewportSize({width:1260,height:1050});orientation=1;
    await page.waitForFunction(()=>document.querySelector('#mirrorCanvas').width===640);
    await page.locator('#mirrorExpand').click();await page.waitForTimeout(80);
    const landscape=await checkAspect(640,360,'expanded landscape');
    assert(landscape.screen.y+landscape.screen.height<=1051);
    await page.locator('#mirrorExpand').click();
    console.log('PASS 20:9 aspect, responsive sizes, compact screen surround, expanded portrait/landscape and scaled clicks');
    session.captureActive=true;
    jobs=[{id:'RECORD',kind:'record',serial:'FIXTURE',status:'running',createdAt:new Date().toISOString(),message:'电脑录制中 · 12 秒',count:0,artifacts:[]}];
    await page.waitForFunction(()=>!document.querySelector('#recordBanner').classList.contains('hidden'));
    await page.locator('#mirrorScreenOff').click();await page.locator('#mirrorScreenOn').click();
    await page.waitForTimeout(100);
    assert(controls.some(e=>e.type==='displayPower'&&e.on===false));assert(controls.some(e=>e.type==='displayPower'&&e.on===true));
    await page.locator('#mirrorStop').click();
    assert.equal(jobs[0].status,'running');assert.equal(session.state,'live');
    await page.waitForFunction(()=>document.querySelector('#mirrorStart').textContent==='恢复预览');
    assert.equal(await page.locator('#recordBanner').isVisible(),true);
    await page.locator('#mirrorStart').click();
    await page.waitForFunction(()=>document.querySelector('#mirrorState').textContent==='实时');
    await page.locator('#endRecording').click();
    assert.equal(jobs[0].status,'done');
    await page.waitForFunction(()=>document.querySelector('#recordBanner').classList.contains('hidden'));
    jobs=[];
    console.log('PASS phone display power controls, background recording across preview close/reopen, explicit stop banner');
    fs.mkdirSync(path.join(root,'.test-data'),{recursive:true});
    await page.screenshot({path:path.join(root,'.test-data/mobile-mirror-ui.png'),fullPage:true});
    session.state='error';session.message='合成设备已断开';clearInterval(timer);client.end();client=null;
    await page.waitForFunction(()=>document.querySelector('#mirrorCanvas').classList.contains('hidden'));
    await page.waitForFunction(()=>!document.querySelector('#mirrorStart').disabled);
    assert.match(await page.locator('#mirrorDetail').textContent(),/断开/);
    assert.deepEqual(errors,[]);
    console.log('PASS disconnect clears stale frame and permits reconnect; no page errors');
    devices=[];
    await page.waitForFunction(()=>document.querySelector('#device').options.length===1);
    assert.match(await page.locator('#journeyDeviceHint').textContent(),/自动检测/);
    devices=[{serial:'FIXTURE',state:'unauthorized',model:'Fixture',connection:'shared'}];
    await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('允许 USB 调试'));
    assert.equal(await page.locator('#device').inputValue(),'');
    devices=[{serial:'FIXTURE',state:'device',model:'Fixture',connection:'shared'}];
    await page.waitForFunction(()=>document.querySelector('#device').value==='FIXTURE');
    assert.match(await page.locator('#connectionHint').textContent(),/复用现有/);
    assert.equal(await page.locator('#notice').isVisible(),false);
    assert.deepEqual(errors,[]);
    console.log('PASS automatic device rediscovery, pending USB authorization, shared connection hint and cleared warning');
  } finally {clearInterval(timer);client?.end();await browser.close();server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;server.closeAllConnections();server.close();});
