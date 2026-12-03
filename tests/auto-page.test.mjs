import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const source=await readFile(new URL('../modules/package-acquire/browser/PackageAcquire.Browser.Wpf/AutoPage.js',import.meta.url),'utf8');
function page(elements,platform='android',used=[],challenge=false){
 const clicked=[];
 const nodes=elements.map((e,i)=>({innerText:e.label,href:e.href||'',disabled:e.disabled,getAttribute:()=>null,getBoundingClientRect:()=>({width:e.hidden?0:100,height:35}),closest:()=>e.sensitive?{querySelector:()=>({})}:null,click:()=>clicked.push(i)}));
 const sandbox={location:{href:'https://fixture.invalid/'},getComputedStyle:()=>({visibility:'visible',display:'block',opacity:'1'}),document:{querySelectorAll:selector=>selector.startsWith('input[type=password]')?(challenge?[nodes[0]]:[]):nodes}};
 const result=vm.runInNewContext(source,sandbox)(platform,used);return {result,clicked};
}
assert.deepEqual(page([{label:'立即下载'}]).clicked,[0]);
assert.deepEqual(page([{label:'安卓下载'},{label:'苹果下载'}],'ios').clicked,[1]);
assert.deepEqual(page([{label:'安卓下载'},{label:'苹果下载'}],'android').clicked,[0]);
assert.equal(page([{label:'下载线路一'},{label:'下载线路二'}]).result.state,'ambiguous');
assert.equal(page([{label:'登录并下载'},{label:'购买并下载'},{label:'去信任'}]).result.state,'waiting');
assert.equal(page([{label:'下载',sensitive:true}]).result.state,'waiting');
assert.equal(page([{label:'下载'}],'android',[],true).result.state,'interaction');
assert.equal(page([{label:'下载',hidden:true},{label:'下载',disabled:true}]).result.state,'waiting');
const once=page([{label:'安装'}]);assert.equal(page([{label:'安装'}],'android',[once.result.key]).result.state,'waiting');
assert.deepEqual(page([{label:'iOS 安装',href:'itms-services://?action=download-manifest&url=https%3A%2F%2Ffixture.invalid%2Fa.plist'}],'ios').clicked,[0]);
console.log('PASS 10 automatic page decisions: platform matching, ambiguity, sensitive forms, challenge, visibility and no repeated click');
