"""Settings app for AutoCorrect — premium dark settings interface (pywebview)."""

import subprocess
import sys
from pathlib import Path

from .config import load_config, reset_config, save_config
from .constants import APP_DIR, LOG_DIR, VERSION
from .personal_dict import (
    add_word,
    delete_correction,
    delete_word,
    export_dictionary,
    get_stats,
    get_top_corrections,
    get_top_words,
    import_dictionary,
)
from .wordlist import word_count

_SAVE_FILTER = ("JSON files (*.json)",)
_OPEN_FILTER = ("JSON files (*.json)",)


def _dialog(kind: str, save_name: str = "") -> "Path | None":
    """Native file dialog through the current pywebview window."""
    try:
        import webview
        window = webview.windows[0]
        if hasattr(webview, "FileDialog"):  # pywebview >= 5
            dlg = webview.FileDialog.SAVE if kind == "save" else webview.FileDialog.OPEN
            result = window.create_file_dialog(
                dlg,
                save_filename=save_name or None,
                file_types=(_SAVE_FILTER if kind == "save" else _OPEN_FILTER),
            )
        else:  # older API
            dlg = webview.SAVE_DIALOG if kind == "save" else webview.OPEN_DIALOG
            result = window.create_file_dialog(
                dlg, save_filename=save_name or None,
                file_types=(_SAVE_FILTER if kind == "save" else _OPEN_FILTER),
            )
        if not result:
            return None
        if isinstance(result, (list, tuple)):
            result = result[0] if result else None
        return Path(result) if result else None
    except Exception:
        return None


class Api:
    """Python-side API exposed to the web UI as window.pywebview.api.*"""

    def get_state(self) -> dict:
        config = load_config()
        stats = get_stats()
        words = get_top_words(limit=1000, min_count=1)
        corrections = get_top_corrections(limit=1000)
        return {
            "booleans": {
                "enabled": config["general"]["enabled"],
                "start_on_boot": config["general"]["start_on_boot"],
                "spelling_enabled": config["correction"]["spelling_enabled"],
                "grammar_enabled": config["correction"]["grammar_enabled"],
                "popup_enabled": config["correction"].get("popup_enabled", True),
                "emoji_enabled": config["correction"].get("emoji_enabled", True),
                "prediction_enabled": config["correction"]["prediction_enabled"],
                "auto_capitalize": config["correction"]["auto_capitalize"],
                "smart_punctuation": config["correction"]["smart_punctuation"],
                "learn_from_popup": config["correction"].get("learn_from_popup", False),
            },
            "min_word_length": int(config["correction"]["min_word_length"]),
            "correction_delay_ms": int(config["correction"].get("correction_delay_ms", 50)),
            "popup_auto_apply_ms": int(config["correction"].get("popup_auto_apply_ms", 900)),
            "block_list": list(config.get("apps", {}).get("block_list", [])),
            "stats": stats,
            "dictionary_size": word_count(),
            "version": VERSION,
            "app_dir": str(APP_DIR),
            "log_dir": str(LOG_DIR),
            "words": [{"word": w["word"], "count": w["count"]} for w in words],
            "corrections": [
                {"bad": c["bad_word"], "good": c["good_word"], "count": c["count"]}
                for c in corrections
            ],
        }

    def save(self, payload: dict) -> dict:
        config = load_config()
        booleans = payload.get("booleans", {})
        for key, section in (
            ("enabled", "general"),
            ("start_on_boot", "general"),
            ("spelling_enabled", "correction"),
            ("grammar_enabled", "correction"),
            ("popup_enabled", "correction"),
            ("emoji_enabled", "correction"),
            ("prediction_enabled", "correction"),
            ("auto_capitalize", "correction"),
            ("smart_punctuation", "correction"),
            ("learn_from_popup", "correction"),
        ):
            if key in booleans:
                config[section][key] = bool(booleans[key])
        config["correction"]["min_word_length"] = max(1, int(payload.get("min_word_length", 2)))
        config["correction"]["correction_delay_ms"] = max(
            0, int(payload.get("correction_delay_ms", 50)))
        popup_ms = int(payload.get("popup_auto_apply_ms", 900))
        # The popup must stay visible long enough to be seen (0 = auto off)
        config["correction"]["popup_auto_apply_ms"] = 0 if popup_ms == 0 else max(300, min(5000, popup_ms))
        config.setdefault("apps", {})["block_list"] = [
            str(p).strip() for p in payload.get("block_list", []) if str(p).strip()
        ]
        ok = save_config(config)
        if ok:
            # Apply the autostart preference to Windows right away
            try:
                from .startup import register_startup, unregister_startup
                if config["general"]["start_on_boot"]:
                    register_startup()
                else:
                    unregister_startup()
            except Exception:
                pass
        return {"ok": ok, "state": self.get_state() if ok else None}

    def reset(self) -> dict:
        reset_config()
        return {"ok": True, "state": self.get_state()}

    def delete_word(self, word: str) -> dict:
        return {"ok": delete_word(word), "state": self.get_state()}

    def delete_correction(self, bad: str) -> dict:
        return {"ok": delete_correction(bad), "state": self.get_state()}

    def add_custom_word(self, word: str) -> dict:
        add_word(str(word).strip().lower())
        return {"ok": True, "state": self.get_state()}

    def export_dict(self) -> dict:
        path = _dialog("save", save_name="autocorrect_dict.json")
        if path is None:
            return {"ok": True, "state": None, "message": "Export cancelled"}
        ok = export_dictionary(path)
        return {"ok": ok, "state": None,
                "message": f"Exported to {path}" if ok else "Export failed"}

    def import_dict(self) -> dict:
        path = _dialog("open")
        if path is None:
            return {"ok": True, "state": None, "message": "Import cancelled"}
        try:
            words, corrections = import_dictionary(path)
        except Exception as e:
            return {"ok": False, "state": None, "message": f"Import failed: {e}"}
        return {"ok": True, "state": self.get_state(),
                "message": f"Imported {words} words, {corrections} corrections"}

    def open_app_dir(self) -> dict:
        try:
            subprocess.run(["cmd", "/c", "start", "", str(APP_DIR)])
        except Exception:
            pass
        return {"ok": True}

    def open_logs(self) -> dict:
        try:
            subprocess.run(["cmd", "/c", "start", "", str(LOG_DIR)])
        except Exception:
            pass
        return {"ok": True}


HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
:root {
  --bg: #0e0f11;
  --side: #121317;
  --surface: #17181c;
  --surface2: #1e1f24;
  --border: #26272c;
  --border-strong: #34363d;
  --text: #eceef2;
  --muted: #9ba0ab;
  --dim: #6c717c;
  --accent: #5b7cfa;
  --accent-hover: #6f8dfb;
  --accent-soft: rgba(91,124,250,.14);
  --green: #4ade80;
  --red: #f87171;
  --amber: #fbbf24;
  --shadow: 0 8px 30px rgba(0,0,0,.35);
  --radius: 12px;
  color-scheme: dark;
}
@media (prefers-color-scheme: light) {
  :root {
    --bg: #f5f6f8;
    --side: #eeeef1;
    --surface: #ffffff;
    --surface2: #f2f3f5;
    --border: #e3e5e9;
    --border-strong: #d2d5db;
    --text: #17181c;
    --muted: #575d68;
    --dim: #6a7080;
    --accent-soft: rgba(91,124,250,.12);
    --shadow: 0 8px 24px rgba(20,24,40,.08);
    color-scheme: light;
  }
}
:root[data-theme="dark"] { /* forced overrides via toggle */
  --bg: #0e0f11; --side: #121317; --surface: #17181c; --surface2: #1e1f24;
  --border: #26272c; --border-strong: #34363d; --text: #eceef2;
  --muted: #9ba0ab; --dim: #6c717c; --shadow: 0 8px 30px rgba(0,0,0,.35); color-scheme: dark;
}
:root[data-theme="light"] {
  --bg: #f5f6f8; --side: #eeeef1; --surface: #ffffff; --surface2: #f2f3f5;
  --border: #e3e5e9; --border-strong: #d2d5db; --text: #17181c;
  --muted: #575d68; --dim: #6a7080; --shadow: 0 8px 24px rgba(20,24,40,.08); color-scheme: light;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: var(--bg); color: var(--text); height: 100vh; overflow: hidden;
  font-family: "Segoe UI Variable Text", "Segoe UI", -apple-system, system-ui, sans-serif;
  font-size: 13px; -webkit-font-smoothing: antialiased; }
::selection { background: var(--accent-soft); }
#wall { position: fixed; inset: 0; z-index: 0; display: block; }
.app { display: flex; height: 100vh; position: relative; z-index: 1; }

/* ─── sidebar ─── */
.side { width: 212px; flex: none; background: var(--side); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; padding: 14px 10px 12px; }
.brand { display: flex; align-items: center; gap: 10px; padding: 2px 8px 16px; }
.brand .mark { width: 24px; height: 24px; border-radius: 7px; background: var(--accent);
  display: grid; place-items: center; }
.brand .mark svg { width: 14px; height: 14px; }
.brand b { font-size: 13.5px; font-weight: 650; letter-spacing: .1px; }
.cap { font-size: 10.5px; letter-spacing: .8px; text-transform: uppercase; color: var(--dim);
  padding: 10px 10px 6px; font-weight: 600; }
.nav { display: flex; flex-direction: column; gap: 1px; }
.nav button { all: unset; cursor: pointer; display: flex; align-items: center; gap: 10px;
  padding: 8px 10px; border-radius: 8px; color: var(--muted); font-size: 13px;
  transition: background .13s, color .13s; position: relative; }
.nav button svg { width: 15px; height: 15px; flex: none; opacity: .85; }
.nav button:hover { background: var(--surface2); color: var(--text); }
.nav button.active { background: var(--accent-soft); color: var(--text); }
.nav button:focus-visible, .themeBtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.nav button.active::before { content: ""; position: absolute; left: -10px; top: 8px; bottom: 8px;
  width: 2.5px; border-radius: 2px; background: var(--accent); }
.side .spacer { flex: 1; }
.service { margin: 8px 6px 0; padding: 10px 11px; background: var(--surface); border: 1px solid var(--border);
  border-radius: 10px; display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); }
.pulse { width: 7px; height: 7px; border-radius: 50%; background: var(--green); flex: none;
  box-shadow: 0 0 0 0 rgba(74,222,128,.5); animation: pulse 2.6s infinite; }
@keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(74,222,128,.4);} 70% { box-shadow: 0 0 0 6px rgba(74,222,128,0);} 100% { box-shadow: 0 0 0 0 rgba(74,222,128,0);} }
.service.off .pulse { background: var(--amber); animation: none; }

