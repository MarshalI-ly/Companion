"""Models section: catalog, PC check, install / uninstall through Ollama."""
import json, os, shutil, subprocess, threading, time, urllib.parse, urllib.request, webbrowser
import psutil

OLLAMA = "http://localhost:11434"
NOWIN = 0x08000000
STORE = ""
JOBS = {}

# id (Ollama tag), name, download GB, what it does best.  List order = rank.
CATS = [
 ("Chat & writing", [("qwen3.8:27b","Qwen 3.8 27B",18,"Best all-rounder: chat, reasoning, pictures"),
   ("gemma4:31b","Gemma 4 31B",20,"Natural writing, sees images"),("gemma4:12b","Gemma 4 12B",7.6,"Writing, editing, email"),
   ("llama3.3:70b","Llama 3.3 70B",43,"Heavyweight general chat"),("qwen3:8b","Qwen 3 8B",5.2,"Solid chat on 8 GB cards")]),
 ("Coding", [("qwen3-coder:30b","Qwen3-Coder 30B",19,"Top local coding pick"),
   ("devstral-small-2:24b","Devstral Small 2",15.2,"Agent-style coding"),("muse-glimmer:30b","Muse Glimmer 30B",18.2,"Tool-using agent")]),
 ("Reasoning & math", [("gpt-oss:120b","GPT-OSS 120B",65,"Very strong, needs a huge GPU"),("deepseek-r1:32b","DeepSeek R1 32B",20,"Step-by-step thinking"),
   ("gpt-oss:20b","GPT-OSS 20B",14,"Reasoning and tools"),("phi4:14b","Phi-4 14B",9.1,"Math and logic, small")]),
 ("Reading images", [("mistral-small3.2:24b","Mistral Small 3.2",15,"Pictures and tools"),("medgemma1.5:4b","MedGemma 1.5 4B",3.3,"Medical images and documents")]),
 ("Weak PCs", [("gemma4:e2b","Gemma 4 E2B",7.2,"Small, sees and hears"),("granite4:3b","Granite 4 3B",2.1,"Tiny and quick")]),
 ("Memory & search", [("qwen3-embedding:0.6b","Qwen3 Embedding",0.6,"Finding related text"),("nomic-embed-text","Nomic Embed",0.3,"Very light text search")]),
]
# Not Ollama models: listed with a link only.  name, GB (rough), VRAM, best at
OTHER = [
 ("Image generation", [("FLUX.2",30,"16-24","Most consistent, high resolution"),("Qwen-Image",20,"16","Realism and text in pictures"),("Stable Diffusion XL",7,"8","Huge add-on library, light")]),
 ("Video generation", [("Wan 2.2",30,"8-24","Best all-round local video"),("LTX-2.3",30,"16-24","Video with sound"),("CogVideoX",20,"12-18","Animating a picture")]),
 ("Online only", [("ChatGPT",0,"-","Runs on OpenAI's servers"),("Claude",0,"-","Runs on Anthropic's servers"),("Gemini",0,"-","Runs on Google's servers"),("Veo",0,"-","Google video, online")]),
]

def setup(data):
    global STORE
    STORE = os.path.join(data, "models")

def _req(path, body=None, method=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(OLLAMA + path, data, {"Content-Type": "application/json"}, method=method)
    return urllib.request.urlopen(r, timeout=timeout)

def _source():
    return os.environ.get("OLLAMA_MODELS") or os.path.join(os.path.expanduser("~"), ".ollama", "models")

def _organized():
    return os.path.normcase(os.path.realpath(_source())) == os.path.normcase(os.path.realpath(STORE))

def _vram():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=8, creationflags=NOWIN).stdout
        return round(max(int(x) for x in out.split()) / 1024, 1)
    except Exception:
        return None

def _pull(tag):
    j = JOBS[tag]
    try:
        parts = {}
        with _req("/api/pull", {"model": tag}, timeout=600) as r:
            for line in r:
                m = json.loads(line)
                if m.get("error"):
                    raise RuntimeError(m["error"])
                if m.get("total"):
                    parts[m.get("digest")] = (m.get("completed", 0), m["total"])
                    j["pct"] = int(100 * sum(a for a, _ in parts.values()) / sum(b for _, b in parts.values()))
        j["done"] = True
    except Exception as e:
        j.update(done=True, error=str(e))

