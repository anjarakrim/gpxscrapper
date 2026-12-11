#!/usr/bin/env python3
"""Download the GPS traces of one Mapillary user.

Usage:
  python mapillary_traces.py --username Sigitsetiono --token "MLY|xxxx|xxxx"
  (or set the MAPILLARY_TOKEN environment variable)

Optional:
  --start 2024-01-01 --end 2026-12-31   only images captured in that range
  --out hasil                           output folder (default: mapillary_<username>)

Output:
  <out>/sequences.geojson     one LineString per sequence (the GPS trace)
  <out>/points.csv            every image: id, sequence, time, lon, lat, altitude, compass
  <out>/points.geojson        every image as a Point
  <out>/gpx/<sequence>.gpx    one GPX track per sequence

The GPS position is the original one recorded by the camera ("geometry"),
not the position Mapillary recomputed ("computed_geometry").
Only standard library is used, no pip install needed.
"""
import argparse, csv, json, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone
from xml.sax.saxutils import escape

API = "https://graph.mapillary.com/images"
FIELDS = "id,sequence,captured_at,geometry,altitude,compass_angle,is_pano"


def get_json(url, token, tries=5):
    for i in range(tries):
        req = urllib.request.Request(url, headers={"Authorization": "OAuth " + token})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            if e.code in (401, 403):
                sys.exit("Token ditolak (%s). Cek token Anda. %s" % (e.code, body))
            if e.code == 429 or e.code >= 500:
                time.sleep(2 * (i + 1)); continue
            sys.exit("Error %s: %s" % (e.code, body))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 * (i + 1))
    sys.exit("Gagal terhubung ke graph.mapillary.com setelah beberapa percobaan.")


