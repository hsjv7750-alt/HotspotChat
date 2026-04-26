"""
HotspotChat - WhatsApp Style - Group Chat Edition
يعمل عبر شبكة الهوت سبوت المحلية (LAN) - بدون نت ولا بلوتوث
يدعم عدة مستخدمين في نفس الوقت
"""

from kivy.config import Config
Config.set('graphics', 'multisamples', '0')

from kivy.app import App
from kivy.uix.screenmanager import ScreenManager, Screen, SlideTransition
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.scrollview import ScrollView
from kivy.uix.image import Image as KivyImage
from kivy.uix.behaviors import ButtonBehavior
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.text import LabelBase
from kivy.graphics import Color, RoundedRectangle, Rectangle, Ellipse
from kivy.metrics import dp
from kivy.utils import get_color_from_hex
from kivy.properties import StringProperty, ListProperty, NumericProperty

import socket, threading, os, struct, time, uuid, re, hashlib

# ===== مكتبات اختيارية =====
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    ARABIC_OK = True
except ImportError:
    ARABIC_OK = False

try:
    from plyer import audio, filechooser
    PLYER_OK = True
except ImportError:
    PLYER_OK = False
    audio = None
    filechooser = None

# ===== الخط العربي =====
FONT_NAME = "Roboto"
for f in ("myfont.ttf", "NotoSansArabic.ttf", "DejaVuSans.ttf"):
    if os.path.exists(f):
        LabelBase.register(name="Arabic", fn_regular=f)
        FONT_NAME = "Arabic"
        break

# ===== ألوان واتساب =====
WA_GREEN_DARK   = get_color_from_hex("#075E54")
WA_GREEN        = get_color_from_hex("#128C7E")
WA_GREEN_LIGHT  = get_color_from_hex("#25D366")
WA_BUBBLE_OUT   = get_color_from_hex("#DCF8C6")
WA_BUBBLE_IN    = get_color_from_hex("#FFFFFF")
WA_BG           = get_color_from_hex("#ECE5DD")
WA_TEXT         = get_color_from_hex("#111B21")
WA_MUTED        = get_color_from_hex("#667781")

# ألوان أسماء المستخدمين (يتم اختيار لون ثابت لكل اسم)
NAME_COLORS = [
    "#E91E63", "#9C27B0", "#3F51B5", "#2196F3", "#009688",
    "#FF5722", "#795548", "#607D8B", "#F44336", "#00BCD4"
]

def color_for_name(name):
    h = int(hashlib.md5(name.encode('utf-8')).hexdigest(), 16)
    return get_color_from_hex(NAME_COLORS[h % len(NAME_COLORS)])

# ===== مجلد حفظ الميديا =====
MEDIA_DIR = os.path.join(os.path.expanduser("~"), ".hotspotchat_media")
try:
    os.makedirs(MEDIA_DIR, exist_ok=True)
except Exception:
    MEDIA_DIR = "."


def shape_ar(text):
    if not text:
        return ""
    if ARABIC_OK and re.search(r'[\u0600-\u06FF]', text):
        try:
            return get_display(arabic_reshaper.reshape(text))
        except Exception:
            return text
    return text


def is_rtl(text):
    return bool(text and re.search(r'[\u0600-\u06FF]', text))


# ===== بروتوكول الشبكة =====
# كل رسالة: [4 نوع][1 طول_الاسم][الاسم UTF-8][8 طول_البيانات][البيانات]
TYPE_TEXT = b"TXT_"
TYPE_IMG  = b"IMG_"
TYPE_AUD  = b"AUD_"
TYPE_SYS  = b"SYS_"  # رسائل النظام (انضم/غادر)


def send_frame(conn, msg_type, name, payload: bytes):
    name_bytes = name.encode('utf-8')[:255]
    header = (msg_type
              + bytes([len(name_bytes)])
              + name_bytes
              + struct.pack(">Q", len(payload)))
    conn.sendall(header + payload)


def recv_exact(conn, n):
    data = b""
    while len(data) < n:
        chunk = conn.recv(min(65536, n - len(data)))
        if not chunk:
            return None
        data += chunk
    return data


