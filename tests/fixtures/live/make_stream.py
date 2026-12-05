"""Makes stream.bin, the stand-in TV's Live view: 2 s of a 640x360 test picture in H.264, framed the way
scrcpy 3.3.4's server sends it (12-byte codec meta, then 12-byte packet headers; config packets separate).
Run once with ffmpeg on the PATH; stream.bin is committed so the tests need no ffmpeg."""
import os
import struct
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 640, 360


def nals(data):
    """(type, bytes with its 4-byte start code) for each NAL unit of an Annex B stream."""
    idx, i = [], 0
    while True:
        i = data.find(b"\x00\x00\x01", i)
        if i < 0:
            break
        idx.append(i + 3)
        i += 3
    out = []
    for n, start in enumerate(idx):
        end = idx[n + 1] - 3 if n + 1 < len(idx) else len(data)
        body = data[start:end].rstrip(b"\x00") if n + 1 < len(idx) else data[start:end]
        out.append((body[0] & 31, b"\x00\x00\x00\x01" + body))
    return out


def main():
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=%dx%d:rate=30" % (W, H),
                          "-t", "2", "-c:v", "libx264", "-profile:v", "baseline", "-pix_fmt", "yuv420p", "-g", "30",
                          "-bsf:v", "h264_metadata=aud=insert", "-f", "h264", "-"], capture_output=True, check=True).stdout
    out = bytearray(struct.pack(">III", 0x68323634, W, H))
    frames, cur = [], []
    for t, b in nals(raw):
        if t == 9:                      # access unit delimiter: a new frame starts
            if cur:
                frames.append(cur)
            cur = []
        else:
            cur.append((t, b))
    frames.append(cur)
    pts = 0
    for f in frames:
        cfg = b"".join(b for t, b in f if t in (7, 8))
        pic = b"".join(b for t, b in f if t not in (7, 8, 6))
        if cfg:
            out += struct.pack(">QI", 1 << 63, len(cfg)) + cfg
        key = any(t == 5 for t, _ in f)
        out += struct.pack(">QI", pts | ((1 << 62) if key else 0), len(pic)) + pic
        pts += 33333
    with open(os.path.join(HERE, "stream.bin"), "wb") as fh:
        fh.write(out)
    print(len(frames), "frames,", len(out), "bytes")


if __name__ == "__main__":
    main()
