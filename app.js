'use strict';
const $ = id => document.getElementById(id);
const screenImg = $('screen');
let socket, active = false, saved = '', pair = location.hash.slice(1);
let last = {x:0.5,y:0.5}, dragMode = false, pending = null;
let timer, touchTimer, noticeTimer, zoomed = false, fineWheel = false;
let turns = 0;
if (pair) history.replaceState(null, '', '/');
try {saved = localStorage.getItem('desk-device') || ''} catch {}
$('name').textContent = location.hostname.split('.')[0];

function credentials() {
  const skip = !!(pair || saved);
  $('secret').hidden = $('secretLabel').hidden = skip;
  $('saved').hidden = $('forget').hidden = !skip;
  $('saved').textContent = pair ? '已读取一次性配对码，请在两分钟内连接' : '已记住这台设备';
  $('trust').hidden = !!saved && !pair;
}
function forget() {
  pair = saved = '';
  try {localStorage.removeItem('desk-device')} catch {}
  credentials();
}
credentials();
$('forget').onclick = forget;
function send(data) {
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(data));
}
function tip(msg, hold=false) {
  clearTimeout(noticeTimer);
  $('notice').textContent = msg;
  $('notice').hidden = !msg;
  if (!hold) noticeTimer = setTimeout(() => $('notice').hidden = true, 2600);
}
function mode(value) {
  active = value;
  cancelPointer();
  dragMode = false;
  $('drag').classList.remove('chosen');
  $('drag').setAttribute('aria-pressed','false');
  $('control').textContent = value ? '停止控制' : '开启控制';
  $('state').textContent = value ? '控制中' : '仅查看';
  $('desk').classList.toggle('active', value);
  $('tools').hidden = !value;
  $('hint').hidden = value;
  $('typing').hidden = true;
  $('words').value = '';
  if (value) tip('双指滚动，轻触停下。放大后三指平移');
}
function fit() {
  const box = $('surface');
  const w = screenImg.naturalWidth, h = screenImg.naturalHeight;
  if (!w || !h) return;
  const scale = Math.min(box.clientWidth / (turns%2 ? h : w),
                         box.clientHeight / (turns%2 ? w : h));
  screenImg.style.width = w*scale+'px';
  screenImg.style.height = h*scale+'px';
  screenImg.style.transform = 'rotate('+turns*90+'deg)';
}
$('rotate').onclick = () => {
  cancelPointer();
  turns = (turns + 1) % 4;
  fit();
  if (zoomed) $('stage').scrollTo($('stage').clientWidth/2,$('stage').clientHeight/2);
  tip('画面已旋转 '+turns*90+'°');
};
new ResizeObserver(fit).observe($('surface'));
screenImg.onload = () => {fit(); URL.revokeObjectURL(screenImg.src); send({op:'ack'})};
screenImg.onerror = () => {if (screenImg.hasAttribute('src')) send({op:'ack'})};
let aiId = '', projectKey = '', submitted = false, conversation = '', draftKey = '';
let activeTurn = '', running = [], operate = false;
const drafts = new Map();
function browse(op,tid='') {
  $('chatHistory').disabled = true;
  if (op === 'aiThreads') $('chatHistory').textContent = '加载中…';
  else {
    $('aiStart').disabled = $('aiChoices').disabled = true;
    $('aiState').textContent = '正在读取对话…';
    for (const b of $('chatTools').children) b.disabled = true;
  }
  send({op,id:aiId,project:projectKey,conversation:tid});
}
$('chatNew').onclick = () => browse('aiNew');
$('chatHistory').onclick = () => browse('aiThreads');
$('chatLive').onclick = () => pickChat({id:aiId,threads:running,live:true});
$('chatEarlier').onclick = () => browse('aiEarlier');
$('chatLatest').onclick = () => browse('aiLatest');
$('chatClose').onclick = () => $('chatPicker').close();
$('chatSearch').oninput = e => {
  for (const b of $('chatList').children)
    b.hidden = !b.textContent.toLowerCase().includes(e.target.value.trim().toLowerCase());
};
function pickChat(msg) {
  if (msg.id !== aiId || $('ai').hidden) return;
  $('chatHeading').textContent = msg.live ? '进行中的电脑任务' : '历史对话';
  $('chatHistory').disabled = false;
  $('chatHistory').textContent = '历史对话';
  $('chatSearch').value = '';
  $('chatList').replaceChildren();
  if (!msg.threads.length) $('chatList').textContent = '当前项目还没有本地对话';
  for (const row of msg.threads) {
    const button = document.createElement('button'), date = document.createElement('small');
    button.textContent = (msg.live ? row.name+' · ' : row.active ? '进行中 · ' : '') + row.title;
    date.textContent = row.date;
    button.append(date);
    button.onclick = () => {
      $('chatPicker').close();
      if (aiId === msg.id) browse(msg.live?'aiFollow':'aiRead',row.id);
    };
    $('chatList').append(button);
  }
  $('chatPicker').showModal();
}
function aiMode(on) {
  mode(false);
  $('desk').classList.toggle('aiMode',on);
  $('ai').hidden = !on;
  if (on) screenImg.removeAttribute('src');
  $('aiStart').disabled = $('aiStop').disabled = true;
  $('aiState').textContent = '正在获取任务…';
  for (const id of ['aiPrompt','aiOutput','chatPast','chatList']) $(id).textContent = '';
  $('chatPicker').close();
  $('chatTools').hidden = true;
  $('aiChoices').replaceChildren();
  $('aiChoices').disabled = true;
  if (!on) {
    $('aiInput').value = '';
    drafts.clear();
    projectKey = conversation = draftKey = '';
  }
  submitted = false;
  aiId = '';
  activeTurn = '';
  running = [];
  operate = false;
  $('backAI').textContent = '看桌面';
}
function showTask(task,error) {
  if ($('ai').hidden) return;
  const input = $('aiInput').value.trim();
  if (submitted && !error && ((task.id !== aiId && task.prompt === input) ||
      (task.queued && task.queued === input))) $('aiInput').value = '';
  submitted = false;
  aiId = task.id;
  const choices = task.choices || [];
  conversation = task.conversation || '';
  activeTurn = task.activeTurn || '';
  running = task.running || [];
  const blocked = !!(task.busy || task.queued);
  operate = !!(conversation && task.liveSync);
  $('backAI').textContent = operate?'操作 Codex':'看桌面';
  const nextKey = task.selected+'/'+conversation;
  if (draftKey !== nextKey) {
    if (draftKey) drafts.set(draftKey,$('aiInput').value);
    projectKey = task.selected;
    draftKey = nextKey;
    $('aiInput').value = drafts.get(draftKey) || '';
    $('aiLog').scrollTop = 0;
  }
  if (!task.project) {
    drafts.clear();
    $('chatPicker').close();
    $('chatList').replaceChildren();
  }
  $('chatTools').hidden = !task.chatAllowed && !running.length;
  $('chatLive').hidden = !running.length;
  $('chatLive').textContent = '进行中 '+running.length;
  $('chatNew').hidden = $('chatHistory').hidden = !task.chatAllowed;
  $('chatHistory').textContent = '历史对话';
  for (const b of $('chatTools').children) b.disabled = blocked;
  $('chatEarlier').hidden = !task.earlier;
  $('chatLatest').hidden = !task.older;
  const select = $('aiChoices');
  const options = choices.map(p => new Option(p.name + (p.writable?'  ·  允许修改':'  ·  只读'),p.key));
  select.replaceChildren(...options);
  if (!options.length) select.add(new Option('尚未授权项目',''));
  select.value = projectKey;
  select.disabled = blocked || choices.length < 2;
  let status = task.older ? '回到最新后可继续' : task.status;
  if (task.title) status += '  ·  '+task.title;
  if (!task.chatAllowed) status += '  ·  历史对话需在电脑端开启';
  if (task.queued) status = '待发送 · '+task.queued+'  ·  '+status;
  if (task.syncError) status = '实时同步中断，重试中 · '+status;
  $('aiState').textContent = error || (task.project ? status : '请先断开连接，在电脑端「Codex 项目」中添加项目。');
  $('aiStart').disabled = !task.project || blocked || task.older;
  $('aiInput').disabled = !!task.older;
  $('aiStart').textContent = activeTurn?'完成后发送':conversation?'继续发送':'发送任务';
  $('aiInput').placeholder = activeTurn?'本轮正常完成后继续，最多等待 30 分钟':conversation?'继续这段对话…':'输入新任务';
  $('aiStop').disabled = !blocked && !activeTurn;
  $('aiStop').textContent = task.queued?'撤回':activeTurn?'操作':'停止';
  $('aiStop').onclick = activeTurn && !task.queued ? operateCodex : () => send({op:'aiStop',id:aiId});
  if ($('aiPrompt').textContent !== task.prompt) $('aiLog').scrollTop = 0;
  $('aiPrompt').textContent = task.prompt;
  $('aiOutput').textContent = task.output;
  if ($('chatPast').textContent !== (task.past || '')) {
    const log = $('aiLog');
    const follow = log.scrollTop + log.clientHeight >= log.scrollHeight-50;
    // Keep the original text selectable and never interpret conversation HTML.
    const history = document.createDocumentFragment();
    for (const part of (task.past || '').split(/^(你|Codex)(?=\n)/gm)) {
      if (part==='你' || part==='Codex') {
        const speaker=document.createElement('b');
        speaker.textContent=part;
        history.append(speaker);
      } else history.append(part);
    }
    $('chatPast').replaceChildren(history);
    if (task.older) log.scrollTop = 0;
    else if (follow || !activeTurn) log.scrollTop = log.scrollHeight;
  }
}
$('aiChoices').onchange = e => {
  if (e.target.value === projectKey) return;
  e.target.disabled = $('aiStart').disabled = true;
  send({op:'aiSelect',id:aiId,project:e.target.value});
};
$('openAI').onclick = () => {aiMode(true); send({op:'aiOpen'})};
function operateCodex() {
  if (confirm('打开这段对话、显示电脑主屏并开启控制？核对对话后可在 Codex 中补充指令、处理确认或停止任务。'))
    send({op:'aiOperate',id:aiId,project:projectKey,conversation});
}
$('backAI').onclick = () => {
  if (operate) return operateCodex();
  aiMode(false); send({op:'aiClose'});
};
$('leaveAI').onclick = () => socket?.close(1000);
$('aiForm').onsubmit = e => {
  e.preventDefault();
  const prompt = $('aiInput').value.trim();
  if (!prompt || $('aiStart').disabled) return;
  submitted = $('aiStart').disabled = $('aiChoices').disabled = true;
  send({op:activeTurn?'aiQueue':'aiStart', id:aiId, project:projectKey, conversation, turn:activeTurn, prompt});
};
$('aiStop').onclick = () => send({op:'aiStop', id:aiId});
$('login').onsubmit = e => {
  e.preventDefault();
  const aiOnly = e.submitter === $('connectAI');
  const secret = pair || saved || $('secret').value.trim();
  if (!secret) { $('error').textContent = '请先输入访问密钥'; return }
  if (socket) return;
  $('error').textContent = '';
  $('connectAI').disabled = $('connect').disabled = true;
  $(aiOnly?'connectAI':'connect').textContent = '正在连接…';
  const ws = socket = new WebSocket('wss://' + location.host + '/session');
  timer = setTimeout(() => ws.close(), 12000);
  let opened = false;
  ws.onopen = () => send({secret,remember:$('remember').checked,aiOnly});
  ws.onmessage = event => {
    if (typeof event.data !== 'string') {
      if (document.hidden || !$('ai').hidden) return;
      if ($('notice').dataset.locked) {tip(''); delete $('notice').dataset.locked}
      screenImg.src = URL.createObjectURL(new Blob([event.data], {type:'image/jpeg'}));
      return;
    }
    const msg = JSON.parse(event.data);
    if (msg.ok) {
      fineWheel = !!msg.fineWheel;
      $('stepped').hidden = !fineWheel;
      stepped = false;
      $('stepped').classList.remove('chosen');
      $('stepped').setAttribute('aria-pressed','false');
      clearTimeout(timer);
      opened = true;
      pair = $('secret').value = '';
      if (msg.token) {
        try {localStorage.setItem('desk-device',msg.token); saved = msg.token}
        catch {tip('浏览器未允许记住此设备')}
      }
      credentials();
      $('entry').hidden = true;
      $('desk').hidden = false;
      $('openAI').hidden = !msg.codex;
      if (aiOnly && !msg.codex) {
        $('error').textContent = '请升级电脑端至 2.3.0 或更高版本';
        ws.close(4004);
        return;
      }
      aiMode(aiOnly);
      send({op:'quality', value:Number($('quality').value)});
      if (document.hidden) send({op:'pause',value:true});
    } else if (msg.operate && !$('ai').hidden && !document.hidden) {
      aiMode(false);
      send({op:'aiClose'});
      mode(true);
      send({op:'control',value:true});
    } else if (msg.threads) {
      pickChat(msg);
    } else if (msg.ai) {
      showTask(msg.ai,msg.error);
    } else if (msg.locked) {
      screenImg.removeAttribute('src');
      mode(false);
      send({op:'control',value:false});
      tip('桌面不可用，请在电脑端解锁',true);
      $('notice').dataset.locked = '1';
    } else if (msg.denied) tip('Windows 拒绝了此次操作');
  };
  ws.onclose = e => {
    clearTimeout(timer);
    socket = null;
    aiMode(false);
    screenImg.removeAttribute('src');
    $('entry').hidden = false;
    $('desk').hidden = true;
    $('connectAI').disabled = $('connect').disabled = false;
    $('connect').textContent = '连接桌面';
    $('connectAI').textContent = 'Codex 任务';
    if (e.code === 4001) forget();
    $('error').textContent = ({
      4001:'密钥无效或配对码已过期，请重新输入。',
      4004:'请升级电脑端至 2.3.0 或更高版本',
      4003:'电脑端已断开连接。',4008:'尝试过多，请稍等一分钟再试。',
      4009:'已有设备连接，请先断开原设备。',1000:'连接已结束。'
    })[e.code] || (opened ? '连接中断，请重新连接。' : '无法连接，请检查 Tailscale 和电脑端状态。');
    tip('');
    if (document.fullscreenElement) document.exitFullscreen();
  };
};
$('control').onclick = () => {
  mode(!active);
  send({op:'control',value:active});
};
$('leave').onclick = () => socket?.close(1000);
$('quality').onchange = e => send({op:'quality',value:Number(e.target.value)});
$('zoom').onclick = () => {
  cancelPointer();
  zoomed = !zoomed;
  $('surface').classList.toggle('zoom', zoomed);
  $('zoom').textContent = zoomed ? '适应' : '放大';
  if (zoomed) {
    tip(active ? '双指滚动，三指平移画面' : '滑动查看放大区域');
    const stage = $('stage');
    stage.scrollTo(stage.clientWidth/2, stage.clientHeight/2);
  }
};
$('full').hidden = !document.fullscreenEnabled;
$('full').onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $('desk').requestFullscreen();
  } catch {tip('当前浏览器不支持全屏')}
};
document.onfullscreenchange = () => $('full').textContent = document.fullscreenElement ? '全屏退出' : '全屏';
document.onvisibilitychange = () => {
  if ($('desk').hidden) return;
  mode(false);
  send({op:'pause', value:document.hidden});
  if (document.hidden) screenImg.removeAttribute('src');
};
window.onpagehide = () => socket?.close(1000);

