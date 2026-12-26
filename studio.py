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


def render(photo, audio, script, target):
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        d = Path(tmp)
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
        if not audio:
            (d/'speech.txt').write_text('\n'.join(page.replace('\n',' ') for page in pages), encoding='utf-8-sig')
            run('powershell.exe', '-NoProfile', '-NonInteractive', '-Command', """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$s=New-Object System.Speech.Synthesis.SpeechSynthesizer
$t=Get-Content speech.txt -Encoding UTF8
$lang=if(($t -join '') -match '[一-鿿]'){'zh'}else{'en'}
$v=$s.GetInstalledVoices() | Where-Object {$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $lang} | Select-Object -First 1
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
        run('ffmpeg','-v','error','-loop','1','-framerate','15','-i',photo,'-i',audio,
            '-map','0:v:0','-map','1:a:0','-vf',filters,'-c:v','libx264','-threads','2',
            '-preset','veryfast','-pix_fmt','yuv420p','-c:a','aac','-shortest','-movflags','+faststart','clip.mp4',cwd=d)
        (d/'clip.mp4').rename(target)


def main():
    w=tk.Tk()
    w.title('照片口播工作室  ·  本地轻量版')
    w.geometry('620x580')
    files=['','']
    events=queue.Queue()
    def choose(i):
        f=filedialog.askopenfilename(filetypes=[('素材','*.jpg *.jpeg *.png' if not i else '*.wav *.mp3 *.m4a')])
        if f:
            files[i]=f
            labels[i].set(Path(f).name)
    labels=[tk.StringVar(value='选择正面照片'),tk.StringVar(value='可选本人录音')]
    tk.Label(w,text='照片口播  /  竖屏 MP4',font=('Microsoft YaHei',17,'bold')).pack(pady=15)
    for i in range(2):
        tk.Button(w,textvariable=labels[i],command=lambda i=i:choose(i),width=45).pack(pady=3)
    tk.Button(w,text='清除录音，使用 Windows 配音',command=lambda:(files.__setitem__(1,''),labels[1].set('可选本人录音'))).pack()
    batch=tk.BooleanVar()
    tk.Checkbutton(w,text='批量模式（每个非空行生成一个视频，仅限系统配音）',variable=batch).pack()
    tk.Label(w,text='默认整篇合成一个视频，可换行。使用本人录音时，字幕可留空。').pack(pady=10)
    box=tk.Text(w,height=9,width=55,font=('Microsoft YaHei',11))
    box.pack()
    status=tk.StringVar(value='静态照片 · 录音字幕按字数估时 · 素材保存在本机')
    def worker(photo,audio,rows):
        try:
            OUT.mkdir(exist_ok=True)
            folder=Path(tempfile.mkdtemp(prefix='batch-',dir=OUT))
            for i,row in enumerate(rows,1):
                if shutil.disk_usage(folder).free < 1024**3:
                    raise RuntimeError('磁盘空间不足 1 GB，已暂停')
                events.put(('progress',f'生成中 {i} / {len(rows)}'))
                render(photo,audio,row,folder/f'{i:03}.mp4')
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
        btn.config(state='disabled')
        threading.Thread(target=worker,args=(*files,rows or [''])).start()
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
                messagebox.showerror('生成失败','如果缺少系统语音，请改用本人录音。\n'+val)
        w.after(200,poll)
    btn=tk.Button(w,text='生成视频',command=start,bg='#146553',fg='white',width=24)
    btn.pack(pady=12)
    tk.Label(w,textvariable=status).pack()
    poll()
    w.mainloop()


if __name__=='__main__':
    main()
