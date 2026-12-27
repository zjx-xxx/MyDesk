const {chromium}=require('playwright-core');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true,args:['--no-proxy-server']});
 try {
 const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
 page.setDefaultTimeout(7000);
 page.on("pageerror",e=>console.log("Browser error",e.message));
 page.on("console",m=>{if(m.type()==="error") console.log("Console",m.text().slice(0,100))});
 await page.goto(process.env.DESK_URL+"/#"+process.env.DESK_TEST);
 await page.check('#remember');
 await page.click('#connect');
 await page.waitForFunction(()=>document.querySelector('#screen').naturalWidth>0);
 console.log("mobile",await page.locator('#screen').boundingBox(),await page.evaluate(()=>document.body.scrollWidth));
 await page.tap('#control');
 await page.tap('#screen');
 for(const [u,v] of [[.75,.25],[.75,.75],[.25,.75],[.25,.25]]) {
   await page.tap('#rotate');
   const r=await page.locator('#screen').boundingBox();
   if (r.x<-.01 || r.y<-.01 || r.width+r.x>390.01 || r.height+r.y>844.01) throw Error('rotation bounds');
   await page.touchscreen.tap(r.x+r.width*u,r.y+r.height*v);
 }
 await page.tap('#type');
 await page.fill('#words','测试abc');
 await page.locator('#typing button').first().tap();
 await page.tap('#closeText');
 await page.tap('[data-code="Enter"]');
 await page.tap('#zoom');
 console.log("zoom",await page.locator('#screen').boundingBox());
 await page.tap('#leave');
 await page.waitForSelector('#entry');
 await page.reload();
 await page.click('#connect');
 await page.waitForSelector('#desk');
 await page.setViewportSize({width:1280,height:720});
 await page.waitForFunction(()=>document.querySelector('#screen').naturalWidth>0);
 await page.click('#control');
 await page.click('#screen');
 await page.keyboard.press('Control+c');
 console.log("desktop",await page.locator('#screen').boundingBox());
 await page.click('#leave');
 await page.waitForSelector('#entry');
 }finally{await browser.close()}
})().catch(e=>{console.log(e.message);process.exitCode=1});
