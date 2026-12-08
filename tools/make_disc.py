#!/usr/bin/env python3
"""Assemble a bootable Armored Core (USA) disc image from the decomp's rebuilt binaries.

    venv/Scripts/python.exe tools/make_disc.py [--image "rom/v1.0/Armored Core (USA) (v1.0).img"]
        [--repo REPO] [--build COPY] [--out OUTDIR]

Run tools/build_ac.py first (63 OK). REPO (default: this repository) supplies dumps/ac.xml, dumps/disc/
(dumpsxiso output) and tools/windows/mkpsxiso/. BUILD (default REPO) supplies build/USA/out/ (SCUS_941.82,
FDAT_NNN.BIN). OUTDIR defaults to build/USA/disc, inside the git-ignored build/: the image is game data and
never goes in git. Prints `RESULT: OK` and exits 0 only if every check passes; load OUTDIR/ac_rebuilt.cue in an
emulator (with your own BIOS) to boot the rebuilt game.
Steps: rebuild GG/COM/FDAT.T (inverse of tools/acdisc.py), write a layout XML with the two
rebuilt files substituted, run mkpsxiso, dump the result with dumpsxiso and compare every file
with the original dump; with --image, also compare the sectors with the original image.
"""
import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys

SECTOR = 0x800
IMG_ATTR = re.compile(r'image_name="[^"]*" cue_sheet="[^"]*"')


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def raw_equal(p, q):
    """Files dumped as 2336-byte raw sectors: compare subheader and user data, not EDC/ECC."""
    if os.path.getsize(p) != os.path.getsize(q) or os.path.getsize(p) % 2336:
        return False
    with open(p, "rb") as f, open(q, "rb") as g:
        while True:
            x, y = f.read(2336), g.read(2336)
            if not x:
                return True
            end = 2332 if y[2] & 0x20 else 2056
            if x[:end] != y[:end]:
                return False


