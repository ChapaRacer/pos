import os, sys, re, json, time, sqlite3, threading, webbrowser
from functools import wraps
from flask import Flask, g, jsonify, request, send_file, abort

RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # bundled files (index.html)
if getattr(sys, "frozen", False):  # packaged .exe: keep data, config and tickets in %APPDATA%
    BASE = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Verduleria")
    os.makedirs(BASE, exist_ok=True)
    sys.stdout = sys.stdout or open(os.devnull, "w"); sys.stderr = sys.stderr or open(os.devnull, "w")
else:
    BASE = RES
# Override any of these in config.json. printer: "usb:0x04b8:0x0e15" or "net:192.168.1.50"
CFG = {"store": "Verduleria La Roma", "port": 5000, "scale_port": "", "scale_baud": 9600,
       "scale_cmd": "", "printer": "", "drawer_pin": 2, "drawer_cmd": "", "phone": "443 920 6364", "drawer_repeat": 2, "ticket_days": 2}
try: CFG.update(json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8")))
except FileNotFoundError: pass
app = Flask(__name__)
IMG = os.path.join(BASE, "images"); os.makedirs(IMG, exist_ok=True)  # product photos live here, keyed by product id

SCHEMA = """
create table if not exists products(id integer primary key, plu text unique, name text not null, price real not null, unit text not null default 'kg', active integer not null default 1);
create table if not exists cuts(id integer primary key, day text, label text, cash real, card real, expenses real, expected real, counted real, created text default (datetime('now','localtime')));
create table if not exists sales(id integer primary key, created text default (datetime('now','localtime')), total real, method text, received real, cut_id integer);
create table if not exists sale_items(id integer primary key, sale_id integer, product_id integer, name text, qty real, price real, subtotal real);
create table if not exists expenses(id integer primary key, created text default (datetime('now','localtime')), description text, category text, amount real, from_drawer integer default 1, cut_id integer);
create table if not exists settings(key text primary key, value text);
insert or ignore into settings values('pin','1234');
"""

def db():
    if "db" not in g:
        g.db = sqlite3.connect(os.path.join(BASE, "pos.db")); g.db.row_factory = sqlite3.Row
    return g.db
@app.teardown_appcontext
def close(e):
    d = g.pop("db", None)
    if d: d.close()
def q(sql, a=(), one=False):
    r = db().execute(sql, a).fetchall()
    return (r[0] if r else None) if one else r
def run(sql, a=()):
    c = db().execute(sql, a); db().commit(); return c.lastrowid

def admin(f):
    @wraps(f)
    def w(*a, **k):
        if request.headers.get("X-Pin") != q("select value from settings where key='pin'", one=True)["value"]:
            return jsonify(error="PIN de administrador incorrecto"), 401
        return f(*a, **k)
    return w

@app.errorhandler(sqlite3.IntegrityError)
def e1(e): return jsonify(error="PLU o codigo de barras repetido"), 400
@app.errorhandler(KeyError)
@app.errorhandler(ValueError)
def e2(e): return jsonify(error="Datos invalidos"), 400

@app.get("/")
def index(): return send_file(os.path.join(RES, "index.html"))
@app.get("/api/admin")
@admin
def admin_ok(): return jsonify(ok=1)

# ---- products ----
@app.get("/api/products")
def products():
    rows = [dict(r) for r in q("select p.*, (select count(*) from sale_items si join sales s on s.id=si.sale_id where si.product_id=p.id and s.created>=date('now','localtime','-30 day')) sold from products p order by name")]
    for r in rows:
        f = os.path.join(IMG, f"{r['id']}.jpg"); r["img"] = int(os.path.getmtime(f)) if os.path.exists(f) else 0
    return jsonify(rows)
@app.post("/api/products")
@admin
def add_product():
    d = request.json
    name = d["name"].strip()
    name = name[0].upper() + name[1:] if name else ""
    pid = run("insert into products(plu,name,price,unit,barcode,stock,min_stock) values(?,?,?,?,?,?,?)",
              (d["plu"] or None, name, float(d["price"]), d["unit"], d.get("barcode") or None,
               float(d.get("stock") or 0), float(d.get("min_stock") or 0)))
    return jsonify(id=pid)
@app.put("/api/products/<int:i>")
@admin
def edit_product(i):
    d = request.json
    name = d["name"].strip()
    name = name[0].upper() + name[1:] if name else ""
    run("update products set plu=?,name=?,price=?,unit=?,active=?,barcode=?,min_stock=? where id=?",
        (d["plu"] or None, name, float(d["price"]), d["unit"], int(d["active"]),
         d.get("barcode") or None, float(d.get("min_stock") or 0), i))
    return jsonify(ok=1)
@app.delete("/api/products/<int:i>")
@admin
def del_product(i):
    run("delete from products where id=?", (i,))
    f = os.path.join(IMG, f"{i}.jpg")
    if os.path.exists(f):
        try: os.remove(f)
        except OSError: pass
    return jsonify(ok=1)

# ---- hardware ----
def win_raw(name, data):
    """Send raw bytes to a Windows printer by name, using only Windows itself (no pywin32 needed)."""
    import ctypes
    from ctypes import wintypes
    w = ctypes.WinDLL("winspool.drv", use_last_error=True)
    class DOC(ctypes.Structure):
        _fields_ = [("pDocName", wintypes.LPWSTR), ("pOutputFile", wintypes.LPWSTR), ("pDatatype", wintypes.LPWSTR)]
    h = wintypes.HANDLE()
    if not w.OpenPrinterW(name, ctypes.byref(h), None):
        raise OSError(f"No se encontro la impresora '{name}' (error {ctypes.get_last_error()})")
    try:
        if not w.StartDocPrinterW(h, 1, ctypes.byref(DOC("Ticket", None, "RAW"))): raise OSError("StartDocPrinter fallo")
        w.StartPagePrinter(h)
        n = wintypes.DWORD()
        if not w.WritePrinter(h, data, len(data), ctypes.byref(n)): raise OSError("WritePrinter fallo")
        w.EndPagePrinter(h); w.EndDocPrinter(h)
    finally: w.ClosePrinter(h)

def send_printer(text, drawer):
    """Returns None on success, or an error message."""
    if text: open(os.path.join(BASE, "last_ticket.txt"), "w", encoding="utf-8").write(text)
    cfg = CFG["printer"]
    if not cfg: return "Impresora no configurada en config.json"
    try:
        import escpos.printer as ep
        win = cfg.startswith("win:")
        if win: p = ep.Dummy()  # builds the printer bytes; win_raw() sends them to the Windows printer
        elif cfg.startswith("usb:"): p = ep.Usb(*[int(x, 16) for x in cfg[4:].split(":")])
        elif cfg.startswith("com:"): port, _, baud = cfg[4:].partition(":"); p = ep.Serial(devfile=port, baudrate=int(baud or 9600))
        else: p = ep.Network(cfg[4:])
        def kick():  # drawer pulse + a line feed, so the printer acts on it right away instead of waiting for more data
            if CFG["drawer_cmd"]: return bytes.fromhex(CFG["drawer_cmd"]) + b"\n"
            d = ep.Dummy(); d.cashdraw(CFG["drawer_pin"]); return d.output + b"\n"
        if win:
            for _ in range(CFG["drawer_repeat"] if drawer else 0): win_raw(cfg[4:], kick()); time.sleep(0.4)  # drawer first, as its own job
            if text: p.text(text + "\n\n"); p.cut(); win_raw(cfg[4:], p.output)
        else:
            for _ in range(CFG["drawer_repeat"] if drawer else 0): p._raw(kick()); time.sleep(0.4)
            if text: p.text(text + "\n\n"); p.cut()
            p.close()
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        print("Printer error:", err)
        open(os.path.join(BASE, "printer_error.log"), "a", encoding="utf-8").write(f"{time.strftime('%d/%m/%Y %H:%M:%S')}  {err}\n")
        return err

def print_job(sid, text, drawer):
    """Prints a ticket and, if it worked, marks it as printed (own connection: it runs in a thread)."""
    err = send_printer(text, drawer)
    if not err:
        c = sqlite3.connect(os.path.join(BASE, "pos.db")); c.execute("update sales set printed=1 where id=?", (sid,)); c.commit(); c.close()
    return err

@app.get("/api/scale")
def scale():
    if not CFG["scale_port"]: return jsonify(error="Bascula no configurada"), 400
    try:
        import serial
        with serial.Serial(CFG["scale_port"], CFG["scale_baud"], timeout=1.5) as s:
            s.reset_input_buffer()
            if CFG["scale_cmd"]: s.write(CFG["scale_cmd"].encode().decode("unicode_escape").encode())
            for _ in range(6):
                m = re.search(r"\d+\.\d+|\d+", s.read_until(b"\r").decode(errors="ignore"))
                if m: return jsonify(kg=float(m.group()))
        return jsonify(error="La bascula no respondio"), 400
    except Exception as e: return jsonify(error=f"Bascula: {e}"), 400

@app.post("/api/products/<int:i>/stock")
@admin
def stock(i):  # mode "add" = goods received, "set" = real count after checking the shelf
    d = request.json; n = float(d["qty"])
    run("update products set stock=? where id=?" if d["mode"] == "set" else "update products set stock=round(stock+?,3) where id=?", (n, i))
    return jsonify(ok=1)
@app.post("/api/drawer")
@admin
def drawer():
    err = send_printer("", True)
    return (jsonify(error="Caja/impresora: " + err), 400) if err else jsonify(ok=1)
@app.post("/api/lowstock/print")
def print_low():
    rows = q("select * from products where active=1 and min_stock>0 and stock<=min_stock order by name")
    if not rows: return jsonify(error="No hay productos por agotarse"), 400
    t = [CFG["store"], "FALTANTES " + time.strftime("%d/%m/%Y %H:%M"), "-" * 32, f"{'Producto':<17}{'Hay/Min':>15}"]
    for r in rows:
        qty = "%g/%g %s" % (r["stock"], r["min_stock"], r["unit"])
        t.append(f"{r['name'][:17]:<17}{qty:>15}")
    err = send_printer("\n".join(t), False)
    return (jsonify(error="Impresora: " + err), 400) if err else jsonify(ok=1)
@app.get("/api/monthly")
@admin
def monthly():
    m = request.args.get("month") or time.strftime("%Y-%m")
    s = q("select coalesce(sum(case when method='cash' then total end),0) cash, coalesce(sum(case when method='card' then total end),0) card, coalesce(sum(case when method='transfer' then total end),0) transfer, count(*) n from sales where strftime('%Y-%m',created)=?", (m,), one=True)
    e = q("select coalesce(sum(amount),0) total, coalesce(sum(case when from_drawer=1 then amount end),0) drawer from expenses where strftime('%Y-%m',created)=?", (m,), one=True)
    cats = [dict(r) for r in q("select category, sum(amount) t from expenses where strftime('%Y-%m',created)=? group by category order by t desc", (m,))]
    days = [dict(r) for r in q("select d, sum(v) sales, sum(x) exp from (select date(created) d, total v, 0 x from sales where strftime('%Y-%m',created)=? union all select date(created), 0, amount from expenses where strftime('%Y-%m',created)=?) group by d order by d", (m, m))]
    gross = s["cash"] + s["card"] + s["transfer"]
    return jsonify(month=m, cash=s["cash"], card=s["card"], transfer=s["transfer"], n=s["n"], gross=gross, expenses=e["total"], drawer=e["drawer"],
                   outside=e["total"] - e["drawer"], net=gross - e["total"], cats=cats, days=days)
def ticket_cutoff():
    return "date('now','localtime','-%d day')" % (max(1, int(CFG["ticket_days"])) - 1)
@app.get("/api/tickets")
def tickets():  # the sales of the last ticket_days days, newest first
    rows = q("select s.id, s.num, s.created, s.method, s.total, coalesce(s.printed,0) printed, (select group_concat(name, ', ') from sale_items where sale_id=s.id) items from sales s where date(s.created) >= " + ticket_cutoff() + " order by s.id desc")
    return jsonify([dict(r) for r in rows])
@app.post("/api/tickets/print")
def print_tickets():
    if not CFG["printer"]: return jsonify(error="Impresora no configurada en config.json"), 400
    jobs = []
    for i in sorted({int(i) for i in request.json.get("ids", [])})[:300]:
        s = q("select id, printed from sales where id=? and date(created) >= " + ticket_cutoff(), (i,), one=True)
        if s: jobs.append((s["id"], ticket_text(s["id"], bool(s["printed"]))))
    if not jobs: return jsonify(error="No hay tickets para imprimir"), 400
    def run_jobs():
        for sid, text in jobs:
            print_job(sid, text, False); time.sleep(0.5)
    threading.Thread(target=run_jobs).start()
    return jsonify(ok=1, n=len(jobs))
@app.post("/api/reprint")
def reprint():  # no PIN: the cashier needs it when the paper runs out mid-ticket
    s = q("select id from sales order by id desc limit 1", one=True)
    if not s: return jsonify(error="Todavia no hay ventas"), 400
    err = send_printer(ticket_text(s["id"], True), False)
    return (jsonify(error="Impresora: " + err), 400) if err else jsonify(ok=1)

@app.get("/img/<int:i>")
def img(i):
    f = os.path.join(IMG, f"{i}.jpg")
    return send_file(f, max_age=86400) if os.path.exists(f) else abort(404)
@app.post("/api/products/<int:i>/image")
@admin
def set_img(i):
    import base64
    open(os.path.join(IMG, f"{i}.jpg"), "wb").write(base64.b64decode(request.json["data"].split(",", 1)[1]))
    return jsonify(ok=1)

# ---- sales ----
def ticket_text(sid, copy=False):
    s = q("select * from sales where id=?", (sid,), one=True)
    items = q("select si.*, p.unit from sale_items si left join products p on p.id=si.product_id where si.sale_id=?", (sid,))
    cash = s["method"] == "cash"
    when = time.strftime("%d/%m/%Y %H:%M", time.strptime(s["created"], "%Y-%m-%d %H:%M:%S"))
    t = [CFG["store"]] + ([CFG["phone"]] if CFG["phone"] else []) + [when, f"Ticket #{s['num'] or sid}" + (" (COPIA)" if copy else ""), "-" * 32]
    for i in items: t += [f"{i['name'][:20]:<20}{i['subtotal']:>12.2f}", f"  {i['qty']:g} {i['unit'] or 'pz'} x {i['price']:.2f}"]
    t += ["-" * 32, f"{'TOTAL':<20}{s['total']:>12.2f}", "Pago: " + {"cash": "Efectivo", "card": "Tarjeta", "transfer": "Transferencia"}[s["method"]]]
    if cash: t += [f"Recibido: {s['received']:.2f}", f"Cambio: {s['received'] - s['total']:.2f}"]
    return "\n".join(t + ["", "Gracias por su compra"])

@app.post("/api/sales")
def sale():
    d = request.json; lines = []; total = 0
    for i in d["items"]:
        if i.get("custom"):  # a product that is not registered yet: free name and price, no stock
            cu = i["custom"]; p = {"id": None, "name": str(cu["name"])[:40], "price": float(cu["price"]), "unit": "pz"}
            if p["price"] <= 0: raise ValueError("price")
        else:
            p = q("select * from products where id=?", (i["product_id"],), one=True)
        qty = float(i["qty"]); sub = round(p["price"] * qty, 2); total += sub
        lines.append((p, qty, sub))
    raw = round(total, 2)
    total = (round(raw * 100) + 49) // 100  # whole pesos, half rounds down: 16.50 -> 16, 16.51 -> 17
    if not lines: return jsonify(error="Venta vacia"), 400
    if d["method"] not in ("cash", "card", "transfer"): return jsonify(error="Metodo de pago invalido"), 400
    cash = d["method"] == "cash"; rec = float(d.get("received") or total) if cash else total
    if rec < total: return jsonify(error="El pago no alcanza"), 400
    num = q("select coalesce(max(num),0)+1 n from sales where date(created)=date('now','localtime')", one=True)["n"]  # numbering restarts every day
    sid = run("insert into sales(total,method,received,num) values(?,?,?,?)", (total, d["method"], rec, num))
    for p, qty, sub in lines:
        db().execute("insert into sale_items(sale_id,product_id,name,qty,price,subtotal) values(?,?,?,?,?,?)",
                     (sid, p["id"], p["name"], qty, p["price"], sub))
        db().execute("update products set stock=round(stock-?,3) where id=?", (qty, p["id"]))
    db().commit()
    if d.get("print", True):
        threading.Thread(target=print_job, args=(sid, ticket_text(sid), cash)).start()
    elif cash:  # no ticket, but the drawer still opens for the change
        threading.Thread(target=send_printer, args=("", True)).start()
    return jsonify(id=sid, num=num, total=total, change=round(rec - total, 2))

# ---- expenses ----
@app.get("/api/expenses")
def expenses():
    return jsonify([dict(r) for r in q("select * from expenses where date(created)=date('now','localtime') order by id desc")])
@app.post("/api/expenses")
def add_expense():
    d = request.json
    run("insert into expenses(description,category,amount,from_drawer) values(?,?,?,?)",
        (d["description"], d["category"], float(d["amount"]), int(d["from_drawer"])))
    return jsonify(ok=1)
@app.delete("/api/expenses/<int:i>")
@admin
def del_expense(i):
    run("delete from expenses where id=?", (i,)); return jsonify(ok=1)

# ---- cuts & reports ----
def pending():
    s = q("select coalesce(sum(case when method='cash' then total end),0) cash, coalesce(sum(case when method='card' then total end),0) card, coalesce(sum(case when method='transfer' then total end),0) transfer from sales where cut_id is null", one=True)
    e = q("select coalesce(sum(case when from_drawer=1 then amount end),0) drawer, coalesce(sum(amount),0) total from expenses where cut_id is null", one=True)
    return dict(cash=s["cash"], card=s["card"], transfer=s["transfer"], expenses=e["drawer"], expected=round(s["cash"] - e["drawer"], 2))
@app.get("/api/pending")
def pend():
    done = [r["label"] for r in q("select label from cuts where day=date('now','localtime')")]
    late = [dict(r) for r in q("select * from expenses where cut_id is null and from_drawer=1 and date(created)<date('now','localtime') order by id")]
    ls = q("select count(*) n, coalesce(sum(total),0) t from sales where cut_id is null and date(created)<date('now','localtime')", one=True)
    return jsonify(**pending(), done=done, late_expenses=late, late_sales=dict(ls))
@app.post("/api/cuts")
def make_cut():
    d = request.json; p = pending(); counted = float(d["counted"])
    if q("select 1 from cuts where day=date('now','localtime') and label=?", (d["label"],), one=True):
        return jsonify(error="Este corte ya se hizo hoy"), 400
    if "10 pm" in d["label"] and not q("select 1 from cuts where day=date('now','localtime') and label like '%5 pm%'", one=True):
        return jsonify(error="Primero haz el corte de las 5 pm"), 400
    cid = run("insert into cuts(day,label,cash,card,transfer,expenses,expected,counted) values(date('now','localtime'),?,?,?,?,?,?,?)",
              (d["label"], p["cash"], p["card"], p["transfer"], p["expenses"], p["expected"], counted))
    db().execute("update sales set cut_id=? where cut_id is null", (cid,))
    db().execute("update expenses set cut_id=? where cut_id is null", (cid,)); db().commit()
    ex = [dict(r) for r in q("select * from expenses where date(created)=date('now','localtime') and from_drawer=1 order by id")]
    diff = round(counted - p["expected"], 2)
    t = [CFG["store"], d["label"], time.strftime("%d/%m/%Y %H:%M"), "-" * 32,
         f"Efectivo: {p['cash']:.2f}", f"Tarjeta: {p['card']:.2f}", f"Transferencia: {p['transfer']:.2f}", "GASTOS DE CAJA DEL DIA:"]
    t += [f"{x['description'][:20]:<20}{x['amount']:>12.2f}" for x in ex]
    t += [f"Total gastos de caja: {sum(x['amount'] for x in ex):.2f}", f"Esperado en caja: {p['expected']:.2f}",
          f"Contado: {counted:.2f}", f"Diferencia: {diff:.2f}"]
    dc = q("select coalesce(sum(cash),0) cash, coalesce(sum(card),0) card, coalesce(sum(transfer),0) transfer from cuts where day=date('now','localtime')", one=True)
    parts = [dict(r) for r in q("select label, cash+card t from cuts where day=date('now','localtime') order by id")]
    day_exp = sum(x["amount"] for x in ex); gross = dc["cash"] + dc["card"] + dc["transfer"]
    day = dict(parts=parts, cuts=[dict(r) for r in q("select * from cuts where day=date('now','localtime') order by id")],
               cash=dc["cash"], card=dc["card"], transfer=dc["transfer"], gross=gross, expenses=day_exp, net=gross - day_exp)
    if "10 pm" in d["label"]:
        t += ["-" * 32, "RESUMEN DEL DIA"]
        for c in day["cuts"]:
            t += [c["label"], f"{'  Efectivo':<20}{c['cash']:>12.2f}", f"{'  Tarjeta':<20}{c['card']:>12.2f}", f"{'  Transferencia':<20}{c['transfer'] or 0:>12.2f}",
                  f"{'  Contado':<20}{c['counted']:>12.2f}", f"{'  Diferencia':<20}{c['counted'] - c['expected']:>12.2f}"]
        t += [f"{'Ventas del dia':<20}{gross:>12.2f}", f"{'Gastos de caja':<20}{day_exp:>12.2f}", f"{'RESULTADO CAJA':<20}{day['net']:>12.2f}"]
    threading.Thread(target=send_printer, args=("\n".join(t), False)).start()
    return jsonify(**p, counted=counted, diff=diff, expenses_list=ex, day=day)
@app.delete("/api/cuts/<int:i>")
@admin
def undo_cut(i):  # only the most recent cut can be undone; its sales/expenses go back to "pending"
    if i != q("select max(id) m from cuts", one=True)["m"]:
        return jsonify(error="Solo se puede deshacer el ultimo corte"), 400
    db().execute("update sales set cut_id=null where cut_id=?", (i,))
    db().execute("update expenses set cut_id=null where cut_id=?", (i,))
    db().execute("delete from cuts where id=?", (i,)); db().commit()
    return jsonify(ok=1)
@app.get("/api/report")
@admin
def report():
    day = request.args.get("date") or time.strftime("%Y-%m-%d")
    cuts = [dict(r) for r in q("select * from cuts where day=? order by id", (day,))]
    cash = sum(c["cash"] for c in cuts); card = sum(c["card"] for c in cuts); tr = sum(c["transfer"] or 0 for c in cuts); pn = None
    if day == time.strftime("%Y-%m-%d"):
        pn = pending(); cash += pn["cash"]; card += pn["card"]; tr += pn["transfer"]
    ex = [dict(r) for r in q("select e.*, c.label cut_label from expenses e left join cuts c on c.id=e.cut_id where date(e.created)=? order by e.id", (day,))]
    et = sum(x["amount"] for x in ex)
    return jsonify(cuts=cuts, pending=pn, expenses=ex, cash=cash, card=card, transfer=tr, gross=cash + card + tr, expenses_total=et, net=cash + card + tr - et)

def init():
    c = sqlite3.connect(os.path.join(BASE, "pos.db")); c.executescript(SCHEMA)
    cols = [r[1] for r in c.execute("pragma table_info(products)")]  # upgrade old databases, keeping all data
    for col, ddl in (("stock", "real default 0"), ("min_stock", "real default 0"), ("barcode", "text")):
        if col not in cols: c.execute(f"alter table products add column {col} {ddl}")
    c.execute("create unique index if not exists ix_barcode on products(barcode)")
    for tbl, col, ddl in (("cuts", "transfer", "real default 0"), ("sales", "num", "integer")):
        if col not in [r[1] for r in c.execute(f"pragma table_info({tbl})")]: c.execute(f"alter table {tbl} add column {col} {ddl}")
    if "printed" not in [r[1] for r in c.execute("pragma table_info(sales)")]:
        c.execute("alter table sales add column printed integer default 0"); c.execute("update sales set printed=1")
    if not c.execute("select 1 from products").fetchone():
        c.executemany("insert into products(plu,name,price,unit) values(?,?,?,?)",
            [("1", "Jitomate", 28, "kg"), ("2", "Cebolla", 22, "kg"), ("3", "Limon", 35, "kg"), ("4", "Cilantro", 8, "pz")])
    c.commit(); c.close()

if __name__ == "__main__":
    init()
    threading.Timer(1, lambda: webbrowser.open(f"http://127.0.0.1:{CFG['port']}")).start()
    app.run("127.0.0.1", CFG["port"])
