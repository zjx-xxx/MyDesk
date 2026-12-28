// Test the mobile browser with an isolated desktop, without sending real input.
const {chromium} = require('playwright-core');
const assert = require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  try {
    const p=await browser.newPage({viewport:{width:400,height:824},isMobile:true,hasTouch:true});
    p.setDefaultTimeout(5000);
    await p.route('https://desk.test/**', route=>{
      const path=new URL(route.request().url()).pathname;
      return ['/','/ui.css','/app.js'].includes(path) ?
        route.fulfill({path:path==='/'?'index.html':path.slice(1)}) : route.abort();
    });
    await p.goto('https://desk.test/');
    await p.evaluate(()=>{
      window.records=[];
      socket={readyState:1,send:s=>records.push(JSON.parse(s))};
      fineWheel=true;
      $('stepped').hidden=false;
      $('entry').hidden=true;
      $('desk').hidden=false;
      const canvas=document.createElement('canvas');
      canvas.width=1280; canvas.height=800;
      screenImg.src=canvas.toDataURL();
      mode(true);
    });
    await p.waitForFunction(()=>screenImg.naturalWidth>0);
    const cd=await p.context().newCDPSession(p);
    const touch=touchPoints=>cd.send('Input.dispatchTouchEvent',{type:touchPoints.length?'touchMove':'touchEnd',touchPoints});
    const read=()=>p.evaluate(()=>records.splice(0).filter(x=>x.op!=='ack'));
    async function swipe(dx,dy,count=2,spread=0) {
      const rect=await p.locator('#screen').boundingBox();
      const cx=rect.x+rect.width/2, cy=rect.y+rect.height/2;
      const points=t=>Array.from({length:count},(_,id)=>({
        id,x:cx+(id-(count-1)/2)*(64+t*spread)+t*dx,y:cy+dy*t
      }));
      await cd.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:points(0)});
      for(let i=1;i<=6;i++) await touch(points(i/6));
      await touch([]);
    }
    for(const [x,y,h,sign] of [[0,-60,false,-1],[60,0,true,-1],[2,26,false,1]]) {
      await swipe(x,y);
      await p.waitForTimeout(350);
      const [anchor,...deltas]=await read();
      assert.equal(anchor.op,'move');
      assert.ok(Math.abs(anchor.x-.5)<.01 && Math.abs(anchor.y-.5)<.01);
      assert.ok(deltas.length && deltas.every(d=>d.op==='wheel' && d.horizontal===h && Math.sign(d.delta)===sign));
      assert.ok(deltas.some(d=>Math.abs(d.delta)<120));
    }
    await swipe(0,0,2,100);
    assert.deepEqual(await read(),[]);
    await p.click('#stepped');
    await swipe(0,-64);
    await p.waitForTimeout(350);
    const steps=(await read()).filter(d=>d.op==='wheel');
    assert.ok(steps.length && steps.every(d=>d.delta%120===0));
    await p.click('#stepped');
    await p.evaluate(()=>{
      glide({anchored:true,stamp:performance.now(),speed:1.5,last:85,remainder:0,horizontal:false},performance.now());
    });
    await p.waitForFunction(()=>records.some(d=>d.op==='wheel'));
    await p.tap('#screen');
    assert.ok(!(await read()).some(d=>d.op==='click'));
    await p.waitForTimeout(350);
    assert.deepEqual(await read(),[]);
    await p.tap('#zoom');
    await swipe(0,-55);
    await p.waitForTimeout(350);
    assert.ok((await read()).some(d=>d.delta<0));
    const left=()=>p.evaluate(()=>$('stage').scrollLeft);
    const before=await left();
    await swipe(-60,0,3);
    assert.ok(await left()>before+40);
    assert.deepEqual(await read(),[]);
    await p.click('#rotate');
    await p.waitForFunction(()=>turns===1);
    await swipe(65,0);
    await p.waitForTimeout(350);
    assert.ok((await read()).some(d=>d.horizontal===false && d.delta<0));
    await p.tap('#control');
    await swipe(0,50);
    assert.deepEqual((await read()).filter(d=>d.op!=='control'),[]);
    console.log('Touch wheel direction, anchor, substeps, stepped wheel, glide stop, pinch, zoom, pan, rotation and view-only OK');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
