"""Pictures through his own ComfyUI (FLUX.2 Klein 4B), run hidden only while a picture is being made."""
import glob, json, os, random, shutil, socket, subprocess, time, urllib.parse, urllib.request, uuid

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_CLIP = "qwen_3_4b.safetensors"
EXTRA_LORAS = ""  # the app's own loras folder, set by companion.py


def _find():
    """Returns (python, folder to start in, model paths file, shared folder) of the Comfy Desktop install."""
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Comfy-Desktop")
    newest = lambda files: max(files, key=os.path.getmtime, default="")
    mains = [m for m in glob.glob(os.path.join(glob.escape(base), "ComfyUI-Installs", "*", "ComfyUI", "main.py"))
             if os.path.isfile(os.path.join(os.path.dirname(m), ".venv", "Scripts", "python.exe"))]
    if not mains:
        raise RuntimeError("ComfyUI is not installed (looked in %s)" % base)
    main = newest(mains)
    py = os.path.join(os.path.dirname(main), ".venv", "Scripts", "python.exe")
    paths = newest(glob.glob(os.path.join(glob.escape(os.environ.get("APPDATA", "")), "Comfy Desktop",
                                          "instance-model-paths", "*.yaml")))
    return py, os.path.dirname(os.path.dirname(main)), paths, os.path.join(base, "ComfyUI-Shared")


def lora_dirs(folder=None):
    """Every folder LoRAs are picked up from (used by the Models page and by ComfyUI itself)."""
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Comfy-Desktop")
    dirs = [folder, EXTRA_LORAS, os.environ.get("COMFYUI_LORAS")]
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(os.path.join(base, "ComfyUI-Shared", "models", "loras"))
    try:
        dirs.append(os.path.join(_find()[1], "ComfyUI", "models", "loras"))  # the install that gets run
    except Exception:
        pass
    return list(dict.fromkeys(d for d in dirs if d and os.path.isdir(d)))


def list_loras(folder=None):
    """Return available .safetensors LoRA filenames (relative to their loras folder)."""
    out = set()
    for root in lora_dirs(folder):
        for dirpath, _, files in os.walk(root):
            out.update(os.path.relpath(os.path.join(dirpath, f), root).replace("\\", "/")
                       for f in files if f.lower().endswith(".safetensors"))
    return sorted(out)


def graph(prompt, images, seed, loras=None, clip_name=None):
    """
    The exported klein workflow, for 0, 1 or 2 reference pictures. Image 1 sets the output size.
    loras: optional list of dicts/tuples: [{"name": "...", "strength": 0.85}, ...]
    """
    g = {}

    def node(key, kind, **inputs):
        g[key] = {"class_type": kind, "inputs": inputs}
        return [key, 0]

    model = node("unet", "UNETLoader", unet_name="flux-2-klein-4b-fp8.safetensors", weight_dtype="default")
    for idx, item in enumerate(loras or []):
        name = item.get("name") if isinstance(item, dict) else item[0]
        strength = float(item.get("strength", 0.85) if isinstance(item, dict) else item[1])
        if name:
            model = node(f"lora{idx}", "LoraLoaderModelOnly", model=model, lora_name=name.replace("/", os.sep), strength_model=strength)

    clip = node("clip", "CLIPLoader", clip_name=(clip_name or DEFAULT_CLIP), type="flux2", device="default")
    vae = node("vae", "VAELoader", vae_name="flux2-vae.safetensors")
    pos = node("text", "CLIPTextEncode", text=prompt, clip=clip)
    neg = node("zero", "ConditioningZeroOut", conditioning=pos)
    width = height = 1024
    for i, name in enumerate(images[:2]):
        load = node("load%d" % i, "LoadImage", image=name)
        scaled = node("scale%d" % i, "ImageScaleToTotalPixels", image=load, upscale_method="nearest-exact",
                      megapixels=1, resolution_steps=1)
        latent = node("enc%d" % i, "VAEEncode", pixels=scaled, vae=vae)
        pos = node("pos%d" % i, "ReferenceLatent", conditioning=pos, latent=latent)
        neg = node("neg%d" % i, "ReferenceLatent", conditioning=neg, latent=latent)
        if i == 0:
            node("size", "GetImageSize", image=scaled)
            width, height = ["size", 0], ["size", 1]
    guider = node("guider", "CFGGuider", model=model, positive=pos, negative=neg, cfg=1)
    out = node("sample", "SamplerCustomAdvanced", noise=node("noise", "RandomNoise", noise_seed=seed), guider=guider,
               sampler=node("sampler", "KSamplerSelect", sampler_name="euler"),
               sigmas=node("sigmas", "Flux2Scheduler", steps=4, width=width, height=height),
               latent_image=node("empty", "EmptyFlux2LatentImage", width=width, height=height, batch_size=1))
    node("save", "SaveImage", images=node("decode", "VAEDecode", samples=out, vae=vae), filename_prefix="Marceline")
    return g


