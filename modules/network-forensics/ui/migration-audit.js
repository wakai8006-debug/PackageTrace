'use strict';
const parity=node('details'),paritySummary=node('summary','SniffMaster 逐项迁移核对（116 个接口）');parity.append(paritySummary);$('guideView').append(parity);
parity.addEventListener('toggle',async()=>{
 if(!parity.open||parity.dataset.loaded)return;
 try{
  const data=await (await fetch('rpc-parity.json')).json(),search=node('input'),only=node('input'),label=node('label','只看未接入 / 部分接入'),out=node('div',undefined,'table-scroll');only.type='checkbox';only.checked=true;label.prepend(only);search.placeholder='搜索功能或原接口名称';search.setAttribute('aria-label','搜索迁移功能');
  function draw(){const rows=data.items.filter(r=>(!only.checked||['未接入','部分接入'].includes(r.status))&&(r.rpc+' '+r.feature+' '+r.difference).toLowerCase().includes(search.value.toLowerCase()));const table=node('table',undefined,'capture-table');for(const r of rows){const tr=node('tr');tr.append(node('td',r.feature+'\n'+r.rpc),node('td',r.status),node('td',r.verification+'\n'+r.difference));table.append(tr)}out.replaceChildren(node('p',rows.length+' 项 · 状态不等同于全型号兼容','hint'),table)}
  search.oninput=draw;only.onchange=draw;parity.append(node('p',data.note,'hint'),search,label,out);parity.dataset.loaded='1';draw();
 }catch(e){alert(e.message)}
});
