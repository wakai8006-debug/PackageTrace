import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve('modules/telegram-forensics/frontend/node_modules');
const output=path.resolve('modules/telegram-forensics/third-party-licenses/frontend');
fs.mkdirSync(output,{recursive:true});
const inventory=[];
function scan(folder){for(const entry of fs.readdirSync(folder,{withFileTypes:true})){if(!entry.isDirectory()||entry.name.startsWith('.'))continue;const full=path.join(folder,entry.name);if(entry.name.startsWith('@')){scan(full);continue}const manifest=path.join(full,'package.json');if(!fs.existsSync(manifest))continue;const p=JSON.parse(fs.readFileSync(manifest,'utf8'));inventory.push({name:p.name,version:p.version,license:p.license||''});const destination=path.join(output,(p.name||entry.name).replaceAll('/','_'));fs.mkdirSync(destination,{recursive:true});for(const file of fs.readdirSync(full)){if(/^(licen[cs]e|copying|notice)/i.test(file)&&fs.statSync(path.join(full,file)).isFile())fs.copyFileSync(path.join(full,file),path.join(destination,file))}}}
scan(root);fs.writeFileSync(path.join(output,'inventory.json'),JSON.stringify(inventory,null,2));
fs.copyFileSync('modules/telegram-forensics/frontend/src/assets/telegram-tgme-pattern.SOURCE.md',path.join(output,'telegram-pattern-SOURCE.md'));
