import requests
import threading
import copy
import hashlib
import uuid
from datetime import datetime

from kivy.app import App
from kivy.clock import Clock
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.popup import Popup
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.widget import Widget
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle, Ellipse
from kivy.utils import get_color_from_hex
from kivy.storage.jsonstore import JsonStore

Window.clearcolor = get_color_from_hex("#080808")

# ==================================================
# FIREBASE CONFIGURATION
# ==================================================

API_KEY = "AIzaSyBdi-rKUd5YzZaAd8sxazXauBZhmIyKyko"

DATABASE_URL = "https://inclina-wallet-default-rtdb.firebaseio.com"
OWNER_UID = "aHgvEhb9uaMLxMw5cL38mEH6XEx1"

AUTH_URL = "https://identitytoolkit.googleapis.com/v1"
TOKEN_URL = "https://securetoken.googleapis.com/v1"


# ==================================================
# INITIAL WALLET TEMPLATE (ALL ZEROES BY DEFAULT)
# ==================================================

COIN_TEMPLATE = {
    "BTC": {
        "name": "Bitcoin",
        "balance": 0,
        "price": 68000,
        "symbol": "B",
        "color": "#F7931A"
    },
    "ETH": {
        "name": "Ethereum",
        "balance": 0,
        "price": 2500,
        "symbol": "E",
        "color": "#627EEA"
    },
    "BNB": {
        "name": "BNB Smart Chain",
        "balance": 0,
        "price": 600,
        "symbol": "B",
        "color": "#F3BA2F"
    },
    "XRP": {
        "name": "XRP",
        "balance": 0,
        "price": 0.55,
        "symbol": "X",
        "color": "#777777"
    },
    "USDT": {
        "name": "Tether USD",
        "balance": 0,
        "price": 1,
        "symbol": "T",
        "color": "#26A17B"
    }
}


# ==================================================
# DRAWN ICONS
# ==================================================

class Badge(Label):

    def __init__(self, letter, color, **kw):
        super().__init__(
            text=letter,
            bold=True,
            font_size=sp(18),
            color=(1, 1, 1, 1),
            size_hint=(None, None),
            size=(dp(42), dp(42)),
            **kw
        )

        with self.canvas.before:
            Color(*get_color_from_hex(color))
            self.shape = Ellipse(pos=self.pos, size=self.size)

        self.bind(pos=self._update, size=self._update)

    def _update(self, *args):
        self.shape.pos = self.pos
        self.shape.size = self.size


class Dot(Widget):

    def __init__(self, color, **kw):
        super().__init__(
            size_hint=(None, None),
            size=(dp(10), dp(10)),
            **kw
        )

        with self.canvas:
            Color(*get_color_from_hex(color))
            self.shape = Ellipse(pos=self.pos, size=self.size)

        self.bind(pos=self._update, size=self._update)

    def _update(self, *args):
        self.shape.pos = self.pos
        self.shape.size = self.size


# ==================================================
# MAIN APPLICATION
# ==================================================

