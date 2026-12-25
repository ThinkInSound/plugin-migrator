"""The window."""
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .migrate import DEFAULTS, PRESENT, SKIPPED, UNCONFIRMED, VERIFIED, Migration

COLOURS = {VERIFIED: '#1b7f3b', UNCONFIRMED: '#9a6200', DEFAULTS: '#b3261e', SKIPPED: '#b3261e', PRESENT: '#666666'}


class App(tk.Tk):
    def __init__(self, path=None):
        super().__init__()
        self.title('Plugin Migrator')
        self.geometry('980x560')
        self.minsize(720, 500)
        self.m, self.q = None, queue.Queue()
        top = ttk.Frame(self, padding=10)
        top.pack(fill='x')
        self.open_b = ttk.Button(top, text='Open Live Set…', command=self.open)
        self.open_b.pack(side='left')
        self.file_l = ttk.Label(top, text='No set open')
        self.file_l.pack(side='left', padx=10)
        self.go_b = ttk.Button(top, text='Migrate', command=self.go, state='disabled')
        self.go_b.pack(side='right')
        mid = ttk.Frame(self, padding=(10, 0))
        mid.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(mid, columns=('track', 'old', 'new', 'state'), show='headings', selectmode='browse')
        for c, t, w in (('track', 'Track', 180), ('old', 'Old plug-in', 200), ('new', 'New plug-in (VST3)', 200),
                        ('state', 'Status', 330)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w)
        bar = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self.tree.pack(fill='both', expand=True)
        for s, c in COLOURS.items():
            self.tree.tag_configure(s, foreground=c)
        self.tree.bind('<<TreeviewSelect>>', self.select)
        pick = ttk.Frame(self, padding=10)
        pick.pack(fill='x')
        ttk.Label(pick, text='Replace selected with:').pack(side='left')
        self.choice = ttk.Combobox(pick, state='disabled', width=50)
        self.choice.pack(side='left', padx=8)
        self.choice.bind('<<ComboboxSelected>>', self.override)
        self.detail = tk.Text(self, height=6, wrap='word', state='disabled', relief='flat', font='TkDefaultFont', padx=10, pady=6)
        self.detail.pack(fill='x', padx=10)
        self.status = ttk.Label(self, padding=10, text='Your original set is never changed; a "(VST3)" copy is saved next to it.')
        self.status.pack(fill='x')
        self.after(100, self.poll)
        if path:
            self.load(path)

    def background(self, work, done):
        self.open_b['state'] = self.go_b['state'] = 'disabled'
        self.choice['state'] = 'disabled'

        def job():
            try:
                r = work()
                self.q.put(lambda: done(r))
            except Exception as e:  # shown to the user, not swallowed
                self.q.put(lambda e=e: messagebox.showerror('Plugin Migrator', str(e)))
            self.q.put(self.idle)
        threading.Thread(target=job, daemon=True).start()

    def poll(self):
        while not self.q.empty():
            self.q.get()()
        self.after(100, self.poll)

    def idle(self):
        self.open_b['state'] = 'normal'
        self.go_b['state'] = 'normal' if self.m and any(i.plugin for i in self.m.items) else 'disabled'
        self.select()

    def say(self, s):
        self.q.put(lambda: self.status.configure(text=s))

    def open(self):
        path = filedialog.askopenfilename(filetypes=[('Ableton Live Set', '*.als')])
        if path:
            self.load(path)

    def load(self, path):
        self.status['text'] = 'Reading the set and checking installed plug-ins…'
        self.background(lambda: Migration(path, log=self.say), self.loaded)

    def loaded(self, m):
        self.m = m
        self.file_l['text'] = f'{m.path.name}   ({m.set.creator})'
        ready = sum(bool(i.plugin) for i in m.items)
        missing = sum(i.status != PRESENT for i in m.items)
        self.status['text'] = f'{missing} missing plug-in(s) found, {ready} can be replaced. Press Migrate to make a new copy of the set.' if ready \
            else f'{missing} missing plug-in(s) found. Install their VST3 versions, then open the set again.' if missing \
            else 'No missing plug-ins in this set.'
        self.refresh()

    def refresh(self):
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for n, i in enumerate(self.m.items):
            state = i.status or (f'Ready ({i.reason})' if i.plugin else i.reason)
            self.tree.insert('', 'end', iid=str(n), tags=(i.status,),
                             values=(i.dev.track, i.dev.name, i.plugin.name if i.plugin else '—', state))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel[0])

    def current(self):
        sel = self.tree.selection()
        return self.m.items[int(sel[0])] if self.m and sel else None

    def select(self, _=None):
        i = self.current()
        text = ''
        self.choice.set('')
        self.choice['state'] = 'disabled'
        if i:
            text = '\n'.join([f'{i.dev.name}: {i.reason}', *i.notes])
            if i.status != PRESENT and str(self.open_b['state']) == 'normal':
                self.options = [None] + sorted((p for p in self.m.inv.vst3
                                                if p.is_instrument in (None, i.dev.is_instrument)), key=lambda p: p.name.lower())
                self.choice['values'] = ['(leave as it is)'] + [f'{p.name}  {p.vendor}'.strip() for p in self.options[1:]]
                self.choice['state'] = 'readonly'
                self.choice.current(self.options.index(i.plugin) if i.plugin in self.options else 0)
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('1.0', text)
        self.detail.configure(state='disabled')

    def override(self, _=None):
        """Applies to every device using the same plug-in."""
        i, plugin = self.current(), self.options[self.choice.current()]
        for o in self.m.items:
            if o.dev.key == i.dev.key and o.status != PRESENT:
                o.plugin, o.status, o.notes = plugin, '', []
                o.reason = 'chosen by you' if plugin else 'left as it is'
                o.certain = False
        self.refresh()
        self.idle()

    def go(self):
        self.status['text'] = 'Moving your patches to the VST3s. This can take a minute…'
        self.background(lambda: self.m.run(lambda i: self.say(f'{i.dev.track}: {i.dev.name}: {i.status}')), self.finished)

    def finished(self, out):
        self.refresh()
        self.status['text'] = f'Done. Saved as "{out.name}" next to your original set.' if out else 'Nothing was replaced, so no new set was saved.'


def main(path=None):
    App(path).mainloop()
