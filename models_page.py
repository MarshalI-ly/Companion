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
def _more(rows):
    return [(t, n, g, b) for t, n, g, b in (r.split("|") for r in rows.split(";")) for g in [float(g)]]

for _t, _r in (
 ("Chat & writing", "qwen3.5:9b|Qwen 3.5 9B|6.6|Newer all-rounder that fits 12 GB;qwen3:14b|Qwen 3 14B|9.3|Smarter chat, still fits 12 GB;gemma3:12b|Gemma 3 12B|8.1|Friendly writing, sees images;mistral-nemo:12b|Mistral Nemo 12B|7.1|Long chats and roleplay;llama3.1:8b|Llama 3.1 8B|4.9|Reliable classic;glm4:9b|GLM-4 9B|5.5|Underrated chat and tools;hermes3:8b|Hermes 3 8B|4.7|Stays in character;dolphin3:8b|Dolphin 3 8B|4.9|Fewer refusals;openchat:7b|OpenChat 7B|4.1|Casual chat;cogito:8b|Cogito 8B|4.9|Can think before answering;aya-expanse:8b|Aya Expanse 8B|5.1|Many languages;falcon3:10b|Falcon 3 10B|6.3|Lesser-known all-rounder;solar:10.7b|Solar 10.7B|6.1|Compact instruction following;olmo2:13b|OLMo 2 13B|8.4|Fully open research model;mistral:7b|Mistral 7B|4.4|Fast and light"),
 ("Coding", "qwen2.5-coder:14b|Qwen2.5-Coder 14B|9|Best size for 12 GB coding;qwen2.5-coder:7b|Qwen2.5-Coder 7B|4.7|Fast code help;codegemma:7b|CodeGemma 7B|5|Code completion;starcoder2:7b|StarCoder2 7B|4|Autocomplete"),
 ("Reasoning & math", "deepseek-r1:14b|DeepSeek R1 14B|9|Strong step-by-step for 12 GB;deepseek-r1:8b|DeepSeek R1 8B|5.2|Lighter reasoning;granite3.3:8b|Granite 3.3 8B|4.9|Reasoning and documents"),
 ("Reading images", "qwen2.5vl:7b|Qwen2.5-VL 7B|6|Screenshots and text in images;minicpm-v:8b|MiniCPM-V 8B|5.5|Small but sharp vision;llava:13b|LLaVA 13B|8|Describing pictures;moondream|Moondream|1.7|Tiny image reader"),
 ("Weak PCs", "qwen3:4b|Qwen 3 4B|2.5|Smart for its size;gemma3:4b|Gemma 3 4B|3.3|Light, sees images;phi4-mini|Phi-4 Mini|2.5|Small logic;llama3.2:3b|Llama 3.2 3B|2|Very fast;command-r7b|Command R7B|5.1|Answering from documents;smollm2:1.7b|SmolLM2 1.7B|1.8|Runs on almost anything"),
 ("Memory & search", "bge-m3|BGE-M3|1.2|Search in many languages"),
):
    dict(CATS)[_t].extend(_more(_r))

def _ggufs():
    home, found = os.path.expanduser("~"), []
    for d in ("Downloads", "Desktop", "Documents", ".lmstudio/models", ".cache/lm-studio/models"):
        top = os.path.join(home, d)
        for root, dirs, files in os.walk(top):
            if root[len(top):].count(os.sep) >= 3:
                dirs[:] = []
            for f in files:
                p = os.path.join(root, f)
                if f.lower().endswith(".gguf") and "mmproj" not in f.lower() and os.path.getsize(p) > 2e8:
                    found.append(p)
    top = os.path.join(STORE, "files")
    if os.path.isdir(top):
        found += [os.path.join(top, f) for f in os.listdir(top) if f.lower().endswith(".gguf")]
    return found

# Best to worst at the job in each category, whatever the PC can run.
RANK = ("qwen3.8:27b gemma4:31b llama3.3:70b gemma4:12b qwen3.5:9b qwen3:14b gemma3:12b mistral-nemo:12b qwen3:8b glm4:9b "
        "cogito:8b olmo2:13b falcon3:10b llama3.1:8b hermes3:8b dolphin3:8b aya-expanse:8b solar:10.7b openchat:7b mistral:7b "
        "qwen3-coder:30b devstral-small-2:24b muse-glimmer:30b qwen2.5-coder:14b qwen2.5-coder:7b codegemma:7b starcoder2:7b "
        "gpt-oss:120b deepseek-r1:32b gpt-oss:20b deepseek-r1:14b phi4:14b deepseek-r1:8b granite3.3:8b "
        "mistral-small3.2:24b qwen2.5vl:7b medgemma1.5:4b minicpm-v:8b llava:13b moondream "
        "gemma4:e2b qwen3:4b gemma3:4b command-r7b phi4-mini granite4:3b llama3.2:3b smollm2:1.7b "
        "qwen3-embedding:0.6b bge-m3 nomic-embed-text").split()
