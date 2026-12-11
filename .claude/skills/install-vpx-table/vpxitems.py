"""List VPX game items (type, name, a few numeric fields) from a .vpx OLE file.

Usage: python3 -I vpxitems.py <table.vpx> [name filter]
Needs the olefile package (sudo apt install python3-olefile, or pip install olefile).
Part of the install-vpx-table skill (see SKILL.md).
"""
import struct, sys, olefile
path, pattern = sys.argv[1], (sys.argv[2].lower() if len(sys.argv) > 2 else "")
TYPES = {0:"Wall",1:"Flipper",2:"Timer",3:"Plunger",4:"Textbox",5:"Bumper",6:"Trigger",7:"Light",8:"Kicker",
         9:"Decal",10:"Gate",11:"Spinner",12:"Ramp",13:"Table",14:"LightCenter",15:"DragPoint",16:"Collection",
         17:"DispReel",18:"LightSeq",19:"Prim",20:"Flasher",21:"Rubber",22:"HitTarget"}
ole = olefile.OleFileIO(path)
for e in ole.listdir():
    if len(e) != 2 or e[0] != "GameStg" or not e[1].startswith("GameItem"): continue
    d = ole.openstream(e).read()
    typ = struct.unpack_from("<i", d, 0)[0]; pos = 4; rec = {}; name = ""
    while pos + 8 <= len(d):
        ln = struct.unpack_from("<i", d, pos)[0]; tag = d[pos+4:pos+8].decode("latin-1"); body = d[pos+8:pos+4+ln]
        if tag == "NAME":
            n = struct.unpack_from("<i", body, 0)[0]; name = body[4:4+n*2].decode("utf-16-le", "replace")
        elif tag == "ENDB": break
        elif len(body) == 4: rec[tag] = struct.unpack_from("<f", body)[0]
        elif len(body) == 8 and tag in ("VCEN",): rec[tag] = struct.unpack_from("<ff", body)
        elif tag in ("IMAG", "IMAB", "FONT"):
            try:
                n = struct.unpack_from("<i", body, 0)[0]; rec[tag] = body[4:4+n].decode("latin-1")
            except Exception: pass
        if tag == "DPNT": break  # drag points follow; enough
        pos += 4 + ln
    if pattern and pattern not in name.lower(): continue
    keep = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in rec.items()
            if k in ("FHEI","FLAX","FLAY","FROX","FROY","FROZ","VCEN","IMAG","IMAB","HGHT","WDTH","FLDB")}
    print(TYPES.get(typ, typ), name, keep)
