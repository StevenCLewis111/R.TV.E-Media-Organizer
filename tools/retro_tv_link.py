"""
retro_tv_link.py: when the Organizer renames, moves or converts a file, the Retro TV Emulator is told where it went, so its
channels, schedules and HUB keep playing it without being set up again.

The emulator saves file paths in (see its scripts/profile/project_move.py, which does the same when its own folder moves):
    <project>/retro_config.json                         the Regular profile's channels and their file lists
    <project>/main/data/*.json                          saved positions and the guide
    <project>/main/data/.json/**                        every server profile (server/<name>/retro.config.json) and user channel file
    <project>/main/data/media_library/library.sqlite3   (file facts, the HUB's played record and planned rows)
    (an installed build has main/ inside _internal/)
Every saved path that starts with a moved file or folder is rewritten to its new place: the same rules the emulator uses
(either slash, any case; a lower-case HUB key stays lower-case). Its own lock (logs/project_move.lock) is held meanwhile.

The HUB knows a file by its content key (size + SHA-1 of three 64 KB samples, media_library.compute_identity_key) and
remembers, per path, the size and time it had (path_keys). A moved file keeps its bytes, so its scan results come with
the path. A converted file is new bytes: its key is worked out the HUB's own way, and the old file's scan results (length,
loudness, your own volume and audio track choices, saved captions, for the Regular and every server profile) are put
under it, with its new size and picture size. Only what really changed (the picture box, the header facts) is left for the
emulator to scan again.

While the emulator is running (a show may be playing from a file that's moving):
    1. each file is COPIED to its new place; the old file stays, so whatever is playing keeps playing
    2. the moves are written to the emulator's inbox, main/data/organizer_moves.json  {"moves": [[old, new], ...], "written": t}
       and kept in logs/retro_tv_pending.json
    3. the emulator, if it reads the inbox, refreshes its channels to the new places and lists the old files it has let go
       of in main/data/organizer_moves_done.json  {"released": [old, ...]}: those old files go to the delete folder at once
    4. when the emulator is closed, the saved paths are rewritten (as above) and every old file still waiting goes to the
       delete folder (checked every minute)
"""
import os, json, time, sqlite3, subprocess, threading
import config as C, logs

log = logs.get(__name__)
_PATH_ENDS = ("\\", "/", ":")
PROCESS_NAMES = ("retrotvemulator.exe", "retro_tv_emulator.exe", "retro tv emulator.exe")

def project():
    p = (C.get("retro_tv.project") or "").strip().strip('"')
    return p if p and os.path.isdir(p) else ""

def looks_right(p):
    """is this the emulator's folder? (its settings file, or the program itself)"""
    p = (p or "").strip().strip('"')
    return bool(p) and os.path.isdir(p) and any(os.path.exists(os.path.join(p, n)) for n in
                                                ("retro_config.json", "retro_tv_emulator.py", "RetroTVEmulator.exe", "Retro TV Emulator.exe"))

def _squash(name): return "".join(c for c in name.lower() if c.isalnum())

