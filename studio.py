from pathlib import Path
import wave, re
import subprocess, tempfile, shutil, textwrap, os, threading, queue
import tkinter as tk
from tkinter import filedialog, messagebox

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'output'


def run(*args, cwd):
    p = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode:
        raise RuntimeError(p.stdout.decode(errors='replace')[-800:])


def stamp(ms):
    seconds, frac = divmod(ms, 1000)
    minutes, sec = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f'{hour:02}:{minute:02}:{sec:02},{frac:03}'


def captions(script):
    pages = []
    for chunk in re.split(r'(?<=[。！？；!?])|\n+', script):
        lines = textwrap.wrap(chunk.strip(), 16)
        pages.extend('\n'.join(lines[i:i+2]) for i in range(0,len(lines),2))
    return pages


def combine(d, count):
    ends = []
    with wave.open(str(d/'voice.wav'), 'wb') as out:
        for i in range(count):
            part = d/f'{i}.wav'
            with wave.open(str(part), 'rb') as src:
                if not i:
                    out.setparams(src.getparams())
                out.writeframes(src.readframes(src.getnframes()))
                ends.append(round(1000*out.getnframes()/out.getframerate()))
            part.unlink()
    return ends


import sys

MODEL = ROOT / 'runtime' / 'SadTalker'
PYTHON = ROOT / 'runtime' / 'env' / 'Scripts' / 'python.exe'
REV = 'ede53c597821f74383b1e5d4d217b1a18d36197d'


def install():
    import struct
    if sys.version_info[:2] != (3,10) or struct.calcsize('P') != 8:
        raise RuntimeError('需要 64 位 Python 3.10')
    for name in ['git','ffmpeg','ffprobe','curl.exe']:
        if not shutil.which(name):
            raise RuntimeError('缺少 '+name)
    def call(*args, cwd=ROOT):
        subprocess.run(args, cwd=cwd, check=True)
    MODEL.parent.mkdir(exist_ok=True)
    if not MODEL.exists():
        call('git','clone','--no-checkout','https://github.com/OpenTalker/SadTalker.git',MODEL)
    call('git','checkout','--detach',REV,cwd=MODEL)
    call(sys.executable,'-m','venv',PYTHON.parent.parent)
    pip = [PYTHON,'-m','pip','install','--no-cache-dir']
    call(*pip,'pip==24.3.1','setuptools==75.6.0','wheel==0.45.1')
    call(*pip,'torch==2.5.1','torchvision==0.20.1','torchaudio==2.5.1',
         '--index-url','https://download.pytorch.org/whl/cu121')
    req = MODEL.parent/'local.txt'
    lines=(MODEL/'requirements.txt').read_text(encoding='utf8').splitlines()
    lines=['joblib==1.3.2' if x.strip()=='joblib==1.1.0' else x for x in lines]
    req.write_text('\n'.join(x for x in lines if not x.startswith('gradio'))+'\n',encoding='utf8')
    call(*pip,'numpy==1.23.4','opencv-python==4.10.0.84','numba==0.58.1',
         'scikit-learn==1.2.2','Pillow==9.5.0','matplotlib==3.7.5','torch==2.5.1','torchvision==0.20.1','-r',req)
    call(PYTHON,'inference.py','--help',cwd=MODEL)
    base='https://github.com/'
    release='OpenTalker/SadTalker/releases/download/v0.0.2-rc/'
    files=[release+f'SadTalker_V0.0.2_{size}.safetensors' for size in (256,512)]
    files += [release+'mapping_'+v+'-model.pth.tar' for v in ('00109','00229')]
    files += ['xinntao/facexlib/releases/download/v0.1.0/'+n+'.pth'
              for n in ('alignment_WFLW_4HG','detection_Resnet50_Final')]
    for url in files:
        dest=MODEL/('checkpoints' if url.startswith(release) else 'gfpgan/weights')/url.split('/')[-1]
        dest.parent.mkdir(parents=True,exist_ok=True)
        if not dest.exists():
            tmp=dest.with_suffix('.part')
            call('curl.exe','-fL','--retry','3',base+url,'-o',tmp)
            if tmp.stat().st_size<100000:
                raise RuntimeError('下载不完整 '+url)
            tmp.replace(dest)
    call(PYTHON,'-c','import torch; print("CUDA available:",torch.cuda.is_available())')
    print('Setup complete. Open Start.bat')


