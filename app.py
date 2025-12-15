#!/usr/bin/env python3
"""
Full app.py — Jarvis backend (Mode A) with improved Gemini debugging,
robust command handler, Selenium-first website automation (with fallbacks),
and the same Flask routes you had.
"""

import os
os.environ["PYWHATKIT_NO_CONNECTION_CHECK"] = "1"

import re
import time
import threading
import datetime
import traceback
import webbrowser
import random
import json
import csv
import io
import atexit
from functools import wraps

# Optional libs (graceful fallback)
try:
    import pyttsx3
except Exception:
    pyttsx3 = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

try:
    import wikipedia
except Exception:
    wikipedia = None

try:
    import pywhatkit
except Exception:
    pywhatkit = None

try:
    import pyautogui
except Exception:
    pyautogui = None

try:
    import pyperclip
except Exception:
    pyperclip = None

# Gemini/genai import attempt
try:
    from google import genai
except Exception:
    genai = None

# Flask
from flask import Flask, request, jsonify, render_template, Response
from flask_cors import CORS

# ================
# Config
# ================
# Use JARVIS_GEMINI_KEY env var for API key
GEMINI_API_KEY = os.getenv('JARVIS_GEMINI_KEY', os.getenv('JARVIS_GEMINI_KEY', None))
ADMIN_TOKEN = os.getenv('JARVIS_ADMIN_TOKEN', None)

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
]
EDGE_PATHS = [
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
]

MUSIC_DIR = os.getenv('JARVIS_MUSIC_DIR', r"C:\Users\Public\Music")
APPS = {
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "vs code": r"C:\Users\YourName\AppData\Local\Programs\Microsoft VS Code\Code.exe",
    "cmd": "cmd.exe",
    "explorer": "explorer.exe"
}

# ================
# Logs (persistence)
# ================
LOG_FILE = os.getenv('JARVIS_LOG_FILE', "logs.json")
LOGS = []
LOG_LOCK = threading.Lock()
MAX_LOGS = 2000

def load_logs_from_disk():
    global LOGS
    if os.path.exists(LOG_FILE):
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                LOGS = json.load(f)
        except Exception:
            LOGS = []

def save_logs_to_disk():
    try:
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            json.dump(LOGS, f, indent=2, ensure_ascii=False)
    except Exception:
        print("Failed to save logs:", traceback.format_exc())

def log_event(entry: dict):
    try:
        with LOG_LOCK:
            LOGS.append({"ts": int(time.time()), **entry})
            if len(LOGS) > MAX_LOGS:
                del LOGS[0: len(LOGS) - MAX_LOGS]
            save_logs_to_disk()
    except Exception:
        print("Logging error:", traceback.format_exc())

load_logs_from_disk()

