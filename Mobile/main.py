import json
import re
import threading
import time
import base64
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.storage.jsonstore import JsonStore
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.slider import Slider
from kivy.uix.screenmanager import ScreenManager, Screen
from kivy.uix.scrollview import ScrollView
from kivy.uix.gridlayout import GridLayout
from kivy.graphics import Color, RoundedRectangle

try:
    from websocket import WebSocketApp
except ImportError:
    WebSocketApp = None


APP_BG = (0.055, 0.075, 0.11, 1)
PANEL = (0.10, 0.13, 0.19, 1)
ACCENT = (0.20, 0.55, 0.95, 1)
MUTED = (0.65, 0.70, 0.78, 1)
GREEN = (0.20, 0.75, 0.43, 1)
RED = (0.90, 0.28, 0.30, 1)
WHITE = (0.95, 0.96, 0.98, 1)


def rgb_to_hex(r, g, b):
    return "#{:02X}{:02X}{:02X}".format(
        max(0, min(255, int(r * 255))),
        max(0, min(255, int(g * 255))),
        max(0, min(255, int(b * 255))),
    )


def hsv_to_rgb(h, s, v):
    import colorsys
    return colorsys.hsv_to_rgb(h, s, v)


class Card(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*PANEL)
            self.bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(14)])
        self.bind(pos=self._update_bg, size=self._update_bg)

    def _update_bg(self, *_):
        self.bg.pos = self.pos
        self.bg.size = self.size


class M3Button(Button):
    def __init__(self, **kwargs):
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("background_color", ACCENT)
        kwargs.setdefault("color", WHITE)
        kwargs.setdefault("font_size", "16sp")
        kwargs.setdefault("size_hint_y", None)
        kwargs.setdefault("height", dp(48))
        super().__init__(**kwargs)