def places():
    """where a Retro TV Emulator folder usually is: Desktop, Downloads, Documents (OneDrive's too), the home folder, and the
    top of each drive"""
    home = os.path.expanduser("~")
    out = [os.path.join(home, n) for n in ("Desktop", "Downloads", "Documents")]
    for od in (os.environ.get("OneDrive"), os.path.join(home, "OneDrive")):
        if od: out += [os.path.join(od, "Desktop"), os.path.join(od, "Documents")]
    out.append(home)
    if os.name == "nt":
        import string
        out += [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\") and d not in "AB"]
    seen, uniq = set(), []
    for p in out:
        k = os.path.normcase(os.path.normpath(p))
        if k not in seen and os.path.isdir(p): seen.add(k); uniq.append(p)
    return uniq

def find_project(where=None):
    """a folder named like the Retro TV Emulator (RetroTVEmulator, Retro TV Emulator, retro_tv_emulator, …-main) that really is
    one, in the usual places or one folder down in them. None when there isn't one."""
    for base in (where or places()):
        try: entries = [e for e in os.scandir(base) if e.is_dir()]
        except OSError: continue
        for e in entries:
            if not _squash(e.name).startswith("retrotvemulator"): continue
            if looks_right(e.path): return e.path
            try:
                for sub in os.scandir(e.path):                           # e.g. Downloads\RetroTVEmulator-main\RetroTVEmulator
                    if sub.is_dir() and _squash(sub.name).startswith("retrotvemulator") and looks_right(sub.path): return sub.path
            except OSError: pass
    return None

def _pending_path(): return C.path("logs", "retro_tv_pending.json")
def _held_path(): return C.path("logs", "retro_tv_old_files.json")

def live():
    """never copy instead of move (a copy fills the drive): files are always renamed or moved in place. Kept for old callers."""
    return False

# ---------------------------------------------------------------- the emulator's own path rules

class Moves:
    """the moves, ready for quick look-ups: each saved string is checked against its own folders (longest first) instead
    of against every move, so thousands of HUB rows and hundreds of moves take a moment, not minutes"""
    def __init__(self, moves):
        self.by, self.hit = {}, set()                  # hit: the moves something saved was found under
        for old, new in moves:
            k = old.replace("/", "\\").rstrip("\\").lower()
            if k and k not in self.by: self.by[k] = (old, new)
    def __bool__(self): return bool(self.by)
    def __iter__(self): return iter(self.by.values())
    def move(self, text):
        if not isinstance(text, str) or len(text) < 3 or not self.by: return text
        t = text.replace("/", "\\").lower()
        if "\\" not in t: return text                                           # not a path
        cut = len(t) if t.rstrip("\\") in self.by else -1
        if cut < 0:
            i = len(t)
            while True:
                i = t.rfind("\\", 0, i)
                if i <= 0: return text
                if t[:i] in self.by: cut = i; break
        self.hit.add(t[:cut].rstrip("\\"))
        old, new = self.by[t[:cut].rstrip("\\")]
        start = text[:cut]
        if start == start.lower() and old != old.lower(): new = new.lower()      # a lower-case HUB key stays lower-case
        if "/" in start and "\\" not in start: new = new.replace("\\", "/")
        return new + text[cut:]

def rebase_text(text, moves):
    m = moves if isinstance(moves, Moves) else Moves(moves)
    return m.move(text)

def rebase_tree(value, moves):
    if not isinstance(moves, Moves): moves = Moves(moves)
    if isinstance(value, str):
        m = rebase_text(value, moves); return m, int(m != value)
    if isinstance(value, dict):
        out, n = {}, 0
        for k, v in value.items():
            nk, a = rebase_tree(k, moves) if isinstance(k, str) else (k, 0)
            nv, b = rebase_tree(v, moves); out[nk] = nv; n += a + b
        return out, n
    if isinstance(value, list):
        out, n = [], 0
        for v in value:
            nv, a = rebase_tree(v, moves); out.append(nv); n += a
        return out, n
    return value, 0

def ordered(moves):
    """longest first, so a file's own move wins over its folder's"""
    return sorted(((os.path.normpath(str(a)), os.path.normpath(str(b))) for a, b in moves
                   if a and b and os.path.normcase(str(a)) != os.path.normcase(str(b))), key=lambda m: len(m[0]), reverse=True)

# ---------------------------------------------------------------- its saved files
def _main_dir(base):
    for c in (os.path.join(base, "_internal", "main"), os.path.join(base, "main")):
        if os.path.isdir(c): return c
    return os.path.join(base, "main")

def saved_files(base):
    """(json files, library files) of the emulator at base"""
    main = _main_dir(base); data = os.path.join(main, "data")
    js = [os.path.join(base, "retro_config.json")]
    if os.path.isdir(data): js += [os.path.join(data, n) for n in sorted(os.listdir(data)) if n.lower().endswith(".json") and n != "project_folder.json"]
    for folder in (os.path.join(data, ".json"), os.path.join(base, "_internal", "server", ".json"), os.path.join(base, "server", ".json")):
        for r, _d, names in os.walk(folder): js += [os.path.join(r, n) for n in sorted(names) if n.lower().endswith(".json")]
    libs = [os.path.join(f, "library.sqlite3") for f in (os.path.join(data, "media_library"), os.path.join(main, "media_library"), os.path.join(base, "media_library"))]
    return [p for p in js if os.path.isfile(p)], [p for p in libs if os.path.isfile(p)]

def _rewrite_json(path, moves):
    try:
        with open(path, encoding="utf-8") as f: data = json.load(f)
    except (OSError, ValueError) as e: log.info("can't read %s: %s", path, e); return 0
    moved, n = rebase_tree(data, moves)
    if not n: return 0
    tmp = path + ".organizer.tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(moved, f); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path); return n

def _like(t): return t.replace("^", "^^").replace("%", "^%").replace("_", "^_")

def _rewrite_library(path, moves, skip=()):
    """every text column of every table, read once; only the values that change are written"""
    mv = moves if isinstance(moves, Moves) else Moves(moves)
    n = 0
    conn = sqlite3.connect(path, timeout=30)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite^_%' ESCAPE '^'")]
        with conn:
            for t in tables:
                if t in skip: continue
                cols = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % t.replace('"', '""')) if "TEXT" in str(r[2] or "").upper() or not r[2]]
                for c in cols:
                    changes = []
                    for rowid, v in conn.execute('SELECT rowid, "%s" FROM "%s" WHERE typeof("%s") = \'text\'' % (c, t, c)):
                        m = mv.move(v)
                        if m != v: changes.append((m, rowid))
                    if changes:
                        conn.executemany('UPDATE OR REPLACE "%s" SET "%s" = ? WHERE rowid = ?' % (t, c), changes); n += len(changes)
    except sqlite3.Error as e:
        log.warning("library paths in %s not moved: %s", path, e); n = 0
    finally: conn.close()
    return n