# ================
# Utilities
# ================
def require_admin_optional(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if ADMIN_TOKEN:
            token = request.headers.get('X-Admin-Token') or request.args.get('admin_token')
            if not token or token != ADMIN_TOKEN:
                return jsonify({"error": "unauthorized"}), 403
        return f(*args, **kwargs)
    return wrapped

def open_url(url):
    import webbrowser
    # Try to open with Chrome/Edge if installed
    for p in CHROME_PATHS:
        if os.path.exists(p):
            try:
                webbrowser.register('chrome_custom', None, webbrowser.BackgroundBrowser(p))
                webbrowser.get('chrome_custom').open(url)
                return True
            except:
                pass
    for p in EDGE_PATHS:
        if os.path.exists(p):
            try:
                webbrowser.register('edge_custom', None, webbrowser.BackgroundBrowser(p))
                webbrowser.get('edge_custom').open(url)
                return True
            except:
                pass
    webbrowser.open(url)
    return True

def clean_text(txt, max_len=350):
    if not txt:
        return ""
    txt = str(txt).strip()
    # remove common noisy tokens
    for bad in ["", "*", "#", "sir", "Sir"]:
        txt = txt.replace(bad, "")
    return txt[:max_len]

# ================
# AI helpers: Gemini + Wikipedia (improved)
# ================
AI_LAST_ERROR = None

def ask_gemini(question, timeout_seconds=12):
    """
    Try to call google.genai client if available. Return cleaned text or None.
    Save diagnostics in AI_LAST_ERROR.
    """
    global AI_LAST_ERROR
    AI_LAST_ERROR = None

    if genai is None:
        AI_LAST_ERROR = "genai library not imported"
        return None

    if not GEMINI_API_KEY:
        AI_LAST_ERROR = "Gemini API key not set"
        return None

    try:
        client = None
        try:
            client = genai.Client(api_key=GEMINI_API_KEY)
        except Exception:
            try:
                client = genai.Client()
                if hasattr(client, "api_key"):
                    try:
                        client.api_key = GEMINI_API_KEY
                    except:
                        pass
            except Exception:
                client = None

        if client is None:
            AI_LAST_ERROR = "could not construct genai.Client (check genai package version)"
            return None

        prompt = ("Answer naturally in one or two short sentences. No emojis or markdown.\nQ: " + str(question))
        try:
            # try common SDK shapes
            if hasattr(client, "models") and hasattr(client.models, "generate_content"):
                res = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
                # common shapes:
                if hasattr(res, "text") and res.text:
                    return clean_text(res.text)
                try:
                    return clean_text(res.candidates[0].content.parts[0].text)
                except Exception:
                    try:
                        return clean_text(res.output[0].content[0].text)
                    except Exception:
                        AI_LAST_ERROR = "genai responded but unknown response shape"
                        return None
            # fallback method names
            if hasattr(client, "generate_text"):
                r = client.generate_text(prompt)
                if isinstance(r, str):
                    return clean_text(r)
                if hasattr(r, "text") and r.text:
                    return clean_text(r.text)
            if hasattr(client, "predict"):
                r = client.predict(prompt)
                if isinstance(r, str):
                    return clean_text(r)
                if hasattr(r, "text") and r.text:
                    return clean_text(r.text)
            AI_LAST_ERROR = "no supported method on genai client"
            return None
        except Exception as e:
            AI_LAST_ERROR = f"generate_content error: {str(e)}"
            # attempt other shapes
            try:
                if hasattr(client, "generate_text"):
                    r = client.generate_text(prompt)
                    if isinstance(r, str):
                        return clean_text(r)
                    if hasattr(r, "text") and r.text:
                        return clean_text(r.text)
            except Exception as e2:
                AI_LAST_ERROR = f"alternate genai call failed: {str(e2)}"
                return None
    except Exception as e:
        AI_LAST_ERROR = f"unexpected genai error: {str(e)}"
        print("Gemini unexpected exception (full trace):")
        traceback.print_exc()
        return None
    return None

def ask_wikipedia(question):
    if wikipedia is None:
        return None
    try:
        q = re.sub(r"^(who is|what is|define|tell me about|explain)\s+", "", question, flags=re.I).strip()
        return wikipedia.summary(q, sentences=2)
    except Exception as e:
        print("wikipedia error:", e)
        return None

def ask_any_ai(text):
    """
    Try Gemini -> Wikipedia -> diagnostic message.
    Always returns a short friendly string.
    """
    g = None
    try:
        g = ask_gemini(text)
    except Exception as e:
        print("ask_gemini raised:", e)
    if g:
        return g
    w = ask_wikipedia(text)
    if w:
        return w

    parts = []
    if genai is None:
        parts.append("Gemini library not loaded.")
    else:
        parts.append("Gemini library loaded.")
    if GEMINI_API_KEY:
        parts.append("Gemini API key present.")
    else:
        parts.append("Gemini API key missing.")
    if AI_LAST_ERROR:
        parts.append(f"Last Gemini error: {AI_LAST_ERROR}")
    if wikipedia is None:
        parts.append("Wikipedia library not available.")

    short = " / ".join(parts)
    log_event({"type": "system", "command": "ai_fallback", "reply": short})
    return f"I cannot reach any AI service right now. ({short})"

# ================
# Voice engine (server-side optional)
# ================
_voice_engine = None
def speak_server(msg):
    global _voice_engine
    msg = str(msg).strip()
    print("Jarvis(server):", msg)
    if pyttsx3 is None:
        return
    if _voice_engine is None:
        try:
            _voice_engine = pyttsx3.init("sapi5")
            _voice_engine.setProperty("rate", 150)
        except Exception:
            return
    try:
        _voice_engine.say(msg)
        _voice_engine.runAndWait()
    except:
        pass

def listen_server():
    if sr is None:
        return "none"
    r = sr.Recognizer()
    with sr.Microphone() as source:
        try:
            r.adjust_for_ambient_noise(source, duration=0.4)
            audio = r.listen(source, phrase_time_limit=8)
            text = r.recognize_google(audio, language="en-in")
            print("You said (server):", text)
            return text.lower()
        except Exception:
            return "none"

# simple utilities
def increase_volume():
    if pyautogui:
        for _ in range(5): pyautogui.press("volumeup")

def decrease_volume():
    if pyautogui:
        for _ in range(5): pyautogui.press("volumedown")

def take_screenshot():
    if pyautogui:
        f = f"screenshot_{int(time.time())}.png"
        pyautogui.screenshot(f)
        return f
    return None

def play_local_music():
    try:
        if not os.path.exists(MUSIC_DIR):
            return None
        songs = [s for s in os.listdir(MUSIC_DIR) if s.lower().endswith(".mp3")]
        if not songs:
            return None
        song = random.choice(songs)
        try:
            # Use os.startfile on Windows
            if os.name == "nt":
                os.startfile(os.path.join(MUSIC_DIR, song))
            else:
                # Linux / mac guess
                os.system(f'xdg-open "{os.path.join(MUSIC_DIR, song)}" &')
        except:
            pass
        return song
    except Exception:
        return None

# ================
# Server voice thread (optional)
# ================
voice_thread = None
voice_stop_event = threading.Event()
voice_thread_lock = threading.Lock()

def jarvis_voice_loop():
    speak_server("Jarvis server voice activated.")
    while not voice_stop_event.is_set():
        query = listen_server()
        if query == "none":
            continue
        try:
            log_event({"type": "voice", "command": query})
        except:
            pass
        q = query.strip().lower()
        if q in ["exit", "stop jarvis", "bye"]:
            speak_server("Shutting down voice assistant.")
            log_event({"type":"reply","reply":"Shutting down voice assistant."})
            voice_stop_event.set()
            break

        # quick commands replicated
        if "search" in q:
            term = q.replace("search", "").strip()
            speak_server("Searching " + term)
            open_url(f"https://www.google.com/search?q={term}")
            log_event({"type":"action","command":f"search {term}","reply":f"Opened browser for {term}"})
            continue

        # open websites map
        sites = {"youtube":"https://www.youtube.com","google":"https://www.google.com","github":"https://github.com","gmail":"https://mail.google.com","stackoverflow":"https://stackoverflow.com"}
        opened_site = False
        for name, link in sites.items():
            if f"open {name}" in q:
                speak_server(f"Opening {name}")
                open_url(link)
                log_event({"type":"action","command":f"open {name}","reply":f"Opened {link}"})
                opened_site = True
                break
        if opened_site:
            continue

        opened_app = False
        for app, path in APPS.items():
            if f"open {app}" in q:
                speak_server(f"Opening {app}")
                try:
                    os.startfile(path)
                except Exception:
                    try:
                        os.system(path)
                    except:
                        pass
                log_event({"type":"action","command":f"open {app}","reply":f"Opened app {app}"})
                opened_app = True
                break
        if opened_app:
            continue

        if "time" in q:
            now = datetime.datetime.now().strftime("The time is %I:%M %p")
            speak_server(now)
            log_event({"type":"reply","reply":now})
            continue

        if ("what is" in q and len(q.split()) > 2) or ("who is" in q and len(q.split()) > 2):
            ai_reply = ask_any_ai(q)
            speak_server(ai_reply)
            log_event({"type":"reply","command":q,"reply":ai_reply})
            continue

        default_reply = ask_any_ai(q)
        speak_server(default_reply)
        log_event({"type":"reply","command":q,"reply":default_reply})

# ================
# Selenium automation helpers (optional)
# ================
try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from webdriver_manager.chrome import ChromeDriverManager
    SELENIUM_AVAILABLE = True
except Exception:
    SELENIUM_AVAILABLE = False

CHROME_DRIVER_PATH = os.getenv("JARVIS_CHROME_DRIVER", None)

def build_selenium_driver(headless=True):
    """Return a Chrome webdriver or None."""
    if not SELENIUM_AVAILABLE:
        return None
    try:
        opts = ChromeOptions()
        if headless:
            # newer headless mode flag for chrome
            opts.add_argument("--headless=new")
            opts.add_argument("--disable-gpu")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        # reduce detection
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option('useAutomationExtension', False)
        if CHROME_DRIVER_PATH and os.path.exists(CHROME_DRIVER_PATH):
            # older selenium signature
            try:
                driver = webdriver.Chrome(executable_path=CHROME_DRIVER_PATH, options=opts)
            except TypeError:
                driver = webdriver.Chrome(CHROME_DRIVER_PATH, options=opts)
        else:
            driver = webdriver.Chrome(ChromeDriverManager().install(), options=opts)
        driver.set_window_size(1200, 900)
        return driver
    except Exception as e:
        print("Selenium/driver error:", e)
        return None

SITE_URLS = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "linkedin": "https://www.linkedin.com",
    "facebook": "https://www.facebook.com",
    "chatgpt": "https://chat.openai.com",
    "stackoverflow": "https://stackoverflow.com",
}

