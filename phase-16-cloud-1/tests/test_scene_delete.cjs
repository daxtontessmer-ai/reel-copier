const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../web/simple.html'),'utf8');
let script=html.split('<script>')[1].split('</script>')[0];
script=script.slice(0,script.indexOf("$('templates').onchange="));
const nodes=new Map();function node(){return {textContent:'',style:{},value:'',dataset:{},classList:{toggle(){}},pause(){},removeAttribute(){},load(){}}}
const context=vm.createContext({console,URL,URLSearchParams,document:{getElementById:id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)}},location:{search:''},matchMedia:()=>({matches:false}),cancelAnimationFrame(){},setTimeout,clearTimeout});
vm.runInContext(script,context);
vm.runInContext(`
const make=()=>({fps:10,fps_num:10,fps_den:1,n_frames:35,duration:3.5,slots:[
 {index:0,id:11,start:0,end:10,fill:{path:'media/a.mp4',in:0,pretimed:true}},
 {index:1,id:12,start:10,end:15,fill:{path:'media/b.mp4',in:0,pretimed:true}},
 {index:2,id:13,start:15,end:25,fill:{path:'media/c.mp4',in:0,pretimed:true}},
 {index:3,id:14,start:25,end:35,fill:null}],
 groups:[{name:'g',slots:[0,1,2,3]}],
 transitions:[{start:9,end:10,from_slot:0,to_slot:1},{start:24,end:25,from_slot:2,to_slot:3}],
 timeline:[{type:'cut',start:10,end:11,from_slot:0,to_slot:1},{type:'dissolve',start:24,end:25,from_slot:2,to_slot:3}],
 fx:[{type:'flash',start:6,end:7}],text:[{start:12,end:20,text:'kept at absolute time'}]});
T=make();baseline=copy(T);let x=deleteTimelineScene(T,1);
if(x.slots.length!==3||x.slots[0].end!==13||x.slots[1].start!==13)throw Error('odd interior split');
if(x.slots[0].frames!==13||x.slots[1].frames!==12||x.slots[2].end!==35||x.n_frames!==35)throw Error('duration changed');
if(!x.slots[0].needs_retrim||!x.slots[1].needs_retrim)throw Error('extended footage was not flagged');
if(x.slots.map(s=>s.id).join(',')!=='11,13,14'||x.slots.map(s=>s.index).join(',')!=='0,1,2')throw Error('stable IDs or indices incorrect');
if(x.transitions.length!==1||x.transitions[0].from_slot!==1||x.transitions[0].to_slot!==2)throw Error('transition references not remapped');
if(x.groups[0].slots.join(',')!=='0,1,2'||x.text[0].start!==12||x.fx[0].start!==6)throw Error('groups or effect anchors changed');
let first=deleteTimelineScene(T,0),last=deleteTimelineScene(T,3);
if(first.slots[0].start!==0||first.slots[0].end!==15)throw Error('first scene allocation');
if(last.slots[2].end!==35||last.slots[2].start!==15)throw Error('last scene allocation');
let rejected=false;try{deleteTimelineScene({...T,slots:[T.slots[0]]},0)}catch{rejected=true}if(!rejected)throw Error('last scene deletion accepted');
T=x;structuralDraft=true;dirty=true;let latest=copy(baseline);latest.words_script='concurrent words';let saved=mergeDraft(latest);
if(saved.slots.length!==3||saved.words_script!=='concurrent words'||!saved.slots[0].needs_retrim)throw Error('scene deletion not persisted');
let changed=copy(baseline);changed.transitions[0].end++;rejected=false;try{mergeDraft(changed)}catch{rejected=true}if(!rejected)throw Error('concurrent transition change not rejected');
T=make();baseline=copy(T);draft=new Map();active=1;dirty=false;structuralDraft=false;deleteUndo=[];
drawBin=()=>{};drawTrim=()=>{};drawTracks=()=>{};syncScene=()=>{};controls=()=>{};
deleteScene();if(T.slots.length!==3||deleteUndo.length!==1)throw Error('delete action failed');undoSceneDelete();
if(T.slots.length!==4||T.slots[1].id!==12||T.slots[0].end!==10||!dirty)throw Error('undo failed');
`,context);
assert(html.includes('id="deleteScene"')&&html.includes('id="undoDelete"'));
console.log('PASS: first/interior/last allocation, odd frames, duration, footage flags, transitions, groups, effect anchors, save conflicts, and undo');
