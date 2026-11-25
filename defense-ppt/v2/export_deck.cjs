const fs=require('node:fs');
const path=require('node:path');
const base='C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/';
const {chromium}=require(base+'playwright');
const sharp=require(base+'sharp');
const {PDFDocument}=require(base+'pdf-lib');
const PptxGenJS=require(base+'pptxgenjs');
const root=__dirname,out=path.join(root,'final');
const data=JSON.parse(fs.readFileSync(path.join(root,'deck-data.json'),'utf8'));
const uri=p=>'file:///'+p.replaceAll('\\','/');
(async()=>{
 fs.mkdirSync(path.join(out,'thumbs'),{recursive:true});
 fs.mkdirSync(path.join(root,'.build'),{recursive:true});
 for(const f of fs.readdirSync(path.join(out,'assets')).filter(f=>f.endsWith('.svg')))await sharp(path.join(out,'assets',f),{density:144}).png().toFile(path.join(out,'assets',f.replace('.svg','.png')));
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe'});
 const page=await browser.newPage({viewport:{width:1920,height:1080},deviceScaleFactor:1});
 const pdf=await PDFDocument.create();
 const pptx=new PptxGenJS();pptx.layout='LAYOUT_WIDE';pptx.author='PodcastArk';pptx.subject='大数据课程项目答辩';pptx.title='PodcastArk 播客方舟';pptx.company='PodcastArk';pptx.lang='zh-CN';pptx.theme={headFontFace:'Microsoft YaHei',bodyFontFace:'Microsoft YaHei',lang:'zh-CN'};
 const audit=[];
 for(const s of data){
  const num=String(s.n).padStart(2,'0');
  await page.goto(uri(path.join(out,'slides',num+'.html')));await page.evaluate(()=>document.fonts.ready);
  const dom=await page.evaluate(()=>[...document.querySelectorAll('.el')].map(e=>{const r=e.getBoundingClientRect(),c=getComputedStyle(e);return {type:e.tagName==='P'?'text':e.tagName==='IMG'?'image':'rect',text:e.innerText||'',x:r.x,y:r.y,w:r.width,h:r.height,scrollW:e.scrollWidth,scrollH:e.scrollHeight,font:c.fontFamily,color:c.color,src:e.src};}));
  const problems=dom.filter(e=>e.x<0||e.y<0||e.x+e.w>1921||e.y+e.h>1081||e.scrollW>e.w+2);
  const overlap=[];
  const txt=dom.filter(e=>e.type==='text'&&e.y<1000);
  if(s.section!=='封面')for(let i=0;i<txt.length;i++)for(let j=i+1;j<txt.length;j++){const a=txt[i],b=txt[j];if(Math.min(a.x+a.w,b.x+b.w)-Math.max(a.x,b.x)>5&&Math.min(a.y+a.h,b.y+b.h)-Math.max(a.y,b.y)>12)overlap.push([a.text.slice(0,25),b.text.slice(0,25)]);}
  const full=path.join(root,'.build',num+'.png');await page.screenshot({path:full});await sharp(full).resize(640,360).jpeg({quality:88}).toFile(path.join(out,'thumbs',num+'.jpg'));
  const p=await page.pdf({width:'1920px',height:'1080px',printBackground:true,margin:{top:0,bottom:0,left:0,right:0},pageRanges:'1'});const d=await PDFDocument.load(p);const copied=await pdf.copyPages(d,[0]);pdf.addPage(copied[0]);
  const slide=pptx.addSlide();slide.background={color:s.bg.slice(1)};
  for(let i=0;i<s.els.length;i++){
   const e=s.els[i],m=dom[i];
   if(e.type==='text')slide.addText(e.text,{x:e.x/144,y:e.y/144,w:e.w/144,h:(m.h+10)/144,fontFace:e.font,fontSize:e.size/2,color:e.color.slice(1),bold:e.bold,margin:0,breakLine:false,paraSpaceAfter:0,lineSpacing:e.size*e.line/2,valign:'top',wrap:true,isTextBox:true});
   else if(e.type==='rect')slide.addShape(pptx.ShapeType.rect,{x:e.x/144,y:e.y/144,w:e.w/144,h:e.h/144,fill:{color:e.color.slice(1)},line:{color:e.color.slice(1),transparency:100}});
   else slide.addImage({path:path.join(out,e.src),x:e.x/144,y:e.y/144,w:e.w/144,h:e.h/144});
  }
  slide.addNotes(s.notes+'\n\n技术依据：'+s.source);
  audit.push({slide:s.n,title:s.title,bounds:problems.map(x=>x.text.slice(0,60)),overlap});
  console.log(num,s.title,'bounds='+problems.length,'overlap='+overlap.length);
 }
 fs.writeFileSync(path.join(out,'PodcastArk-大数据课程答辩.pdf'),await pdf.save());
 await pptx.writeFile({fileName:path.join(out,'PodcastArk-大数据课程答辩.pptx')});
 fs.writeFileSync(path.join(root,'validation.json'),JSON.stringify(audit,null,2));
 const cols=4,tw=480,th=300;let comps=[];
 for(const s of data){const n=String(s.n).padStart(2,'0');const buf=await sharp(path.join(root,'.build',n+'.png')).resize(460,259).png().toBuffer();comps.push({input:buf,left:10+((s.n-1)%cols)*tw,top:10+Math.floor((s.n-1)/cols)*th});}
 await sharp({create:{width:cols*tw,height:Math.ceil(data.length/cols)*th,channels:3,background:'#d9dce1'}}).composite(comps).png().toFile(path.join(out,'全稿预览.png'));
 await page.goto(uri(path.join(out,'index.html')));await page.screenshot({path:path.join(root,'.build','index.png')});
 await browser.close();
 console.log('Exported PDF, editable PPTX and contact sheet');
})();