/* ─── main ─── */
.main { flex: 1; min-width: 0; display: flex; flex-direction: column; position: relative; }
.topbar { display: flex; align-items: center; gap: 12px; padding: 14px 26px;
  border-bottom: 1px solid var(--border); background: var(--bg); }
.topbar h1 { font-size: 15px; font-weight: 650; }
.searchWrap { margin-left: auto; position: relative; }
.searchWrap svg { position: absolute; left: 9px; top: 50%; transform: translateY(-50%);
  width: 13px; height: 13px; color: var(--dim); pointer-events: none; }
.searchWrap input { width: 240px; background: var(--surface); border: 1px solid var(--border);
  border-radius: 9px; color: var(--text); padding: 7px 10px 7px 28px; font-size: 12.5px;
  outline: none; transition: border-color .15s, width .2s; }
.searchWrap input:focus { border-color: var(--border-strong); width: 300px; }
.kbd { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); font-size: 10.5px;
  color: var(--dim); border: 1px solid var(--border); border-radius: 4px; padding: 1px 5px; }
.searchWrap input:focus + .kbd { display: none; }
.themeBtn { all: unset; cursor: pointer; width: 30px; height: 30px; border-radius: 8px;
  display: grid; place-items: center; border: 1px solid var(--border); color: var(--muted); }
.themeBtn:hover { background: var(--surface2); color: var(--text); }
.themeBtn svg { width: 14px; height: 14px; }

.body { flex: 1; overflow-y: auto; padding: 24px 26px 110px; scroll-behavior: smooth; }
.page { display: none; animation: pageIn .2s ease both; }
.page.active { display: block; }
.page.active .group { animation: pageIn .26s ease both; }
.page.active .group:nth-of-type(2) { animation-delay: .03s; }
.page.active .group:nth-of-type(3) { animation-delay: .06s; }
.page.active .group:nth-of-type(4) { animation-delay: .09s; }
@keyframes pageIn { from { opacity: 0; transform: translateY(5px);} to { opacity: 1; transform: none; } }
.sub { color: var(--muted); font-size: 12.5px; margin: 2px 2px 18px; }

/* stat tiles */
.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; }
.tile { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 14px 16px; }
.tile .v { font-size: 21px; font-weight: 650; letter-spacing: -.4px; font-variant-numeric: tabular-nums; }
.tile .k { font-size: 11px; color: var(--dim); margin-top: 3px; }

/* grouped cards */
.group { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  margin-bottom: 16px; overflow: hidden; box-shadow: 0 1px 0 rgba(255,255,255,.02);
  transition: border-color .18s, box-shadow .18s; }
.group:hover { border-color: var(--border-strong); box-shadow: 0 6px 22px rgba(0,0,0,.06); }
.group .gtitle { font-size: 10.5px; letter-spacing: .8px; text-transform: uppercase; font-weight: 650;
  color: var(--dim); padding: 13px 16px 3px; }
.row { display: flex; align-items: center; gap: 14px; min-height: 46px; padding: 9px 16px;
  transition: background .12s; }
.row:hover { background: rgba(127,127,140,.045); }
.row + .row { border-top: 1px solid var(--border); }
.row .label { font-size: 13px; }
.row .hint { font-size: 11.5px; color: var(--dim); margin-top: 1px; }
.row .labelWrap { min-width: 0; }
.row.hidden { display: none; }
.group.hidden { display: none; }

/* switch */
.switch { margin-left: auto; position: relative; width: 40px; height: 22px; flex: none; }
.switch input { opacity: 0; width: 0; height: 0; }
.track { position: absolute; inset: 0; border-radius: 999px; background: var(--border-strong);
  transition: background .18s; cursor: pointer; }
.knob { position: absolute; top: 2px; left: 2px; width: 18px; height: 18px; border-radius: 50%;
  background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,.3);
  transition: transform .23s cubic-bezier(.34,1.45,.64,1); }
.switch input:checked + .track { background: var(--accent); }
.switch input:checked + .track + .knob { transform: translateX(18px); }
.switch input:focus-visible + .track { outline: 2px solid var(--accent); outline-offset: 2px; }

/* number + slider */
.num { margin-left: auto; width: 56px; text-align: center; font-size: 13px; font-variant-numeric: tabular-nums;
  background: var(--surface2); border: 1px solid var(--border); border-radius: 8px; color: var(--text);
  padding: 6px 0; outline: none; }
.num:focus { border-color: var(--accent); }
.slideWrap { margin-left: auto; display: flex; align-items: center; gap: 10px; }
.slider { -webkit-appearance: none; width: 150px; height: 4px; border-radius: 4px;
  background: var(--border-strong); outline: none; }
.slider::-webkit-slider-thumb { -webkit-appearance: none; width: 15px; height: 15px; border-radius: 50%;
  background: var(--accent); border: 2px solid var(--surface); box-shadow: 0 1px 4px rgba(0,0,0,.4);
  cursor: pointer; transition: transform .12s; }
.slider::-webkit-slider-thumb:hover { transform: scale(1.15); }
.slideVal { font-size: 12px; color: var(--muted); min-width: 44px; text-align: right;
  font-variant-numeric: tabular-nums; }