NOTES = {"deepseek-r1:14b": " (slower than Phi-4, better on hard problems)", "phi4:14b": " (faster than DeepSeek R1 14B)",
         "gemma4:12b": " (Qwen 3.5 9B is faster)", "medgemma1.5:4b": " (medical only)"}
for _t, _rows in CATS:
    _rows.sort(key=lambda m: RANK.index(m[0]) if m[0] in RANK else len(RANK))
    _rows[:] = [(t, n, g, b + NOTES.get(t, "")) for t, n, g, b in _rows]

# Not Ollama models: listed with a link only.  name, GB (rough), VRAM, best at
OTHER = [
 ("PC agents", [("Claude Opus 5.5",0,"-","Led a Dec 2026 work benchmark"),("GPT-6.2 Sol",0,"-","Cheaper agent, lower score"),
   ("UI-TARS Desktop",10,"12","Controls your Windows screen on your own PC"),("Browser Use",1,"1","Automates websites, uses a model you pick"),
   ("Agent S3",1,"1","For building desktop agents")]),
 ("3D models", [("Meshy",0,"-","Easy text or picture to mesh, online"),("Tripo",0,"-","Fast, clean meshes, online"),
   ("Hunyuan3D 2.1",25,"10","Downloadable, detailed shapes and textures"),("TRELLIS",15,"16","Downloadable, picture to 3D"),
   ("TripoSR",2,"6","Very fast rough mesh")]),
 ("Voice (text to speech)", [("ElevenLabs",0,"-","Very natural, online"),("Chatterbox",4,"6","Downloadable, copies a voice"),
   ("F5-TTS",2,"6","Voice cloning"),("Kokoro",0.4,"1","Tiny and fast, your app's voice engine")]),
 ("Speech to text", [("Whisper large-v3",3,"10","Accurate, many languages"),("Whisper large-v3-turbo",1.6,"6","Much faster, nearly as good"),
   ("Parakeet",2.5,"4","Very fast, mainly English and European languages")]),
 ("Music & sound", [("Suno",0,"-","Full songs, online"),("Udio",0,"-","Songs, online"),("ACE-Step",8,"8","Downloadable full songs"),
   ("Stable Audio Open",5,"8","Sound effects and short loops"),("MusicGen",3,"8","Older, simple instrumentals")]),
 ("Image editing & upscaling", [("Qwen-Image-Edit",20,"16","Edit pictures by typing what you want"),
   ("SUPIR",12,"12","Restores blurry photos"),("Real-ESRGAN",0.1,"2","Quick upscaling"),("BiRefNet",1,"4","Removes backgrounds")]),
 ("Image generation", [("GPT Image 2.6",0,"-","Top of the blind-vote boards, with 2.5"),("Muse Image 2",0,"-","Near the top, from Meta"),
   ("MAI-Image 2.7",0,"-","Near the top, from Microsoft"),("Nano Banana 3",0,"-","Google, strong image making and editing"),
   ("FLUX 3.1 Image",0,"-","Black Forest Labs, high quality"),("Ming-Image-0.2",16,"12","Downloadable, a top open model for design"),
   ("Qwen-Image-2.1",20,"16","Downloadable, a top open model, good text"),("FLUX.2",30,"16","Downloadable, consistent, high resolution"),
   ("Stable Diffusion XL",7,"8","Older but light, huge add-on library")]),
 ("Video generation", [
   ("Wan 3.0",0,"-","Top of a Nov 2026 leaderboard, with sound"),
   ("MiniMax H3",43,"24+","Best downloadable; licence bans US, EU, UK, South Korea"),
   ("Seedance 2.5",0,"-","Long story shots, strong at animating pictures"),
   ("Gemini Omni Flash",0,"-","Great all-rounder"),("FLUX 3",0,"-","Lots of control, with sound"),
   ("SkyReels V4",0,"-","Strong at animating pictures"),("Kling 4.0",0,"-","Long 4K clips, action"),
   ("Veo 3.1",0,"-","Cinematic 4K"),("Runway Gen-4.5",0,"-","Editing tools for creators"),
   ("Luma Ray3.2",0,"-","Long HDR clips"),("Grok Imagine",0,"-","Quick cheap clips"),
   ("LTX-2.5",30,"32","Downloadable, sound, up to 4K; some report 12 GB works"),
   ("HunyuanVideo 1.5",20,"14","Good quality on one consumer GPU"),
   ("Wan 2.2",30,"24","Reliable, free licence; compressed versions need less"),
   ("Wan 2.2 5B",18,"8","Smaller Wan, built into ComfyUI as a template"),("Kandinsky 6.0 Video",20,"16","Video with sound"),("CogVideoX 1.5",20,"24","Older, animates pictures"),
   ("Mochi 1",20,"24","Older, smooth motion"),("FramePack F1",30,"6","Long clips on weak GPUs")]),
 ("Online only", [("ChatGPT",0,"-","Runs on OpenAI's servers"),("Claude",0,"-","Runs on Anthropic's servers"),("Gemini",0,"-","Runs on Google's servers")]),
]

