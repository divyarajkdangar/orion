#!/usr/bin/env python3
# ============================================================
#  ORION VOICE ENGINE v4.0 - ears and voice, all on this Mac
#  The HUD streams the microphone here over a local WebSocket
#  and gets speech events and audio back. No cloud speech API.
#    hear   Silero VAD finds speech (0.06 ms per frame)
#           Smart Turn v3 decides whether you have finished
#           Parakeet TDT turns the speech into text (~50 ms)
#    speak  Phonon 31m (Gradium, built on Kyutai's Pocket TTS),
#           sentence by sentence while Claude is still writing:
#           first audio ~10 ms, a short sentence in ~40 ms.
#           Kokoro-82M is the fallback engine
#    barge-in  while ORION talks, sustained speech from you
#           pauses it; real words stop it, an echo of its own
#           voice or a cough lets it carry on
#  Runs in its own Python (~/.orion_voice/venv, MLX on Apple
#  Silicon). Started and kept alive by the bridge.
# ============================================================
import asyncio, collections, difflib, hashlib, hmac, json, os, re, secrets, struct, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

try:                    # check secure connections against the Mac's own list of trusted certificates, so antivirus
    import truststore   # software or a school or company network that inspects them does not break the model download
    truststore.inject_into_ssl()
except Exception:
    pass

PORT        = int(os.environ.get("ORION_VOICE_PORT") or 8766)
KEY         = os.environ.get("ORION_VOICE_KEY") or ""     # shared with the window through the bridge; never sent over the socket
# A window that was opened before this key existed still greets with the bridge token. The engine never holds that
# token, only its SHA-256, which is enough to recognise it. (A bridge from before the key passes the token itself.)
OLD_SHA     = os.environ.get("ORION_TOKEN_SHA") or (hashlib.sha256(os.environ["ORION_TOKEN"].encode()).hexdigest()
                                                    if os.environ.get("ORION_TOKEN") else "")
BRIDGE_PORT = os.environ.get("ORION_PORT") or "8765"
BRIDGE_PID  = int(os.environ.get("ORION_BRIDGE_PID") or 0)
HOME        = os.path.expanduser("~/.orion_voice")
CONF_FILE   = os.path.join(HOME, "config.json")

SR_IN, FRAME = 16000, 512            # Silero wants 512-sample frames at 16 kHz (32 ms)
FRAME_MS = 1000.0 * FRAME / SR_IN
SR_OUT = 24000

# ---------------- TUNING ----------------
START_T         = 0.55    # speech probability that opens a turn...
END_T           = 0.35    # ...and below this it counts as silence again
START_FRAMES    = 3       # ~100 ms of speech before a turn opens
PRE_ROLL        = 15      # frames kept from before the start (~480 ms), so the first syllable is not clipped
PAUSE_MS        = 260     # a pause this long asks the turn model "are they done?"
SURE_T          = 0.80    # turn model this sure: reply at once
MAYBE_T         = 0.45    # this sure: wait MAYBE_MS in total first
MAYBE_MS        = 520
MAX_SIL_MS      = 2000    # silence that always ends the turn, even mid-thought
MIN_SPEECH_MS   = 160     # shorter than this is a click or a cough
MAX_UTT_S       = 40
PARTIAL_EVERY   = 0.45    # live captions while you speak
# while ORION is speaking (your voice has to get past its own)
PLAY_START_T    = 0.72
PLAY_FRAMES     = 4       # ~130 ms: lower the voice
BARGE_MS        = 450     # this much speech: check it is not ORION's own echo, then pause the voice
PLAY_GRACE_MS   = 350     # right after it starts talking the echo canceller is still settling...
FIRST_GRACE_MS  = 2500    # ...and the first time after the mic opens it needs a few seconds (measured by others on Macs)
PLAY_TAIL_MS    = 280     # room echo after it stops
ECHO_MARGIN     = 2.2     # your voice must be this many times louder than what leaks from the speakers
GAIN            = {"phonon": 1.25, "kokoro": 2.4}     # lift each engine to the same loudness
# -----------------------------------------

DEFAULTS = {"voice": "Edwin", "speed": 1.0, "stt": "parakeet-v2"}
VOICES = [   # offered in the HUD: (id, engine, name shown). Descriptions follow each publisher's own voice notes.
    ("Edwin", "phonon", "Edwin: British, efficient and firm"),
    ("Hugh", "phonon", "Hugh: British, soft and attentive"),
    ("Spencer", "phonon", "Spencer: British, light and patient"),
    ("Toby", "phonon", "Toby: British, quick and friendly"),
    ("Preston", "phonon", "Preston: American, trim and steady"),
    ("Miles", "phonon", "Miles: American, resonant and decisive"),
    ("Trevor", "phonon", "Trevor: American, warm and upbeat"),
    ("Maeve", "phonon", "Maeve: British woman, sparky and efficient"),
    ("Bryony", "phonon", "Bryony: British woman, rich and relaxed"),
    ("Delia", "phonon", "Delia: American woman, low and direct"),
    ("Harper", "phonon", "Harper: American woman, modern and confident"),
    ("bm_george", "kokoro", "George (Kokoro): British, calm"),
    ("am_michael", "kokoro", "Michael (Kokoro): American"),
    ("af_heart", "kokoro", "Heart (Kokoro): American woman"),
]
ENGINE = dict((v, e) for v, e, _ in VOICES)
PHONON_REPO = "hf://gradium/phonon-31m-en"
STT_REPOS = {"parakeet-v2": "mlx-community/parakeet-tdt-0.6b-v2", "parakeet-v3": "mlx-community/parakeet-tdt-0.6b-v3",
             "whisper": "mlx-community/whisper-large-v3-turbo"}     # whisper: slower, an option if accents trip Parakeet
