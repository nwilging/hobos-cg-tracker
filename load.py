"""
CG Tracker — EDMC plugin for squadron mock Community Goals.

Watches the journal for MarketSell events at the event's fleet carrier and
reports them to the event's Google Sheet backend. Sells made while offline are
queued to disk and sent once the connection comes back.
"""

import json
import logging
import os
import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from tkinter import ttk

import requests

import myNotebook as nb
from config import appname, config

VERSION = '0.1.0'

# Fill these in before handing the plugin out, so participants only drop the
# folder in. Anyone can still override them in File > Settings > CG Tracker.
DEFAULT_URL = ''
DEFAULT_CODE = ''

URL_KEY = 'cgtracker_url'
CODE_KEY = 'cgtracker_code'
CONFIG_REFRESH = 600   # seconds between CG config refreshes
RETRY_INTERVAL = 30    # seconds between send attempts while items are queued
BATCH_SIZE = 50

logger = logging.getLogger(f'{appname}.{os.path.basename(os.path.dirname(__file__))}')


class State:
    def __init__(self):
        self.plugin_dir = ''
        self.url = ''
        self.code = ''
        self.cmdr = None
        self.fid = None
        self.docked_market_id = None
        self.docked_station = None
        self.cgs = []
        self.config_loaded = False
        self.config_fetched = 0.0
        self.want_test = False
        self.pending = []
        self.lock = threading.Lock()
        self.session_totals = {}
        self.status = 'Starting…'
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.frame = None
        self.status_label = None
        self.totals_label = None
        self.url_var = None
        self.code_var = None


this = State()


# ---------------------------------------------------------------- helpers

def cfg_get(key, default=''):
    try:
        value = config.get_str(key)
    except AttributeError:  # very old EDMC
        value = config.get(key)
    return value or default


def norm(s):
    return ''.join(ch for ch in str(s or '').lower() if ch.isalnum())


def parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None


def pending_path():
    return os.path.join(this.plugin_dir, 'pending.json')


def load_pending():
    try:
        with open(pending_path(), 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                this.pending = data
    except FileNotFoundError:
        pass
    except Exception:
        logger.exception('Could not read pending queue')


def save_pending():
    try:
        with this.lock:
            data = list(this.pending)
        tmp = pending_path() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, pending_path())
    except Exception:
        logger.exception('Could not save pending queue')


def match_cg(market_id, station, type_, type_localised, when):
    carriers = {c for c in (norm(market_id), norm(station)) if c}
    types = {t for t in (norm(type_), norm(type_localised)) if t}
    for cg in this.cgs:
        # Carrier cell may list several carriers: "K7Q-1HT, X9Z-2AB"
        cg_carriers = {norm(c) for c in str(cg.get('carrier', '')).split(',')} - {''}
        if not cg_carriers & carriers:
            continue
        if norm(cg.get('commodity')) not in types:
            continue
        start, end = parse_iso(cg.get('start')), parse_iso(cg.get('end'))
        if when and start and when < start:
            continue
        if when and end and when > end:
            continue
        return cg
    return None


# ---------------------------------------------------------------- network worker

def fetch_config():
    if not this.url or not this.code:
        this.status = 'Set URL and event code in Settings'
        this.config_fetched = time.time()
        return
    try:
        r = requests.get(this.url, params={'action': 'config', 'code': this.code}, timeout=20)
        data = r.json()
        if data.get('ok'):
            this.cgs = data.get('cgs', [])
            this.config_loaded = True
            this.config_fetched = time.time()
            names = ', '.join(sorted({cg.get('name') or cg.get('id') for cg in this.cgs})) or 'none'
            this.status = f'Active CGs: {names}'
        elif data.get('error') == 'bad_code':
            this.status = 'Event code rejected'
            this.config_fetched = time.time()
        else:
            this.status = f"Server error: {data.get('error')}"
            this.config_fetched = time.time() - CONFIG_REFRESH + 60
    except Exception as e:
        logger.warning(f'Config fetch failed: {e}')
        this.status = 'Offline — retrying'
        this.config_fetched = time.time() - CONFIG_REFRESH + 60