# Stronger models this PC cannot run, listed first.  Leaderboards disagree on the exact order.
_CLOUD, _BIG = "Online only", "Needs a server"
TOP = {
 "Chat & writing": [("Claude Opus 5.6","Leads several overall rankings",_CLOUD),("GPT-6.3 Astra","Top all-rounder, strong agent",_CLOUD),
   ("Claude Fable 5.2","Deep, careful answers",_CLOUD),("Gemini 4 Neon","Strong at professional work",_CLOUD),
   ("Kimi K3.1 Pro","Top open-weight model, huge",_BIG)],
 "Coding": [("GPT-6.3 Astra","Leads several coding rankings",_CLOUD),("Claude Opus 5.6","Leads others, great coding agent",_CLOUD),
   ("Claude Fable 5.2","Hard, long coding tasks",_CLOUD),("Gemini 4 Neon","Strong coder",_CLOUD),
   ("Kimi K3.1 Pro","Leading open coder",_BIG),("DeepSeek V4.1-Flash","Fast open coder",_BIG),("GLM-5.3","Open coding agent",_BIG)],
 "Reasoning & math": [("GPT-6.3 Astra","Top reasoning and math",_CLOUD),("Gemini 4 Neon","Very close on reasoning",_CLOUD),
   ("Claude Fable 5.2","Very close on reasoning",_CLOUD)],
 "Reading images": [("Gemini 4 Neon","Pictures, documents, video",_CLOUD),("Claude Opus 5.6","Screenshots and documents",_CLOUD),
   ("GPT-6.3 Astra","General image understanding",_CLOUD)],
}

CATS.append(("Translation", [("translategemma:12b","TranslateGemma 12B",8.1,"Made only for translating"),
   ("translategemma:4b","TranslateGemma 4B",3.3,"Lighter translator")]))

# What each model can do.  Ollama models by tag.
CAN = dict(r.split("=", 1) for r in """qwen3.8:27b=Chat, hard questions, reading pictures
gemma4:31b=Stories, essays, chat, describing images
gemma4:12b=Drafting and fixing text, emails, chat
llama3.3:70b=Long general chat and writing
qwen3:8b=Everyday chat, summaries, simple code
qwen3.5:9b=Chat, summaries, simple code, a good daily model
qwen3:14b=Better reasoning and longer answers than 8B models
gemma3:12b=Warm chat and writing, describes pictures
mistral-nemo:12b=Long chats, roleplay, staying on a story
llama3.1:8b=General chat and summaries
glm4:9b=Chat and calling tools
hermes3:8b=Roleplay and keeping a personality
dolphin3:8b=Open chat with fewer refusals
openchat:7b=Simple casual chat
cogito:8b=Chat, optionally thinking step by step
aya-expanse:8b=Chat and translation in many languages
falcon3:10b=General chat and summaries
solar:10.7b=Following instructions, rewriting
olmo2:13b=General chat
mistral:7b=Quick simple answers
qwen3-coder:30b=Writing, fixing and explaining whole programs
devstral-small-2:24b=Editing several files as a coding agent
muse-glimmer:30b=Multi-step tasks with tools
qwen2.5-coder:14b=Writing and fixing functions and small scripts
qwen2.5-coder:7b=Short code help
codegemma:7b=Finishing code you started
starcoder2:7b=Autocomplete, weak at chatting
gpt-oss:120b=Very hard reasoning
deepseek-r1:32b=Long step-by-step problem solving
gpt-oss:20b=Reasoning and using tools
deepseek-r1:14b=Math and logic, shows its thinking
phi4:14b=Math and logic
deepseek-r1:8b=Lighter math and logic
granite3.3:8b=Reasoning, answering from documents
mistral-small3.2:24b=Reading pictures and using tools
qwen2.5vl:7b=Reading screenshots and text in pictures
medgemma1.5:4b=Explaining medical images and documents, not a doctor
minicpm-v:8b=Describing and reading pictures
llava:13b=Describing pictures, weak at small text
moondream=Short picture descriptions
gemma4:e2b=Chat, images and audio
qwen3:4b=Simple questions and summaries
gemma3:4b=Simple chat, describes pictures
phi4-mini=Small logic and math questions
llama3.2:3b=Very simple chat
command-r7b=Answering from documents you give it
smollm2:1.7b=Very basic answers, often wrong
granite4:3b=Short simple tasks
qwen3-embedding:0.6b=Lets apps search your notes by meaning, does not chat
nomic-embed-text=Text search by meaning, does not chat
bge-m3=Text search across languages, does not chat
translategemma:12b=Translating between languages
translategemma:4b=Quicker, simpler translation""".split("\n"))

