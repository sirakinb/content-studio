"""A small, repeatable vertical edit: cut clips, add titles and captions, level the sound, make a cover."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile

from .media import Media
from .util import StudioError, run, sha256_file

DEFAULT_STYLE = {"font": "Inter", "text": "#FFFFFF", "accent": "#A855F7", "caption_size": 64, "title_size": 84}


def need_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise StudioError(f"{tool} isn't installed here, so I can't render. The edit plan is still saved.")


def probe(path):
    p = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path])
    d = json.loads(p.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    return {"duration": float(d["format"].get("duration") or 0), "video": v is not None,
            "audio": any(s["codec_type"] == "audio" for s in d["streams"]),
            "width": v and v["width"], "height": v and v["height"],
            "codec": v and v["codec_name"], "pix_fmt": v and v.get("pix_fmt")}


def check_spec(spec):
    """Problems in the plan itself, before any video work."""
    out = []
    clips = spec.get("clips") or []
    if not clips:
        return ["The edit has no clips."]
    for n, c in enumerate(clips, 1):
        if not c.get("asset") or c.get("end", 0) <= c.get("start", 0):
            out.append(f"Clip {n} needs an asset and an end after its start.")
    total = sum(c.get("end", 0) - c.get("start", 0) for c in clips)
    last = 0
    for n, c in enumerate(spec.get("captions") or [], 1):
        if c["end"] <= c["start"] or c["start"] < last - 0.001:
            out.append(f"Caption {n} overlaps the one before it or ends before it starts.")
        if c["end"] > total + 0.05:
            out.append(f"Caption {n} runs past the end of the video ({total:.1f}s).")
        if len(c["text"]) > 60:
            out.append(f"Caption {n} is {len(c['text'])} characters. Keep each one under 60.")
        elif len(c["text"]) / max(c["end"] - c["start"], 0.01) > 25:
            out.append(f"Caption {n} is too fast to read.")
        last = c["end"]
    for n, t in enumerate(spec.get("titles") or [], 1):
        if t["end"] > total + 0.05 or t["end"] <= t["start"]:
            out.append(f"Title {n} has times outside the video.")
    at = (spec.get("cover") or {}).get("at", 0)
    if not 0 <= at < total:
        out.append("The cover time is outside the video.")
    if not 0.15 <= (spec.get("cover") or {}).get("y", 0.5) <= 0.85:
        out.append("Keep the cover title between 0.15 and 0.85 of the height so the grid crop doesn't cut it.")
    return out


def _ass_time(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _colour(value):
    m = re.fullmatch(r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})", value)
    if not m:
        raise StudioError(f"{value} is not a colour like #A855F7.")
    return "&H00{2}{1}{0}".format(*m.groups()).upper()


def _text(s):
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def ass(spec, events, cover_y=0.5):
    w, h = spec.get("size") or [1080, 1920]
    st = dict(DEFAULT_STYLE, **(spec.get("style") or {}))
    font = st["font"].replace(",", " ")
    base = f"{_colour(st['text'])},{_colour(st['accent'])},&H00000000,&H78000000"
    side = round(w * 0.1)
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
             "[V4+ Styles]",
             "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
             "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             f"Style: caption,{font},{st['caption_size']},{base},-1,0,0,0,100,100,0,0,1,5,0,2,{side},{side},{round(h * .27)},1",
             f"Style: title,{font},{st['title_size']},{base},-1,0,0,0,100,100,0,0,1,6,0,8,{side},{side},{round(h * .16)},1",
             f"Style: cover,{font},{round(st['title_size'] * 1.25)},{base},-1,0,0,0,100,100,0,0,1,7,0,5,{side},{side},0,1",
             "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    for style, start, end, text in events:
        place = f"{{\\an5\\pos({w // 2},{round(h * cover_y)})}}" if style == "cover" else ""
        lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},{style},,0,0,0,,{place}{_text(text)}")
    return "\n".join(lines) + "\n"


def render(records, pid, piece, out_dir, media=None):
    need_tools()
    spec = records.edit_spec(pid, piece)
    if not spec:
        raise StudioError(f"{piece} has no edit.json yet. Copy templates/edit.json and set the clips.")
    bad = check_spec(spec)
    if bad:
        raise StudioError("The edit plan needs fixing first:\n  " + "\n  ".join(bad))
    media = media or Media(records)
    w, h = spec.get("size") or [1080, 1920]
    fps = spec.get("fps") or 30
    total = sum(c["end"] - c["start"] for c in spec["clips"])
    os.makedirs(out_dir, exist_ok=True)
    version = records.load(pid, piece)[0]["version"]
    final = os.path.join(out_dir, f"{piece}-v{version}.mp4")
    cover = os.path.join(out_dir, f"{piece}-v{version}-cover.jpg")
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".render-") as tmp:
        cmd, graph, labels = ["ffmpeg", "-v", "error", "-y"], [], []
        for n, c in enumerate(spec["clips"]):
            src = media.get(c["asset"])
            info = probe(src)
            if not info["video"]:
                raise StudioError(f"Clip {n + 1} has no picture.")
            if c["end"] > info["duration"] + 0.05:
                raise StudioError(f"Clip {n + 1} ends at {c['end']}s but the recording is {info['duration']:.1f}s long.")
            cmd += ["-i", src]
            d = c["end"] - c["start"]
            graph.append(f"[{n}:v]trim={c['start']}:{c['end']},setpts=PTS-STARTPTS,fps={fps},"
                         f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,format=yuv420p[v{n}]")
            if info["audio"]:
                fade = min(0.02, d / 4)
                graph.append(f"[{n}:a]atrim={c['start']}:{c['end']},asetpts=PTS-STARTPTS,aresample=48000,"
                             f"aformat=channel_layouts=stereo,afade=t=in:d={fade},afade=t=out:st={d - fade}:d={fade}[a{n}]")
            else:
                graph.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d}[a{n}]")
            labels.append(f"[v{n}][a{n}]")
        graph.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=1[v][a]")
        events = [("title", t["start"], t["end"], t["text"]) for t in spec.get("titles") or []]
        events += [("caption", t["start"], t["end"], t["text"]) for t in spec.get("captions") or []]
        with open(os.path.join(tmp, "subs.ass"), "w", encoding="utf-8") as f:
            f.write(ass(spec, events))
        graph.append("[v]ass=subs.ass[vo];[a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[ao]")
        cmd += ["-filter_complex", ";".join(graph), "-map", "[vo]", "-map", "[ao]", "-t", f"{total:.3f}",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1",
                os.path.abspath(os.path.join(tmp, "final.mp4"))]
        run(cmd, cwd=tmp)
        c = spec.get("cover") or {}
        with open(os.path.join(tmp, "cover.ass"), "w", encoding="utf-8") as f:
            f.write(ass(dict(spec), [("cover", 0, 10, c["title"])] if c.get("title") else [],
                        cover_y=c.get("y", 0.5)))
        at = c.get("at", 0)
        clip, before = spec["clips"][0], 0
        for clip in spec["clips"]:
            if at < before + clip["end"] - clip["start"]:
                break
            before += clip["end"] - clip["start"]
        run(["ffmpeg", "-v", "error", "-y", "-ss", str(clip["start"] + at - before), "-i", media.get(clip["asset"]),
             "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setpts=0,ass=cover.ass",
             "-frames:v", "1", "-q:v", "2", os.path.abspath(os.path.join(tmp, "cover.jpg"))], cwd=tmp)
        os.replace(os.path.join(tmp, "final.mp4"), final)
        os.replace(os.path.join(tmp, "cover.jpg"), cover)
    return final, cover


def check_video(path, spec):
    """Measured facts about the finished file. Each row is (check, passed, detail)."""
    need_tools()
    info, total = probe(path), sum(c["end"] - c["start"] for c in spec["clips"])
    w, h = spec.get("size") or [1080, 1920]
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=peak=true", "-vn", "-f", "null", "-"]).stderr
    loud = re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", log)
    peak = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", log)
    i = float(loud[-1]) if loud and loud[-1] != "-inf" else None
    pk = float(peak[-1]) if peak and peak[-1] != "-inf" else None
    black = run(["ffmpeg", "-hide_banner", "-nostats", "-t", "1", "-i", path, "-vf", "blackdetect=d=0.03:pix_th=0.05",
                 "-an", "-f", "null", "-"]).stderr
    return [
        ("Length matches the plan", abs(info["duration"] - total) < 0.15, f"{info['duration']:.2f}s of {total:.2f}s"),
        ("Frame size", [info["width"], info["height"]] == [w, h], f"{info['width']} x {info['height']}"),
        ("Plays on phones", (info["codec"], info["pix_fmt"]) == ("h264", "yuv420p"), f"{info['codec']}, {info['pix_fmt']}"),
        ("Opening frame isn't black", "black_start:0 " not in black, "first second checked"),
        ("Loudness", i is not None and -17 <= i <= -12, "silent" if i is None else f"{i} LUFS, target about -14"),
        ("No clipping", pk is None or pk <= -0.5, "silent" if pk is None else f"peak {pk} dBFS"),
        ("Captions fit the plan", not check_spec(spec), f"{len(spec.get('captions') or [])} captions"),
    ]


def digest(path):
    return sha256_file(path)[:16]