/* dictionary */
.toolbar { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
.toolbar .search { flex: 1; min-width: 200px; background: var(--surface); border: 1px solid var(--border);
  border-radius: 9px; color: var(--text); padding: 8px 11px; font-size: 12.5px; outline: none; }
.toolbar .search:focus { border-color: var(--border-strong); }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.colTitle { font-size: 10.5px; letter-spacing: .8px; text-transform: uppercase; font-weight: 650;
  color: var(--dim); margin: 0 2px 8px; }
.listCard { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 6px; max-height: 360px; overflow-y: auto; }
.item { display: flex; align-items: center; gap: 8px; padding: 7px 9px; border-radius: 7px;
  font-size: 12.5px; transition: background .1s; }
.item:hover { background: var(--surface2); }
.item .cnt { margin-left: auto; color: var(--dim); font-size: 11px; font-variant-numeric: tabular-nums; }
.item button { all: unset; cursor: pointer; color: var(--dim); font-size: 11px; padding: 2px 6px;
  border-radius: 5px; opacity: 0; transition: opacity .1s, color .1s; }
.item:hover button, .item button:focus-visible { opacity: 1; }
.item button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.item button:hover { color: var(--red); background: rgba(248,113,113,.1); }
.addrow { display: flex; gap: 8px; margin-top: 10px; }
.addrow input { flex: 1; background: var(--surface); border: 1px solid var(--border);
  border-radius: 9px; color: var(--text); padding: 8px 11px; font-size: 12.5px; outline: none; }
.addrow input:focus { border-color: var(--border-strong); }

/* buttons */
.btn { all: unset; cursor: pointer; border-radius: 8px; padding: 8px 13px; font-size: 12.5px;
  font-weight: 550; background: var(--surface); color: var(--text); border: 1px solid var(--border);
  transition: border-color .13s, background .13s, transform .1s; white-space: nowrap; }
.btn:hover { border-color: var(--border-strong); background: var(--surface2); }
.btn:active { transform: translateY(1px); }
.btn.primary { background: var(--accent); border-color: transparent; color: #fff; }
.btn.primary:hover { background: var(--accent-hover); }
.btn.primary.saved { background: var(--green); color: #0a2013; }
.btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.btn.danger:hover { color: var(--red); border-color: rgba(248,113,113,.4); }

/* chips */
.chips { display: flex; flex-wrap: wrap; gap: 7px; padding: 14px 16px; min-height: 54px; }
.chip { background: var(--surface2); border: 1px solid var(--border); border-radius: 999px;
  padding: 5px 11px; font-size: 12px; display: flex; gap: 7px; align-items: center;
  animation: pageIn .15s ease both; }
.chip span { cursor: pointer; color: var(--dim); font-size: 10px; transition: color .12s; }
.chip span:hover { color: var(--red); }
.empty { color: var(--dim); font-size: 12.5px; padding: 10px 8px; }

/* about */
.about-rows .row .val { margin-left: auto; color: var(--muted); font-size: 12px;
  font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; max-width: 55%;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* save bar */
.bar { position: absolute; left: 0; right: 0; bottom: 0; display: flex; align-items: center;
  gap: 10px; padding: 12px 26px; border-top: 1px solid var(--border);
  background: color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter: blur(10px); }
.dirtyDot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber);
  opacity: 0; transition: opacity .2s; }
.dirtyDot.on { opacity: 1; }
.bar .unsavedText { font-size: 12px; color: var(--dim); opacity: 0; transition: opacity .2s; }
.bar .unsavedText.on { opacity: 1; }
.bar .grow { flex: 1; }
.toast { font-size: 12px; color: var(--muted); opacity: 0; transition: opacity .25s;
  max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.toast.show { opacity: 1; }
.noResults { color: var(--dim); text-align: center; padding: 40px 0; font-size: 13px; display: none; }
::-webkit-scrollbar { width: 9px; height: 9px; }
::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 8px; border: 2px solid transparent;
  background-clip: content-box; }
</style>
</head>
<body>
<canvas id="wall"></canvas>
<div class="app">
  <aside class="side">
    <div class="brand">
      <div class="mark">
        <svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round">
          <path d="M5 13l4 4L19 7"/>
        </svg>
      </div>
      <b>AutoCorrect</b>
    </div>
    <div class="cap">Settings</div>
    <nav class="nav" id="nav">
      <button data-page="general" class="active">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1 1.55V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1-1.55 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.7 1.7 0 0 0 .34-1.87 1.7 1.7 0 0 0-1.55-1H3a2 2 0 1 1 0-4h.09a1.7 1.7 0 0 0 1.55-1 1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.7 1.7 0 0 0 1.87.34h0a1.7 1.7 0 0 0 1-1.55V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1 1.55h0a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87v0a1.7 1.7 0 0 0 1.55 1H21a2 2 0 1 1 0 4h-.09a1.7 1.7 0 0 0-1.55 1z"/></svg>
        General</button>
      <button data-page="dictionary">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/><path d="M9 7h6M9 11h4"/></svg>
        Dictionary</button>
      <button data-page="apps">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/></svg>
        Blocked apps</button>
      <button data-page="about">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/></svg>
        About</button>
    </nav>
    <div class="spacer"></div>
    <div class="service" id="serviceChip"><div class="pulse"></div><span id="serviceText">Active</span></div>
  </aside>

  <main class="main">
    <div class="topbar">
      <h1 id="pageTitle">General</h1>
      <div class="searchWrap">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>
        <input id="settingsSearch" placeholder="Search settings" />
        <span class="kbd">Ctrl K</span>
      </div>
      <button class="themeBtn" id="themeBtn" title="Toggle theme">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/></svg>
      </button>
    </div>

    <div class="body" id="body">
      <section class="page active" id="page-general">
        <div class="sub">Corrections happen automatically as you type. Changes apply on the next word.</div>
        <div class="stats">
          <div class="tile"><div class="v" id="statWords">0</div><div class="k">Learned words</div></div>
          <div class="tile"><div class="v" id="statCorrections">0</div><div class="k">Learned corrections</div></div>
          <div class="tile"><div class="v" id="statOccurrences">0</div><div class="k">Word occurrences</div></div>
          <div class="tile"><div class="v" id="statDict">0</div><div class="k">Built-in words</div></div>
        </div>

        <div class="group" id="grpBehavior">
          <div class="gtitle">Behavior</div>
          <div class="row" data-term="master enable on off">
            <div class="labelWrap"><div class="label">AutoCorrect enabled</div><div class="hint">Master switch for all corrections</div></div>
            <label class="switch"><input type="checkbox" id="b-enabled" aria-label="AutoCorrect enabled" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="startup login boot windows">
            <div class="labelWrap"><div class="label">Start at login</div><div class="hint">Silent background service at Windows startup</div></div>
            <label class="switch"><input type="checkbox" id="b-start_on_boot" aria-label="Start at login" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="spelling typo">
            <div class="labelWrap"><div class="label">Spelling correction</div><div class="hint">Typos fixed the moment a word ends</div></div>
            <label class="switch"><input type="checkbox" id="b-spelling_enabled" aria-label="Spelling correction" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="grammar language tool sentence">
            <div class="labelWrap"><div class="label">Grammar correction</div><div class="hint">Offline LanguageTool pass on every sentence ending . ! ?</div></div>
            <label class="switch"><input type="checkbox" id="b-grammar_enabled" aria-label="Grammar correction" /><div class="track"></div><div class="knob"></div></label>
          </div>
        </div>

        <div class="group" id="grpSuggest">
          <div class="gtitle">Suggestions</div>
          <div class="row" data-term="popup suggest card words">
            <div class="labelWrap"><div class="label">Suggestion popup</div><div class="hint">White card near the caret with up to 3 alternatives</div></div>
            <label class="switch"><input type="checkbox" id="b-popup_enabled" aria-label="Suggestion popup" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="emoji smiley">
            <div class="labelWrap"><div class="label">Emoji suggestion</div><div class="hint">One related emoji in the popup</div></div>
            <label class="switch"><input type="checkbox" id="b-emoji_enabled" aria-label="Emoji suggestion" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="prediction next word">
            <div class="labelWrap"><div class="label">Next-word prediction</div><div class="hint">Planned</div></div>
            <label class="switch"><input type="checkbox" id="b-prediction_enabled" aria-label="Next-word prediction" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="learn remember popup correction">
            <div class="labelWrap"><div class="label">Learn from popup</div><div class="hint">When off, selecting a suggestion won't save it as a learned correction (popup appears every time)</div></div>
            <label class="switch"><input type="checkbox" id="b-learn_from_popup" aria-label="Learn from popup" /><div class="track"></div><div class="knob"></div></label>
          </div>
        </div>

        <div class="group" id="grpTiming">
          <div class="gtitle">Timing &amp; thresholds</div>
          <div class="row" data-term="minimum length short words">
            <div class="labelWrap"><div class="label">Minimum word length</div><div class="hint">Words shorter than this are never corrected</div></div>
            <input class="num" type="number" id="minLen" min="1" max="10" />
          </div>
          <div class="row" data-term="delay cooldown timing">
            <div class="labelWrap"><div class="label">Correction delay</div><div class="hint">Minimum gap between two corrections</div></div>
            <div class="slideWrap">
              <input class="slider" type="range" id="delay" min="0" max="200" step="10" />
              <span class="slideVal" id="delayVal">50 ms</span>
            </div>
          </div>
          <div class="row" data-term="popup auto select delay timing">
            <div class="labelWrap"><div class="label">Popup auto-select delay</div><div class="hint">The first suggestion applies if you pause this long (0 = off)</div></div>
            <div class="slideWrap">
              <input class="slider" type="range" id="popupDelay" min="300" max="5000" step="100" />
              <span class="slideVal" id="popupDelayVal">900 ms</span>
            </div>
          </div>
          <div class="row" data-term="capitalization caps">
            <div class="labelWrap"><div class="label">Auto-capitalization</div><div class="hint">Planned</div></div>
            <label class="switch"><input type="checkbox" id="b-auto_capitalize" aria-label="Auto-capitalization" /><div class="track"></div><div class="knob"></div></label>
          </div>
          <div class="row" data-term="punctuation commas">
            <div class="labelWrap"><div class="label">Smart punctuation</div><div class="hint">Planned</div></div>
            <label class="switch"><input type="checkbox" id="b-smart_punctuation" aria-label="Smart punctuation" /><div class="track"></div><div class="knob"></div></label>
          </div>
        </div>
      </section>

      <section class="page" id="page-dictionary">
        <div class="sub">~420,000 built-in words are recognized automatically. Everything here is what you taught it.</div>
        <div class="toolbar">
          <input class="search" id="dictSearch" placeholder="Search words and corrections…" />
          <button class="btn" onclick="doExport()">Export JSON</button>
          <button class="btn" onclick="doImport()">Import JSON</button>
        </div>
        <div class="cols">
          <div>
            <div class="colTitle">Learned words</div>
            <div class="listCard" id="wordsList"></div>
            <div class="addrow">
              <input id="newWord" placeholder="Add a word — names, slang, brands…" />
              <button class="btn" onclick="addCustomWord()">Add</button>
            </div>
          </div>
          <div>
            <div class="colTitle">Learned corrections</div>
            <div class="listCard" id="correctionsList"></div>
          </div>
        </div>
      </section>

      <section class="page" id="page-apps">
        <div class="sub">AutoCorrect stays out of these applications entirely.</div>
        <div class="group">
          <div class="chips" id="chips"></div>
          <div class="row" style="border-top:1px solid var(--border);">
            <input id="newApp" placeholder="Process name, e.g. game.exe"
                   style="flex:1;background:var(--surface2);border:1px solid var(--border);border-radius:8px;color:var(--text);padding:8px 11px;font-size:12.5px;outline:none;" />
            <button class="btn" onclick="addApp()">Block app</button>
          </div>
        </div>
      </section>

      <section class="page" id="page-about">
        <div class="sub">Local, offline, and yours. Nothing you type leaves this computer.</div>
        <div class="group about-rows">
          <div class="gtitle">About</div>
          <div class="row"><div class="label">Version</div><div class="val" id="aboutVersion">—</div></div>
          <div class="row"><div class="label">Built-in dictionary</div><div class="val" id="aboutDict">—</div></div>
          <div class="row"><div class="label">Data folder</div><div class="val" id="aboutAppDir">—</div></div>
          <div class="row"><div class="label">Logs</div><div class="val" id="aboutLogDir">—</div></div>
        </div>
        <div class="toolbar">
          <button class="btn" onclick="openDir('app')">Open data folder</button>
          <button class="btn" onclick="openDir('logs')">Open logs</button>
          <button class="btn danger" onclick="doReset()">Reset all settings</button>
        </div>
      </section>

      <div class="noResults" id="noResults">No settings match your search.</div>
    </div>

    <div class="bar">
      <div class="dirtyDot" id="dirtyDot"></div>
      <span class="unsavedText" id="unsavedText">Unsaved changes</span>
      <div class="grow"></div>
      <div class="toast" id="toast"></div>
      <button class="btn primary" id="saveBtn" onclick="doSave()">Save changes</button>
    </div>
  </main>
</div>

<script>
let state = null;
let blockList = [];
let filter = '';
let dictFilter = '';
let dirty = false;

// ─── live wallpaper: slowly drifting dots behind the panels ───
(function wallpaper() {
  const canvas = document.getElementById('wall');
  const ctx = canvas.getContext('2d');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let w = 0, h = 0, dots = [];

  const isDark = () => document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === 'dark'
    : !matchMedia('(prefers-color-scheme: light)').matches;

  function resize() {
    const dpr = window.devicePixelRatio || 1;
    w = canvas.width = Math.floor(innerWidth * dpr);
    h = canvas.height = Math.floor(innerHeight * dpr);
    canvas.style.width = innerWidth + 'px';
    canvas.style.height = innerHeight + 'px';
    const n = Math.min(90, Math.max(30, Math.floor(innerWidth / 16)));
    dots = Array.from({ length: n }, () => ({
      x: Math.random() * w,
      y: Math.random() * h,
      vx: (Math.random() - 0.5) * 0.10 * dpr,
      vy: (Math.random() - 0.5) * 0.10 * dpr,
      r: (Math.random() * 1.1 + 0.5) * dpr,
    }));
  }

  function frame() {
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = isDark() ? 'rgba(255,255,255,0.065)' : 'rgba(23,27,45,0.055)';
    for (const d of dots) {
      d.x += d.vx; d.y += d.vy;
      if (d.x < -12) d.x = w + 12;
      if (d.x > w + 12) d.x = -12;
      if (d.y < -12) d.y = h + 12;
      if (d.y > h + 12) d.y = -12;
      ctx.beginPath();
      ctx.arc(d.x, d.y, d.r, 0, 6.2832);
      ctx.fill();
    }
    if (!reduced) requestAnimationFrame(frame);
  }

  resize();
  addEventListener('resize', () => { resize(); if (reduced) frame(); });
  frame();
})();

const TOGGLES = ['enabled','start_on_boot','spelling_enabled','grammar_enabled',
                 'popup_enabled','emoji_enabled','prediction_enabled',
                 'auto_capitalize','smart_punctuation','learn_from_popup'];

function wireUI() {
  if (wireUI.done) return;
  wireUI.done = true;

  document.querySelectorAll('#nav button').forEach(btn =>
    btn.addEventListener('click', () => switchPage(btn.dataset.page)));

  document.getElementById('settingsSearch').addEventListener('input', e => {
    filter = e.target.value.toLowerCase(); applyFilter();
  });
  document.getElementById('dictSearch').addEventListener('input', e => {
    dictFilter = e.target.value.toLowerCase(); renderDictionary();
  });
  document.getElementById('newWord').addEventListener('keydown', e => {
    if (e.key === 'Enter') addCustomWord();
  });
  document.getElementById('newApp').addEventListener('keydown', e => {
    if (e.key === 'Enter') addApp();
  });
  // Delegated handlers: no inline onclick, so words with quotes are safe
  document.getElementById('wordsList').addEventListener('click', e => {
    const b = e.target.closest('button[data-word]');
    if (b) delWord(b.dataset.word);
  });
  document.getElementById('correctionsList').addEventListener('click', e => {
    const b = e.target.closest('button[data-bad]');
    if (b) delCorrection(b.dataset.bad);
  });
  document.getElementById('chips').addEventListener('click', e => {
    const s = e.target.closest('span[data-app]');
    if (s) removeApp(s.dataset.app);
  });
  document.getElementById('delay').addEventListener('input', e => {
    document.getElementById('delayVal').textContent = e.target.value + ' ms';
    markDirty();
  });
  TOGGLES.forEach(k => {
    const el = document.getElementById('b-' + k);
    if (el) el.addEventListener('change', markDirty);
  });
  document.getElementById('minLen').addEventListener('input', markDirty);
  document.getElementById('popupDelay').addEventListener('input', e => {
    const v = parseInt(e.target.value, 10);
    document.getElementById('popupDelayVal').textContent = v === 0 ? 'off' : v + ' ms';
    markDirty();
  });
  document.getElementById('themeBtn').addEventListener('click', cycleTheme);

  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const s = document.getElementById('settingsSearch');
      s.focus(); s.select();
    } else if (e.key === 'Escape') {
      const s = document.getElementById('settingsSearch');
      s.value = ''; filter = ''; applyFilter(); s.blur();
    }
  });
}