# ---------------------------------------------------------------- the HUB: a converted file takes over its original's scan results
_SAMPLE = 64 * 1024

def identity_key(path):
    """the HUB's content key for a file (the same as the emulator's compute_identity_key)"""
    import hashlib
    size = os.path.getsize(path)
    h = hashlib.sha1(); h.update(str(size).encode("ascii"))
    offs = [] if size <= 0 else [0] if size <= _SAMPLE else sorted({0, max(0, size - _SAMPLE), max(0, (size - _SAMPLE) // 2)})
    with open(path, "rb") as f:
        for o in offs: f.seek(o); h.update(f.read(_SAMPLE))
    return f"{size:x}-{h.hexdigest()}"

def _hub_path(p): return os.path.normpath(os.path.abspath(p)).lower()

# what a new copy can't keep from its original: facts about the old bytes, found again by the emulator
_RESCAN = ("picture_box", "picture_box_detector_version", "header_probed_at", "unplayable_strikes", "unplayable_reason",
           "confirmed_unplayable", "share_index_kept", "share_index_at", "remux_file", "remux_size", "remux_version", "remux_reason")

def carry_hub(lib, moves):
    """after the paths moved: every moved file whose bytes changed (a conversion) gets its own HUB key, carrying the old
    file's scan results and your own choices across. Returns how many files were carried."""
    n = 0
    conn = sqlite3.connect(lib, timeout=30)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(library)")]
        if not cols or not [r for r in conn.execute("SELECT name FROM sqlite_master WHERE name='path_keys'")]: return 0
        with conn:
            for _old, new in moves:
                if not os.path.isfile(new): continue
                key_path = _hub_path(new)
                row = conn.execute("SELECT size, mtime, content_key FROM path_keys WHERE norm_path=?", (key_path,)).fetchone()
                if not row: continue
                st = os.stat(new)
                if row[0] == st.st_size and abs(float(row[1]) - st.st_mtime) <= 2: continue          # same bytes: nothing to do
                old_key, new_key = row[2], identity_key(new)
                if new_key != old_key and not conn.execute("SELECT 1 FROM library WHERE content_key=?", (new_key,)).fetchone():
                    src = conn.execute("SELECT * FROM library WHERE content_key=?", (old_key,)).fetchone()
                    if src:
                        rec = dict(zip(cols, src)); rec["content_key"] = new_key; rec["size"] = st.st_size
                        rec["updated_at"] = time.time()
                        for c in _RESCAN:
                            if c in rec: rec[c] = None
                        try:
                            from tools import convert as V
                            i = V.probe(new)
                            if i.get("height") and "height" in rec: rec["width"], rec["height"] = i.get("width"), i["height"]
                        except Exception: pass
                        conn.execute('INSERT INTO library (%s) VALUES (%s)' % (", ".join('"%s"' % c for c in rec), ", ".join("?" * len(rec))), list(rec.values()))
                    for t in ("context_gain", "context_off_gain"):                    # server profiles' own volume choices
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone():
                            tc = [r[1] for r in conn.execute('PRAGMA table_info("%s")' % t)]
                            for r in conn.execute('SELECT * FROM "%s" WHERE content_key=?' % t, (old_key,)).fetchall():
                                d = dict(zip(tc, r)); d["content_key"] = new_key
                                conn.execute('INSERT OR IGNORE INTO "%s" (%s) VALUES (%s)' % (t, ", ".join('"%s"' % c for c in d), ", ".join("?" * len(d))), list(d.values()))
                conn.execute("UPDATE path_keys SET size=?, mtime=?, content_key=?, updated_at=? WHERE norm_path=?",
                             (st.st_size, st.st_mtime, new_key, time.time(), key_path))
                n += 1
    except sqlite3.Error as e: log.warning("HUB keys in %s: %s", lib, e)
    finally: conn.close()
    return n

# ---------------------------------------------------------------- is it running?
def running():
    if os.name != "nt": return False
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=15, creationflags=0x08000000).stdout.lower()
    except Exception: return False
    return any(f'"{n}"' in out for n in PROCESS_NAMES) or "retro_tv_emulator" in out

def _lock(base):
    d = os.path.join(base, "logs"); os.makedirs(d, exist_ok=True); p = os.path.join(d, "project_move.lock")
    end = time.time() + 60
    while True:
        try: os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)); return p
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(p) > 600: os.remove(p); continue
            except OSError: pass
            if time.time() > end: return None
            time.sleep(0.25)