class MalarzApp(App):
    def build(self):
        Window.clearcolor = APP_BG
        self.store = JsonStore(str(Path(self.user_data_dir) / "settings.json"))
        self.saved_ip = self.store.get("connection").get("ip", "") if self.store.exists("connection") else ""
        self.ws = None
        self.ws_thread = None
        self.connected = False
        self.connecting = False
        self.last_message = 0
        self.current_screen = "brush"
        self.mode = "add"
        self.shape = "cube"
        self.hue = 0.0
        self.saturation = 1.0
        self.value = 1.0
        self.opacity = 0.71
        self.brush_size = 1.5
        self._updating_color = False

        self.sm = ScreenManager()
        self.sm.add_widget(self.make_brush_screen())
        self.sm.add_widget(self.make_menu_screen())
        self.sm.add_widget(self.make_connection_screen())
        self.sm.current = "brush"
        Clock.schedule_interval(self.watch_connection, 0.5)
        self.update_color_preview()
        return self.sm

    def base_screen(self, name):
        screen = Screen(name=name)
        outer = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(12))
        with outer.canvas.before:
            Color(*APP_BG)
            outer.bg = RoundedRectangle(pos=outer.pos, size=outer.size)
        outer.bind(pos=lambda w, *_: setattr(w.bg, "pos", w.pos),
                   size=lambda w, *_: setattr(w.bg, "size", w.size))
        screen.add_widget(outer)
        return screen, outer

    def header(self, title, back=None):
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(10))
        if back:
            b = M3Button(text="‹", size_hint_x=None, width=dp(52), font_size="28sp")
            b.bind(on_release=lambda *_: setattr(self.sm, "current", back))
            row.add_widget(b)
        row.add_widget(Label(text=title, bold=True, font_size="21sp", color=WHITE,
                             halign="left", valign="middle"))
        return row

    def section_label(self, text):
        return Label(text=text, color=MUTED, bold=True, font_size="14sp",
                     size_hint_y=None, height=dp(28), halign="left",
                     valign="middle")

    def make_brush_screen(self):
        screen, outer = self.base_screen("brush")
        outer.add_widget(self.header("Malarz 3D"))
        self.connection_banner = Label(text="● Brak połączenia z headsetem",
                                        color=RED, size_hint_y=None, height=dp(28))
        outer.add_widget(self.connection_banner)

        scroll = ScrollView(do_scroll_x=False)
        content = BoxLayout(orientation="vertical", spacing=dp(12), size_hint_y=None)
        content.bind(minimum_height=content.setter("height"))

        color_card = Card(orientation="vertical", padding=dp(14), spacing=dp(8),
                          size_hint_y=None)
        color_card.bind(minimum_height=color_card.setter("height"))
        color_card.add_widget(self.section_label("KOLOR"))
        self.color_preview = Label(text="████████  #FFFFFF", size_hint_y=None,
                                   height=dp(38), color=WHITE, bold=True)
        color_card.add_widget(self.color_preview)

        self.add_slider(color_card, "Odcień", 0, 1, self.hue, self.on_hue)
        self.add_slider(color_card, "Nasycenie", 0, 1, self.saturation, self.on_saturation)
        self.add_slider(color_card, "Jasność", 0, 1, self.value, self.on_value)

        hex_row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        hex_row.add_widget(Label(text="HEX", color=WHITE, size_hint_x=None, width=dp(48)))
        self.hex_input = TextInput(text="#FFFFFF", multiline=False, hint_text="#RRGGBB",
                                   foreground_color=WHITE, background_color=(0.16,0.19,0.26,1),
                                   cursor_color=WHITE, padding=[dp(10), dp(10)])
        self.hex_input.bind(on_text_validate=self.apply_hex)
        hex_row.add_widget(self.hex_input)
        apply_btn = M3Button(text="Ustaw", size_hint_x=None, width=dp(82))
        apply_btn.bind(on_release=self.apply_hex)
        hex_row.add_widget(apply_btn)
        color_card.add_widget(hex_row)
        self.color_name = Label(text="Biały", color=MUTED, size_hint_y=None, height=dp(24))
        color_card.add_widget(self.color_name)
        content.add_widget(color_card)

        settings = Card(orientation="vertical", padding=dp(14), spacing=dp(8),
                        size_hint_y=None)
        settings.bind(minimum_height=settings.setter("height"))
        settings.add_widget(self.section_label("PARAMETRY PĘDZLA"))
        self.add_slider(settings, "Krycie podglądu", 0, 1, self.opacity, self.on_opacity,
                        value_text="opacity")
        self.add_slider(settings, "Rozmiar (1–10)", 1, 10, self.brush_size,
                        self.on_size, step=0.5, value_text="size")
        content.add_widget(settings)

        shape_card = Card(orientation="vertical", padding=dp(14), spacing=dp(8),
                          size_hint_y=None, height=dp(112))
        shape_card.add_widget(self.section_label("KSZTAŁT PĘDZLA"))
        shapes = GridLayout(cols=4, spacing=dp(6), size_hint_y=None, height=dp(48))
        self.shape_buttons = {}
        for key, label in [("cube","Sześcian"), ("sphere","Kula"),
                           ("box","Prostop."), ("pyramid","Ostrosłup")]:
            btn = M3Button(text=label, font_size="12sp",
                           background_color=GREEN if key == self.shape else PANEL)
            btn.bind(on_release=lambda b, k=key: self.set_shape(k))
            self.shape_buttons[key] = btn
            shapes.add_widget(btn)
        shape_card.add_widget(shapes)
        content.add_widget(shape_card)

        mode_card = Card(orientation="vertical", padding=dp(14), spacing=dp(8),
                         size_hint_y=None, height=dp(112))
        mode_card.add_widget(self.section_label("TRYB"))
        modes = GridLayout(cols=3, spacing=dp(6), size_hint_y=None, height=dp(48))
        self.mode_buttons = {}
        for key, label in [("add","Stawianie"), ("remove","Usuwanie"), ("paint","Przemal.")]:
            btn = M3Button(text=label, font_size="13sp",
                           background_color=GREEN if key == self.mode else PANEL)
            btn.bind(on_release=lambda b, k=key: self.set_mode(k))
            self.mode_buttons[key] = btn
            modes.add_widget(btn)
        mode_card.add_widget(modes)
        content.add_widget(mode_card)

        scroll.add_widget(content)
        outer.add_widget(scroll)
        bottom = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        menu = M3Button(text="☰  Menu")
        menu.bind(on_release=lambda *_: setattr(self.sm, "current", "menu"))
        bottom.add_widget(menu)
        outer.add_widget(bottom)
        return screen

    def add_slider(self, parent, title, minimum, maximum, initial, callback,
                   step=0.01, value_text=None):
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        label = Label(text=title, color=WHITE, size_hint_x=0.42, font_size="13sp",
                      halign="left")
        slider = Slider(min=minimum, max=maximum, value=initial, step=step)
        value_label = Label(text=self.format_value(initial, value_text),
                            color=WHITE, size_hint_x=None, width=dp(55), font_size="13sp")
        slider.bind(value=lambda _, v: (setattr(value_label, "text",
                                                self.format_value(v, value_text)),
                                        callback(v)))
        row.add_widget(label)
        row.add_widget(slider)
        row.add_widget(value_label)
        parent.add_widget(row)
        return slider

    @staticmethod
    def format_value(value, kind):
        if kind == "opacity":
            return f"{value:.2f}"
        if kind == "size":
            return f"{value:.1f}"
        return f"{value:.2f}"

    def make_menu_screen(self):
        screen, outer = self.base_screen("menu")
        outer.add_widget(self.header("Menu", "brush"))
        outer.add_widget(Label(text="Zdalne sterowanie aplikacją Malarz 3D",
                               color=MUTED, size_hint_y=None, height=dp(52)))
        b1 = M3Button(text="Connect to headset")
        b1.bind(on_release=lambda *_: setattr(self.sm, "current", "connection"))
        outer.add_widget(b1)
        self.export_button = M3Button(text="Export to gcode",
                                      background_color=(0.25,0.35,0.48,1))
        self.export_button.bind(on_release=self.request_export)
        outer.add_widget(self.export_button)
        self.menu_status = Label(text="Połącz headset, aby eksportować model.",
                                 color=MUTED)
        outer.add_widget(self.menu_status)
        outer.add_widget(Label())
        return screen

    def make_connection_screen(self):
        screen, outer = self.base_screen("connection")
        outer.add_widget(self.header("Połączenie", "menu"))
        outer.add_widget(Label(text="Upewnij się, że telefon i Meta Quest są w tej samej sieci Wi-Fi.",
                               color=MUTED, halign="left", valign="middle",
                               size_hint_y=None, height=dp(72)))
        outer.add_widget(self.section_label("HEADSET IPv4"))
        self.ip_input = TextInput(text=self.saved_ip, hint_text="np. 192.168.1.11",
                                  multiline=False, input_filter=None,
                                  foreground_color=WHITE,
                                  background_color=(0.16,0.19,0.26,1),
                                  size_hint_y=None, height=dp(52), padding=[dp(12),dp(14)])
        outer.add_widget(self.ip_input)
        connect = M3Button(text="Connect")
        connect.bind(on_release=self.connect_to_headset)
        outer.add_widget(connect)
        self.connect_status = Label(text="Nie połączono", color=RED)
        outer.add_widget(self.connect_status)
        disconnect = M3Button(text="Rozłącz", background_color=(0.45,0.22,0.24,1))
        disconnect.bind(on_release=lambda *_: self.disconnect())
        outer.add_widget(disconnect)
        outer.add_widget(Label())
        return screen

    def on_hue(self, value):
        self.hue = value
        self.color_changed()

    def on_saturation(self, value):
        self.saturation = value
        self.color_changed()

    def on_value(self, value):
        self.value = value
        self.color_changed()

    def color_changed(self):
        if self._updating_color:
            return
        self.update_color_preview()
        self.send_brush_update()

    def update_color_preview(self):
        r, g, b = hsv_to_rgb(self.hue, self.saturation, self.value)
        hx = rgb_to_hex(r, g, b)
        if hasattr(self, "color_preview"):
            self.color_preview.text = f"████████  {hx}"
            self.color_preview.color = (r, g, b, 1)
            self.color_name.text = self.describe_color(r, g, b)
            self._updating_color = True
            self.hex_input.text = hx
            self._updating_color = False

    @staticmethod
    def describe_color(r, g, b):
        if max(r,g,b) - min(r,g,b) < 0.12:
            if max(r,g,b) < 0.18: return "Czarny"
            if min(r,g,b) > 0.85: return "Biały"
            return "Szary"
        if r >= g and r >= b:
            return "Czerwony" if g < 0.45 else ("Pomarańczowy" if b < 0.25 else "Różowy")
        if g >= r and g >= b:
            return "Zielony" if r < 0.45 else "Żółty"
        return "Niebieski" if r < 0.45 else "Fioletowy"

    def apply_hex(self, *_):
        text = self.hex_input.text.strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
            self.hex_input.background_color = (0.45, 0.12, 0.14, 1)
            self.set_status("Nieprawidłowy HEX. Użyj formatu #RRGGBB.", error=True)
            return
        self.hex_input.background_color = (0.16,0.19,0.26,1)
        h = text.lstrip("#")
        r, g, b = [int(h[i:i+2], 16) / 255 for i in (0,2,4)]
        import colorsys
        self.hue, self.saturation, self.value = colorsys.rgb_to_hsv(r,g,b)
        # Keep UI controls synchronized by rebuilding slider values via stored references.
        # The visible HEX preview is authoritative; incoming headset state also updates it.
        self.update_color_preview()
        self.send_brush_update()

    def on_opacity(self, value):
        self.opacity = round(value, 2)
        self.send_brush_update()

    def on_size(self, value):
        self.brush_size = round(value * 2) / 2
        self.send_brush_update()

    def set_shape(self, shape):
        self.shape = shape
        for key, btn in self.shape_buttons.items():
            btn.background_color = GREEN if key == shape else PANEL
        self.send_brush_update()

    def set_mode(self, mode):
        self.mode = mode
        for key, btn in self.mode_buttons.items():
            btn.background_color = GREEN if key == mode else PANEL
        self.send_brush_update()

    def brush_payload(self):
        r, g, b = hsv_to_rgb(self.hue, self.saturation, self.value)
        return {
            "mode": self.mode,
            "shape": self.shape,
            "size": self.brush_size,
            "color": rgb_to_hex(r, g, b),
            "opacity": self.opacity,
        }

    def send_brush_update(self):
        self.send_message("set_brush", self.brush_payload())

    def send_message(self, message_type, payload=None):
        if not self.connected or not self.ws:
            return
        message = {"type": message_type, "payload": payload or {}}
        try:
            self.ws.send(json.dumps(message))
        except Exception as exc:
            self.set_status(f"Błąd wysyłania: {exc}", error=True)

    @staticmethod
    def valid_ipv4(ip):
        parts = ip.split(".")
        if len(parts) != 4:
            return False
        try:
            return all(0 <= int(p) <= 255 and str(int(p)) == p for p in parts)
        except ValueError:
            return False

    def connect_to_headset(self, *_):
        ip = self.ip_input.text.strip()
        if not self.valid_ipv4(ip):
            self.connect_status.text = "Wpisz poprawny adres IPv4."
            self.connect_status.color = RED
            return
        if WebSocketApp is None:
            self.connect_status.text = "Brak biblioteki websocket-client."
            self.connect_status.color = RED
            return
        self.disconnect()
        self.connecting = True
        self.connect_status.text = "Connecting…"
        self.connect_status.color = (1, 0.72, 0.2, 1)
        self.saved_ip = ip
        self.store.put("connection", ip=ip)
        # Port 8765 is a default for this client. Change it to the port configured in Unity.
        url = f"ws://{ip}:8765"
        self.ws = WebSocketApp(
            url,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        self.ws_thread = threading.Thread(
            target=lambda: self.ws.run_forever(ping_interval=10, ping_timeout=5),
            daemon=True
        )
        self.ws_thread.start()
        Clock.schedule_once(lambda dt: self._connection_timeout(), 5)

    def _connection_timeout(self):
        if self.connecting and not self.connected:
            self.connecting = False
            self.connect_status.text = "Connection failed - check IP and Wi-Fi"
            self.connect_status.color = RED

    def _on_open(self, ws):
        self.connected = True
        self.connecting = False
        self.last_message = time.time()
        Clock.schedule_once(lambda dt: self._connection_ui(True), 0)
        # Request current brush state; server may ignore if not implemented.
        self.send_message("get_brush_state", {})

    def _on_message(self, ws, raw):
        self.last_message = time.time()
        try:
            msg = json.loads(raw)
        except Exception:
            return
        Clock.schedule_once(lambda dt: self.handle_message(msg), 0)

    def handle_message(self, msg):
        kind = msg.get("type", "")
        payload = msg.get("payload", {})
        if kind in ("brush_state", "brush_updated"):
            self.apply_remote_brush(payload)
        elif kind == "export_file":
            self.save_export(payload)
        elif kind == "error":
            self.set_status(payload.get("message", "Błąd headsetu"), error=True)

    def apply_remote_brush(self, data):
        # Bidirectional synchronization: update local model from headset state.
        self.mode = data.get("mode", self.mode)
        self.shape = data.get("shape", self.shape)
        self.brush_size = float(data.get("size", self.brush_size))
        self.opacity = float(data.get("opacity", self.opacity))
        color = data.get("color")
        if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            h = color[1:]
            rgb = [int(h[i:i+2], 16)/255 for i in (0,2,4)]
            import colorsys
            self.hue, self.saturation, self.value = colorsys.rgb_to_hsv(*rgb)
        self.update_color_preview()
        for key, btn in self.shape_buttons.items():
            btn.background_color = GREEN if key == self.shape else PANEL
        for key, btn in self.mode_buttons.items():
            btn.background_color = GREEN if key == self.mode else PANEL
        self.set_status("Parametry pędzla zsynchronizowane.")

    def _on_error(self, ws, error):
        Clock.schedule_once(lambda dt: self._connection_error(str(error)), 0)

    def _connection_error(self, error):
        self.connected = False
        self.connecting = False
        self._connection_ui(False, f"Connection failed - check IP and Wi-Fi")

    def _on_close(self, ws, code, reason):
        self.connected = False
        self.connecting = False
        Clock.schedule_once(lambda dt: self._connection_ui(False), 0)

    def _connection_ui(self, connected, message=None):
        if connected:
            self.connect_status.text = "Connection established"
            self.connect_status.color = GREEN
            self.connection_banner.text = "● Połączono z headsetem"
            self.connection_banner.color = GREEN
            self.menu_status.text = "Połączenie aktywne."
        else:
            self.connect_status.text = message or "Nie połączono"
            self.connect_status.color = RED
            self.connection_banner.text = "● Brak połączenia z headsetem"
            self.connection_banner.color = RED
            self.menu_status.text = "Połącz headset, aby eksportować model."

    def watch_connection(self, _dt):
        if self.connected and self.last_message and time.time() - self.last_message > 3:
            # Spec says >3 s without response means disconnected. A server should send
            # periodic heartbeat/pong or state messages for this check to be meaningful.
            self.connected = False
            self._connection_ui(False, "Połączenie utracone")
        if hasattr(self, "export_button"):
            self.export_button.disabled = not self.connected
            self.export_button.opacity = 1 if self.connected else 0.45

    def request_export(self, *_):
        if not self.connected:
            self.menu_status.text = "Eksport wymaga połączenia z headsetem."
            return
        self.send_message("export_to_gcode", {})
        self.menu_status.text = "Wysłano żądanie eksportu. Oczekiwanie na plik…"

    def save_export(self, payload):
        try:
            filename = Path(payload.get("filename", "model.gcode")).name
            encoded = payload.get("content_base64", "")
            data = base64.b64decode(encoded, validate=True)
            out = Path(self.user_data_dir) / filename
            out.write_bytes(data)
            self.menu_status.text = f"Zapisano plik: {out}"
            self.set_status(f"Plik eksportu zapisany: {filename}")
        except Exception as exc:
            self.menu_status.text = f"Nie udało się zapisać eksportu: {exc}"

    def disconnect(self):
        self.connected = False
        self.connecting = False
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None
        self._connection_ui(False)

    def set_status(self, text, error=False):
        self.menu_status.text = text
        if hasattr(self, "connection_banner") and error:
            self.connection_banner.text = "● " + text
            self.connection_banner.color = RED

    def on_stop(self):
        self.disconnect()


if __name__ == "__main__":
    MalarzApp().run()