import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import sqlite3, os, re, threading, time, csv
from datetime import datetime

try:
    import mss
    from PIL import Image, ImageOps, ImageEnhance, ImageFilter
    import pytesseract
    from pytesseract import Output
except ImportError as e:
    raise SystemExit("Не установлены зависимости. Запустите install.bat\n" + str(e))

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mirage_market_pro.db")
TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
if os.path.exists(TESSERACT):
    pytesseract.pytesseract.tesseract_cmd = TESSERACT

def connect():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS observations(
        id INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL,
        price INTEGER NOT NULL, seen_at TEXT NOT NULL, source TEXT,
        confidence REAL DEFAULT 0, raw TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS idx_obs_item ON observations(item)")
    return c

def clean_name(s):
    s = re.sub(r'[^A-Za-zА-Яа-яЁё0-9 №()\-]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip(" -")
    if len(s) < 2 or len(s) > 90: return ""
    if re.search(r'цена|стоимость|начальная|количество|продаж|маршрут|продавец|шт|купить|поиск|сортировать', s, re.I):
        return ""
    return s

def parse_ocr(data):
    # Rebuild OCR lines with approximate bounding boxes, then associate a price
    # with the closest plausible item label above it.
    groups = {}
    n = len(data.get("text", []))
    for i in range(n):
        word = str(data["text"][i]).strip()
        if not word: continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        groups.setdefault(key, []).append((int(data["left"][i]), int(data["top"][i]),
            int(data["width"][i]), int(data["height"][i]), word, float(data["conf"][i])))
    lines = []
    for words in groups.values():
        words.sort(key=lambda x:x[0])
        txt = " ".join(w[4] for w in words)
        lines.append({"text":txt, "x":min(w[0] for w in words), "y":min(w[1] for w in words),
                      "h":max(w[3] for w in words), "conf":sum(max(0,w[5]) for w in words)/len(words)})
    lines.sort(key=lambda x:(x["y"],x["x"]))
    found=[]
    for i,line in enumerate(lines):
        # currency signs can be missed; only accept amounts near dollar sign or price label
        m = re.search(r'[$＄S]\s*([\d][\d\s.,]{2,})', line["text"])
        if not m:
            m = re.search(r'(?:цена|стоимость)\s*[:\-]?\s*([\d][\d\s.,]{3,})', line["text"], re.I)
        if not m: continue
        digits = re.sub(r'\D','',m.group(1))
        if not digits: continue
        price=int(digits)
        if price < 100 or price > 2_000_000_000: continue
        # Find closest plausible text line above, skipping UI labels
        candidates=[]
        for prev in lines[max(0,i-4):i]:
            nm=clean_name(prev["text"])
            if nm:
                gap=line["y"]-(prev["y"]+prev["h"])
                if -5 <= gap <= 180:
                    candidates.append((gap, prev))
        name="Не распознано — исправь"
        if candidates:
            candidates.sort(key=lambda z:z[0])
            name=clean_name(candidates[0][1]["text"]) or name
        found.append((name,price,line["conf"],line["text"]))
    # Keep distinct item/price pairs
    out=[]; seen=set()
    for r in found:
        k=(r[0].lower(),r[1])
        if k not in seen: out.append(r); seen.add(k)
    return out, lines

class SelectRegion(tk.Toplevel):
    def __init__(self,parent,done):
        super().__init__(parent); self.done=done; self.start=None; self.rect=None
        self.attributes("-fullscreen",True); self.attributes("-alpha",0.30); self.attributes("-topmost",True)
        self.configure(bg="black")
        self.cv=tk.Canvas(self,bg="black",highlightthickness=0,cursor="cross"); self.cv.pack(fill="both",expand=True)
        self.cv.create_text(28,24,anchor="nw",fill="white",font=("Segoe UI",17,"bold"),
            text="Выдели область рынка NPC мышью. Отпусти кнопку. Esc — отмена.")
        self.cv.bind("<ButtonPress-1>",self.down); self.cv.bind("<B1-Motion>",self.move); self.cv.bind("<ButtonRelease-1>",self.up)
        self.bind("<Escape>",lambda e:self.destroy())
    def down(self,e):
        self.start=(e.x_root,e.y_root); self.rect=self.cv.create_rectangle(e.x,e.y,e.x,e.y,outline="#b7ef45",width=3)
    def move(self,e):
        if self.start:self.cv.coords(self.rect,*self.start,e.x_root,e.y_root)
    def up(self,e):
        if not self.start:return
        x,y=self.start; box={"left":min(x,e.x_root),"top":min(y,e.y_root),"width":abs(e.x_root-x),"height":abs(e.y_root-y)}
        if box["width"]<120 or box["height"]<80:
            messagebox.showwarning("Область мала","Выдели всю панель с товарами и ценами."); self.destroy(); return
        self.done(box); self.destroy()

class App:
    def __init__(self,root):
        self.root=root; self.root.title("Mirage Market PRO | Nova GTA V RP • Mirage")
        self.root.geometry("1120x760"); self.root.minsize(900,620)
        self.region=None; self.running=False; self.busy=False; self.last_lines=[]
        self.db=connect(); self.db.close()
        self.style(); self.ui(); self.refresh()
        self.root.protocol("WM_DELETE_WINDOW",self.close)
    def style(self):
        self.root.configure(bg="#17191d"); s=ttk.Style()
        try:s.theme_use("clam")
        except:pass
        s.configure(".",font=("Segoe UI",10))
        s.configure("TFrame",background="#17191d"); s.configure("TLabel",background="#17191d",foreground="#eee")
        s.configure("Title.TLabel",font=("Segoe UI",21,"bold"),foreground="#b7ef45")
        s.configure("Sub.TLabel",foreground="#aaa")
        s.configure("TButton",padding=8); s.configure("Treeview",background="#22252a",foreground="#eee",fieldbackground="#22252a",rowheight=27)
        s.configure("Treeview.Heading",background="#30343b",foreground="white")
    def ui(self):
        root=ttk.Frame(self.root,padding=16); root.pack(fill="both",expand=True)
        ttk.Label(root,text="MIRAGE MARKET PRO",style="Title.TLabel").pack(anchor="w")
        ttk.Label(root,text="NOVA GTA V RP  •  MIRAGE  •  База цен, история и сравнение",style="Sub.TLabel").pack(anchor="w",pady=(0,12))
        bar=ttk.Frame(root);bar.pack(fill="x",pady=(0,10))
        ttk.Button(bar,text="Выбрать область рынка",command=self.select).pack(side="left",padx=(0,6))
        self.scanbtn=ttk.Button(bar,text="Начать авто-сканирование",command=self.toggle);self.scanbtn.pack(side="left",padx=6)
        ttk.Button(bar,text="Сканировать один раз",command=self.scan_once).pack(side="left",padx=6)
        ttk.Button(bar,text="Добавить цену вручную",command=self.manual).pack(side="left",padx=6)
        ttk.Button(bar,text="Экспорт CSV",command=self.export).pack(side="right")
        self.status=tk.StringVar(value="Выбери область экрана, в которой открыт рынок NPC.")
        ttk.Label(root,textvariable=self.status,foreground="#b7ef45").pack(anchor="w",pady=(0,9))
        nb=ttk.Notebook(root);nb.pack(fill="both",expand=True)
        self.tab_market=ttk.Frame(nb); self.tab_history=ttk.Frame(nb); self.tab_ocr=ttk.Frame(nb)
        nb.add(self.tab_market,text="База и поиск");nb.add(self.tab_history,text="История цен");nb.add(self.tab_ocr,text="Проверка OCR")
        self.build_market();self.build_history();self.build_ocr()
        ttk.Label(root,text="OCR работает по изображению выбранной области. Страницы каталога перелистывай вручную.",
                  style="Sub.TLabel").pack(anchor="w",pady=(9,0))
    def build_market(self):
        f=self.tab_market; top=ttk.Frame(f,padding=10);top.pack(fill="x")
        ttk.Label(top,text="Поиск предмета:").pack(side="left")
        self.query=tk.StringVar(); ent=ttk.Entry(top,textvariable=self.query,width=34);ent.pack(side="left",padx=8)
        ent.bind("<KeyRelease>",lambda e:self.refresh())
        ttk.Button(top,text="Обновить",command=self.refresh).pack(side="left")
        ttk.Label(top,text="Выгодная цена = минимальная из замеченных цен; это не гарантия текущей цены у NPC.",style="Sub.TLabel").pack(anchor="w",pady=(8,0))
        cols=("item","last","min","max","count","updated")
        self.table=ttk.Treeview(f,columns=cols,show="headings")
        for c,t,w in [("item","Предмет",260),("last","Последняя цена",140),("min","Минимум",120),("max","Максимум",120),("count","Наблюдений",110),("updated","Последнее обновление",190)]:
            self.table.heading(c,text=t);self.table.column(c,width=w,anchor="w")
        self.table.pack(fill="both",expand=True,padx=10,pady=(0,10))
        self.table.bind("<<TreeviewSelect>>",lambda e:self.show_history())
    def build_history(self):
        f=self.tab_history; top=ttk.Frame(f,padding=10);top.pack(fill="x")
        self.hist_title=tk.StringVar(value="Выбери предмет во вкладке «База и поиск».")
        ttk.Label(top,textvariable=self.hist_title).pack(anchor="w")
        self.chart=tk.Canvas(f,bg="#202329",highlightthickness=0,height=310);self.chart.pack(fill="x",padx=12,pady=10)
        self.hist_table=ttk.Treeview(f,columns=("date","price"),show="headings",height=9)
        self.hist_table.heading("date",text="Дата и время");self.hist_table.heading("price",text="Цена")
        self.hist_table.column("date",width=250);self.hist_table.column("price",width=160)
        self.hist_table.pack(fill="both",expand=True,padx=12,pady=(0,10))
    def build_ocr(self):
        f=self.tab_ocr; ttk.Label(f,text="Последний распознанный текст и найденные цены",padding=10).pack(anchor="w")
        self.ocrtext=tk.Text(f,bg="#22252a",fg="#eee",insertbackground="white",wrap="word",font=("Consolas",10))
        self.ocrtext.pack(fill="both",expand=True,padx=10,pady=(0,10))
    def select(self):
        self.root.withdraw();self.root.after(250,lambda:SelectRegion(self.root,self.set_region))
    def set_region(self,b):
        self.region=b;self.root.deiconify()
        self.status.set(f"Область выбрана: {b['width']}×{b['height']}. Открой рынок NPC и запускай сканирование.")
    def toggle(self):
        if not self.region:messagebox.showinfo("Нужна область","Сначала выбери область рынка.");return
        self.running=not self.running
        self.scanbtn.config(text="Остановить сканирование" if self.running else "Начать авто-сканирование")
        self.status.set("Автосканирование: каждые 3 секунды." if self.running else "Автосканирование остановлено.")
        if self.running:threading.Thread(target=self.loop,daemon=True).start()
    def loop(self):
        while self.running:
            self.capture()
            for _ in range(30):
                if not self.running:break
                time.sleep(.1)
    def scan_once(self):
        if not self.region:messagebox.showinfo("Нужна область","Сначала выбери область рынка.");return
        threading.Thread(target=self.capture,daemon=True).start()
    def capture(self):
        if self.busy:return
        self.busy=True
        try:
            with mss.mss() as sct: shot=sct.grab(self.region)
            img=Image.frombytes("RGB",shot.size,shot.rgb)
            img=ImageOps.grayscale(img);img=ImageEnhance.Contrast(img).enhance(2.2)
            img=img.resize((img.width*2,img.height*2));img=img.filter(ImageFilter.SHARPEN)
            data=pytesseract.image_to_data(img,lang="rus+eng",config="--psm 11",output_type=Output.DICT)
            records,lines=parse_ocr(data);raw="\n".join(x["text"] for x in lines)
            now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with connect() as c:
                for name,price,conf,rawline in records:
                    c.execute("INSERT INTO observations(item,price,seen_at,source,confidence,raw) VALUES(?,?,?,?,?,?)",
                              (name,price,now,"экран",conf,rawline))
            self.last_lines=lines
            self.root.after(0,lambda:self.done_scan(records,raw))
        except Exception as e:self.root.after(0,lambda:self.status.set("Ошибка OCR: "+str(e)[:160]))
        finally:self.busy=False
    def done_scan(self,records,raw):
        self.ocrtext.delete("1.0","end")
        self.ocrtext.insert("1.0",raw or "[Текст не распознан]")
        self.status.set(f"Сканирование завершено: найдено {len(records)} цен. Проверь названия и суммы.")
        self.refresh()
    def refresh(self):
        if not hasattr(self,"table"):return
        for x in self.table.get_children():self.table.delete(x)
        q=self.query.get().strip().lower() if hasattr(self,"query") else ""
        with connect() as c:
            rows=c.execute("""SELECT item,
                (SELECT price FROM observations o2 WHERE o2.item=o.item ORDER BY id DESC LIMIT 1),
                MIN(price),MAX(price),COUNT(*),MAX(seen_at)
                FROM observations o GROUP BY item ORDER BY item""").fetchall()
        for row in rows:
            if q and q not in row[0].lower():continue
            self.table.insert("","end",values=(row[0],fmt(row[1]),fmt(row[2]),fmt(row[3]),row[4],row[5]))
    def show_history(self):
        sel=self.table.selection()
        if not sel:return
        item=self.table.item(sel[0],"values")[0]
        with connect() as c:rows=c.execute("SELECT seen_at,price FROM observations WHERE item=? ORDER BY id DESC LIMIT 100",(item,)).fetchall()
        self.hist_title.set(f"{item} — {len(rows)} наблюдений")
        for x in self.hist_table.get_children():self.hist_table.delete(x)
        for date,price in rows:self.hist_table.insert("","end",values=(date,fmt(price)))
        self.draw_chart([r[1] for r in reversed(rows)])
    def draw_chart(self,vals):
        c=self.chart;c.delete("all");w=max(c.winfo_width(),700);h=300
        c.create_text(18,15,anchor="nw",fill="#ddd",text="Динамика замеченных цен")
        if len(vals)<2:
            c.create_text(w/2,h/2,fill="#aaa",text="Для графика нужно минимум 2 наблюдения.");return
        lo=min(vals);hi=max(vals);span=max(hi-lo,1)
        pts=[]
        for i,v in enumerate(vals):
            x=45+i*(w-85)/(len(vals)-1);y=250-(v-lo)/span*190
            pts.extend((x,y))
        for y in (60,120,180,250):c.create_line(40,y,w-20,y,fill="#383d45")
        c.create_line(*pts,fill="#b7ef45",width=2)
        c.create_text(45,42,anchor="w",fill="#aaa",text=fmt(hi))
        c.create_text(45,262,anchor="w",fill="#aaa",text=fmt(lo))
    def manual(self):
        win=tk.Toplevel(self.root);win.title("Добавить наблюдение");win.configure(bg="#17191d");win.resizable(False,False)
        box=ttk.Frame(win,padding=16);box.pack()
        name=tk.StringVar();price=tk.StringVar()
        ttk.Label(box,text="Название предмета").grid(row=0,column=0,sticky="w",pady=5)
        ttk.Entry(box,textvariable=name,width=34).grid(row=0,column=1,pady=5)
        ttk.Label(box,text="Цена ($)").grid(row=1,column=0,sticky="w",pady=5)
        ttk.Entry(box,textvariable=price,width=34).grid(row=1,column=1,pady=5)
        def save():
            n=clean_name(name.get());p=re.sub(r"\D","",price.get())
            if not n or not p or int(p)<=0:messagebox.showerror("Проверь данные","Введи название и корректную цену.");return
            with connect() as c:c.execute("INSERT INTO observations(item,price,seen_at,source,confidence,raw) VALUES(?,?,?,?,?,?)",
                (n,int(p),datetime.now().strftime("%Y-%m-%d %H:%M:%S"),"вручную",100,"ручной ввод"))
            win.destroy();self.refresh()
        ttk.Button(box,text="Сохранить",command=save).grid(row=2,column=1,sticky="e",pady=10)
    def export(self):
        path=filedialog.asksaveasfilename(defaultextension=".csv",filetypes=[("CSV","*.csv")],initialfile="mirage_market_prices.csv")
        if not path:return
        with connect() as c:rows=c.execute("SELECT seen_at,item,price,source,confidence,raw FROM observations ORDER BY id DESC").fetchall()
        with open(path,"w",newline="",encoding="utf-8-sig") as f:
            w=csv.writer(f,delimiter=";");w.writerow(["Дата","Предмет","Цена","Источник","OCR confidence","Строка"]);w.writerows(rows)
        messagebox.showinfo("Экспорт",f"Сохранено наблюдений: {len(rows)}\n{path}")
    def close(self):
        self.running=False;self.root.destroy()

def fmt(n):return "$ "+format(int(n),",").replace(","," ")
if __name__=="__main__":
    root=tk.Tk();App(root);root.mainloop()