def open_website_url(url):
    """Open a website preferring selenium visible browser, fallback to system webbrowser."""
    try:
        driver = build_selenium_driver(headless=False)
        if driver:
            driver.get(url)
            return {"status":"ok", "method":"selenium", "note":"Opened with selenium"}
    except Exception as e:
        print("selenium open failed:", e)
    try:
        webbrowser.open(url)
        return {"status":"ok", "method":"webbrowser", "note":"Opened with system browser"}
    except Exception as e:
        return {"status":"error", "error": str(e)}

def site_search(site, query):
    """Perform best-effort search on a site by constructing search URLs."""
    site = site.lower()
    q = query.strip()
    if site not in SITE_URLS:
        url = f"https://www.google.com/search?q={site}+{q}".replace(" ", "+")
        return open_website_url(url)

    base = SITE_URLS[site]
    if site == "youtube":
        url = f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}"
        return open_website_url(url)
    if site == "google":
        url = f"https://www.google.com/search?q={q.replace(' ', '+')}"
        return open_website_url(url)
    if site == "github":
        url = f"https://github.com/search?q={q.replace(' ', '+')}"
        return open_website_url(url)
    if site == "linkedin":
        url = f"https://www.linkedin.com/search/results/all/?keywords={q.replace(' ', '%20')}"
        return open_website_url(url)
    if site == "facebook":
        url = f"https://www.facebook.com/search/top?q={q.replace(' ', '%20')}"
        return open_website_url(url)
    if site == "chatgpt":
        return open_website_url(base)
    return open_website_url(base)

