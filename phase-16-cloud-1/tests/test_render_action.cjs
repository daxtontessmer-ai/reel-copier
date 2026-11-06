const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
let script=fs.readFileSync(path.join(__dirname,'../web/simple.html'),'utf8').split('<script>')[1].split('</script>')[0];
script=script.slice(0,script.indexOf("$('templates').onchange="));
const nodes=new Map(),context=vm.createContext({document:{getElementById(id){if(!nodes.has(id))nodes.set(id,{style:{},classList:{toggle(){}},pause(){}});return nodes.get(id)}},cancelAnimationFrame(){},sessionStorage:{setItem(){}},setTimeout,clearTimeout,console});
vm.runInContext(script,context);
(async()=>{await vm.runInContext(`(async()=>{
 T={fps:30,slots:[{id:1,start:0,end:90,fill:{path:'media/a.mp4',in:12,pretimed:true}},{id:2,start:90,end:180,fill:null}]};tid='test';media=[{path:'media/a.mp4',d:30}];
 controls();if($('render').disabled||!$('render').textContent.includes('Fill 1'))throw Error('Render must offer explicit auto-fill');
 saveDraft=async()=>true;drawTracks=()=>{};syncScene=()=>{};watch=async()=>{};
 let calls=[];api=async(url,options)=>{calls.push(url);if(url.endsWith('/assign')){if(!JSON.parse(options.body).keep)throw Error('Existing trims not protected');return {job:'assign1'}}if(url.includes('/api/job/'))return {state:'done'};if(url.endsWith('/render'))return {job:'render1'};return {...T,slots:[T.slots[0],{...T.slots[1],fill:{path:'media/a.mp4',in:20}}]}};
 await renderReel();if(!calls.some(x=>x.endsWith('/render')))throw Error('Render not started after assignment');if(T.slots[0].fill.in!==12)throw Error('Manual trim changed');if(busy)throw Error('Busy state not released');
 })()`,context);console.log('PASS: incomplete timeline offers fill-and-render; keep=true; render follows assignment; manual trim retained; controls released');})().catch(e=>{console.error(e);process.exit(1)});