TTS_REPO = "prince-canuma/Kokoro-82M"
TURN_REPO = "mlx-community/smart-turn-v3"

FILLER_RE = re.compile(r"^\W*(?:u+h+|u+m+|h+m+|m+h*m+|a+h+|o+h+|e+r+|huh|hm+|mhm|uh[- ]huh)\W*$", re.I)
STOP_WORDS_RE = re.compile(r"^\W*(?:(?:hey\s+)?orion\W*)?(?:stop|wait|hold on|quiet|enough|cancel|pause|shut up|never ?mind|"
                           r"okay stop|ok stop|stop it|stop talking)\W*$", re.I)
ABBR_RE = re.compile(r"(?:\b(?:mr|mrs|ms|dr|st|vs|etc|e\.g|i\.e|a\.m|p\.m|no|inc|ltd|jr|sr)|\b[a-z])$", re.I)

# MLX models must be loaded and used on one and the same thread. Phonon runs on the CPU with its own threads,
# so speaking and hearing never wait for each other.
MLX = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx")
TTSX = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
M = {"vad": None, "turn": None, "stt": None, "phonon": None, "kokoro": None, "logmel": None, "mx": None, "whisper": None}
CONF = dict(DEFAULTS)
CACHE = collections.OrderedDict()     # short phrases already synthesized: (voice, speed, text) -> int16 PCM


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------- getting the models: say why it failed, and try again ----------------
def set_status(**kw):
    """What the engine is doing about its models, for the bridge to show in the window (voice/status.json)."""
    try:
        kw["ts"] = time.time()
        tmp = os.path.join(HOME, "status.json.tmp")
        with open(tmp, "w") as f:
            json.dump(kw, f)
        os.replace(tmp, os.path.join(HOME, "status.json"))
    except Exception:
        pass


def download_trouble(e):
    """What went wrong while fetching or loading the models, as (kind, plain words)."""
    t = "%s: %s" % (type(e).__name__, e)
    low = t.lower()
    if getattr(e, "errno", None) == 28 or "no space left" in low or "disk space" in low:
        return "disk", "There is not enough free disk space for the speech models. They need about 2.5 GB."
    if re.search(r"certificate|\bssl\b|\btls\b", low):
        return "tls", ("The secure connection to huggingface.co, where the speech models are kept, could not be checked. "
                       "Antivirus or network-filter software that inspects secure connections can cause this.")
    if re.search(r"\b429\b|too many requests|rate limit", low):
        return "busy", "huggingface.co, where the speech models are kept, is limiting downloads right now."
    if re.search(r"\b(403|451)\b|forbidden", low):
        return "blocked", "huggingface.co, where the speech models are kept, refused the download. A network filter may be blocking it."
    if re.search(r"connect|resolve|getaddrinfo|nodename|name or service|unreachable|timed? ?out|timeout|network|offline|"
                 r"internet|reset by peer|broken pipe|remote end closed|max retries", low):
        return "network", ("Orion could not reach huggingface.co to download its speech models. Check the internet connection. "
                           "A VPN, a firewall app or a school or work network can block it.")
    return "other", "The speech models could not be loaded: " + t[:180]


def disk_short():
    """Too little room for the models: say so instead of starting a download that cannot finish."""
    import shutil
    where = os.environ.get("HF_HOME") or os.path.expanduser("~/.cache/huggingface")
    try:
        os.makedirs(where, exist_ok=True)
        free = shutil.disk_usage(where).free
    except Exception:
        return ""
    return ("only %.1f GB of disk space is free" % (free / 1e9)) if free < 1.0e9 else ""


def retry_later(attempt, err, wait=None):
    """The models could not be fetched or loaded. Write down why, wait, then start this engine afresh (same process,
    so the bridge sees it still working): no crash loop, and the window can say what is wrong. Every other try goes
    without Xet, Hugging Face's newer download system, in case that is what the network blocks."""
    kind, why = download_trouble(err)
    if wait is None:
        wait = min(300, 20 * 2 ** min(attempt - 1, 4))          # 20 s, 40 s, 80 s, 160 s, then every 5 minutes
    log("speech models: try %d did not work (%s: %s). Trying again in %d s" % (attempt, kind, str(err)[:300], wait))
    set_status(state="retrying", kind=kind, why=why, attempt=attempt, next=time.time() + wait)
    time.sleep(wait)
    env = dict(os.environ, ORION_VOICE_ATTEMPT=str(attempt + 1))
    if kind != "disk":
        env["HF_HUB_DISABLE_XET"] = "1" if attempt % 2 == 1 else "0"
    os.execve(sys.executable, [sys.executable] + sys.argv, env)