# ---------- Selenium site action helpers ----------
def safe_quit(driver):
    try:
        if driver:
            driver.quit()
    except Exception:
        pass

def selenium_search_on_site(site, query, headless=False, timeout=12):
    """
    Best-effort: open the site with Selenium, find its search box, type `query` and submit.
    Returns dict with status and message.
    """
    site = (site or "").lower().strip()
    q = (query or "").strip()
    if not q:
        return {"status":"error", "error":"empty query"}

    driver = None
    try:
        driver = build_selenium_driver(headless= headless)
        if not driver:
            return {"status":"nodriver", "error":"selenium driver not available"}

        # youtube
        if site in ("youtube", "yt"):
            driver.get("https://www.youtube.com")
            # wait for search box - best attempt
            try:
                el = None
                for _ in range(timeout * 2):
                    try:
                        el = driver.find_element(By.NAME, "search_query")
                    except Exception:
                        try:
                            el = driver.find_element(By.CSS_SELECTOR, "input#search")
                        except Exception:
                            el = None
                    if el:
                        break
                    time.sleep(0.5)
                if not el:
                    try:
                        el = driver.find_element(By.CSS_SELECTOR, "input#search")
                    except Exception:
                        el = None
                if not el:
                    return {"status":"error", "error":"youtube search box not found"}
                el.clear()
                el.send_keys(q)
                el.send_keys(Keys.ENTER)
                return {"status":"ok", "method":"selenium", "site":"youtube", "query":q}
            except Exception as e:
                return {"status":"error", "error":f"youtube selenium error: {e}"}

        # google
        if site in ("google",):
            driver.get("https://www.google.com")
            try:
                el = driver.find_element(By.NAME, "q")
                el.clear()
                el.send_keys(q)
                el.send_keys(Keys.ENTER)
                return {"status":"ok", "method":"selenium", "site":"google", "query":q}
            except Exception as e:
                return {"status":"error", "error":f"google selenium error: {e}"}

        # linkedin - open search results page
        if site in ("linkedin", "li"):
            driver.get(f"https://www.linkedin.com/search/results/all/?keywords={q.replace(' ', '%20')}")
            return {"status":"ok", "method":"selenium", "site":"linkedin", "query":q}

        # facebook
        if site in ("facebook", "fb"):
            driver.get("https://www.facebook.com")
            try:
                el = None
                try:
                    el = driver.find_element(By.CSS_SELECTOR, "input[placeholder='Search Facebook']")
                except Exception:
                    try:
                        el = driver.find_element(By.CSS_SELECTOR, "input[type='search']")
                    except Exception:
                        el = None
                if el:
                    el.clear()
                    el.send_keys(q)
                    el.send_keys(Keys.ENTER)
                    return {"status":"ok", "method":"selenium", "site":"facebook", "query":q}
                driver.get(f"https://www.facebook.com/search/top?q={q.replace(' ', '%20')}")
                return {"status":"ok", "method":"selenium", "site":"facebook", "query":q}
            except Exception as e:
                return {"status":"error", "error":f"facebook selenium error: {e}"}

        # chatgpt: open chat page — cannot programmatically inject query reliably without login & CSRF
        if site in ("chatgpt", "openai", "chat.openai.com"):
            driver.get("https://chat.openai.com")
            return {"status":"ok", "method":"selenium", "site":"chatgpt", "query":q, "note":"login may be required to interact"}

        # fallback generic: try to find a search input on the base domain
        base = SITE_URLS.get(site) or f"https://{site}"
        driver.get(base)
        for sel in ["input[type='search']", "input[name*='search']", "input[id*='search']", "input[placeholder*='Search']"]:
            try:
                el = driver.find_element(By.CSS_SELECTOR, sel)
                if el:
                    el.clear()
                    el.send_keys(q)
                    el.send_keys(Keys.ENTER)
                    return {"status":"ok", "method":"selenium", "site":site, "query":q}
            except:
                pass

        if site in SITE_URLS:
            return open_website_url(f"{SITE_URLS[site]}/search?q={q.replace(' ', '+')}")
        return {"status":"error", "error":"no search method for site"}
    except Exception as e:
        return {"status":"error", "error": str(e)}
    finally:
        # keep browser open for user inspection; do not auto-quit.
        pass