def animate(d,photo,audio,mode,notify):
    if not PYTHON.exists():
        raise RuntimeError('请先运行 Install-B.bat 安装动态模型')
    run('ffmpeg','-v','error','-i',photo,'-vf',"scale='min(1024,iw)':-2",'-frames:v','1','face.png',cwd=d)
    run('ffmpeg','-v','error','-i',audio,'-vn','-ar','16000','-ac','1','speech.wav',cwd=d)
    with wave.open(str(d/'speech.wav')) as src:
        total=src.getnframes()
        count=max(1,round(total/(16000*10)))
        names=[]
        for i in range(count):
            notify(f'正在生成人脸  {i+1} / {count}')
            end=round(total*(i+1)/count)
            with wave.open(str(d/'part.wav'),'wb') as wav:
                wav.setparams(src.getparams())
                wav.writeframes(src.readframes(end-src.tell()))
            name=f'face{i}.mp4'
            cmd=[PYTHON,'inference.py','--source_image',d/'face.png','--driven_audio',d/'part.wav',
                 '--result_dir',d,'--result_name',name,'--size',mode[:3],'--batch_size','1',
                 '--preprocess','crop','--expression_scale','1.05']
            if 'CPU' in mode:
                cmd.append('--cpu')
            try:
                run(*cmd,cwd=MODEL)
            except RuntimeError as err:
                raise RuntimeError('动态生成失败。请用清晰正脸，显存不足时改用 256 或 CPU。\n'+str(err)) from err
            names.append(f'file {name}\nduration {(end-round(total*i/count))/16000:.6f}\n')
    (d/'list.txt').write_text(''.join(names),encoding='ascii')
    return ['-f','concat','-safe','1','-i','list.txt']


import json
import urllib.request
import urllib.error
PROFILE=Path(os.environ.get('LOCALAPPDATA',str(ROOT/'runtime')))/'AvatarStudioB'
LANG={'华语':'zh','英文':'en','广东话':'yue'}


def local(port,route,data):
    request=urllib.request.Request(f'http://127.0.0.1:{port}/{route}',
        data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request,timeout=900) as response:
            return response.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read(500).decode(errors='replace')) from e
    except OSError as e:
        raise RuntimeError('请启动本机 '+('Ollama 和 qwen2.5:3b' if port==11434 else 'GPT-SoVITS api_v2.py，端口 9880')+' 服务') from e


def convert(text,language):
    result=[]
    for part in textwrap.wrap(text,400):
        data={'model':'qwen2.5:3b','stream':False,'keep_alive':0,
              'options':{'temperature':0.1,'num_ctx':2048},
              'prompt':'将以下文案逐句翻译成'+('自然香港口语广东话，使用繁体粤语字，例如係、唔、嘅、喺' if language=='yue' else '自然英语')+'。只输出译文，不解释，不增删数字或事实。原文：'+part}
        value=json.loads(local(11434,'api/generate',data))['response'].strip()
        if not value:
            raise RuntimeError('译文为空')
        result.append(value)
    return '\n'.join(result)


def clone(d,pages,language,notify):
    ref=PROFILE/'reference.wav'
    meta=json.loads((PROFILE/'voice.json').read_text(encoding='utf8'))
    for i,page in enumerate(pages):
        notify(f'本人音色合成 {i+1}/{len(pages)}')
        wav=local(9880,'tts',dict(text=page.replace('\n',' '),text_lang=language,
            ref_audio_path=str(ref),prompt_lang=meta['lang'],prompt_text=meta['text'],
            media_type='wav',streaming_mode=False,batch_size=1,text_split_method='cut0'))
        (d/'raw.wav').write_bytes(wav)
        run('ffmpeg','-v','error','-i','raw.wav','-ac','1','-ar','32000','-c:a','pcm_s16le',f'{i}.wav',cwd=d)
    return combine(d,len(pages))