async function init() {
  if (init.done) return;
  init.done = true;

  const savedTheme = localStorage.getItem('theme');
  if (savedTheme) document.documentElement.dataset.theme = savedTheme;

  // Navigation is wired first: it must work even if the API below fails
  wireUI();

  try {
    state = await window.pywebview.api.get_state();
    render(state);
  } catch (err) {
    toast('Could not load settings: ' + err);
  }
}

// Race-proof bootstrap: wire the UI as soon as the DOM exists and start the
// API handshake whether or not 'pywebviewready' fired before this script ran.
window.addEventListener('DOMContentLoaded', wireUI);
if (document.readyState !== 'loading') wireUI();

if (window.pywebview && window.pywebview.api) {
  init();
} else {
  window.addEventListener('pywebviewready', init);
}

const PAGE_TITLES = { general: 'General', dictionary: 'Dictionary', apps: 'Blocked apps', about: 'About' };

function switchPage(page) {
  document.querySelectorAll('#nav button').forEach(b =>
    b.classList.toggle('active', b.dataset.page === page));
  document.querySelectorAll('.page').forEach(p =>
    p.classList.toggle('active', p.id === 'page-' + page));
  document.getElementById('pageTitle').textContent = PAGE_TITLES[page] || page;
}

function applyFilter() {
  let any = false;
  document.querySelectorAll('#page-general .group').forEach(group => {
    let visibleRows = 0;
    group.querySelectorAll('.row').forEach(row => {
      const hit = !filter || (row.dataset.term || '').includes(filter)
                  || row.textContent.toLowerCase().includes(filter);
      row.classList.toggle('hidden', !!filter && !hit);
      if (!(!!filter && !hit)) visibleRows++;
    });
    const visible = visibleRows > 0;
    group.classList.toggle('hidden', !visible);
    if (visible) any = true;
  });
  document.getElementById('noResults').style.display = (filter && !any) ? 'block' : 'none';
}

