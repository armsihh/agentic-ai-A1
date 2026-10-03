const $=id=>document.getElementById(id);
let session=crypto.randomUUID(),count=0;
function message(role,text){const p=document.createElement('article');p.className=role;p.textContent=role+': '+text;$('messages').append(p);p.scrollIntoView({block:'nearest'});}
function renderWarnings(warnings){
	const el=$('warning');
	if(warnings&&warnings.length){el.hidden=false;el.textContent='⚠ '+warnings.join(' | ');}
	else{el.hidden=true;el.textContent='';}
}
function renderTokens(metrics){
	if(!metrics){$('tokens').textContent='Model usage: no run yet.';return;}
	const calls=metrics.model_calls||0;
	if(calls===0){$('tokens').textContent='Model usage: 0 model calls this run (local fallback policy decided every step).';return;}
	const inTok=metrics.input_tokens==null?'?':metrics.input_tokens;
	const outTok=metrics.output_tokens==null?'?':metrics.output_tokens;
	const cost=metrics.estimated_cost_usd==null?'n/a':('$'+metrics.estimated_cost_usd.toFixed(6));
	$('tokens').textContent=`Model usage: ${calls} call(s) · tokens in/out ${inTok}/${outTok} · est. cost ${cost} · latency ${Math.round(metrics.latency_ms||0)}ms`;
}
async function init(){try{const r=await fetch('/models');if(!r.ok)throw Error('Models unavailable');const data=await r.json();for(const m of data.models){const o=document.createElement('option');o.value=m;o.textContent=m;$('model').append(o);}}catch(e){$('status').textContent=e.message;$('send').disabled=true;}}
$('chat').onsubmit=async e=>{e.preventDefault();const task=$('task').value.trim();if(!task)return;const note=$('external').value.trim();message('user',task);$('send').disabled=true;$('reset').disabled=true;$('status').textContent='Running…';$('trace').textContent='Waiting for result…';$('observations').textContent='Waiting for result…';renderWarnings([]);try{const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_id:session,task,model:$('model').value,external_context:note?[{source:'browser-note',content:note,trust:'untrusted'}]:[]})});const data=await r.json();if(!r.ok)throw Error(JSON.stringify(data.detail));message('agent',data.final_response);count+=2;$('memory').textContent=count+' messages exchanged; server retains at most 12';$('status').textContent=data.status+' · '+data.stop_reason+' · '+data.steps+' steps';$('trace').textContent=JSON.stringify(data.tool_calls,null,2);$('observations').textContent=JSON.stringify(data.events,null,2);renderTokens(data.metrics);renderWarnings(data.warnings);$('task').value='';}catch(e){$('status').textContent='Error: '+e.message;}finally{$('send').disabled=false;$('reset').disabled=false;}};
$('reset').onclick=async()=>{try{const r=await fetch('/chat/'+session,{method:'DELETE'});if(!r.ok)throw Error('Reset failed');session=crypto.randomUUID();count=0;$('messages').replaceChildren();$('memory').textContent='0 messages in this chat';$('external').value='';$('task').value='';$('status').textContent='Idle';$('trace').textContent='No tool calls yet.';$('observations').textContent='No observations yet.';renderTokens(null);renderWarnings([]);}catch(e){$('status').textContent=e.message;}};
init();