def iso_ms(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_images(username, token, start=None, end=None, fetch=get_json):
    q = {"creator_username": username, "fields": FIELDS, "limit": 2000}
    if start: q["start_captured_at"] = iso_ms(start)
    if end: q["end_captured_at"] = iso_ms(end)
    url = API + "?" + urllib.parse.urlencode(q)
    rows, page = [], 0
    while url:
        d = fetch(url, token)
        rows.extend(d.get("data", []))
        page += 1
        print("  halaman %d, total %d gambar" % (page, len(rows)), file=sys.stderr)
        url = (d.get("paging") or {}).get("next")
    return rows


def fetch_bbox(username, token, bbox, start=None, end=None, step=0.01, fetch=get_json):
    """Fallback: scan an area tile by tile and keep only this user's images."""
    x0, y0, x1, y1 = bbox
    f = FIELDS + ",creator"
    rows, seen, total = [], {}, 0
    xs = [x0 + i * step for i in range(int(round((x1 - x0) / step)) + 1) if x0 + i * step < x1 - 1e-9]
    ys = [y0 + i * step for i in range(int(round((y1 - y0) / step)) + 1) if y0 + i * step < y1 - 1e-9]
    n, ntiles = 0, len(xs) * len(ys)
    for x in xs:
        for y in ys:
            n += 1
            q = {"bbox": "%.6f,%.6f,%.6f,%.6f" % (x, y, min(x + step, x1), min(y + step, y1)), "fields": f, "limit": 5000}
            if start: q["start_captured_at"] = iso_ms(start)
            if end: q["end_captured_at"] = iso_ms(end)
            d = fetch(API + "?" + urllib.parse.urlencode(q), token).get("data", [])
            total += len(d)
            if len(d) >= 5000: print("  PERINGATAN: kotak %d penuh (5000), kecilkan --step" % n, file=sys.stderr)
            for r in d:
                c = r.get("creator") or {}
                nm = str(c.get("username", c.get("id", "?")))
                seen[nm] = seen.get(nm, 0) + 1
                if nm.lower() == username.lower() or str(c.get("id")) == username:
                    rows.append(r)
            if n % 10 == 0 or n == ntiles:
                print("  kotak %d/%d, %d gambar di area, %d milik %s" % (n, ntiles, total, len(rows), username), file=sys.stderr)
    top = sorted(seen.items(), key=lambda kv: -kv[1])[:8]
    print("  Pengguna terbanyak di area: " + ", ".join("%s(%d)" % kv for kv in top), file=sys.stderr)
    return rows


def fetch_by_ids(seeds, token, workers=8, fetch=get_json):
    """Cadangan: ambil lewat ID foto (pKey). Tidak memakai pencarian, jadi tidak
    bergantung pada indeks. Dari tiap ID dicari urutannya, lalu semua foto di urutan itu."""
    from concurrent.futures import ThreadPoolExecutor
    base = "https://graph.mapillary.com/"
    seqs = {}
    for sid in seeds:
        d = fetch(base + sid + "?fields=id,sequence,creator", token)
        if not d.get("sequence"):
            print("  ID %s tidak ditemukan / tidak punya urutan: %s" % (sid, d), file=sys.stderr); continue
        seqs[d["sequence"]] = d.get("creator")
        print("  ID %s -> urutan %s, creator %s" % (sid, d["sequence"], d.get("creator")), file=sys.stderr)
    ids = []
    for sq in seqs:
        d = fetch(base + "image_ids?" + urllib.parse.urlencode({"sequence_id": sq}), token)
        got = [x["id"] for x in d.get("data", [])]
        print("  urutan %s: %d foto" % (sq, len(got)), file=sys.stderr)
        ids += got
    def one(i):
        return fetch(base + i + "?fields=" + FIELDS, token)
    rows = []
    with ThreadPoolExecutor(workers) as ex:
        for n, r in enumerate(ex.map(one, ids), 1):
            if r.get("geometry"): rows.append(r)
            if n % 200 == 0 or n == len(ids):
                print("  detail %d/%d" % (n, len(ids)), file=sys.stderr)
    return rows


def ts(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build(rows, out):
    os.makedirs(os.path.join(out, "gpx"), exist_ok=True)
    seqs = {}
    for r in rows:
        if not r.get("geometry") or not r.get("sequence"):
            continue
        seqs.setdefault(r["sequence"], []).append(r)
    for v in seqs.values():
        v.sort(key=lambda r: r["captured_at"])
    # points
    with open(os.path.join(out, "points.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["image_id", "sequence", "captured_at_utc", "lon", "lat", "altitude_m", "compass_angle", "is_pano"])
        for sid, v in seqs.items():
            for r in v:
                lon, lat = r["geometry"]["coordinates"]
                w.writerow([r["id"], sid, ts(r["captured_at"]), lon, lat, r.get("altitude", ""), r.get("compass_angle", ""), r.get("is_pano", "")])
    pf = [{"type": "Feature", "geometry": r["geometry"],
           "properties": {"image_id": r["id"], "sequence": sid, "captured_at_utc": ts(r["captured_at"]), "altitude_m": r.get("altitude"), "compass_angle": r.get("compass_angle")}}
          for sid, v in seqs.items() for r in v]
    json.dump({"type": "FeatureCollection", "features": pf}, open(os.path.join(out, "points.geojson"), "w"))
    # lines + gpx
    lf = []
    for sid, v in seqs.items():
        coords = [r["geometry"]["coordinates"] for r in v]
        if len(coords) >= 2:
            lf.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                       "properties": {"sequence": sid, "jumlah_gambar": len(v), "mulai_utc": ts(v[0]["captured_at"]), "selesai_utc": ts(v[-1]["captured_at"])}})
        g = ['<?xml version="1.0" encoding="UTF-8"?>', '<gpx version="1.1" creator="mapillary_traces.py" xmlns="http://www.topografix.com/GPX/1/1">',
             "<trk><name>%s</name><trkseg>" % escape(sid)]
        for r in v:
            lon, lat = r["geometry"]["coordinates"]
            ele = "<ele>%s</ele>" % r["altitude"] if r.get("altitude") is not None else ""
            g.append('<trkpt lat="%.7f" lon="%.7f">%s<time>%s</time></trkpt>' % (lat, lon, ele, ts(r["captured_at"])))
        g.append("</trkseg></trk></gpx>")
        open(os.path.join(out, "gpx", sid.replace("/", "_") + ".gpx"), "w", encoding="utf-8").write("\n".join(g))
    json.dump({"type": "FeatureCollection", "features": lf}, open(os.path.join(out, "sequences.geojson"), "w"))
    return len(seqs), len(pf), len(lf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", required=True)
    ap.add_argument("--token", default=os.environ.get("MAPILLARY_TOKEN"))
    ap.add_argument("--start"); ap.add_argument("--end")
    ap.add_argument("--out")
    ap.add_argument("--image-id", nargs="+", help="cadangan: satu atau lebih ID foto (angka pKey di link), satu per rekaman")
    ap.add_argument("--bbox", help="cadangan: minLon,minLat,maxLon,maxLat, mis. 110.10,-7.68,110.20,-7.58")
    ap.add_argument("--step", type=float, default=0.01, help="ukuran kotak (derajat), default 0.01")
    a = ap.parse_args()
    if not a.token:
        sys.exit("Token belum diisi. Pakai --token atau set MAPILLARY_TOKEN.")
    out = a.out or "mapillary_" + a.username
    print("Mengambil gambar milik %s ..." % a.username, file=sys.stderr)
    names = [a.username]
    for v in (a.username.lower(), a.username.capitalize(), a.username.title()):
        if v not in names: names.append(v)
    rows = []
    for nm in names:
        rows = fetch_images(nm, a.token, a.start, a.end)
        if rows:
            if nm != a.username: print("Username yang cocok: %s" % nm, file=sys.stderr)
            break
        print("  0 gambar untuk '%s'" % nm, file=sys.stderr)
    if not rows and a.image_id:
        print("Mencoba mode ID foto ...", file=sys.stderr)
        rows = fetch_by_ids(a.image_id, a.token)
    if not rows and a.bbox:
        print("Mencoba mode cadangan per area ...", file=sys.stderr)
        rows = fetch_bbox(a.username, a.token, [float(v) for v in a.bbox.split(",")], a.start, a.end, a.step)
    if not rows:
        probe = get_json(API + "?" + urllib.parse.urlencode({"creator_username": a.username, "fields": "id", "limit": 1}), a.token)
        print("Respons mentah API (tanpa token): " + json.dumps(probe)[:500], file=sys.stderr)
        sys.exit("Tidak ada gambar ditemukan untuk username ini. Lihat saran di bawah / kirim respons mentah di atas ke Claude.")
    ns, npts, nl = build(rows, out)
    print("Selesai: %d sequence, %d titik, %d garis. Folder: %s" % (ns, npts, nl, out), file=sys.stderr)


if __name__ == "__main__":
    main()