function render(s) {
  state = s;
  document.getElementById('serviceText').textContent = s.booleans.enabled ? 'Active' : 'Paused';
  document.getElementById('serviceChip').classList.toggle('off', !s.booleans.enabled);

  animateCount('statWords', s.stats.unique_words);
  animateCount('statCorrections', s.stats.unique_corrections);
  animateCount('statOccurrences', s.stats.total_word_occurrences);
  animateCount('statDict', s.dictionary_size);

  TOGGLES.forEach(k => {
    const el = document.getElementById('b-' + k);
    if (el) el.checked = !!s.booleans[k];
  });
  document.getElementById('minLen').value = s.min_word_length;
  const delay = document.getElementById('delay');
  delay.value = s.correction_delay_ms;
  document.getElementById('delayVal').textContent = s.correction_delay_ms + ' ms';
  const pd = document.getElementById('popupDelay');
  pd.value = s.popup_auto_apply_ms;
  document.getElementById('popupDelayVal').textContent =
    s.popup_auto_apply_ms === 0 ? 'off' : s.popup_auto_apply_ms + ' ms';

  document.getElementById('aboutVersion').textContent = 'v' + s.version;
  document.getElementById('aboutDict').textContent = s.dictionary_size.toLocaleString() + ' words';
  document.getElementById('aboutAppDir').textContent = s.app_dir;
  document.getElementById('aboutLogDir').textContent = s.log_dir;

  blockList = [...s.block_list];
  renderChips();
  renderDictionary();
  setDirty(false);
}