class WalletApp(App):

    def build(self):

        self.title = "Inclina Wallet"

        self.user = None
        self.support_popup_window = None
        self.current_chat_uid = None

        # Active bottom tab: "Home", "Card", or "Withdraw"
        self.active_tab = "Home"

        # Polling timers
        self.poll_event = None
        self.wallet_poll_event = None
        self.chat_generation = 0

        # Live UI references for smooth real-time updates
        self.total_bal_label = None
        self.withdraw_bal_label = None
        self.coin_ui_refs = {}
        self.market_price_refs = {}
        self.tx_container = None
        self._last_snapshot = None

        self.coins = copy.deepcopy(COIN_TEMPLATE)
        self.transactions = []

        self.session_store = JsonStore(
            self.user_data_dir + "/firebase_session.json"
        )

        self.root_layout = BoxLayout(
            orientation="vertical",
            padding=dp(12),
            spacing=dp(5)
        )

        if self.session_store.exists("auth"):
            saved = self.session_store.get("auth")
            if saved.get("refreshToken"):
                self.show_loading("Restoring cloud session...")
                self.refresh_session(saved["refreshToken"], saved.get("email", ""))
                return self.root_layout

        self.show_login()
        return self.root_layout

    # ==================================================
    # UNIQUE PER-USER IDENTIFIERS (CARD & DEPOSIT ADDRESS)
    # ==================================================

    def get_user_deposit_address(self):

        seed = (
            f"{self.user.get('uid', '')}:{self.user.get('email', '')}:deposit"
            if self.user else "inclina_default"
        )
        return "0x" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:38]

    def get_user_card_number(self):

        seed = (
            f"{self.user.get('uid', '')}:{self.user.get('email', '')}:card"
            if self.user else "inclina_card"
        )
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        digits = "".join(str(int(ch, 16) % 10) for ch in digest[:16])
        return f"{digits[0:4]} {digits[4:8]} {digits[8:12]} {digits[12:16]}"

    def get_user_card_last4(self):

        return self.get_user_card_number()[-4:]

    # ==================================================
    # GENERAL UI HELPERS
    # ==================================================

    def label(self, text, size=14, color="#FFFFFF",
              bold=False, height=dp(30), halign="left"):

        lbl = Label(
            text=str(text),
            font_size=sp(size),
            color=get_color_from_hex(color),
            bold=bold,
            size_hint_y=None,
            height=height,
            halign=halign,
            valign="middle"
        )
        lbl.bind(size=lambda obj, val: setattr(obj, "text_size", (val[0], None)))
        return lbl

    def button(self, text, callback, color="#22252D"):

        return Button(
            text=text,
            size_hint_y=None,
            height=dp(46),
            background_normal="",
            background_color=get_color_from_hex(color),
            color=(1, 1, 1, 1),
            font_size=sp(14),
            bold=True,
            on_release=callback
        )

    def styled_input(self, hint, password=False):

        return TextInput(
            hint_text=hint,
            password=password,
            multiline=False,
            size_hint_y=None,
            height=dp(50),
            background_normal="",
            background_active="",
            background_color=get_color_from_hex("#292929"),
            foreground_color=get_color_from_hex("#FFFFFF"),
            hint_text_color=get_color_from_hex("#999999"),
            cursor_color=get_color_from_hex("#20C997"),
            padding=[dp(12), dp(14)]
        )

    def create_card(self, color="#15171D"):

        card = BoxLayout(
            orientation="vertical",
            padding=dp(15),
            spacing=dp(8),
            size_hint_y=None
        )

        card.bind(minimum_height=card.setter("height"))

        with card.canvas.before:
            Color(*get_color_from_hex(color))
            card.bg = RoundedRectangle(
                pos=card.pos,
                size=card.size,
                radius=[dp(15)]
            )

        card.bind(
            pos=lambda obj, val: setattr(obj.bg, "pos", val),
            size=lambda obj, val: setattr(obj.bg, "size", val)
        )

        return card

    def section(self, text, halign="center"):

        self.content.add_widget(
            self.label(text, 19, "#FFFFFF", True, dp(36), halign=halign)
        )

    def total_balance(self):

        return sum(
            float(coin.get("balance", 0)) * float(coin.get("price", 0))
            for coin in self.coins.values()
        )

    def show_loading(self, message="Syncing with Firebase..."):

        self.root_layout.clear_widgets()
        box = BoxLayout(orientation="vertical", padding=dp(30))
        box.add_widget(Widget())
        box.add_widget(self.label("INCLINA WALLET", 24, "#20C997", True, dp(45)))
        box.add_widget(self.label(message, 14, "#9298A5", height=dp(30)))
        box.add_widget(Widget())
        self.root_layout.add_widget(box)

    def info_popup(self, title, message):

        layout = BoxLayout(
            orientation="vertical",
            spacing=dp(15),
            padding=dp(15)
        )

        layout.add_widget(self.label(message, 14, height=dp(85)))

        popup = Popup(
            title=title,
            content=layout,
            size_hint=(0.88, 0.45)
        )

        layout.add_widget(
            self.button("OK", lambda x: popup.dismiss(), "#20C997")
        )

        popup.open()

    # ==================================================
    # FIREBASE EMAIL & PASSWORD AUTHENTICATION
    # ==================================================

    def show_login(self):

        self.stop_polling()
        self.stop_wallet_sync()
        self.root_layout.clear_widgets()

        layout = BoxLayout(
            orientation="vertical",
            padding=dp(25),
            spacing=dp(14)
        )

        layout.add_widget(Widget())

        layout.add_widget(
            self.label(
                "INCLINA WALLET",
                27,
                "#20C997",
                True,
                dp(55)
            )
        )

        layout.add_widget(
            self.label(
                "Sign in with your Gmail / Email and password.",
                13,
                "#9298A5"
            )
        )

        self.login_email = self.styled_input("Email (e.g. name@gmail.com)")
        self.login_password = self.styled_input("Password", password=True)

        layout.add_widget(self.login_email)
        layout.add_widget(self.login_password)

        layout.add_widget(
            self.button("Sign In", lambda x: self.authenticate("signInWithPassword"), "#20C997")
        )

        layout.add_widget(
            self.button("Create Cloud Wallet", lambda x: self.authenticate("signUp"), "#22252D")
        )

        layout.add_widget(Widget())

        self.root_layout.add_widget(layout)

    def authenticate(self, mode):

        email = self.login_email.text.strip()
        password = self.login_password.text.strip()

        if not email or not password:
            self.info_popup("Missing Fields", "Please enter your email and password.")
            return

        self.show_loading("Authenticating with Firebase...")

        def worker():
            try:
                url = f"{AUTH_URL}/accounts:{mode}?key={API_KEY}"
                res = requests.post(
                    url,
                    json={
                        "email": email,
                        "password": password,
                        "returnSecureToken": True
                    },
                    timeout=12
                )
                data = res.json()

                if "idToken" in data:
                    self.user = {
                        "uid": data["localId"],
                        "email": data["email"],
                        "idToken": data["idToken"],
                        "refreshToken": data["refreshToken"]
                    }
                    self.session_store.put(
                        "auth",
                        refreshToken=data["refreshToken"],
                        email=data["email"]
                    )
                    self.active_tab = "Home"
                    Clock.schedule_once(lambda dt: self.fetch_cloud_wallet(is_new=(mode == "signUp")))
                else:
                    err = data.get("error", {}).get("message", "Authentication failed.")
                    Clock.schedule_once(lambda dt: self.show_login())
                    Clock.schedule_once(lambda dt: self.info_popup("Login Error", err))

            except Exception as e:
                Clock.schedule_once(lambda dt: self.show_login())
                Clock.schedule_once(lambda dt: self.info_popup("Network Error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def refresh_session(self, refresh_token, saved_email, silent=False):

        def worker():
            try:
                res = requests.post(
                    f"{TOKEN_URL}/token?key={API_KEY}",
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token
                    },
                    timeout=12
                )
                data = res.json()
                if "id_token" in data:
                    self.user = {
                        "uid": data["user_id"],
                        "email": saved_email,
                        "idToken": data["id_token"],
                        "refreshToken": data["refresh_token"]
                    }
                    self.session_store.put(
                        "auth",
                        refreshToken=data["refresh_token"],
                        email=saved_email
                    )
                    if not silent:
                        self.active_tab = "Home"
                        Clock.schedule_once(lambda dt: self.fetch_cloud_wallet())
                else:
                    if not silent:
                        Clock.schedule_once(lambda dt: self.logout())
            except Exception:
                if not silent:
                    Clock.schedule_once(lambda dt: self.show_login())

        threading.Thread(target=worker, daemon=True).start()

    def logout(self, *args):

        self.stop_polling()
        self.stop_wallet_sync()
        if self.session_store.exists("auth"):
            self.session_store.delete("auth")
        self.user = None
        self._last_snapshot = None
        self.active_tab = "Home"
        self.coins = copy.deepcopy(COIN_TEMPLATE)
        self.transactions = []
        self.show_login()

    # ==================================================
    # REAL-TIME FIREBASE WALLET SYNC (AUTO-UPDATES UI)
    # ==================================================

    def start_wallet_sync(self):

        self.stop_wallet_sync()
        self.wallet_poll_event = Clock.schedule_interval(
            lambda dt: self.poll_cloud_wallet(),
            4.0
        )

    def stop_wallet_sync(self):

        if self.wallet_poll_event:
            self.wallet_poll_event.cancel()
            self.wallet_poll_event = None

    def _parse_cloud_data(self, cloud_data):

        merged = copy.deepcopy(COIN_TEMPLATE)
        cloud_coins = cloud_data.get("coins", {})
        if isinstance(cloud_coins, dict):
            for ticker, cdata in cloud_coins.items():
                if ticker in merged and isinstance(cdata, dict):
                    merged[ticker].update(cdata)
                elif isinstance(cdata, dict):
                    merged[ticker] = cdata

        raw_tx = cloud_data.get("transactions", [])
        if isinstance(raw_tx, dict):
            tx_list = list(raw_tx.values())
        elif isinstance(raw_tx, list):
            tx_list = [t for t in raw_tx if t]
        else:
            tx_list = []

        return merged, tx_list

    def _check_newly_approved_transactions(self, old_txs, new_txs):

        old_completed_ids = {
            t.get("tx_id")
            for t in old_txs
            if isinstance(t, dict) and t.get("tx_id") and t.get("status") == "Completed"
        }

        for t in new_txs:
            if not isinstance(t, dict):
                continue
            tx_id = t.get("tx_id")
            if (
                tx_id
                and tx_id not in old_completed_ids
                and t.get("type") == "Send"
                and t.get("status") == "Completed"
            ):
                receipt_msg = (
                    f"Transaction Approved & Completed!\n"
                    f"Sent: {t.get('amount')} {t.get('coin')}\n"
                    f"To: {t.get('full_address', t.get('address'))}\n"
                    f"Time: {t.get('time')}"
                )
                Clock.schedule_once(
                    lambda dt, msg=receipt_msg: self.info_popup("Transaction Receipt", msg)
                )

    def poll_cloud_wallet(self):

        if not self.user:
            return

        uid = self.user["uid"]
        token = self.user["idToken"]

        def worker():
            try:
                res = requests.get(
                    f"{DATABASE_URL}/users/{uid}.json?auth={token}",
                    timeout=8
                )
                if res.status_code == 401:
                    self.refresh_session(
                        self.user["refreshToken"],
                        self.user["email"],
                        silent=True
                    )
                    return

                if res.status_code != 200:
                    return

                cloud_data = res.json()
                if not isinstance(cloud_data, dict):
                    return

                merged_coins, tx_list = self._parse_cloud_data(cloud_data)
                snapshot = (merged_coins, tx_list)

                if snapshot != self._last_snapshot:
                    prev_txs = self.transactions
                    self._last_snapshot = copy.deepcopy(snapshot)
                    self.coins = merged_coins
                    self.transactions = tx_list
                    self._check_newly_approved_transactions(prev_txs, tx_list)
                    Clock.schedule_once(lambda dt: self.refresh_dashboard_numbers())

            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def fetch_cloud_wallet(self, is_new=False):

        if not self.user:
            return

        self.show_loading("Loading wallet from Firebase...")
        uid = self.user["uid"]
        token = self.user["idToken"]

        def worker():
            try:
                res = requests.get(
                    f"{DATABASE_URL}/users/{uid}.json?auth={token}",
                    timeout=12
                )
                if res.status_code != 200:
                    err_msg = res.json().get("error", "Database permission denied.")
                    Clock.schedule_once(lambda dt: self.show_login())
                    Clock.schedule_once(lambda dt: self.info_popup("Firebase Error", err_msg))
                    return

                cloud_data = res.json()

                if not cloud_data or is_new:
                    initial_coins = copy.deepcopy(COIN_TEMPLATE)
                    for t_key in initial_coins:
                        initial_coins[t_key]["balance"] = 0

                    initial_payload = {
                        "email": self.user["email"],
                        "deposit_address": self.get_user_deposit_address(),
                        "card_number": self.get_user_card_number(),
                        "created_at": datetime.utcnow().isoformat(),
                        "coins": initial_coins,
                        "transactions": []
                    }
                    requests.put(
                        f"{DATABASE_URL}/users/{uid}.json?auth={token}",
                        json=initial_payload,
                        timeout=12
                    )
                    self.coins = initial_payload["coins"]
                    self.transactions = []
                else:
                    self.coins, self.transactions = self._parse_cloud_data(cloud_data)
                    if not cloud_data.get("deposit_address") or not cloud_data.get("card_number"):
                        requests.patch(
                            f"{DATABASE_URL}/users/{uid}.json?auth={token}",
                            json={
                                "deposit_address": self.get_user_deposit_address(),
                                "card_number": self.get_user_card_number()
                            },
                            timeout=10
                        )

                self._last_snapshot = copy.deepcopy((self.coins, self.transactions))
                Clock.schedule_once(lambda dt: self.show_dashboard())
                Clock.schedule_once(lambda dt: self.start_wallet_sync())

            except Exception as e:
                Clock.schedule_once(lambda dt: self.show_login())
                Clock.schedule_once(lambda dt: self.info_popup("Sync Failed", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def push_cloud_wallet(self, on_complete=None):

        if not self.user:
            return

        uid = self.user["uid"]
        token = self.user["idToken"]

        payload = {
            "email": self.user["email"],
            "deposit_address": self.get_user_deposit_address(),
            "card_number": self.get_user_card_number(),
            "coins": self.coins,
            "transactions": self.transactions
        }

        def worker():
            try:
                res = requests.patch(
                    f"{DATABASE_URL}/users/{uid}.json?auth={token}",
                    json=payload,
                    timeout=12
                )
                if res.status_code == 200:
                    self._last_snapshot = copy.deepcopy((self.coins, self.transactions))
                    if on_complete:
                        Clock.schedule_once(lambda dt: on_complete())
                else:
                    Clock.schedule_once(
                        lambda dt: self.info_popup("Save Error", "Could not update Firebase.")
                    )
            except Exception as e:
                Clock.schedule_once(lambda dt: self.info_popup("Network Error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    # ==================================================
    # NAVIGATION & TOP BAR
    # ==================================================

    def switch_tab(self, tab_name):

        self.active_tab = tab_name
        self.show_dashboard()

    def _build_top_header(self):

        is_owner = self.user and self.user["uid"] == OWNER_UID

        header = BoxLayout(
            orientation="horizontal",
            size_hint_y=None,
            height=dp(46),
            spacing=dp(6)
        )

        brand_box = BoxLayout(orientation="horizontal", spacing=dp(6))
        title_lbl = Label(
            text="Inclina Wallet",
            font_size=sp(19),
            color=get_color_from_hex("#FFFFFF"),
            bold=True,
            size_hint_x=None,
            width=dp(135),
            halign="left",
            valign="middle"
        )
        title_lbl.bind(size=lambda obj, val: setattr(obj, "text_size", (val[0], None)))
        brand_box.add_widget(title_lbl)

        dot_holder = BoxLayout(orientation="vertical", size_hint_x=None, width=dp(14))
        dot_holder.add_widget(Widget(size_hint_y=0.25))
        dot_holder.add_widget(Dot("#20C997"))
        dot_holder.add_widget(Widget(size_hint_y=0.75))
        brand_box.add_widget(dot_holder)
        brand_box.add_widget(Widget())

        header.add_widget(brand_box)

        if is_owner:
            admin_btn = Button(
                text="Admin",
                size_hint=(None, None),
                size=(dp(62), dp(38)),
                background_normal="",
                background_color=get_color_from_hex("#F3BA2F"),
                color=(0, 0, 0, 1),
                font_size=sp(12),
                bold=True,
                on_release=self.open_admin_panel
            )
            header.add_widget(admin_btn)

        support_btn = Button(
            text="?",
            size_hint=(None, None),
            size=(dp(42), dp(38)),
            background_normal="",
            background_color=get_color_from_hex("#128C6E"),
            color=(1, 1, 1, 1),
            font_size=sp(16),
            bold=True,
            on_release=lambda x: self.open_support_chat()
        )
        logout_btn = Button(
            text="Logout",
            size_hint=(None, None),
            size=(dp(64), dp(38)),
            background_normal="",
            background_color=get_color_from_hex("#3A1D22"),
            color=(1, 1, 1, 1),
            font_size=sp(12),
            bold=True,
            on_release=self.logout
        )
        header.add_widget(support_btn)
        header.add_widget(logout_btn)
        return header

    def _build_bottom_nav(self):

        nav = GridLayout(
            cols=3,
            spacing=dp(6),
            size_hint_y=None,
            height=dp(50)
        )

        for tab_name in ("Home", "Card", "Withdraw"):
            is_active = self.active_tab == tab_name
            btn = Button(
                text=tab_name,
                background_normal="",
                background_color=get_color_from_hex("#134E3E" if is_active else "#16181F"),
                color=get_color_from_hex("#FFFFFF" if is_active else "#9298A5"),
                font_size=sp(13),
                bold=True,
                on_release=lambda x, t=tab_name: self.switch_tab(t)
            )
            nav.add_widget(btn)

        return nav

    # ==================================================
    # MAIN DASHBOARD & TABS (HOME, CARD, WITHDRAW)
    # ==================================================

    def show_dashboard(self):

        self.root_layout.clear_widgets()
        self.coin_ui_refs = {}
        self.market_price_refs = {}
        self.total_bal_label = None
        self.withdraw_bal_label = None
        self.tx_container = None

        self.root_layout.add_widget(self._build_top_header())

        scroll = ScrollView()
        self.content = BoxLayout(
            orientation="vertical",
            spacing=dp(12),
            size_hint_y=None,
            padding=[0, dp(5), 0, dp(16)]
        )
        self.content.bind(minimum_height=self.content.setter("height"))

        if self.active_tab == "Card":
            self._build_card_tab()
        elif self.active_tab == "Withdraw":
            self._build_withdraw_tab()
        else:
            self._build_home_tab()

        scroll.add_widget(self.content)
        self.root_layout.add_widget(scroll)
        self.root_layout.add_widget(self._build_bottom_nav())

    def _build_home_tab(self):

        # Total Wallet Value Card
        bal_card = self.create_card("#0F241E")
        bal_card.add_widget(
            self.label("TOTAL WALLET VALUE", 12, "#9298A5", bold=True, height=dp(20), halign="center")
        )
        self.total_bal_label = self.label(
            f"${self.total_balance():,.2f}", 32, "#FFFFFF", True, dp(48), halign="center"
        )
        bal_card.add_widget(self.total_bal_label)
        bal_card.add_widget(
            self.label("Cryptocurrency assets", 12, "#9298A5", height=dp(20), halign="center")
        )

        actions = GridLayout(cols=2, spacing=dp(10), size_hint_y=None, height=dp(46))
        actions.add_widget(self.button("SEND", self.open_send_popup, "#17A582"))
        actions.add_widget(self.button("RECEIVE", self.open_receive_popup, "#252834"))
        bal_card.add_widget(actions)

        self.content.add_widget(bal_card)

        # Market Overview Row (BTC, ETH, BNB)
        self.section("Market", halign="center")
        market_grid = GridLayout(cols=3, spacing=dp(8), size_hint_y=None, height=dp(82))
        for m_ticker, m_color in (("BTC", "#F7931A"), ("ETH", "#627EEA"), ("BNB", "#F3BA2F")):
            m_info = self.coins.get(m_ticker, COIN_TEMPLATE[m_ticker])
            m_card = self.create_card("#181A22")
            m_card.add_widget(
                self.label(m_ticker, 14, m_color, bold=True, height=dp(24), halign="center")
            )
            m_price_lbl = self.label(
                f"${float(m_info.get('price', 0)):,.2f}",
                13,
                "#FFFFFF",
                bold=True,
                height=dp(24),
                halign="center"
            )
            m_card.add_widget(m_price_lbl)
            self.market_price_refs[m_ticker] = m_price_lbl
            market_grid.add_widget(m_card)
        self.content.add_widget(market_grid)

        # My Crypto Assets Section
        self.section("My Crypto Assets", halign="center")
        for ticker, info in self.coins.items():
            self.content.add_widget(self.build_coin_row(ticker, info))

    def _build_card_tab(self):

        self.section("My Cards", halign="center")

        card_box = self.create_card("#0F241E")
        card_box.padding = dp(22)
        card_box.spacing = dp(14)

        card_box.add_widget(
            self.label("INCLINA WALLET", 13, "#9298A5", bold=True, height=dp(24), halign="center")
        )
        card_box.add_widget(
            self.label(
                f"**** **** **** {self.get_user_card_last4()}",
                22,
                "#FFFFFF",
                bold=True,
                height=dp(36),
                halign="center"
            )
        )
        card_box.add_widget(
            self.label(
                f"CARD NO: {self.get_user_card_number()}",
                12,
                "#20C997",
                bold=True,
                height=dp(22),
                halign="center"
            )
        )
        card_box.add_widget(
            self.label("DIGITAL CARD", 12, "#20C997", bold=True, height=dp(22), halign="center")
        )
        holder_email = self.user["email"].upper() if self.user else "WALLET USER"
        card_box.add_widget(
            self.label(
                f"CARDHOLDER: {holder_email}",
                12,
                "#D0D4DC",
                bold=True,
                height=dp(24),
                halign="center"
            )
        )
        self.content.add_widget(card_box)

        self.content.add_widget(
            self.label("Visual card.", 12, "#9298A5", height=dp(26), halign="center")
        )
        self.content.add_widget(
            self.button("BACK TO HOME", lambda x: self.switch_tab("Home"), "#252834")
        )

    def _build_withdraw_tab(self):

        self.section("Withdraw", halign="center")

        bal_card = self.create_card("#181A22")
        bal_card.padding = dp(20)
        bal_card.add_widget(
            self.label("Available Wallet Balance", 13, "#9298A5", height=dp(22), halign="center")
        )
        self.withdraw_bal_label = self.label(
            f"${self.total_balance():,.2f}", 32, "#20C997", True, dp(48), halign="center"
        )
        bal_card.add_widget(self.withdraw_bal_label)
        self.content.add_widget(bal_card)

        self.content.add_widget(
            self.button("WITHDRAW CRYPTO", self.open_send_popup, "#17A582")
        )
        self.content.add_widget(
            self.button("RECEIVE CRYPTO", self.open_receive_popup, "#252834")
        )
        self.content.add_widget(
            self.button("TRANSACTION HISTORY", self.open_history_popup, "#252834")
        )

    def refresh_dashboard_numbers(self):

        if self.active_tab == "Home":
            if set(self.coins.keys()) != set(self.coin_ui_refs.keys()):
                self.show_dashboard()
                return

            if self.total_bal_label:
                self.total_bal_label.text = f"${self.total_balance():,.2f}"

            for m_ticker, m_lbl in self.market_price_refs.items():
                if m_ticker in self.coins:
                    m_lbl.text = f"${float(self.coins[m_ticker].get('price', 0)):,.2f}"

            for ticker, info in self.coins.items():
                refs = self.coin_ui_refs.get(ticker)
                if refs:
                    bal = float(info.get("balance", 0))
                    price = float(info.get("price", 0))
                    val_usd = bal * price
                    refs["bal"].text = f"{bal:g} {ticker}"
                    refs["usd"].text = f"${val_usd:,.2f}"

        elif self.active_tab == "Withdraw":
            if self.withdraw_bal_label:
                self.withdraw_bal_label.text = f"${self.total_balance():,.2f}"

    def build_coin_row(self, ticker, info):

        card = self.create_card("#111318")
        row = BoxLayout(orientation="horizontal", spacing=dp(12), size_hint_y=None, height=dp(46))

        row.add_widget(Badge(info.get("symbol", ticker[0]), info.get("color", "#20C997")))

        bal = float(info.get("balance", 0))
        val_usd = bal * float(info.get("price", 0))

        name_col = BoxLayout(orientation="vertical")
        name_col.add_widget(self.label(info.get("name", ticker), 15, "#FFFFFF", True, dp(24)))
        bal_lbl = self.label(f"{bal:g} {ticker}", 12, "#9298A5", height=dp(20))
        name_col.add_widget(bal_lbl)
        row.add_widget(name_col)

        usd_lbl = self.label(
            f"${val_usd:,.2f}",
            14,
            "#FFFFFF",
            bold=True,
            height=dp(44),
            halign="right"
        )
        usd_lbl.size_hint_x = 0.45
        row.add_widget(usd_lbl)

        self.coin_ui_refs[ticker] = {
            "bal": bal_lbl,
            "usd": usd_lbl
        }

        card.add_widget(row)
        return card

    def open_history_popup(self, *args):

        layout = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))

        scroll = ScrollView()
        tx_box = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        tx_box.bind(minimum_height=tx_box.setter("height"))

        if not self.transactions:
            tx_box.add_widget(
                self.label("No cloud transactions yet.", 13, "#777E8C", height=dp(30), halign="center")
            )
        else:
            for tx in reversed(self.transactions[-20:]):
                tx_card = self.create_card("#181A22")
                status = tx.get("status", "Completed")
                if status == "Processing":
                    tx_color = "#F3BA2F"
                elif status == "Rejected":
                    tx_color = "#FF6B6B"
                elif tx.get("type") == "Receive":
                    tx_color = "#20C997"
                else:
                    tx_color = "#20C997"

                tx_card.add_widget(
                    self.label(
                        f"{tx.get('type')} {tx.get('amount')} {tx.get('coin')}  [{status}]",
                        14,
                        tx_color,
                        True,
                        dp(22)
                    )
                )
                tx_card.add_widget(
                    self.label(
                        f"To: {tx.get('full_address', tx.get('address'))}  |  {tx.get('time')}",
                        11,
                        "#9298A5",
                        height=dp(22)
                    )
                )
                tx_box.add_widget(tx_card)

        scroll.add_widget(tx_box)
        layout.add_widget(scroll)

        popup = Popup(title="Transaction History", content=layout, size_hint=(0.92, 0.75))
        layout.add_widget(self.button("Close", lambda x: popup.dismiss(), "#20C997"))
        popup.open()

    # ==================================================
    # SEND & RECEIVE MODALS (ADMIN APPROVAL WORKFLOW)
    # ==================================================

    def _notify_admin_firebase(self, event_type, ticker, amount, address, available_bal, tx_id=None):

        if not self.user:
            return

        token = self.user["idToken"]
        uid = self.user["uid"]
        email = self.user["email"]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        notification_payload = {
            "event_type": event_type,
            "user_uid": uid,
            "user_email": email,
            "coin": ticker,
            "requested_amount": amount,
            "available_balance": available_bal,
            "recipient_address": address,
            "status": "Pending Approval" if event_type == "PENDING_TRANSFER" else "Insufficient Balance Attempt",
            "tx_id": tx_id or "",
            "timestamp": now_str
        }

        def worker():
            try:
                # 1. Log to global admin_notifications node on Firebase
                requests.post(
                    f"{DATABASE_URL}/admin_notifications.json?auth={token}",
                    json=notification_payload,
                    timeout=10
                )

                # 2. Also log to pending_withdrawals if it is a valid transfer waiting for approval
                if event_type == "PENDING_TRANSFER" and tx_id:
                    requests.put(
                        f"{DATABASE_URL}/pending_withdrawals/{tx_id}.json?auth={token}",
                        json=notification_payload,
                        timeout=10
                    )

                # 3. Send an alert message into the user's Support Chat thread for instant Admin visibility
                alert_text = (
                    f"[TRANSFER REQUEST] User {email} wants to send {amount} {ticker} "
                    f"to wallet: {address} (Available: {available_bal} {ticker}). "
                    f"Status: Processing - Awaiting Admin Approval."
                    if event_type == "PENDING_TRANSFER"
                    else
                    f"[INSUFFICIENT BALANCE ALERT] User {email} tried to send {amount} {ticker} "
                    f"to wallet: {address}, but only has {available_bal} {ticker}."
                )
                requests.post(
                    f"{DATABASE_URL}/support_chats/{uid}/messages.json?auth={token}",
                    json={
                        "sender_uid": uid,
                        "sender_email": email,
                        "text": alert_text,
                        "timestamp": datetime.utcnow().isoformat()
                    },
                    timeout=10
                )
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def open_send_popup(self, *args):

        layout = BoxLayout(orientation="vertical", spacing=dp(12), padding=dp(15))

        coin_spinner = Spinner(
            text="BTC",
            values=list(self.coins.keys()),
            size_hint_y=None,
            height=dp(46),
            background_normal="",
            background_color=get_color_from_hex("#292929")
        )
        addr_input = self.styled_input("Recipient Wallet Address")
        amt_input = self.styled_input("Amount to Send")

        layout.add_widget(self.label("Select Asset:", 13, "#9298A5", height=dp(20)))
        layout.add_widget(coin_spinner)
        layout.add_widget(addr_input)
        layout.add_widget(amt_input)

        popup = Popup(title="Withdraw / Send Crypto", content=layout, size_hint=(0.9, 0.58))

        def confirm_send(*_):
            ticker = coin_spinner.text
            addr = addr_input.text.strip()
            try:
                amount = float(amt_input.text.strip())
            except ValueError:
                self.info_popup("Invalid Amount", "Enter a valid numeric amount.")
                return

            if not addr or amount <= 0:
                self.info_popup("Invalid Input", "Provide a valid address and amount > 0.")
                return

            current_bal = float(self.coins[ticker]["balance"])

            # Case 1: Insufficient balance -> Warn user + Notify Admin on Firebase
            if amount > current_bal:
                popup.dismiss()
                self._notify_admin_firebase(
                    event_type="INSUFFICIENT_BALANCE",
                    ticker=ticker,
                    amount=amount,
                    address=addr,
                    available_bal=current_bal
                )
                self.info_popup(
                    "Insufficient Balance",
                    f"Insufficient balance! You tried to send {amount} {ticker}, "
                    f"but your available balance is {current_bal:g} {ticker}."
                )
                return

            # Case 2: Sufficient balance -> Hold in Processing state until Admin approves on Firebase
            tx_id = uuid.uuid4().hex[:12]
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

            self.transactions.append({
                "tx_id": tx_id,
                "type": "Send",
                "status": "Processing",
                "coin": ticker,
                "amount": amount,
                "address": addr[:12] + "..." if len(addr) > 15 else addr,
                "full_address": addr,
                "time": now_str
            })

            popup.dismiss()

            self._notify_admin_firebase(
                event_type="PENDING_TRANSFER",
                ticker=ticker,
                amount=amount,
                address=addr,
                available_bal=current_bal,
                tx_id=tx_id
            )

            def on_saved():
                self.refresh_dashboard_numbers()
                self.info_popup(
                    "Transaction Processing",
                    f"Your transaction of {amount} {ticker} to:\n{addr}\n"
                    f"is currently being processed."
                )

            self.push_cloud_wallet(on_complete=on_saved)

        layout.add_widget(self.button("Confirm Send", confirm_send, "#20C997"))
        layout.add_widget(self.button("Cancel", lambda x: popup.dismiss(), "#22252D"))
        popup.open()

    def open_receive_popup(self, *args):

        layout = BoxLayout(orientation="vertical", spacing=dp(12), padding=dp(15))

        deposit_addr = self.get_user_deposit_address()

        layout.add_widget(self.label("Your Unique Cloud Wallet Address:", 13, "#9298A5", height=dp(24)))
        addr_box = self.styled_input("")
        addr_box.text = deposit_addr
        addr_box.readonly = True
        layout.add_widget(addr_box)

        popup = Popup(title="Receive Crypto", content=layout, size_hint=(0.9, 0.42))
        layout.add_widget(self.button("Done", lambda x: popup.dismiss(), "#20C997"))
        popup.open()

    # ==================================================
    # OWNER / ADMIN PANEL (APPROVE TRANSFERS & MANAGE FUNDS)
    # ==================================================

    def open_admin_panel(self, *args):

        if not self.user or self.user["uid"] != OWNER_UID:
            return

        token = self.user["idToken"]
        layout = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(15))
        layout.add_widget(self.label("Fetching users & pending withdrawals...", 13, "#9298A5", height=dp(24)))

        popup = Popup(title="Owner Firebase Manager", content=layout, size_hint=(0.94, 0.85))
        popup.open()

        def worker():
            try:
                res = requests.get(f"{DATABASE_URL}/users.json?auth={token}", timeout=12)
                users_data = res.json() if res.status_code == 200 else {}
                pend_res = requests.get(f"{DATABASE_URL}/pending_withdrawals.json?auth={token}", timeout=12)
                pending_data = pend_res.json() if pend_res.status_code == 200 else {}
                Clock.schedule_once(
                    lambda dt: self._build_admin_ui(layout, popup, users_data, pending_data)
                )
            except Exception as e:
                Clock.schedule_once(lambda dt: self.info_popup("Admin Error", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _build_admin_ui(self, layout, popup, users_data, pending_data):

        layout.clear_widgets()
        if not isinstance(users_data, dict) or not users_data:
            layout.add_widget(self.label("No users found in database.", 14, "#FFFFFF"))
            layout.add_widget(self.button("Close", lambda x: popup.dismiss()))
            return

        scroll = ScrollView()
        container = BoxLayout(orientation="vertical", spacing=dp(10), size_hint_y=None)
        container.bind(minimum_height=container.setter("height"))

        # --- SECTION 1: PENDING WITHDRAWAL REQUESTS ---
        container.add_widget(
            self.label("PENDING WITHDRAWALS (APPROVE & MOVE)", 13, "#F3BA2F", True, dp(24))
        )

        active_pending = {
            k: v for k, v in (pending_data or {}).items()
            if isinstance(v, dict) and v.get("status") == "Pending Approval"
        }

        if not active_pending:
            container.add_widget(
                self.label("No pending withdrawals right now.", 12, "#9298A5", height=dp(24))
            )
        else:
            for tx_id, req_info in active_pending.items():
                p_card = self.create_card("#1C222B")
                p_email = req_info.get("user_email", "Unknown")
                p_amt = req_info.get("requested_amount", 0)
                p_coin = req_info.get("coin", "")
                p_addr = req_info.get("recipient_address", "")
                p_uid = req_info.get("user_uid", "")

                p_card.add_widget(
                    self.label(f"User: {p_email}", 13, "#FFFFFF", True, dp(20))
                )
                p_card.add_widget(
                    self.label(f"Send: {p_amt} {p_coin}", 13, "#20C997", True, dp(20))
                )
                p_card.add_widget(
                    self.label(f"To Address: {p_addr}", 11, "#D0D4DC", height=dp(26))
                )

                def approve_tx(_, t_id=tx_id, u_id=p_uid, coin=p_coin, amt=float(p_amt), r_addr=p_addr):
                    token = self.user["idToken"]

                    def approve_worker():
                        u_res = requests.get(f"{DATABASE_URL}/users/{u_id}.json?auth={token}", timeout=10)
                        u_obj = u_res.json() if u_res.status_code == 200 and isinstance(u_res.json(), dict) else {}

                        cur_bal = float(u_obj.get("coins", {}).get(coin, {}).get("balance", 0))
                        new_bal = max(0.0, round(cur_bal - amt, 8))

                        raw_tx = u_obj.get("transactions", [])
                        tx_list = (
                            list(raw_tx.values()) if isinstance(raw_tx, dict)
                            else [t for t in raw_tx if t] if isinstance(raw_tx, list)
                            else []
                        )

                        updated_existing = False
                        for item in tx_list:
                            if isinstance(item, dict) and item.get("tx_id") == t_id:
                                item["status"] = "Completed"
                                item["time"] = datetime.now().strftime("%Y-%m-%d %H:%M")
                                updated_existing = True

                        if not updated_existing:
                            tx_list.append({
                                "tx_id": t_id,
                                "type": "Send",
                                "status": "Completed",
                                "coin": coin,
                                "amount": amt,
                                "address": r_addr[:12] + "..." if len(r_addr) > 15 else r_addr,
                                "full_address": r_addr,
                                "time": datetime.now().strftime("%Y-%m-%d %H:%M")
                            })

                        # Deduct balance & print Completed transaction on user's Firebase record
                        requests.patch(
                            f"{DATABASE_URL}/users/{u_id}/coins/{coin}.json?auth={token}",
                            json={"balance": new_bal},
                            timeout=10
                        )
                        requests.patch(
                            f"{DATABASE_URL}/users/{u_id}.json?auth={token}",
                            json={"transactions": tx_list},
                            timeout=10
                        )
                        # Mark pending withdrawal approved
                        requests.patch(
                            f"{DATABASE_URL}/pending_withdrawals/{t_id}.json?auth={token}",
                            json={"status": "Approved", "approved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                            timeout=10
                        )

                        Clock.schedule_once(lambda dt: popup.dismiss())
                        Clock.schedule_once(
                            lambda dt: self.info_popup(
                                "Transfer Approved",
                                f"Moved {amt} {coin} out and printed receipt to user."
                            )
                        )

                    threading.Thread(target=approve_worker, daemon=True).start()

                p_card.add_widget(self.button("Approve & Move Funds", approve_tx, "#17A582"))
                container.add_widget(p_card)

        # --- SECTION 2: SET USER BALANCE ---
        container.add_widget(
            self.label("SET USER COIN BALANCE", 13, "#20C997", True, dp(26))
        )

        uid_map = {
            f"{info.get('email', uid)} ({uid[:6]}...)": uid
            for uid, info in users_data.items()
            if isinstance(info, dict)
        }

        user_spinner = Spinner(
            text=list(uid_map.keys())[0],
            values=list(uid_map.keys()),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#292929")
        )
        coin_spinner = Spinner(
            text="BTC",
            values=list(COIN_TEMPLATE.keys()),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#292929")
        )
        new_bal_input = self.styled_input("Exact New Coin Balance (e.g. 1.5)")

        container.add_widget(self.label("Select User Wallet:", 12, "#9298A5", height=dp(20)))
        container.add_widget(user_spinner)
        container.add_widget(self.label("Select Coin & Exact New Balance:", 12, "#9298A5", height=dp(20)))
        container.add_widget(coin_spinner)
        container.add_widget(new_bal_input)

        def update_user_balance(*_):
            target_uid = uid_map[user_spinner.text]
            ticker = coin_spinner.text
            try:
                val = float(new_bal_input.text.strip())
            except ValueError:
                self.info_popup("Invalid Number", "Enter a valid balance.")
                return

            if val < 0:
                self.info_popup("Invalid Number", "Balance cannot be negative.")
                return

            token = self.user["idToken"]
            target_user_obj = users_data.get(target_uid, {})
            old_bal = float(
                target_user_obj.get("coins", {}).get(ticker, {}).get("balance", 0)
            )
            diff = round(val - old_bal, 8)

            def save_worker():
                requests.patch(
                    f"{DATABASE_URL}/users/{target_uid}/coins/{ticker}.json?auth={token}",
                    json={"balance": val},
                    timeout=10
                )

                if diff > 0:
                    raw_tx = target_user_obj.get("transactions", [])
                    tx_list = (
                        list(raw_tx.values()) if isinstance(raw_tx, dict)
                        else [t for t in raw_tx if t] if isinstance(raw_tx, list)
                        else []
                    )
                    tx_list.append({
                        "tx_id": uuid.uuid4().hex[:12],
                        "type": "Receive",
                        "status": "Completed",
                        "coin": ticker,
                        "amount": diff,
                        "address": "Inclina Deposit",
                        "full_address": "Inclina Deposit",
                        "time": datetime.now().strftime("%Y-%m-%d %H:%M")
                    })
                    requests.patch(
                        f"{DATABASE_URL}/users/{target_uid}.json?auth={token}",
                        json={"transactions": tx_list},
                        timeout=10
                    )

                Clock.schedule_once(lambda dt: popup.dismiss())
                Clock.schedule_once(
                    lambda dt: self.info_popup(
                        "Updated",
                        f"Set {ticker} balance to {val}. User app will update within 4s."
                    )
                )

            threading.Thread(target=save_worker, daemon=True).start()

        container.add_widget(self.button("Set Firebase Balance", update_user_balance, "#20C997"))
        scroll.add_widget(container)
        layout.add_widget(scroll)
        layout.add_widget(self.button("Close", lambda x: popup.dismiss(), "#22252D"))

    # ==================================================
    # FIREBASE SUPPORT CHAT
    # ==================================================

    def open_support_chat(self):

        if not self.user:
            return

        self.stop_polling()
        self.chat_generation += 1
        gen = self.chat_generation

        is_owner = self.user["uid"] == OWNER_UID
        self.current_chat_uid = self.user["uid"]

        layout = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))

        status_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(24), spacing=dp(6))
        status_row.add_widget(Dot("#20C997"))
        role_text = "Admin Support Console" if is_owner else f"Live Support ({self.user['email']})"
        status_row.add_widget(self.label(role_text, 12, "#9298A5", height=dp(20)))
        layout.add_widget(status_row)

        if is_owner:
            self.thread_spinner = Spinner(
                text=self.current_chat_uid,
                values=[self.current_chat_uid],
                size_hint_y=None,
                height=dp(40),
                background_normal="",
                background_color=get_color_from_hex("#22252D")
            )
            self.thread_spinner.bind(text=self._on_thread_select)
            layout.add_widget(self.thread_spinner)

        self.chat_scroll = ScrollView()
        self.chat_box = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None)
        self.chat_box.bind(minimum_height=self.chat_box.setter("height"))
        self.chat_scroll.add_widget(self.chat_box)
        layout.add_widget(self.chat_scroll)

        input_row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(48), spacing=dp(8))
        self.chat_input = self.styled_input("Type a message...")
        send_btn = Button(
            text="Send",
            size_hint=(None, None),
            size=(dp(75), dp(48)),
            background_normal="",
            background_color=get_color_from_hex("#20C997"),
            bold=True,
            on_release=self.send_chat_message
        )
        input_row.add_widget(self.chat_input)
        input_row.add_widget(send_btn)
        layout.add_widget(input_row)

        self.support_popup_window = Popup(
            title="Inclina Support",
            content=layout,
            size_hint=(0.94, 0.82)
        )
        self.support_popup_window.bind(on_dismiss=lambda *_: self.stop_polling())
        self.support_popup_window.open()

        self.fetch_messages(gen)
        self.poll_event = Clock.schedule_interval(lambda dt: self.fetch_messages(gen), 4.0)

    def _on_thread_select(self, spinner, value):

        self.current_chat_uid = value
        self.fetch_messages(self.chat_generation)

    def stop_polling(self):

        if self.poll_event:
            self.poll_event.cancel()
            self.poll_event = None

    def fetch_messages(self, gen):

        if not self.user or gen != self.chat_generation:
            return

        uid = self.current_chat_uid
        token = self.user["idToken"]
        is_owner = self.user["uid"] == OWNER_UID

        def worker():
            try:
                if is_owner:
                    all_res = requests.get(
                        f"{DATABASE_URL}/support_chats.json?auth={token}",
                        timeout=8
                    )
                    if all_res.status_code == 200 and isinstance(all_res.json(), dict):
                        threads = list(all_res.json().keys())
                        Clock.schedule_once(lambda dt: self._update_thread_list(threads))

                res = requests.get(
                    f"{DATABASE_URL}/support_chats/{uid}/messages.json?auth={token}",
                    timeout=8
                )
                if res.status_code == 200:
                    data = res.json() or {}
                    Clock.schedule_once(lambda dt: self._render_messages(data, gen))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _update_thread_list(self, threads):

        if hasattr(self, "thread_spinner") and threads:
            self.thread_spinner.values = threads

    def _render_messages(self, messages_dict, gen):

        if gen != self.chat_generation or not hasattr(self, "chat_box"):
            return

        self.chat_box.clear_widgets()
        if not isinstance(messages_dict, dict):
            return

        sorted_msgs = sorted(
            messages_dict.values(),
            key=lambda m: m.get("timestamp", "")
        )

        for msg in sorted_msgs:
            is_admin_msg = msg.get("sender_uid") == OWNER_UID
            card = self.create_card("#1C2E2B" if is_admin_msg else "#191C24")
            sender_tag = "Support Agent" if is_admin_msg else msg.get("sender_email", "User")
            card.add_widget(self.label(sender_tag, 11, "#20C997" if is_admin_msg else "#9298A5", True, dp(18)))
            card.add_widget(self.label(msg.get("text", ""), 14, "#FFFFFF", height=dp(28)))
            self.chat_box.add_widget(card)

    def send_chat_message(self, *args):

        text = self.chat_input.text.strip()
        if not text or not self.user:
            return

        self.chat_input.text = ""
        uid = self.current_chat_uid
        token = self.user["idToken"]

        payload = {
            "sender_uid": self.user["uid"],
            "sender_email": self.user["email"],
            "text": text,
            "timestamp": datetime.utcnow().isoformat()
        }

        def worker():
            try:
                requests.post(
                    f"{DATABASE_URL}/support_chats/{uid}/messages.json?auth={token}",
                    json=payload,
                    timeout=8
                )
                Clock.schedule_once(lambda dt: self.fetch_messages(self.chat_generation))
            except Exception as e:
                Clock.schedule_once(lambda dt: self.info_popup("Send Failed", str(e)))

        threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    WalletApp().run()
