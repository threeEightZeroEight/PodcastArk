"use strict";
const D = {{DATA}};
const COVER = "{{COVER}}";
const LOGO = "{{LOGO}}";
const $ = (s, parent = document) => parent.querySelector(s);
const $$ = (s, parent = document) => [...parent.querySelectorAll(s)];
const icon = (name, extra = "") => `<svg class="icon ${extra}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
const esc = (s) => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const time = (seconds) => `${Math.floor(seconds/60).toString().padStart(2,"0")}:${Math.floor(seconds%60).toString().padStart(2,"0")}`;
const minutes = (e) => `${Math.floor(e.duration_sec / 60)} 分钟`;
const words = ["Memory.", "Secure.", "Python.", "Agents.", "Next.", "Open.", "Data.", "Async."];
const colors = [["#c1d9d5","#123c3a"],["#d4c9b5","#3d3424"],["#c7c9d8","#37374f"],["#d8d3a3","#46451e"],["#c6d6e2","#294253"],["#d7c7c9","#543439"],["#c3d3bc","#2d4429"],["#c6d4ce","#244337"]];
let current = D.episodes[0];
let position = D.quotes[0].start_ms / 1000;
let activeQuote = 0;
let activeInterest = "全部";
let currentQuery = "Python 内存管理";
let resultTab = "all";
let pendingSeek = position;
let toastTimer;
let saved;
try { saved = new Set(JSON.parse(localStorage.getItem("podcastark.design.saved") || "[]")); }
catch { saved = new Set(); }
const audio = $("audio");

function toast(message) {
  const el = $(".toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3300);
}
function card(ep) {
  const i = D.episodes.findIndex(e => e.episode_id === ep.episode_id);
  const [bg, fg] = colors[i];
  return `<article class="episode-card" data-episode="${esc(ep.episode_id)}">
    <div class="card-visual" style="background:${bg};color:${fg}">
      <span class="card-art-word" aria-hidden="true">${words[i]}</span>
      <span class="card-art-lines" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>
      <span class="card-art-meta">${esc(ep.interest)} / ${minutes(ep)}</span>
      <button class="icon-button card-play" data-action="play-episode" data-id="${esc(ep.episode_id)}" aria-label="播放：${esc(ep.short_title)}">${icon("play")}</button>
    </div><h3><button data-action="detail" data-id="${esc(ep.episode_id)}">${esc(ep.short_title)}</button></h3>
    <p class="original-title">${esc(ep.title)}</p>
    <div class="card-meta"><span>${esc(ep.published_at.slice(0,10).replaceAll("-","."))}</span><button class="icon-button ${saved.has(ep.episode_id)?"saved-on":""}" data-action="save" data-id="${esc(ep.episode_id)}" aria-label="${saved.has(ep.episode_id)?"移出清单":"加入清单"}" aria-pressed="${saved.has(ep.episode_id)}">${icon("save")}</button></div>
  </article>`;
}
function renderEpisodes() {
  const eps = D.episodes.filter(e => activeInterest === "全部" || e.interest === activeInterest);
  $$("[data-episode-list]").forEach(el => {
    const list=el.dataset.limit && activeInterest==="全部"?eps.slice(1):eps;
    el.innerHTML=list.slice(0,el.dataset.limit?Number(el.dataset.limit):8).map(card).join("");
  });
}
function renderSaved() {
  const list = $("#saved-list");
  if (!list) return;
  const eps = D.episodes.filter(e => saved.has(e.episode_id));
  list.classList.toggle("episode-grid", !!eps.length);
  list.innerHTML = eps.length ? eps.map(card).join("") : `<div class="empty-state"><h3>给下一次聆听留个位置。</h3><p>点一下节目旁的书签，就会保存在这里。</p></div>`;
  $$("[data-saved-count]").forEach(el => el.textContent = String(saved.size));
}
function showView(view) {
  $$(".view").forEach(el => el.hidden = el.dataset.view !== view);
  $$("[data-nav]").forEach(el => el.classList.toggle("active", el.dataset.nav === view));
  document.body.classList.remove("menu-open");
  if (view === "search") renderSearch();
  if (view === "saved") renderSaved();
  window.scrollTo({top:0, behavior:"instant"});
}
function renderSearch() {
  const q = currentQuery.toLocaleLowerCase().trim();
  const memory = !q || /python|内存|memory|引用|垃圾|reference|garbage/i.test(q);
  const eps = D.episodes.filter(e => !q || `${e.short_title} ${e.title} ${e.interest}`.toLocaleLowerCase().includes(q));
  const quotes = memory && resultTab !== "episode" ? D.quotes : [];
  const matches = resultTab === "quote" ? [] : (memory ? [] : eps);
  const blocks = quotes.map((quote,i) => `<article class="search-result ${i===activeQuote?"focused":""}" data-result="${i}">
    <div class="result-top"><img src="${LOGO}" alt=""><span>The Real Python Podcast</span><span>2026.10.30</span></div>
    <h3><button data-action="quote" data-index="${i}">${i===0?"Python 如何处理内存？":i===1?"从原文理解内存分配":"一个 arena，如何分给多个对象？"}</button></h3>
    <blockquote>${esc(quote.text)}</blockquote>
    <div class="result-actions"><button class="quote-time" data-action="quote" data-index="${i}">${icon("play")}<time>${time(quote.start_ms/1000)}</time><span>定位片段</span></button><button class="meta" data-action="detail" data-id="${esc(D.featured.episode_id)}">查看原文样本</button></div>
    </article>`);
  if (resultTab === "episode" && memory) matches.push(D.episodes[0]);
  matches.forEach(ep => blocks.push(`<article class="search-result"><div class="result-top"><img src="${LOGO}" alt=""><span>The Real Python Podcast</span><span>${esc(ep.published_at.slice(0,10))}</span></div><h3><button data-action="detail" data-id="${esc(ep.episode_id)}">${esc(ep.short_title)}</button></h3><p class="meta">${esc(ep.title)}</p><button class="quote-time" data-action="play-episode" data-id="${esc(ep.episode_id)}">${icon("play")}播放本集 · ${minutes(ep)}</button></article>`));
  $$(".search-results").forEach(el => el.innerHTML = blocks.length ? blocks.join("") : `<div class="empty-state"><h3>这组样本里还没有找到。</h3><p>试试 Python、内存、AI 或 Security。</p></div>`);
  $$("[data-result-count]").forEach(el => el.textContent = `${blocks.length} 个样本结果`);
  $$("[data-query-label]").forEach(el => el.textContent = currentQuery || "全部内容");
}
function refreshPlayer() {
  $$(".player-title").forEach(el => el.textContent = current.short_title);
  $$("[data-current-time]").forEach(el => el.textContent = time(position));
  $$("[data-duration]").forEach(el => el.textContent = time(current.duration_sec));
  const range = $("#player-range");
  range.max = String(current.duration_sec);
  range.value = String(position);
  const p = (position / current.duration_sec * 100).toFixed(2);
  range.style.setProperty("--played", p+"%");
}
function updatePlayState() {
  const playing = !audio.paused;
  $$("[data-action=play]").forEach(el => {
    el.innerHTML = icon(playing?"pause":"play");
    el.setAttribute("aria-label",playing?"暂停播放":"播放本集");
  });
  document.body.classList.toggle("is-playing",playing);
}
function setEpisode(ep, start=0) {
  if (current.episode_id !== ep.episode_id) {audio.pause();audio.removeAttribute("src");audio.load();}
  current = ep;
  position = start;
  pendingSeek = start;
  if(audio.readyState && audio.src) {audio.currentTime = start; pendingSeek=null;}
  refreshPlayer();
}
async function play() {
  if (!audio.paused) {audio.pause();return;}
  if (!audio.getAttribute("src")) {audio.src=current.audio_url; pendingSeek=position;}
  const button = $(".player-toggle");
  button.disabled = true;
  try {await audio.play();}
  catch {toast("音频暂时无法加载，请检查网络后重试。");}
  finally {button.disabled=false;updatePlayState();}
}
function selectQuote(index, announce=true) {
  activeQuote = index;
  const quote = D.quotes[index];
  setEpisode(D.episodes[0],quote.start_ms/1000);
  $$("[data-source-text]").forEach(el => el.textContent=quote.text);
  $$("[data-source-time]").forEach(el => el.textContent=time(position));
  $$("[data-source-segment]").forEach(el => el.classList.toggle("active",Number(el.dataset.sourceSegment)===index));
  $$("[data-result]").forEach(el=>el.classList.toggle("focused",Number(el.dataset.result)===index));
  if (announce) toast(`已定位 ${time(position)}，点击播放器收听。`);
}
function openDetail(id) {
  const ep=D.episodes.find(e=>e.episode_id===id)||D.episodes[0];
  const dialog=$("#episode-dialog");
  $(".dialog-title",dialog).textContent=ep.short_title;
  $(".dialog-meta",dialog).textContent=`${ep.title} / ${minutes(ep)} / ${ep.published_at.slice(0,10)}`;
  $(".dialog-content",dialog).innerHTML=ep.episode_id===D.featured.episode_id ? D.quotes.map((quote,i)=>`<section class="dialog-quote"><p>${esc(quote.text)}</p><button class="quote-time" data-action="quote" data-index="${i}">${icon("play")}${time(quote.start_ms/1000)} · 定位原文</button></section>`).join("") : `<p>这集来自 The Real Python Podcast。可播放原始音频，或进入当前项目查看完整内容。</p><p class="dialog-meta">${esc(ep.title)}</p><button class="pill primary" data-action="play-episode" data-id="${esc(ep.episode_id)}">${icon("play")}播放本集</button>`;
  dialog.showModal();
}
document.addEventListener("click",event=>{
  const el=event.target.closest("[data-action],[data-nav],[data-interest],[data-result-tab]");
  if(!el)return;
  if(el.dataset.nav){showView(el.dataset.nav);return;}
  if(el.dataset.interest){activeInterest=el.dataset.interest; $$("[data-interest]").forEach(chip=>chip.setAttribute("aria-pressed",String(chip.dataset.interest===activeInterest)));renderEpisodes();return;}
  if(el.dataset.resultTab){resultTab=el.dataset.resultTab;$$("[data-result-tab]").forEach(tab=>tab.setAttribute("aria-selected",String(tab.dataset.resultTab===resultTab)));renderSearch();return;}
  switch(el.dataset.action){
    case "play":void play();break;
    case "play-episode":setEpisode(D.episodes.find(e=>e.episode_id===el.dataset.id)||D.episodes[0]);void play();break;
    case "quote":selectQuote(Number(el.dataset.index||0));if($("#episode-dialog").open)$("#episode-dialog").close();break;
    case "save":{
      const id=el.dataset.id||current.episode_id;
      if(saved.has(id))saved.delete(id);else saved.add(id);
      try{localStorage.setItem("podcastark.design.saved",JSON.stringify([...saved]));}catch{toast("浏览器未允许保存；本次选择仍然有效。");}
      renderEpisodes();renderSaved();toast(saved.has(id)?"已加入我的清单。":"已移出我的清单。");break;
    }
    case "detail":openDetail(el.dataset.id||D.featured.episode_id);break;
    case "close":$("#episode-dialog").close();break;
    case "skip":position=Math.max(0,Math.min(current.duration_sec,position+Number(el.dataset.seconds)));pendingSeek=position;if(audio.readyState)audio.currentTime=position;refreshPlayer();break;
    case "speed":{const speeds=[1,1.25,1.5,2];audio.playbackRate=speeds[(speeds.indexOf(audio.playbackRate)+1)%speeds.length];el.textContent=audio.playbackRate+"×";toast(`播放速度 ${audio.playbackRate}×`);break;}
    case "menu":document.body.classList.toggle("menu-open");el.setAttribute("aria-expanded",String(document.body.classList.contains("menu-open")));break;
    case "source":document.body.classList.toggle("source-open");break;
    case "source-close":document.body.classList.remove("source-open");break;
    case "explore":currentQuery="Python 内存管理";showView("search");toast("从本集原文开始探索。");break;
    case "copy":{const quote=D.quotes[activeQuote];const text=`${quote.text}\nThe Real Python Podcast · ${time(quote.start_ms/1000)}\nhttp://localhost:5173/episodes/${D.featured.episode_id}?t=${Math.floor(quote.start_ms/1000)}`;if(navigator.clipboard?.writeText)navigator.clipboard.writeText(text).then(()=>toast("已复制原文及时间戳。"),()=>toast("当前浏览器未允许复制，请在原文中手动选择。"));else toast("请在原文中选择文字进行复制。");break;}
    case "search-topic":currentQuery=el.dataset.query;showView("search");break;
  }
});
document.addEventListener("submit",event=>{
  if(!event.target.matches(".search-form"))return;
  event.preventDefault();
  currentQuery=$("input",event.target).value.trim();
  showView("search");
  $$(".search-form input").forEach(el=>el.value=currentQuery);
});
document.addEventListener("keydown",event=>{
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==="k"){event.preventDefault();const input=$$(".search-form input").find(el=>el.offsetParent);input?.focus();}
  if(event.key==="Escape")document.body.classList.remove("menu-open","source-open");
});
$("#player-range").addEventListener("input",event=>{position=Number(event.target.value);pendingSeek=position;if(audio.readyState)audio.currentTime=position;refreshPlayer();});
$("#volume")?.addEventListener("input",event=>{audio.volume=Number(event.target.value);});
audio.addEventListener("loadedmetadata",()=>{if(pendingSeek!==null){audio.currentTime=pendingSeek;pendingSeek=null;}});
audio.addEventListener("timeupdate",()=>{position=audio.currentTime;refreshPlayer();});
audio.addEventListener("play",updatePlayState);
audio.addEventListener("pause",updatePlayState);
audio.addEventListener("error",()=>toast("节目源暂时无法连接，请稍后重试。"));
$$("[data-source-segment]").forEach(el=>{
  const quote=D.quotes[Number(el.dataset.sourceSegment)];
  $("p",el).textContent=quote.text;
  $(".meta",el).textContent=time(quote.start_ms/1000);
});
renderEpisodes();renderSaved();renderSearch();selectQuote(0,false);refreshPlayer();