function renderDictionary() {
  const words = (state.words || []).filter(w => !dictFilter || w.word.includes(dictFilter));
  const corrections = (state.corrections || []).filter(c =>
    !dictFilter || c.bad.includes(dictFilter) || c.good.includes(dictFilter));

  document.getElementById('wordsList').innerHTML = words.length ? words.map(w => `
    <div class="item">${escapeHtml(w.word)}<span class="cnt">${w.count}×</span>
      <button data-word="${escapeAttr(w.word)}">remove</button></div>`).join('')
    : `<div class="empty">${dictFilter ? 'No matching words.' : 'Nothing learned yet — words you type correctly get stored here.'}</div>`;

  document.getElementById('correctionsList').innerHTML = corrections.length ? corrections.map(c => `
    <div class="item">${escapeHtml(c.bad)} → <b>${escapeHtml(c.good)}</b><span class="cnt">${c.count}×</span>
      <button data-bad="${escapeAttr(c.bad)}">remove</button></div>`).join('')
    : `<div class="empty">${dictFilter ? 'No matching corrections.' : 'No learned corrections yet.'}</div>`;
}

function renderChips() {
  document.getElementById('chips').innerHTML = blockList.length ? blockList.map(p => `
    <div class="chip">${escapeHtml(p)}<span data-app="${escapeAttr(p)}">✕</span></div>`).join('')
    : '<div class="empty">No blocked apps — AutoCorrect works everywhere.</div>';
}

