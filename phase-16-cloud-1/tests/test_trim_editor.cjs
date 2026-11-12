// Pure draft/trim tests. No server, user files, templates, or render jobs are touched.
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../web/simple.html'),'utf8');
let script=html.split('<script>')[1].split('</script>')[0];
script=script.slice(0,script.indexOf("$('templates').onchange="));
const nodes=new Map();const node=()=>({textContent:'',style:{},value:'',dataset:{},classList:{toggle(){}},pause(){},removeAttribute(){},load(){}});
const context=vm.createContext({console,URL,document:{getElementById:id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)}},cancelAnimationFrame(){},setTimeout,clearTimeout});
vm.runInContext(script,context);
vm.runInContext(`
T={fps:30,slots:[{id:1,start:0,end:90,fill:null},{id:2,start:90,end:150,fill:null}],media_files:['source.mp4'],last_render:'old.mp4'};
baseline=copy(T);selected={path:'media/source.mp4',name:'source',d:30};active=0;start=29;
drawTrim(); if(start!==27)throw Error('End-of-source clamp failed');
if(duration(shot())!==3)throw Error('30-second clip to exact 3-second slot failed');
selected.d=2; if(canUse())throw Error('Short source accepted'); selected.d=30;
draft.set('1',{path:selected.path,in:12,pretimed:true});
let latest=copy(T); latest.last_render='new.mp4';latest.words_script='concurrent words';
let merged=mergeDraft(latest);
if(merged.last_render!=='new.mp4'||merged.words_script!=='concurrent words')throw Error('Unrelated concurrent settings lost');
if(merged.slots[0].fill.in!==12||!merged.slots[0].fill.pretimed)throw Error('Exact trim not persisted');
if(merged.media_files!==undefined)throw Error('Read-only media list saved');
let conflicts=0;
for (let alter of [x=>x.slots[0].fill={path:'other'},x=>x.slots[0].end=80,x=>x.fps=25]){let changed=copy(T);alter(changed);try{mergeDraft(changed)}catch{conflicts++}}
if(conflicts!==3)throw Error('Concurrent slot/cut/fps change not rejected');
T.fps=29.97; if(Math.abs(duration(shot())-90/29.97)>1e-9)throw Error('Fractional FPS duration rounded');
`,context);
assert(html.includes('id="originalTrack"')&&html.includes('id="remakeTrack"'));
console.log('PASS: exact duration, EOF clamp, short-source rejection, draft persistence, unrelated concurrent fields, slot/cut/fps conflicts, fractional fps, both timeline tracks');
