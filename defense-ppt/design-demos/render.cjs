const {chromium}=require('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright');
const path=require('node:path');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
 const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
 for(const c of ['a','b','c']) for(const s of ['01','02']){
  await page.goto('file:///'+path.join(__dirname,c,s+'.html').replaceAll('\\','/'));
  await page.screenshot({path:path.join(__dirname,c,s+'.png')});
  const bad=await page.evaluate(()=>[...document.querySelectorAll('h1,h2,h3,p,.foot,.meta,.formula,.rank')].filter(e=>{const r=e.getBoundingClientRect();return r.right>1920||r.bottom>1080||e.scrollWidth>e.clientWidth+2}).map(e=>e.textContent));
  console.log(c,s,JSON.stringify(bad));
 }
 await page.setViewportSize({width:1800,height:1430});
 await page.goto('file:///'+path.join(__dirname,'comparison.html').replaceAll('\\','/'));
 await page.screenshot({path:path.join(__dirname,'three-styles.png'),fullPage:true});
 await page.setViewportSize({width:1800,height:1080});
 await page.goto('file:///'+path.join(__dirname,'thumbs.html').replaceAll('\\','/'));
 await page.screenshot({path:path.join(__dirname,'six-concepts.png'),fullPage:true});
 await page.goto('https://revealjs.com/demo/',{waitUntil:'domcontentloaded',timeout:20000}).then(()=>page.screenshot({path:path.join(__dirname,'refs/reveal-demo.png')})).catch(e=>console.log('ref unavailable',e.message));
 await browser.close();
})();