class ModelsApi:
    def mp_list(self):
        try:
            with _req("/api/tags", timeout=4) as r:
                have = {m["name"] for m in json.load(r).get("models", [])}
            up = True
        except Exception:
            have, up = set(), False
        vram, ram = _vram(), round(psutil.virtual_memory().total / 2**30, 1)
        cats = []
        for title, rows in CATS:
            items = []
            for tag, name, gb, best in rows:
                need = round(gb * 1.15 + 1)
                if vram is None: fit = "GPU not detected"
                elif need <= vram: fit = ""
                elif need <= vram + ram * 0.5: fit = "Too much VRAM - will run slow"
                else: fit = "Too big for your PC"
                items.append({"tag": tag, "name": name, "gb": gb, "vram": need, "best": best, "fit": fit,
                              "installed": tag in have or tag + ":latest" in have})
            cats.append({"title": title, "items": items})
        for title, rows in OTHER:
            cats.append({"title": title, "items": [{"tag": "", "name": n, "gb": gb, "vram": v, "best": b, "installed": False,
                         "fit": "Online only" if not gb else ""} for n, gb, v, b in rows]})
        disk = STORE if os.path.isdir(STORE) else os.path.dirname(STORE)
        return {"cats": cats, "vram": vram, "ram": ram, "up": up, "folder": STORE, "organized": _organized(),
                "free": int(shutil.disk_usage(disk if os.path.isdir(disk) else os.path.expanduser("~")).free / 2**30)}

    def mp_install(self, tag):
        if not JOBS.get(tag) or JOBS[tag].get("done"):
            JOBS[tag] = {"pct": 0, "done": False}
            threading.Thread(target=_pull, args=(tag,), daemon=True).start()

    def mp_job(self, tag):
        return JOBS.get(tag)

    def mp_uninstall(self, tag):
        try:
            _req("/api/delete", {"model": tag}, "DELETE").close()
            return ""
        except Exception as e:
            return str(e)

    def mp_open(self, what):
        if what:
            webbrowser.open("https://huggingface.co/models?search=" + urllib.parse.quote(what))
        else:
            os.makedirs(STORE, exist_ok=True)
            os.startfile(STORE)

    def mp_organize(self):
        """Move Ollama's models into the app folder and leave a folder link at the old place."""
        try:
            if _organized():
                return ""
            src, app = _source(), None
            for p in psutil.process_iter(["name", "exe"]):
                if (p.info["name"] or "").lower().startswith("ollama"):
                    if p.info["name"].lower() == "ollama app.exe":
                        app = p.info["exe"]
                    p.kill()
            time.sleep(2)
            os.makedirs(STORE, exist_ok=True)
            if os.path.isdir(src):
                for root, _, files in os.walk(src):
                    dst = os.path.join(STORE, os.path.relpath(root, src))
                    os.makedirs(dst, exist_ok=True)
                    for f in files:
                        shutil.move(os.path.join(root, f), os.path.join(dst, f))
                for root, _, _ in os.walk(src, topdown=False):
                    os.rmdir(root)
            os.makedirs(os.path.dirname(src), exist_ok=True)
            subprocess.run(["cmd", "/c", "mklink", "/J", src, STORE], check=True, capture_output=True, creationflags=NOWIN)
            subprocess.Popen([app] if app else ["ollama", "serve"], creationflags=NOWIN)
            time.sleep(4)
            return ""
        except Exception as e:
            return str(e)

SNIPPET = r"""<style>.mrw{display:flex;gap:10px;align-items:center;padding:7px 0}.mrw b{font-weight:600}.mrw .sp{flex:1}
.mwarn{color:#fbbf24;font-size:12px}.mok{color:#34d399;font-size:12px}</style><script>
let MP=null;
async function mpLoad(){if(!MP)$('#mplist').innerHTML='<p class="mute">Checking your PC…</p>';MP=await A().mp_list();
 $('#mpinfo').textContent=`Your PC: ${MP.vram?MP.vram+' GB VRAM':'GPU unknown'}, ${MP.ram} GB RAM, ${MP.free} GB free`+(MP.up?'':' — Ollama is not running');
 $('#mplist').innerHTML=MP.cats.map((c,i)=>`<div class="panel"><h3>${esc(c.title)}</h3>${c.items.map((m,k)=>`<div class="mrw"><span>${k+1}.</span><b>${esc(m.name)}</b>
 ${m.installed?'<span class="mok">Installed</span>':''}<span class="mwarn">${esc(m.fit)}</span><span class="sp"></span><button class="btn" onclick="mpView(${i},${k})">View</button></div>`).join('')}</div>`).join('')}
async function mpView(i,k){const m=MP.cats[i].items[k],web=!m.tag;
 modal(`<h3>${esc(m.name)}</h3><p><b>Best at:</b> ${esc(m.best)}<br><b>Storage:</b> ${m.gb?'about '+m.gb+' GB':'none (online)'}<br><b>VRAM expected:</b> ${m.gb?'about '+m.vram+' GB':'none'}<br>
 <span class="mwarn">${esc(m.fit)}</span>${web&&m.gb?'<br>Needs a separate engine such as ComfyUI, so it cannot be installed from here yet.':''}</p><p class="mute" id="mpst"></p>
 <div class="mrow"><button class="btn" id="mpx">Close</button>${web?(m.gb?'<button class="btn pri" id="mpw">Open download page</button>':''):m.installed?'<button class="btn" id="mpu">Uninstall</button>':'<button class="btn pri" id="mpi">Install</button>'}</div>`);
 const off=()=>$('#modal').classList.remove('on');$('#mpx').onclick=off;
 if($('#mpw'))$('#mpw').onclick=()=>A().mp_open(m.name);
 if($('#mpu'))$('#mpu').onclick=async()=>{if(!await ask('Uninstall '+esc(m.name)+'?','This deletes it from your drive.'))return;const e=await A().mp_uninstall(m.tag);off();toast(e||'Uninstalled');mpLoad()};
 if($('#mpi'))$('#mpi').onclick=async()=>{if(m.gb>MP.free)return toast('Not enough free space');
  if(!MP.organized&&await ask('Keep models in one folder?','Ollama restarts and your models move to '+esc(MP.folder))){const e=await A().mp_organize();if(e)return toast(e);MP.organized=true}
  await A().mp_install(m.tag);mpView(i,k);mpWatch(m)};
 if(!web&&!m.installed){const j=await A().mp_job(m.tag);if(j&&!j.done){$('#mpi').disabled=true;$('#mpst').textContent='Downloading… '+j.pct+'%'}}}
async function mpWatch(m){const j=await A().mp_job(m.tag);if(!j)return;const s=$('#mpst');
 if(!j.done){if(s&&$('#mpi')){s.textContent=m.name+': '+j.pct+'%';$('#mpi').disabled=true}return setTimeout(()=>mpWatch(m),1000)}
 $('#modal').classList.remove('on');toast(j.error||m.name+' installed');mpLoad()}
</script>"""