# ================
# Central command handler (automation + AI fallback)
# ================
def handle_command(raw_text):
    """
    Enhanced handler:
     - Recognizes patterns like:
        "open youtube and search <query>"
        "open youtube search <query>"
        "search youtube for <query>"
        "open <site> and <action>"
        "search <query> on <site>"
     - Uses Selenium to type and submit queries when available; otherwise falls back to URL-based search.
    """
    t = (raw_text or "").strip()
    if not t:
        return {"reply": "No command provided."}

    lower = t.lower().strip()

    # Time
    if lower in ("time", "what's the time", "what is the time", "tell me the time"):
        now = datetime.datetime.now().strftime("%I:%M %p on %Y-%m-%d")
        return {"reply": f"The time is {now}", "action": {"type":"time", "value": now}}

    # Play local music
    if lower in ("play music", "play local music", "play my music"):
        song = play_local_music()
        if song:
            return {"reply": f"Playing {song}", "action": {"type":"play_music", "song": song}}
        return {"reply": "No local music found.", "action": {"type":"play_music", "song": None}}

    # Open arbitrary URL
    if lower.startswith("open url "):
        url = t[len("open url "):].strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            url = "https://" + url
        res = open_website_url(url)
        if res.get("status") == "ok":
            return {"reply": f"Opened {url}", "action": {"type":"open_url", "url": url}}
        return {"reply": f"Failed to open {url}: {res.get('error')}", "action": {"type":"error", "error":res}}

    # Patterns to match:
    # 1) "open <site> and search <query>" OR "open <site> search <query>"
    m = re.match(r"open\s+([^\s]+)(?:\s+(?:and\s+)?search|(?:\s+search))\s+(.+)", lower)
    if m:
        site = m.group(1).strip()
        query = m.group(2).strip()
        # prefer selenium
        if SELENIUM_AVAILABLE:
            res = selenium_search_on_site(site, query, headless=False)
            if res.get("status") == "ok":
                return {"reply": f"Opened {site} and searched for '{query}'", "action": res}
            # fallthrough to URL fallback
        # fallback: use site-specific search URLs if possible
        if site in SITE_URLS:
            res = site_search(site, query)
            return {"reply": f"Opened {site} and searched for '{query}'", "action": {"type":"fallback_open","method":res.get("method")}}
        # generic google search for "<site> <query>"
        url = f"https://www.google.com/search?q={site}+{query}".replace(" ", "+")
        open_website_url(url)
        return {"reply": f"Opened Google and searched for '{site} {query}'", "action": {"type":"fallback_google_search", "url": url}}

    # 2) "search <query> on <site>"
    m = re.match(r"(?:search|find)\s+(.+?)\s+(?:on|in|at)\s+([^\s]+)", lower)
    if m:
        query = m.group(1).strip()
        site = m.group(2).strip()
        if SELENIUM_AVAILABLE:
            res = selenium_search_on_site(site, query, headless=False)
            if res.get("status") == "ok":
                return {"reply": f"Searched {site} for '{query}'", "action": res}
        # fallback
        if site in SITE_URLS:
            res = site_search(site, query)
            return {"reply": f"Searched {site} for '{query}'", "action": {"type":"fallback_open","method":res.get("method")}}
        open_website_url(f"https://www.google.com/search?q={query.replace(' ', '+')}")
        return {"reply": f"Searched Google for '{query}'", "action": {"type":"fallback_google_search"}}

    # 3) "search <site> for <query>" (reverse)
    m = re.match(r"(?:search|find)\s+([^\s]+)\s+for\s+(.+)", lower)
    if m:
        site = m.group(1).strip()
        query = m.group(2).strip()
        if SELENIUM_AVAILABLE:
            res = selenium_search_on_site(site, query, headless=False)
            if res.get("status") == "ok":
                return {"reply": f"Searched {site} for '{query}'", "action": res}
        if site in SITE_URLS:
            res = site_search(site, query)
            return {"reply": f"Searched {site} for '{query}'", "action": {"type":"fallback_open","method":res.get("method")}}
        open_website_url(f"https://www.google.com/search?q={site}+{query}".replace(" ", "+"))
        return {"reply": f"Searched Google for '{site} {query}'", "action": {"type":"fallback_google_search"}}

    # 4) "open <site>" (simple)
    m = re.match(r"open\s+(.+)", lower)
    if m:
        target = m.group(1).strip()
        if target in SITE_URLS:
            open_website_url(SITE_URLS[target])
            return {"reply": f"Opening {target}", "action": {"type":"open_site","site":target}}
        # domain-like
        if "." in target or target.startswith("http"):
            url = target if target.startswith("http") else ("https://" + target)
            open_website_url(url)
            return {"reply": f"Opening {url}", "action": {"type":"open_url","url":url}}
        # fallback google search
        open_website_url(f"https://www.google.com/search?q={target.replace(' ', '+')}")
        return {"reply": f"Searching Google for {target}", "action": {"type":"fallback_search","query":target}}

    # else fall back to AI reply
    ai_answer = ask_any_ai(t)
    return {"reply": ai_answer, "action": {"type":"ai_fallback"}}

