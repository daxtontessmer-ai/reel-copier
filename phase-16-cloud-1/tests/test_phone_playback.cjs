const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../web/simple.html'),'utf8');
const fullScript=html.split('<script>')[1].split('</script>')[0];
let script=fullScript.slice(0,fullScript.indexOf("$('templates').onchange="));
script+='\n'+fullScript.match(/function syncAudio\(\)\{[^\n]+/)[0];
const nodes=new Map();
function node(){
  const listeners=new Map();
  return {textContent:'',style:{setProperty(){}},value:'',dataset:{},duration:10,currentTime:0,readyState:0,paused:true,volume:1,muted:false,defaultMuted:false,
    classList:{toggle(){}},pause(){this.paused=true},play(){this.paused=false;return Promise.resolve()},removeAttribute(){},load(){},
    addEventListener(type,fn){listeners.set(type,fn)},removeEventListener(type,fn){if(listeners.get(type)===fn)listeners.delete(type)},emit(type){listeners.get(type)?.()}};
}
const document={documentElement:{style:{setProperty(){}}},getElementById:id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)}};
const context=vm.createContext({console,URL,URLSearchParams,document,location:{search:''},matchMedia:()=>({matches:false}),cancelAnimationFrame(){},setTimeout,clearTimeout});
vm.runInContext(script,context);
vm.runInContext(`
const video=$('source');setVideo(video,'/one.mp4');
const first=seek(video,2),second=seek(video,7);video.readyState=1;video.emit('loadedmetadata');
if(video.currentTime!==7)throw Error('latest queued seek did not win');
const before=playGeneration;pause();if(playGeneration!==before+1)throw Error('pause did not cancel pending playback');
$('originalSound').checked=true;$('clipSound').checked=false;syncAudio();
if($('original').muted||$('original').volume!==1)throw Error('original audio control failed');
if(!$('remake').muted||$('remake').volume!==0||!$('source').defaultMuted)throw Error('clip audio control failed');
`,context);
assert(html.includes('viewport-fit=cover'));
assert(html.includes('visualViewport?.addEventListener'));
assert(html.includes("runGeneration!==playGeneration"));
console.log('PASS: latest-seek queue, playback cancellation, independent audio controls, safe-area viewport, visual viewport resize');