# ---------------------------------------------------------------- the job
def _load_pending():
    try:
        with open(_pending_path(), encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return []

def _save_pending(moves):
    os.makedirs(os.path.dirname(_pending_path()), exist_ok=True)
    with open(_pending_path(), "w", encoding="utf-8") as f: json.dump(moves, f)

def apply(moves, base=None):
    """rewrite the emulator's saved paths now: how many paths changed (None if its lock couldn't be had)"""
    base = base or project()
    mv = ordered([m[:2] for m in moves if len(m) < 3 or m[2] != "copy"])
    cp = ordered([m[:2] for m in moves if len(m) > 2 and m[2] == "copy"])   # an extra copy that went to the delete folder:
    if not base or not (mv or cp): return 0                                  # its channels and schedule play the kept copy
    lk = _lock(base)
    if lk is None: return None
    try:
        js, libs = saved_files(base)
        fast = Moves(mv)
        n = 0
        if cp:                                   # first: an extra copy's channels and schedule rows play the kept copy (not the
            kept = Moves(cp)                     # HUB's own path keys: the kept copy has its own)
            n += sum(_rewrite_json(p, kept) for p in js) + sum(_rewrite_library(p, kept, skip=("path_keys",)) for p in libs)
        n += sum(_rewrite_json(p, fast) for p in js) + sum(_rewrite_library(p, fast) for p in libs)
        _last_hit.clear(); _last_hit.update(fast.hit)
        n += sum(carry_hub(p, mv) for p in libs)
        log.info("Retro TV Emulator: %d saved paths moved (%d moves)", n, len(mv))
        return n
    finally:
        try: os.remove(lk)
        except OSError: pass

def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f: return json.load(f)
    except (OSError, ValueError): return default

def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(data, f)
    os.replace(tmp, path)

def _inbox(base): return os.path.join(_main_dir(base), "data", "organizer_moves.json")
def _done_box(base): return os.path.join(_main_dir(base), "data", "organizer_moves_done.json")

def hold(old_files, delete_to, root):
    """old files left in place while the emulator was open: they go to the delete folder once it lets go of them"""
    have = _read(_held_path(), [])
    have += [{"path": p, "delete_to": delete_to, "root": root} for p in old_files]
    _write(_held_path(), have)

def hold_swap(old, copy, final, delete_to, root):
    """a converted copy waits beside its original while the emulator is open; when it's closed the original goes to the
    delete folder and the copy takes its place (then the emulator's paths are updated)"""
    have = _read(_held_path(), [])
    have.append({"path": old, "delete_to": delete_to, "root": root, "then": [copy, final]})
    _write(_held_path(), have)
    _save_pending(_load_pending() + [[old, final]])

def _put_away(entries):
    """old files -> the delete folder (keeping their place), then empty folders they leave are removed"""
    import shutil
    done = 0
    for e in entries:
        p = e["path"]
        if not os.path.exists(p): continue
        try:
            if e.get("delete_to"):
                root = e.get("root") or os.path.dirname(p)
                rel = os.path.relpath(p, os.path.dirname(root)) if os.path.normcase(p).startswith(os.path.normcase(root)) else os.path.basename(p)
                dest = os.path.join(e["delete_to"], rel); os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.exists(dest): base, ext = os.path.splitext(dest); dest = f"{base} (old){ext}"
                shutil.move(p, dest)
                if e.get("then"):                                         # a converted copy takes the original's place
                    copy, final = e["then"]
                    if os.path.exists(copy) and os.path.normcase(copy) != os.path.normcase(final):
                        if os.path.exists(final): shutil.move(final, dest + ".replaced" + os.path.splitext(final)[1])
                        shutil.move(copy, final)
            else:
                from send2trash import send2trash; send2trash(p)
            done += 1
            d = os.path.dirname(p); root = e.get("root") or ""
            while root and os.path.normcase(d).startswith(os.path.normcase(root) + os.sep):
                if os.listdir(d): break
                os.rmdir(d); d = os.path.dirname(d)
        except Exception as x: log.info("old file %s stays for now: %s", p, x)
    return done

def release(paths=None):
    """put away the old files the emulator has let go of (all of them when paths is None). Returns how many."""
    held = _read(_held_path(), [])
    if not held: return 0
    want = None if paths is None else {os.path.normcase(os.path.normpath(p)) for p in paths}
    go = [e for e in held if want is None or os.path.normcase(os.path.normpath(e["path"])) in want]
    n = _put_away(go)
    _write(_held_path(), [e for e in held if e not in go or os.path.exists(e["path"])])
    return n

_last_hit = set()

def follow(moves):
    """after a batch: the emulator's saved paths are updated now. If it's open, the same moves are made again when it's
    closed (in case it saved its old paths over them meanwhile). Returns a sentence."""
    moves = [list(m) for m in moves if m and m[0] and m[1]]
    if not project() or not moves: return ""
    allm = _load_pending() + moves
    n = apply(allm)
    if n is None:
        _save_pending(allm); return " The Retro TV Emulator was busy, so its saved paths get updated in a minute."
    if running():                                                       # checked again once it's closed: only the moves the
        keep = [m for m in allm                                          # emulator had saved (13,000 moves of files it never
                if str(m[0]).replace("/", "\\").rstrip("\\").lower() in _last_hit]   # knew piled up for Steve and were all
        _save_pending(keep)                                              # made again after every Do it)
    else: _save_pending([])
    return f" Updated {n} saved path{'s' * (n != 1)} in the Retro TV Emulator, so its channels and schedules keep playing them." if n else ""

def _watch(notify):
    while True:
        time.sleep(60)
        try:
            base = project()
            if not base: continue
            done = _read(_done_box(base), {})
            if done.get("released"):                                     # the emulator switched over and let go of these
                n = release(done["released"])
                try: os.remove(_done_box(base))
                except OSError: pass
                if n: notify(f"The Retro TV Emulator switched to the new places: {n} old file{'s' * (n != 1)} went to the delete folder.")
            pend = _load_pending()
            if not running() and (pend or _read(_held_path(), [])):
                k = release()                                            # first the files (copies into place)…
                n = apply(pend) if pend else 0                           # …then the emulator's paths
                if n is not None:
                    _save_pending([])
                    try: os.remove(_inbox(base))
                    except OSError: pass
                    if n or k: notify(f"The Retro TV Emulator is closed now: updated {n} saved path{'s' * (n != 1)} so its channels "
                                      f"play the new places" + (f", and {k} old file{'s' * (k != 1)} went to the delete folder." if k else "."))
        except Exception: log.exception("retro tv pending")

def _old_copies_out(notify):
    """old files kept by the copy-while-open mode of 1.0.1–1.0.6 (it filled drives): to the delete folder now"""
    try:
        held = _read(_held_path(), [])
        if not held: return
        n = release()
        pend = _load_pending()
        if pend and project(): apply(pend); _save_pending([])
        if n: notify(f"Moved {n} old file{'s' * (n != 1)} left behind by earlier versions to your delete folder (they were "
                     "copies of files already renamed). Empty the delete folder to get the space back.")
    except Exception: log.exception("old copies")

def start(notify=lambda text: None):
    threading.Thread(target=_old_copies_out, args=(notify,), name="old copies", daemon=True).start()
    threading.Thread(target=_watch, args=(notify,), name="retro tv link", daemon=True).start()