# ================
# Flask app & routes
# ================
app = Flask(__name__, static_folder="static", template_folder="templates")
CORS(app)

def datetimeformat(value):
    try:
        ts = int(value)
        return datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        try:
            ts = float(value)
            return datetime.datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d %H:%M:%S')
        except:
            return ""
app.add_template_filter(datetimeformat, 'datetimeformat')

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/process", methods=["POST"])
def process_route():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"reply": "No data received"}), 400
        text = data.get("command", "")
        if not text:
            return jsonify({"reply": "No command received"}), 400

        print(f"Received command: {text}")
        log_event({"type":"text","command":text})

        # Use the enhanced handler (will open sites or fall back to AI)
        result = handle_command(text)
        reply = result.get("reply", "Done.")
        try:
            log_event({"type":"reply","command":text,"reply":reply})
        except Exception:
            pass
        return jsonify({"reply": reply, "action": result.get("action")})
    except Exception as e:
        print("process error:", e)
        traceback.print_exc()
        return jsonify({"reply": "Error processing your request"}), 500

@app.route("/dashboard")
def dashboard_view():
    with LOG_LOCK:
        logs_copy = list(LOGS)
    return render_template("dashboard.html", logs=logs_copy)

@app.route("/api/logs")
def api_logs():
    try:
        limit = int(request.args.get('limit', '200'))
        offset = int(request.args.get('offset', '0'))
    except ValueError:
        limit = 200
        offset = 0
    with LOG_LOCK:
        slice_logs = LOGS[offset: offset + limit]
    return jsonify(slice_logs)