# Models with their own app: (what it can do, expected performance on a 12 GB GPU + 16 GB RAM).
EXTRA = {
 "UI-TARS Desktop": ("Clicks and types on your screen from a written task", "Should run; several seconds per step and can misclick"),
 "Browser Use": ("Fills forms and clicks through websites", "Light itself; speed and accuracy depend on the model you pick"),
 "Agent S3": ("Framework for agents that use apps", "Light itself; results depend on the model behind it"),
 "Hunyuan3D 2.1": ("Picture to textured 3D model", "Shapes work on 12 GB; textures need much more VRAM and may fail"),
 "TRELLIS": ("Picture to 3D model", "Wants 16 GB VRAM, so it may run out on yours"),
 "TripoSR": ("Picture to rough 3D mesh", "Seconds per model; lumpy, with a weak back side"),
 "Chatterbox": ("Speaks text with emotion, copies a voice", "Works well; a short wait per sentence"),
 "F5-TTS": ("Copies a voice from a short clip", "Works well; a short wait per sentence"),
 "Kokoro": ("Reads text aloud in preset voices", "Very fast, even on CPU"),
 "Whisper large-v3": ("Turns speech into text", "Accurate and faster than real time on the GPU"),
 "Whisper large-v3-turbo": ("Turns speech into text", "Very fast, nearly as accurate"),
 "Parakeet": ("Turns speech into text", "Extremely fast; fewer languages"),
 "ACE-Step": ("Full songs from a style and lyrics", "Runs well; vocals can sound artificial"),
 "Stable Audio Open": ("Sound effects and short loops, up to about 47 s", "Runs well; no proper singing"),
 "MusicGen": ("Short instrumentals", "Runs; simple and repetitive"),
 "Qwen-Image-Edit": ("Changes a picture from a typed request", "Needs a compressed version; slow, minutes possible"),
 "SUPIR": ("Restores and enlarges blurry photos", "Slow, and 16 GB RAM is tight"),
 "Real-ESRGAN": ("Enlarges pictures", "Seconds per picture"),
 "BiRefNet": ("Cuts out backgrounds", "Seconds per picture, clean edges"),
 "Ming-Image-0.2": ("Makes design-style pictures", "Tight fit; expect a slow first load"),
 "Qwen-Image-2.1": ("Pictures with readable text", "Needs a compressed version; slow"),
 "FLUX.2": ("Detailed, consistent high-resolution pictures", "Needs a compressed version; slow on 16 GB RAM"),
 "Stable Diffusion XL": ("Pictures in any style with add-ons", "Runs well, seconds to under a minute each"),
 "MiniMax H3": ("Text or picture to video", "Not practical on your PC"),
 "LTX-2.5": ("Video with sound", "Officially too big; compressed it may run, with lower quality"),
 "HunyuanVideo 1.5": ("Short clips from text or a picture", "Smooth 24 fps; needs offloading, minutes per clip"),
 "Wan 2.2": ("Short clips from text or a picture", "Use the 5B version or a compressed 14B; good motion, minutes per clip; 14B is 16 fps, so less smooth"),
 "Wan 2.2 5B": ("Short clips from text or a picture", "Fits your GPU with offloading; minutes per clip, and 16 GB RAM is tight"),
 "Kandinsky 6.0 Video": ("Video with sound", "Over your VRAM; likely very slow or out of memory"),
 "CogVideoX 1.5": ("Animates a picture", "Very slow here; 16 fps can look choppy"),
 "Mochi 1": ("Short clips from text", "Very slow here, low resolution but smooth motion"),
 "FramePack F1": ("Turns one picture into a long video", "Smooth 30 fps, not choppy, but slow (likely minutes per second of video, and 16 GB RAM holds it back). Hands can warp and busy motion can blur"),
}