def _call(url, data=None, ctype="application/json", timeout=30):
    req = urllib.request.Request(url, data, {"Content-Type": ctype} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI said: " + e.read().decode("utf-8", "replace")[:400])


def _upload(api, data):
    name, mark = "marceline_%s.jpg" % uuid.uuid4().hex[:10], uuid.uuid4().hex
    body = ('--%s\r\nContent-Disposition: form-data; name="image"; filename="%s"\r\n'
            "Content-Type: image/jpeg\r\n\r\n" % (mark, name)).encode() + data + ("\r\n--%s--\r\n" % mark).encode()
    return json.loads(_call(api + "/upload/image", body, "multipart/form-data; boundary=" + mark))["name"]


def _start(log, scratch):
    py, cwd, paths, _ = _find()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cmd = [py, "-s", os.path.join("ComfyUI", "main.py"), "--listen", "127.0.0.1", "--port", str(port),
           "--disable-auto-launch", "--disable-api-nodes"]
    if paths:
        cmd += ["--extra-model-paths-config", paths]
    # tell ComfyUI about every folder the Models page lists (JSON is valid YAML)
    extra = {"app%d" % i: {"loras": d} for i, d in enumerate(lora_dirs())}
    if extra:
        cfg = os.path.join(os.path.dirname(log.name), "lora-paths.yaml")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump(extra, f)
        cmd += ["--extra-model-paths-config", cfg]
    for name in ("input", "output", "temp"):  # nothing is left behind in ComfyUI's own folders
        os.makedirs(os.path.join(scratch, name), exist_ok=True)
    cmd += ["--input-directory", os.path.join(scratch, "input"), "--output-directory", os.path.join(scratch, "output"),
            "--temp-directory", scratch]  # ComfyUI adds its own "temp" inside this one
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_MEI", "_PYI", "PYTHON"))}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=NOWIN)
    return proc, "http://127.0.0.1:%d" % port


def _stop(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/f", "/t", "/pid", str(proc.pid)], capture_output=True, creationflags=NOWIN)
    else:
        proc.kill()


def make(prompt, images, folder, cancelled, loras=None, clip_name=None):
    """images: list of jpeg bytes. Returns the path of the new picture. ComfyUI is closed again afterwards."""
    os.makedirs(folder, exist_ok=True)
    logfile = os.path.join(folder, "comfy.log")
    scratch = os.path.join(folder, "_scratch")
    shutil.rmtree(scratch, ignore_errors=True)  # left over if the app was closed mid-picture
    with open(logfile, "wb") as log:
        proc, api = _start(log, scratch)
        try:
            end = time.time() + 900

            def wait():
                if cancelled():
                    raise RuntimeError("stopped")
                if proc.poll() is not None:
                    raise RuntimeError("ComfyUI closed by itself, see " + logfile)
                if time.time() > end:
                    raise RuntimeError("it took more than 15 minutes")
                time.sleep(1)

            while True:
                wait()
                try:
                    _call(api + "/system_stats", timeout=3)
                    break
                except OSError:
                    pass
            names = [_upload(api, d) for d in images[:2]]
            payload = graph(prompt, names, random.getrandbits(48), loras=loras, clip_name=clip_name)
            body = {"prompt": payload, "client_id": uuid.uuid4().hex}
            pid = json.loads(_call(api + "/prompt", json.dumps(body).encode()))["prompt_id"]
            while True:
                wait()
                done = json.loads(_call(api + "/history/" + pid, timeout=60)).get(pid)
                if done:
                    break
            shots = [i for o in done.get("outputs", {}).values() for i in o.get("images", [])]
            if not shots:
                raise RuntimeError("no picture came out, see " + logfile)
            q = urllib.parse.urlencode({k: shots[0].get(k, "") for k in ("filename", "subfolder", "type")})
            path = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S") + ".png")
            with open(path, "wb") as f:
                f.write(_call(api + "/view?" + q, timeout=60))
            return path
        finally:
            _stop(proc)
            shutil.rmtree(scratch, ignore_errors=True)