@app.route("/api/logs/filter", methods=["GET"])
def api_filter_logs():
    log_type = request.args.get("type", "all")
    timeframe = request.args.get("time", "all")
    now = int(time.time())
    with LOG_LOCK:
        filtered = list(LOGS)
    if log_type != "all":
        filtered = [l for l in filtered if l.get("type") == log_type]
    if timeframe == "5m":
        filtered = [l for l in filtered if now - l["ts"] <= 300]
    elif timeframe == "1h":
        filtered = [l for l in filtered if now - l["ts"] <= 3600]
    elif timeframe == "24h":
        filtered = [l for l in filtered if now - l["ts"] <= 86400]
    return jsonify(filtered[-1000:])

@app.route("/api/logs/clear", methods=["POST"])
@require_admin_optional
def api_clear_logs():
    global LOGS
    with LOG_LOCK:
        LOGS = []
        save_logs_to_disk()
    return jsonify({"status": "cleared"})

@app.route("/api/logs/download")
def api_logs_download():
    with LOG_LOCK:
        logs_copy = list(LOGS)
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(["timestamp", "iso", "type", "command", "reply"])
    for l in logs_copy:
        ts = l.get("ts", 0)
        iso = datetime.datetime.fromtimestamp(ts).isoformat()
        writer.writerow([ts, iso, l.get("type", ""), l.get("command", ""), l.get("reply", "")])
    output = si.getvalue()
    return Response(output, mimetype="text/csv", headers={"Content-Disposition": "attachment;filename=jarvis_logs.csv"})

