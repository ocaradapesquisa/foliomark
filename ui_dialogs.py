"""Application-owned English, dark dialogs. Native system file pickers remain OS-managed."""
import tkinter as tk
from tkinter import ttk

BG="#151b24"; PANEL="#1b2430"; FIELD="#101720"; FG="#e6edf5"; MUTED="#a7b5c7"; ACCENT="#4389e8"

class Dialogs:
    def __init__(self,root):self.root=root
    def dialog(self,title,message,kind="info",initial="",parent=None):
        parent=parent or self.root
        win=tk.Toplevel(parent);win.withdraw();win.title(title);win.configure(bg=BG);win.transient(parent)
        win.resizable(False,False)
        frame=ttk.Frame(win,padding=18);frame.pack(fill="both",expand=True)
        ttk.Label(frame,text=title,font=("Segoe UI",14,"bold"),foreground="#ff9292" if kind=="error" else FG).pack(anchor="w",pady=(0,10))
        if len(message)>380 or message.count("\n")>5:
            area=ttk.Frame(frame);area.pack(fill="x")
            txt=tk.Text(area,width=80,height=min(16,max(5,message.count("\n")+2)),wrap="word",
                        bg=FIELD,fg=FG,relief="flat",padx=9,pady=8,font=("Segoe UI",10),highlightthickness=0)
            scroll=ttk.Scrollbar(area,command=txt.yview);txt.configure(yscrollcommand=scroll.set)
            txt.insert("1.0",message);txt.configure(state="disabled")
            txt.pack(side="left",fill="both",expand=True);scroll.pack(side="right",fill="y")
        else:
            ttk.Label(frame,text=message,wraplength=630,justify="left").pack(anchor="w",fill="x")
        result=[None if kind=="input" else False if kind=="question" else "ok"]
        entry=None
        if kind=="input":
            entry=ttk.Entry(frame);entry.pack(fill="x",pady=(12,0));entry.insert(0,initial)
        buttons=ttk.Frame(frame);buttons.pack(fill="x",pady=(14,0))
        def finish(value=None):
            result[0]=value
            win.destroy()
        cancel=lambda:finish(None if kind=="input" else False if kind=="question" else "ok")
        win.protocol("WM_DELETE_WINDOW",cancel)
        win.bind("<Escape>",lambda e:cancel())
        if kind=="question":
            ttk.Button(buttons,text="No",command=lambda:finish(False)).pack(side="right",padx=(8,0))
            yes=ttk.Button(buttons,text="Yes",style="Primary.TButton",command=lambda:finish(True));yes.pack(side="right")
            win.bind("<Return>",lambda e:finish(False))
        elif kind=="input":
            ttk.Button(buttons,text="Cancel",command=cancel).pack(side="right",padx=(8,0))
            ttk.Button(buttons,text="OK",style="Primary.TButton",command=lambda:finish(entry.get())).pack(side="right")
            win.bind("<Return>",lambda e:finish(entry.get()))
        else:
            ok=ttk.Button(buttons,text="OK",style="Primary.TButton",command=lambda:finish("ok"));ok.pack(side="right")
            win.bind("<Return>",lambda e:finish("ok"))
        win.update_idletasks()
        x=max(0,parent.winfo_rootx()+(parent.winfo_width()-win.winfo_reqwidth())//2)
        y=max(0,parent.winfo_rooty()+(parent.winfo_height()-win.winfo_reqheight())//2)
        win.geometry(f"+{x}+{y}");win.deiconify();win.lift();win.wait_visibility()
        win.grab_set()
        if entry:entry.focus_set();entry.selection_range(0,"end")
        else:win.focus_set()
        parent.wait_window(win)
        return result[0]
    def showinfo(self,title,message,**kwargs):return self.dialog(title,message,parent=kwargs.get("parent"))
    def showerror(self,title,message,**kwargs):return self.dialog(title,message,"error",parent=kwargs.get("parent"))
    def askyesno(self,title,message,**kwargs):return self.dialog(title,message,"question",parent=kwargs.get("parent"))
    def askstring(self,title,prompt,initialvalue="",**kwargs):return self.dialog(title,prompt,"input",initialvalue,parent=kwargs.get("parent"))
