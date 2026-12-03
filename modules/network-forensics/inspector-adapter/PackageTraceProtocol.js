// Select a pinned public WebKit protocol closest to the connected iOS.
(() => {
 const available=window.packageTraceVersions;
 if(!Array.isArray(available)||!available.length)throw Error('请先准备公开 WebKit 资源');
 const version=new URLSearchParams(location.search).get('version')||'18.4';
 const numbers=v=>v.split('.').map(Number),wanted=numbers(version);
 let selected=available[0];
 if(!/^\d+(\.\d+){0,3}$/.test(version)||wanted[0]<13)throw Error('此完整检查器需要 iOS 13 或以上的协议定义');
 for(const v of available){const n=numbers(v);if(n[0]<wanted[0]||(n[0]===wanted[0]&&n[1]<=(wanted[1]||0)))selected=v}
 Object.defineProperty(InspectorFrontendHost,'backendCommandsURL',{value:'Protocol/Legacy/iOS/'+selected+'/InspectorBackendCommands.js'});
 const chosen=numbers(selected);
 window.packageTraceProtocol={version,selected,olderDefinition:wanted[0]>chosen[0]||(wanted[0]===chosen[0]&&(wanted[1]||0)>chosen[1])};
})();