@app.route("/api/logs/stats")
def api_logs_stats():
    with LOG_LOCK:
        counts = {}
        for l in LOGS:
            t = l.get("type", "unknown")
            counts[t] = counts.get(t, 0) + 1
    return jsonify(counts)

@app.route("/health")
def health_check():
    return jsonify({"status": "ok", "time": int(time.time())})

@app.route('/api/voice/start', methods=['POST'])
def api_voice_start():
    global voice_thread
    if sr is None or pyttsx3 is None:
        return jsonify({"error": "server voice dependencies missing (speech_recognition or pyttsx3)"}), 400
    with voice_thread_lock:
        if voice_thread and voice_thread.is_alive():
            return jsonify({"status": "already_running"})
        voice_stop_event.clear()
        voice_thread = threading.Thread(target=jarvis_voice_loop, daemon=True)
        voice_thread.start()
        log_event({"type":"system","command":"server_voice_start","reply":"started"})
        return jsonify({"status":"started"})

@app.route('/api/voice/stop', methods=['POST'])
def api_voice_stop():
    if not (voice_thread and voice_thread.is_alive()):
        return jsonify({"status":"not_running"})
    voice_stop_event.set()
    log_event({"type":"system","command":"server_voice_stop","reply":"stopping"})
    return jsonify({"status":"stopping"})

@app.route('/api/debug_ai')
def api_debug_ai():
    info = {
        "genai_imported": genai is not None,
        "gemini_api_key_present": bool(GEMINI_API_KEY),
        "wikipedia_available": wikipedia is not None,
        "ai_last_error": AI_LAST_ERROR,
        "selenium_available": SELENIUM_AVAILABLE
    }
    return jsonify(info)

@app.route("/about")
def about_view():
    return render_template("about.html")

@app.route("/contact", methods=["GET", "POST"])
def contact_view():
    if request.method == "POST":
        try:
            # If AJAX JSON request
            if request.is_json:
                payload = request.get_json()
                name = payload.get("name", "Anonymous")
                email = payload.get("email", "")
                subject = payload.get("subject", "")
                message = payload.get("message", "")

                # Log event
                log_event({
                    "type": "contact",
                    "command": f"Contact from {name}",
                    "reply": f"subject={subject} email={email} message={message[:200]}"
                })

                # Return JSON success for AJAX modal
                return jsonify({
                    "contact_success": True,
                    "message": "Thanks — we received your message and will respond soon."
                })

            # -------------------------------
            # Otherwise normal form submission
            # -------------------------------
            name = request.form.get("name", "Anonymous")
            email = request.form.get("email", "")
            subject = request.form.get("subject", "")
            message = request.form.get("message", "")

            log_event({
                "type": "contact",
                "command": f"Contact from {name}",
                "reply": f"subject={subject} email={email} message={message[:200]}"
            })

            # Render template with success state
            return render_template("contact.html", contact_success=True)

        except Exception as e:
            print("Contact error:", e)

            if request.is_json:
                return jsonify({
                    "contact_success": False,
                    "error": "Internal server error."
                }), 500

            return render_template("contact.html", contact_error=True)

    # GET request → just show page
    return render_template("contact.html")

@atexit.register
def on_exit():
    try:
        save_logs_to_disk()
        print("Saved logs on exit")
    except Exception:
        pass

if __name__ == "__main__":
    print("Jarvis backend starting (Mode A: Browser voice primary).")
    if genai is None:
        print("genai library not imported -> server-side Gemini not available.")
    else:
        print("genai library imported.")
    if GEMINI_API_KEY:
        print("Gemini API key present (value hidden).")
    else:
        print("No Gemini API key configured (the GEMINI_API_KEY env var is empty).")
    print("SpeechRecognition installed?" , sr is not None)
    print("pyttsx3 installed?" , pyttsx3 is not None)
    print("Selenium available?", SELENIUM_AVAILABLE)
    print("Open your browser at http://127.0.0.1:5000")
    app.run(port=5000, debug=True, use_reloader=False)