function addApp() {
  const input = document.getElementById('newApp');
  const name = input.value.trim();
  if (!name || blockList.some(b => b.toLowerCase() === name.toLowerCase())) return;
  blockList.push(name); input.value = ''; renderChips(); markDirty();
}

function removeApp(name) {
  blockList = blockList.filter(b => b !== name); renderChips(); markDirty();
}

async function delWord(word) {
  const res = await window.pywebview.api.delete_word(word);
  if (res.ok) { state = res.state; renderDictionary(); animateCount('statWords', state.stats.unique_words); }
}

async function delCorrection(bad) {
  const res = await window.pywebview.api.delete_correction(bad);
  if (res.ok) { state = res.state; renderDictionary(); animateCount('statCorrections', state.stats.unique_corrections); }
}

async function addCustomWord() {
  const input = document.getElementById('newWord');
  const word = input.value.trim();
  if (!word) return;
  const res = await window.pywebview.api.add_custom_word(word);
  if (res.ok) {
    state = res.state; input.value = ''; renderDictionary();
    animateCount('statWords', state.stats.unique_words); toast('Word added');
  }
}

async function doExport() {
  const res = await window.pywebview.api.export_dict();
  if (res && res.message) toast(res.message);
}

async function doImport() {
  const res = await window.pywebview.api.import_dict();
  if (res && res.state) { state = res.state; render(state); }
  if (res && res.message) toast(res.message);
}

async function openDir(kind) {
  if (kind === 'logs') await window.pywebview.api.open_logs();
  else await window.pywebview.api.open_app_dir();
}

async function doSave() {
  const booleans = {};
  TOGGLES.forEach(k => {
    const el = document.getElementById('b-' + k);
    if (el) booleans[k] = el.checked;
  });
  const payload = {
    booleans,
    min_word_length: parseInt(document.getElementById('minLen').value || '2', 10),
    correction_delay_ms: parseInt(document.getElementById('delay').value || '50', 10),
    popup_auto_apply_ms: parseInt(document.getElementById('popupDelay').value || '0', 10),
    block_list: blockList,
  };
  const res = await window.pywebview.api.save(payload);
  if (res.ok) {
    state = res.state; render(state);
    const btn = document.getElementById('saveBtn');
    btn.classList.add('saved'); btn.textContent = 'Saved';
    setTimeout(() => { btn.classList.remove('saved'); btn.textContent = 'Save changes'; }, 1200);
    toast('Applied on the next word');
  } else {
    toast('Could not save — invalid value');
  }
}

async function doReset() {
  if (!confirm('Reset all settings to defaults?')) return;
  const res = await window.pywebview.api.reset();
  state = res.state; render(state); toast('Reset to defaults');
}

function markDirty() { setDirty(true); }
function setDirty(v) {
  dirty = v;
  document.getElementById('dirtyDot').classList.toggle('on', v);
  document.getElementById('unsavedText').classList.toggle('on', v);
}

function cycleTheme() {
  const root = document.documentElement;
  const current = root.dataset.theme || 'auto';
  const next = current === 'auto' ? 'dark' : current === 'dark' ? 'light' : 'auto';
  if (next === 'auto') {
    delete root.dataset.theme; localStorage.removeItem('theme');
  } else {
    root.dataset.theme = next; localStorage.setItem('theme', next);
  }
}

function animateCount(id, target) {
  const el = document.getElementById(id);
  const start = parseInt(el.textContent.replace(/[^0-9]/g, ''), 10) || 0;
  const t0 = performance.now();
  function step(t) {
    const k = Math.min(1, (t - t0) / 550);
    const v = Math.round(start + (target - start) * (1 - Math.pow(1 - k, 3)));
    el.textContent = v.toLocaleString();
    if (k < 1) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
}

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(() => t.classList.remove('show'), 2400);
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function escapeAttr(s) { return escapeHtml(s); }
</script>
</body>
</html>
"""


def main() -> int:
    try:
        import webview
    except ImportError:
        print("pywebview is not installed: pip install pywebview")
        return 1
    webview.create_window(
        "AutoCorrect",
        html=HTML,
        js_api=Api(),
        width=940,
        height=660,
        min_size=(760, 540),
        background_color="#0e0f11",
    )
    webview.start(private_mode=False)  # persist localStorage (theme choice) between launches
    return 0


if __name__ == "__main__":
    sys.exit(main())
