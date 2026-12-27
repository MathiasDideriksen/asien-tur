"""Make every video in photos.json play in all browsers: H.264, 8-bit, SDR, at most 1920 px and 30 fps,
and keep the site small: a video above 1920 px or 10 Mbit/s is encoded again with a cap of 8 Mbit/s. Converted entries get "cv": 1
and are never converted twice.
iPhones often record HEVC in 10-bit HDR (Dolby Vision/HLG), which Chrome, Firefox and Windows cannot show.
Converted files keep their path and id; the thumbnail is made again from the new file.
Results are cached by the hash of the source, so a retry after a push conflict is quick."""
import hashlib, json, os, shutil, subprocess, sys

CACHE = "/tmp/vcache"
os.makedirs(CACHE, exist_ok=True)

def probe(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,pix_fmt,color_transfer,width,height:format=duration,bit_rate,size", "-of", "json", path])
    j = json.loads(out)
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    fmt = j.get("format", {}); dur = float(fmt.get("duration") or 0)
    rate = float(fmt.get("bit_rate") or 0) or (float(fmt.get("size") or 0) * 8 / dur if dur else 0)
    v["_rate"] = rate
    return v, dur

def sha(path, n=24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    return h.hexdigest()[:n]

def convert(src, dst, thumb, trc):
    if trc in ("arib-std-b67", "smpte2084"):   # HDR: tone-map to normal (SDR) colours
        vf = (f"hqdn3d=1.5:1.5:4:4,zscale=tin={trc}:pin=bt2020:min=bt2020nc:t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
              "tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    else:
        vf = "hqdn3d=1.5:1.5:4:4,format=yuv420p"   # light denoise: phone video at night is grainy, and grain eats the bitrate
    vf += ",scale='if(gt(iw,ih),min(1920,iw),-2)':'if(gt(iw,ih),-2,min(1920,ih))'"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", vf, "-fpsmax", "30", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-map_metadata", "0", dst], check=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "0.5", "-i", dst, "-frames:v", "1",
        "-vf", "scale='if(gt(iw,ih),720,-2)':'if(gt(iw,ih),-2,720)'", "-q:v", "4", thumb], check=True)

def main():
    with open("photos.json", encoding="utf-8") as f: man = json.load(f)
    changed = 0
    for p in man.get("photos", []):
        if not p.get("v") or not os.path.exists(p["f"]): continue
        v, dur = probe(p["f"])
        # yuvj420p is the same 8-bit 4:2:0 picture in full range and plays everywhere, so it counts as done
        ok = v.get("codec_name") == "h264" and v.get("pix_fmt") in ("yuv420p", "yuvj420p")
        small = max(v.get("width") or 0, v.get("height") or 0) <= 1920 and v.get("_rate", 0) <= 10e6
        if ok and (small or p.get("cv")): continue
        key = sha(p["f"], 40)
        out, th = os.path.join(CACHE, key + ".mp4"), os.path.join(CACHE, key + ".jpg")
        if not (os.path.exists(out) and os.path.exists(th)):
            print("converting", p["f"], v.get("codec_name"), v.get("pix_fmt"), v.get("color_transfer"), v.get("width"), v.get("height"), round(v.get("_rate", 0) / 1e6, 1), "Mbit/s", flush=True)
            convert(p["f"], out + ".tmp.mp4", th, v.get("color_transfer"))
            os.replace(out + ".tmp.mp4", out)
        shutil.copyfile(out, p["f"]); shutil.copyfile(th, p["t"])
        nv, ndur = probe(p["f"])
        p["w"], p["h"] = nv["width"], nv["height"]
        p["dur"] = round(ndur or dur, 1)
        p["s"] = os.path.getsize(p["f"]) + os.path.getsize(p["t"])
        p["hf"] = sha(p["f"]); p["cv"] = 1
        changed += 1
    if changed:
        with open("photos.json", "w", encoding="utf-8") as f: f.write(json.dumps(man, indent=1, ensure_ascii=False))
    print("converted", changed)

if __name__ == "__main__":
    sys.exit(main())