def load_conf():
    try:
        with open(CONF_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict):
            CONF.update((k, d[k]) for k in DEFAULTS if k in d)
    except Exception:
        pass
    if CONF["voice"] not in ENGINE:
        CONF["voice"] = DEFAULTS["voice"]
    if CONF["stt"] not in STT_REPOS:
        CONF["stt"] = DEFAULTS["stt"]
    try:
        CONF["speed"] = max(0.7, min(1.4, float(CONF["speed"])))
    except Exception:
        CONF["speed"] = DEFAULTS["speed"]


def save_conf():
    try:
        tmp = CONF_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(CONF, f, indent=1)
        os.replace(tmp, CONF_FILE)
    except Exception:
        pass


# ------------------------------------------------------------
#  MODELS
# ------------------------------------------------------------
class Vad(object):
    """Silero VAD through onnxruntime: one 512-sample frame in, speech probability out."""

    def __init__(self):
        import onnxruntime as ort, silero_vad
        path = os.path.join(os.path.dirname(silero_vad.__file__), "data", "silero_vad.onnx")
        try:
            ort.disable_telemetry_events()         # this library can report usage to its maker: never from ORION
        except Exception:
            pass
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self.sess = ort.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.sr = np.array(SR_IN, dtype=np.int64)

    def new_state(self):
        return [np.zeros((2, 1, 128), dtype=np.float32), np.zeros((1, 64), dtype=np.float32)]

    def prob(self, st, frame):
        x = np.concatenate([st[1], frame.reshape(1, -1)], axis=1)
        out, st[0] = self.sess.run(None, {"input": x, "state": st[0], "sr": self.sr})
        st[1] = x[:, -64:]
        return float(out[0][0])


# The accent-tolerant model (Whisper) writes "Thank you." for ANY sound that is not speech: silence, a click, typing.
# Measured 2026-11-26: six kinds of non-speech all came back as "Thank you.", with scores no different from real speech.
# So one of these stock phrases after only a short burst of sound is treated as noise.
GHOST_RE = re.compile(r"^\W*(?:thank you(?: very much| so much)?|thanks(?: for watching)?|thank you for watching|bye(?:[- ]bye)?|you)\W*$", re.I)
GHOST_MAX_MS = 500


def repo_on_disk(repo):
    """Has this model been downloaded already?"""
    base = os.path.join(os.environ.get("HF_HOME") or os.path.expanduser("~/.cache/huggingface"), "hub",
                        "models--" + repo.replace("/", "--"), "snapshots")
    try:
        for snap in os.listdir(base):
            for root, _, files in os.walk(os.path.join(base, snap)):
                for f in files:
                    if os.path.getsize(os.path.join(root, f)) > 50000000:
                        return True
    except OSError:
        pass
    return False


def load_hearing():
    """Runs on the MLX thread: speech-to-text and the turn model."""
    t0 = time.time()
    import mlx.core as mx
    M["mx"] = mx
    if CONF["stt"] == "whisper":
        import mlx_whisper
        M["whisper"] = mlx_whisper
    else:
        from parakeet_mlx import from_pretrained
        from parakeet_mlx.audio import get_logmel
        M["stt"] = from_pretrained(STT_REPOS[CONF["stt"]])
        M["logmel"] = get_logmel
    from mlx_audio.vad import load as load_vad
    M["turn"] = load_vad(TURN_REPO)
    stt(np.zeros(SR_IN, dtype=np.float32))            # first calls compile the graphs: now, not on the first real sentence
    turn_prob(np.zeros(SR_IN, dtype=np.float32))
    return time.time() - t0


def load_kokoro():
    """Runs on the MLX thread, only when a Kokoro voice is chosen (or Phonon is unavailable)."""
    if M["kokoro"] is None:
        from mlx_audio.tts.utils import load_model
        M["kokoro"] = load_model(TTS_REPO)
    return M["kokoro"]


def load_voice():
    """Runs on the TTS thread: Phonon."""
    t0 = time.time()
    import ptts
    M["phonon"] = ptts.TTS(PHONON_REPO, lang="en", quant="q8")
    return time.time() - t0


def load_models():
    M["vad"] = Vad()
    hear = MLX.submit(load_hearing)
    try:
        t_voice = TTSX.submit(load_voice).result()
    except Exception as e:
        log("Phonon could not load (%s): using Kokoro" % str(e)[:160])
        t_voice = -1
        if ENGINE.get(CONF["voice"]) == "phonon":
            CONF["voice"] = "bm_george"
    t_hear = hear.result()
    t0 = time.time()
    for phrase in ("Ready.", "On it.", "Done.", "Let me check."):
        speak_pcm(phrase)
    log("models ready: hearing %.1fs, voice %.1fs, warm-up %.1fs (voice %s, stt %s)" % (
        t_hear, t_voice, time.time() - t0, CONF["voice"], CONF["stt"]))