def flush_pending():
    with this.lock:
        batch = this.pending[:BATCH_SIZE]
    if not batch or not this.url or not this.code:
        return
    try:
        r = requests.post(
            this.url,
            data=json.dumps({'code': this.code, 'version': VERSION, 'events': batch}),
            headers={'Content-Type': 'application/json'},
            timeout=30,
        )
        data = r.json()
    except Exception as e:
        logger.warning(f'Send failed: {e}')
        this.status = f'Offline — {len(this.pending)} queued, retrying'
        return

    if not data.get('ok'):
        this.status = 'Event code rejected' if data.get('error') == 'bad_code' \
            else f"Server error: {data.get('error')}"
        return

    with this.lock:
        this.pending = this.pending[len(batch):]
        left = len(this.pending)
    save_pending()

    statuses = [res.get('status') for res in data.get('results', [])]
    recorded = statuses.count('recorded')
    msg = f'Sent {recorded} delivery' + ('' if recorded == 1 else ' entries')
    if statuses.count('ignored'):
        msg += f", {statuses.count('ignored')} not part of a CG"
    if left:
        msg += f', {left} still queued'
    this.status = msg


def enqueue_test():
    if not this.cgs:
        this.status = 'Test failed: no active CG loaded (check URL/code)'
        return
    cg = this.cgs[0]
    carrier = str(cg.get('carrier', '')).split(',')[0].strip()
    with this.lock:
        this.pending.append({
            'cmdr': this.cmdr or 'TEST',
            'fid': this.fid or '',
            'timestamp': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'marketId': carrier if carrier.isdigit() else '',
            'carrier': carrier,
            'type': cg.get('commodity'),
            'typeLocalised': cg.get('commodity'),
            'count': 1,
            'sellPrice': 0,
            'totalSale': 0,
            'source': 'test',
        })
    save_pending()


def worker():
    while not this.stop.is_set():
        try:
            if time.time() - this.config_fetched > CONFIG_REFRESH:
                fetch_config()
            if this.want_test:
                this.want_test = False
                enqueue_test()
            flush_pending()
        except Exception:
            logger.exception('Worker error')
        this.wake.wait(RETRY_INTERVAL if this.pending else CONFIG_REFRESH)
        this.wake.clear()


# ---------------------------------------------------------------- EDMC hooks

def plugin_start3(plugin_dir):
    this.plugin_dir = plugin_dir
    this.url = cfg_get(URL_KEY, DEFAULT_URL).strip()
    this.code = cfg_get(CODE_KEY, DEFAULT_CODE).strip()
    load_pending()
    this.thread = threading.Thread(target=worker, name='CGTracker', daemon=True)
    this.thread.start()
    return 'CG Tracker'


def plugin_stop():
    this.stop.set()
    this.wake.set()
    if this.thread:
        this.thread.join(timeout=5)
    save_pending()


def plugin_app(parent):
    this.frame = tk.Frame(parent)
    this.frame.columnconfigure(1, weight=1)
    tk.Label(this.frame, text='CG:').grid(row=0, column=0, sticky=tk.W)
    this.status_label = tk.Label(this.frame, text=this.status, anchor=tk.W, justify=tk.LEFT)
    this.status_label.grid(row=0, column=1, sticky=tk.EW)
    this.totals_label = tk.Label(this.frame, text='', anchor=tk.W, justify=tk.LEFT)
    this.totals_label.grid(row=1, column=0, columnspan=2, sticky=tk.W)
    this.frame.after(1000, refresh_ui)
    return this.frame


def refresh_ui():
    if this.stop.is_set() or not this.frame:
        return
    try:
        this.status_label['text'] = this.status
        lines = [f'{name}: {qty:,} t this session' for name, qty in sorted(this.session_totals.items())]
        this.totals_label['text'] = '\n'.join(lines)
        if lines:
            this.totals_label.grid()
        else:
            this.totals_label.grid_remove()
    except tk.TclError:
        return
    this.frame.after(1000, refresh_ui)