def recv_frame(conn):
    type_bytes = recv_exact(conn, 4)
    if type_bytes is None:
        return None, None, None
    nl_byte = recv_exact(conn, 1)
    if nl_byte is None:
        return None, None, None
    nl = nl_byte[0]
    name = ""
    if nl > 0:
        name_bytes = recv_exact(conn, nl)
        if name_bytes is None:
            return None, None, None
        name = name_bytes.decode('utf-8', errors='replace')
    plen_bytes = recv_exact(conn, 8)
    if plen_bytes is None:
        return None, None, None
    plen = struct.unpack(">Q", plen_bytes)[0]
    payload = b""
    if plen > 0:
        payload = recv_exact(conn, plen)
        if payload is None:
            return None, None, None
    return type_bytes, name, payload


# ===== ويدجتس مساعدة =====
class RoundedBox(BoxLayout):
    bg_color = ListProperty([1, 1, 1, 1])
    radius   = NumericProperty(dp(12))

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            self._color = Color(*self.bg_color)
            self._rect  = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.radius])
        self.bind(pos=self._update, size=self._update,
                  bg_color=self._update_color, radius=self._update)

    def _update(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._rect.radius = [self.radius]

    def _update_color(self, *_):
        self._color.rgba = self.bg_color


class TapBox(ButtonBehavior, RoundedBox):
    pass


class MessageBubble(AnchorLayout):
    """فقاعة رسالة بستايل واتساب - مع اسم المرسل في الجماعي"""

    def __init__(self, msg_type='text', content='', sender_me=True,
                 sender_name='', ts=None, is_system=False, **kwargs):
        super().__init__(**kwargs)
        self.size_hint_y = None
        self.padding = [dp(8), dp(2), dp(8), dp(2)]

        if is_system:
            self.anchor_x = 'center'
            sys_box = RoundedBox(orientation='horizontal',
                                 bg_color=[1, 1, 1, 0.85],
                                 radius=dp(10),
                                 size_hint=(None, None),
                                 padding=[dp(12), dp(6), dp(12), dp(6)])
            lbl = Label(text=shape_ar(content),
                        font_name=FONT_NAME,
                        color=WA_MUTED,
                        font_size='12sp',
                        size_hint=(None, None))
            lbl.bind(texture_size=lambda inst, val: setattr(lbl, 'size', val))
            sys_box.add_widget(lbl)
            sys_box.bind(minimum_width=sys_box.setter('width'),
                         minimum_height=sys_box.setter('height'))
            self.add_widget(sys_box)
            self.bind(minimum_height=self.setter('height'))
            return

        self.anchor_x = 'right' if sender_me else 'left'
        bubble_color = WA_BUBBLE_OUT if sender_me else WA_BUBBLE_IN
        max_w = Window.width * 0.78

        bubble = RoundedBox(orientation='vertical',
                            bg_color=bubble_color,
                            radius=dp(14),
                            size_hint=(None, None),
                            padding=[dp(10), dp(6), dp(10), dp(6)],
                            spacing=dp(2))

        # اسم المرسل (للرسائل الواردة فقط)
        if not sender_me and sender_name:
            name_lbl = Label(text=sender_name,
                             font_name=FONT_NAME,
                             color=color_for_name(sender_name),
                             font_size='12sp',
                             bold=True,
                             halign='left',
                             size_hint=(None, None))
            name_lbl.bind(texture_size=lambda inst, val: setattr(name_lbl, 'size', val))
            bubble.add_widget(name_lbl)

        if msg_type == 'text':
            txt = shape_ar(content)
            rtl = is_rtl(content)
            lbl = Label(text=txt,
                        font_name=FONT_NAME,
                        color=WA_TEXT,
                        font_size='16sp',
                        halign='right' if rtl else 'left',
                        valign='top',
                        size_hint_x=None,
                        text_size=(max_w - dp(20), None))
            lbl.bind(texture_size=lambda inst, val: setattr(lbl, 'size', val))
            bubble.add_widget(lbl)

            def _resize(_inst, val):
                bubble.width = max(dp(80), min(val[0] + dp(24), max_w))
            lbl.bind(texture_size=_resize)
            bubble.width = dp(80)

        elif msg_type == 'image':
            try:
                img = KivyImage(source=content,
                                size_hint=(None, None),
                                size=(max_w - dp(20), max_w * 0.6),
                                allow_stretch=True,
                                keep_ratio=True)
                bubble.add_widget(img)
                bubble.width = max_w
            except Exception:
                bubble.add_widget(Label(text="[Image error]", color=WA_TEXT))
                bubble.width = dp(140)

        elif msg_type == 'audio':
            row = BoxLayout(orientation='horizontal',
                            size_hint=(None, None),
                            spacing=dp(8),
                            height=dp(40),
                            width=dp(180))

            play_tap = TapBox(bg_color=WA_GREEN, radius=dp(18),
                              size_hint=(None, None), size=(dp(36), dp(36)))
            play_tap.add_widget(Label(text='>', color=[1, 1, 1, 1],
                                      bold=True, font_size='18sp'))

            def _play(*_):
                try:
                    from kivy.core.audio import SoundLoader
                    s = SoundLoader.load(content)
                    if s:
                        s.play()
                except Exception:
                    pass

            play_tap.bind(on_release=_play)
            row.add_widget(play_tap)
            row.add_widget(Label(text=shape_ar('رسالة صوتية'),
                                 font_name=FONT_NAME,
                                 color=WA_TEXT,
                                 font_size='14sp',
                                 halign='left',
                                 valign='middle'))
            bubble.add_widget(row)
            bubble.width = dp(200)

        # وقت الرسالة
        if ts is None:
            ts = time.strftime('%H:%M')
        time_lbl = Label(text=ts,
                         font_name=FONT_NAME,
                         color=WA_MUTED,
                         font_size='10sp',
                         halign='right',
                         size_hint=(1, None),
                         height=dp(14))
        time_lbl.bind(size=lambda inst, val: setattr(inst, 'text_size', val))
        bubble.add_widget(time_lbl)

        bubble.bind(minimum_height=bubble.setter('height'))
        self.add_widget(bubble)
        self.bind(minimum_height=self.setter('height'))


# ===== شاشة الاتصال =====
class ConnectScreen(Screen):
    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        root = BoxLayout(orientation='vertical')

        header = RoundedBox(orientation='vertical',
                            bg_color=WA_GREEN_DARK,
                            radius=0,
                            size_hint=(1, None),
                            height=dp(170),
                            padding=[dp(20), dp(35), dp(20), dp(20)],
                            spacing=dp(6))
        header.add_widget(Label(text='HotspotChat',
                                font_name=FONT_NAME,
                                color=[1, 1, 1, 1],
                                font_size='30sp', bold=True,
                                halign='center'))
        header.add_widget(Label(text=shape_ar('دردشة جماعية عبر الهوت سبوت'),
                                font_name=FONT_NAME,
                                color=[1, 1, 1, 0.9],
                                font_size='14sp', halign='center'))
        header.add_widget(Label(text=shape_ar('بدون نت • بدون بلوتوث'),
                                font_name=FONT_NAME,
                                color=[1, 1, 1, 0.7],
                                font_size='12sp', halign='center'))
        root.add_widget(header)

        body = BoxLayout(orientation='vertical',
                         padding=[dp(24), dp(24), dp(24), dp(24)],
                         spacing=dp(14))
        with body.canvas.before:
            Color(*WA_BG)
            self._bg = Rectangle(pos=body.pos, size=body.size)
        body.bind(pos=lambda *_: setattr(self._bg, 'pos', body.pos),
                  size=lambda *_: setattr(self._bg, 'size', body.size))

        self.info_lbl = Label(text=shape_ar('جاري قراءة الشبكة...'),
                              font_name=FONT_NAME,
                              color=WA_TEXT,
                              font_size='14sp',
                              size_hint=(1, None), height=dp(28),
                              halign='center')
        self.info_lbl.bind(size=lambda inst, val: setattr(inst, 'text_size', val))
        body.add_widget(self.info_lbl)

        self.name_input = TextInput(hint_text='Your name / اسمك',
                                    multiline=False,
                                    size_hint=(1, None), height=dp(48),
                                    font_size='16sp',
                                    padding=[dp(12), dp(14), dp(12), dp(0)],
                                    background_color=[1, 1, 1, 1],
                                    foreground_color=WA_TEXT)
        body.add_widget(self.name_input)

        host_tap = TapBox(bg_color=WA_GREEN_LIGHT, radius=dp(8),
                          size_hint=(1, None), height=dp(50))
        host_tap.add_widget(Label(text=shape_ar('استضافة مجموعة جديدة'),
                                  font_name=FONT_NAME,
                                  color=[1, 1, 1, 1],
                                  font_size='17sp', bold=True))
        host_tap.bind(on_release=self.start_host)
        body.add_widget(host_tap)

        body.add_widget(Label(text=shape_ar('— أو —'),
                              font_name=FONT_NAME,
                              color=WA_MUTED,
                              size_hint=(1, None), height=dp(20)))

        self.ip_input = TextInput(hint_text='IP of host (e.g. 192.168.1.5)',
                                  multiline=False,
                                  size_hint=(1, None), height=dp(48),
                                  font_size='16sp',
                                  padding=[dp(12), dp(14), dp(12), dp(0)],
                                  background_color=[1, 1, 1, 1],
                                  foreground_color=WA_TEXT)
        body.add_widget(self.ip_input)

        join_tap = TapBox(bg_color=WA_GREEN, radius=dp(8),
                          size_hint=(1, None), height=dp(50))
        join_tap.add_widget(Label(text=shape_ar('انضمام لمجموعة'),
                                  font_name=FONT_NAME,
                                  color=[1, 1, 1, 1],
                                  font_size='17sp', bold=True))
        join_tap.bind(on_release=self.start_join)
        body.add_widget(join_tap)

        body.add_widget(Label(size_hint=(1, 1)))
        root.add_widget(body)
        self.add_widget(root)

        Clock.schedule_once(lambda *_: self.update_ip(), 0.5)

    def update_ip(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            self.info_lbl.text = shape_ar(f'الآي بي حقك: {ip}')
        except Exception:
            try:
                ip = socket.gethostbyname(socket.gethostname())
                self.info_lbl.text = shape_ar(f'الآي بي: {ip}')
            except Exception:
                self.info_lbl.text = shape_ar('فعّل الهوت سبوت أو الواي فاي')

    def start_host(self, *_):
        name = self.name_input.text.strip() or "المضيف"
        self.app.user_name = name
        self.app.is_host = True
        self.app.start_server()
        self.manager.transition = SlideTransition(direction='left')
        self.manager.current = 'chat'

    def start_join(self, *_):
        name = self.name_input.text.strip() or "ضيف"
        ip = self.ip_input.text.strip()
        if not ip:
            self.info_lbl.text = shape_ar('ادخل آي بي المضيف أولاً')
            return
        self.app.user_name = name
        self.app.is_host = False
        self.app.start_client(ip)
        self.manager.transition = SlideTransition(direction='left')
        self.manager.current = 'chat'


# ===== شاشة المحادثة =====
class ChatScreen(Screen):
    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self.app.chat_screen = self
        self._recording = False
        self._rec_path = None

        root = BoxLayout(orientation='vertical')

        # هيدر
        header = RoundedBox(orientation='horizontal',
                            bg_color=WA_GREEN_DARK,
                            radius=0,
                            size_hint=(1, None),
                            height=dp(64),
                            padding=[dp(12), dp(8), dp(12), dp(8)],
                            spacing=dp(10))

        avatar = AnchorLayout(size_hint=(None, None), size=(dp(42), dp(42)))
        with avatar.canvas.before:
            Color(*WA_GREEN_LIGHT)
            self._av_ell = Ellipse(pos=avatar.pos, size=avatar.size)
        avatar.bind(pos=lambda *_: setattr(self._av_ell, 'pos', avatar.pos),
                    size=lambda *_: setattr(self._av_ell, 'size', avatar.size))
        avatar.add_widget(Label(text='HC', color=[1, 1, 1, 1], bold=True, font_size='14sp'))
        header.add_widget(avatar)

        info_box = BoxLayout(orientation='vertical', spacing=dp(2))
        self.title_lbl = Label(text=shape_ar('مجموعة الهوت سبوت'),
                               font_name=FONT_NAME,
                               color=[1, 1, 1, 1],
                               font_size='17sp', bold=True,
                               halign='left', valign='middle')
        self.title_lbl.bind(size=lambda inst, val: setattr(inst, 'text_size', val))
        self.status_lbl = Label(text=shape_ar('جاري الاتصال...'),
                                font_name=FONT_NAME,
                                color=[1, 1, 1, 0.85],
                                font_size='12sp',
                                halign='left', valign='middle')
        self.status_lbl.bind(size=lambda inst, val: setattr(inst, 'text_size', val))
        info_box.add_widget(self.title_lbl)
        info_box.add_widget(self.status_lbl)
        header.add_widget(info_box)

        root.add_widget(header)

        # خلفية المحادثة
        chat_wrap = FloatLayout()
        with chat_wrap.canvas.before:
            Color(*WA_BG)
            self._chat_bg = Rectangle(pos=chat_wrap.pos, size=chat_wrap.size)
        chat_wrap.bind(pos=lambda *_: setattr(self._chat_bg, 'pos', chat_wrap.pos),
                       size=lambda *_: setattr(self._chat_bg, 'size', chat_wrap.size))

        self.scroll = ScrollView(size_hint=(1, 1),
                                 pos_hint={'x': 0, 'y': 0},
                                 do_scroll_x=False, bar_width=dp(3))
        self.messages_box = BoxLayout(orientation='vertical',
                                      size_hint_y=None,
                                      padding=[0, dp(10), 0, dp(10)],
                                      spacing=dp(2))
        self.messages_box.bind(minimum_height=self.messages_box.setter('height'))
        self.scroll.add_widget(self.messages_box)
        chat_wrap.add_widget(self.scroll)
        root.add_widget(chat_wrap)

        # شريط الكتابة
        bottom = BoxLayout(orientation='horizontal',
                           size_hint=(1, None), height=dp(64),
                           padding=[dp(8), dp(8), dp(8), dp(8)],
                           spacing=dp(6))
        with bottom.canvas.before:
            Color(*WA_BG)
            self._bbg = Rectangle(pos=bottom.pos, size=bottom.size)
        bottom.bind(pos=lambda *_: setattr(self._bbg, 'pos', bottom.pos),
                    size=lambda *_: setattr(self._bbg, 'size', bottom.size))

        input_wrap = RoundedBox(bg_color=[1, 1, 1, 1], radius=dp(24),
                                size_hint=(1, 1),
                                padding=[dp(8), dp(0), dp(8), dp(0)])

        img_btn = TapBox(bg_color=[1, 1, 1, 1], radius=dp(20),
                         size_hint=(None, 1), width=dp(40))
        img_btn.add_widget(Label(text='IMG', font_size='10sp',
                                 color=WA_GREEN, bold=True))
        img_btn.bind(on_release=self.pick_image)
        input_wrap.add_widget(img_btn)

        self.text_input = TextInput(hint_text='Message / اكتب رسالتك',
                                    multiline=False,
                                    background_color=[0, 0, 0, 0],
                                    foreground_color=WA_TEXT,
                                    cursor_color=WA_GREEN,
                                    font_size='16sp',
                                    padding=[dp(8), dp(14), dp(8), dp(0)])
        self.text_input.bind(text=self._on_text_change)
        input_wrap.add_widget(self.text_input)
        bottom.add_widget(input_wrap)

        self.send_btn = TapBox(bg_color=WA_GREEN, radius=dp(24),
                               size_hint=(None, None), size=(dp(48), dp(48)))
        self._send_lbl = Label(text='MIC', color=[1, 1, 1, 1],
                               font_size='12sp', bold=True)
        self.send_btn.add_widget(self._send_lbl)
        self.send_btn.bind(on_release=self.send_or_record)
        bottom.add_widget(self.send_btn)

        root.add_widget(bottom)
        self.add_widget(root)

    def _on_text_change(self, *_):
        if self.text_input.text.strip():
            self._send_lbl.text = 'SEND'
        else:
            self._send_lbl.text = 'MIC'

    def add_message(self, msg_type, content, me=True, sender_name=''):
        bubble = MessageBubble(msg_type=msg_type, content=content,
                               sender_me=me, sender_name=sender_name)
        self.messages_box.add_widget(bubble)
        Clock.schedule_once(lambda *_: setattr(self.scroll, 'scroll_y', 0), 0.05)

    def add_system(self, text):
        bubble = MessageBubble(content=text, is_system=True)
        self.messages_box.add_widget(bubble)
        Clock.schedule_once(lambda *_: setattr(self.scroll, 'scroll_y', 0), 0.05)

    def set_status(self, text):
        self.status_lbl.text = shape_ar(text)

    def send_or_record(self, *_):
        if self.text_input.text.strip():
            self.app.send_text(self.text_input.text.strip())
            self.text_input.text = ''
        else:
            if not self._recording:
                self.start_recording()
            else:
                self.stop_recording()

    def start_recording(self):
        if not PLYER_OK:
            self.set_status('التسجيل غير متاح')
            return
        try:
            path = os.path.join(MEDIA_DIR, f"rec_{uuid.uuid4().hex[:8]}.wav")
            audio.file_path = path
            audio.start()
            self._rec_path = path
            self._recording = True
            self.send_btn.bg_color = [0.85, 0.2, 0.2, 1]
            self._send_lbl.text = 'STOP'
            self.set_status('جاري التسجيل... اضغط للإيقاف')
        except Exception as e:
            self.set_status(f'خطأ تسجيل: {e}')

    def stop_recording(self):
        try:
            audio.stop()
            self._recording = False
            self.send_btn.bg_color = WA_GREEN
            self._send_lbl.text = 'MIC' if not self.text_input.text else 'SEND'
            if self._rec_path and os.path.exists(self._rec_path):
                self.app.send_audio(self._rec_path)
            self.set_status('متصل')
        except Exception as e:
            self.set_status(f'خطأ: {e}')

    def pick_image(self, *_):
        if not PLYER_OK:
            self.set_status('اختيار الصور غير متاح')
            return
        try:
            filechooser.open_file(on_selection=self._on_image_picked,
                                  filters=[('Images', '*.png', '*.jpg', '*.jpeg', '*.gif')])
        except Exception as e:
            self.set_status(f'خطأ: {e}')

    def _on_image_picked(self, selection):
        if selection:
            self.app.send_image(selection[0])


# ===== التطبيق =====
class HotspotChatApp(App):
    user_name = "Me"
    is_host = False
    chat_screen = None
    conn = None              # للعميل: اتصاله مع المضيف
    clients = []             # للمضيف: قائمة الاتصالات
    clients_names = {}       # للمضيف: اسم كل عميل
    _server_sock = None
    _lock = None

    def build(self):
        self.title = 'HotspotChat'
        Window.clearcolor = WA_BG
        self._lock = threading.Lock()
        sm = ScreenManager()
        sm.add_widget(ConnectScreen(self, name='connect'))
        sm.add_widget(ChatScreen(self, name='chat'))
        return sm

    # ===== جانب المضيف =====
    def start_server(self):
        threading.Thread(target=self._server_thread, daemon=True).start()

    def _server_thread(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", 5555))
            s.listen(20)
            self._server_sock = s
            Clock.schedule_once(lambda *_:
                self.chat_screen.set_status('في انتظار الانضمام...'))
            while True:
                conn, addr = s.accept()
                with self._lock:
                    self.clients.append(conn)
                    self.clients_names[id(conn)] = f'{addr[0]}'
                Clock.schedule_once(lambda *_:
                    self._update_status_count())
                threading.Thread(target=self._handle_client,
                                 args=(conn,), daemon=True).start()
        except Exception as e:
            Clock.schedule_once(lambda *_:
                self.chat_screen.set_status(f'خطأ سيرفر: {e}'))

    def _handle_client(self, conn):
        while True:
            try:
                msg_type, name, payload = recv_frame(conn)
                if msg_type is None:
                    break

                # تحديث اسم العميل عند أول رسالة
                with self._lock:
                    self.clients_names[id(conn)] = name or 'ضيف'

                # عرض محلياً عند المضيف
                self._show_received(msg_type, name, payload)

                # بث للعملاء الآخرين
                self._broadcast(msg_type, name, payload, exclude=conn)
            except Exception:
                break

        # إزالة العميل عند انقطاعه
        with self._lock:
            if conn in self.clients:
                self.clients.remove(conn)
            left_name = self.clients_names.pop(id(conn), 'مستخدم')
        try:
            conn.close()
        except Exception:
            pass
        Clock.schedule_once(lambda *_:
            self.chat_screen.add_system(f'غادر {left_name} المجموعة'))
        # إخبار الباقين
        self._broadcast(TYPE_SYS, '', f'غادر {left_name} المجموعة'.encode('utf-8'))
        Clock.schedule_once(lambda *_: self._update_status_count())

    def _broadcast(self, msg_type, name, payload, exclude=None):
        with self._lock:
            targets = [c for c in self.clients if c is not exclude]
        for c in targets:
            try:
                send_frame(c, msg_type, name, payload)
            except Exception:
                pass

    def _update_status_count(self):
        with self._lock:
            n = len(self.clients)
        if n == 0:
            self.chat_screen.set_status('في انتظار الانضمام...')
        else:
            self.chat_screen.set_status(f'متصل • {n + 1} مستخدم')

    # ===== جانب العميل =====
    def start_client(self, ip):
        threading.Thread(target=self._client_thread, args=(ip,), daemon=True).start()

    def _client_thread(self, ip):
        try:
            self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.conn.settimeout(10)
            self.conn.connect((ip, 5555))
            self.conn.settimeout(None)
            Clock.schedule_once(lambda *_: self.chat_screen.set_status('متصل بالمجموعة'))
            # بادر بإرسال رسالة نظام تعريفية
            try:
                send_frame(self.conn, TYPE_SYS, self.user_name,
                           f'انضم {self.user_name} للمجموعة'.encode('utf-8'))
            except Exception:
                pass
            self._client_recv_loop()
        except Exception as e:
            Clock.schedule_once(lambda *_: self.chat_screen.set_status(f'فشل الاتصال: {e}'))

    def _client_recv_loop(self):
        while True:
            try:
                msg_type, name, payload = recv_frame(self.conn)
                if msg_type is None:
                    break
                self._show_received(msg_type, name, payload)
            except Exception:
                break
        Clock.schedule_once(lambda *_: self.chat_screen.set_status('انقطع الاتصال'))

    # ===== عرض الرسائل المستلمة =====
    def _show_received(self, msg_type, name, payload):
        sender_name = name or 'مستخدم'
        if msg_type == TYPE_SYS:
            text = payload.decode('utf-8', errors='replace')
            Clock.schedule_once(lambda dt, t=text: self.chat_screen.add_system(t))
            return
        if msg_type == TYPE_TEXT:
            text = payload.decode('utf-8', errors='replace')
            Clock.schedule_once(lambda dt, t=text, n=sender_name:
                self.chat_screen.add_message('text', t, me=False, sender_name=n))
        elif msg_type == TYPE_IMG:
            path = os.path.join(MEDIA_DIR, f"img_{uuid.uuid4().hex[:8]}.jpg")
            try:
                with open(path, 'wb') as f:
                    f.write(payload)
                Clock.schedule_once(lambda dt, p=path, n=sender_name:
                    self.chat_screen.add_message('image', p, me=False, sender_name=n))
            except Exception:
                pass
        elif msg_type == TYPE_AUD:
            path = os.path.join(MEDIA_DIR, f"aud_{uuid.uuid4().hex[:8]}.wav")
            try:
                with open(path, 'wb') as f:
                    f.write(payload)
                Clock.schedule_once(lambda dt, p=path, n=sender_name:
                    self.chat_screen.add_message('audio', p, me=False, sender_name=n))
            except Exception:
                pass

    # ===== إرسال =====
    def _send_everywhere(self, msg_type, payload: bytes):
        """يرسل من المضيف إلى كل العملاء، أو من العميل إلى المضيف."""
        if self.is_host:
            self._broadcast(msg_type, self.user_name, payload, exclude=None)
        else:
            if self.conn:
                try:
                    send_frame(self.conn, msg_type, self.user_name, payload)
                except Exception as e:
                    self.chat_screen.set_status(f'خطأ ارسال: {e}')

    def send_text(self, text):
        self._send_everywhere(TYPE_TEXT, text.encode('utf-8'))
        self.chat_screen.add_message('text', text, me=True, sender_name=self.user_name)

    def send_image(self, path):
        try:
            with open(path, 'rb') as f:
                data = f.read()
            self._send_everywhere(TYPE_IMG, data)
            self.chat_screen.add_message('image', path, me=True, sender_name=self.user_name)
        except Exception as e:
            self.chat_screen.set_status(f'خطأ صورة: {e}')

    def send_audio(self, path):
        try:
            with open(path, 'rb') as f:
                data = f.read()
            self._send_everywhere(TYPE_AUD, data)
            self.chat_screen.add_message('audio', path, me=True, sender_name=self.user_name)
        except Exception as e:
            self.chat_screen.set_status(f'خطأ صوت: {e}')


if __name__ == '__main__':
    HotspotChatApp().run()