def save_voice():
    from tkinter import simpledialog
    f=filedialog.askopenfilename(title='本人清晰干声 4 至 9 秒',filetypes=[('声音','*.wav *.m4a *.mp3')])
    if not f:
        return False
    lang=simpledialog.askstring('样本语言','录音说的是华语、英文还是广东话？',initialvalue='华语')
    if lang not in LANG:
        return False
    words=simpledialog.askstring('原话','输入录音里说的原话可提高相似度，也可留空。')
    if words is None:
        return False
    PROFILE.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PROFILE) as tmp:
        run('ffmpeg','-v','error','-i',f,'-vn','-ar','32000','-ac','1','reference.wav',cwd=tmp)
        ref=Path(tmp)/'reference.wav'
        with wave.open(str(ref)) as sample:
            if not 3<=sample.getnframes()/sample.getframerate()<=10:
                raise ValueError('请选择 3 至 10 秒的本人录音')
        ref.replace(PROFILE/'reference.wav')
    (PROFILE/'voice.json').write_text(json.dumps(dict(lang=LANG[lang],text=words)),encoding='utf8')
    return True


def render(photo, audio, script, target, mode="静态", notify=print, language="zh", personal=False, translate=False):
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        d = Path(tmp)
        if translate and not audio and language!='zh':
            notify('正在本机翻译文案')
            script=convert(script,language)
        pages = captions(script)
        if audio and pages:
            duration = float(subprocess.check_output([
                'ffprobe','-v','error','-show_entries','format=duration',
                '-of','csv=p=0',audio]))
            total = sum(map(len,pages))
            ends, used = [], 0
            for page in pages:
                used += len(page)
                ends.append(round(duration*1000*used/total))
        if personal and not audio:
            ends=clone(d,pages,language,notify)
            audio=d/'voice.wav'
        if not audio:
            (d/'language.txt').write_text(language,encoding='ascii')
            (d/'speech.txt').write_text('\n'.join(page.replace('\n',' ') for page in pages), encoding='utf-8-sig')
            run('powershell.exe', '-NoProfile', '-NonInteractive', '-Command', """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$t=Get-Content speech.txt -Encoding UTF8
$lang=Get-Content language.txt
$v=$s.GetInstalledVoices() | Where-Object {
    $name=$_.VoiceInfo.Culture.Name
    $_.Enabled -and (($lang -eq 'yue' -and $name -match '^(zh-HK|yue)') -or
    ($lang -eq 'zh' -and $name -match '^zh-(CN|TW|SG)') -or
    ($lang -eq 'en' -and $name -match '^en-'))
} | Select-Object -First 1
if(!$v){throw "Missing Windows speech voice: $lang"}
$s.SelectVoice($v.VoiceInfo.Name)
$i=0
foreach($line in $t){
    $s.SetOutputToWaveFile((Join-Path $pwd.Path "$i.wav"))
    $s.Speak($line)
    $s.SetOutputToNull()
    $i++
}
$s.Dispose()
""", cwd=d)
            ends = combine(d,len(pages))
            audio = d/'voice.wav'
        filters = 'scale=720:1000:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(1000-ih)/2:color=0x101826,setsar=1'
        if pages:
            with (d/'text.srt').open('w',encoding='utf-8') as f:
                start = 0
                for i,(page,end) in enumerate(zip(pages,ends),1):
                    safe = page.translate(str.maketrans('{}\\<>','（）／＜＞'))
                    f.write(f'{i}\n{stamp(start)} --> {stamp(end)}\n{safe}\n\n')
                    start = end
            filters += ",subtitles=text.srt:force_style='FontName=Microsoft YaHei,FontSize=8,MarginV=12,Outline=1'"
        video=['-loop','1','-framerate','15','-i',photo]
        if mode!='静态':
            video=animate(d,photo,audio,mode,notify)
            filters='fps=25,tpad=stop_mode=clone:stop_duration=2,'+filters
        run('ffmpeg','-v','error',*video,'-i',audio,
            '-map','0:v:0','-map','1:a:0','-vf',filters,'-c:v','libx264','-threads','2',
            '-preset','veryfast','-pix_fmt','yuv420p','-c:a','aac','-shortest','-movflags','+faststart','clip.mp4',cwd=d)
        (d/'clip.mp4').rename(target)
        if pages:
            shutil.copyfile(d/'text.srt',target.with_suffix('.srt'))


