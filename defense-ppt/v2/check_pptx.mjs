import fs from 'node:fs/promises';
import {createRequire} from 'node:module';
import {pathToFileURL,fileURLToPath} from 'node:url';
const req=createRequire('C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/');
const {FileBlob,PresentationFile}=await import(pathToFileURL(req.resolve('@oai/artifact-tool')).href);
const sharp=req('sharp');
const presentation=await PresentationFile.importPptx(await FileBlob.load('D:/coding/vibecoding/PodcastArk/defense-ppt/v2/final/PodcastArk-大数据课程答辩.pptx'));
console.log('Imported slides',presentation.slides.items.length);
for(const n of presentation.slides.items.map((_,i)=>i)){
 const blob=await presentation.export({slide:presentation.slides.items[n],format:'png',scale:1.5});
 await fs.writeFile(new URL(`./.build/pptx-${n+1}.png`,import.meta.url),new Uint8Array(await blob.arrayBuffer()));
 console.log('Rendered PPTX slide',n+1);
}
const tiles=[];
for(let i=0;i<presentation.slides.items.length;i++){
 const input=await sharp(fileURLToPath(new URL(`./.build/pptx-${i+1}.png`,import.meta.url))).resize(460,259).png().toBuffer();
 tiles.push({input,left:10+(i%4)*480,top:10+Math.floor(i/4)*300});
}
await sharp({create:{width:1920,height:2700,channels:3,background:'#d9dce1'}}).composite(tiles).png().toFile(fileURLToPath(new URL('./final/全稿预览.png',import.meta.url)));
await fs.copyFile(new URL('./.build/pptx-1.png',import.meta.url),new URL('./final/封面预览.png',import.meta.url));
const selected=[8,9,11,17,21,24],samples=[];
for(let i=0;i<selected.length;i++){
 const input=await sharp(fileURLToPath(new URL(`./.build/pptx-${selected[i]}.png`,import.meta.url))).resize(940,529).png().toBuffer();
 samples.push({input,left:10+(i%2)*960,top:10+Math.floor(i/2)*550});
}
await sharp({create:{width:1920,height:1650,channels:3,background:'#d9dce1'}}).composite(samples).png().toFile(fileURLToPath(new URL('./final/新版代表页.png',import.meta.url)));