def rebuild_fdat(orig_path, out_dir, dst):
    """FDAT.T: u16 count, u16 sector[count+1], header padded to sector[0] sectors, then the
    entries, each a whole number of 0x800 sectors. Built entries replace the original's."""
    orig = open(orig_path, "rb").read()
    count = struct.unpack_from("<H", orig, 0)[0]
    sectors = struct.unpack_from("<%dH" % (count + 1), orig, 2)
    blobs, built, copied, empty = [], [], [], []
    for i in range(count):
        a, b = sectors[i] * SECTOR, sectors[i + 1] * SECTOR
        p = os.path.join(out_dir, "FDAT_%03d.BIN" % i)
        if a == b:
            empty.append(i)
            blobs.append(b"")
        elif os.path.exists(p):
            blob = open(p, "rb").read()
            blob += b"\0" * (-len(blob) % SECTOR)
            built.append(i)
            blobs.append(blob)
        else:
            copied.append(i)
            blobs.append(orig[a:b])
    hdr_size = sectors[0] * SECTOR
    table = [sectors[0]]
    for blob in blobs:
        table.append(table[-1] + len(blob) // SECTOR)
    hdr = struct.pack("<H%dH" % (count + 1), count, *table)
    # header padding (and anything after the last entry) is carried over from the original
    hdr += orig[len(hdr):hdr_size]
    tail = orig[sectors[count] * SECTOR:]
    data = hdr + b"".join(blobs) + tail
    with open(dst, "wb") as f:
        f.write(data)
    info = dict(count=count, built=built, copied=copied, empty=empty, same=data == orig,
                hdr_pad_zero=not any(orig[2 + 2 * (count + 1):hdr_size]), tail=len(tail), size=len(data))
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--build", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--image", default=None, help="original 2352-byte/sector image to compare with")
    ap.add_argument("--name", default="ac_rebuilt")
    a = ap.parse_args()
    repo = os.path.abspath(a.repo)
    build = os.path.abspath(a.build or a.repo)
    out = os.path.abspath(a.out or os.path.join(repo, "build", "USA", "disc"))
    os.makedirs(out, exist_ok=True)
    disc = os.path.join(repo, "dumps", "disc")
    built_out = os.path.join(build, "build", "USA", "out")
    mk = os.path.join(repo, "tools", "windows", "mkpsxiso")

    # 1. FDAT.T
    fdat = os.path.join(out, "FDAT.T")
    fi = rebuild_fdat(os.path.join(disc, "GG", "COM", "FDAT.T"), built_out, fdat)
    print("FDAT.T: %d bytes, %d entries: %d from the build, %d copied from the original, %d empty: %s"
          % (fi["size"], fi["count"], len(fi["built"]), len(fi["copied"]), len(fi["empty"]),
             "identical to the original" if fi["same"] else "DIFFERS"))
    print("  header padding all zero: %s; bytes after the last entry: %d" % (fi["hdr_pad_zero"], fi["tail"]))
    print("  built : %s" % " ".join(map(str, fi["built"])))
    print("  copied: %s" % " ".join(map(str, fi["copied"])))
    print("  empty : %s" % " ".join(map(str, fi["empty"])))
    # mkpsxiso dates a directory record from its source file: give the rebuilt files the originals' times
    exe = os.path.join(out, "SCUS_941.82")
    shutil.copyfile(os.path.join(built_out, "SCUS_941.82"), exe)
    for new, old in ((exe, os.path.join(disc, "SCUS_941.82")), (fdat, os.path.join(disc, "GG", "COM", "FDAT.T"))):
        st = os.stat(old)
        os.utime(new, (st.st_atime, st.st_mtime))
    exe_same = sha1(exe) == sha1(os.path.join(disc, "SCUS_941.82"))
    print("SCUS_941.82: %s" % ("identical to the original" if exe_same else "DIFFERS"))

    # 2. layout: absolute sources, the two rebuilt files substituted
    xml = open(os.path.join(repo, "dumps", "ac.xml"), encoding="utf-8").read()
    subst = {"disc/SCUS_941.82": exe, "disc/GG/COM/FDAT.T": fdat}

    def fix(m):
        src = m.group(2)
        return m.group(1) + subst.get(src, os.path.join(repo, "dumps", src)).replace("\\", "/") + '"'
    xml = re.sub(r'((?:source|file)=")(disc/[^"]*)"', fix, xml)
    xml = IMG_ATTR.sub('image_name="%s.bin" cue_sheet="%s.cue"' % (a.name, a.name), xml)
    xml_path = os.path.join(out, a.name + ".xml")
    open(xml_path, "w", encoding="utf-8").write(xml)

    # 3. mkpsxiso
    r = subprocess.run([os.path.join(mk, "mkpsxiso.exe"), "-y", "-q", xml_path], cwd=out)
    if r.returncode:
        print("mkpsxiso failed")
        return 1
    image = os.path.join(out, a.name + ".bin")
    print("image: %s (%d bytes)" % (image, os.path.getsize(image)))
    print("cue  : %s" % os.path.join(out, a.name + ".cue"))

    # 4a. dump it again and compare every file
    chk = os.path.join(out, "check")
    ox_raw = open(os.path.join(repo, "dumps", "ac.xml"), encoding="utf-8").read()
    shutil.rmtree(chk, ignore_errors=True)  # an earlier run's files must not stand in for missing ones
    os.makedirs(chk, exist_ok=True)
    r = subprocess.run([os.path.join(mk, "dumpsxiso.exe"), "-x", "disc", "-s", "ac.xml", image],
                       cwd=chk, capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(r.stdout + r.stderr)
        return 1
    raw = set(re.findall(r'source="disc/([^"]*)" type="mixed"', ox_raw)) | {"license_data.dat"}
    bad = n = edc = 0
    for dp, _d, files in os.walk(disc):
        for name in files:
            p = os.path.join(dp, name)
            q = os.path.join(chk, "disc", os.path.relpath(p, disc))
            n += 1
            if not os.path.exists(q):
                bad += 1
                print("  FILE MISSING: %s" % os.path.relpath(p, disc))
            elif sha1(p) != sha1(q):
                # raw 2336-byte sectors (XA/STR, licence): the original's EDC/ECC are zeroed, ours are not
                if os.path.relpath(p, disc).replace("\\", "/") in raw and raw_equal(p, q):
                    edc += 1
                else:
                    bad += 1
                    print("  FILE DIFFERS: %s" % os.path.relpath(p, disc))
    extra = sum(len(f) for _p, _d, f in os.walk(os.path.join(chk, "disc"))) - n
    print("files: %d compared, %d identical, %d equal but for EDC/ECC bytes (raw-sector files), %d differ, "
          "%d extra in the new image" % (n, n - bad - edc, edc, bad, extra))
    ox = IMG_ATTR.sub("", open(os.path.join(repo, "dumps", "ac.xml"), encoding="utf-8").read())
    nx = IMG_ATTR.sub("", open(os.path.join(chk, "ac.xml"), encoding="utf-8").read())
    print("layout xml dumped from the new image %s the original's" % ("equals" if ox == nx else "DIFFERS from"))

    # 4b. sector compare
    ok = not bad and not extra and fi["same"] and exe_same and ox == nx
    if a.image:
        so, sn = os.path.getsize(a.image), os.path.getsize(image)
        print("sectors: original %d, new %d" % (so // 2352, sn // 2352))
        st = dict(same=0, user_diff=0, edc_only=0, sync_hdr=0)
        first = []
        with open(a.image, "rb") as fo, open(image, "rb") as fn:
            for lba in range(min(so, sn) // 2352):
                x, y = fo.read(2352), fn.read(2352)
                if x == y:
                    st["same"] += 1
                    continue
                form2 = y[18] & 0x20
                end = 2348 if form2 else 2072     # subheader + user data
                if x[:16] != y[:16]:
                    st["sync_hdr"] += 1
                    if len(first) < 10:
                        first.append((lba, "sync/header"))
                elif x[16:end] != y[16:end]:
                    st["user_diff"] += 1
                    if len(first) < 10:
                        first.append((lba, "subheader/user data"))
                else:
                    st["edc_only"] += 1
        print("sectors: %(same)d identical, %(edc_only)d differ in EDC/ECC only, "
              "%(user_diff)d differ in subheader/user data, %(sync_hdr)d differ in sync/header" % st)
        for lba, what in first:
            print("  LBA %d: %s" % (lba, what))
        ok = ok and so == sn and not st["user_diff"] and not st["sync_hdr"]
    print("RESULT: %s" % ("OK" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