def main():
    w=tk.Tk()
    w.title('照片口播工作室  ·  B · 动态人像')
    w.geometry('620x630')
    files=['','']
    events=queue.Queue()
    def choose(i):
        f=filedialog.askopenfilename(filetypes=[('素材','*.jpg *.jpeg *.png' if not i else '*.wav *.mp3 *.m4a')])
        if f:
            files[i]=f
            labels[i].set(Path(f).name)
    labels=[tk.StringVar(value='选择正面照片'),tk.StringVar(value='可选原声直配（跳过克隆及翻译）')]
    tk.Label(w,text='照片口播  /  竖屏 MP4',font=('Microsoft YaHei',17,'bold')).pack(pady=15)
    for i in range(2):
        tk.Button(w,textvariable=labels[i],command=lambda i=i:choose(i),width=45).pack(pady=3)
    tk.Button(w,text='清除原声直配录音',command=lambda:(files.__setitem__(1,''),labels[1].set('可选原声直配（跳过克隆及翻译）'))).pack()
    mode=tk.StringVar(value='256 低显存')
    tk.OptionMenu(w,mode,'512 高清','256 低显存','256 CPU','静态').pack()
    choices=tk.Frame(w)
    choices.pack()
    language=tk.StringVar(value='华语')
    personal=tk.BooleanVar(value=(PROFILE/'voice.json').exists())
    translate=tk.BooleanVar(value=True)
    def register():
        try:
            if save_voice():
                personal.set(True)
                files[1]=''
                labels[1].set('可选原声直配（跳过克隆及翻译）')
                messagebox.showinfo('已保存','以后会自动复用本机样本。')
        except Exception as e:
            messagebox.showerror('导入失败',str(e))
    tk.Button(choices,text='录入或替换我的声音',command=register).pack(side='left')
    tk.Checkbutton(choices,text='克隆我的声音',variable=personal).pack(side='left')
    tk.OptionMenu(choices,language,*LANG).pack(side='left')
    tk.Checkbutton(choices,text='华语稿自动翻译',variable=translate).pack(side='left')
    batch=tk.BooleanVar()
    tk.Checkbutton(w,text='批量模式（每个非空行生成一个视频，使用合成配音）',variable=batch).pack()
    tk.Label(w,text='默认整篇合成一个视频，可换行。使用本人录音时，字幕可留空。').pack(pady=10)
    box=tk.Text(w,height=6,width=55,font=('Microsoft YaHei',11))
    box.pack()
    status=tk.StringVar(value='动态模式请先安装 · 录音字幕按字数估时 · 素材保存在本机')
    def worker(photo,audio,rows,quality,lang,use_voice,trans):
        try:
            OUT.mkdir(exist_ok=True)
            folder=Path(tempfile.mkdtemp(prefix='batch-',dir=OUT))
            for i,row in enumerate(rows,1):
                if shutil.disk_usage(folder).free < 1024**3:
                    raise RuntimeError('磁盘空间不足 1 GB，已暂停')
                events.put(('progress',f'生成中 {i} / {len(rows)}'))
                render(photo,audio,row,folder/f'{i:03}.mp4',quality,lambda msg: events.put(('progress',msg)),lang,use_voice,trans)
            events.put(('done',folder))
        except Exception as e:
            events.put(('error',str(e)))
    def start():
        script=box.get('1.0','end').strip()
        if files[1] and batch.get():
            return messagebox.showinfo('请检查','使用本人录音时请关闭批量模式。')
        rows=[s.strip() for s in script.splitlines() if s.strip()] if batch.get() else ([script] if script else [])
        if not files[0] or (not files[1] and not rows) or (files[1] and len(rows)>1):
            return messagebox.showinfo('请检查','请选择照片并按上方说明填写文案。')
        if not files[1] and personal.get() and not (PROFILE/'voice.json').exists():
            return messagebox.showinfo('请先录入','点击录入或替换我的声音，选择 3 至 10 秒的干声。')
        btn.config(state='disabled')
        threading.Thread(target=worker,args=(*files,rows or [''],mode.get(),LANG[language.get()],personal.get(),translate.get())).start()
    def poll():
        while not events.empty():
            kind,val=events.get()
            if kind=='progress':
                status.set(val)
                continue
            btn.config(state='normal')
            if kind=='done':
                status.set('完成，已保存到 output')
                os.startfile(val)
            else:
                status.set('生成中断，可修改后重试')
                messagebox.showerror('生成失败','请检查以下错误信息。\n'+val)
        w.after(200,poll)
    btn=tk.Button(w,text='生成视频',command=start,bg='#146553',fg='white',width=24)
    btn.pack(pady=12)
    tk.Label(w,textvariable=status).pack()
    poll()
    w.mainloop()


if __name__=='__main__':
    install() if '--install' in sys.argv else main()
