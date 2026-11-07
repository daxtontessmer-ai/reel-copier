"""Create AAC browser previews without modifying camera originals.
Usage: python tools/prepare_browser_previews.py /path/to/templates/template-id
Video is stream-copied; audio is converted. Files stay inside the local template.
"""
import json, os, pathlib, subprocess, sys

def prepare(folder):
    folder=pathlib.Path(folder); out=folder/'browser-previews';out.mkdir(exist_ok=True)
    for source in (folder/'media').iterdir():
        if source.suffix.lower() not in ('.mp4','.mov','.m4v'):continue
        target=out/(source.name+'.mp4')
        if target.exists() and target.stat().st_mtime>=source.stat().st_mtime:continue
        info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(source)]))
        videos=[s for s in info['streams'] if s['codec_type']=='video']
        if not videos:continue
        video_args=['-c:v','copy'] if videos[0].get('codec_name')=='h264' and videos[0].get('pix_fmt')=='yuv420p' else ['-c:v','libx264','-preset','fast','-pix_fmt','yuv420p']
        temp=target.with_suffix('.partial.mp4')
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(source),'-map','0:v:0','-map','0:a:0?',*video_args,'-c:a','aac','-b:a','160k','-movflags','+faststart',str(temp)],check=True)
        os.replace(temp,target)
        print('Prepared',source.name,flush=True)
if __name__=='__main__':prepare(sys.argv[1])
