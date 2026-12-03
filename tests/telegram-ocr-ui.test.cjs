// Actual frozen module and browser, synthetic empty workspace, no Telegram login.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),delivery=process.env.PACKAGETRACE_DELIVERY||root;
const data=path.join(root,'.test-data','ocr-ui-'+Date.now());fs.mkdirSync(data,{recursive:true});
const worker=spawn(path.join(delivery,'modules/telegram-forensics/runtime/TelegramForensics.Worker.exe'),[],{cwd:root,windowsHide:true,stdio:['pipe','pipe','pipe'],env:{...process.env,PATH:'',TESSDATA_PREFIX:'C:/missing-models'}});
const token='synthetic-ocr-'+'a'.repeat(48);let stderr='';worker.stderr.on('data',b=>stderr+=b);
const ready=new Promise((resolve,reject)=>{
  let text='';const timer=setTimeout(()=>reject(Error('Worker startup timeout: '+stderr)),20000);
  worker.stdout.on('data',b=>{text+=b;if(text.includes('\n')){clearTimeout(timer);try{resolve(JSON.parse(text.split('\n')[0]));}catch(e){reject(e);}}});
  worker.once('exit',code=>{clearTimeout(timer);reject(Error('Worker exited '+code+': '+stderr));});
});
worker.stdin.write(JSON.stringify({token,dataRoot:data})+'\n');
(async()=>{
  let browser;
  try {
    const {origin}=await ready;browser=await chromium.launch({headless:true});
    const context=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-PackageTrace-Token':token}});
    const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto(origin+'/index.html');
    await page.getByText('内置 OCR 已就绪',{exact:false}).waitFor();
    await page.getByRole('button',{name:'连接与存储设置',exact:true}).click();
    assert(await page.getByText('离线识别，无需另行安装',{exact:false}).isVisible());
    assert(!(await page.locator('body').innerText()).includes('OCR 未配置'));
    await page.screenshot({path:path.join(data,'bundled-ocr.png'),fullPage:false});
    assert.deepEqual(errors,[]);
    console.log('PASS frozen OCR status and offline settings UI with empty PATH; screenshot '+path.join(data,'bundled-ocr.png'));
  } finally {
    if(browser)await browser.close();worker.stdin.end();
    await new Promise(resolve=>{const timer=setTimeout(()=>{worker.kill();resolve();},10000);worker.once('exit',()=>{clearTimeout(timer);resolve();});});
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
