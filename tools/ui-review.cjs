// Offline MyDesk web review. Real CSS and handlers, synthetic device and conversation.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname,'..');
const {chromium} = require(require.resolve('playwright-core',{paths:[root,path.join(root,'.test-browser')]}));
const sizes = [[360,780],[390,844],[844,390],[1366,768]];
const states = {login:'连接',control:'远程控制',empty:'未授权项目',live:'进行中的对话',history:'历史对话'};
const output = path.join(root,'.build','ui-review');
const files = {'/':'index.html','/app.js':'app.js','/ui.css':'ui.css'};
const problems=[], warnings=[], rows=[];
const escapeHtml = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const name = (size,key) => size+'-'+key+'.png';

async function review(browser,width,height,dir) {
  const size=width+'x'+height;
  const page=await browser.newPage({viewport:{width,height},isMobile:width<1000,hasTouch:width<1000,
    deviceScaleFactor:1,locale:'zh-CN',serviceWorkers:'block'});
  page.setDefaultTimeout(5000);
  page.on('pageerror',e=>problems.push(size+' '+e.message));
  await page.route('**/*',r=>{
    const u=new URL(r.request().url());
    if(u.origin==='https://studio.test' && Object.hasOwn(files,u.pathname))
      return r.fulfill({path:path.join(root,files[u.pathname])});
    return r.abort();
  });
  await page.routeWebSocket('**/*',ws=>ws.close());
  await page.goto('https://studio.test/');
  async function capture(key,selector) {
    await page.locator(selector).waitFor({state:'visible'});
    const findings=await page.evaluate(()=>{
      const issues=[];
      if(document.documentElement.scrollWidth>innerWidth+1) issues.push('页面横向溢出');
      for (const el of document.querySelectorAll('#entry section,nav,#ai,.aiBar,#aiForm,#chatPicker,#aiProject')) {
        if (el.clientWidth && el.scrollWidth>el.clientWidth+2) issues.push((el.id || el.className || el.tagName)+' 横向溢出');
      }
      for(const el of document.querySelectorAll('button')) {
        if(!el.offsetWidth) continue;
        if(!el.textContent.trim() && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby'))
          issues.push((el.id || '按钮')+' 缺少名称');
        if(el.scrollWidth>el.clientWidth+2) issues.push((el.id || '按钮')+' 文字挤出');
      }
      return issues;
    });
    for (const text of new Set(findings)) problems.push(size+' '+states[key]+' · '+text);
    const primary={login:'#connect',control:'#control',empty:'#leaveAI',live:'#aiStart',history:'#chatClose'}[key];
    const offscreen=await page.locator(primary).evaluate(el=>{
      const r=el.getBoundingClientRect();
      if (r.bottom>innerHeight+1 || r.top<0 || r.right>innerWidth+1 || r.left<0)
        return el.textContent.trim();
      return '';
    });
    if (offscreen) warnings.push(size+' '+states[key]+' · 「'+offscreen+'」未在首屏完整显示');
    const file=name(size,key);
    await page.screenshot({path:path.join(dir,file),animations:'disabled'});
    rows.push({size,key,file});
  }
  await capture('login','#connect');
  await page.evaluate(()=>{
    $('entry').hidden=true;
    $('desk').hidden=false;
    fineWheel=true;
    $('stepped').hidden=false;
    aiMode(false);
    const canvas=document.createElement('canvas');
    canvas.width=1440;canvas.height=900;
    const ctx=canvas.getContext('2d');
    ctx.fillStyle='#263e55';ctx.fillRect(0,0,1440,900);
    ctx.fillStyle='#bdd0e0';ctx.textAlign='center';ctx.font='40px sans-serif';
    ctx.fillText('模拟桌面  ·  1440 × 900',720,460);
    screenImg.src=canvas.toDataURL();
  });
  await page.waitForFunction(()=>screenImg.naturalWidth>0);
  await page.click('#control');
  await page.evaluate(()=>tip(''));
  await capture('control','#keys');
  await page.click('#openAI');
  await page.evaluate(()=>showTask({id:'demo',choices:[],prompt:'',past:'',output:''}));
  await capture('empty','#aiStart:disabled');
  await page.evaluate(()=>{
    const project='小窗 · 安卓和 Windows 协同工作区';
    showTask({id:'demo',project,selected:'A',choices:[{name:project,key:'A'},{name:'设计稿',key:'B'}],
      conversation:'demo-chat',chatAllowed:true,liveSync:true,activeTurn:'turn',running:[{}],
      status:'电脑运行中',title:'调整横屏下的远程控制工具栏',prompt:'',output:'',
      past:'你\n横屏时能让画面多留一点空间吗？\n\nCodex\n我在检查旋转后的工具栏，确认常用操作都能点到。'});
  });
  await capture('live','#aiStart:enabled');
  await page.evaluate(()=>pickChat({id:'demo',threads:[
    {title:'调整横屏下的远程控制工具栏',date:'今天',active:true},
    {title:'优化首次连接时的设备配对提示',date:'昨天'}
  ]}));
  await capture('history','#chatPicker[open]');
  await page.click('#chatClose');
  await page.locator('#chatPicker').waitFor({state:'hidden'});
  await page.close();
}

(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const dir=fs.mkdtempSync(path.join(output,'run-'));
  const browser=await chromium.launch({headless:true,channel:'chrome',args:['--no-proxy-server']});
  try {
    for(const [w,h] of sizes) await review(browser,w,h,dir);
  } finally {await browser.close()}
  const result={screens:rows,problems,warnings};
  fs.writeFileSync(path.join(dir,'report.json'),JSON.stringify(result,null,2));
  const report=path.join(dir,'index.html');
  const css='body{font:16px/1.6 system-ui;color:#182a3a;background:#eef2f5;max-width:1440px;margin:32px auto;padding:0 22px}h1{font-size:24px}h2{font-size:19px;margin:32px 0 10px}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(255px,100%),1fr));gap:18px}img{display:block;width:100%;margin-top:6px}a{color:#185769}li{color:#94321a}';
  const html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>小窗网页界面验收</title><style>'+css+'</style><h1>小窗 · 网页界面验收</h1><p>模拟数据 · '+rows.length+' 张截图 · 自动检查发现 '+problems.length+' 个问题。点击截图查看原尺寸。</p><ul>'+
    problems.map(s=>'<li>'+escapeHtml(s)+'</li>').join('')+'</ul>'+
    (warnings.length?'<h2>首屏可见性提醒</h2><ul>'+warnings.map(s=>'<li>'+escapeHtml(s)+'</li>').join('')+'</ul>':'')+
    Object.entries(states).map(([key,label])=>'<h2>'+label+'</h2><section>'+
      rows.filter(r=>r.key===key).map(r=>'<a href="'+r.file+'">'+r.size+'<img alt="'+label+'" src="'+r.file+'"></a>').join('')+'</section>').join('')+'</html>';
  fs.writeFileSync(report,html);
  fs.writeFileSync(path.join(output,'index.html'),'<meta charset="utf-8"><meta http-equiv="refresh" content="0;url='+path.basename(dir)+'/index.html"><a href="'+path.basename(dir)+'/index.html">查看最近一次报告</a>');
  console.log(pathToFileURL(report).href, rows.length+' screenshots',{problems,warnings});
  if(problems.length) process.exitCode=1;
})().catch(e=>{console.error(e);process.exitCode=1});