def _perf(gb, need, vram, ram):
    if vram is None:
        return "Unknown, no GPU detected"
    if need <= vram:
        return "Fits your GPU: " + ("very fast" if gb < 4 else "fast" if gb < 7.7 else "good speed, little room to spare")
    if need <= vram + ram * 0.5:
        return "Spills into RAM: noticeably slow replies"
    return "Will not run properly on your PC"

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
    j, err = JOBS[tag], ""
    for _ in range(3):  # Ollama resumes a partial download
        try:
            parts, ok = {}, False
            with _req("/api/pull", {"model": tag}, timeout=600) as r:
                for line in r:
                    m = json.loads(line)
                    if m.get("error"):
                        raise RuntimeError(m["error"])
                    ok = ok or m.get("status") == "success"
                    if m.get("total"):
                        parts[m.get("digest")] = (m.get("completed", 0), m["total"])
                        j["pct"] = int(100 * sum(a for a, _ in parts.values()) / sum(b for _, b in parts.values()))
            if not ok:
                raise RuntimeError("The download stopped before it finished")
            with _req("/api/tags", timeout=10) as r:
                names = [m["name"] for m in json.load(r).get("models", [])]
            if tag not in names and tag + ":latest" not in names:
                err = "Downloaded, but Ollama does not list it. Update Ollama, then press Install again"
                break
            j["done"] = True
            return
        except Exception as e:
            body = e.read().decode(errors="replace") if hasattr(e, "read") else ""
            err = body or str(e)
            time.sleep(3)
    j.update(done=True, error=err[:300])

def _unlink_store():
    """Older versions linked Ollama's model folder into the app folder, which can hide every model. Undo that."""
    src = _source()
    if not (os.path.isjunction(src) and _organized()):
        return
    app = None
    for p in psutil.process_iter(["name", "exe"]):
        name = (p.info["name"] or "").lower()
        if name.startswith("ollama"):
            if name == "ollama app.exe":
                app = p.info["exe"]
            p.kill()
    time.sleep(2)
    os.rmdir(src)  # removes only the link, not the files
    os.makedirs(src)
    for d in ("blobs", "manifests", "manifests-v2", "metadata"):
        if os.path.exists(os.path.join(STORE, d)):
            shutil.move(os.path.join(STORE, d), os.path.join(src, d))
    subprocess.Popen([app] if app else ["ollama", "serve"], creationflags=NOWIN)
    time.sleep(4)

def _comfy_lora_dirs():
    dirs = []
    if os.environ.get("COMFYUI_LORAS"):
        dirs.append(os.environ["COMFYUI_LORAS"])
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        installs_root = os.path.join(local, "Comfy-Desktop", "ComfyUI-Installs")
        dirs.append(os.path.join(local, "Comfy-Desktop", "ComfyUI-Shared", "models", "loras"))
        if os.path.isdir(installs_root):
            for name in os.listdir(installs_root):
                p = os.path.join(installs_root, name, "ComfyUI", "models", "loras")
                if os.path.isdir(p):
                    dirs.append(p)
    if STORE:
        dirs.append(os.path.join(STORE, "loras"))
    return [d for d in dirs if d and os.path.isdir(d)]

def _loras():
    seen, found = set(), []
    for root in _comfy_lora_dirs():
        for dirpath, _, files in os.walk(root):
            for f in files:
                if f.lower().endswith(".safetensors"):
                    rel = os.path.relpath(os.path.join(dirpath, f), root).replace("\\", "/")
                    if rel not in seen:
                        seen.add(rel)
                        found.append({"file": rel, "path": os.path.join(dirpath, f)})
    return sorted(found, key=lambda x: x["file"].lower())

def _lora_cfg_path():
    return os.path.join(STORE or os.path.expanduser("~"), "loras.json")

def _load_lora_cfg():
    p = _lora_cfg_path()
    if not os.path.isfile(p):
        return []
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []

def _save_lora_cfg(items):
    os.makedirs(os.path.dirname(_lora_cfg_path()), exist_ok=True)
    with open(_lora_cfg_path(), "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2)

class ModelsApi:
    def mp_list(self):
        try:
            _unlink_store()
        except Exception as e:
            print("Could not restore Ollama's model folder:", e)
        try:
            with _req("/api/tags", timeout=4) as r:
                have = {m["name"]: m.get("size", 0) for m in json.load(r).get("models", [])}
            up = True
        except Exception:
            have, up = {}, False
        vram, ram = _vram(), round(psutil.virtual_memory().total / 2**30, 1)
        cats, online = [], {}
        def web(name, best, kind):
            m = online.setdefault(name, {"best": [], "kinds": []})
            if best not in m["best"]:
                m["best"].append(best)
            if kind not in m["kinds"]:
                m["kinds"].append(kind)
        for title, rows in CATS:
            items = []
            for tag, name, gb, best in rows:
                need = round(gb * 1.15 + 1)
                if vram is None: fit = "GPU not detected"
                elif need <= vram: fit = ""
                elif need <= vram + ram * 0.5: fit = "Too much VRAM - will run slow"
                else: fit = "Too big for your PC"
                real = next((h for h in have if h in (tag, tag + ":latest") or h.startswith(tag + "-")), None)
                items.append({"can": CAN.get(tag, best), "perf": _perf(gb, need, vram, ram), "tag": real or tag, "name": name, "gb": gb, "vram": need, "best": best, "fit": fit,
                              "installed": bool(real)})
            top = []
            for n, b, f in TOP.get(title, []):
                if f == _CLOUD:
                    web(n, b, title)
                else:
                    top.append({"tag": "", "name": n, "gb": 0, "vram": "-", "best": b, "installed": False, "fit": f,
                                "can": b, "perf": "Too big for your PC"})
            cats.append({"title": title, "items": top + items})
        mine = []
        for n, z in sorted(have.items()):
            gb = round(z / 1e9, 1)
            need, key = round(z / 1e9 * 1.15 + 1), n.removesuffix(":latest")
            mine.append({"tag": n, "name": n, "gb": gb, "vram": need, "best": "Already on your PC", "installed": True, "fit": "",
                         "can": CAN.get(key, "No description for this one"), "perf": _perf(gb, need, vram, ram)})
        if mine:
            cats.insert(0, {"title": "On your PC", "items": mine})
        for title, rows in OTHER:
            items = []
            for n, gb, v, b in rows:
                if not gb:
                    web(n, b, "" if title == _CLOUD else title)
                    continue
                over = vram and int(str(v).split("-")[0].rstrip("+")) > vram + 0.5
                can, perf = EXTRA.get(n, (b, "No estimate for this one"))
                items.append({"tag": "", "name": n, "gb": gb, "vram": v, "best": b, "installed": False,
                              "fit": "Needs more VRAM than you have" if over else "", "can": can, "perf": perf})
            if items:
                cats.append({"title": title, "items": items})
        if online:
            cats.append({"title": _CLOUD, "items": [{"tag": "", "name": n, "gb": 0, "vram": "-", "installed": False, "fit": "",
                "kind": ", ".join(k for k in m["kinds"] if k), "best": "; ".join(m["best"]),
                "can": ", ".join(k for k in m["kinds"] if k) or "General chat and everyday tasks",
                "perf": "Runs on their servers, so your PC does not slow it down. Needs internet"} for n, m in online.items()]})
        disk = STORE if os.path.isdir(STORE) else os.path.dirname(STORE)
        return {"cats": cats, "files": _ggufs(), "loras": self.mp_loras(), "vram": vram, "ram": ram, "up": up, "folder": STORE,
                "free": int(shutil.disk_usage(disk if os.path.isdir(disk) else os.path.expanduser("~")).free / 2**30)}

    def mp_install(self, tag):
        if not JOBS.get(tag) or JOBS[tag].get("done"):
            JOBS[tag] = {"pct": 0, "done": False}
            threading.Thread(target=_pull, args=(tag,), daemon=True).start()

    def mp_jobs(self):
        return {t: dict(j) for t, j in list(JOBS.items())}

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

    def mp_file(self, path, add):
        """Move a loose .gguf file into the app folder, or add it to Ollama."""
        try:
            if path not in _ggufs():
                return "File not found"
            if add:
                name = "".join(c if c.isalnum() or c in "-_." else "-" for c in os.path.basename(path)[:-5].lower())
                mf = os.path.join(STORE, "Modelfile")
                os.makedirs(STORE, exist_ok=True)
                with open(mf, "w", encoding="utf-8") as f:
                    f.write('FROM "%s"\n' % path)
                r = subprocess.run(["ollama", "create", name, "-f", mf], capture_output=True, text=True,
                                   errors="replace", creationflags=NOWIN)
                return "" if r.returncode == 0 else r.stderr[-200:]
            dest = os.path.join(STORE, "files")
            os.makedirs(dest, exist_ok=True)
            if os.path.exists(os.path.join(dest, os.path.basename(path))):
                return "Already in the folder"
            shutil.move(path, dest)
            return ""
        except Exception as e:
            return str(e)

    def mp_loras(self):
        files = _loras()
        saved = {x.get("file"): x for x in _load_lora_cfg() if isinstance(x, dict)}
        merged = []
        for item in files:
            rel = item["file"]
            prev = saved.get(rel, {})
            merged.append({
                "name": prev.get("name") or os.path.splitext(os.path.basename(rel))[0],
                "file": rel,
                "strength": float(prev.get("strength", 0.85)),
                "enabled": bool(prev.get("enabled", False)),
            })
        return {"files": files, "items": merged}

    def mp_lora_save(self, items):
        clean = []
        for x in (items or []):
            if not isinstance(x, dict) or not x.get("file"):
                continue
            try:
                strength = max(0.0, min(1.5, float(x.get("strength", 0.85))))
            except Exception:
                strength = 0.85
            clean.append({
                "name": str(x.get("name") or x["file"]).strip(),
                "file": str(x["file"]),
                "strength": strength,
                "enabled": bool(x.get("enabled", False)),
            })
        _save_lora_cfg(clean)
        return ""

SNIPPET = r"""<style>.mrw{display:flex;gap:10px;align-items:center;padding:7px 0}.mrw b{font-weight:600}.mrw .sp{flex:1}
.mwarn{color:#fbbf24;font-size:12px}.mok{color:#34d399;font-size:12px}</style><script>
let MP=null,MPV='';
async function mpLoad(){if(!MP)$('#mplist').innerHTML='<p class="mute">Checking your PC…</p>';MP=await A().mp_list();
 $('#mpinfo').textContent=`Your PC: ${MP.vram?MP.vram+' GB VRAM':'GPU unknown'}, ${MP.ram} GB RAM, ${MP.free} GB free`+(MP.up?'':' — Ollama is not running');
 $('#mplist').innerHTML=`<div class="panel"><div class="mrw"><input class="in" id="mpq" placeholder="Search models" style="flex:1" oninput="mpFind(this.value)"></div>
 <div class="mrw"><input class="in" id="mpany" placeholder="Install any Ollama model by name" style="flex:1"><button class="btn" onclick="mpAny()">Install</button></div></div>`+
 (MP.files.length?`<div class="panel"><h3>Model files found on your PC</h3>${MP.files.map((f,n)=>`<div class="mrw"><span style="word-break:break-all">${esc(f.split(/[\\/]/).pop())}</span><span class="sp"></span><button class="btn" onclick="mpFile(${n},false)">Move to folder</button><button class="btn" onclick="mpFile(${n},true)">Add to app</button></div>`).join('')}</div>`:'')+mpLoraPanel()+MP.cats.map((c,i)=>(i===(MP.cats[0].title==='On your PC'?1:0)?'<div class="panel" id="mpdl" style="display:none"></div>':'')+`<div class="panel"><h3>${esc(c.title)}</h3>${c.items.map((m,k)=>`<div class="mrw"><span>${k+1}.</span><b>${esc(m.name)}</b> <span class="mute">${esc(m.kind||'')}</span>
 ${m.installed?'<span class="mok">Installed</span>':''}<span class="mwarn">${esc(m.fit)}</span><span class="sp"></span><button class="btn" onclick="mpView(${i},${k})">View</button></div>`).join('')}</div>`).join('')}
function mpFind(q){q=q.toLowerCase();document.querySelectorAll('#mplist .panel').forEach((p,n)=>{if(!n||p.id==='mpdl')return;let any=false;
 p.querySelectorAll('.mrw').forEach(r=>{const hit=r.textContent.toLowerCase().includes(q);r.style.display=hit?'':'none';any=any||hit});p.style.display=any?'':'none'})}
function mpLoraPanel(){
 const items=(MP.loras&&MP.loras.items)||[];
 if(!items.length)return '';
 return `<div class="panel" id="mploras"><h3>ComfyUI LoRAs</h3>`+
  items.map((l,n)=>`<div class="mrw"><label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="ml_on_${n}" ${l.enabled?'checked':''}><b>${esc(l.name)}</b></label><span class="mute">${esc(l.file)}</span><span class="sp"></span><input class="in" id="ml_str_${n}" type="number" step="0.05" min="0" max="1.5" value="${l.strength}" style="width:82px"><button class="btn" onclick="mpSaveLoras()">Save</button></div>`).join('')+`</div>`;
}
async function mpSaveLoras(){
 const items=((MP.loras&&MP.loras.items)||[]).map((l,n)=>({
  name:l.name,
  file:l.file,
  enabled:!!$('#ml_on_'+n)?.checked,
  strength:parseFloat($('#ml_str_'+n)?.value)||0.85
 }));
 const e=await A().mp_lora_save(items);
 toast(e||'LoRAs saved');
 mpLoad();
}
async function mpJobs(){if(!$('#mpdl'))return;const J=await A().mp_jobs(),box=$('#mpdl');if(!box)return;
 const rows=Object.entries(J).filter(([t,j])=>!j.done||j.error),all=MP.cats.flatMap(c=>c.items);
 box.style.display=rows.length?'':'none';
 box.innerHTML='<h3>Downloading</h3>'+rows.map(([t,j])=>`<div class="mrw"><b>${esc((all.find(m=>m.tag===t)||{}).name||t)}</b><span class="sp"></span>${j.error?`<span class="mwarn">Failed: ${esc(j.error)}</span>`:`<progress value="${j.pct}" max="100"></progress><span>${j.pct}%</span>`}</div>`).join('')}
setInterval(mpJobs,1000);
async function mpFile(n,add){const f=MP.files[n];if(!await ask(add?'Add to the app?':'Move this file?',add?'Ollama makes its own copy, so it uses that space again.':'Other apps such as LM Studio will no longer find it.'))return;
 toast('Working…');const e=await A().mp_file(f,add);toast(e||'Done');mpLoad()}
async function mpAny(){const t=$('#mpany').value.trim().replace(/^ollama (run|pull) /,'');if(!t)return;await A().mp_install(t);toast('Downloading '+t);mpAnyWatch(t)}
async function mpAnyWatch(t){const j=await A().mp_job(t);if(!j)return;if(!j.done){$('#mpinfo').textContent=t+': '+j.pct+'%';return setTimeout(()=>mpAnyWatch(t),1000)}toast(j.error||t+' installed');mpLoad()}
async function mpView(i,k){const m=MP.cats[i].items[k],web=!m.tag;MPV=m.tag;
 modal(`<h3>${esc(m.name)}</h3><p><b>Best at:</b> ${esc(m.best)}<br><b>What it can do:</b> ${esc(m.can)}<br><b>On your PC (estimate):</b> ${esc(m.perf)}<br><b>Storage:</b> ${m.gb?'about '+m.gb+' GB':'nothing you can install here'}<br><b>VRAM expected:</b> ${m.gb?'about '+m.vram+' GB':'none'}<br>
 <span class="mwarn">${esc(m.fit)}</span>${web&&m.gb?'<br>Needs its own app or engine to run, so it cannot be installed from here yet.':''}</p><p class="mute" id="mpst"></p>
 <div class="mrow"><button class="btn" id="mpx">Close</button>${web?(m.gb?'<button class="btn pri" id="mpw">Open download page</button>':''):m.installed?'<button class="btn" id="mpu">Uninstall</button>':'<button class="btn pri" id="mpi">Install</button>'}</div>`);
 const off=()=>$('#modal').classList.remove('on');$('#mpx').onclick=off;
 if($('#mpw'))$('#mpw').onclick=()=>A().mp_open(m.name);
 if($('#mpu'))$('#mpu').onclick=async()=>{if(!await ask('Uninstall '+esc(m.name)+'?','This deletes it from your drive.'))return;const e=await A().mp_uninstall(m.tag);off();toast(e||'Uninstalled');mpLoad()};
 if($('#mpi'))$('#mpi').onclick=async()=>{if(m.gb>MP.free)return toast('Not enough free space');
  await A().mp_install(m.tag);mpView(i,k);mpWatch(m)};
 if(!web&&!m.installed){const j=await A().mp_job(m.tag);if(j&&!j.done){$('#mpi').disabled=true;$('#mpst').textContent='Downloading… '+j.pct+'%'}else if(j&&j.error&&MPV===m.tag)$('#mpst').textContent='Install failed: '+j.error}}
async function mpWatch(m){const j=await A().mp_job(m.tag);if(!j)return;const s=$('#mpst');
 if(!j.done){if(s&&$('#mpi')&&MPV===m.tag){s.textContent=m.name+': '+j.pct+'%';$('#mpi').disabled=true}return setTimeout(()=>mpWatch(m),1000)}
 if(j.error){if(s&&MPV===m.tag){s.textContent='Install failed: '+j.error;$('#mpi').disabled=false}else toast(m.name+' failed to install');return}
 if(s&&MPV===m.tag)$('#modal').classList.remove('on');toast(j.error||m.name+' installed');mpLoad()}
</script>"""