function position(e) {
  const r = screenImg.getBoundingClientRect();
  const clamp = n => Math.max(0, Math.min(1,n));
  const u = clamp((e.clientX-r.left)/r.width), v = clamp((e.clientY-r.top)/r.height);
  return [{x:u,y:v},{x:v,y:1-u},{x:1-u,y:1-v},{x:1-v,y:u}][turns];
}
const points = new Map();
let gesture, moving, glideFrame, touchFrame, stepped=false;
$('stepped').onclick = () => {
  cancelPointer();
  stepped = !stepped;
  $('stepped').classList.toggle('chosen',stepped);
  $('stepped').setAttribute('aria-pressed',String(stepped));
  tip(stepped ? '已切换到整格滚轮' : '已恢复平滑滚动');
};
function stopScroll() {
  cancelAnimationFrame(glideFrame);
  cancelAnimationFrame(touchFrame);
  glideFrame = touchFrame = 0;
}
function roll(g, distance) {
  if (!active || (g.horizontal && !fineWheel)) return;
  const quantum = fineWheel && !stepped ? 15 : 120;
  g.remainder += distance * 120/32;
  let delta = Math.trunc(g.remainder/quantum)*quantum;
  if (!delta) return;
  g.remainder -= delta;
  delta = Math.max(-1200,Math.min(1200,delta));
  if (!g.anchored) {
    last = g.anchor;
    send({op:'move',...last});
    g.anchored = true;
  }
  send(fineWheel ? {op:'wheel',delta,horizontal:g.horizontal} : {op:'wheel',steps:delta/120});
}
function touchSample() {
  touchFrame = 0;
  const g = gesture;
  if (!g?.start || points.size !== g.start.length) return;
  const events = [...points.values()];
  const shifts = events.map((e,i)=>[e.clientX-g.start[i].clientX,e.clientY-g.start[i].clientY]);
  const mean = i => shifts.reduce((sum,p)=>sum+p[i],0)/shifts.length;
  if (points.size===3) {
    if (zoomed) $('stage').scrollTo(g.left-mean(0),g.top-mean(1));
    return;
  }
  if (points.size!==2) return;
  // Convert device motion into the original desktop axes before locking.
  const [[ax,ay],[bx,by]] = shifts.map(([x,y])=>[[x,y],[y,-x],[-x,-y],[-y,x]][turns]);
  const dx=(ax+bx)/2, dy=(ay+by)/2;
  if (!g.locked) {
    g.horizontal = Math.abs(dx)>Math.abs(dy)*1.25;
    const [a,b] = g.horizontal ? [ax,bx] : [ay,by];
    if (Math.abs(a+b)<12 || a*b<=0 || Math.min(Math.abs(a),Math.abs(b))<2) return;
    g.locked = true;
  }
  const now = Math.max(...events.map(e=>e.timeStamp));
  const pos = g.horizontal ? -dx : dy, distance = pos-g.last;
  const dt = now-g.stamp, v = distance/Math.max(8,dt);
  g.speed = dt>80 || g.speed*v<0 ? v : .55*g.speed+.45*v;
  g.last = pos;
  g.stamp = now;
  roll(g,distance);
}
function glide(g,stamp) {
  if (!g.anchored || stamp-g.stamp>=70 || Math.abs(g.speed)<=.42 || Math.abs(g.last)<22) return;
  let speed = Math.max(-1.6,Math.min(1.6,g.speed));
  const end = stamp+300;
  function tick(now) {
    glideFrame = 0;
    if (!active || now>=end || now-stamp>80) return;
    const decay = Math.exp(-Math.max(0,now-stamp)/82);
    roll(g,speed*82*(1-decay));
    speed *= decay;
    stamp = now;
    if (Math.abs(speed)>=.05) glideFrame = requestAnimationFrame(tick);
  }
  glideFrame = requestAnimationFrame(tick);
}
function cancelPointer() {
  stopScroll();
  clearTimeout(touchTimer);
  if (pending?.down) send({op:'up',...last});
  points.clear();
  pending = gesture = moving = null;
}
function move(pos) {
  if (!moving) requestAnimationFrame(() => {
    if (moving && active) send({op:'move',...moving});
    moving = null;
  });
  moving = pos;
}
screenImg.oncontextmenu = e => e.preventDefault();
screenImg.onpointerdown = e => {
  if (!active) return;
  e.preventDefault();
  screenImg.setPointerCapture(e.pointerId);
  points.set(e.pointerId, e);
  const stopping = glideFrame;
  stopScroll();
  if (points.size > 1) {
    clearTimeout(touchTimer);
    if (pending?.down) send({op:'up',...last});
    pending = moving = null;
    const start = [...points.values()], [a,b] = start;
    gesture = {start,anchor:position({clientX:(a.clientX+b.clientX)/2,clientY:(a.clientY+b.clientY)/2}),
      left:$('stage').scrollLeft,top:$('stage').scrollTop,stamp:e.timeStamp,last:0,speed:0,remainder:0};
    return;
  }
  if (stopping && e.pointerType==='touch') return;
  last = position(e);
  const down = e.pointerType === 'mouse' && e.button === 0 || dragMode;
  pending = {down,start:e,op:e.button === 2 ? 'right' : 'click'};
  if (down) send({op:'down',...last});
  else if (e.pointerType === 'touch') touchTimer = setTimeout(() => {
    if (pending) {send({op:'right',...last}); pending = null}
  },550);
};
screenImg.onpointermove = e => {
  if (!active) return;
  const prev = points.get(e.pointerId);
  if (prev) points.set(e.pointerId, e);
  if (gesture) {
    if (prev && !touchFrame && gesture.start) touchFrame=requestAnimationFrame(touchSample);
    return;
  }
  if (e.pointerType !== 'mouse' && !pending) return;
  last = position(e);
  if (pending && Math.hypot(e.clientX-pending.start.clientX,e.clientY-pending.start.clientY)>8) {
    clearTimeout(touchTimer);
    pending.moved = true;
  }
  if (pending?.down || e.pointerType === 'mouse' || pending?.moved) move(last);
};
screenImg.onpointerup = e => {
  if (!active) return;
  if (gesture?.start) {
    if (touchFrame) {
      cancelAnimationFrame(touchFrame);
      touchSample();
    }
    glide(gesture,e.timeStamp);
    gesture.start = null;
  }
  points.delete(e.pointerId);
  if (gesture) {if (!points.size) gesture=false; return}
  clearTimeout(touchTimer);
  moving = null;
  if (!pending) return;
  last = position(e);
  if (pending.down) send({op:'up',...last});
  else if (!pending.moved) send({op:pending.op,...last});
  pending = null;
};
screenImg.onpointercancel = cancelPointer;
window.onblur = cancelPointer;
screenImg.addEventListener('wheel', e => {
  if (!active || e.ctrlKey) return;
  stopScroll();
  e.preventDefault();
  send({op:'move',...position(e)});
  send({op:'wheel',steps:-Math.sign(e.deltaY)});
},{passive:false});
$('drag').onclick = () => {
  dragMode = !dragMode;
  $('drag').classList.toggle('chosen',dragMode);
  $('drag').setAttribute('aria-pressed',String(dragMode));
  tip(dragMode ? '已开启单指拖动' : '已恢复轻点');
};
$('keys').onclick = e => {
  if (!active) return;
  const {code,mod,op} = e.target.dataset;
  if (code) send({op:'key',code,alt:mod==='alt',ctrl:mod==='ctrl'});
  if (op) send({op,...last});
};
$('type').onclick = () => {$('typing').hidden=false; $('words').focus()};
$('closeText').onclick = () => $('typing').hidden = true;
$('typing').onsubmit = e => {
  e.preventDefault();
  if (active && $('words').value) send({op:'text',text:$('words').value});
  $('words').value = '';
};
document.addEventListener('keydown', e => {
  if (!active || e.target.matches('input,select') || e.metaKey || e.isComposing) return;
  if (!/^(Key[A-Z]|Digit\d|F([1-9]|1[0-2])|Arrow(Up|Down|Left|Right)|Backspace|Tab|Enter|Escape|Space|PageUp|PageDown|End|Home|Insert|Delete|Minus|Equal|Comma|Period|Slash|Semicolon|Quote|BracketLeft|BracketRight|Backslash|Backquote)$/.test(e.code)) return;
  e.preventDefault();
  send({op:'key',code:e.code,ctrl:e.ctrlKey,shift:e.shiftKey,alt:e.altKey});
});
