"""Owned test window. Contains only generated colors and counters."""
import sys
import tkinter as tk
root=tk.Tk();root.title('PackageTrace synthetic window '+sys.argv[1]);root.geometry('320x640+80+80')
root.resizable(False,False)
canvas=tk.Canvas(root,width=320,height=640,highlightthickness=0);canvas.pack(fill='both',expand=True)
counter=0
def tick():
    global counter
    counter+=1;canvas.delete('all');canvas.configure(background='#e2eef6')
    canvas.create_rectangle(20,60,300,580,fill='#778cd2',outline='')
    canvas.create_text(160,160,text='SYNTHETIC TEST',fill='white',font=('Arial',18))
    canvas.create_text(160,320,text=str(counter),fill='white',font=('Arial',24))
    root.after(80,tick)
root.after(10,tick);root.after(120000,root.destroy)
root.mainloop()