def plugin_prefs(parent, cmdr, is_beta):
    frame = nb.Frame(parent)
    frame.columnconfigure(1, weight=1)
    entry_cls = getattr(nb, 'EntryMenu', None) or nb.Entry

    this.url_var = tk.StringVar(value=this.url)
    this.code_var = tk.StringVar(value=this.code)

    nb.Label(frame, text=f'CG Tracker v{VERSION}').grid(row=0, column=0, columnspan=2, padx=10, pady=(10, 4), sticky=tk.W)
    nb.Label(frame, text='Server URL').grid(row=1, column=0, padx=10, sticky=tk.W)
    entry_cls(frame, textvariable=this.url_var, width=70).grid(row=1, column=1, padx=10, pady=2, sticky=tk.EW)
    nb.Label(frame, text='Event code').grid(row=2, column=0, padx=10, sticky=tk.W)
    entry_cls(frame, textvariable=this.code_var, width=20).grid(row=2, column=1, padx=10, pady=2, sticky=tk.W)
    ttk.Button(frame, text='Send test delivery', command=send_test).grid(row=3, column=1, padx=10, pady=8, sticky=tk.W)
    nb.Label(frame, text='Sends 1 t of the first active CG commodity, tagged "test" (excluded from totals).').grid(
        row=4, column=0, columnspan=2, padx=10, sticky=tk.W)
    return frame


def apply_prefs_from_vars():
    if this.url_var is not None:
        this.url = this.url_var.get().strip()
        this.code = this.code_var.get().strip()


def send_test():
    apply_prefs_from_vars()
    this.config_fetched = 0
    this.want_test = True
    this.status = 'Sending test…'
    this.wake.set()


def prefs_changed(cmdr, is_beta):
    apply_prefs_from_vars()
    config.set(URL_KEY, this.url)
    config.set(CODE_KEY, this.code)
    this.config_fetched = 0
    this.wake.set()


def journal_entry(cmdr, is_beta, system, station, entry, state):
    if is_beta:
        return
    event = entry.get('event')

    if event in ('Commander', 'LoadGame'):
        this.cmdr = entry.get('Name') or cmdr
        this.fid = entry.get('FID') or this.fid
    elif event == 'Docked' or (event == 'Location' and entry.get('Docked')):
        this.docked_market_id = entry.get('MarketID')
        this.docked_station = entry.get('StationName')
    elif event == 'Undocked':
        this.docked_market_id = None
        this.docked_station = None
    elif event == 'MarketSell':
        handle_sell(cmdr, entry, state)


def handle_sell(cmdr, entry, state):
    market_id = entry.get('MarketID')
    station = this.docked_station if this.docked_market_id == market_id else None
    when = parse_iso(entry.get('timestamp'))

    cg = match_cg(market_id, station, entry.get('Type'), entry.get('Type_Localised'), when)
    # Before the CG list has loaded, queue every sell and let the server decide.
    if cg is None and this.config_loaded:
        return

    count = int(entry.get('Count', 0) or 0)
    with this.lock:
        this.pending.append({
            'cmdr': this.cmdr or cmdr,
            'fid': this.fid or (state or {}).get('FID') or '',
            'timestamp': entry.get('timestamp'),
            'marketId': market_id,
            'carrier': station or '',
            'type': entry.get('Type'),
            'typeLocalised': entry.get('Type_Localised', ''),
            'count': count,
            'sellPrice': entry.get('SellPrice', 0),
            'totalSale': entry.get('TotalSale', 0),
            'stolen': bool(entry.get('StolenGoods')),
            'source': 'plugin',
        })
    save_pending()

    if cg:
        label = cg.get('name') or cg.get('id')
        key = f"{label} — {cg.get('commodity')}"
        this.session_totals[key] = this.session_totals.get(key, 0) + count
    this.wake.set()
