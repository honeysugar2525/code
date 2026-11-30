import io, sys, zipfile, urllib.request, csv, os, json, datetime as dt
OUT = sys.argv[1]
B = "https://data.binance.vision/data"
def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
            return z.read(z.namelist()[0]).decode().splitlines()
    except Exception as e:
        return None
def months(start, end):
    y, m = start
    while (y, m) <= end:
        yield f"{y}-{m:02d}"
        m += 1
        if m == 13: y, m = y + 1, 1
res = {}
for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
    rows = []
    for mo in months((2024, 1), (2026, 10)):
        r = get(f"{B}/spot/monthly/klines/{sym}/1d/{sym}-1d-{mo}.zip")
        if r: rows += r
    for d in range(1, 30):
        r = get(f"{B}/spot/daily/klines/{sym}/1d/{sym}-1d-2026-11-{d:02d}.zip")
        if r: rows += r
    with open(f"{OUT}/{sym}_1d.csv", "w") as f: f.write("\n".join(rows))
    fr = []
    for mo in months((2025, 6), (2026, 11)):
        r = get(f"{B}/futures/um/monthly/fundingRate/{sym}/{sym}-fundingRate-{mo}.zip")
        if r: fr += [x for x in r if not x.startswith("calc")]
    with open(f"{OUT}/{sym}_funding.csv", "w") as f: f.write("\n".join(fr))
    met = []
    day = dt.date(2026, 8, 1)
    while day <= dt.date(2026, 11, 29):
        r = get(f"{B}/futures/um/daily/metrics/{sym}/{sym}-metrics-{day}.zip")
        if r:
            hdr, body = r[0], r[1:]
            if not met: met.append(hdr)
            met += body[-1:]  # last 5-min row of each day
        day += dt.timedelta(days=1)
    with open(f"{OUT}/{sym}_metrics.csv", "w") as f: f.write("\n".join(met))
    res[sym] = dict(klines=len(rows), funding=len(fr), metrics=len(met))
print(json.dumps(res))