def stt(audio):
    """float32 16 kHz mono -> text."""
    if len(audio) < SR_IN // 2:
        audio = np.concatenate([audio, np.zeros(SR_IN // 2 - len(audio), dtype=np.float32)])
    if M["whisper"] is not None:
        r = M["whisper"].transcribe(audio, path_or_hf_repo=STT_REPOS["whisper"], language="en", temperature=0.0,
                                    condition_on_previous_text=False, no_speech_threshold=0.5)
        return (r.get("text") or "").strip()
    mel = M["logmel"](M["mx"].array(audio), M["stt"].preprocessor_config)
    return (M["stt"].generate(mel)[0].text or "").strip()


def turn_prob(audio):
    """How sure the turn model is that the speaker has finished (0-1). It looks at the last 8 seconds."""
    try:
        return float(M["turn"].predict_endpoint(audio[-8 * SR_IN:], sample_rate=SR_IN).probability)
    except Exception:
        return 1.0


SAY_AS = [(re.compile(r"\bORION\b"), "Orion"), (re.compile(r"\s*&\s*"), " and "), (re.compile(r"(\d)\s*%"), r"\1 percent"),
          (re.compile(r"\bvs\.?\b", re.I), "versus"), (re.compile(r"\betc\.?(?=\s|$)", re.I), "et cetera"),
          (re.compile(r"\be\.g\.", re.I), "for example"), (re.compile(r"\bi\.e\.", re.I), "that is"),
          (re.compile(r"(\d)\s*GB\b"), r"\1 gigabytes"), (re.compile(r"(\d)\s*MB\b"), r"\1 megabytes"),
          (re.compile(r"(\d)\s*TB\b"), r"\1 terabytes"), (re.compile(r"(\d)\s*°\s*C\b"), r"\1 degrees Celsius"),
          (re.compile(r"(\d)\s*°\s*F\b"), r"\1 degrees Fahrenheit"), (re.compile(r"(\d)\s*°"), r"\1 degrees"),
          (re.compile(r"\bWi-?Fi\b"), "wifi"), (re.compile(r"\bmacOS\b"), "mac O S"), (re.compile(r"https?://\S+"), "a link")]


def speakable(text):
    """Text as it should be said: no markup, no emoji, symbols spelled out."""
    t = re.sub(r"```[\s\S]*?```", " ", str(text or ""))
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)               # [label](url) -> label
    t = re.sub(r"^\s{0,3}(?:[#>]+|[-*+]|\d+[.)])\s+", "", t, flags=re.M)
    t = re.sub(r"[*_~#|<>\[\]{}\\^]", "", t)
    for rx, rep in SAY_AS:
        t = rx.sub(rep, t)
    t = re.sub(r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE00-\U0000FE0F\U0001F1E6-\U0001F1FF]", "", t)
    t = re.sub(r"\s*[—–]\s*", ", ", t)                 # dashes read better as a pause
    return re.sub(r"\s+", " ", t).strip()


def synth(text, voice=None, speed=None):
    """One sentence -> int16 PCM at 24 kHz, silence trimmed, loudness evened out.
    Call it through speak_pcm(), which puts it on the right thread for the engine."""
    voice, speed = voice or CONF["voice"], speed or CONF["speed"]
    engine = ENGINE.get(voice, "phonon")
    text = speakable(text)
    if not re.search(r"[A-Za-z0-9]", text):
        return np.zeros(0, dtype=np.int16)
    key = (voice, speed, text)
    hit = CACHE.get(key)
    if hit is not None:
        return hit
    if engine == "phonon":
        a = np.asarray(M["phonon"].synth(text, voice=voice), dtype=np.float32).reshape(-1)
    else:
        parts = [np.array(r.audio, dtype=np.float32).reshape(-1)
                 for r in load_kokoro().generate(text=text, voice=voice, speed=speed, lang_code=voice[0])]
        a = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    if len(a):
        loud = np.where(np.abs(a) > 0.012)[0]
        if len(loud):
            a = a[max(0, loud[0] - int(0.012 * SR_OUT)):min(len(a), loud[-1] + int(0.14 * SR_OUT))]
        a = np.tanh(a * GAIN[engine])                           # louder, with a soft ceiling instead of clipping
        n = min(len(a), int(0.006 * SR_OUT))
        if n > 1:
            ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
            a[:n] *= ramp
            a[-n:] *= ramp[::-1]
    pcm = (a * 32767.0).astype(np.int16)
    if len(text) <= 48:
        CACHE[key] = pcm
        while len(CACHE) > 300:
            CACHE.popitem(last=False)
    return pcm


def tts_thread(voice=None):
    return TTSX if ENGINE.get(voice or CONF["voice"], "phonon") == "phonon" else MLX


def speak_pcm(text, voice=None):
    """Synthesize from any thread."""
    return tts_thread(voice).submit(synth, text, voice).result()


def words(s):
    return re.findall(r"[a-z0-9']+", str(s or "").lower())


def is_echo(heard, spoken):
    """Is what the mic picked up just ORION's own sentence coming back from the speakers?"""
    a, b = words(heard), words(spoken)
    if len(a) < 3 or not b:
        return False
    match = sum(blk.size for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return match / float(len(a)) >= 0.7


def split_speech(buf, first, final):
    """Cut text that is still arriving into pieces worth speaking. Returns (pieces, rest).
    Whole sentences; the very first piece may end at a comma so the voice starts sooner."""
    out = []
    while True:
        cut = None
        for m in re.finditer(r"([.!?…]+[\"')\]]*)(\s+|$)|\n+", buf):
            end, tail = m.end(), buf[m.end():]
            head = buf[:m.start(1) if m.group(1) else m.start()]
            if m.group(1) and m.group(1).startswith(".") and (ABBR_RE.search(head) or re.search(r"\d$", head) and
                                                              re.match(r"\d", tail)):
                continue                                   # "3.5", "a.m.", "Dr." are not sentence ends
            if m.group(1) and not m.group(2) and not final:
                continue                                   # the stream stops right at the dot: more may follow
            if len(buf[:end].strip()) < 2:
                continue
            cut = end
            break
        if cut is None and first and not out:
            m = re.search(r"[,;:]\s", buf[18:])            # the opening clause, once it is long enough to sound natural
            if m:
                cut = 18 + m.end()
        if cut is None and len(buf) > 260:
            k = max(buf.rfind(", ", 0, 240), buf.rfind(" ", 0, 240))
            cut = k + 1 if k > 60 else 240
        if cut is None:
            break
        piece, buf = buf[:cut].strip(), buf[cut:]
        if piece:
            out.append(piece)
    if final and buf.strip():
        out.append(buf.strip())
        buf = ""
    return out, buf


# ------------------------------------------------------------
#  ONE CONNECTED HUD
# ------------------------------------------------------------
class Session(object):
    def __init__(self, ws):
        self.ws = ws
        self.loop = asyncio.get_running_loop()
        self.vad = M["vad"].new_state()
        self.buf = np.zeros(0, dtype=np.float32)
        self.pre = collections.deque(maxlen=PRE_ROLL)
        self.frames = []                 # the utterance being heard
        self.in_speech = False
        self.run_on = 0                  # consecutive speech frames
        self.voiced = 0                  # speech frames in this utterance
        self.sil = 0                     # consecutive silent frames inside an utterance
        self.asked_turn_at = -1          # silence count at which the turn model was last asked
        self.turn_p = None
        self.turn_busy = False
        self.muted = False
        self.playing = False
        self.play_on_ts = 0.0
        self.play_off_ts = 0.0
        self.barge = None                # None / "duck" / "pause": what the HUD was told during this utterance
        self.barge_busy = False
        self.plays = 0                   # how many times ORION has started speaking on this connection
        self.echo_until = 0.0            # its own echo was just heard: do not listen for a moment
        self.quiet = 0                   # consecutive clearly silent frames
        self.echo_hold = 0.0             # loudest echo of its own voice caught during the current reply
        self.noise = 0.002               # room noise level (RMS), learned
        self.echo = 0.0                  # what leaks from the speakers into the mic while ORION talks (RMS), learned
        self.partial_ts = 0.0
        self.partial_busy = False
        self.utt = 0
        self.t_start = 0.0
        # speaking
        self.gen = 0
        self.q = asyncio.Queue()
        self.streams = {}                # reply id -> {"buf", "n", "timer"}
        self.spoken = collections.deque(maxlen=40)    # sentences sent to the speakers (they play long after they are made)
        self.synth_task = asyncio.ensure_future(self.synth_loop())

    async def send(self, **kw):
        try:
            await self.ws.send(json.dumps(kw))
        except Exception:
            pass

    # ---------------- hearing ----------------
    def loud_mode(self):
        """ORION's own voice is (or just was) in the room."""
        return self.playing or (time.time() - self.play_off_ts) * 1000 < PLAY_TAIL_MS

    async def on_audio(self, data):
        if self.muted:
            return
        a = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        self.buf = np.concatenate([self.buf, a]) if len(self.buf) else a
        while len(self.buf) >= FRAME:
            frame, self.buf = self.buf[:FRAME], self.buf[FRAME:]
            await self.on_frame(frame)

    async def on_frame(self, frame):
        p = M["vad"].prob(self.vad, frame)
        rms = float(np.sqrt(np.mean(frame * frame)) + 1e-9)
        loud = self.loud_mode()
        now = time.time()
        if not self.in_speech:
            self.pre.append(frame)
            thr, need = (PLAY_START_T, PLAY_FRAMES) if loud else (START_T, START_FRAMES)
            # your voice has to clear the room noise, and while ORION talks also whatever leaks from the speakers
            gate = max(self.noise * 2.5, max(self.echo * ECHO_MARGIN, self.echo_hold * 1.6) if loud else 0.0)
            grace = PLAY_GRACE_MS if self.plays > 1 else FIRST_GRACE_MS
            blocked = (self.playing and (now - self.play_on_ts) * 1000 < grace) or now < self.echo_until
            if p >= thr and rms > gate and not blocked:
                self.run_on += 1
                self.quiet = 0
            else:
                self.run_on = 0
                if p < 0.2:                                     # nobody is talking: learn the room
                    if loud:
                        self.echo += 0.08 * (rms - self.echo)
                    else:
                        self.noise += 0.02 * (min(rms, 0.02) - self.noise)
                    self.quiet += 1
                    if self.quiet == 64:                        # ~2 s of clear silence: start the detector fresh
                        self.vad = M["vad"].new_state()
                else:
                    self.quiet = 0
            if self.run_on >= need:
                self.in_speech, self.voiced, self.sil = True, self.run_on, 0
                self.frames = list(self.pre)
                self.pre.clear()
                self.asked_turn_at, self.turn_p, self.barge = -1, None, None
                self.utt += 1
                self.t_start = now
                self.partial_ts = now
                if loud:
                    self.barge = "duck"
                await self.send(type="speech_start", playing=bool(loud), utt=self.utt)
            return
        # inside an utterance
        self.frames.append(frame)
        if p >= END_T:
            self.voiced += 1
            self.sil = 0
            self.turn_p, self.asked_turn_at = None, -1
            if self.barge == "duck" and self.voiced * FRAME_MS >= BARGE_MS and not self.barge_busy:
                self.barge_busy = True
                asyncio.ensure_future(self.check_barge(np.concatenate(self.frames), self.utt))
        else:
            self.sil += 1
        sil_ms = self.sil * FRAME_MS
        dur_s = len(self.frames) * FRAME / float(SR_IN)
        if (self.sil == 0 and not self.partial_busy and now - self.partial_ts >= PARTIAL_EVERY and
                self.voiced * FRAME_MS >= 400 and self.barge != "duck"):
            self.partial_ts, self.partial_busy = now, True
            asyncio.ensure_future(self.partial(np.concatenate(self.frames), self.utt))
        if self.voiced * FRAME_MS < MIN_SPEECH_MS:
            if sil_ms >= 200:                                   # a click, not a word
                await self.drop("short")
            return
        if sil_ms >= PAUSE_MS and self.turn_p is None and not self.turn_busy and self.asked_turn_at != 0:
            self.turn_busy, self.asked_turn_at = True, 0
            asyncio.ensure_future(self.ask_turn(np.concatenate(self.frames), self.utt))
        done = False
        if sil_ms >= MAX_SIL_MS or dur_s >= MAX_UTT_S:
            done = True
        elif self.turn_p is not None and sil_ms >= PAUSE_MS:
            done = self.turn_p >= SURE_T or (self.turn_p >= MAYBE_T and sil_ms >= MAYBE_MS)
        if done:
            await self.finish()

    def spoken_text(self, secs=180):
        """Everything ORION may still be saying. Speech is synthesized far faster than it plays,
        so a sentence made a minute ago can be the one coming out of the speakers now."""
        return " ".join(t for ts, t in self.spoken if time.time() - ts < secs)

    async def check_barge(self, audio, utt):
        """Half a second of speech while ORION is talking. Its own words coming back from the speakers?
        Then carry on. Anything else: hold the voice and listen."""
        try:
            text = await self.loop.run_in_executor(MLX, stt, audio)
        except Exception:
            text = ""
        self.barge_busy = False
        if utt != self.utt or not self.in_speech or self.barge != "duck":
            return
        if is_echo(text, self.spoken_text()) and not STOP_WORDS_RE.match(text):
            log("echo of own voice ignored: %r" % text)
            self.echo_until = time.time() + 1.2
            level = float(np.sqrt(np.mean(audio[-SR_IN // 2:] ** 2)))
            self.echo = max(self.echo, level)
            self.echo_hold = max(self.echo_hold, level)      # for the rest of this reply, be louder than that to cut in
            await self.drop("echo")
            return
        self.barge = "pause"
        await self.send(type="barge_in", utt=utt, text=text)

    async def ask_turn(self, audio, utt):
        try:
            p = await self.loop.run_in_executor(MLX, turn_prob, audio)
        except Exception:
            p = 1.0
        self.turn_busy = False
        if utt == self.utt and self.in_speech and self.sil > 0:
            self.turn_p = p

    async def partial(self, audio, utt):
        try:
            text = await self.loop.run_in_executor(MLX, stt, audio)
            if utt == self.utt and self.in_speech and text:
                await self.send(type="partial", text=text, utt=utt)
        except Exception:
            pass
        self.partial_busy = False

    def reset_hearing(self):
        self.in_speech, self.frames, self.run_on, self.voiced, self.sil = False, [], 0, 0, 0
        self.turn_p, self.asked_turn_at = None, -1

    async def drop(self, why):
        was = self.barge
        self.reset_hearing()
        self.barge = None
        await self.send(type="noise", why=why, utt=self.utt, resume=bool(was))

    async def finish(self):
        audio = np.concatenate(self.frames)
        utt, barge, voiced = self.utt, self.barge, self.voiced
        sil_ms, turn_p = self.sil * FRAME_MS, self.turn_p
        rms = float(np.sqrt(np.mean(audio * audio)))
        self.reset_hearing()
        self.barge = None
        t0 = time.time()
        try:
            text = await self.loop.run_in_executor(MLX, stt, audio)
        except Exception as e:
            log("stt failed:", e)
            text = ""
        stt_ms = int((time.time() - t0) * 1000)
        spoken = self.spoken_text()
        why = None
        if not words(text) or FILLER_RE.match(text):
            why = "empty"
        elif M["whisper"] is not None and GHOST_RE.match(text) and voiced * FRAME_MS < GHOST_MAX_MS:
            why = "ghost"
        elif barge and not STOP_WORDS_RE.match(text) and is_echo(text, spoken):
            why = "echo"
        log("heard #%d %.1fs voiced=%dms wait=%dms turn=%s stt=%dms rms=%.4f noise=%.4f echo=%.4f%s -> %r%s" % (
            utt, len(audio) / float(SR_IN), voiced * FRAME_MS, sil_ms, "%.2f" % turn_p if turn_p is not None else "-",
            stt_ms, rms, self.noise, self.echo, " barge=" + barge if barge else "", text, " [%s]" % why if why else ""))
        if why:
            await self.send(type="noise", why=why, utt=utt, resume=bool(barge), text=text)
            return
        await self.send(type="final", text=text, utt=utt, barge=bool(barge),
                        ms={"speech": int(len(audio) * 1000.0 / SR_IN), "wait": int(sil_ms), "stt": stt_ms,
                            "turn": round(turn_p, 2) if turn_p is not None else None})

    # ---------------- speaking ----------------
    def stream(self, sid):
        s = self.streams.get(sid)
        if s is None:
            s = self.streams[sid] = {"buf": "", "n": 0, "timer": None}
        return s

    def feed(self, sid, text, final=False):
        s = self.stream(sid)
        if s["timer"]:
            s["timer"].cancel()
            s["timer"] = None
        s["buf"] += text
        pieces, s["buf"] = split_speech(s["buf"], first=(s["n"] == 0), final=final)
        for piece in pieces:
            s["n"] += 1
            self.q.put_nowait((self.gen, sid, piece))
        if final:
            self.streams.pop(sid, None)
            self.q.put_nowait((self.gen, sid, None))
        elif s["buf"].strip() and re.search(r"[.!?…][\"')\]]*\s*$", s["buf"]):
            # the text stopped right at a full stop: if nothing follows in a moment, it was the end of a sentence
            s["timer"] = self.loop.call_later(0.14, self.flush_sentence, sid, self.gen)

    def flush_sentence(self, sid, gen):
        s = self.streams.get(sid)
        if not s or gen != self.gen:
            return
        s["timer"] = None
        piece, s["buf"] = s["buf"].strip(), ""
        if piece and not (ABBR_RE.search(piece.rstrip(".")) and len(piece) < 12):
            s["n"] += 1
            self.q.put_nowait((self.gen, sid, piece))
        elif piece:
            s["buf"] = piece + " "

    def cancel_speech(self):
        self.gen += 1
        for s in self.streams.values():
            if s["timer"]:
                s["timer"].cancel()
        self.streams.clear()
        while not self.q.empty():
            try:
                self.q.get_nowait()
            except Exception:
                break

    async def synth_loop(self):
        seq = 0
        while True:
            gen, sid, text = await self.q.get()
            if gen != self.gen:
                continue
            if text is None:
                await self.send(type="tts_done", id=sid)
                continue
            t0 = time.time()
            try:
                pcm = await self.loop.run_in_executor(tts_thread(), synth, text)
            except Exception as e:
                log("tts failed:", e, repr(text[:60]))
                continue
            if gen != self.gen or not len(pcm):
                continue
            seq += 1
            head = json.dumps({"type": "audio", "id": sid, "seq": seq, "sr": SR_OUT, "text": text, "samples": int(len(pcm)),
                               "synth_ms": int((time.time() - t0) * 1000)}).encode()
            try:
                await self.ws.send(struct.pack("<I", len(head)) + head + pcm.tobytes())
            except Exception:
                return
            self.spoken.append((time.time(), speakable(text)))

    # ---------------- messages from the HUD ----------------
    async def on_json(self, d):
        t = d.get("type")
        if t == "tts":
            self.feed(str(d.get("id") or "x"), str(d.get("text") or ""), final=bool(d.get("final")))
        elif t == "tts_end":
            self.feed(str(d.get("id") or "x"), "", final=True)
        elif t == "tts_break":            # a tool call starts: what was said so far is a complete lead-in
            sid = str(d.get("id") or "x")
            s = self.streams.get(sid)
            if s and s["buf"].strip():
                piece, s["buf"] = s["buf"].strip(), ""
                if s["timer"]:
                    s["timer"].cancel()
                    s["timer"] = None
                s["n"] += 1
                self.q.put_nowait((self.gen, sid, piece))
        elif t == "tts_cancel":
            self.cancel_speech()
        elif t == "playing":
            on = bool(d.get("on"))
            if on and not self.playing:
                self.play_on_ts = time.time()
                self.plays += 1
            if not on and self.playing:
                self.play_off_ts = time.time()
                self.echo_hold = 0.0
            self.playing = on
        elif t == "mute":
            self.muted = bool(d.get("on"))
            if self.muted:
                self.buf = np.zeros(0, dtype=np.float32)
                self.reset_hearing()
                self.pre.clear()
                self.vad = M["vad"].new_state()
        elif t == "config":
            changed = False
            if d.get("voice") in ENGINE and d["voice"] != CONF["voice"]:
                CONF["voice"], changed = d["voice"], True
            if d.get("speed") is not None:
                try:
                    sp = max(0.7, min(1.4, float(d["speed"])))
                    if sp != CONF["speed"]:
                        CONF["speed"], changed = sp, True
                except Exception:
                    pass
            if changed:
                save_conf()
                CACHE.clear()
            await self.send(type="config", voice=CONF["voice"], speed=CONF["speed"], stt=CONF["stt"])
            if d.get("stt") in STT_REPOS and d["stt"] != CONF["stt"]:
                CONF["stt"] = d["stt"]                 # a different hearing model: save it and start over with it loaded
                save_conf()
                if not repo_on_disk(STT_REPOS[CONF["stt"]]):
                    try:                               # it has to be downloaded first: the window then says so instead of "starting"
                        os.remove(os.path.join(HOME, "models_ready"))
                    except OSError:
                        pass
                log("hearing model changed to %s: restarting" % CONF["stt"])
                await asyncio.sleep(0.2)
                os._exit(0)
        elif t == "ping":
            await self.send(type="pong", t=d.get("t"))

    def close(self):
        self.cancel_speech()
        self.synth_task.cancel()


async def handler(ws):
    # Both sides hold the same key and neither sends it: the window sends a random number, the engine answers with
    # its keyed hash and a random number of its own, the window answers that one. A program that merely sits on this
    # port learns nothing, and a page without the key cannot use the engine.
    def proof(msg):
        return hmac.new(KEY.encode(), str(msg).encode(), hashlib.sha256).hexdigest()
    try:
        first = await asyncio.wait_for(ws.recv(), timeout=5)
        d = json.loads(first) if isinstance(first, str) else {}
        if d.get("type") != "hello":
            await ws.close(code=4401, reason="hello expected")
            return
        if "token" in d:                    # the old greeting: a window that was opened before the shared key existed
            given = hashlib.sha256(str(d.get("token")).encode()).hexdigest()
            if not OLD_SHA or not hmac.compare_digest(given, OLD_SHA):
                await ws.close(code=4401, reason="bad token")
                return
        else:
            nonce = str(d.get("nonce") or "")
            if not KEY or len(nonce) < 16:
                await ws.close(code=4401, reason="hello expected")
                return
            mine = secrets.token_hex(16)
            await ws.send(json.dumps({"type": "proof", "proof": proof(nonce), "challenge": mine}))
            second = await asyncio.wait_for(ws.recv(), timeout=5)
            a = json.loads(second) if isinstance(second, str) else {}
            if a.get("type") != "auth" or not hmac.compare_digest(str(a.get("proof") or ""), proof(mine)):
                await ws.close(code=4401, reason="not ORION's window")
                return
    except Exception:
        return
    s = Session(ws)
    log("HUD connected")
    await s.send(type="ready", voice=CONF["voice"], speed=CONF["speed"], stt=CONF["stt"], sr_in=SR_IN, sr_out=SR_OUT,
                 voices=[{"id": v, "name": n, "engine": e} for v, e, n in VOICES])
    try:
        async for msg in ws:
            if isinstance(msg, (bytes, bytearray)):
                await s.on_audio(msg)
            else:
                try:
                    await s.on_json(json.loads(msg))
                except Exception as e:
                    log("bad message:", e)
    except Exception:
        pass
    finally:
        s.close()
        log("HUD disconnected")


async def watch_parent():
    """The bridge started this process: when the bridge is gone, so is this."""
    while BRIDGE_PID:
        try:
            os.kill(BRIDGE_PID, 0)
        except OSError:
            log("bridge is gone: exiting")
            os._exit(0)
        await asyncio.sleep(3)


async def main():
    from websockets.asyncio.server import serve
    origins = ["http://127.0.0.1:" + BRIDGE_PORT, "http://localhost:" + BRIDGE_PORT, None]
    async with serve(handler, "127.0.0.1", PORT, origins=origins, max_size=4 * 1024 * 1024, ping_interval=20,
                     ping_timeout=20, compression=None):
        log("voice engine listening on 127.0.0.1:%d" % PORT)
        asyncio.ensure_future(watch_parent())
        await asyncio.Future()


if __name__ == "__main__":
    os.makedirs(HOME, exist_ok=True)
    load_conf()

    def _parent_thread():           # from the first second, also while models are still downloading
        while BRIDGE_PID:
            try:
                os.kill(BRIDGE_PID, 0)
            except OSError:
                os._exit(0)
            time.sleep(2)
    threading.Thread(target=_parent_thread, daemon=True).start()
    attempt = int(os.environ.get("ORION_VOICE_ATTEMPT") or 1)
    log("loading models..." + (" (try %d%s)" % (attempt, ", without Xet" if os.environ.get("HF_HUB_DISABLE_XET") == "1" else "")
                               if attempt > 1 else ""))
    set_status(state="loading", attempt=attempt)
    try:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")          # the models are on disk: no network check on every start
        load_models()
    except Exception as e:
        if os.environ.get("HF_HUB_OFFLINE") == "1":
            log("offline load failed (%s): fetching the models" % str(e)[:120])
            # huggingface_hub reads HF_HUB_OFFLINE once, when it is imported, and the speech packages keep their own
            # references to its functions: only a fresh process really goes online (same process id for the bridge)
            os.execve(sys.executable, [sys.executable] + sys.argv, dict(os.environ, HF_HUB_OFFLINE="0"))
        os.environ["HF_HUB_OFFLINE"] = "0"
        for k in list(sys.modules):
            if k.startswith(("huggingface_hub", "mlx_whisper")):
                sys.modules.pop(k, None)
        M["whisper"] = None
        try:
            short = disk_short()
            if short:
                raise OSError(28, "not enough disk space for the speech models: " + short)
            load_models()
        except Exception as e2:
            if CONF["stt"] != "parakeet-v2":
                # the optional hearing model could not be fetched or loaded: go back to the standard one rather than
                # leave ORION without ears and voice
                log("hearing model %s could not be loaded (%s): back to the fast one" % (CONF["stt"], str(e2)[:160]))
                CONF["stt"] = "parakeet-v2"
                M["whisper"] = None
                save_conf()
                retry_later(attempt, e2, wait=0)
            retry_later(attempt, e2)
    set_status(state="ready")
    try:
        with open(os.path.join(HOME, "models_ready"), "w") as fh:        # tells the bridge the one-time download is done
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    except Exception:
        pass
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
